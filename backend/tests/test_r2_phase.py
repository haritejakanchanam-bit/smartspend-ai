"""Deterministic mocked tests for Phase A-F R2 production-readiness changes.

All tests mock boto3 and the backup pipeline — no real Cloudflare R2
requests are ever made, and no credentials are used.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

import pytest
from botocore.exceptions import ClientError

# Ensure the backend package is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.r2_uploader import (  # noqa: E402
    MAX_RETRIES,
    R2CredentialError,
    R2EnvironmentError,
    R2IntegrityError,
    R2PermissionError,
    R2UploadError,
    create_r2_uploader,
    get_object_key,
    upload_to_r2,
    validate_bucket_for_environment,
    validate_r2_credentials,
    validate_r2_credentials_presence,
)
from scripts.backup_database import (  # noqa: E402
    BackupError,
    create_backup_and_upload_to_r2,
    R2_UPLOAD_AVAILABLE,
)
from scripts.retention import (  # noqa: E402
    execute_retention_cleanup,
    RetentionDecision,
)
ENV_VARS = {
    "CLOUDFLARE_R2_ACCOUNT_ID": "test-account-123",
    "CLOUDFLARE_R2_BUCKET": "smartspend-backups-test",
    "CLOUDFLARE_R2_ACCESS_KEY_ID": "test-access-key",
    "CLOUDFLARE_R2_SECRET_ACCESS_KEY": "test-secret-key",
}


def r2_config_dict(bucket="smartspend-backups-test"):
    return {
        "account_id": ENV_VARS["CLOUDFLARE_R2_ACCOUNT_ID"],
        "bucket": bucket,
        "endpoint": "https://test-account-123.r2.cloudflarestorage.com",
        "access_key_id": ENV_VARS["CLOUDFLARE_R2_ACCESS_KEY_ID"],
        "secret_access_key": ENV_VARS["CLOUDFLARE_R2_SECRET_ACCESS_KEY"],
    }

def make_client_error(code="AccessDenied"):
    return ClientError(
        {"Error": {"Code": code, "Message": "test error"}},
        "HeadBucket",
    )


class TestCredentialPresence:
    """Local credential validation requires no network or bucket permissions."""

    def test_all_present_passes(self):
        validate_r2_credentials_presence(
            ENV_VARS["CLOUDFLARE_R2_ACCOUNT_ID"],
            ENV_VARS["CLOUDFLARE_R2_BUCKET"],
            ENV_VARS["CLOUDFLARE_R2_ACCESS_KEY_ID"],
            ENV_VARS["CLOUDFLARE_R2_SECRET_ACCESS_KEY"],
        )

    @pytest.mark.parametrize("key", list(ENV_VARS))
    def test_missing_raises(self, key):
        bad = dict(ENV_VARS)
        bad[key] = ""
        with pytest.raises(R2CredentialError):
            validate_r2_credentials_presence(
                bad["CLOUDFLARE_R2_ACCOUNT_ID"],
                bad["CLOUDFLARE_R2_BUCKET"],
                bad["CLOUDFLARE_R2_ACCESS_KEY_ID"],
                bad["CLOUDFLARE_R2_SECRET_ACCESS_KEY"],
            )

    def test_account_id_with_whitespace_rejected(self):
        bad = dict(ENV_VARS)
        bad["CLOUDFLARE_R2_ACCOUNT_ID"] = "test-account 123"
        with pytest.raises(R2CredentialError):
            validate_r2_credentials_presence(
                bad["CLOUDFLARE_R2_ACCOUNT_ID"],
                bad["CLOUDFLARE_R2_BUCKET"],
                bad["CLOUDFLARE_R2_ACCESS_KEY_ID"],
                bad["CLOUDFLARE_R2_SECRET_ACCESS_KEY"],
            )


class TestCredentialAuthVsPermission:
    """Authentication failure is distinguished from missing permissions."""

    @mock.patch("scripts.r2_uploader.boto3.client")
    def test_no_credentials_is_auth_error(self, mock_client):
        import botocore.exceptions
        mock_client.side_effect = botocore.exceptions.NoCredentialsError()
        with pytest.raises(R2CredentialError):
            validate_r2_credentials(
                ENV_VARS["CLOUDFLARE_R2_ACCOUNT_ID"],
                ENV_VARS["CLOUDFLARE_R2_BUCKET"],
                ENV_VARS["CLOUDFLARE_R2_ACCESS_KEY_ID"],
                ENV_VARS["CLOUDFLARE_R2_SECRET_ACCESS_KEY"],
            )

    @mock.patch("scripts.r2_uploader.boto3.client")
    def test_access_denied_is_permission_error(self, mock_client):
        mock_s3 = mock.MagicMock()
        mock_client.return_value = mock_s3
        mock_s3.head_bucket.side_effect = make_client_error("AccessDenied")
        with pytest.raises(R2PermissionError):
            validate_r2_credentials(
                ENV_VARS["CLOUDFLARE_R2_ACCOUNT_ID"],
                ENV_VARS["CLOUDFLARE_R2_BUCKET"],
                ENV_VARS["CLOUDFLARE_R2_ACCESS_KEY_ID"],
                ENV_VARS["CLOUDFLARE_R2_SECRET_ACCESS_KEY"],
            )

    @mock.patch("scripts.r2_uploader.boto3.client")
    def test_bucket_not_found_is_credential_error(self, mock_client):
        mock_s3 = mock.MagicMock()
        mock_client.return_value = mock_s3
        mock_s3.head_bucket.side_effect = make_client_error("NotFound")
        with pytest.raises(R2CredentialError):
            validate_r2_credentials(
                ENV_VARS["CLOUDFLARE_R2_ACCOUNT_ID"],
                ENV_VARS["CLOUDFLARE_R2_BUCKET"],
                ENV_VARS["CLOUDFLARE_R2_ACCESS_KEY_ID"],
                ENV_VARS["CLOUDFLARE_R2_SECRET_ACCESS_KEY"],
            )

    @mock.patch("scripts.r2_uploader.boto3.client")
    def test_success_returns_config(self, mock_client):
        mock_s3 = mock.MagicMock()
        mock_client.return_value = mock_s3
        mock_s3.head_bucket.return_value = {}
        result = validate_r2_credentials(
            ENV_VARS["CLOUDFLARE_R2_ACCOUNT_ID"],
            ENV_VARS["CLOUDFLARE_R2_BUCKET"],
            ENV_VARS["CLOUDFLARE_R2_ACCESS_KEY_ID"],
            ENV_VARS["CLOUDFLARE_R2_SECRET_ACCESS_KEY"],
        )
        assert result["bucket"] == ENV_VARS["CLOUDFLARE_R2_BUCKET"]


class TestBucketEnvironmentSeparation:
    """Bucket names must match the deployment environment."""

    def test_dev_bucket_in_dev_passes(self):
        validate_bucket_for_environment("acc", "smartspend-backups-dev", "development")

    def test_test_bucket_in_test_passes(self):
        validate_bucket_for_environment("acc", "smartspend-backups-test", "test")

    def test_prod_bucket_in_prod_passes(self):
        validate_bucket_for_environment("acc", "smartspend-backups-prod", "production")

    def test_prod_bucket_in_dev_fails(self):
        with pytest.raises(R2EnvironmentError):
            validate_bucket_for_environment(
                "acc", "smartspend-backups-prod", "development"
            )

    def test_dev_bucket_in_prod_fails(self):
        with pytest.raises(R2EnvironmentError):
            validate_bucket_for_environment("acc", "smartspend-backups-dev", "production")

    def test_untagged_bucket_in_dev_fails(self):
        with pytest.raises(R2EnvironmentError):
            validate_bucket_for_environment("acc", "smartspend-backups", "development")

    def test_create_r2_uploader_rejects_mismatched_env(self):
        with mock.patch.dict(os.environ, ENV_VARS, clear=False):
            with mock.patch.dict(os.environ, {"APP_ENV": "production"}, clear=False):
                assert create_r2_uploader() is None
            with mock.patch.dict(os.environ, {"APP_ENV": "test"}, clear=False):
                with mock.patch("scripts.r2_uploader.validate_r2_credentials") as mock_val:
                    mock_val.return_value = {
                        "bucket": "smartspend-backups-test",
                        "endpoint": "https://x.r2.cloudflarestorage.com",
                    }
                    assert create_r2_uploader() is not None


class TestObjectOverwritePrevention:
    """Never overwrite an existing backup object — keys embed random suffix."""

    def test_keys_for_same_backup_are_unique(self):
        keys = {
            get_object_key("smartspend_db_20240115T120000Z_abcdef12", "20240115T120000Z")
            for _ in range(50)
        }
        assert len(keys) == 50
        for key in keys:
            assert key.startswith("backups/")
            assert key.endswith(".enc")

    @mock.patch("scripts.r2_uploader.boto3.client")
    def test_upload_records_sha256_metadata(self, mock_client):
        mock_s3 = mock.MagicMock()
        mock_client.return_value = mock_s3
        # Pre-computed SHA-256 of 100 x bytes
        expected_sha256 = "09ecb6ebc8bcefc733f6f2ec44f791abeed6a99edf0cc31519637898aebd52d8"
        mock_s3.head_object.return_value = {
            "ContentLength": 100,
            "Key": "backups/b1/file.enc",
            "ETag": "abc123",
            "Metadata": {"sha256": expected_sha256, "uploaded-at": "t"},
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "backup.enc"
            p.write_bytes(b"x" * 100)
            result = upload_to_r2(
                encrypted_path=p,
                r2_config=r2_config_dict(),
                object_key="backups/b1/file.enc",
                expected_size=100,
            )
        assert result["sha256_local"] == expected_sha256

    @mock.patch("scripts.r2_uploader.boto3.client")
    def test_missing_checksum_metadata_rejected(self, mock_client):
        mock_s3 = mock.MagicMock()
        mock_client.return_value = mock_s3
        mock_s3.head_object.return_value = {
            "ContentLength": 100,
            "Key": "backups/b1/file.enc",
            "ETag": "abc123",
            "Metadata": {"uploaded-at": "t"},  # no sha256
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "backup.enc"
            p.write_bytes(b"x" * 100)
            with pytest.raises(R2IntegrityError):
                upload_to_r2(
                    encrypted_path=p,
                    r2_config=r2_config_dict(),
                    object_key="backups/b1/file.enc",
                    expected_size=100,
                )

    @mock.patch("scripts.r2_uploader.boto3.client")
    def test_checksum_mismatch_metadata_rejected(self, mock_client):
        mock_s3 = mock.MagicMock()
        mock_client.return_value = mock_s3
        mock_s3.head_object.return_value = {
            "ContentLength": 100,
            "Key": "backups/b1/file.enc",
            "ETag": "abc123",
            "Metadata": {"sha256": "wronghash", "uploaded-at": "t"},
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "backup.enc"
            p.write_bytes(b"x" * 100)
            with pytest.raises(R2IntegrityError):
                upload_to_r2(
                    encrypted_path=p,
                    r2_config=r2_config_dict(),
                    object_key="backups/b1/file.enc",
                    expected_size=100,
                )

    @mock.patch("scripts.r2_uploader.boto3.client")
    def test_retry_exhaustion_raises(self, mock_client):
        mock_s3 = mock.MagicMock()
        mock_client.return_value = mock_s3
        mock_s3.upload_file.side_effect = ClientError(
            {"Error": {"Code": "SlowDown", "Message": "busy"}}, "PutObject"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "backup.enc"
            p.write_bytes(b"x" * 100)
            with pytest.raises(R2UploadError):
                upload_to_r2(
                    encrypted_path=p,
                    r2_config=r2_config_dict(),
                    object_key="backups/b1/file.enc",
                    expected_size=100,
                )
        assert mock_s3.upload_file.call_count == MAX_RETRIES

    @mock.patch("scripts.r2_uploader.boto3.client")
    def test_download_returns_checksum(self, mock_client):
        from scripts.restore_database import download_backup_from_r2
        mock_s3 = mock.MagicMock()
        mock_client.return_value = mock_s3
        with tempfile.TemporaryDirectory() as tmpdir:
            local = Path(tmpdir) / "downloaded.enc"

            def fake_download(bucket, key, filename):
                Path(filename).write_bytes(b"corrupted-content")
            mock_s3.download_file.side_effect = fake_download
            result = download_backup_from_r2(
                r2_config=r2_config_dict(),
                object_key="backups/b1/file.enc",
                local_path=local,
            )
        assert result["sha256"] == hashlib.sha256(b"corrupted-content").hexdigest()


class TestBackupOrchestration:
    """End-to-end (mocked) backup -> encrypt -> upload -> verify -> manifest."""

    @mock.patch("scripts.backup_database.create_backup")
    @mock.patch("scripts.backup_database.create_r2_uploader")
    @mock.patch("scripts.backup_database.upload_encrypted_backup_to_r2")
    def test_success_records_verified_manifest(self, mock_upload, mock_create_r2, mock_create_backup, tmp_path):
        dump_path = tmp_path / "smartspend_db_20240115T120000Z_abcdef12.dump"
        meta_path = tmp_path / "smartspend_db_20240115T120000Z_abcdef12.json"
        enc_path = tmp_path / "smartspend_db_20240115T120000Z_abcdef12.enc"
        dump_path.write_bytes(b"dump")
        enc_path.write_bytes(b"enc")

        mock_create_backup.return_value = (dump_path, meta_path, {
            "backup_id": "smartspend_db_20240115T120000Z_abcdef12",
            "created_at_utc": "2024-01-15T12:00:00+00:00",
            "sha256": "localsha",
            "size_bytes": 100,
        })
        mock_create_r2.return_value = r2_config_dict()
        mock_upload.return_value = {
            "metadata": {
                "status": "completed",
                "r2_object_key": "backups/b1/file.enc",
                "remote_size": 123,
                "local_sha256": "localsha",
            }
        }

        dump, meta, manifest = create_backup_and_upload_to_r2(
            output_dir=tmp_path, app_env="test"
        )

        assert manifest["status"] == "completed"
        assert manifest["r2_upload"]["status"] == "completed"
        assert manifest["r2_upload"]["object_key"] == "backups/b1/file.enc"
        assert manifest["r2_upload"]["remote_size"] == 123
        assert manifest["local_sha256"] == "localsha"
        stored = json.loads(meta_path.read_text())
        assert stored["r2_upload"]["status"] == "completed"

    @mock.patch("scripts.backup_database.create_backup")
    @mock.patch("scripts.backup_database.create_r2_uploader")
    @mock.patch("scripts.backup_database.upload_encrypted_backup_to_r2")
    def test_upload_failure_preserves_local_backup(self, mock_upload, mock_create_r2, mock_create_backup, tmp_path):
        dump_path = tmp_path / "b.dump"
        meta_path = tmp_path / "b.json"
        enc_path = tmp_path / "b.enc"
        dump_path.write_bytes(b"dump")
        enc_path.write_bytes(b"enc")

        mock_create_backup.return_value = (dump_path, meta_path, {
            "backup_id": "b1",
            "created_at_utc": "2024-01-15T12:00:00+00:00",
            "sha256": "localsha",
            "size_bytes": 100,
        })
        mock_create_r2.return_value = r2_config_dict()
        mock_upload.side_effect = R2UploadError("boom", exit_code=1)

        dump, meta, manifest = create_backup_and_upload_to_r2(
            output_dir=tmp_path, app_env="test"
        )

        assert manifest["status"] == "completed_local_only"
        assert manifest["r2_upload"]["status"] == "failed"
        assert manifest["r2_upload"]["error"] == "boom"
        assert enc_path.exists()

    @mock.patch("scripts.backup_database.create_backup")
    @mock.patch("scripts.backup_database.create_r2_uploader")
    def test_r2_not_configured_keeps_local_backup(self, mock_create_r2, mock_create_backup, tmp_path):
        dump_path = tmp_path / "b.dump"
        meta_path = tmp_path / "b.json"
        enc_path = tmp_path / "b.enc"
        dump_path.write_bytes(b"dump")
        enc_path.write_bytes(b"enc")

        mock_create_backup.return_value = (dump_path, meta_path, {
            "backup_id": "b1",
            "created_at_utc": "2024-01-15T12:00:00+00:00",
            "sha256": "localsha",
            "size_bytes": 100,
        })
        mock_create_r2.return_value = None

        dump, meta, manifest = create_backup_and_upload_to_r2(
            output_dir=tmp_path, app_env="test"
        )

        assert manifest["status"] == "completed_local_only"
        assert manifest["r2_upload"]["status"] == "skipped_not_configured"
        assert enc_path.exists()

    @mock.patch("scripts.backup_database.create_backup")
    def test_missing_r2_module_raises(self, mock_create_backup, tmp_path):
        dump_path = tmp_path / "b.dump"
        dump_path.write_bytes(b"dump")
        mock_create_backup.return_value = (dump_path, tmp_path / "b.json", {
            "backup_id": "b1",
            "created_at_utc": "t",
            "sha256": "s",
            "size_bytes": 1,
        })
        with mock.patch("scripts.backup_database.R2_UPLOAD_AVAILABLE", False):
            with pytest.raises(BackupError):
                create_backup_and_upload_to_r2(output_dir=tmp_path)


class TestDeletePrefixEnforcement:
    """Malicious/malformed keys must never be deleted."""

    def test_outside_prefix_blocked(self):
        from scripts.retention import RetentionDecision

        mock_s3 = mock.MagicMock()
        mock_s3.head_object.return_value = {}
        decisions = [
            RetentionDecision(
                key="other-app/secrets.json", action="delete", reason="x"
            ),
            RetentionDecision(
                key="backups/../escape.enc", action="delete", reason="x"
            ),
        ]
        result = execute_retention_cleanup(mock_s3, "bucket", decisions, dry_run=False)
        assert result["failed_count"] == 2
        mock_s3.delete_object.assert_not_called()


class TestManifestRecovery:
    """A failed upload manifest can be retried successfully."""

    @mock.patch("scripts.backup_database.create_backup")
    @mock.patch("scripts.backup_database.create_r2_uploader")
    @mock.patch("scripts.backup_database.upload_encrypted_backup_to_r2")
    def test_retry_after_failure_succeeds(self, mock_upload, mock_create_r2, mock_create_backup, tmp_path):
        dump_path = tmp_path / "b.dump"
        meta_path = tmp_path / "b.json"
        enc_path = tmp_path / "b.enc"
        dump_path.write_bytes(b"dump")
        enc_path.write_bytes(b"enc")

        mock_create_backup.return_value = (dump_path, meta_path, {
            "backup_id": "b1",
            "created_at_utc": "2024-01-15T12:00:00+00:00",
            "sha256": "localsha",
            "size_bytes": 100,
        })
        mock_create_r2.return_value = r2_config_dict()
        # First attempt fails, second succeeds
        mock_upload.side_effect = [
            R2UploadError("transient", exit_code=1),
            {
                "metadata": {
                    "status": "completed",
                    "r2_object_key": "backups/b1/retry.enc",
                    "remote_size": 123,
                    "local_sha256": "localsha",
                }
            },
        ]

        # First attempt: failure
        _, _, manifest1 = create_backup_and_upload_to_r2(
            output_dir=tmp_path, app_env="test"
        )
        assert manifest1["r2_upload"]["status"] == "failed"

        # Second attempt: success (simulates operator retry after fixing env)
        mock_upload.side_effect = None
        mock_upload.return_value = {
            "metadata": {
                "status": "completed",
                "r2_object_key": "backups/b1/retry.enc",
                "remote_size": 123,
                "local_sha256": "localsha",
            }
        }
        _, _, manifest2 = create_backup_and_upload_to_r2(
            output_dir=tmp_path, app_env="test"
        )
        assert manifest2["r2_upload"]["status"] == "completed"
        stored = json.loads(meta_path.read_text())
        assert stored["r2_upload"]["status"] == "completed"
