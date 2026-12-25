"""Unit tests for backup_database.py using mocks for external dependencies."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

import pytest

# Ensure the backend package is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.backup_database import (
    BackupError,
    create_backup,
    execute_pg_dump,
    find_tool,
    parse_database_connection,
    redact_url,
    verify_backup_archive,
    verify_database_connectivity,
)
from scripts.encryption import BackupKeyError


class TestParseDatabaseConnection:
    """Tests for parse_database_connection function."""

    def test_valid_postgresql_url(self):
        """Valid PostgreSQL URL should parse correctly."""
        url = "postgresql+psycopg2://user:pass@localhost:5432/mydb?sslmode=require"
        result = parse_database_connection(url)
        assert result["host"] == "localhost"
        assert result["port"] == 5432
        assert result["user"] == "user"
        assert result["password"] == "pass"
        assert result["dbname"] == "mydb"
        assert result["sslmode"] == "require"

    def test_legacy_postgres_scheme(self):
        """Legacy postgres:// scheme should be normalized."""
        url = "postgres://user:pass@host:5432/db"
        result = parse_database_connection(url)
        assert result["host"] == "host"

    def test_default_port(self):
        """Default port 5432 when not specified."""
        url = "postgresql://user:pass@host/db"
        result = parse_database_connection(url)
        assert result["port"] == 5432

    def test_default_dbname(self):
        """Default database name when not specified."""
        url = "postgresql://user:pass@host:5432/"
        result = parse_database_connection(url)
        assert result["dbname"] == "postgres"

    def test_missing_database_url(self):
        """Empty DATABASE_URL should raise BackupError."""
        with pytest.raises(BackupError) as exc:
            parse_database_connection("")
        assert exc.value.exit_code == 1

    def test_invalid_url_format(self):
        """Invalid URL format should raise BackupError."""
        with pytest.raises(BackupError) as exc:
            parse_database_connection("not-a-valid-url")
        assert exc.value.exit_code == 1

    def test_unsupported_dialect(self):
        """Non-PostgreSQL dialect should raise BackupError."""
        with pytest.raises(BackupError) as exc:
            parse_database_connection("mysql://user:pass@host/db")
        assert exc.value.exit_code == 1

    def test_supabase_transaction_pooler_rejected(self):
        """Port 6543 should raise BackupError (rejected, not warned about)."""
        url = "postgresql://user:pass@host:6543/db"
        with pytest.raises(BackupError) as exc:
            parse_database_connection(url)
        assert exc.value.exit_code == 1
        assert "6543" in str(exc.value)
        assert "pg_dump" in str(exc.value)


class TestRedactUrl:
    """Tests for redact_url function."""

    def test_redacts_password(self):
        """Password should be masked in URL."""
        url = "postgresql://user:secret@host:5432/db"
        result = redact_url(url)
        assert "secret" not in result
        assert "***" in result
        assert "user:***@host" in result

    def test_no_password_no_change(self):
        """URL without password should pass through."""
        url = "postgresql://user@host:5432/db"
        result = redact_url(url)
        assert result == url

    def test_empty_url(self):
        """Empty URL should return empty string."""
        assert redact_url("") == ""


class TestFindTool:
    """Tests for find_tool function."""

    def test_finds_in_path(self, monkeypatch):
        """Should find tool in PATH."""
        with mock.patch("shutil.which", return_value="/usr/bin/pg_dump"):
            assert find_tool("pg_dump") == "/usr/bin/pg_dump"

    def test_custom_path_valid(self, tmp_path):
        """Should use custom path if executable."""
        tool = tmp_path / "pg_dump"
        tool.write_text("#!/bin/sh\necho 'mock'")
        tool.chmod(0o755)
        assert find_tool("pg_dump", custom_path=str(tool)) == str(tool)

    def test_custom_path_not_executable(self, tmp_path):
        """Non-executable custom path should raise BackupError."""
        import platform
        if platform.system() == "Windows":
            pytest.skip("File execute permissions work differently on Windows")
        tool = tmp_path / "pg_dump"
        tool.write_text("not executable")
        os.chmod(tool, 0o644)
        try:
            with pytest.raises(BackupError) as exc:
                find_tool("pg_dump", custom_path=str(tool))
            assert exc.value.exit_code == 3
        finally:
            # Restore permissions for cleanup
            os.chmod(tool, 0o755)

    def test_custom_path_not_found(self, tmp_path):
        """Missing custom path should raise BackupError."""
        with pytest.raises(BackupError) as exc:
            find_tool("pg_dump", custom_path=str(tmp_path / "nonexistent"))
        assert exc.value.exit_code == 3

    def test_not_in_path(self):
        """Tool not in PATH should raise BackupError."""
        with mock.patch("shutil.which", return_value=None):
            with pytest.raises(BackupError) as exc:
                find_tool("pg_dump")
            assert exc.value.exit_code == 3


