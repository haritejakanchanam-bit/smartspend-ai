"""AES-256-GCM encrypted backup file format for SmartSpend AI.

Implements a versioned encrypted backup format with:
- Magic header for format identification
- Format version for future upgrades
- Unique backup identifier
- Cryptographically secure random nonce
- AES-256-GCM authenticated encryption
- Associated authenticated data (AAD) for metadata integrity
- Clear error handling for authentication failures
"""

from __future__ import annotations

import json
import logging
import os
import struct
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("backup_encryption")

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

# ============================================================
# Encryption Format Constants
# ============================================================

# Magic header bytes (4 bytes, big-endian)
MAGIC_HEADER = b"SSEB"  # SmartSpend Encrypted Backup

# Format versions
FORMAT_V1 = 1

# Key size for AES-256 (32 bytes)
KEY_SIZE = 32

# Nonce size for GCM (12 bytes is recommended for GCM)
NONCE_SIZE = 12

# AAD (Additional Authenticated Data) structure size
AAD_BACKUP_ID_SIZE = 16  # First 16 bytes of UUID

# Minimum encrypted file size: header + nonce + minimum ciphertext
MINIMUM_ENCRYPTED_SIZE = 4 + NONCE_SIZE  # 16 bytes absolute minimum

# ============================================================
# Encryption Key Management
# ============================================================


def generate_encryption_key() -> bytes:
    """Generate a cryptographically secure 256-bit (32-byte) encryption key.

    Uses OS-level CSPRNG via os.urandom. Key is NOT stored anywhere —
    the caller must persist it securely (e.g., GitHub Actions secrets,
    HashiCorp Vault, or platform secret manager).

    Returns:
        32-byte key suitable for AES-256-GCM

    Raises:
        RuntimeError: If key generation fails (extremely unlikely)
    """
    try:
        key = os.urandom(KEY_SIZE)
        logger.info("Generated new AES-256-GCM encryption key")
        return key
    except Exception as exc:
        raise RuntimeError("Failed to generate encryption key") from exc


def get_encryption_key(env_var_name: str = "BACKUP_ENCRYPTION_KEY") -> bytes:
    """Retrieve encryption key from environment variable.

    Validates that the key is exactly 32 bytes (AES-256 requirement).

    Args:
        env_var_name: Name of the environment variable containing the key

    Returns:
        32-byte encryption key

    Raises:
        BackupKeyError: If key is missing, wrong length, or invalid
    """
    key_b64 = os.getenv(env_var_name)
    if not key_b64:
        raise BackupKeyError(
            f"Encryption key environment variable '{env_var_name}' is not set. "
            "Generate a key using: os.urandom(32) and store it securely."
        )

    try:
        import base64
        key = base64.b64decode(key_b64)
    except Exception as exc:
        raise BackupKeyError(
            f"Encryption key in '{env_var_name}' is not valid Base64"
        ) from exc

    if len(key) != KEY_SIZE:
        raise BackupKeyError(
            f"Encryption key must be exactly {KEY_SIZE} bytes (256 bits) for AES-256-GCM. "
            f"Got {len(key)} bytes."
        )

    logger.info("Retrieved encryption key from environment variable: %s", env_var_name)
    return key


class BackupKeyError(Exception):
    """Raised when backup encryption key is missing or invalid."""

    pass


class BackupDecryptionError(Exception):
    """Raised when backup decryption fails (wrong key, tampered data, etc.)."""

    pass


class BackupError(Exception):
    """Raised when backup encryption/decryption operations fail.

    This is the base exception for all backup encryption errors.
    More specific subclasses include BackupKeyError and BackupDecryptionError.

    Attributes:
        exit_code: Exit code for CLI usage (default 1).
    """

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = exit_code


def derive_key_from_password(password: str, salt: bytes) -> bytes:
    """Derive a 256-bit key from a password using PBKDF2-HMAC-SHA256.

    Note: This is provided as a utility. For production key derivation,
    prefer platform-native key management (AWS KMS, GCP KMS, HashiCorp Vault).

    Args:
        password: Password string
        salt: 16-byte random salt

    Returns:
        32-byte derived key
    """
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_SIZE,
        salt=salt,
        iterations=100000,
    )
    return kdf.derive(password.encode("utf-8"))


# ============================================================
# Encryption Format Constants
# ============================================================

# Magic header bytes (4 bytes, big-endian)
MAGIC_HEADER = b"SSEB"  # SmartSpend Encrypted Backup

# Format versions
FORMAT_V1 = 1

# Key size for AES-256 (32 bytes)
KEY_SIZE = 32

# Nonce size for GCM (12 bytes is recommended for GCM)
NONCE_SIZE = 12

# AAD (Additional Authenticated Data) structure size
AAD_BACKUP_ID_SIZE = 16  # First 16 bytes of UUID

