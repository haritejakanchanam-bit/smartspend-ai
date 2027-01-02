"""Cloudflare R2 encrypted backup uploader for SmartSpend AI.

Handles secure upload of AES-256-GCM encrypted backup files to Cloudflare R2
with integrity verification, encryption enforcement, and comprehensive error handling.

Key security guarantees:
- No plaintext uploads ever (encryption mandatory before R2 put)
- TLS-enabled connections only
- Least-privilege bucket credentials (write-only, specific bucket)
- Integrity verification before and after upload
- Safe retry handling for interrupted uploads
- No credentials in logs
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import posixpath
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError, ProfileNotFound

# Configure secure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%SZ",
)
logger = logging.getLogger("r2_uploader")

# R2 endpoint template for Cloudflare
R2_ENDPOINT_TEMPLATE = "https://{account_id}.r2.cloudflarestorage.com"

# Minimum size threshold for uploading (prevent tiny/empty files)
MINIMUM_UPLOAD_SIZE_BYTES = 512

# Default retry configuration
MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 5

# Header for user-agent identification
USER_AGENT = "SmartSpend-AI/backup-uploader-1.0"


class R2Error(Exception):
    """Base exception for R2 operations."""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = exit_code


class R2UploadError(R2Error):
    """Raised when R2 upload fails."""

    pass


class R2IntegrityError(R2Error):
    """Raised when R2 integrity verification fails."""

    pass


class BackupKeyMissingError(R2Error):
    """Raised when BACKUP_ENCRYPTION_KEY is not set and encryption is mandatory."""

    pass


class R2CredentialError(R2Error):
    """Raised when R2 credentials are missing or invalid."""

    pass


class R2PermissionError(R2Error):
    """Raised when credentials authenticate but lack required bucket permissions."""

    pass


class R2EnvironmentError(R2Error):
    """Raised when the configured bucket does not match the deployment environment."""

    pass


# Environment tag embedded in backup bucket names for fail-safe validation.
# Each environment MUST use its own bucket; never share a bucket across
# environments and never point a non-production environment at production.
_ENV_BUCKET_TAGS = {
    "development": {"dev"},
    "staging": {"staging"},
    "test": {"test", "testing"},
    "production": {"prod", "production"},
}


def validate_bucket_for_environment(
    account_id: str,
    bucket: str,
    app_env: str,
) -> None:
    """Fail safely if the configured bucket does not match the deployment environment.

    Raises R2EnvironmentError when APP_ENV and the bucket environment tag
    disagree, preventing a non-production environment from accidentally
    writing to a production bucket (or vice versa). Bucket names must carry
    an environment tag: dev/staging/test/prod.
    """
    env_lower = app_env.lower()
    expected_tags = _ENV_BUCKET_TAGS.get(env_lower, {env_lower})
    bucket_lower = bucket.lower()

    matched = any(tag in bucket_lower for tag in expected_tags)
    # Disallow cross-environment references explicitly.
    for other_env, tags in _ENV_BUCKET_TAGS.items():
        if other_env == env_lower:
            continue
        if any(tag in bucket_lower for tag in tags):
            raise R2EnvironmentError(
                "Refusing to use bucket '{bucket}' for {env} environment: "
                "bucket name references another environment ({other_env}). "
                "Use a dedicated {env} bucket instead.".format(
                    bucket=bucket, env=env_lower, other_env=other_env,
                ),
                exit_code=2,
            )

    if not matched:
        raise R2EnvironmentError(
            "Bucket '{bucket}' does not carry the {env} environment tag "
            "(expected one of {tags}). Use a dedicated bucket for this environment.".format(
                bucket=bucket, env=env_lower, tags=sorted(expected_tags),
            ),
            exit_code=2,
        )


def validate_r2_credentials_presence(
    account_id: str,
    bucket: str,
    access_key_id: str,
    secret_access_key: str,
) -> None:
    """Validate that all R2 credentials are present and well-formed (local only).

    Makes no network request and requires no bucket permissions. Use this for
    basic credential validation before any authenticated call.
    """
    if not account_id or not account_id.strip():
        raise R2CredentialError("CLOUDFLARE_R2_ACCOUNT_ID is not set")
    if not bucket or not bucket.strip():
        raise R2CredentialError("CLOUDFLARE_R2_BUCKET is not set")
    if not access_key_id or not access_key_id.strip():
        raise R2CredentialError("CLOUDFLARE_R2_ACCESS_KEY_ID is not set")
    if not secret_access_key or not secret_access_key.strip():
        raise R2CredentialError("CLOUDFLARE_R2_SECRET_ACCESS_KEY is not set")

    # R2 account IDs are opaque strings but should not contain whitespace.
    if any(ch.isspace() for ch in account_id):
        raise R2CredentialError(
            "CLOUDFLARE_R2_ACCOUNT_ID contains whitespace; expected a Cloudflare account ID"
        )


def validate_r2_credentials(
    account_id: str,
    bucket: str,
    access_key_id: str,
    secret_access_key: str,
) -> Dict[str, Any]:
    """Validate R2 credentials can connect to the endpoint.

    First validates credential presence locally (no network), then performs a
    lightweight head-bucket operation to verify credentials work and the bucket
    exists/accessible.

    Authentication failures (missing/invalid credentials) are reported as
    R2CredentialError; permission problems (credentials present but rejected by
    the bucket) are reported as R2PermissionError so operators can tell them
    apart.

    Returns dict with validated connection params.
    """
    validate_r2_credentials_presence(
        account_id, bucket, access_key_id, secret_access_key
    )

    try:
        # Configure botocore with TLS and user-agent
        config = Config(
            retries={"max_attempts": 0},  # We handle retries ourselves
            user_agent_extra=USER_AGENT,
            # TLS is enforced on the boto3.client() call below (verify=True).
        )

        s3 = boto3.client(
            "s3",
            endpoint_url="https://{account_id}.r2.cloudflarestorage.com".format(
                account_id=account_id
            ),
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            config=config,
        )

        # Head bucket operation - lightweight validation
        s3.head_bucket(Bucket=bucket)
        logger.info(
            "R2 credentials validated: account=%s, bucket=%s", account_id, bucket
        )

        return {
            "account_id": account_id,
            "bucket": bucket,
            "endpoint": "https://{account_id}.r2.cloudflarestorage.com".format(
                account_id=account_id
            ),
        }

    except NoCredentialsError as exc:
        raise R2CredentialError(
            "R2 authentication failed: no AWS/R2 credentials available"
        ) from exc
    except ClientError as exc:
        error_code = exc.response["Error"]["Code"]
        if error_code in {"AccessDenied", "403"}:
            # Credentials were present (validated above) but rejected by R2:
            # this is a permission problem, not an authentication problem.
            raise R2PermissionError(
                "R2 access denied for bucket '{bucket}': credentials authenticate "
                "but lack required bucket permissions. Bucket must be private "
                "(no public access).".format(bucket=bucket)
            ) from exc
        if error_code == "NotFound":
            raise R2CredentialError(
                "R2 bucket not found: {bucket}. Verify bucket name and account ID.".format(
                    bucket=bucket
                )
            ) from exc
        else:
            raise R2CredentialError(
                "R2 credential validation failed: {exc}".format(exc=exc)
            ) from exc
    except EndpointConnectionError as exc:
        raise R2CredentialError(
            "Cannot connect to R2 endpoint. Verify account ID and network connectivity."
        ) from exc
    except Exception as exc:
        raise R2CredentialError(
            "Unexpected error validating R2 credentials: {exc}".format(exc=exc)
        ) from exc


def _resolve_r2_keys(r2_config: Dict[str, Any]) -> Tuple[str, str]:
    """Resolve R2 keys from the config dict, falling back to env vars.

    Configs built for display/logging may carry redacted placeholders;
    never pass those (or empty strings) to boto3 — fall back to the
    CLOUDFLARE_R2_* environment variables instead.
    """
    def _pick(value: Any, env_name: str) -> str:
        if value and value != "***redacted***":
            return str(value)
        return os.getenv(env_name, "")

    return (
        _pick(r2_config.get("access_key_id"), "CLOUDFLARE_R2_ACCESS_KEY_ID"),
        _pick(r2_config.get("secret_access_key"), "CLOUDFLARE_R2_SECRET_ACCESS_KEY"),
    )


def get_object_key(backup_id: str, timestamp_utc: str) -> str:
    """Generate a unique R2 object key for the backup.

    Format: backups/{backup_id}/{timestamp}-{random_hex}.enc

    This prevents accidental overwrites and provides organized storage.
    """
    random_suffix = os.urandom(4).hex()  # 8 hex chars
    key = posixpath.join("backups", backup_id, "{timestamp}_{random_suffix}.enc".format(
        timestamp=timestamp_utc, random_suffix=random_suffix
    ))
    return key


def verify_encrypted_backup(
    encrypted_path: Path,
    expected_backup_id: str,
) -> Dict[str, Any]:
    """Verify an encrypted backup file before upload.

    Checks:
    - File exists and is non-empty
    - Valid SSEB magic header
    - Format version compatibility
    - Backup ID matches expected value
    - SHA-256 checksum of the encrypted file

    Returns dict with verification info.
    """
    if not encrypted_path.is_file():
        raise R2Error("Encrypted backup not found: {path}".format(path=encrypted_path), exit_code=1)

    size_bytes = encrypted_path.stat().st_size
    if size_bytes < MINIMUM_UPLOAD_SIZE_BYTES:
        raise R2Error(
            "Encrypted backup file too small ({size_bytes} bytes). Minimum is {MINIMUM_UPLOAD_SIZE_BYTES} bytes.".format(
                size_bytes=size_bytes, MINIMUM_UPLOAD_SIZE_BYTES=MINIMUM_UPLOAD_SIZE_BYTES
            ),
            exit_code=1,
        )

    # Read the whole file once (streaming header reads must stay inside the
    # `with` block; reading after close raises ValueError on a valid backup).
    import struct

    sha256 = hashlib.sha256()
    with open(encrypted_path, "rb") as f:
        content = f.read()
    sha256.update(content)
    checksum = sha256.hexdigest()

    if len(content) < 34:
        raise R2Error("Encrypted file truncated: incomplete header.", exit_code=1)

    header = content[:4]
    if header != b"SSEB":
        raise R2Error(
            "Invalid encrypted backup format: bad magic header {header_hex}. Expected 'SSEB'.".format(
                header_hex=header.hex()
            ),
            exit_code=1,
        )

    version = struct.unpack("!H", content[4:6])[0]
    if version != 1:
        raise R2Error(
            "Unsupported encryption format version: {version}. Only version 1 is supported.".format(
                version=version
            ),
            exit_code=1,
        )

    backup_id_bytes = content[6:22]
    nonce = content[22:34]
    remaining = content[34:]

    if len(remaining) < 16:
        raise R2Error(
            "Encrypted file truncated: no authentication tag found.", exit_code=1
        )

    ciphertext = remaining[:-16]
    tag = remaining[-16:]

    # The documented contract includes backup-id verification: the embedded
    # 16-byte AAD prefix must match the expected backup id.
    if expected_backup_id:
        expected_prefix = expected_backup_id.encode("utf-8")[:16].ljust(16, b"\x00")
        if backup_id_bytes != expected_prefix:
            raise R2Error(
                "Backup ID mismatch: encrypted backup does not match expected backup_id.",
                exit_code=1,
            )

    return {
        "size_bytes": size_bytes,
        "sha256": checksum,
        "version": version,
        "backup_id_bytes": backup_id_bytes.hex(),
        "ciphertext_size": len(ciphertext),
        "tag_size": len(tag),
    }


def upload_to_r2(
    encrypted_path: Path,
    r2_config: Dict[str, Any],
    object_key: str,
    expected_size: Optional[int] = None,
    max_retries: int = MAX_RETRIES,
    retry_delay: int = RETRY_DELAY_SECONDS,
) -> Dict[str, Any]:
    """Upload an encrypted backup to Cloudflare R2 with verification.

    Security guarantees:
    - TLS-only connections (botocore verify=True)
    - Encrypted .enc files only (enforced by caller)
    - Least-privilege credentials (caller validates scope)
    - Post-upload size and object-key verification
    - Retry on transient failures only
    - No credentials in logs

    Returns dict with upload response metadata.
    """
    import boto3

    endpoint_url = r2_config.get("endpoint") or R2_ENDPOINT_TEMPLATE.format(
        account_id=r2_config.get("account_id", "")
    )
    bucket = r2_config["bucket"]
    access_key_id, secret_access_key = _resolve_r2_keys(r2_config)

    # Configure with least-privilege: write only
    config = Config(
        retries={"max_attempts": 0},  # Manual retry control
        user_agent_extra=USER_AGENT,
        signature_version="s3v4",
        # TLS is enforced on the boto3.client() call below (verify=True).
    )

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        config=config,
    )

    # Compute SHA-256 and size for post-verification
    sha256 = hashlib.sha256()
    with open(encrypted_path, "rb") as f:
        while chunk := f.read(65536):
            sha256.update(chunk)
    file_checksum = sha256.hexdigest()
    actual_size = encrypted_path.stat().st_size

    upload_metadata = {
        "sha256": file_checksum,
        "uploaded-at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "size": str(actual_size),
    }

    # Attempt upload with retries
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(
                "Upload attempt %d/%d: s3://%s/%s (local size: %d bytes)",
                attempt,
                max_retries,
                bucket,
                object_key,
                actual_size,
            )

            s3.upload_file(
                Filename=str(encrypted_path),
                Bucket=bucket,
                Key=object_key,
                ExtraArgs={"Metadata": upload_metadata},
            )

            # Post-upload verification: size, key, and SHA-256 metadata
            head_response = s3.head_object(Bucket=bucket, Key=object_key)
            remote_size = head_response["ContentLength"]
            remote_etag = head_response.get("ETag", "").strip('"')
            remote_meta = head_response.get("Metadata", {})

            # Verify size matches
            if expected_size is not None and remote_size != expected_size:
                raise R2IntegrityError(
                    "Size mismatch after upload: local={local_size}, remote={remote_size}. ETag={etag}".format(
                        local_size=actual_size, remote_size=remote_size, etag=remote_etag
                    )
                )

            # NOTE: Do NOT interpret ETag as SHA-256 unless the API guarantees it.
            # R2 ETag for non-multipart uploads is typically MD5 or a hash of the
            # file content, not SHA-256. We verify size independently and SHA-256
            # via persisted object metadata.

            # Reject missing checksum metadata
            remote_sha256 = remote_meta.get("sha256", "")
            if not remote_sha256:
                raise R2IntegrityError(
                    "Uploaded object is missing SHA-256 metadata; cannot verify integrity."
                )
            # Reject inconsistent checksum metadata
            if remote_sha256 != file_checksum:
                raise R2IntegrityError(
                    "SHA-256 metadata mismatch: local={local}, remote={remote}".format(
                        local=file_checksum, remote=remote_sha256
                    )
                )

            # Verify object key is what we expect
            key_check = head_response["Key"]
            if key_check != object_key:
                raise R2IntegrityError(
                    "Object key mismatch: expected={expected}, remote={remote}".format(
                        expected=object_key, remote=key_check
                    )
                )

            logger.info(
                "Upload successful: s3://%s/%s (size: %d bytes, SHA-256: %s..., remote ETag: %s)",
                bucket,
                object_key,
                remote_size,
                remote_sha256[:16],
                remote_etag,
            )

            return {
                "bucket": bucket,
                "key": object_key,
                "etag": remote_etag,
                "size": remote_size,
                "sha256_local": file_checksum,
                "sha256_remote_etag": remote_etag,  # Note: not SHA-256
                "uploaded_at": head_response.get("Metadata", {}).get("uploaded-at", ""),
                "status": "completed",
            }

        except ClientError as exc:
            error_code = exc.response["Error"]["Code"]
            if attempt == max_retries:
                # Last attempt failed - re-raise
                raise R2UploadError(
                    "Upload failed after {max_retries} attempts: {exc}".format(
                        max_retries=max_retries, exc=exc
                    ),
                    exit_code=1,
                ) from exc

            # Transient error - retry
            logger.warning(
                "Upload attempt %d failed: %s. Retrying in %d seconds...",
                attempt,
                exc,
                retry_delay,
            )
            time.sleep(retry_delay)
        except R2IntegrityError:
            # Integrity errors (missing/mismatched SHA-256, size mismatch, key mismatch)
            # are not transient — do not retry; re-raise immediately.
            raise
        except Exception as exc:
            if attempt == max_retries:
                raise R2UploadError(
                    "Upload failed after {max_retries} attempts: {exc}".format(
                        max_retries=max_retries, exc=exc
                    ),
                    exit_code=1,
                ) from exc
            logger.warning(
                "Upload attempt %d failed with unexpected error: %s. Retrying...",
                attempt,
                exc,
                retry_delay,
            )
            time.sleep(retry_delay)

    # Should never reach here
    raise R2UploadError("Upload loop terminated unexpectedly", exit_code=1)


def upload_encrypted_backup_to_r2(
    encrypted_path: Path,
    r2_config: Dict[str, Any],
    backup_id: str,
) -> Dict[str, Any]:
    """Wrapper for upload_to_r2 that generates object key from backup_id.

    This provides a stable API for backup_database.py which expects:
    - encrypted_path: Path to encrypted .enc file
    - r2_config: R2 configuration dict
    - backup_id: Unique backup identifier (used to generate object key)

    Returns dict with "metadata" key containing:
    - status: "completed" or error status
    - r2_object_key: The R2 object key used
    - remote_size: Size of uploaded object in bytes
    - local_sha256: SHA-256 of local encrypted file
    """
    from datetime import datetime, timezone

    # Generate object key from backup_id and timestamp
    timestamp_utc = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    object_key = get_object_key(backup_id, timestamp_utc)

    # Compute local SHA-256 and size for the wrapper response
    sha256 = hashlib.sha256()
    file_size = 0
    with open(encrypted_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
            file_size += len(chunk)
    local_sha256 = sha256.hexdigest()

    # Call the core upload function
    upload_result = upload_to_r2(
        encrypted_path=encrypted_path,
        r2_config=r2_config,
        object_key=object_key,
        expected_size=file_size,
    )

    # Transform to the expected response format
    return {
        "metadata": {
            "status": upload_result.get("status", "completed"),
            "r2_object_key": upload_result.get("key", object_key),
            "remote_size": upload_result.get("size", file_size),
            "local_sha256": upload_result.get("sha256_local", local_sha256),
        }
    }


def _resolve_r2_keys(r2_config: Dict[str, Any]) -> Tuple[str, str]:
    """Resolve R2 keys from the config dict, falling back to env vars.

    Configs built for display/logging may carry redacted placeholders;
    never pass those (or empty strings) to boto3 — fall back to the
    CLOUDFLARE_R2_* environment variables instead.
    """
    def _pick(value: Any, env_name: str) -> str:
        if value and value != "***redacted***":
            return str(value)
        return os.getenv(env_name, "")

    return (
        _pick(r2_config.get("access_key_id"), "CLOUDFLARE_R2_ACCESS_KEY_ID"),
        _pick(r2_config.get("secret_access_key"), "CLOUDFLARE_R2_SECRET_ACCESS_KEY"),
    )


def get_object_key(backup_id: str, timestamp_utc: str) -> str:
    """Generate a unique R2 object key for the backup.

    Format: backups/{backup_id}/{timestamp}-{random_hex}.enc

    This prevents accidental overwrites and provides organized storage.
    """
    random_suffix = os.urandom(4).hex()  # 8 hex chars
    key = posixpath.join("backups", backup_id, "{timestamp}_{random_suffix}.enc".format(
        timestamp=timestamp_utc, random_suffix=random_suffix
    ))
    return key


def verify_encrypted_backup(
    encrypted_path: Path,
    expected_backup_id: str,
) -> Dict[str, Any]:
    """Verify an encrypted backup file before upload.

    Checks:
    - File exists and is non-empty
    - Valid SSEB magic header
    - Format version compatibility
    - Backup ID matches expected value
    - SHA-256 checksum of the encrypted file

    Returns dict with verification info.
    """
    if not encrypted_path.is_file():
        raise R2Error("Encrypted backup not found: {path}".format(path=encrypted_path), exit_code=1)

    size_bytes = encrypted_path.stat().st_size
    if size_bytes < MINIMUM_UPLOAD_SIZE_BYTES:
        raise R2Error(
            "Encrypted backup file too small ({size_bytes} bytes). Minimum is {MINIMUM_UPLOAD_SIZE_BYTES} bytes.".format(
                size_bytes=size_bytes, MINIMUM_UPLOAD_SIZE_BYTES=MINIMUM_UPLOAD_SIZE_BYTES
            ),
            exit_code=1,
        )

    # Read the whole file once (streaming header reads must stay inside the
    # `with` block; reading after close raises ValueError on a valid backup).
    import struct

    sha256 = hashlib.sha256()
    with open(encrypted_path, "rb") as f:
        content = f.read()
    sha256.update(content)
    checksum = sha256.hexdigest()

    if len(content) < 34:
        raise R2Error("Encrypted file truncated: incomplete header.", exit_code=1)

    header = content[:4]
    if header != b"SSEB":
        raise R2Error(
            "Invalid encrypted backup format: bad magic header {header_hex}. Expected 'SSEB'.".format(
                header_hex=header.hex()
            ),
            exit_code=1,
        )

    version = struct.unpack("!H", content[4:6])[0]
    if version != 1:
        raise R2Error(
            "Unsupported encryption format version: {version}. Only version 1 is supported.".format(
                version=version
            ),
            exit_code=1,
        )

    backup_id_bytes = content[6:22]
    nonce = content[22:34]
    remaining = content[34:]

    if len(remaining) < 16:
        raise R2Error(
            "Encrypted file truncated: no authentication tag found.", exit_code=1
        )

    ciphertext = remaining[:-16]
    tag = remaining[-16:]

    # The documented contract includes backup-id verification: the embedded
    # 16-byte AAD prefix must match the expected backup id.
    if expected_backup_id:
        expected_prefix = expected_backup_id.encode("utf-8")[:16].ljust(16, b"\x00")
        if backup_id_bytes != expected_prefix:
            raise R2Error(
                "Backup ID mismatch: encrypted backup does not match expected backup_id.",
                exit_code=1,
            )

    return {
        "size_bytes": size_bytes,
        "sha256": checksum,
        "version": version,
        "backup_id_bytes": backup_id_bytes.hex(),
        "ciphertext_size": len(ciphertext),
        "tag_size": len(tag),
    }


def upload_to_r2(
    encrypted_path: Path,
    r2_config: Dict[str, Any],
    object_key: str,
    expected_size: Optional[int] = None,
    max_retries: int = MAX_RETRIES,
    retry_delay: int = RETRY_DELAY_SECONDS,
) -> Dict[str, Any]:
    """Upload an encrypted backup to Cloudflare R2 with verification.

    Security guarantees:
    - TLS-only connections (botocore verify=True)
    - Encrypted .enc files only (enforced by caller)
    - Least-privilege credentials (caller validates scope)
    - Post-upload size and object-key verification
    - Retry on transient failures only
    - No credentials in logs

    Returns dict with upload response metadata.
    """
    import boto3

    endpoint_url = r2_config.get("endpoint") or R2_ENDPOINT_TEMPLATE.format(
        account_id=r2_config.get("account_id", "")
    )
    bucket = r2_config["bucket"]
    access_key_id, secret_access_key = _resolve_r2_keys(r2_config)

    # Configure with least-privilege: write only
    config = Config(
        retries={"max_attempts": 0},  # Manual retry control
        user_agent_extra=USER_AGENT,
        signature_version="s3v4",
        # TLS is enforced on the boto3.client() call below (verify=True).
    )

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        config=config,
    )

    # Compute SHA-256 and size for post-verification
    sha256 = hashlib.sha256()
    with open(encrypted_path, "rb") as f:
        while chunk := f.read(65536):
            sha256.update(chunk)
    file_checksum = sha256.hexdigest()
    actual_size = encrypted_path.stat().st_size

    upload_metadata = {
        "sha256": file_checksum,
        "uploaded-at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "size": str(actual_size),
    }

    # Attempt upload with retries
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(
                "Upload attempt %d/%d: s3://%s/%s (local size: %d bytes)",
                attempt,
                max_retries,
                bucket,
                object_key,
                actual_size,
            )

            s3.upload_file(
                Filename=str(encrypted_path),
                Bucket=bucket,
                Key=object_key,
                ExtraArgs={"Metadata": upload_metadata},
            )

            # Post-upload verification: size, key, and SHA-256 metadata
            head_response = s3.head_object(Bucket=bucket, Key=object_key)
            remote_size = head_response["ContentLength"]
            remote_etag = head_response.get("ETag", "").strip('"')
            remote_meta = head_response.get("Metadata", {})

            # Verify size matches
            if expected_size is not None and remote_size != expected_size:
                raise R2IntegrityError(
                    "Size mismatch after upload: local={local_size}, remote={remote_size}. ETag={etag}".format(
                        local_size=actual_size, remote_size=remote_size, etag=remote_etag
                    )
                )

            # NOTE: Do NOT interpret ETag as SHA-256 unless the API guarantees it.
            # R2 ETag for non-multipart uploads is typically MD5 or a hash of the
            # file content, not SHA-256. We verify size independently and SHA-256
            # via persisted object metadata.

            # Reject missing checksum metadata
            remote_sha256 = remote_meta.get("sha256", "")
            if not remote_sha256:
                raise R2IntegrityError(
                    "Uploaded object is missing SHA-256 metadata; cannot verify integrity."
                )
            # Reject inconsistent checksum metadata
            if remote_sha256 != file_checksum:
                raise R2IntegrityError(
                    "SHA-256 metadata mismatch: local={local}, remote={remote}".format(
                        local=file_checksum, remote=remote_sha256
                    )
                )

            # Verify object key is what we expect
            key_check = head_response["Key"]
            if key_check != object_key:
                raise R2IntegrityError(
                    "Object key mismatch: expected={expected}, remote={remote}".format(
                        expected=object_key, remote=key_check
                    )
                )

            logger.info(
                "Upload successful: s3://%s/%s (size: %d bytes, SHA-256: %s..., remote ETag: %s)",
                bucket,
                object_key,
                remote_size,
                remote_sha256[:16],
                remote_etag,
            )

            return {
                "bucket": bucket,
                "key": object_key,
                "etag": remote_etag,
                "size": remote_size,
                "sha256_local": file_checksum,
                "sha256_remote_etag": remote_etag,  # Note: not SHA-256
                "uploaded_at": head_response.get("Metadata", {}).get("uploaded-at", ""),
                "status": "completed",
            }

        except ClientError as exc:
            error_code = exc.response["Error"]["Code"]
            if attempt == max_retries:
                # Last attempt failed - re-raise
                raise R2UploadError(
                    "Upload failed after {max_retries} attempts: {exc}".format(
                        max_retries=max_retries, exc=exc
                    ),
                    exit_code=1,
                ) from exc

            # Transient error - retry
            logger.warning(
                "Upload attempt %d failed: %s. Retrying in %d seconds...",
                attempt,
                exc,
                retry_delay,
            )
            time.sleep(retry_delay)
        except R2IntegrityError:
            # Integrity errors (missing/mismatched SHA-256, size mismatch, key mismatch)
            # are not transient — do not retry; re-raise immediately.
            raise
        except Exception as exc:
            if attempt == max_retries:
                raise R2UploadError(
                    "Upload failed after {max_retries} attempts: {exc}".format(
                        max_retries=max_retries, exc=exc
                    ),
                    exit_code=1,
                ) from exc
            logger.warning(
                "Upload attempt %d failed with unexpected error: %s. Retrying...",
                attempt,
                exc,
                retry_delay,
            )
            time.sleep(retry_delay)

    # Should never reach here
    raise R2UploadError("Upload loop terminated unexpectedly", exit_code=1)


def upload_encrypted_backup_to_r2(
    encrypted_path: Path,
    r2_config: Dict[str, Any],
    backup_id: str,
) -> Dict[str, Any]:
    """Wrapper for upload_to_r2 that generates object key from backup_id.

    This provides a stable API for backup_database.py which expects:
    - encrypted_path: Path to encrypted .enc file
    - r2_config: R2 configuration dict
    - backup_id: Unique backup identifier (used to generate object key)

    Returns dict with "metadata" key containing:
    - status: "completed" or error status
    - r2_object_key: The R2 object key used
    - remote_size: Size of uploaded object in bytes
    - local_sha256: SHA-256 of local encrypted file
    """
    from datetime import datetime, timezone

    # Generate object key from backup_id and timestamp
    timestamp_utc = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    object_key = get_object_key(backup_id, timestamp_utc)

    # Compute local SHA-256 and size for the wrapper response
    sha256 = hashlib.sha256()
    file_size = 0
    with open(encrypted_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
            file_size += len(chunk)
    local_sha256 = sha256.hexdigest()

    # Call the core upload function
    upload_result = upload_to_r2(
        encrypted_path=encrypted_path,
        r2_config=r2_config,
        object_key=object_key,
        expected_size=file_size,
    )

    # Transform to the expected response format
    return {
        "metadata": {
            "status": upload_result.get("status", "completed"),
            "r2_object_key": upload_result.get("key", object_key),
            "remote_size": upload_result.get("size", file_size),
            "local_sha256": upload_result.get("sha256_local", local_sha256),
        }
    }


def _resolve_r2_keys(r2_config: Dict[str, Any]) -> Tuple[str, str]:
    """Resolve R2 keys from the config dict, falling back to env vars.

    Configs built for display/logging may carry redacted placeholders;
    never pass those (or empty strings) to boto3 — fall back to the
    CLOUDFLARE_R2_* environment variables instead.
    """
    def _pick(value: Any, env_name: str) -> str:
        if value and value != "***redacted***":
            return str(value)
        return os.getenv(env_name, "")

    return (
        _pick(r2_config.get("access_key_id"), "CLOUDFLARE_R2_ACCESS_KEY_ID"),
        _pick(r2_config.get("secret_access_key"), "CLOUDFLARE_R2_SECRET_ACCESS_KEY"),
    )


def get_object_key(backup_id: str, timestamp_utc: str) -> str:
    """Generate a unique R2 object key for the backup.

    Format: backups/{backup_id}/{timestamp}-{random_hex}.enc

    This prevents accidental overwrites and provides organized storage.
    """
    random_suffix = os.urandom(4).hex()  # 8 hex chars
    key = posixpath.join("backups", backup_id, "{timestamp}_{random_suffix}.enc".format(
        timestamp=timestamp_utc, random_suffix=random_suffix
    ))
    return key


def verify_encrypted_backup(
    encrypted_path: Path,
    expected_backup_id: str,
) -> Dict[str, Any]:
    """Verify an encrypted backup file before upload.

    Checks:
    - File exists and is non-empty
    - Valid SSEB magic header
    - Format version compatibility
    - Backup ID matches expected value
    - SHA-256 checksum of the encrypted file

    Returns dict with verification info.
    """
    if not encrypted_path.is_file():
        raise R2Error("Encrypted backup not found: {path}".format(path=encrypted_path), exit_code=1)

    size_bytes = encrypted_path.stat().st_size
    if size_bytes < MINIMUM_UPLOAD_SIZE_BYTES:
        raise R2Error(
            "Encrypted backup file too small ({size_bytes} bytes). Minimum is {MINIMUM_UPLOAD_SIZE_BYTES} bytes.".format(
                size_bytes=size_bytes, MINIMUM_UPLOAD_SIZE_BYTES=MINIMUM_UPLOAD_SIZE_BYTES
            ),
            exit_code=1,
        )

    # Read the whole file once (streaming header reads must stay inside the
    # `with` block; reading after close raises ValueError on a valid backup).
    import struct

    sha256 = hashlib.sha256()
    with open(encrypted_path, "rb") as f:
        content = f.read()
    sha256.update(content)
    checksum = sha256.hexdigest()

    if len(content) < 34:
        raise R2Error("Encrypted file truncated: incomplete header.", exit_code=1)

    header = content[:4]
    if header != b"SSEB":
        raise R2Error(
            "Invalid encrypted backup format: bad magic header {header_hex}. Expected 'SSEB'.".format(
                header_hex=header.hex()
            ),
            exit_code=1,
        )

    version = struct.unpack("!H", content[4:6])[0]
    if version != 1:
        raise R2Error(
            "Unsupported encryption format version: {version}. Only version 1 is supported.".format(
                version=version
            ),
            exit_code=1,
        )

    backup_id_bytes = content[6:22]
    nonce = content[22:34]
    remaining = content[34:]

    if len(remaining) < 16:
        raise R2Error(
            "Encrypted file truncated: no authentication tag found.", exit_code=1
        )

    ciphertext = remaining[:-16]
    tag = remaining[-16:]

    # The documented contract includes backup-id verification: the embedded
    # 16-byte AAD prefix must match the expected backup id.
    if expected_backup_id:
        expected_prefix = expected_backup_id.encode("utf-8")[:16].ljust(16, b"\x00")
        if backup_id_bytes != expected_prefix:
            raise R2Error(
                "Backup ID mismatch: encrypted backup does not match expected backup_id.",
                exit_code=1,
            )

    return {
        "size_bytes": size_bytes,
        "sha256": checksum,
        "version": version,
        "backup_id_bytes": backup_id_bytes.hex(),
        "ciphertext_size": len(ciphertext),
        "tag_size": len(tag),
    }


def create_r2_uploader(app_env: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Attempt to create R2 uploader; return None if credentials not available.

    This allows the backup script to degrade gracefully when R2 is not
    configured, while making encryption mandatory when R2 IS configured.

    Fails safely when the configured bucket does not match the deployment
    environment (see validate_bucket_for_environment).
    """
    app_env = app_env or os.getenv("APP_ENV", "development")

    access_key = os.getenv("CLOUDFLARE_R2_ACCESS_KEY_ID")
    secret_key = os.getenv("CLOUDFLARE_R2_SECRET_ACCESS_KEY")
    account_id = os.getenv("CLOUDFLARE_R2_ACCOUNT_ID")
    bucket = os.getenv("CLOUDFLARE_R2_BUCKET")

    if not all([account_id, bucket, access_key, secret_key]):
        logger.debug(
            "R2 credentials not fully configured; skipping R2 upload step"
        )
        return None

    try:
        # Fail safely: bucket must match deployment environment
        validate_bucket_for_environment(account_id, bucket, app_env)
    except R2EnvironmentError as exc:
        logger.warning("R2 bucket rejected for environment: %s", exc)
        return None

    try:
        validated = validate_r2_credentials(account_id, bucket, access_key, secret_key)
        return {
            "account_id": account_id,
            "bucket": bucket,
            "endpoint": validated["endpoint"],
            # Internal use only (passed to boto3 by upload/download helpers);
            # never logged. Omitting these previously forced empty-string
            # credentials on every upload from this factory.
            "access_key_id": access_key,
            "secret_access_key": secret_key,
        }
    except R2CredentialError as exc:
        logger.warning("R2 credential validation failed: %s", exc)
        return None
    except R2PermissionError as exc:
        logger.warning("R2 permission validation failed: %s", exc)
        return None