class TestVerifyDatabaseConnectivity:
    """Tests for verify_database_connectivity function."""

    def test_success_psycopg2(self, monkeypatch):
        """Successful connection with psycopg2 returns version."""
        mock_conn = mock.MagicMock()
        mock_cur = mock.MagicMock()
        mock_cur.fetchone.return_value = ("PostgreSQL 15.1",)
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with mock.patch("psycopg2.connect", return_value=mock_conn):
            result = verify_database_connectivity(
                {"host": "h", "port": 5432, "user": "u", "password": "p", "dbname": "d", "sslmode": "require"}
            )
            assert "PostgreSQL 15.1" in result

    def test_fallback_to_sqlalchemy(self, monkeypatch):
        """Should fall back to SQLAlchemy when psycopg2 unavailable."""
        # Mock psycopg2 ImportError
        with mock.patch.dict(sys.modules, {"psycopg2": None}):
            mock_engine = mock.MagicMock()
            mock_conn = mock.MagicMock()
            mock_conn.__enter__.return_value = mock_conn
            mock_conn.execute.return_value.scalar.return_value = "PostgreSQL 14.2"
            mock_engine.connect.return_value = mock_conn

            with mock.patch("sqlalchemy.create_engine", return_value=mock_engine):
                with mock.patch("backend.app.database.build_database_url", return_value="postgresql://u:p@h/d"):
                    result = verify_database_connectivity(
                        {"host": "h", "port": 5432, "user": "u", "password": "p", "dbname": "d", "sslmode": "require", "redacted_url": "postgresql://u:***@h/d"}
                    )
                    assert "PostgreSQL 14.2" in result

    def test_connection_failure(self, monkeypatch):
        """Connection failure should raise BackupError."""
        with mock.patch("psycopg2.connect", side_effect=Exception("connection refused")):
            with pytest.raises(BackupError) as exc:
                verify_database_connectivity(
                    {"host": "h", "port": 5432, "user": "u", "password": "p", "dbname": "d", "sslmode": "require"}
                )
            assert exc.value.exit_code == 2


class TestExecutePgDump:
    """Tests for execute_pg_dump function."""

    def test_success(self, tmp_path):
        """Successful pg_dump execution."""
        output = tmp_path / "backup.dump"
        conn_params = {"host": "h", "port": 5432, "user": "u", "password": "p", "dbname": "d", "sslmode": "require"}
        with mock.patch("subprocess.run") as mock_run:
            mock_run.return_value = mock.MagicMock(returncode=0, stderr="")
            execute_pg_dump("/usr/bin/pg_dump", conn_params, output)
            mock_run.assert_called_once()

    def test_timeout(self, tmp_path):
        """Timeout should raise BackupError with code 4."""
        output = tmp_path / "backup.dump"
        conn_params = {"host": "h", "port": 5432, "user": "u", "password": "p", "dbname": "d", "sslmode": "require"}
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 600)):
            with pytest.raises(BackupError) as exc:
                execute_pg_dump("/usr/bin/pg_dump", conn_params, output, timeout_seconds=600)
            assert exc.value.exit_code == 4

    def test_failure_exit_code(self, tmp_path):
        """Non-zero exit code should raise BackupError with code 4."""
        output = tmp_path / "backup.dump"
        conn_params = {"host": "h", "port": 5432, "user": "u", "password": "p", "dbname": "d", "sslmode": "require"}
        with mock.patch("subprocess.run") as mock_run:
            mock_run.return_value = mock.MagicMock(returncode=1, stderr="error: permission denied")
            with pytest.raises(BackupError) as exc:
                execute_pg_dump("/usr/bin/pg_dump", conn_params, output)
            assert exc.value.exit_code == 4

    def test_stderr_redaction(self, tmp_path):
        """Password should be redacted from stderr in error messages."""
        output = tmp_path / "backup.dump"
        conn_params = {"host": "h", "port": 5432, "user": "u", "password": "secret123", "dbname": "d", "sslmode": "require"}
        with mock.patch("subprocess.run") as mock_run:
            mock_run.return_value = mock.MagicMock(returncode=1, stderr="auth failed for password secret123")
            with pytest.raises(BackupError) as exc:
                execute_pg_dump("/usr/bin/pg_dump", conn_params, output)
            assert "secret123" not in str(exc.value)
            assert "***" in str(exc.value)