# Minimum encrypted file size: header + nonce + minimum ciphertext
MINIMUM_ENCRYPTED_SIZE = 4 + NONCE_SIZE  # 16 bytes absolute minimum

# ============================================================
# Encryption Format: Versioned Structure
# ============================================================

# Format layout (big-endian):
# [4]  Magic header "SSEB"
# [2]  Format version (uint16)
# [16] Unique backup identifier (UUID bytes, first 16 bytes)
# [12] Nonce (GCM)
# [N]  Ciphertext (variable, AES-GCM output minus 16-byte tag)
# [16] Authentication tag (appended by AESGCM)

# Total overhead per encrypted file:
# 4 (magic) + 2 (version) + 16 (backup_id) + 12 (nonce) + 16 (tag) = 48 bytes
# Ciphertext = original_size (no expansion for AES-GCM, which is stream cipher)

# When encrypting, AESGCM.encrypt() returns ciphertext + tag combined together.
# The tag is stored appended to the ciphertext.

# Encrypted file binary layout (all big-endian):
# +----------------------+--------+------+--------+---------------------+----+
# | SSEB (4 bytes)       | v1 (2)   | UUID (16) | Nonce (12) | Ciphertext+Tag (N) |
# +----------------------+--------+------+--------+---------------------+----+

# When writing: AESGCM.encrypt() returns ciphertext + tag combined together.
# When reading: we split ciphertext and tag manually for clarity.

# ============================================================
# Encryption Function
# ============================================================


def encrypt_backup(
    plaintext: bytes,
    key: bytes,
    backup_id: str,
) -> bytes:
    """Encrypt backup plaintext using AES-256-GCM.

    Produces a versioned encrypted blob that can be decrypted by
    decrypt_backup() with the same key and backup_id.

    Args:
        plaintext: The backup data to encrypt (e.g., pg_dump custom format)
        key: 32-byte AES-256-GCM key
        backup_id: Unique backup identifier string (will be embedded in format)

    Returns:
        Encrypted bytes in versioned format: [magic][version][backup_id][nonce][ciphertext+tag]

    Raises:
        ValueError: If plaintext is empty or key is wrong size
    """
    if not plaintext:
        raise ValueError("Cannot encrypt empty plaintext")

    if len(key) != KEY_SIZE:
        raise ValueError(f"Key must be {KEY_SIZE} bytes for AES-256-GCM")

    # Generate cryptographically secure random 12-byte nonce
    nonce = os.urandom(NONCE_SIZE)

    # Create AESGCM instance
    aesgcm = AESGCM(key)

    # Encrypt: AESGCM.encrypt(nonce, plaintext, associated_data) returns
    # ciphertext + 16-byte tag appended together.
    # We use backup_id encoded as bytes as AAD for metadata authenticity.

    # Encode backup_id as 16 bytes (pad or truncate if needed)
    backup_id_bytes = backup_id.encode("utf-8")[:AAD_BACKUP_ID_SIZE]
    backup_id_bytes = backup_id_bytes.ljust(AAD_BACKUP_ID_SIZE, b"\x00")

    ciphertext_with_tag = aesgcm.encrypt(nonce, plaintext, backup_id_bytes)

    # Build versioned encrypted format:
    # [4] Magic header "SSEB"
    # [2] Format version (uint16 big-endian)
    # [16] Backup ID (first 16 bytes of UUID)
    # [12] Nonce
    # [N] Ciphertext + 16-byte GCM tag (from AESGCM)

    backup_id_prefix = backup_id_bytes[:16]

    formatted = (
        MAGIC_HEADER
        + struct.pack("!H", FORMAT_V1)  # uint16 big-endian version
        + backup_id_prefix
        + nonce
        + ciphertext_with_tag
    )

    logger.info(
        "Encrypted backup: %d bytes plaintext -> %d bytes encrypted",
        len(plaintext),
        len(formatted),
    )
    return formatted


# ============================================================
# Decryption Function
# ============================================================


