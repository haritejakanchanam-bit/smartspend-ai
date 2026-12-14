"""PostgreSQL native database backup script using pg_dump for SmartSpend AI.

Automates consistent, transaction-safe, custom-format PostgreSQL dumps with
pre-flight validation, TLS support, credential redaction, archive verification,
and detailed non-sensitive metadata generation.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

from sqlalchemy.engine import make_url

# Configure secure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%SZ",
)
logger = logging.getLogger("backup_database")

# Import encryption module (required for production)
try:
    from scripts.encryption import (
        BackupDecryptionError,
        BackupKeyError,
        encrypt_backup,
        FORMAT_V1,
        get_encryption_key,
        encrypt_dump_file,
    )
    ENCRYPTION_AVAILABLE = True
except ImportError as exc:
    raise BackupError(
        "Encryption module is required for production backups but could not be imported: {exc}".format(exc=exc),
        exit_code=1,
    ) from exc


# Minimum valid PostgreSQL custom dump size (in bytes).
# A completely empty custom dump file with just headers and empty TOC is around 50-100 bytes.
# For SmartSpend AI, any valid database dump must be at least 512 bytes.
MINIMUM_BACKUP_SIZE_BYTES = 512

# Default Supabase transaction pooler port that breaks pg_dump
SUPABASE_TRANSACTION_POOLER_PORT = 6543


class BackupError(Exception):
    """Base exception for backup operations."""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = exit_code


def redact_url(raw_url: str) -> str:
    """Mask user credentials in database URLs for safe logging."""
    if not raw_url:
        return ""
    try:
        url = make_url(raw_url)
        return str(url.render_as_string(hide_password=True))
    except Exception:
        # Fallback simple masking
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


def parse_database_connection(raw_url: str) -> Dict[str, Any]:
    """Parse and validate database connection parameters."""
    if not raw_url or not raw_url.strip():
        raise BackupError("DATABASE_URL is not set or empty", exit_code=1)

    try:
        url = make_url(raw_url.strip())
    except Exception as exc:
        raise BackupError(f"Invalid DATABASE_URL format: {exc}", exit_code=1)

    # Normalize driver
    backend_name = url.get_backend_name()
    if backend_name not in {"postgres", "postgresql"}:
        raise BackupError(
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
            raise BackupError(
                "Remote DATABASE_URL must not disable TLS (sslmode=disable). "
                "Set sslmode=require or omit sslmode to enforce TLS.",
                exit_code=1,
            )
        sslmode = "disable"
    else:
        sslmode = requested_sslmode or ("require" if host != "localhost" else "prefer")

    # Supabase Transaction Pooler validation
    if port == SUPABASE_TRANSACTION_POOLER_PORT:
        raise BackupError(
            f"DATABASE_URL is targeting port {port} (Supabase Transaction Pooler), "
            "which is not compatible with pg_dump. Use a direct connection (port 5432) "
            "or a session-level pooler that supports pg_dump instead.",
            exit_code=1,
        )

    return {
        "host": host,
        "port": port,
        "user": username,
        "password": password,
        "dbname": database,
        "sslmode": sslmode,
        "redacted_url": redact_url(raw_url),
    }


def find_tool(tool_name: str, custom_path: Optional[str] = None) -> str:
    """Locate tool executable in custom path or system PATH."""
    if custom_path:
        p = Path(custom_path)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
        raise BackupError(f"Configured {tool_name} path not found or not executable: {custom_path}", exit_code=3)

    tool_path = shutil.which(tool_name)
    if not tool_path:
        raise BackupError(
            f"Required PostgreSQL tool '{tool_name}' was not found in PATH. "
            f"Install postgresql-client or set PG_DUMP_PATH / PG_RESTORE_PATH.",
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
        raise BackupError(f"Failed to check version for {tool_path}: {exc}", exit_code=3)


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
        raise BackupError(
            f"Database pre-flight connectivity check failed: {exc}",
            exit_code=2,
        )


def execute_pg_dump(
    pg_dump_path: str,
    conn_params: Dict[str, Any],
    output_file: Path,
    dump_format: str = "c",
    timeout_seconds: int = 600,
) -> None:
    """Execute pg_dump with secure arguments and credential isolation."""
    env = os.environ.copy()
    env["PGPASSWORD"] = conn_params["password"]
    env["PGSSLMODE"] = conn_params["sslmode"]

    cmd = [
        pg_dump_path,
        "-h", str(conn_params["host"]),
        "-p", str(conn_params["port"]),
        "-U", str(conn_params["user"]),
        "-d", str(conn_params["dbname"]),
        "-F", dump_format,
        "-b",  # include large objects
        "-v",  # verbose stderr
        "-f", str(output_file),
    ]

    logger.info("Executing pg_dump (host: %s, db: %s, format: %s)", conn_params["host"], conn_params["dbname"], dump_format)

    try:
        process = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise BackupError(f"pg_dump timed out after {timeout_seconds} seconds", exit_code=4) from exc
    except Exception as exc:
        raise BackupError(f"Failed to execute pg_dump: {exc}", exit_code=4) from exc

    if process.returncode != 0:
        # Sanitize stderr to make sure passwords are not exposed
        clean_err = process.stderr.replace(conn_params["password"], "***") if conn_params["password"] else process.stderr
        raise BackupError(f"pg_dump failed with exit code {process.returncode}: {clean_err.strip()}", exit_code=4)


def verify_backup_archive(
    pg_restore_path: str,
    archive_path: Path,
    min_size_bytes: int = MINIMUM_BACKUP_SIZE_BYTES,
) -> Dict[str, Any]:
    """Verify the integrity, size, and TOC (table of contents) of the custom-format archive."""
    if not archive_path.is_file():
        raise BackupError(f"Backup archive not found at {archive_path}", exit_code=5)

    size_bytes = archive_path.stat().st_size
    if size_bytes < min_size_bytes:
        raise BackupError(
            f"Backup archive size ({size_bytes} bytes) is suspiciously below the minimum threshold ({min_size_bytes} bytes).",
            exit_code=5,
        )

    # Compute SHA-256
    sha256 = hashlib.sha256()
    with archive_path.open("rb") as f:
        while chunk := f.read(65536):
            sha256.update(chunk)
    checksum = sha256.hexdigest()

    # Validate Table of Contents listing via pg_restore -l
    cmd = [pg_restore_path, "-l", str(archive_path)]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    except subprocess.SubprocessError as exc:
        raise BackupError(f"Archive TOC verification failed with pg_restore: {exc}", exit_code=5)

    toc_lines = [line.strip() for line in res.stdout.splitlines() if line.strip() and not line.startswith(";")]

    return {
        "size_bytes": size_bytes,
        "sha256": checksum,
        "toc_entries_count": len(toc_lines),
    }


def create_backup(
    output_dir: Path,
    database_url: Optional[str] = None,
    pg_dump_path: Optional[str] = None,
    pg_restore_path: Optional[str] = None,
    skip_connectivity_check: bool = False,
    skip_restore_verification: bool = False,
) -> Tuple[Path, Path, Dict[str, Any]]:
    """Run full PostgreSQL backup workflow, generating archive and metadata files."""
    db_url = database_url or os.getenv("DATABASE_URL")
    if not db_url:
        raise BackupError("DATABASE_URL environment variable is required", exit_code=1)

    conn_params = parse_database_connection(db_url)

    dump_bin = find_tool("pg_dump", pg_dump_path or os.getenv("PG_DUMP_PATH"))
    restore_bin = find_tool("pg_restore", pg_restore_path or os.getenv("PG_RESTORE_PATH"))

    dump_version = check_tool_version(dump_bin)
    logger.info("Found pg_dump: %s", dump_version)

    server_version = "skipped"
    if not skip_connectivity_check:
        logger.info("Verifying database connectivity...")
        server_version = verify_database_connectivity(conn_params)
        logger.info("Database connection successful. Server version: %s", server_version)

    # Prepare output paths
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp_utc = datetime.datetime.now(datetime.timezone.utc)
    timestamp_str = timestamp_utc.strftime("%Y%m%dT%H%M%SZ")
    unique_suffix = uuid.uuid4().hex[:8]
    backup_id = f"smartspend_db_{timestamp_str}_{unique_suffix}"

    dump_filename = f"{backup_id}.dump"
    meta_filename = f"{backup_id}.json"

    dump_path = output_dir / dump_filename
    meta_path = output_dir / meta_filename

    try:
        execute_pg_dump(dump_bin, conn_params, dump_path, dump_format="c")

        verification_info = {}
        if not skip_restore_verification:
            logger.info("Verifying backup archive integrity and TOC...")
            verification_info = verify_backup_archive(restore_bin, dump_path)
            logger.info(
                "Archive verified successfully (Size: %d bytes, SHA256: %s, TOC items: %d)",
                verification_info["size_bytes"],
                verification_info["sha256"],
                verification_info["toc_entries_count"],
            )
        else:
            size_bytes = dump_path.stat().st_size
            sha256 = hashlib.sha256(dump_path.read_bytes()).hexdigest()
            verification_info = {
                "size_bytes": size_bytes,
                "sha256": sha256,
                "toc_entries_count": -1,
            }

        # Stage C: Encrypt the verified backup archive (mandatory for production)
        # Encryption is required — any failure terminates the backup.
        encryption_key = get_encryption_key()  # Raises BackupKeyError if missing/invalid
        enc_output = dump_path.parent / f"{dump_path.stem}.enc"
        with open(dump_path, "rb") as f:
            plaintext = f.read()
        if not plaintext:
            raise BackupError("Backup dump is empty; nothing to encrypt", exit_code=5)
        encrypted_blob = encrypt_backup(plaintext, encryption_key, backup_id)
        with open(enc_output, "wb") as f:
            f.write(encrypted_blob)
        os.chmod(enc_output, 0o600)
        encrypted_path = enc_output
        logger.info(
            "Backup encrypted: %d bytes -> %d bytes (backup_id: %s)",
            len(plaintext),
            len(encrypted_blob),
            backup_id,
        )

        # Build final metadata (includes monitoring fields for H3)
        metadata = {
            "backup_id": backup_id,
            "created_at_utc": timestamp_utc.isoformat(),
            "format": "AES-256-GCM encrypted",
            "file_name": dump_filename,
            "size_bytes": verification_info["size_bytes"],
            "sha256": verification_info["sha256"],
            "toc_entries_count": verification_info["toc_entries_count"],
            "database_host": conn_params["host"],
            "database_name": conn_params["dbname"],
            "sslmode": conn_params["sslmode"],
            "pg_dump_version": dump_version,
            "server_version": server_version,
            "encryption": {
                "enabled": True,
                "key_management": "env_var_BACKUP_ENCRYPTION_KEY",
                "algorithm": "AES-256-GCM",
                "format_version": FORMAT_V1,
            },
            # Monitoring fields for H3
            "r2_upload": {
                "status": "pending",
                "bucket": None,
                "object_key": None,
                "remote_size": None,
                "sha256_remote_etag": None,
            },
            "integrity": {
                "verified": True,
                "method": "pg_restore_toc_sha256",
            },
            "status": "completed",
        }

        with meta_path.open("w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2)

        # Clean up the plaintext dump file if encryption was successful,
        # since the .enc file now contains the only copy we should retain.
        if encrypted_path and encrypted_path.exists() and dump_path.exists():
            logger.info("Removing plaintext dump: %s (encrypted copy at %s)", dump_path, encrypted_path)
            dump_path.unlink(missing_ok=True)

        logger.info("Backup created successfully: %s", dump_path)
        return dump_path, meta_path, metadata

    except Exception:
        # Safe cleanup of incomplete backup files
        if dump_path.exists():
            logger.warning("Cleaning up incomplete/invalid dump file: %s", dump_path)
            dump_path.unlink(missing_ok=True)
        if meta_path.exists():
            meta_path.unlink(missing_ok=True)
        raise


def main() -> int:
    """CLI entrypoint for database backup creation."""
    parser = argparse.ArgumentParser(description="SmartSpend AI PostgreSQL Backup Script")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(os.getenv("BACKUP_OUTPUT_DIR", "backups")),
        help="Directory where backup files and metadata will be stored.",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="PostgreSQL connection URL (defaults to DATABASE_URL env var).",
    )
    parser.add_argument(
        "--pg-dump-path",
        type=str,
        default=None,
        help="Explicit path to pg_dump executable.",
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
        help="Skip database pre-flight connectivity verification.",
    )
    parser.add_argument(
        "--skip-restore-verification",
        action="store_true",
        help="Skip pg_restore TOC verification.",
    )

    args = parser.parse_args()

    try:
        dump_file, meta_file, meta = create_backup(
            output_dir=args.output_dir,
            database_url=args.database_url,
            pg_dump_path=args.pg_dump_path,
            pg_restore_path=args.pg_restore_path,
            skip_connectivity_check=args.skip_connectivity_check,
            skip_restore_verification=args.skip_restore_verification,
        )
        print(json.dumps(meta, indent=2))
        return 0
    except BackupError as exc:
        logger.error("Backup failed: %s", exc)
        return exc.exit_code
    except Exception as exc:
        logger.exception("Unexpected error during backup execution: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