class TestVerifyBackupArchive:
    """Tests for verify_backup_archive function."""

    def test_valid_archive(self, tmp_path):
        """Valid archive should pass verification and return metadata."""
        archive = tmp_path / "test.dump"
        archive.write_bytes(b"x" * 1000)  # 1000 bytes > 512 min

        with mock.patch("subprocess.run") as mock_run:
            mock_run.return_value = mock.MagicMock(
                returncode=0,
                stdout=";\n123 1 2 3 SCHEMA public\n456 1 2 3 TABLE public.users\n",
            )
            result = verify_backup_archive("/usr/bin/pg_restore", archive)
            assert result["size_bytes"] == 1000
            assert len(result["sha256"]) == 64
            assert result["toc_entries_count"] == 2  # 2 non-comment lines

    def test_missing_file(self):
        """Missing archive should raise BackupError."""
        with pytest.raises(BackupError) as exc:
            verify_backup_archive("/usr/bin/pg_restore", Path("/nonexistent.dump"))
        assert exc.value.exit_code == 5

    def test_too_small(self, tmp_path):
        """Archive below minimum size should raise BackupError."""
        archive = tmp_path / "tiny.dump"
        archive.write_bytes(b"x" * 100)  # 100 bytes < 512 min
        with pytest.raises(BackupError) as exc:
            verify_backup_archive("/usr/bin/pg_restore", archive)
        assert exc.value.exit_code == 5

    def test_pg_restore_failure(self, tmp_path):
        """pg_restore failure should raise BackupError."""
        archive = tmp_path / "test.dump"
        archive.write_bytes(b"x" * 1000)
        with mock.patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "cmd", stderr="corrupt")):
            with pytest.raises(BackupError) as exc:
                verify_backup_archive("/usr/bin/pg_restore", archive)
            assert exc.value.exit_code == 5