def decrypt_backup(
    encrypted: bytes,
    key: bytes,
    backup_id: str,
) -> bytes:
    """Decrypt and validate an encrypted backup file.

    Verifies:
    - Magic header integrity
    - Format version compatibility
    - Backup ID match
    - Authentication tag validity
    - Nonce validity
    - File truncation

    Args:
        encrypted: Encrypted bytes in versioned format
        key: 32-byte AES-256-GCM key
        backup_id: Expected backup identifier string

    Returns:
        Decrypted plaintext bytes

    Raises:
        BackupDecryptionError: If any validation fails (wrong key, tampered data, etc.)
        ValueError: If format is invalid or unsupported
    """
    if not encrypted:
        raise BackupDecryptionError("Encrypted data is empty")

    if len(encrypted) < MINIMUM_ENCRYPTED_SIZE:
        raise BackupDecryptionError(
            f"Encrypted file too small ({len(encrypted)} bytes). "
            f"Minimum is {MINIMUM_ENCRYPTED_SIZE} bytes."
        )

    # Parse format
    if encrypted[:4] != MAGIC_HEADER:
        raise BackupDecryptionError(
            "Invalid magic header. Expected 'SSEB', got: "
            f"{encrypted[:4].hex()}"
        )

    # Read format version (uint16 big-endian, bytes 4-6)
    version = struct.unpack("!H", encrypted[4:6])[0]

    if version != FORMAT_V1:
        raise BackupDecryptionError(
            f"Unsupported format version: {version}. "
            f"Only version {FORMAT_V1} is supported."
        )

    # Read backup ID (16 bytes, bytes 6-22)
    encrypted_backup_id = encrypted[6:22]

    # Read nonce (12 bytes, bytes 22-34)
    nonce = encrypted[22:34]

    # The remainder is ciphertext + 16-byte GCM tag
    ciphertext_with_tag = encrypted[34:]

    if len(ciphertext_with_tag) < 16:
        raise BackupDecryptionError(
            "Encrypted file is truncated: no ciphertext and tag found."
        )

    # Split ciphertext and authentication tag
    # AESGCM.encrypt returns ciphertext + tag, so tag is last 16 bytes
    ciphertext = ciphertext_with_tag[:-16]
    tag = ciphertext_with_tag[-16:]

    if len(ciphertext) == 0:
        raise BackupDecryptionError(
            "Decrypted content is empty. The backup may be empty or corrupted."
        )

    # Validate backup ID match
    provided_backup_id = backup_id.encode("utf-8")[:AAD_BACKUP_ID_SIZE].ljust(
        AAD_BACKUP_ID_SIZE, b"\x00"
    )
    if encrypted_backup_id != provided_backup_id:
        raise BackupDecryptionError(
            "Backup ID mismatch. The encrypted backup was not created with "
            f"the expected backup_id. Got: {encrypted_backup_id.hex()}, "
            f"Expected: {provided_backup_id.hex()}"
        )

    # Decrypt using AESGCM (verifies authentication tag internally)
    try:
        aesgcm = AESGCM(key)
        plaintext = aesgcm.decrypt(nonce, ciphertext_with_tag, provided_backup_id)
    except InvalidTag:
        raise BackupDecryptionError(
            "Authentication tag invalid. The ciphertext has been tampered with "
            "or the wrong key was used."
        ) from None
    except ValueError as exc:
        # Catch other ValueError from AESGCM (e.g., bad nonce length)
        raise BackupDecryptionError(
            f"Decryption failed: {exc}. "
            "This may indicate a truncated file or invalid nonce."
        ) from exc

    logger.info(
        "Decrypted backup successfully: %d bytes plaintext from %d bytes encrypted",
        len(plaintext),
        len(encrypted),
    )
    return plaintext


# ============================================================
# Backup Workflow Integration
# ============================================================


def encrypt_dump_file(
    dump_path: Path,
    output_path: Path,
    key: bytes,
    backup_id: Optional[str] = None,
) -> Tuple[Path, Dict[str, Any]]:
    """Encrypt a pg_dump custom-format dump file.

    Reads the dump from dump_path, encrypts it, and writes the encrypted
    output to output_path. Returns the output path and metadata.

    Args:
        dump_path: Path to unencrypted pg_dump .dump file
        output_path: Path where encrypted .enc file will be written
        key: 32-byte AES-256-GCM encryption key
        backup_id: Optional backup ID; auto-generates UUID if not provided

    Returns:
        Tuple of (output_path, metadata_dict)

    Raises:
        BackupError: If encryption fails
    """
    if backup_id is None:
        backup_id = f"smartspend_db_{uuid.uuid4().hex[:8]}"

    # Read the dump file
    try:
        with open(dump_path, "rb") as f:
            plaintext = f.read()
    except Exception as exc:
        raise BackupError(f"Failed to read dump file {dump_path}: {exc}") from exc

    if not plaintext:
        raise BackupError("Dump file is empty, nothing to encrypt")

    # Encrypt
    try:
        encrypted = encrypt_backup(plaintext, key, backup_id)
    except Exception as exc:
        raise BackupError(f"Encryption failed: {exc}") from exc

    # Write encrypted output
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "wb") as f:
            f.write(encrypted)

        # Restrict permissions: owner read/write only, no group/other
        os.chmod(output_path, 0o600)

        logger.info("Encrypted backup written to: %s", output_path)

        # Metadata (non-sensitive only)
        metadata = {
            "backup_id": backup_id,
            "format": "AES-256-GCM encrypted",
            "version": FORMAT_V1,
            "original_size": len(plaintext),
            "encrypted_size": len(encrypted),
            "key_management": "env_var_BACKUP_ENCRYPTION_KEY",
        }

        return output_path, metadata

    except Exception as exc:
        # Clean up partial output
        if output_path.exists():
            output_path.unlink(missing_ok=True)
        raise BackupError(f"Failed to write encrypted output: {exc}") from exc


