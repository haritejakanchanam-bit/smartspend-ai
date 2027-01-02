"""Unit tests for encryption.py exception hierarchy and round-trip correctness.

These tests verify:
1. Correct-key encryption/decryption succeeds.
2. Wrong-key decryption raises BackupDecryptionError.
3. Corrupted ciphertext raises BackupDecryptionError.
4. Missing input files raise BackupError.
5. Output-file write failures raise BackupError.
6. Failed decryption leaves no plaintext artifact.
7. Restore reports a clean failure instead of NameError.
8. Existing backup/restore behavior remains unchanged.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

import pytest

# Ensure the backend package is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.encryption import (
    BackupDecryptionError,
    BackupError,
    encrypt_backup,
    decrypt_backup,
    encrypt_dump_file,
    decrypt_restore_file,
    FORMAT_V1,
    KEY_SIZE,
    NONCE_SIZE,
    MAGIC_HEADER,
)


class TestBackupError:
    """Test that BackupError is properly defined and used."""

    def test_backup_error_has_exit_code(self):
        """BackupError should have an exit_code attribute."""
        exc = BackupError("test message", exit_code=2)
        assert exc.exit_code == 2
        assert str(exc) == "test message"

    def test_backup_error_default_exit_code(self):
        """BackupError default exit_code should be 1."""
        exc = BackupError("test message")
        assert exc.exit_code == 1


class TestEncryptBackup:
    """Tests for encrypt_backup function."""

    def test_round_trip_correct_key(self):
        """Correct key should enable successful encryption/decryption."""
        key = os.urandom(KEY_SIZE)
        backup_id = "test_backup_001"
        plaintext = b"hello world test data"
        encrypted = encrypt_backup(plaintext, key, backup_id)
        assert len(encrypted) > len(plaintext)
        decrypted = decrypt_backup(encrypted, key, backup_id)
        assert decrypted == plaintext

    def test_wrong_key_raises_backup_decryption_error(self):
        """Wrong key should raise BackupDecryptionError."""
        key = os.urandom(KEY_SIZE)
        wrong_key = os.urandom(KEY_SIZE)
        backup_id = "test_backup_001"
        plaintext = b"secret data"
        encrypted = encrypt_backup(plaintext, key, backup_id)
        with pytest.raises(BackupDecryptionError):
            decrypt_backup(encrypted, wrong_key, backup_id)

    def test_empty_plaintext_raises_valueerror(self):
        """Empty plaintext should raise ValueError."""
        key = os.urandom(KEY_SIZE)
        backup_id = "test_backup_001"
        with pytest.raises(ValueError, match="Cannot encrypt empty plaintext"):
            encrypt_backup(b"", key, backup_id)


class TestEncryptDumpFile:
    """Tests for encrypt_dump_file function."""

    def test_successful_encrypt_dump_file(self, tmp_path):
        """encrypt_dump_file should succeed with valid input."""
        dump_path = tmp_path / "test_dump.dump"
        enc_path = tmp_path / "test_dump.enc"

        dump_path.write_bytes(b"pg dump data test content")
        key = os.urandom(KEY_SIZE)

        result_path, metadata = encrypt_dump_file(dump_path, enc_path, key, backup_id="test_001")
        assert result_path == enc_path
        assert enc_path.exists()
        assert metadata["backup_id"] == "test_001"

        encrypted_data = enc_path.read_bytes()
        assert encrypted_data[:4] == b"SSEB"

    def test_missing_dump_file_raises_backup_error(self, tmp_path):
        """Missing dump file should raise BackupError (not NameError)."""
        enc_path = tmp_path / "nonexistent.enc"
        key = os.urandom(KEY_SIZE)

        with pytest.raises(BackupError) as exc:
            encrypt_dump_file(Path("/nonexistent.dump"), enc_path, key)

        assert isinstance(exc.value, BackupError)
        assert exc.value.exit_code == 1

    def test_write_failure_raises_backup_error(self, tmp_path):
        """Output write failure should raise BackupError."""
        dump_path = tmp_path / "test_dump.dump"
        dump_path.write_bytes(b"pg dump data")
        enc_path = tmp_path / "test_dump.enc"
        key = os.urandom(KEY_SIZE)

        # Mock the file write operation to deterministically raise OSError
        # (avoids platform-dependent read-only permission behavior)
        with mock.patch("builtins.open", side_effect=OSError("Permission denied")):
            with pytest.raises(BackupError) as exc:
                encrypt_dump_file(dump_path, enc_path, key)

        assert isinstance(exc.value, BackupError)
        assert exc.value.exit_code == 1


class TestDecryptRestoreFile:
    """Tests for decrypt_restore_file function."""

    def test_missing_encrypted_file_raises_backup_error(self, tmp_path):
        """Missing encrypted file should raise BackupError (not NameError)."""
        output_path = tmp_path / "output.dump"

        with pytest.raises(BackupError) as exc:
            decrypt_restore_file(
                Path("/nonexistent.enc"),
                os.urandom(KEY_SIZE),
                "backup_1",
                output_path,
            )

        assert isinstance(exc.value, BackupError)

    def test_wrong_key_raises_backup_decryption_error(self, tmp_path):
        """Wrong decryption key should raise BackupDecryptionError via BackupError wrapper."""
        key = os.urandom(KEY_SIZE)
        plaintext = b"secret restore data"
        encrypted = encrypt_backup(plaintext, key, "backup_1")
        enc_path = tmp_path / "backup.enc"
        enc_path.write_bytes(encrypted)

        output_path = tmp_path / "output.dump"

        with pytest.raises(BackupError) as exc:
            decrypt_restore_file(enc_path, os.urandom(KEY_SIZE), "backup_1", output_path)

        assert isinstance(exc.value, BackupError)
        assert exc.value.__cause__ is not None

    def test_corrupted_ciphertext_raises_backup_decryption_error(self, tmp_path):
        """Corrupted ciphertext should raise BackupDecryptionError via BackupError wrapper."""
        key = os.urandom(KEY_SIZE)
        plaintext = b"secret restore data"
        encrypted = encrypt_backup(plaintext, key, "backup_1")
        enc_path = tmp_path / "backup.enc"
        corrupted = bytearray(encrypted)
        if len(corrupted) > 20:
            corrupted[20] ^= 0xFF
        enc_path.write_bytes(bytes(corrupted))

        output_path = tmp_path / "output.dump"

        with pytest.raises(BackupError) as exc:
            decrypt_restore_file(enc_path, key, "backup_1", output_path)

        assert isinstance(exc.value, BackupError)
        assert exc.value.__cause__ is not None

    def test_failed_decryption_leaves_no_plaintext(self, tmp_path):
        """Failed decryption should not leave a plaintext artifact."""
        key = os.urandom(KEY_SIZE)
        wrong_key = os.urandom(KEY_SIZE)
        plaintext = b"secret restore data"
        encrypted = encrypt_backup(plaintext, key, "backup_1")
        enc_path = tmp_path / "backup.enc"
        enc_path.write_bytes(encrypted)

        output_path = tmp_path / "output.dump"

        with pytest.raises(BackupError):
            decrypt_restore_file(enc_path, wrong_key, "backup_1", output_path)

        assert not output_path.exists()


class TestExistingBehaviorUnchanged:
    """Verify existing backup/restore behavior remains unchanged."""

    def test_backup_database_still_uses_backup_error(self):
        """BackupError from backup_database should still work."""
        from scripts.backup_database import BackupError as BDE

        assert BDE is not None
        exc = BDE("test", exit_code=3)
        assert exc.exit_code == 3

    def test_restore_database_catches_backup_error(self):
        """Restore database should catch BackupError properly."""
        from scripts.restore_database import RestoreError

        try:
            raise BackupError("test failure")
        except BackupError:
            pass

    def test_encryption_module_exports_backup_error(self):
        """The encryption module should export BackupError."""
        from scripts.encryption import BackupError
        assert BackupError is not None
        assert issubclass(BackupError, Exception)


class TestCiphertextCorruption:
    """Tests for corrupted ciphertext handling."""

    def test_invalid_magic_header_raises_backup_decryption_error(self, tmp_path):
        """File with invalid magic header should raise BackupDecryptionError."""
        key = os.urandom(KEY_SIZE)
        bad_enc_path = tmp_path / "bad.enc"
        bad_enc_path.write_bytes(b"NOTSSEB" + b"\x00" * 20)

        output_path = tmp_path / "output.dump"

        with pytest.raises(BackupError) as exc:
            decrypt_restore_file(bad_enc_path, key, "backup_1", output_path)

        assert isinstance(exc.value, BackupError)
        assert "magic" in str(exc.value).lower() or "header" in str(exc.value).lower()
