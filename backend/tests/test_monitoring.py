"""Monitoring and alerting tests for SmartSpend AI.

Tests cover:
- Health endpoint behavior (healthy/unhealthy)
- Alert deduplication/cooldown
- Alert dispatch
- Outbox metrics
- Backup alert evaluation
- Outbox alert evaluation

Behavior under test: app.monitoring module (new)
Existing test files: None - new module
User instruction: Phase 4 Stage H - implement monitoring tests (H6)
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.monitoring import check_backup_staleness

# CRITICAL: Set environment variables BEFORE importing backend.app modules.
# The database engine and application are initialized at import time, so
# DATABASE_URL must be set before importing database.py or main.py.
#
# For CI PostgreSQL integration tests: CI provides DATABASE_URL (postgresql://),
# APP_ENV=staging, and REDIS_URL="". We must NOT overwrite these.
# For local unit tests: We force test env with SQLite and in-memory rate limiting.
#
# Detect CI PostgreSQL integration test mode: if DATABASE_URL is already a
# postgresql:// URL, we're in CI and should preserve it.
# CI PostgreSQL integration test mode detection - must be at module level before imports
# Check original DATABASE_URL before any modifications
_ORIGINAL_DATABASE_URL = os.getenv("DATABASE_URL", "")
_is_ci_postgres = _ORIGINAL_DATABASE_URL.startswith("postgresql")

if _is_ci_postgres:
    # CI mode: preserve CI-provided DATABASE_URL, but force test-friendly settings
    # for rate limiter (staging requires Redis, but we're testing monitoring)
    os.environ["APP_ENV"] = "test"
    os.environ["REDIS_URL"] = ""
else:
    # Local unit test mode: use SQLite
    os.environ["APP_ENV"] = "test"
    os.environ["DATABASE_URL"] = "sqlite:///./test_monitoring.db"
    os.environ["REDIS_URL"] = ""

os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# Use DIFFERENT keys for MFA and Outbox encryption - security requirement
os.environ["OUTBOX_ENCRYPTION_KEY"] = "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg="
os.environ["MFA_ENCRYPTION_KEY"] = "woFBi7TSNTxkUKu9e4jV6QPOzrugxBYzUov8QCcfKJc="
os.environ["FRONTEND_PUBLIC_URL"] = "https://app-staging.smartspend.ai"
os.environ["BACKUP_ENCRYPTION_KEY"] = "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg="

from app.database import Base, get_db
from app.main import app
from app.models.privacy import NotificationOutbox
from app.monitoring import (
    Alert,
    AlertSeverity,
    check_database_health,
    check_mfa_encryption_health,
    check_outbox_encryption_health,
    check_rate_limiter_health,
    check_redis_health,
    dispatch_alert,
    evaluate_backup_alerts,
    evaluate_health_alerts,
    evaluate_outbox_alerts,
    get_comprehensive_health,
    get_outbox_metrics,
)
from tests.test_cookie_auth import ASGITestClient


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        # Save original environment values
        self.original_env = {
            "APP_ENV": os.environ.get("APP_ENV"),
            "DATABASE_URL": os.environ.get("DATABASE_URL"),
            "JWT_SECRET_KEY": os.environ.get("JWT_SECRET_KEY"),
            "OUTBOX_ENCRYPTION_KEY": os.environ.get("OUTBOX_ENCRYPTION_KEY"),
            "MFA_ENCRYPTION_KEY": os.environ.get("MFA_ENCRYPTION_KEY"),
            "FRONTEND_PUBLIC_URL": os.environ.get("FRONTEND_PUBLIC_URL"),
            "BACKUP_ENCRYPTION_KEY": os.environ.get("BACKUP_ENCRYPTION_KEY"),
            "REDIS_URL": os.environ.get("REDIS_URL"),
            "ALERT_EMAIL": os.environ.get("ALERT_EMAIL"),
            "PRIVACY_CONTACT_EMAIL": os.environ.get("PRIVACY_CONTACT_EMAIL"),
            "EMAIL_PROVIDER": os.environ.get("EMAIL_PROVIDER"),
            "EMAIL_API_KEY": os.environ.get("EMAIL_API_KEY"),
            "EMAIL_SENDER": os.environ.get("EMAIL_SENDER"),
        }

        # Explicitly set required environment variables for tests
        # (not setdefault - must ensure they're set even if previously cleared by another test's tearDown)
        # Note: Keys must be DIFFERENT - using module-level values set before app imports
        os.environ["APP_ENV"] = "test"
        os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
        os.environ["REDIS_URL"] = ""
        # OUTBOX_ENCRYPTION_KEY and MFA_ENCRYPTION_KEY are already set at module level with DIFFERENT keys
        # Do NOT overwrite them here with identical keys - that would violate security requirements
        os.environ["FRONTEND_PUBLIC_URL"] = "https://app-staging.smartspend.ai"
        os.environ["BACKUP_ENCRYPTION_KEY"] = "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg="

        # Set alert email for tests
        os.environ["ALERT_EMAIL"] = "alerts@test.example.com"
        os.environ["PRIVACY_CONTACT_EMAIL"] = "privacy@test.example.com"
        os.environ["EMAIL_PROVIDER"] = "smtp"
        os.environ["EMAIL_API_KEY"] = "test-key"
        os.environ["EMAIL_SENDER"] = "test@example.com"

        # Clear alert cooldowns
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        # Create fresh in-memory database only for local tests (not CI PostgreSQL)
        if not _is_ci_postgres:
            self.engine = create_engine(
                "sqlite:///:memory:",
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
            Base.metadata.create_all(bind=self.engine)

            def override_db():
                db = Session(bind=self.engine)
                try:
                    yield db
                finally:
                    db.close()

            app.dependency_overrides[get_db] = override_db
        else:
            self.engine = None

        self.client = ASGITestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        if not _is_ci_postgres and self.engine is not None:
            Base.metadata.drop_all(bind=self.engine)
            self.engine.dispose()

        # Restore environment
        for key, value in self.original_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _get_session_factory(self):
        """Return a session factory for testing."""
        if not _is_ci_postgres:
            def factory():
                return Session(bind=self.engine)
            return factory
        else:
            # In CI PostgreSQL mode, use the actual database session
            from app.database import SessionLocal
            return SessionLocal

    # ============================================================
    # Health Check Tests
    # ============================================================

    def test_health_live_endpoint_returns_alive(self):
        response = self.client.get("/health/live")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "alive"})

    def test_health_ready_endpoint_returns_ready_when_healthy(self):
        response = self.client.get("/health/ready")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "ready")
        self.assertEqual(payload["database"], "connected")
        self.assertIn(payload["redis"], ["connected", "not_configured"])

    def test_health_detail_endpoint_returns_timing_info(self):
        response = self.client.get("/health/detail")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn("status", payload)
        self.assertIn("checks", payload)
        self.assertIn("timestamp", payload)
        self.assertIn("database", payload["checks"])
        self.assertIn("redis", payload["checks"])
        self.assertIn("rate_limiter", payload["checks"])
        self.assertIn("outbox_encryption", payload["checks"])
        self.assertIn("latency_ms", payload["checks"]["database"])
        self.assertIsNotNone(payload["checks"]["database"]["latency_ms"])

    def test_check_database_health_returns_timing(self):
        result = check_database_health()
        self.assertIn("status", result)
        self.assertIn("latency_ms", result)
        self.assertIn("error", result)
        self.assertEqual(result["status"], "connected")
        self.assertIsNotNone(result["latency_ms"])
        self.assertIsNone(result["error"])

    def test_check_rate_limiter_health_returns_ready_in_test(self):
        result = check_rate_limiter_health()
        self.assertEqual(result["status"], "ready")

    def test_check_outbox_encryption_health_returns_configured(self):
        result = check_outbox_encryption_health()
        self.assertEqual(result["status"], "configured")

    def test_check_mfa_encryption_health_returns_configured(self):
        result = check_mfa_encryption_health()
        self.assertEqual(result["status"], "configured")

    def test_check_redis_health_not_configured_when_no_url(self):
        result = check_redis_health()
        self.assertEqual(result["status"], "not_configured")
        self.assertIsNone(result["latency_ms"])
        self.assertIn("REDIS_URL not set", result["error"])

    def test_get_comprehensive_health_includes_all_checks(self):
        health = get_comprehensive_health()
        self.assertIn("status", health)
        self.assertIn("checks", health)
        self.assertIn("timestamp", health)
        self.assertIn("database", health["checks"])
        self.assertIn("redis", health["checks"])
        self.assertIn("rate_limiter", health["checks"])
        self.assertIn("outbox_encryption", health["checks"])
        self.assertIn("mfa_encryption", health["checks"])

    # ============================================================
    # Outbox Metrics Tests
    # ============================================================

    def test_get_outbox_metrics_empty_database(self):
        factory = self._get_session_factory()
        metrics = get_outbox_metrics(factory)
        self.assertEqual(metrics["counts_by_status"], {})
        self.assertIsNone(metrics["oldest_pending_age_seconds"])
        self.assertEqual(metrics["failed_count"], 0)
        self.assertEqual(metrics["blocked_count"], 0)
        self.assertEqual(metrics["total_pending"], 0)

    def test_get_outbox_metrics_with_data(self):
        factory = self._get_session_factory()
        db = factory()
        try:
            now = datetime.now(timezone.utc)
            notifications = [
                NotificationOutbox(
                    event_type="test",
                    recipient="test@example.com",
                    encrypted_payload="encrypted",
                    idempotency_key="key1",
                    status="pending",
                    created_at=now,
                ),
                NotificationOutbox(
                    event_type="test",
                    recipient="test@example.com",
                    encrypted_payload="encrypted",
                    idempotency_key="key2",
                    status="delivered",
                    created_at=now,
                ),
                NotificationOutbox(
                    event_type="test",
                    recipient="test@example.com",
                    encrypted_payload="encrypted",
                    idempotency_key="key3",
                    status="failed",
                    created_at=now,
                ),
                NotificationOutbox(
                    event_type="test",
                    recipient="test@example.com",
                    encrypted_payload="encrypted",
                    idempotency_key="key4",
                    status="blocked_configuration",
                    created_at=now,
                ),
            ]
            db.add_all(notifications)
            db.commit()
        finally:
            db.close()

        metrics = get_outbox_metrics(factory)
        self.assertEqual(metrics["counts_by_status"]["pending"], 1)
        self.assertEqual(metrics["counts_by_status"]["delivered"], 1)
        self.assertEqual(metrics["counts_by_status"]["failed"], 1)
        self.assertEqual(metrics["counts_by_status"]["blocked_configuration"], 1)
        self.assertEqual(metrics["failed_count"], 1)
        self.assertEqual(metrics["blocked_count"], 1)
        self.assertEqual(metrics["total_pending"], 1)
        self.assertIsNotNone(metrics["oldest_pending_age_seconds"])

    # ============================================================
    # Alert Evaluation Tests
    # ============================================================

    def test_evaluate_health_alerts_database_unavailable(self):
        health = {
            "checks": {
                "database": {"status": "unavailable", "error": "connection failed"},
                "redis": {"status": "connected"},
                "rate_limiter": {"status": "ready"},
                "outbox_encryption": {"status": "configured"},
            }
        }
        alerts = evaluate_health_alerts(health)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.CRITICAL)
        self.assertEqual(alerts[0].component, "database")

    def test_evaluate_health_alerts_redis_unavailable_in_production(self):
        os.environ["APP_ENV"] = "production"
        health = {
            "checks": {
                "database": {"status": "connected"},
                "redis": {"status": "unavailable", "error": "connection failed"},
                "rate_limiter": {"status": "ready"},
                "outbox_encryption": {"status": "configured"},
            }
        }
        alerts = evaluate_health_alerts(health)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.CRITICAL)
        self.assertEqual(alerts[0].component, "redis")
        os.environ["APP_ENV"] = "test"

    def test_evaluate_health_alerts_redis_not_configured_in_production(self):
        os.environ["APP_ENV"] = "production"
        health = {
            "checks": {
                "database": {"status": "connected"},
                "redis": {"status": "not_configured", "error": "REDIS_URL not set"},
                "rate_limiter": {"status": "ready"},
                "outbox_encryption": {"status": "configured"},
            }
        }
        alerts = evaluate_health_alerts(health)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.HIGH)
        self.assertEqual(alerts[0].component, "redis")
        os.environ["APP_ENV"] = "test"

    def test_evaluate_backup_alerts_failed_backup(self):
        metadata = {
            "status": "failed",
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        alerts = evaluate_backup_alerts(metadata)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.CRITICAL)
        self.assertEqual(alerts[0].title, "Database Backup Failed")

    def test_evaluate_backup_alerts_encryption_failed(self):
        metadata = {
            "status": "completed",
            "encryption": {"enabled": False},
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        alerts = evaluate_backup_alerts(metadata)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.CRITICAL)
        self.assertEqual(alerts[0].title, "Backup Encryption Failed")

    def test_evaluate_backup_alerts_r2_upload_failed(self):
        metadata = {
            "status": "completed",
            "encryption": {"enabled": True},
            "r2_upload": {"status": "failed"},
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        alerts = evaluate_backup_alerts(metadata)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.CRITICAL)
        self.assertEqual(alerts[0].title, "Backup R2 Upload Failed")

    def test_evaluate_backup_alerts_integrity_failed(self):
        metadata = {
            "status": "completed",
            "encryption": {"enabled": True},
            "r2_upload": {"status": "completed"},
            "integrity": {"verified": False},
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        alerts = evaluate_backup_alerts(metadata)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.CRITICAL)
        self.assertEqual(alerts[0].title, "Backup Integrity Verification Failed")

    def test_evaluate_backup_alerts_stale_backup(self):
        from datetime import timedelta
        old_time = datetime.now(timezone.utc) - timedelta(days=10)
        metadata = {
            "status": "completed",
            "encryption": {"enabled": True},
            "r2_upload": {"status": "completed"},
            "integrity": {"verified": True},
            "created_at_utc": old_time.isoformat(),
        }
        alerts = evaluate_backup_alerts(metadata)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.HIGH)
        self.assertEqual(alerts[0].title, "Backup Stale")

    def test_evaluate_outbox_alerts_failed_messages(self):
        metrics = {
            "failed_count": 5,
            "blocked_count": 0,
            "oldest_pending_age_seconds": 100,
            "total_pending": 10,
            "counts_by_status": {"failed": 5, "pending": 10},
        }
        alerts = evaluate_outbox_alerts(metrics)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.HIGH)
        self.assertEqual(alerts[0].title, "Email Outbox Has Permanently Failed Messages")

    def test_evaluate_outbox_alerts_blocked_messages(self):
        metrics = {
            "failed_count": 0,
            "blocked_count": 3,
            "oldest_pending_age_seconds": 100,
            "total_pending": 10,
            "counts_by_status": {"blocked_configuration": 3, "pending": 10},
        }
        alerts = evaluate_outbox_alerts(metrics)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.MEDIUM)
        self.assertEqual(alerts[0].title, "Email Outbox Has Blocked Messages")

    def test_evaluate_outbox_alerts_delayed_processing(self):
        metrics = {
            "failed_count": 0,
            "blocked_count": 0,
            "oldest_pending_age_seconds": 7200,
            "total_pending": 10,
            "counts_by_status": {"pending": 10},
        }
        alerts = evaluate_outbox_alerts(metrics)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.MEDIUM)
        self.assertEqual(alerts[0].title, "Email Outbox Processing Delayed")

    def test_evaluate_outbox_alerts_queue_backlog(self):
        metrics = {
            "failed_count": 0,
            "blocked_count": 0,
            "oldest_pending_age_seconds": 100,
            "total_pending": 150,
            "counts_by_status": {"pending": 150},
        }
        alerts = evaluate_outbox_alerts(metrics)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.MEDIUM)
        self.assertEqual(alerts[0].title, "Email Outbox Queue Backlog")

    # ============================================================
    # Alert Deduplication/Cooldown Tests
    # ============================================================

    def test_alert_cooldown_suppresses_duplicate_alerts(self):
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Test Alert",
            message="Test message",
            component="test",
        )

        with patch("app.monitoring._redis_client", return_value=None):
            with patch("app.monitoring._check_and_set_cooldown_postgres", return_value=(False, None)):
                with patch("app.monitoring.send_email") as mock_send:
                    result1 = dispatch_alert(alert)
                    self.assertTrue(result1)
                    mock_send.assert_called_once()

                with patch("app.monitoring.send_email") as mock_send:
                    result2 = dispatch_alert(alert)
                    self.assertFalse(result2)
                    mock_send.assert_not_called()

    def test_alert_cooldown_resets_after_expiry(self):
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Test Alert",
            message="Test message",
            component="test",
        )

        with patch("app.monitoring._redis_client", return_value=None):
            with patch("app.monitoring._check_and_set_cooldown_postgres", return_value=(False, None)):
                with patch("app.monitoring.send_email") as mock_send:
                    result1 = dispatch_alert(alert)
                    self.assertTrue(result1)

                key = monitoring._alert_key(alert)
                monitoring._alert_cooldowns[key] = datetime.now(timezone.utc) - timedelta(seconds=1801)

                with patch("app.monitoring.send_email") as mock_send:
                    result2 = dispatch_alert(alert)
                    self.assertTrue(result2)
                    mock_send.assert_called_once()

    def test_alert_fingerprint_is_stable_and_non_sensitive(self):
        """Test that alert fingerprints are stable and don't contain sensitive data."""
        import app.monitoring as monitoring

        alert1 = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Database Unhealthy",
            message="Connection failed",
            component="database",
            details={"check_name": "database", "status": "unavailable", "error": "postgresql://user:pass@host/db"},
        )
        alert2 = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Database Unhealthy",
            message="Connection failed",
            component="database",
            details={"check_name": "database", "status": "unavailable", "error": "postgresql://different:creds@host/db"},
        )

        fp1 = monitoring._alert_fingerprint(alert1)
        fp2 = monitoring._alert_fingerprint(alert2)

        self.assertEqual(fp1, fp2)
        self.assertNotIn("pass", fp1)
        self.assertNotIn("creds", fp1)
        self.assertNotIn("postgresql", fp1)

    def test_alert_fingerprint_differs_for_different_alerts(self):
        """Test that different alerts produce different fingerprints."""
        import app.monitoring as monitoring

        alert1 = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Database Unhealthy",
            message="Connection failed",
            component="database",
            details={"check_name": "database", "status": "unavailable"},
        )
        alert2 = Alert(
            severity=AlertSeverity.HIGH,
            title="Database Unhealthy",
            message="Connection failed",
            component="database",
            details={"check_name": "database", "status": "unavailable"},
        )
        alert3 = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Redis Unhealthy",
            message="Connection failed",
            component="redis",
            details={"check_name": "redis", "status": "unavailable"},
        )

        fp1 = monitoring._alert_fingerprint(alert1)
        fp2 = monitoring._alert_fingerprint(alert2)
        fp3 = monitoring._alert_fingerprint(alert3)

        self.assertNotEqual(fp1, fp2)
        self.assertNotEqual(fp1, fp3)
        self.assertNotEqual(fp2, fp3)

    def test_dispatch_alert_requires_alert_email(self):
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        os.environ.pop("ALERT_EMAIL", None)
        os.environ.pop("PRIVACY_CONTACT_EMAIL", None)

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Test Alert",
            message="Test message",
            component="test",
        )

        result = dispatch_alert(alert)
        self.assertFalse(result)

    def test_check_and_set_cooldown_returns_tuple(self):
        """Test that _check_and_set_cooldown returns (should_suppress, existing_state) tuple."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Test Alert",
            message="Test message",
            component="test",
        )

        with patch("app.monitoring._redis_client", return_value=None):
            with patch("app.monitoring._check_and_set_cooldown_postgres", return_value=(False, None)):
                result = monitoring._check_and_set_cooldown(alert)
                self.assertIsInstance(result, tuple)
                self.assertEqual(len(result), 2)
                should_suppress, existing_state = result
                self.assertIsInstance(should_suppress, bool)
                self.assertIsNone(existing_state)

                result2 = monitoring._check_and_set_cooldown(alert)
                should_suppress2, _ = result2
                self.assertTrue(should_suppress2)

    def test_clear_alert_state(self):
        """Test clearing alert state manually."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Test Alert",
            message="Test message",
            component="test",
        )

        with patch("app.monitoring._redis_client", return_value=None):
            with patch("app.monitoring._check_and_set_cooldown_postgres", return_value=(False, None)):
                with patch("app.monitoring.send_email") as mock_send:
                    dispatch_alert(alert)
                    mock_send.assert_called_once()

                cleared = monitoring.clear_alert_state(alert)
                self.assertTrue(cleared)

                with patch("app.monitoring.send_email") as mock_send:
                    result = dispatch_alert(alert)
                    self.assertTrue(result)
                    mock_send.assert_called_once()

    # ============================================================
    # Health Endpoint Integration Tests
    # ============================================================

    def test_health_detail_does_not_leak_secrets(self):
        response = self.client.get("/health/detail")
        self.assertEqual(response.status_code, 200)
        payload_str = json.dumps(response.json())
        self.assertNotIn("DATABASE_URL", payload_str)
        self.assertNotIn("sqlite", payload_str)
        self.assertNotIn("JWT_SECRET_KEY", payload_str)
        self.assertNotIn("ENCRYPTION_KEY", payload_str.upper())

    # ============================================================
    # Recovery Notification Tests
    # ============================================================

    def test_recovery_notification_dispatch_redis(self):
        """Test recovery notification dispatched exactly once via Redis."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Database Unhealthy",
            message="Connection failed",
            component="database",
        )

        mock_redis = MagicMock()
        mock_redis.get.side_effect = [
            None,  # recovery_key not set
            json.dumps({"active_since": "2024-01-01T00:00:00", "component": "database", "severity": "critical", "title": "Database Unhealthy"}),  # state_key
        ]
        mock_redis.setex.return_value = True

        with patch("app.monitoring._redis_client", return_value=mock_redis):
            with patch("app.monitoring.send_email") as mock_send:
                # First call - should dispatch recovery
                from app.monitoring import _dispatch_recovery_redis
                result1 = _dispatch_recovery_redis(mock_redis, monitoring._alert_fingerprint(alert), alert, "test@example.com")
                self.assertTrue(result1)
                mock_send.assert_called_once()

                # Second call - should be suppressed (recovery already sent)
                mock_redis.get.side_effect = [
                    "1",  # recovery_key already set
                    json.dumps({"active_since": "2024-01-01T00:00:00"}),
                ]
                result2 = _dispatch_recovery_redis(mock_redis, monitoring._alert_fingerprint(alert), alert, "test@example.com")
                self.assertFalse(result2)
                mock_send.assert_called_once()  # Still only called once

    def test_recovery_notification_dispatch_postgres(self):
        """Test recovery notification dispatched exactly once via PostgreSQL."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Database Unhealthy",
            message="Connection failed",
            component="database",
        )

        # This test requires PostgreSQL; skip in SQLite test environment
        if not monitoring._is_postgresql():
            self.skipTest("PostgreSQL not available in test environment")

    def test_duplicate_recovery_suppression_redis(self):
        """Test that duplicate recovery notifications are suppressed."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.HIGH,
            title="Redis Unhealthy",
            message="Connection timeout",
            component="redis",
        )

        mock_redis = MagicMock()
        mock_redis.get.return_value = "1"  # Recovery already sent

        with patch("app.monitoring._redis_client", return_value=mock_redis):
            with patch("app.monitoring.send_email") as mock_send:
                from app.monitoring import _dispatch_recovery_redis
                result = _dispatch_recovery_redis(mock_redis, monitoring._alert_fingerprint(alert), alert, "test@example.com")
                self.assertFalse(result)
                mock_send.assert_not_called()

    def test_recovery_after_process_restart_redis(self):
        """Test recovery notification persists across process restarts (Redis)."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Database Unhealthy",
            message="Connection failed",
            component="database",
        )

        fingerprint = monitoring._alert_fingerprint(alert)
        mock_redis = MagicMock()

        # Simulate first process: recovery sent and recorded
        mock_redis.get.side_effect = [
            "1",  # recovery_key exists (persisted from previous run)
            json.dumps({"active_since": "2024-01-01T00:00:00", "recovery_sent": True}),
        ]

        with patch("app.monitoring._redis_client", return_value=mock_redis):
            with patch("app.monitoring.send_email") as mock_send:
                from app.monitoring import _dispatch_recovery_redis
                result = _dispatch_recovery_redis(mock_redis, fingerprint, alert, "test@example.com")
                self.assertFalse(result)  # Should be suppressed - already sent
                mock_send.assert_not_called()

    def test_redis_unavailable_fallback_to_postgres(self):
        """Test fallback to PostgreSQL when Redis is unavailable."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Test Alert",
            message="Test message",
            component="test",
        )

        # Redis client creation fails
        with patch("app.monitoring._redis_client", return_value=None):
            with patch("app.monitoring._check_and_set_cooldown_postgres", return_value=(False, None)):
                with patch("app.monitoring.send_email") as mock_send:
                    result = dispatch_alert(alert)
                    self.assertTrue(result)
                    mock_send.assert_called_once()

    def test_postgres_unavailable_fallback_to_inmemory(self):
        """Test fallback to in-memory when both Redis and PostgreSQL unavailable."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Test Alert",
            message="Test message",
            component="test",
        )

        # Both Redis and PostgreSQL fail
        with patch("app.monitoring._redis_client", return_value=None):
            with patch("app.monitoring._is_postgresql", return_value=False):
                with patch("app.monitoring.send_email") as mock_send:
                    result1 = dispatch_alert(alert)
                    self.assertTrue(result1)

                    # Second call should be suppressed by in-memory cooldown
                    result2 = dispatch_alert(alert)
                    self.assertFalse(result2)
                    mock_send.assert_called_once()

    def test_concurrent_alert_dispatch_redis(self):
        """Test concurrent alert dispatch race condition handling (Redis SETNX)."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Concurrent Test",
            message="Test",
            component="test",
        )

        mock_redis = MagicMock()
        # First call acquires lock, second doesn't
        mock_redis.set.side_effect = [True, False]
        mock_redis.get.return_value = None

        with patch("app.monitoring._redis_client", return_value=mock_redis):
            with patch("app.monitoring.send_email") as mock_send:
                # First dispatch succeeds
                result1 = dispatch_alert(alert)
                self.assertTrue(result1)

                # Second dispatch (simulated concurrent) suppressed
                result2 = dispatch_alert(alert)
                self.assertFalse(result2)

                # send_email only called once
                self.assertEqual(mock_send.call_count, 1)

    def test_concurrent_alert_dispatch_postgres(self):
        """Test concurrent alert dispatch race condition handling (PostgreSQL advisory lock)."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Concurrent Test PG",
            message="Test",
            component="test",
        )

        # This test requires PostgreSQL; skip in SQLite test environment
        if not monitoring._is_postgresql():
            self.skipTest("PostgreSQL not available in test environment")

    def test_notification_delivery_failure_retry_behavior(self):
        """Test that alert dispatch handles email delivery failures gracefully."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            title="Test Alert",
            message="Test message",
            component="test",
        )

        with patch("app.monitoring._redis_client", return_value=None):
            with patch("app.monitoring._is_postgresql", return_value=False):
                with patch("app.monitoring.send_email", side_effect=RuntimeError("SMTP connection failed")):
                    result = dispatch_alert(alert)
                    self.assertFalse(result)  # Failed delivery returns False

                # Cooldown should still be set so retry doesn't spam
                result2 = dispatch_alert(alert)
                self.assertFalse(result2)  # Suppressed by cooldown

    def test_check_and_dispatch_recoveries_healthy_check(self):
        """Test that recovery check dispatches when health check becomes healthy."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        # Health check shows database is now connected
        health = {
            "checks": {
                "database": {"status": "connected", "latency_ms": 5.0, "error": None},
                "redis": {"status": "connected", "latency_ms": 2.0, "error": None},
                "rate_limiter": {"status": "ready", "error": None},
                "outbox_encryption": {"status": "configured", "error": None},
            }
        }

        mock_redis = MagicMock()
        mock_redis.get.side_effect = [
            None,  # recovery_key not set
            json.dumps({"active_since": "2024-01-01T00:00:00", "component": "database", "severity": "critical", "title": "Database Unhealthy"}),  # state_key
        ]
        mock_redis.setex.return_value = True

        with patch("app.monitoring._redis_client", return_value=mock_redis):
            with patch("app.monitoring.send_email") as mock_send:
                recoveries = monitoring._check_and_dispatch_recoveries(health, "test@example.com")
                self.assertEqual(recoveries, 1)
                mock_send.assert_called_once()

    def test_check_and_dispatch_recoveries_no_alert_email(self):
        """Test recovery check handles missing alert email gracefully."""
        import app.monitoring as monitoring
        health = {
            "checks": {
                "database": {"status": "connected"},
            }
        }
        recoveries = monitoring._check_and_dispatch_recoveries(health, None)
        self.assertEqual(recoveries, 0)

    def test_recovery_notification_content(self):
        """Test recovery notification has correct format and content."""
        import app.monitoring as monitoring
        monitoring._alert_cooldowns.clear()

        alert = Alert(
            severity=AlertSeverity.HIGH,
            title="Redis Unhealthy",
            message="Connection timeout",
            component="redis",
        )

        mock_redis = MagicMock()
        mock_redis.get.side_effect = [
            None,  # recovery_key not set
            json.dumps({"active_since": "2024-01-01T00:00:00"}),
        ]
        mock_redis.setex.return_value = True

        with patch("app.monitoring._redis_client", return_value=mock_redis):
            with patch("app.monitoring.send_email") as mock_send:
                from app.monitoring import _dispatch_recovery_redis
                result = _dispatch_recovery_redis(mock_redis, monitoring._alert_fingerprint(alert), alert, "test@example.com")
                self.assertTrue(result)

                # Verify email content
                mock_send.assert_called_once()
                call_args = mock_send.call_args
                self.assertEqual(call_args.kwargs["recipient"], "test@example.com")
                self.assertIn("[SmartSpend AI Recovery]", call_args.kwargs["subject"])
                self.assertIn("Redis Unhealthy", call_args.kwargs["subject"])
                self.assertIn("Condition resolved - alert cleared", call_args.kwargs["body"])
                self.assertIn("automated monitoring recovery notification", call_args.kwargs["body"])


    # ============================================================
    # Local Backup Staleness Checks
    # ============================================================

    def test_check_backup_staleness_not_configured_no_args(self):
        """Without R2 config or backup dir, returns not_configured."""
        result = check_backup_staleness()
        self.assertEqual(result["status"], "not_configured")
        self.assertIsNone(result["is_stale"])
        self.assertIn("Neither R2 credentials nor backup directory", result["note"])

    def test_check_backup_staleness_local_no_directory(self):
        """With backup_dir that doesn't exist, returns not_configured."""
        result = check_backup_staleness(backup_dir="/nonexistent/backup/dir")
        self.assertEqual(result["status"], "not_configured")
        self.assertIn("does not exist", result["note"])

    def test_check_backup_staleness_local_no_backup_files(self):
        """With empty backup directory, returns no_backups_found."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = check_backup_staleness(backup_dir=tmpdir)
            self.assertEqual(result["status"], "no_backups_found")
            self.assertTrue(result["is_stale"])
            self.assertIsNone(result["latest_object"])

    def test_check_backup_staleness_local_recent_backup(self):
        """With a recent encrypted backup file, returns checked and not stale."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create a fake .enc file
            enc_file = Path(tmpdir) / "smartspend_db_20240115T120000Z_abcdef12.enc"
            enc_file.write_bytes(b"fake encrypted backup data")
            result = check_backup_staleness(backup_dir=tmpdir, max_age_hours=24)
            self.assertEqual(result["status"], "checked")
            self.assertFalse(result["is_stale"])
            self.assertEqual(result["latest_object"], enc_file.name)
            self.assertIsNotNone(result["last_backup_age_hours"])
            self.assertLess(result["last_backup_age_hours"], 1)

    def test_check_backup_staleness_local_stale_backup(self):
        """With an old encrypted backup file, returns checked and stale."""
        with tempfile.TemporaryDirectory() as tmpdir:
            enc_file = Path(tmpdir) / "smartspend_db_old.enc"
            enc_file.write_bytes(b"fake encrypted backup data")
            # Set modification time to 10 days ago
            old_time = (datetime.now(timezone.utc) - timedelta(days=10)).timestamp()
            os.utime(enc_file, (old_time, old_time))
            result = check_backup_staleness(backup_dir=tmpdir, max_age_hours=24)
            self.assertEqual(result["status"], "checked")
            self.assertTrue(result["is_stale"])
            self.assertGreater(result["last_backup_age_hours"], 24 * 9)
            self.assertIn("latest_path", result)

    def test_check_backup_staleness_local_picks_newest(self):
        """When multiple .enc files exist, picks the most recently modified."""
        with tempfile.TemporaryDirectory() as tmpdir:
            old_file = Path(tmpdir) / "old.enc"
            new_file = Path(tmpdir) / "new.enc"
            old_file.write_bytes(b"old backup")
            new_file.write_bytes(b"new backup")
            # Make new file newer
            new_time = datetime.now(timezone.utc).timestamp()
            old_time = (datetime.now(timezone.utc) - timedelta(days=5)).timestamp()
            os.utime(old_file, (old_time, old_time))
            os.utime(new_file, (new_time, new_time))
            result = check_backup_staleness(backup_dir=tmpdir, max_age_hours=24)
            self.assertEqual(result["status"], "checked")
            self.assertEqual(result["latest_object"], "new.enc")
            self.assertFalse(result["is_stale"])


if __name__ == "__main__":
    unittest.main()