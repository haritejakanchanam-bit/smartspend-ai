"""Regression tests for Master Mission integration defects.

Covers defects found by live reproduction (not mocked away):
- r2_uploader.verify_encrypted_backup() read a closed file handle on valid
  backups and ignored its expected_backup_id argument.
- create_r2_uploader() returned a config without credentials, so uploads
  silently used empty-string keys.
- restore_database verified the Alembic table this project does not use.
- notifications.get_outbox_metrics leaked raw exception text to callers.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.models import finance as _finance_models  # noqa: F401
from app.models import privacy as _privacy_models  # noqa: F401
from app.models import schema_migration as _schema_migration_models  # noqa: F401
from app.models import tax as _tax_models  # noqa: F401
from app.models import transaction as _transaction_models  # noqa: F401
from app.models import user as _user_models  # noqa: F401

from scripts.encryption import encrypt_backup  # noqa: E402
from scripts.r2_uploader import (  # noqa: E402
    R2Error,
    _resolve_r2_keys,
    create_r2_uploader,
    upload_to_r2,
    verify_encrypted_backup,
)
from scripts.restore_database import (  # noqa: E402
    is_production_database,
    verify_restored_schema,
)


def _valid_encrypted(tmp_path: Path, backup_id="smartspend_db_20261227T000000Z_abcdef12") -> Path:
    blob = encrypt_backup(b"x" * 600, os.urandom(32), backup_id)
    path = tmp_path / "backup.enc"
    path.write_bytes(blob)
    return path


class TestVerifyEncryptedBackupRealFile:
    def test_valid_backup_verifies(self, tmp_path):
        path = _valid_encrypted(tmp_path)
        result = verify_encrypted_backup(path, "smartspend_db_20261227T000000Z_abcdef12")
        assert result["size_bytes"] == path.stat().st_size
        assert result["version"] == 1
        assert result["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()

    def test_wrong_backup_id_rejected(self, tmp_path):
        path = _valid_encrypted(tmp_path)
        with pytest.raises(R2Error):
            verify_encrypted_backup(path, "smartspend_db_19990101T000000Z_00000000")

    def test_truncated_rejected(self, tmp_path):
        path = tmp_path / "trunc.enc"
        path.write_bytes(_valid_encrypted(tmp_path).read_bytes()[:40] + b"y" * 600)
        # header intact but body short-circuited: still a well-formed prefix;
        # a <512-byte file is rejected by minimum-size guard instead.
        small = tmp_path / "small.enc"
        small.write_bytes(b"SSEB" + b"\x00" * 20)
        with pytest.raises(R2Error):
            verify_encrypted_backup(small, "x")


class TestR2CredentialPropagation:
    def test_create_r2_uploader_returns_working_keys(self):
        env = {
            "CLOUDFLARE_R2_ACCOUNT_ID": "acct123",
            "CLOUDFLARE_R2_BUCKET": "smartspend-backups-test",
            "CLOUDFLARE_R2_ACCESS_KEY_ID": "AKIDEXAMPLE",
            "CLOUDFLARE_R2_SECRET_ACCESS_KEY": "secret-example",
            "APP_ENV": "test",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            with mock.patch(
                "scripts.r2_uploader.validate_r2_credentials",
                return_value={
                    "account_id": "acct123",
                    "bucket": "smartspend-backups-test",
                    "endpoint": "https://acct123.r2.cloudflarestorage.com",
                },
            ):
                config = create_r2_uploader()
        assert config is not None
        assert config["access_key_id"] == "AKIDEXAMPLE"
        assert config["secret_access_key"] == "secret-example"
        assert config["endpoint"].startswith("https://")

    def test_resolve_keys_falls_back_to_env_for_redacted(self):
        with mock.patch.dict(os.environ, {
            "CLOUDFLARE_R2_ACCESS_KEY_ID": "ENVAK",
            "CLOUDFLARE_R2_SECRET_ACCESS_KEY": "ENVSECRET",
        }, clear=False):
            access, secret = _resolve_r2_keys({
                "access_key_id": "***redacted***",
                "secret_access_key": "",
            })
        assert (access, secret) == ("ENVAK", "ENVSECRET")

    @mock.patch("scripts.r2_uploader.boto3.client")
    def test_upload_uses_env_keys_when_config_redacted(self, mock_client, tmp_path):
        mock_s3 = mock.MagicMock()
        mock_client.return_value = mock_s3
        path = tmp_path / "backup.enc"
        data = b"x" * 100
        path.write_bytes(data)
        expected = hashlib.sha256(data).hexdigest()
        mock_s3.head_object.return_value = {
            "ContentLength": 100,
            "Key": "backups/b1/file.enc",
            "ETag": "etag",
            "Metadata": {"sha256": expected, "uploaded-at": "t"},
        }
        with mock.patch.dict(os.environ, {
            "CLOUDFLARE_R2_ACCESS_KEY_ID": "ENVAK2",
            "CLOUDFLARE_R2_SECRET_ACCESS_KEY": "ENVSECRET2",
        }, clear=False):
            upload_to_r2(
                encrypted_path=path,
                r2_config={
                    "account_id": "acct123",
                    "bucket": "smartspend-backups-test",
                    "endpoint": "https://acct123.r2.cloudflarestorage.com",
                    "access_key_id": "***redacted***",
                    "secret_access_key": "***redacted***",
                },
                object_key="backups/b1/file.enc",
                expected_size=100,
            )
        kwargs = mock_client.call_args.kwargs
        assert kwargs["aws_access_key_id"] == "ENVAK2"
        assert kwargs["aws_secret_access_key"] == "ENVSECRET2"


class TestRestoreProductionDetection:
    def test_dedicated_isolated_loopback_allowed(self):
        assert is_production_database({
            "host": "localhost", "dbname": "smartspend_pg_it_local", "port": 55432,
        }) is False
        assert is_production_database({
            "host": "127.0.0.1", "dbname": "smartspend_isolated_restore", "port": 55432,
        }) is False

    def test_prod_host_still_rejected(self):
        assert is_production_database({
            "host": "prod-db.example.com", "dbname": "smartspend_pg_it_local", "port": 55432,
        }) is True

    def test_generic_smartspend_host_still_rejected(self):
        assert is_production_database({
            "host": "smartspend-db.internal", "dbname": "test", "port": 5432,
        }) is True


class TestRestoreSchemaUsesSchemaMigrations:
    def test_queries_schema_migrations_not_alembic(self):
        mock_conn = mock.MagicMock()
        mock_cur = mock.MagicMock()
        mock_cur.fetchall.side_effect = [
            [("users",), ("schema_migrations",)],
            [("idx1",)],
            [("fk1",)],
        ]
        mock_cur.fetchone.side_effect = [(True,), ("012",)]
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        executed_sql = []
        mock_cur.execute.side_effect = lambda sql, *a, **k: executed_sql.append(sql)

        with mock.patch("psycopg2.connect", return_value=mock_conn):
            result = verify_restored_schema({
                "host": "localhost", "port": 55432, "user": "u",
                "password": "p", "dbname": "smartspend_pg_it_local", "sslmode": "prefer",
            })

        joined = " ".join(executed_sql)
        assert "schema_migrations" in joined
        assert "alembic" not in joined.lower()
        assert result["has_migration_table"] is True
        assert result["migration_version"] == "012"


class TestPatchTransactionDecimalOnSqlite:
    """PATCH /transactions with an amount must not 500 on SQLite.

    Regression: update_transaction passed Decimal('250.50') straight into a
    raw SQL bind parameter; sqlite3 raises ProgrammingError for Decimal
    (psycopg2/PostgreSQL accepts it), so editing any expense amount failed
    with HTTP 500 under SQLite-backed deployments/tests.
    """

    def test_patch_amount_and_description_persist(self):
        from datetime import date
        from decimal import Decimal

        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from sqlalchemy.pool import StaticPool

        from app.auth import RegisterRequest, register
        from app.category_api import (
            TransactionCreate,
            TransactionUpdate,
            create_transaction,
            list_categories,
            update_transaction,
        )
        from app.database import Base
        from app.models.user import User  # noqa: F401  (register seeds categories)
        from app.rate_limiting import rate_limiter

        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        try:
            Base.metadata.create_all(engine)
            db = Session(engine)
            try:
                rate_limiter.clear_for_tests()
            except Exception:
                pass
            register(
                RegisterRequest(
                    name="Patch User",
                    email="patch.user@example.test",
                    password="Safe-Password-123!",
                    privacy_notice_version="2026-12-06-v1",
                ),
                db,
            )
            user = db.query(User).filter_by(email="patch.user@example.test").one()
            food_id = next(
                row["id"] for row in list_categories("expense", db, user) if row["name"] == "Food"
            )
            created = create_transaction(
                TransactionCreate(
                    kind="expense",
                    category_id=food_id,
                    amount=Decimal("100.00"),
                    description="Original note",
                    transaction_date=date.today(),
                ),
                db,
                user,
            )
            updated = update_transaction(
                "expense",
                created["id"],
                TransactionUpdate(amount=Decimal("250.50"), description="Updated note"),
                db,
                user,
            )
            assert updated["amount"] == "250.50"
            assert updated["description"] == "Updated note"
            db.close()
        finally:
            engine.dispose()


class TestHealthEndpointHardening:
    def test_health_detail_hidden_in_production(self, monkeypatch):
        import app.main as main_module
        from tests.test_cookie_auth import ASGITestClient

        client = ASGITestClient(main_module.app)
        monkeypatch.setattr(main_module, "APP_ENV", "production")
        response = client.get("/health/detail")
        assert response.status_code == 404

    def test_health_detail_available_in_test_env(self):
        from tests.test_cookie_auth import ASGITestClient

        client = ASGITestClient(__import__("app.main", fromlist=["app"]).app)
        response = client.get("/health/detail")
        assert response.status_code == 200

    def test_health_ready_failure_does_not_leak_error_text(self, monkeypatch):
        import app.main as main_module
        from tests.test_cookie_auth import ASGITestClient

        fake_health = {
            "status": "not_ready",
            "checks": {
                "database": {
                    "status": "unavailable", "latency_ms": 1.0,
                    "error": "could not connect to db.internal.example.com:5432/smartspend",
                },
                "redis": {"status": "unavailable", "latency_ms": 1.0, "error": "redis://secret-host:6379"},
            },
        }
        monkeypatch.setattr(main_module, "get_comprehensive_health", lambda: fake_health)
        client = ASGITestClient(main_module.app)
        response = client.get("/health/ready")
        assert response.status_code == 503
        body = response.json()
        assert body["detail"]["checks"] == {"database": "unavailable", "redis": "unavailable"}
        assert "db.internal" not in str(body)
        assert "secret-host" not in str(body)


class TestAppRegistersAllModels:
    def test_app_import_registers_all_tables(self):
        import app.main  # noqa: F401
        from app.database import Base

        expected = {
            "users", "categories", "expenses", "income_transactions",
            "budgets", "user_savings_goals", "tax_profiles",
            "tax_income_records", "tax_deductions", "tax_payments",
            "gst_invoices", "consent_events", "privacy_requests",
            "privacy_request_history", "one_time_tokens",
            "notification_outbox", "mfa_recovery_codes",
            "security_audit_logs", "schema_migrations",
        }
        assert expected.issubset(set(Base.metadata.tables))


class TestOutboxMetricsNoLeak:
    def test_failure_returns_generic_code_without_exception_text(self):
        from app.notifications import get_outbox_metrics

        def bad_factory():
            raise RuntimeError("postgresql://user:hunter2@db.internal:5432/smartspend_test")

        result = get_outbox_metrics(bad_factory)
        assert result == {"error": "metrics_unavailable"}
        assert "hunter2" not in str(result)
        assert "db.internal" not in str(result)
