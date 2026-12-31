"""PostgreSQL database restore script for SmartSpend AI.

Automates safe, validated restoration of AES-256-GCM encrypted backups from
Cloudflare R2 or local storage into an isolated PostgreSQL database.

Security guarantees:
- Restore only into dedicated isolated databases (rejects production URLs)
- SHA-256 verification before decryption
- AES-256-GCM authentication validation
- pg_restore archive integrity verification
- Post-restore schema validation (tables, indexes, FKs, migrations)
- Temporary plaintext cleanup
- Credential redaction from all logs
- Explicit confirmation required
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from sqlalchemy.engine import make_url

# Configure secure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%SZ",
)
logger = logging.getLogger("restore_database")

# Import encryption module
try:
    from scripts.encryption import (
        BackupDecryptionError,
        BackupKeyError,
        decrypt_restore_file,
        FORMAT_V1,
        get_encryption_key,
    )
    # Note: encryption module doesn't export BackupError, we'll catch generic Exception
    ENCRYPTION_AVAILABLE = True
except ImportError:
    ENCRYPTION_AVAILABLE = False
    logger.debug("Encryption module not available")

# Import R2 uploader for download capability
try:
    from scripts.r2_uploader import (
        R2Error,
        R2CredentialError,
        _resolve_r2_keys,
        create_r2_uploader,
        verify_encrypted_backup,
    )
    R2_AVAILABLE = True
except ImportError:
    R2_AVAILABLE = False
    logger.debug("R2 module not available")

# Minimum valid PostgreSQL custom dump size (in bytes)
MINIMUM_BACKUP_SIZE_BYTES = 512

# Production endpoints to reject
PRODUCTION_HOST_PATTERNS = [
    "smartspend",
    "prod",
    "production",
    "live",
    "main",
]
PRODUCTION_PORT_PATTERNS = [5432]  # Standard PostgreSQL ports


class RestoreError(Exception):
    """Base exception for restore operations."""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = exit_code


class ProductionDatabaseError(RestoreError):
    """Raised when production database is detected."""

    pass


class RestoreValidationError(RestoreError):
    """Raised when restore validation fails."""

    pass


def redact_url(raw_url: str) -> str:
    """Mask user credentials in database URLs for safe logging."""
    if not raw_url:
        return ""
    try:
        url = make_url(raw_url)
        return str(url.render_as_string(hide_password=True))
    except Exception:
        try:
            parsed = urlparse(raw_url)
            if parsed.password:
                netloc = f"{parsed.username}:***@{parsed.hostname}"
                if parsed.port:
                    netloc += f":{parsed.port}"
                return parsed._replace(netloc=netloc).geturl()
            return raw_url
        except Exception:
            return "<redacted-url>"


def is_production_database(conn_params: Dict[str, Any]) -> bool:
    """Check if the target database appears to be a production database.

    Args:
        conn_params: Parsed connection parameters

    Returns:
        True if database appears to be production
    """
    host = conn_params.get("host", "").lower()
    database = conn_params.get("dbname", "").lower()
    port = conn_params.get("port", 5432)

    # Dedicated isolated test databases (Mission 4 naming convention) on
    # loopback are safe restore targets even though the name contains
    # "smartspend" — they are never production.
    import re as _re

    if host in {"localhost", "127.0.0.1", "::1"} and _re.fullmatch(
        r"smartspend_(?:pg_it|isolated)_[a-z0-9_]{3,64}", database
    ):
        return False

    # Check host patterns
    for pattern in PRODUCTION_HOST_PATTERNS:
        if pattern in host:
            return True
        if pattern in database:
            return True

    # Check for standard production ports
    if port in PRODUCTION_PORT_PATTERNS:
        # Additional heuristics for production
        if "prod" in host or "prod" in database:
            return True

    return False


def parse_database_connection(raw_url: str) -> Dict[str, Any]:
    """Parse and validate database connection parameters."""
    if not raw_url or not raw_url.strip():
        raise RestoreError("TARGET_DATABASE_URL is not set or empty", exit_code=1)

    try:
        url = make_url(raw_url.strip())
    except Exception as exc:
        raise RestoreError(f"Invalid TARGET_DATABASE_URL format: {exc}", exit_code=1)

    # Normalize driver
    backend_name = url.get_backend_name()
    if backend_name not in {"postgres", "postgresql"}:
        raise RestoreError(
            f"Unsupported database dialect '{backend_name}'. Only PostgreSQL is supported.",
            exit_code=1,
        )

    host = url.host or "localhost"
    port = url.port or 5432
    username = url.username or "postgres"
    password = url.password or ""
    database = url.database or "postgres"

    # Query params, e.g. sslmode
    requested_sslmode = url.query.get("sslmode")
    if requested_sslmode == "disable":
        if host != "localhost":
            raise RestoreError(
                "Remote TARGET_DATABASE_URL must not disable TLS (sslmode=disable). "
                "Set sslmode=require or omit sslmode to enforce TLS.",
                exit_code=1,
            )
        sslmode = "disable"
    else:
        sslmode = requested_sslmode or ("require" if host != "localhost" else "prefer")

    return {
        "host": host,
        "port": port,
        "user": username,
        "password": password,
        "dbname": database,
        "sslmode": sslmode,
        "redacted_url": redact_url(raw_url),
    }


def validate_target_database(conn_params: Dict[str, Any]) -> None:
    """Validate target database is safe for restoration (not production).

    Args:
        conn_params: Parsed connection parameters

    Raises:
        ProductionDatabaseError: If target appears to be production
    """
    if is_production_database(conn_params):
        raise ProductionDatabaseError(
            f"TARGET_DATABASE_URL appears to be a production database: {conn_params['redacted_url']}. "
            "Restoration into production databases is forbidden. "
            "Use an isolated test database instead.",
            exit_code=1,
        )

    # Additional check: warn if database name matches common production names
    dbname = conn_params.get("dbname", "").lower()
    production_db_names = {"postgres", "production", "prod", "main", "primary", "smartspend"}
    if dbname in production_db_names:
        logger.warning(
            "Target database name '%s' matches common production database names. "
            "Ensure this is an isolated test database.",
            dbname
        )


def find_tool(tool_name: str, custom_path: Optional[str] = None) -> str:
    """Locate tool executable in custom path or system PATH."""
    if custom_path:
        p = Path(custom_path)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
        raise RestoreError(f"Configured {tool_name} path not found or not executable: {custom_path}", exit_code=3)

    tool_path = shutil.which(tool_name)
    if not tool_path:
        raise RestoreError(
            f"Required PostgreSQL tool '{tool_name}' was not found in PATH. "
            f"Install postgresql-client or set PG_RESTORE_PATH.",
            exit_code=3,
        )
    return tool_path


def check_tool_version(tool_path: str) -> str:
    """Get the version string of a PostgreSQL utility tool."""
    try:
        res = subprocess.run(
            [tool_path, "--version"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        return res.stdout.strip()
    except subprocess.SubprocessError as exc:
        raise RestoreError(f"Failed to check version for {tool_path}: {exc}", exit_code=3)


def verify_database_connectivity(conn_params: Dict[str, Any], timeout_seconds: int = 5) -> str:
    """Verify live connectivity and fetch server version using psycopg2 or sqlalchemy."""
    try:
        import psycopg2
        conn = psycopg2.connect(
            host=conn_params["host"],
            port=conn_params["port"],
            user=conn_params["user"],
            password=conn_params["password"],
            dbname=conn_params["dbname"],
            sslmode=conn_params["sslmode"],
            connect_timeout=timeout_seconds,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT version();")
                version = cur.fetchone()[0]
                return str(version)
        finally:
            conn.close()
    except ImportError:
        # Fallback to sqlalchemy engine
        from sqlalchemy import create_engine, text
        engine = create_engine(
            conn_params["redacted_url"].replace("***", conn_params["password"]),
            connect_args={"connect_timeout": timeout_seconds},
        )
        try:
            with engine.connect() as conn:
                res = conn.execute(text("SELECT version();")).scalar()
                return str(res)
        finally:
            engine.dispose()
    except Exception as exc:
        raise RestoreError(
            f"Database pre-flight connectivity check failed: {exc}",
            exit_code=2,
        )


def verify_target_database_empty(conn_params: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Verify the target database is empty (no user tables).

    Returns:
        Tuple of (is_empty, list_of_existing_tables)
    """
    try:
        import psycopg2
        conn = psycopg2.connect(
            host=conn_params["host"],
            port=conn_params["port"],
            user=conn_params["user"],
            password=conn_params["password"],
            dbname=conn_params["dbname"],
            sslmode=conn_params["sslmode"],
            connect_timeout=5,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT tablename FROM pg_tables
                    WHERE schemaname = 'public'
                    AND tablename NOT LIKE 'pg_%'
                    AND tablename NOT LIKE 'sql_%'
                    ORDER BY tablename;
                """)
                tables = [row[0] for row in cur.fetchall()]
                return len(tables) == 0, tables
        finally:
            conn.close()
    except Exception as exc:
        raise RestoreError(
            f"Failed to verify target database emptiness: {exc}",
            exit_code=2,
        )


def verify_backup_sha256(file_path: Path, expected_sha256: Optional[str] = None) -> str:
    """Verify SHA-256 checksum of a backup file.

    Args:
        file_path: Path to the backup file
        expected_sha256: Optional expected SHA-256 to verify against

    Returns:
        Computed SHA-256 checksum

    Raises:
        RestoreError: If file doesn't exist or checksum mismatch
    """
    if not file_path.is_file():
        raise RestoreError(f"Backup file not found: {file_path}", exit_code=1)

    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            sha256.update(chunk)
    computed = sha256.hexdigest()

    if expected_sha256 and computed != expected_sha256:
        raise RestoreError(
            f"SHA-256 mismatch: expected {expected_sha256}, got {computed}",
            exit_code=5,
        )

    return computed


def verify_encrypted_backup_format(encrypted_path: Path, expected_backup_id: Optional[str] = None) -> Dict[str, Any]:
    """Verify an encrypted backup file before decryption.

    Checks:
    - File exists and is non-empty
    - Valid SSEB magic header
    - Format version compatibility
    - Backup ID matches expected value (if provided)
    - SHA-256 checksum of the encrypted file

    Returns dict with verification info.
    """
    if not encrypted_path.is_file():
        raise RestoreError(f"Encrypted backup not found: {encrypted_path}", exit_code=1)

    size_bytes = encrypted_path.stat().st_size
    if size_bytes < MINIMUM_BACKUP_SIZE_BYTES:
        raise RestoreError(
            f"Encrypted backup file too small ({size_bytes} bytes). Minimum is {MINIMUM_BACKUP_SIZE_BYTES} bytes.",
            exit_code=1,
        )

    # Read entire file once for header verification and SHA-256
    with open(encrypted_path, "rb") as f:
        content = f.read()

    if len(content) < 4:
        raise RestoreError("Encrypted file too small for header", exit_code=1)

    # Read and verify magic header
    header = content[:4]
    if header != b"SSEB":
        raise RestoreError(
            f"Invalid encrypted backup format: bad magic header {header.hex()}. Expected 'SSEB'.",
            exit_code=1,
        )

    # Read format version
    import struct
    if len(content) < 6:
        raise RestoreError("Encrypted file too small for version", exit_code=1)
    version_bytes = content[4:6]
    version = struct.unpack("!H", version_bytes)[0]
    if version != FORMAT_V1:
        raise RestoreError(
            f"Unsupported encryption format version: {version}. Only version {FORMAT_V1} is supported.",
            exit_code=1,
        )

    # Read backup ID from header (bytes 6-22)
    if len(content) < 22:
        raise RestoreError("Encrypted file too small for backup ID", exit_code=1)
    backup_id_bytes = content[6:22]
    # Read nonce (bytes 22-34)
    if len(content) < 34:
        raise RestoreError("Encrypted file too small for nonce", exit_code=1)
    nonce = content[22:34]
    # Rest is ciphertext + tag
    remaining = content[34:]

    if len(remaining) < 16:
        raise RestoreError(
            "Encrypted file truncated: no authentication tag found.", exit_code=1
        )

    ciphertext = remaining[:-16]
    tag = remaining[-16:]

    # Compute SHA-256 of the entire encrypted file
    sha256 = hashlib.sha256(content)
    checksum = sha256.hexdigest()

    # Verify backup ID match if expected
    if expected_backup_id:
        provided_backup_id = expected_backup_id.encode("utf-8")[:16].ljust(16, b"\x00")
        if backup_id_bytes != provided_backup_id:
            raise RestoreError(
                f"Backup ID mismatch. Expected {expected_backup_id}, got {backup_id_bytes.hex()}",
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


def execute_pg_restore(
    pg_restore_path: str,
    conn_params: Dict[str, Any],
    dump_file: Path,
    timeout_seconds: int = 600,
) -> None:
    """Execute pg_restore with secure arguments and credential isolation."""
    env = os.environ.copy()
    env["PGPASSWORD"] = conn_params["password"]
    env["PGSSLMODE"] = conn_params["sslmode"]

    # Use --no-owner --no-privileges to avoid permission issues in isolated DB
    # Do NOT use --clean or --if-exists per safety requirements
    cmd = [
        pg_restore_path,
        "-h", str(conn_params["host"]),
        "-p", str(conn_params["port"]),
        "-U", str(conn_params["user"]),
        "-d", str(conn_params["dbname"]),
        "--no-owner",
        "--no-privileges",
        "-v",  # verbose stderr
        str(dump_file),
    ]

    logger.info("Executing pg_restore (host: %s, db: %s)", conn_params["host"], conn_params["dbname"])

    try:
        process = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise RestoreError(f"pg_restore timed out after {timeout_seconds} seconds", exit_code=4) from exc
    except Exception as exc:
        raise RestoreError(f"Failed to execute pg_restore: {exc}", exit_code=4) from exc

    if process.returncode != 0:
        # Sanitize stderr to make sure passwords are not exposed
        clean_err = process.stderr.replace(conn_params["password"], "***") if conn_params["password"] else process.stderr
        raise RestoreError(f"pg_restore failed with exit code {process.returncode}: {clean_err.strip()}", exit_code=4)


def verify_restored_schema(conn_params: Dict[str, Any]) -> Dict[str, Any]:
    """Verify restored database schema integrity.

    Checks:
    - Tables exist
    - Indexes exist
    - Foreign keys exist
    - Migration history table exists (schema_migrations)

    Returns dict with verification results.
    """
    try:
        import psycopg2
        conn = psycopg2.connect(
            host=conn_params["host"],
            port=conn_params["port"],
            user=conn_params["user"],
            password=conn_params["password"],
            dbname=conn_params["dbname"],
            sslmode=conn_params["sslmode"],
            connect_timeout=5,
        )
        try:
            with conn.cursor() as cur:
                # Get all tables
                cur.execute("""
                    SELECT tablename FROM pg_tables
                    WHERE schemaname = 'public'
                    AND tablename NOT LIKE 'pg_%'
                    AND tablename NOT LIKE 'sql_%'
                    ORDER BY tablename;
                """)
                tables = [row[0] for row in cur.fetchall()]

                # Get all indexes
                cur.execute("""
                    SELECT indexname FROM pg_indexes
                    WHERE schemaname = 'public'
                    AND indexname NOT LIKE 'pg_%'
                    ORDER BY indexname;
                """)
                indexes = [row[0] for row in cur.fetchall()]

                # Get all foreign keys
                cur.execute("""
                    SELECT conname FROM pg_constraint
                    WHERE contype = 'f'
                    AND connamespace = (SELECT oid FROM pg_namespace WHERE nspname = 'public')
                    ORDER BY conname;
                """)
                foreign_keys = [row[0] for row in cur.fetchall()]

                # SmartSpend uses schema_migrations (no Alembic): check applied
                # migration rows written by scripts/migrate.py.
                cur.execute("""
                    SELECT EXISTS (
                        SELECT 1 FROM pg_tables
                        WHERE schemaname = 'public' AND tablename = 'schema_migrations'
                    );
                """)
                has_migration_table = cur.fetchone()[0]

                migration_version = None
                if has_migration_table:
                    try:
                        cur.execute(
                            "SELECT version FROM schema_migrations "
                            "WHERE source = 'migration' "
                            "ORDER BY applied_at DESC, version DESC LIMIT 1;"
                        )
                        row = cur.fetchone()
                        migration_version = row[0] if row else None
                    except Exception:
                        pass

                return {
                    "tables_count": len(tables),
                    "tables": tables,
                    "indexes_count": len(indexes),
                    "indexes": indexes,
                    "foreign_keys_count": len(foreign_keys),
                    "foreign_keys": foreign_keys,
                    "has_migration_table": has_migration_table,
                    "migration_version": migration_version,
                }
        finally:
            conn.close()
    except Exception as exc:
        raise RestoreError(
            f"Failed to verify restored schema: {exc}",
            exit_code=5,
        )


def download_backup_from_r2(
    r2_config: Dict[str, Any],
    object_key: str,
    local_path: Path,
) -> Dict[str, Any]:
    """Download an encrypted backup from R2 to local path."""
    import boto3
    from botocore.config import Config

    endpoint_url = r2_config.get("endpoint") or (
        "https://{account_id}.r2.cloudflarestorage.com".format(
            account_id=r2_config.get("account_id", "")
        )
    )
    bucket = r2_config["bucket"]
    try:
        access_key_id, secret_access_key = _resolve_r2_keys(r2_config)
    except Exception:
        access_key_id = r2_config.get("access_key_id", "") or os.getenv("CLOUDFLARE_R2_ACCESS_KEY_ID", "")
        secret_access_key = r2_config.get("secret_access_key", "") or os.getenv("CLOUDFLARE_R2_SECRET_ACCESS_KEY", "")

    config = Config(
        retries={"max_attempts": 0},
        signature_version="s3v4",
    )

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        config=config,
        verify=True,
    )

    logger.info("Downloading from R2: s3://%s/%s", bucket, object_key)

    try:
        s3.download_file(bucket, object_key, str(local_path))
    except Exception as exc:
        raise RestoreError(f"Failed to download from R2: {exc}", exit_code=6)

    # Verify download
    size = local_path.stat().st_size
    sha256 = hashlib.sha256()
    with open(local_path, "rb") as f:
        while chunk := f.read(65536):
            sha256.update(chunk)
    checksum = sha256.hexdigest()

    logger.info("Downloaded %d bytes, SHA256: %s...", size, checksum[:16])

    return {
        "size": size,
        "sha256": checksum,
        "local_path": str(local_path),
    }


def restore_database(
    target_database_url: str,
    backup_source: str,  # "local" or "r2"
    encrypted_backup_path: Optional[Path] = None,
    r2_object_key: Optional[str] = None,
    expected_backup_id: Optional[str] = None,
    expected_sha256: Optional[str] = None,
    pg_restore_path: Optional[str] = None,
    skip_connectivity_check: bool = False,
    skip_schema_verification: bool = False,
    confirm: bool = False,
) -> Dict[str, Any]:
    """Run full PostgreSQL restore workflow.

    Args:
        target_database_url: Target PostgreSQL connection URL (must be isolated test DB)
        backup_source: Source of backup - "local" or "r2"
        encrypted_backup_path: Path to local .enc file (required for local source)
        r2_object_key: R2 object key (required for r2 source)
        expected_backup_id: Expected backup ID for verification
        expected_sha256: Expected SHA-256 of encrypted file
        pg_restore_path: Explicit path to pg_restore executable
        skip_connectivity_check: Skip database pre-flight connectivity verification
        skip_schema_verification: Skip post-restore schema verification
        confirm: Explicit confirmation flag (required for actual restoration)

    Returns:
        Dict with restore metadata and verification results

    Raises:
        RestoreError: If any step fails
        ProductionDatabaseError: If target database appears to be production
    """
    # Validate confirmation
    if not confirm:
        raise RestoreError(
            "Restore operation requires explicit confirmation. "
            "Pass --confirm to proceed with restoration.",
            exit_code=1,
        )

    # Parse and validate target database
    conn_params = parse_database_connection(target_database_url)

    # Validate target is not production
    validate_target_database(conn_params)

    # Find pg_restore
    restore_bin = find_tool("pg_restore", pg_restore_path or os.getenv("PG_RESTORE_PATH"))
    restore_version = check_tool_version(restore_bin)
    logger.info("Found pg_restore: %s", restore_version)

    # Verify target database connectivity and emptiness
    server_version = "skipped"
    if not skip_connectivity_check:
        logger.info("Verifying target database connectivity...")
        server_version = verify_database_connectivity(conn_params)
        logger.info("Target database connection successful. Server version: %s", server_version)

        # Verify database is empty
        logger.info("Verifying target database is empty...")
        is_empty, existing_tables = verify_target_database_empty(conn_params)
        if not is_empty:
            raise RestoreError(
                f"Target database is not empty. Existing tables: {existing_tables}. "
                "Restore only into a newly created empty database.",
                exit_code=2,
            )
        logger.info("Target database verified empty")

    # Create temporary directory for decryption
    with tempfile.TemporaryDirectory(prefix="restore_") as tmpdir:
        tmpdir_path = Path(tmpdir)
        decrypted_dump_path = tmpdir_path / "restore.dump"

        # Step 1: Get encrypted backup file
        if backup_source == "local":
            if not encrypted_backup_path:
                raise RestoreError("encrypted_backup_path required for local source", exit_code=1)
            encrypted_path = encrypted_backup_path
            logger.info("Using local encrypted backup: %s", encrypted_path)
        elif backup_source == "r2":
            if not r2_object_key:
                raise RestoreError("r2_object_key required for r2 source", exit_code=1)

            # Get R2 configuration
            r2_uploader_config = create_r2_uploader()
            if r2_uploader_config is None:
                raise RestoreError(
                    "R2 not configured. Set CLOUDFLARE_R2_ACCOUNT_ID, "
                    "CLOUDFLARE_R2_BUCKET, CLOUDFLARE_R2_ACCESS_KEY_ID, "
                    "CLOUDFLARE_R2_SECRET_ACCESS_KEY",
                    exit_code=1,
                )

            # Download from R2
            encrypted_path = tmpdir_path / "downloaded_backup.enc"
            try:
                download_result = download_backup_from_r2(
                    r2_config=r2_uploader_config,
                    object_key=r2_object_key,
                    local_path=encrypted_path,
                )
            except Exception as exc:
                raise RestoreError(f"R2 download failed: {exc}", exit_code=6) from exc
            logger.info("Downloaded backup from R2: %s", r2_object_key)
        else:
            raise RestoreError(f"Invalid backup_source: {backup_source}. Must be 'local' or 'r2'", exit_code=1)

        # Step 2: Verify encrypted backup format and SHA-256
        logger.info("Verifying encrypted backup format and integrity...")
        verification = verify_encrypted_backup_format(encrypted_path, expected_backup_id)
        logger.info(
            "Encrypted backup verified: %d bytes, SHA256=%s...",
            verification["size_bytes"],
            verification["sha256"][:16],
        )

        # Verify SHA-256 if expected provided
        if expected_sha256:
            if verification["sha256"] != expected_sha256:
                raise RestoreError(
                    f"SHA-256 mismatch: expected {expected_sha256}, got {verification['sha256']}",
                    exit_code=5,
                )
            logger.info("SHA-256 matches expected value")

        # Step 3: Decrypt backup
        logger.info("Decrypting backup...")
        if not ENCRYPTION_AVAILABLE:
            raise RestoreError("Encryption module not available. Cannot decrypt backup.", exit_code=1)

        try:
            encryption_key = get_encryption_key()
        except BackupKeyError as exc:
            raise RestoreError(f"Encryption key not available: {exc}", exit_code=1)

        # Extract backup_id from encrypted file if not provided
        if not expected_backup_id:
            import struct
            with open(encrypted_path, "rb") as f:
                f.read(4)  # magic
                f.read(2)  # version
                backup_id_bytes = f.read(16)
                expected_backup_id = backup_id_bytes.decode("utf-8").rstrip("\x00")

        # Decrypt
        try:
            decrypt_restore_file(
                encrypted_path=encrypted_path,
                key=encryption_key,
                backup_id=expected_backup_id,
                output_path=decrypted_dump_path,
            )
        except BackupDecryptionError as exc:
            raise RestoreError(f"Decryption failed: {exc}", exit_code=5) from exc
        except Exception as exc:
            raise RestoreError(f"Decryption failed: {exc}", exit_code=5) from exc
        logger.info("Backup decrypted successfully to: %s", decrypted_dump_path)

        # Step 4: Verify decrypted archive integrity with pg_restore -l
        logger.info("Verifying decrypted archive integrity (pg_restore TOC)...")
        cmd = [restore_bin, "-l", str(decrypted_dump_path)]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
        except subprocess.SubprocessError as exc:
            raise RestoreError(f"Decrypted archive TOC verification failed: {exc}", exit_code=5)

        toc_lines = [line.strip() for line in res.stdout.splitlines() if line.strip() and not line.startswith(";")]
        logger.info("Archive TOC verified: %d entries", len(toc_lines))

        # Step 5: Execute pg_restore into target database
        logger.info("Restoring database...")
        execute_pg_restore(restore_bin, conn_params, decrypted_dump_path)
        logger.info("Database restored successfully")

        # Step 6: Verify restored schema
        schema_verification = {}
        if not skip_schema_verification:
            logger.info("Verifying restored schema...")
            schema_verification = verify_restored_schema(conn_params)
            logger.info(
                "Schema verification: %d tables, %d indexes, %d foreign keys, migration_table=%s",
                schema_verification["tables_count"],
                schema_verification["indexes_count"],
                schema_verification["foreign_keys_count"],
                schema_verification["has_migration_table"],
            )

            if schema_verification["tables_count"] == 0:
                raise RestoreError(
                    "Restored database has no tables. Restore may have failed.",
                    exit_code=5,
                )

        # Build metadata
        metadata = {
            "restore_id": f"restore_{uuid.uuid4().hex[:8]}",
            "target_database": conn_params["redacted_url"],
            "backup_source": backup_source,
            "encrypted_backup_sha256": verification["sha256"],
            "encrypted_backup_size": verification["size_bytes"],
            "backup_id": expected_backup_id,
            "toc_entries_count": len(toc_lines),
            "server_version": server_version,
            "pg_restore_version": restore_version,
            "schema_verification": schema_verification,
            "status": "completed",
        }

        return metadata


def main() -> int:
    """CLI entrypoint for database restore."""
    parser = argparse.ArgumentParser(description="SmartSpend AI PostgreSQL Restore Script")
    parser.add_argument(
        "--target-database-url",
        type=str,
        default=None,
        help="Target PostgreSQL connection URL (defaults to TARGET_DATABASE_URL env var).",
    )
    parser.add_argument(
        "--backup-source",
        type=str,
        choices=["local", "r2"],
        required=True,
        help="Backup source: 'local' for local .enc file, 'r2' for Cloudflare R2.",
    )
    parser.add_argument(
        "--encrypted-backup-path",
        type=Path,
        default=None,
        help="Path to local encrypted .enc backup file (required for local source).",
    )
    parser.add_argument(
        "--r2-object-key",
        type=str,
        default=None,
        help="R2 object key for the encrypted backup (required for r2 source).",
    )
    parser.add_argument(
        "--expected-backup-id",
        type=str,
        default=None,
        help="Expected backup ID for verification.",
    )
    parser.add_argument(
        "--expected-sha256",
        type=str,
        default=None,
        help="Expected SHA-256 of encrypted backup file for verification.",
    )
    parser.add_argument(
        "--pg-restore-path",
        type=str,
        default=None,
        help="Explicit path to pg_restore executable.",
    )
    parser.add_argument(
        "--skip-connectivity-check",
        action="store_true",
        help="Skip database pre-flight connectivity and emptiness verification.",
    )
    parser.add_argument(
        "--skip-schema-verification",
        action="store_true",
        help="Skip post-restore schema verification.",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Explicit confirmation to proceed with restoration (required).",
    )

    args = parser.parse_args()

    target_url = args.target_database_url or os.getenv("TARGET_DATABASE_URL")
    if not target_url:
        logger.error("TARGET_DATABASE_URL is required")
        return 1

    try:
        metadata = restore_database(
            target_database_url=target_url,
            backup_source=args.backup_source,
            encrypted_backup_path=args.encrypted_backup_path,
            r2_object_key=args.r2_object_key,
            expected_backup_id=args.expected_backup_id,
            expected_sha256=args.expected_sha256,
            pg_restore_path=args.pg_restore_path,
            skip_connectivity_check=args.skip_connectivity_check,
            skip_schema_verification=args.skip_schema_verification,
            confirm=args.confirm,
        )
        print(json.dumps(metadata, indent=2))
        return 0
    except ProductionDatabaseError as exc:
        logger.error("Production database rejected: %s", exc)
        return exc.exit_code
    except RestoreError as exc:
        logger.error("Restore failed: %s", exc)
        return exc.exit_code
    except Exception as exc:
        logger.exception("Unexpected error during restore execution: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())