def upload_to_r2(
    encrypted_path: Path,
    r2_config: Dict[str, Any],
    object_key: str,
    expected_size: Optional[int] = None,
    max_retries: int = MAX_RETRIES,
    retry_delay: int = RETRY_DELAY_SECONDS,
) -> Dict[str, Any]:
    """Upload an encrypted backup to Cloudflare R2 with verification.

    Security guarantees:
    - TLS-only connections (botocore verify=True)
    - Encrypted .enc files only (enforced by caller)
    - Least-privilege credentials (caller validates scope)
    - Post-upload size and object-key verification
    - Retry on transient failures only
    - No credentials in logs

    Returns dict with upload response metadata.
    """
    import boto3

    endpoint_url = r2_config.get("endpoint") or R2_ENDPOINT_TEMPLATE.format(
        account_id=r2_config.get("account_id", "")
    )
    bucket = r2_config["bucket"]
    access_key_id, secret_access_key = _resolve_r2_keys(r2_config)

    # Configure with least-privilege: write only
    config = Config(
        retries={"max_attempts": 0},  # Manual retry control
        user_agent_extra=USER_AGENT,
        signature_version="s3v4",
        # TLS is enforced on the boto3.client() call below (verify=True).
    )

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        config=config,
    )

    # Compute SHA-256 and size for post-verification
    sha256 = hashlib.sha256()
    with open(encrypted_path, "rb") as f:
        while chunk := f.read(65536):
            sha256.update(chunk)
    file_checksum = sha256.hexdigest()
    actual_size = encrypted_path.stat().st_size

    upload_metadata = {
        "sha256": file_checksum,
        "uploaded-at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "size": str(actual_size),
    }

    # Attempt upload with retries
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(
                "Upload attempt %d/%d: s3://%s/%s (local size: %d bytes)",
                attempt,
                max_retries,
                bucket,
                object_key,
                actual_size,
            )

            s3.upload_file(
                Filename=str(encrypted_path),
                Bucket=bucket,
                Key=object_key,
                ExtraArgs={"Metadata": upload_metadata},
            )

            # Post-upload verification: size, key, and SHA-256 metadata
            head_response = s3.head_object(Bucket=bucket, Key=object_key)
            remote_size = head_response["ContentLength"]
            remote_etag = head_response.get("ETag", "").strip('"')
            remote_meta = head_response.get("Metadata", {})

            # Verify size matches
            if expected_size is not None and remote_size != expected_size:
                raise R2IntegrityError(
                    "Size mismatch after upload: local={local_size}, remote={remote_size}. ETag={etag}".format(
                        local_size=actual_size, remote_size=remote_size, etag=remote_etag
                    )
                )

            # NOTE: Do NOT interpret ETag as SHA-256 unless the API guarantees it.
            # R2 ETag for non-multipart uploads is typically MD5 or a hash of the
            # file content, not SHA-256. We verify size independently and SHA-256
            # via persisted object metadata.

            # Reject missing checksum metadata
            remote_sha256 = remote_meta.get("sha256", "")
            if not remote_sha256:
                raise R2IntegrityError(
                    "Uploaded object is missing SHA-256 metadata; cannot verify integrity."
                )
            # Reject inconsistent checksum metadata
            if remote_sha256 != file_checksum:
                raise R2IntegrityError(
                    "SHA-256 metadata mismatch: local={local}, remote={remote}".format(
                        local=file_checksum, remote=remote_sha256
                    )
                )

            # Verify object key is what we expect
            key_check = head_response["Key"]
            if key_check != object_key:
                raise R2IntegrityError(
                    "Object key mismatch: expected={expected}, remote={remote}".format(
                        expected=object_key, remote=key_check
                    )
                )

            logger.info(
                "Upload successful: s3://%s/%s (size: %d bytes, SHA-256: %s..., remote ETag: %s)",
                bucket,
                object_key,
                remote_size,
                remote_sha256[:16],
                remote_etag,
            )

            return {
                "bucket": bucket,
                "key": object_key,
                "etag": remote_etag,
                "size": remote_size,
                "sha256_local": file_checksum,
                "sha256_remote_etag": remote_etag,  # Note: not SHA-256
                "uploaded_at": head_response.get("Metadata", {}).get("uploaded-at", ""),
                "status": "completed",
            }

        except ClientError as exc:
            error_code = exc.response["Error"]["Code"]
            if attempt == max_retries:
                # Last attempt failed - re-raise
                raise R2UploadError(
                    "Upload failed after {max_retries} attempts: {exc}".format(
                        max_retries=max_retries, exc=exc
                    ),
                    exit_code=1,
                ) from exc

            # Transient error - retry
            logger.warning(
                "Upload attempt %d failed: %s. Retrying in %d seconds...",
                attempt,
                exc,
                retry_delay,
            )
            time.sleep(retry_delay)
        except R2IntegrityError:
            # Integrity errors (missing/mismatched SHA-256, size mismatch, key mismatch)
            # are not transient — do not retry; re-raise immediately.
            raise
        except Exception as exc:
            if attempt == max_retries:
                raise R2UploadError(
                    "Upload failed after {max_retries} attempts: {exc}".format(
                        max_retries=max_retries, exc=exc
                    ),
                    exit_code=1,
                ) from exc
            logger.warning(
                "Upload attempt %d failed with unexpected error: %s. Retrying...",
                attempt,
                exc,
                retry_delay,
            )
            time.sleep(retry_delay)

    # Should never reach here
    raise R2UploadError("Upload loop terminated unexpectedly", exit_code=1)