class TestCreateBackup:
    """Integration-style tests for create_backup function."""

    def test_missing_database_url(self):
        """Missing DATABASE_URL should raise BackupError."""
        with pytest.raises(BackupError) as exc:
            create_backup(Path("/tmp/out"), database_url=None)
        assert exc.value.exit_code == 1

    def test_successful_backup_flow(self, tmp_path):
        """Complete successful backup flow with mocks."""
        output_dir = tmp_path / "backups"

        # Mock all external dependencies
        with mock.patch("scripts.backup_database.find_tool") as mock_find:
            mock_find.side_effect = lambda n, p=None: "/usr/bin/" + n
            with mock.patch("scripts.backup_database.check_tool_version", return_value="pg_dump 15.1"):
                with mock.patch("scripts.backup_database.verify_database_connectivity", return_value="PostgreSQL 15.1"):
                    with mock.patch("scripts.backup_database.execute_pg_dump") as mock_exec:
                        # Create a fake dump file when execute_pg_dump is called
                        def side_effect(*args, **kwargs):
                            output_file = args[2]
                            output_file.write_bytes(b"x" * 1000)
                        mock_exec.side_effect = side_effect
                        with mock.patch("scripts.backup_database.verify_backup_archive", return_value={
                            "size_bytes": 1000,
                            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                            "toc_entries_count": 10,
                        }):
                            with mock.patch("scripts.backup_database.get_encryption_key", return_value=b"x" * 32):
                                dump_path, meta_path, metadata = create_backup(
                                    output_dir,
                                    database_url="postgresql://u:p@h:5432/db",
                                    skip_connectivity_check=False,
                                    skip_restore_verification=False,
                                )
                                # Plaintext dump should be cleaned up after encryption
                                assert not dump_path.exists(), "Plaintext dump should be removed after encryption"
                                assert meta_path.exists()
                                enc_files = list(output_dir.glob("*.enc"))
                                assert len(enc_files) == 1, "Exactly one encrypted file should exist"
                                assert metadata["backup_id"].startswith("smartspend_db_")
                                assert metadata["status"] == "completed"
                                assert metadata["size_bytes"] == 1000
                                assert metadata["encryption"]["enabled"] is True
                                assert metadata["format"] == "AES-256-GCM encrypted"

    def test_cleanup_on_failure(self, tmp_path):
        """Incomplete backup files should be cleaned up on failure."""
        output_dir = tmp_path / "backups"

        with mock.patch("scripts.backup_database.find_tool", return_value="/usr/bin/pg_dump"):
            with mock.patch("scripts.backup_database.check_tool_version", return_value="pg_dump 15.1"):
                with mock.patch("scripts.backup_database.verify_database_connectivity", return_value="PostgreSQL 15.1"):
                    with mock.patch("scripts.backup_database.execute_pg_dump", side_effect=BackupError("dump failed", 4)):
                        with pytest.raises(BackupError):
                            create_backup(output_dir, database_url="postgresql://u:p@h:5432/db")
                        # No leftover files
                        assert not list(output_dir.glob("*.dump"))
                        assert not list(output_dir.glob("*.json"))

    def test_skip_connectivity_check(self, tmp_path):
        """Skipping connectivity check should not call verification."""
        output_dir = tmp_path / "backups"

        with mock.patch("scripts.backup_database.find_tool", return_value="/usr/bin/pg_dump"):
            with mock.patch("scripts.backup_database.check_tool_version", return_value="pg_dump 15.1"):
                with mock.patch("scripts.backup_database.verify_database_connectivity") as mock_verify:
                    with mock.patch("scripts.backup_database.execute_pg_dump") as mock_exec:
                        mock_exec.side_effect = lambda *args, **kwargs: args[2].write_bytes(b"x" * 1000)
                        with mock.patch("scripts.backup_database.verify_backup_archive", return_value={
                            "size_bytes": 1000,
                            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                            "toc_entries_count": 10,
                        }):
                            with mock.patch("scripts.backup_database.get_encryption_key", return_value=b"x" * 32):
                                create_backup(output_dir, database_url="postgresql://u:p@h:5432/db", skip_connectivity_check=True)
                                mock_verify.assert_not_called()


class TestMainEntryPoint:
    """Tests for the CLI main() function."""

    def test_cli_help(self, capsys):
        """Help should print usage."""
        sys.argv = ["backup_database.py", "--help"]
        with pytest.raises(SystemExit) as exc:
            from scripts.backup_database import main
            main()
        assert exc.value.code == 0

    def test_cli_missing_database_url(self, capsys):
        """CLI should fail with exit code 1 when no DATABASE_URL."""
        sys.argv = ["backup_database.py"]
        with mock.patch.dict(os.environ, {}, clear=True):
            from scripts.backup_database import main
            assert main() == 1

    def test_cli_success(self, tmp_path, capsys):
        """CLI should succeed with mocked backup."""
        sys.argv = ["backup_database.py", "--output-dir", str(tmp_path), "--skip-connectivity-check", "--skip-restore-verification", "--database-url", "postgresql://u:p@h:5432/db"]

        # 32 random bytes, base64 encoded
        import base64
        key_b64 = base64.b64encode(b"x" * 32).decode()

        with mock.patch("scripts.backup_database.find_tool", return_value="/usr/bin/pg_dump"):
            with mock.patch("scripts.backup_database.check_tool_version", return_value="pg_dump 15.1"):
                with mock.patch("scripts.backup_database.execute_pg_dump") as mock_exec:
                    mock_exec.side_effect = lambda *args, **kwargs: args[2].write_bytes(b"x" * 1000)
                    with mock.patch("scripts.backup_database.verify_backup_archive", return_value={
                        "size_bytes": 1000,
                        "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                        "toc_entries_count": 10,
                    }):
                        with mock.patch.dict(os.environ, {"BACKUP_ENCRYPTION_KEY": key_b64}):
                            from scripts.backup_database import main
                            assert main() == 0
                        out = capsys.readouterr().out
                        assert "backup_id" in out
                        assert "smartspend_db_" in out