def decrypt_restore_file(
    encrypted_path: Path,
    key: bytes,
    backup_id: str,
    output_path: Path,
) -> Path:
    """Decrypt an encrypted backup file for restore operations.

    Reads the encrypted file, decrypts it, and writes the plaintext to
    output_path. The output should be used with pg_restore into an
    isolated database.

    Args:
        encrypted_path: Path to .enc encrypted file
        key: 32-byte AES-256-GCM decryption key
        backup_id: Expected backup identifier
        output_path: Path where decrypted dump will be written

    Returns:
        Path to the decrypted dump file

    Raises:
        BackupDecryptionError: If decryption fails
        BackupError: If file operations fail
    """
    # Read encrypted file
    try:
        with open(encrypted_path, "rb") as f:
            encrypted = f.read()
    except Exception as exc:
        raise BackupError(f"Failed to read encrypted file {encrypted_path}: {exc}") from exc

    if not encrypted:
        raise BackupError("Encrypted file is empty")

    # Decrypt
    try:
        plaintext = decrypt_backup(encrypted, key, backup_id)
    except BackupDecryptionError as exc:
        raise BackupError(f"Decryption failed: {exc}") from exc

    # Write decrypted output
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "wb") as f:
            f.write(plaintext)

        # Restrict permissions on decrypted file
        os.chmod(output_path, 0o600)

        logger.info("Decrypted backup written to: %s", output_path)
        return output_path

    except Exception as exc:
        # Clean up partial output
        if output_path.exists():
            output_path.unlink(missing_ok=True)
        raise BackupError(f"Failed to write decrypted output: {exc}") from exc


# ============================================================
# Logging
# ============================================================

import logging

logger = logging.getLogger("backup_encryption")


# ============================================================
# CLI Entry Point (optional)
# ============================================================


def main() -> int:
    """CLI for testing encryption/decryption round-trip."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        description="SmartSpend AI Backup Encryption Tool"
    )
    parser.add_argument(
        "--mode",
        choices=["encrypt", "decrypt", "round-trip"],
        default="round-trip",
        help="Operation mode",
    )
    parser.add_argument(
        "--key-env",
        default="BACKUP_ENCRYPTION_KEY",
        help="Environment variable name containing the encryption key",
    )
    parser.add_argument(
        "--plaintext",
        type=Path,
        help="Path to plaintext backup file to encrypt",
    )
    parser.add_argument(
        "--encrypted",
        type=Path,
        help="Path to write/read encrypted file",
    )
    parser.add_argument(
        "--backup-id",
        type=str,
        default=None,
        help="Backup identifier (auto-generated if not provided)",
    )

    args = parser.parse_args()

    # Get key
    try:
        key = get_encryption_key(args.key_env)
    except BackupKeyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.mode in ("encrypt", "round-trip"):
        if not args.plaintext:
            print("Error: --plaintext required for encrypt mode", file=sys.stderr)
            return 1
        if not args.encrypted:
            print("Error: --encrypted required for encrypt mode", file=sys.stderr)
            return 1

        backup_id = args.backup_id or f"smartspend_{uuid.uuid4().hex[:8]}"

        try:
            encrypted = encrypt_backup(
                plaintext.read_bytes() if args.plaintext.exists() else b"",
                key,
                backup_id,
            )
            args.encrypted.write_bytes(encrypted)
            print(f"Encrypted: {len(encrypted)} bytes (backup_id: {backup_id})")
        except Exception as exc:
            print(f"Encryption failed: {exc}", file=sys.stderr)
            return 1

    if args.mode in ("decrypt", "round-trip"):
        if not args.encrypted:
            print("Error: --encrypted required for decrypt mode", file=sys.stderr)
            return 1

        # Extract backup_id from the encrypted file header
        try:
            raw = args.encrypted.read_bytes()
            if raw[:4] != MAGIC_HEADER:
                print("Error: Invalid magic header", file=sys.stderr)
                return 1
            version = struct.unpack("!H", raw[4:6])[0]
            if version != FORMAT_V1:
                print(f"Error: Unsupported version {version}", file=sys.stderr)
                return 1
            embedded_backup_id = raw[6:22].decode("utf-8", errors="replace").rstrip("\x00")
        except Exception:
            embedded_backup_id = None

        try:
            plaintext = decrypt_backup(raw, key, embedded_backup_id or args.backup_id or "")
            args.plaintext.write_bytes(plaintext)
            print(f"Decrypted: {len(plaintext)} bytes (backup_id: {embedded_backup_id or args.backup_id})")
        except Exception as exc:
            print(f"Decryption failed: {exc}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())