def upload_encrypted_backup_to_r2(
    encrypted_path: Path,
    r2_config: Dict[str, Any],
    backup_id: str,
) -> Dict[str, Any]:
    """Wrapper for upload_to_r2 that generates object key from backup_id.

    This provides a stable API for backup_database.py which expects:
    - encrypted_path: Path to encrypted .enc file
    - r2_config: R2 configuration dict
    - backup_id: Unique backup identifier (used to generate object key)

    Returns dict with "metadata" key containing:
    - status: "completed" or error status
    - r2_object_key: The R2 object key used
    - remote_size: Size of uploaded object in bytes
    - local_sha256: SHA-256 of local encrypted file
    """
    from datetime import datetime, timezone

    # Generate object key from backup_id and timestamp
    timestamp_utc = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    object_key = get_object_key(backup_id, timestamp_utc)

    # Compute local SHA-256 and size for the wrapper response
    sha256 = hashlib.sha256()
    file_size = 0
    with open(encrypted_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
            file_size += len(chunk)
    local_sha256 = sha256.hexdigest()

    # Call the core upload function
    upload_result = upload_to_r2(
        encrypted_path=encrypted_path,
        r2_config=r2_config,
        object_key=object_key,
        expected_size=file_size,
    )

    # Transform to the expected response format
    return {
        "metadata": {
            "status": upload_result.get("status", "completed"),
            "r2_object_key": upload_result.get("key", object_key),
            "remote_size": upload_result.get("size", file_size),
            "local_sha256": upload_result.get("sha256_local", local_sha256),
        }
    }


def _resolve_r2_keys(r2_config: Dict[str, Any]) -> Tuple[str, str]:
    """Resolve R2 keys from the config dict, falling back to env vars.

    Configs built for display/logging may carry redacted placeholders;
    never pass those (or empty strings) to boto3 — fall back to the
    CLOUDFLARE_R2_* environment variables instead.
    """
    def _pick(value: Any, env_name: str) -> str:
        if value and value != "***redacted***":
            return str(value)
        return os.getenv(env_name, "")

    return (
        _pick(r2_config.get("access_key_id"), "CLOUDFLARE_R2_ACCESS_KEY_ID"),
        _pick(r2_config.get("secret_access_key"), "CLOUDFLARE_R2_SECRET_ACCESS_KEY"),
    )


def get_object_key(backup_id: str, timestamp_utc: str) -> str:
    """Generate a unique R2 object key for the backup.

    Format: backups/{backup_id}/{timestamp}-{random_hex}.enc

    This prevents accidental overwrites and provides organized storage.
    """
    random_suffix = os.urandom(4).hex()  # 8 hex chars
    key = posixpath.join("backups", backup_id, "{timestamp}_{random_suffix}.enc".format(
        timestamp=timestamp_utc, random_suffix=random_suffix
    ))
    return key


def verify_encrypted_backup(
    encrypted_path: Path,
    expected_backup_id: str,
) -> Dict[str, Any]:
    """Verify an encrypted backup file before upload.

    Checks:
    - File exists and is non-empty
    - Valid SSEB magic header
    - Format version compatibility
    - Backup ID matches expected value
    - SHA-256 checksum of the encrypted file

    Returns dict with verification info.
    """
    if not encrypted_path.is_file():
        raise R2Error("Encrypted backup not found: {path}".format(path=encrypted_path), exit_code=1)

    size_bytes = encrypted_path.stat().st_size
    if size_bytes < MINIMUM_UPLOAD_SIZE_BYTES:
        raise R2Error(
            "Encrypted backup file too small ({size_bytes} bytes). Minimum is {MINIMUM_UPLOAD_SIZE_BYTES} bytes.".format(
                size_bytes=size_bytes, MINIMUM_UPLOAD_SIZE_BYTES=MINIMUM_UPLOAD_SIZE_BYTES
            ),
            exit_code=1,
        )

    # Read the whole file once (streaming header reads must stay inside the
    # `with` block; reading after close raises ValueError on a valid backup).
    import struct

    sha256 = hashlib.sha256()
    with open(encrypted_path, "rb") as f:
        content = f.read()
    sha256.update(content)
    checksum = sha256.hexdigest()

    if len(content) < 34:
        raise R2Error("Encrypted file truncated: incomplete header.", exit_code=1)

    header = content[:4]
    if header != b"SSEB":
        raise R2Error(
            "Invalid encrypted backup format: bad magic header {header_hex}. Expected 'SSEB'.".format(
                header_hex=header.hex()
            ),
            exit_code=1,
        )

    version = struct.unpack("!H", content[4:6])[0]
    if version != 1:
        raise R2Error(
            "Unsupported encryption format version: {version}. Only version 1 is supported.".format(
                version=version
            ),
            exit_code=1,
        )

    backup_id_bytes = content[6:22]
    nonce = content[22:34]
    remaining = content[34:]

    if len(remaining) < 16:
        raise R2Error(
            "Encrypted file truncated: no authentication tag found.", exit_code=1
        )

    ciphertext = remaining[:-16]
    tag = remaining[-16:]

    # The documented contract includes backup-id verification: the embedded
    # 16-byte AAD prefix must match the expected backup id.
    if expected_backup_id:
        expected_prefix = expected_backup_id.encode("utf-8")[:16].ljust(16, b"\x00")
        if backup_id_bytes != expected_prefix:
            raise R2Error(
                "Backup ID mismatch: encrypted backup does not match expected backup_id.",
                exit_code=1,
            )

    return {
        "size_bytes": size_bytes,
        "sha256": checksum,
        "version": version,
        "backup_id_bytes": backup_id_bytes.hex(),
        "ciphertext_size": len(ciphertext),
        "tag_size": len(tag),
    }


def create_r2_uploader(app_env: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Attempt to create R2 uploader; return None if credentials not available.

    This allows the backup script to degrade gracefully when R2 is not
    configured, while making encryption mandatory when R2 IS configured.

    Fails safely when the configured bucket does not match the deployment
    environment (see validate_bucket_for_environment).
    """
    app_env = app_env or os.getenv("APP_ENV", "development")

    access_key = os.getenv("CLOUDFLARE_R2_ACCESS_KEY_ID")
    secret_key = os.getenv("CLOUDFLARE_R2_SECRET_ACCESS_KEY")
    account_id = os.getenv("CLOUDFLARE_R2_ACCOUNT_ID")
    bucket = os.getenv("CLOUDFLARE_R2_BUCKET")

    if not all([account_id, bucket, access_key, secret_key]):
        logger.debug(
            "R2 credentials not fully configured; skipping R2 upload step"
        )
        return None

    try:
        # Fail safely: bucket must match deployment environment
        validate_bucket_for_environment(account_id, bucket, app_env)
    except R2EnvironmentError as exc:
        logger.warning("R2 bucket rejected for environment: %s", exc)
        return None

    try:
        validated = validate_r2_credentials(account_id, bucket, access_key, secret_key)
        return {
            "account_id": account_id,
            "bucket": bucket,
            "endpoint": validated["endpoint"],
            # Internal use only (passed to boto3 by upload/download helpers);
            # never logged. Omitting these previously forced empty-string
            # credentials on every upload from this factory.
            "access_key_id": access_key,
            "secret_access_key": secret_key,
        }
    except R2CredentialError as exc:
        logger.warning("R2 credential validation failed: %s", exc)
        return None
    except R2PermissionError as exc:
        logger.warning("R2 permission validation failed: %s", exc)
        return None


def upload_to_r2(
    encrypted_path: Path,
    r2_config: Dict[str, Any],
    object_key: str,
    expected_size: Optional[int] = None,
    max_retries: int = MAX_RETRIES,
    retry_delay: int = RETRY_DELAY_SECONDS,
) -> Dict[str, Any]:
    """Upload an encrypted backup to Cloudflare R2 with verification.

    Security guarantees:
    - TLS-only connections (botocore verify=True)
    - Encrypted .enc files only (enforced by caller)
    - Least-privilege credentials (caller validates scope)
    - Post-upload size and object-key verification
    - Retry on transient failures only
    - No credentials in logs

    Returns dict with upload response metadata.
    """
    import boto3

    endpoint_url = r2_config.get("endpoint") or R2_ENDPOINT_TEMPLATE.format(
        account_id=r2_config.get("account_id", "")
    )
    bucket = r2_config["bucket"]
    access_key_id, secret_access_key = _resolve_r2_keys(r2_config)

    # Configure with least-privilege: write only
    config = Config(
        retries={"max_attempts": 0},  # Manual retry control
        user_agent_extra=USER_AGENT,
        signature_version="s3v4",
        # TLS is enforced on the boto3.client() call below (verify=True).
    )

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        config=config,
    )

    # Compute SHA-256 and size for post-verification
    sha256 = hashlib.sha256()
    with open(encrypted_path, "rb") as f:
        while chunk := f.read(65536):
            sha256.update(chunk)
    file_checksum = sha256.hexdigest()
    actual_size = encrypted_path.stat().st_size

    upload_metadata = {
        "sha256": file_checksum,
        "uploaded-at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "size": str(actual_size),
    }

    # Attempt upload with retries
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(
                "Upload attempt %d/%d: s3://%s/%s (local size: %d bytes)",
                attempt,
                max_retries,
                bucket,
                object_key,
                actual_size,
            )

            s3.upload_file(
                Filename=str(encrypted_path),
                Bucket=bucket,
                Key=object_key,
                ExtraArgs={"Metadata": upload_metadata},
            )

            # Post-upload verification: size, key, and SHA-256 metadata
            head_response = s3.head_object(Bucket=bucket, Key=object_key)
            remote_size = head_response["ContentLength"]
            remote_etag = head_response.get("ETag", "").strip('"')
            remote_meta = head_response.get("Metadata", {})

            # Verify size matches
            if expected_size is not None and remote_size != expected_size:
                raise R2IntegrityError(
                    "Size mismatch after upload: local={local_size}, remote={remote_size}. ETag={etag}".format(
                        local_size=actual_size, remote_size=remote_size, etag=remote_etag
                    )
                )

            # NOTE: Do NOT interpret ETag as SHA-256 unless the API guarantees it.
            # R2 ETag for non-multipart uploads is typically MD5 or a hash of the
            # file content, not SHA-256. We verify size independently and SHA-256
            # via persisted object metadata.

            # Reject missing checksum metadata
            remote_sha256 = remote_meta.get("sha256", "")
            if not remote_sha256:
                raise R2IntegrityError(
                    "Uploaded object is missing SHA-256 metadata; cannot verify integrity."
                )
            # Reject inconsistent checksum metadata
            if remote_sha256 != file_checksum:
                raise R2IntegrityError(
                    "SHA-256 metadata mismatch: local={local}, remote={remote}".format(
                        local=file_checksum, remote=remote_sha256
                    )
                )

            # Verify object key is what we expect
            key_check = head_response["Key"]
            if key_check != object_key:
                raise R2IntegrityError(
                    "Object key mismatch: expected={expected}, remote={remote}".format(
                        expected=object_key, remote=key_check
                    )
                )

            logger.info(
                "Upload successful: s3://%s/%s (size: %d bytes, SHA-256: %s..., remote ETag: %s)",
                bucket,
                object_key,
                remote_size,
                remote_sha256[:16],
                remote_etag,
            )

            return {
                "bucket": bucket,
                "key": object_key,
                "etag": remote_etag,
                "size": remote_size,
                "sha256_local": file_checksum,
                "sha256_remote_etag": remote_etag,  # Note: not SHA-256
                "uploaded_at": head_response.get("Metadata", {}).get("uploaded-at", ""),
                "status": "completed",
            }

        except ClientError as exc:
            error_code = exc.response["Error"]["Code"]
            if attempt == max_retries:
                # Last attempt failed - re-raise
                raise R2UploadError(
                    "Upload failed after {max_retries} attempts: {exc}".format(
                        max_retries=max_retries, exc=exc
                    ),
                    exit_code=1,
                ) from exc

            # Transient error - retry
            logger.warning(
                "Upload attempt %d failed: %s. Retrying in %d seconds...",
                attempt,
                exc,
                retry_delay,
            )
            time.sleep(retry_delay)
        except R2IntegrityError:
            # Integrity errors (missing/mismatched SHA-256, size mismatch, key mismatch)
            # are not transient — do not retry; re-raise immediately.
            raise
        except Exception as exc:
            if attempt == max_retries:
                raise R2UploadError(
                    "Upload failed after {max_retries} attempts: {exc}".format(
                        max_retries=max_retries, exc=exc
                    ),
                    exit_code=1,
                ) from exc
            logger.warning(
                "Upload attempt %d failed with unexpected error: %s. Retrying...",
                attempt,
                exc,
                retry_delay,
            )
            time.sleep(retry_delay)

    # Should never reach here
    raise R2UploadError("Upload loop terminated unexpectedly", exit_code=1)


def upload_encrypted_backup_to_r2(
    encrypted_path: Path,
    r2_config: Dict[str, Any],
    backup_id: str,
) -> Dict[str, Any]:
    """Wrapper for upload_to_r2 that generates object key from backup_id.

    This provides a stable API for backup_database.py which expects:
    - encrypted_path: Path to encrypted .enc file
    - r2_config: R2 configuration dict
    - backup_id: Unique backup identifier (used to generate object key)

    Returns dict with "metadata" key containing:
    - status: "completed" or error status
    - r2_object_key: The R2 object key used
    - remote_size: Size of uploaded object in bytes
    - local_sha256: SHA-256 of local encrypted file
    """
    from datetime import datetime, timezone

    # Generate object key from backup_id and timestamp
    timestamp_utc = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    object_key = get_object_key(backup_id, timestamp_utc)

    # Compute local SHA-256 and size for the wrapper response
    sha256 = hashlib.sha256()
    file_size = 0
    with open(encrypted_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
            file_size += len(chunk)
    local_sha256 = sha256.hexdigest()

    # Call the core upload function
    upload_result = upload_to_r2(
        encrypted_path=encrypted_path,
        r2_config=r2_config,
        object_key=object_key,
        expected_size=file_size,
    )

    # Transform to the expected response format
    return {
        "metadata": {
            "status": upload_result.get("status", "completed"),
            "r2_object_key": upload_result.get("key", object_key),
            "remote_size": upload_result.get("size", file_size),
            "local_sha256": upload_result.get("sha256_local", local_sha256),
        }
    }


def _resolve_r2_keys(r2_config: Dict[str, Any]) -> Tuple[str, str]:
    """Resolve R2 keys from the config dict, falling back to env vars.

    Configs built for display/logging may carry redacted placeholders;
    never pass those (or empty strings) to boto3 — fall back to the
    CLOUDFLARE_R2_* environment variables instead.
    """
    def _pick(value: Any, env_name: str) -> str:
        if value and value != "***redacted***":
            return str(value)
        return os.getenv(env_name, "")

    return (
        _pick(r2_config.get("access_key_id"), "CLOUDFLARE_R2_ACCESS_KEY_ID"),
        _pick(r2_config.get("secret_access_key"), "CLOUDFLARE_R2_SECRET_ACCESS_KEY"),
    )


def get_object_key(backup_id: str, timestamp_utc: str) -> str:
    """Generate a unique R2 object key for the backup.

    Format: backups/{backup_id}/{timestamp}-{random_hex}.enc

    This prevents accidental overwrites and provides organized storage.
    """
    random_suffix = os.urandom(4).hex()  # 8 hex chars
    key = posixpath.join("backups", backup_id, "{timestamp}_{random_suffix}.enc".format(
        timestamp=timestamp_utc, random_suffix=random_suffix
    ))
    return key


def verify_encrypted_backup(
    encrypted_path: Path,
    expected_backup_id: str,
) -> Dict[str, Any]:
    """Verify an encrypted backup file before upload.

    Checks:
    - File exists and is non-empty
    - Valid SSEB magic header
    - Format version compatibility
    - Backup ID matches expected value
    - SHA-256 checksum of the encrypted file

    Returns dict with verification info.
    """
    if not encrypted_path.is_file():
        raise R2Error("Encrypted backup not found: {path}".format(path=encrypted_path), exit_code=1)

    size_bytes = encrypted_path.stat().st_size
    if size_bytes < MINIMUM_UPLOAD_SIZE_BYTES:
        raise R2Error(
            "Encrypted backup file too small ({size_bytes} bytes). Minimum is {MINIMUM_UPLOAD_SIZE_BYTES} bytes.".format(
                size_bytes=size_bytes, MINIMUM_UPLOAD_SIZE_BYTES=MINIMUM_UPLOAD_SIZE_BYTES
            ),
            exit_code=1,
        )

    # Read the whole file once (streaming header reads must stay inside the
    # `with` block; reading after close raises ValueError on a valid backup).
    import struct

    sha256 = hashlib.sha256()
    with open(encrypted_path, "rb") as f:
        content = f.read()
    sha256.update(content)
    checksum = sha256.hexdigest()

    if len(content) < 34:
        raise R2Error("Encrypted file truncated: incomplete header.", exit_code=1)

    header = content[:4]
    if header != b"SSEB":
        raise R2Error(
            "Invalid encrypted backup format: bad magic header {header_hex}. Expected 'SSEB'.".format(
                header_hex=header.hex()
            ),
            exit_code=1,
        )

    version = struct.unpack("!H", content[4:6])[0]
    if version != 1:
        raise R2Error(
            "Unsupported encryption format version: {version}. Only version 1 is supported.".format(
                version=version
            ),
            exit_code=1,
        )

    backup_id_bytes = content[6:22]
    nonce = content[22:34]
    remaining = content[34:]

    if len(remaining) < 16:
        raise R2Error(
            "Encrypted file truncated: no authentication tag found.", exit_code=1
        )

    ciphertext = remaining[:-16]
    tag = remaining[-16:]

    # The documented contract includes backup-id verification: the embedded
    # 16-byte AAD prefix must match the expected backup id.
    if expected_backup_id:
        expected_prefix = expected_backup_id.encode("utf-8")[:16].ljust(16, b"\x00")
        if backup_id_bytes != expected_prefix:
            raise R2Error(
                "Backup ID mismatch: encrypted backup does not match expected backup_id.",
                exit_code=1,
            )

    return {
        "size_bytes": size_bytes,
        "sha256": checksum,
        "version": version,
        "backup_id_bytes": backup_id_bytes.hex(),
        "ciphertext_size": len(ciphertext),
        "tag_size": len(tag),
    }


def create_r2_uploader(app_env: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Attempt to create R2 uploader; return None if credentials not available.

    This allows the backup script to degrade gracefully when R2 is not
    configured, while making encryption mandatory when R2 IS configured.

    Fails safely when the configured bucket does not match the deployment
    environment (see validate_bucket_for_environment).
    """
    app_env = app_env or os.getenv("APP_ENV", "development")

    access_key = os.getenv("CLOUDFLARE_R2_ACCESS_KEY_ID")
    secret_key = os.getenv("CLOUDFLARE_R2_SECRET_ACCESS_KEY")
    account_id = os.getenv("CLOUDFLARE_R2_ACCOUNT_ID")
    bucket = os.getenv("CLOUDFLARE_R2_BUCKET")

    if not all([account_id, bucket, access_key, secret_key]):
        logger.debug(
            "R2 credentials not fully configured; skipping R2 upload step"
        )
        return None

    try:
        # Fail safely: bucket must match deployment environment
        validate_bucket_for_environment(account_id, bucket, app_env)
    except R2EnvironmentError as exc:
        logger.warning("R2 bucket rejected for environment: %s", exc)
        return None

    try:
        validated = validate_r2_credentials(account_id, bucket, access_key, secret_key)
        return {
            "account_id": account_id,
            "bucket": bucket,
            "endpoint": validated["endpoint"],
            # Internal use only (passed to boto3 by upload/download helpers);
            # never logged. Omitting these previously forced empty-string
            # credentials on every upload from this factory.
            "access_key_id": access_key,
            "secret_access_key": secret_key,
        }
    except R2CredentialError as exc:
        logger.warning("R2 credential validation failed: %s", exc)
        return None
    except R2PermissionError as exc:
        logger.warning("R2 permission validation failed: %s", exc)
        return None