class TestEncryptionMandatory:
    """Regression tests: encryption is mandatory, missing key or failure terminates backup."""

    def test_missing_encryption_key_fails_backup(self, tmp_path):
        """Missing BACKUP_ENCRYPTION_KEY must raise BackupKeyError and fail backup."""
        output_dir = tmp_path / "backups"

        with mock.patch("scripts.backup_database.find_tool", return_value="/usr/bin/pg_dump"):
            with mock.patch("scripts.backup_database.check_tool_version", return_value="pg_dump 15.1"):
                with mock.patch("scripts.backup_database.verify_database_connectivity", return_value="PostgreSQL 15.1"):
                    with mock.patch("scripts.backup_database.execute_pg_dump") as mock_exec:
                        mock_exec.side_effect = lambda *args, **kwargs: args[2].write_bytes(b"x" * 1000)
                        with mock.patch("scripts.backup_database.verify_backup_archive", return_value={
                            "size_bytes": 1000,
                            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                            "toc_entries_count": 10,
                        }):
                            with mock.patch("scripts.backup_database.get_encryption_key", side_effect=BackupKeyError("BACKUP_ENCRYPTION_KEY not set")):
                                with pytest.raises(BackupKeyError):
                                    create_backup(output_dir, database_url="postgresql://u:p@h:5432/db")
                                # No leftover files (cleanup on exception)
                                assert not list(output_dir.glob("*.dump"))
                                assert not list(output_dir.glob("*.enc"))
                                assert not list(output_dir.glob("*.json"))

    def test_encryption_failure_terminates_backup(self, tmp_path):
        """Any encryption failure must terminate backup with non-zero exit."""
        output_dir = tmp_path / "backups"

        with mock.patch("scripts.backup_database.find_tool", return_value="/usr/bin/pg_dump"):
            with mock.patch("scripts.backup_database.check_tool_version", return_value="pg_dump 15.1"):
                with mock.patch("scripts.backup_database.verify_database_connectivity", return_value="PostgreSQL 15.1"):
                    with mock.patch("scripts.backup_database.execute_pg_dump") as mock_exec:
                        mock_exec.side_effect = lambda *args, **kwargs: args[2].write_bytes(b"x" * 1000)
                        with mock.patch("scripts.backup_database.verify_backup_archive", return_value={
                            "size_bytes": 1000,
                            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                            "toc_entries_count": 10,
                        }):
                            with mock.patch("scripts.backup_database.get_encryption_key", return_value=b"x" * 32):
                                with mock.patch("scripts.backup_database.encrypt_backup", side_effect=Exception("encryption failed")):
                                    with pytest.raises(Exception, match="encryption failed"):
                                        create_backup(output_dir, database_url="postgresql://u:p@h:5432/db")
                                    # No leftover files (cleanup on exception)
                                    assert not list(output_dir.glob("*.dump"))
                                    assert not list(output_dir.glob("*.enc"))
                                    assert not list(output_dir.glob("*.json"))

    def test_no_plaintext_upload_possible(self, tmp_path):
        """Verify that without successful encryption, no .enc file exists for R2 upload."""
        output_dir = tmp_path / "backups"

        with mock.patch("scripts.backup_database.find_tool", return_value="/usr/bin/pg_dump"):
            with mock.patch("scripts.backup_database.check_tool_version", return_value="pg_dump 15.1"):
                with mock.patch("scripts.backup_database.verify_database_connectivity", return_value="PostgreSQL 15.1"):
                    with mock.patch("scripts.backup_database.execute_pg_dump") as mock_exec:
                        mock_exec.side_effect = lambda *args, **kwargs: args[2].write_bytes(b"x" * 1000)
                        with mock.patch("scripts.backup_database.verify_backup_archive", return_value={
                            "size_bytes": 1000,
                            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                            "toc_entries_count": 10,
                        }):
                            with mock.patch("scripts.backup_database.get_encryption_key", side_effect=BackupKeyError("missing")):
                                with pytest.raises(BackupKeyError):
                                    create_backup(output_dir, database_url="postgresql://u:p@h:5432/db")
                                # Critical: .enc file must NOT exist (nothing to upload to R2)
                                enc_files = list(output_dir.glob("*.enc"))
                                assert len(enc_files) == 0, f"Found .enc files that could be uploaded: {enc_files}"

    def test_plaintext_cleanup_after_successful_encryption(self, tmp_path):
        """Plaintext .dump must be removed after successful encryption."""
        output_dir = tmp_path / "backups"

        with mock.patch("scripts.backup_database.find_tool", return_value="/usr/bin/pg_dump"):
            with mock.patch("scripts.backup_database.check_tool_version", return_value="pg_dump 15.1"):
                with mock.patch("scripts.backup_database.verify_database_connectivity", return_value="PostgreSQL 15.1"):
                    with mock.patch("scripts.backup_database.execute_pg_dump") as mock_exec:
                        mock_exec.side_effect = lambda *args, **kwargs: args[2].write_bytes(b"x" * 1000)
                        with mock.patch("scripts.backup_database.verify_backup_archive", return_value={
                            "size_bytes": 1000,
                            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                            "toc_entries_count": 10,
                        }):
                            with mock.patch("scripts.backup_database.get_encryption_key", return_value=b"x" * 32):
                                dump_path, meta_path, metadata = create_backup(
                                    output_dir,
                                    database_url="postgresql://u:p@h:5432/db",
                                    skip_connectivity_check=False,
                                    skip_restore_verification=False,
                                )
                                # .dump should be cleaned up, .enc should exist
                                assert not dump_path.exists(), "Plaintext dump should be removed after encryption"
                                assert meta_path.exists()
                                enc_files = list(output_dir.glob("*.enc"))
                                assert len(enc_files) == 1, "Exactly one encrypted file should exist"
                                assert metadata["encryption"]["enabled"] is True
                                assert metadata["format"] == "AES-256-GCM encrypted"
                                # Encrypted file integrity metadata
                                assert "encrypted_sha256" in metadata, "encrypted_sha256 missing from metadata"
                                assert "encrypted_size_bytes" in metadata, "encrypted_size_bytes missing from metadata"
                                assert len(metadata["encrypted_sha256"]) == 64, "encrypted_sha256 should be 64 hex chars"
                                assert metadata["encrypted_size_bytes"] > 0, "encrypted_size_bytes should be positive"

    def test_encrypted_sha256_matches_actual_file(self, tmp_path):
        """The encrypted_sha256 in metadata must match the actual .enc file SHA-256."""
        output_dir = tmp_path / "backups"
        import hashlib

        with mock.patch("scripts.backup_database.find_tool", return_value="/usr/bin/pg_dump"):
            with mock.patch("scripts.backup_database.check_tool_version", return_value="pg_dump 15.1"):
                with mock.patch("scripts.backup_database.verify_database_connectivity", return_value="PostgreSQL 15.1"):
                    with mock.patch("scripts.backup_database.execute_pg_dump") as mock_exec:
                        mock_exec.side_effect = lambda *args, **kwargs: args[2].write_bytes(b"x" * 1000)
                        with mock.patch("scripts.backup_database.verify_backup_archive", return_value={
                            "size_bytes": 1000,
                            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                            "toc_entries_count": 10,
                        }):
                            with mock.patch("scripts.backup_database.get_encryption_key", return_value=b"x" * 32):
                                dump_path, meta_path, metadata = create_backup(
                                    output_dir,
                                    database_url="postgresql://u:p@h:5432/db",
                                    skip_connectivity_check=False,
                                    skip_restore_verification=False,
                                )
                                enc_file = list(output_dir.glob("*.enc"))[0]
                                actual_sha256 = hashlib.sha256(enc_file.read_bytes()).hexdigest()
                                assert metadata["encrypted_sha256"] == actual_sha256, \
                                    f"Metadata SHA-256 {metadata['encrypted_sha256']} != actual {actual_sha256}"
                                assert metadata["encrypted_size_bytes"] == enc_file.stat().st_size


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
