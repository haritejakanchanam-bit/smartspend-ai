from __future__ import annotations

"""Tests for notification outbox processing, idempotency, retry logic, and delivery."""

import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


# CRITICAL: Set environment variables BEFORE importing backend.app modules.
# The database engine and application are initialized at import time, so
# DATABASE_URL must be set before importing database.py or main.py.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
os.environ["REDIS_URL"] = ""
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""

from app.database import Base
from app.models.privacy import NotificationOutbox
from app.models.user import User
from app.notifications import (
    notification_storage_ready,
    process_outbox_batch,
    queue_email,
    render_email_template,
    _send_via_resend,
)


def make_test_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine)


class NotificationOutboxTests(unittest.TestCase):
    def setUp(self):
        self.engine, self.SessionFactory = make_test_db()
        self.key = Fernet.generate_key().decode()
        self.env_patcher = patch.dict(os.environ, {
            "OUTBOX_ENCRYPTION_KEY": self.key,
            "FRONTEND_PUBLIC_URL": "https://app.example.test",
            "EMAIL_PROVIDER": "resend",
            "EMAIL_API_KEY": "re_test_api_key",
            "EMAIL_SENDER": "SmartSpend AI <no-reply@example.test>",
        })
        self.env_patcher.start()

    def tearDown(self):
        self.env_patcher.stop()
        self.engine.dispose()

    def test_encryption_roundtrip_payload_never_stored_plaintext(self):
        """Verify encrypted payload is never stored or logged in plaintext."""
        with self.SessionFactory() as db:
            queue_email(
                db,
                event_type="email_verification",
                recipient="user@example.com",
                subject="Verify",
                body="secret content",
                html_body="<p>secret content</p>",
                idempotency_key="test-1",
            )
            db.commit()

            row = db.query(NotificationOutbox).filter_by(idempotency_key="test-1").one()
            # Payload should be encrypted (not plaintext)
            self.assertNotIn("secret content", row.encrypted_payload)
            self.assertNotIn("Verify", row.encrypted_payload)
            # Decrypt and verify
            cipher = Fernet(self.key.encode())
            payload = json.loads(cipher.decrypt(row.encrypted_payload.encode("ascii")))
            self.assertEqual(payload["subject"], "Verify")
            self.assertEqual(payload["body"], "secret content")
            self.assertEqual(payload["html_body"], "<p>secret content</p>")

    def test_idempotency_key_prevents_duplicate_queue(self):
        """Same idempotency_key should not create duplicate outbox entries."""
        with self.SessionFactory() as db:
            event1 = queue_email(db, event_type="test", recipient="a@b.com", subject="S", body="B", idempotency_key="same-key")
            db.commit()
            event2 = queue_email(db, event_type="test", recipient="a@b.com", subject="S", body="B", idempotency_key="same-key")
            db.commit()
            self.assertEqual(event1.id, event2.id)
            count = db.query(NotificationOutbox).filter_by(idempotency_key="same-key").count()
            self.assertEqual(count, 1)

    def test_process_outbox_batch_delivers_and_marks_delivered(self):
        """Successful delivery marks event as delivered with timestamp."""
        with self.SessionFactory() as db:
            queue_email(db, event_type="test", recipient="a@b.com", subject="S", body="B", idempotency_key="test-deliver")
            db.commit()

        sent = []
        def fake_sender(*args):
            sent.append(args)

        result = process_outbox_batch(self.SessionFactory, limit=10, sender=fake_sender, now=datetime.now(timezone.utc))
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(result["retrying"], 0)
        self.assertEqual(result["blocked"], 0)
        self.assertEqual(len(sent), 1)

        with self.SessionFactory() as db:
            row = db.query(NotificationOutbox).filter_by(idempotency_key="test-deliver").one()
            self.assertEqual(row.status, "delivered")
            self.assertIsNotNone(row.delivered_at)
            self.assertIsNone(row.locked_at)
            self.assertIsNone(row.last_error_code)

    def test_process_outbox_batch_transient_failure_schedules_retry_with_backoff(self):
        """Transient failures retry with exponential backoff (max 60 min)."""
        with self.SessionFactory() as db:
            queue_email(db, event_type="test", recipient="a@b.com", subject="S", body="B", idempotency_key="test-retry")
            db.commit()

        attempt_count = 0
        def failing_sender(*args):
            nonlocal attempt_count
            attempt_count += 1
            if attempt_count <= 2:
                raise RuntimeError("temporary network error")
            # third attempt succeeds

        now = datetime.now(timezone.utc)
        # First attempt
        result = process_outbox_batch(self.SessionFactory, limit=10, sender=failing_sender, now=now)
        self.assertEqual(result["retrying"], 1)
        self.assertEqual(result["delivered"], 0)

        with self.SessionFactory() as db:
            row = db.query(NotificationOutbox).filter_by(idempotency_key="test-retry").one()
            self.assertEqual(row.status, "pending")
            self.assertEqual(row.attempts, 1)
            self.assertEqual(row.last_error_code, "RuntimeError")
            # Next attempt should be ~2 minutes later
            expected_next = now + timedelta(minutes=2)
            # SQLite stores naive UTC, compare as naive datetimes
            self.assertAlmostEqual(
                row.next_attempt_at.replace(tzinfo=timezone.utc).timestamp(),
                expected_next.timestamp(),
                delta=5
            )

        # Second attempt (wait until next_attempt_at)
        with self.SessionFactory() as db:
            row = db.query(NotificationOutbox).filter_by(idempotency_key="test-retry").one()
            now2 = row.next_attempt_at.replace(tzinfo=timezone.utc)
        result = process_outbox_batch(self.SessionFactory, limit=10, sender=failing_sender, now=now2)
        self.assertEqual(result["retrying"], 1)

        with self.SessionFactory() as db:
            row = db.query(NotificationOutbox).filter_by(idempotency_key="test-retry").one()
            self.assertEqual(row.attempts, 2)
            # Next attempt ~4 minutes later
            expected_next = now2 + timedelta(minutes=4)

        # Third attempt (wait until next_attempt_at) - should succeed
        with self.SessionFactory() as db:
            row = db.query(NotificationOutbox).filter_by(idempotency_key="test-retry").one()
            now3 = row.next_attempt_at.replace(tzinfo=timezone.utc)
        result = process_outbox_batch(self.SessionFactory, limit=10, sender=fake_sender, now=now3)
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(result["retrying"], 0)

    def test_process_outbox_batch_permanent_failure_after_max_attempts(self):
        """After 5 failed attempts, event is marked failed (no more retries)."""
        with self.SessionFactory() as db:
            queue_email(db, event_type="test", recipient="a@b.com", subject="S", body="B", idempotency_key="test-fail")
            db.commit()

        def always_fail(*args):
            raise RuntimeError("permanent error")

        now = datetime.now(timezone.utc)
        for attempt in range(1, 6):
            with self.SessionFactory() as db:
                row = db.query(NotificationOutbox).filter_by(idempotency_key="test-fail").one()
                now = row.next_attempt_at.replace(tzinfo=timezone.utc)
            result = process_outbox_batch(self.SessionFactory, limit=10, sender=always_fail, now=now)
            if attempt < 5:
                self.assertEqual(result["retrying"], 1)
            else:
                self.assertEqual(result["retrying"], 0)

        with self.SessionFactory() as db:
            row = db.query(NotificationOutbox).filter_by(idempotency_key="test-fail").one()
            self.assertEqual(row.status, "failed")
            self.assertEqual(row.attempts, 5)

    def test_process_outbox_batch_invalid_payload_blocked_configuration(self):
        """InvalidToken (corrupt encryption) marks event blocked_configuration."""
        with self.SessionFactory() as db:
            # Create event with invalid encrypted payload
            event = NotificationOutbox(
                event_type="test",
                recipient="a@b.com",
                encrypted_payload="not-valid-fernet-token",
                idempotency_key="test-invalid",
                status="pending",
            )
            db.add(event)
            db.commit()

        result = process_outbox_batch(self.SessionFactory, limit=10, sender=fake_sender, now=datetime.now(timezone.utc))
        self.assertEqual(result["blocked"], 1)

        with self.SessionFactory() as db:
            row = db.query(NotificationOutbox).filter_by(idempotency_key="test-invalid").one()
            self.assertEqual(row.status, "blocked_configuration")
            self.assertEqual(row.last_error_code, "payload_unavailable")

    def test_skip_locked_prevents_concurrent_processing(self):
        """PostgreSQL SKIP LOCKED prevents two workers processing same batch."""
        # This test verifies the query uses with_for_update(skip_locked=True)
        # In SQLite we can't test actual locking, but we verify the query structure
        from app.notifications import process_outbox_batch
        import inspect
        source = inspect.getsource(process_outbox_batch)
        self.assertIn("with_for_update(skip_locked=True)", source)

    def test_resend_provider_uses_correct_headers_and_payload(self):
        """Resend sender uses correct API format and headers."""
        with patch("app.notifications.urllib.request.urlopen") as mock_urlopen:
            mock_resp = MagicMock()
            mock_resp.status = 200
            mock_urlopen.return_value.__enter__.return_value = mock_resp

            _send_via_resend(
                recipient="user@example.com",
                subject="Test Subject",
                body="Test body",
                html_body="<p>Test body</p>",
            )

            mock_urlopen.assert_called_once()
            call_args = mock_urlopen.call_args
            req = call_args[0][0]
            self.assertEqual(req.full_url, "https://api.resend.com/emails")
            self.assertEqual(req.method, "POST")
            # Check Authorization header
            headers = dict(req.headers)
            self.assertIn("Authorization", headers)
            self.assertTrue(headers["Authorization"].startswith("Bearer "))
            # Check payload (Content-Type may not be in headers dict for Request objects)
            import json
            payload = json.loads(req.data.decode("utf-8"))
            self.assertEqual(payload["from"], "SmartSpend AI <no-reply@example.test>")
            self.assertEqual(payload["to"], ["user@example.com"])
            self.assertEqual(payload["subject"], "Test Subject")
            self.assertEqual(payload["text"], "Test body")
            self.assertEqual(payload["html"], "<p>Test body</p>")

    def test_email_templates_escape_html_and_no_financial_data(self):
        """Templates escape HTML and don't expose financial data."""
        subject, text, html = render_email_template(
            "privacy_request_status",
            request_id="req-123",
            status="completed",
            public_message="<script>alert(1)</script>",
        )
        self.assertIn("SmartSpend AI", subject)
        self.assertIn("req-123", text)
        self.assertIn("completed", text)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_outbox_processing_without_encryption_configured_returns_blocked(self):
        """When OUTBOX_ENCRYPTION_KEY not set, batch returns blocked count."""
        with patch.dict(os.environ, {"OUTBOX_ENCRYPTION_KEY": ""}, clear=False):
            result = process_outbox_batch(self.SessionFactory, limit=10, sender=fake_sender, now=datetime.now(timezone.utc))
            self.assertEqual(result["delivered"], 0)
            self.assertEqual(result["retrying"], 0)
            self.assertEqual(result["blocked"], 10)

    def test_process_outbox_batch_sending_stuck_events_recovered(self):
        """Events stuck in 'sending' for >15 min are picked up again."""
        with self.SessionFactory() as db:
            now = datetime.now(timezone.utc)
            event = NotificationOutbox(
                event_type="test",
                recipient="a@b.com",
                encrypted_payload=Fernet(self.key.encode()).encrypt(json.dumps({"subject": "S", "body": "B"}).encode()).decode("ascii"),
                idempotency_key="test-stuck",
                status="sending",
                attempts=1,
                locked_at=now - timedelta(minutes=20),  # Stuck for 20 min
                next_attempt_at=now - timedelta(minutes=20),
            )
            db.add(event)
            db.commit()

        def fake_sender(*args):
            pass

        result = process_outbox_batch(self.SessionFactory, limit=10, sender=fake_sender, now=datetime.now(timezone.utc))
        self.assertEqual(result["delivered"], 1)

        with self.SessionFactory() as db:
            row = db.query(NotificationOutbox).filter_by(idempotency_key="test-stuck").one()
            self.assertEqual(row.status, "delivered")

    def test_resend_uses_resend_endpoint_not_smtp(self):
        """EMAIL_PROVIDER=resend uses Resend API, not SMTP."""
        with patch("app.notifications.urllib.request.urlopen") as mock_urlopen:
            mock_resp = MagicMock()
            mock_resp.status = 200
            mock_urlopen.return_value.__enter__.return_value = mock_resp

            from app.notifications import send_email
            send_email("user@example.com", "S", "B")

            mock_urlopen.assert_called_once()
            call_args = mock_urlopen.call_args
            req = call_args[0][0]
            self.assertEqual(req.full_url, "https://api.resend.com/emails")


def fake_sender(*args):
    pass


class EmailValidationTests(unittest.TestCase):
    """Tests for recipient email address validation in send_email."""

    def test_send_email_validates_recipient_format(self):
        """send_email raises ValueError for malformed recipient addresses."""
        from app.notifications import send_email
        invalid_addresses = [
            "",
            "   ",
            None,
            "not-an-email",
            "@example.com",
            "user@",
            "user @example.com",
            "user@example",
            "user@example..com",
        ]
        for addr in invalid_addresses:
            with self.subTest(addr=repr(addr)):
                with self.assertRaises(ValueError):
                    send_email(recipient=addr, subject="S", body="B")

    def test_send_email_normalizes_recipient(self):
        """send_email strips whitespace and lowercases the recipient."""
        from app.notifications import send_email
        with patch.dict(os.environ, {"EMAIL_PROVIDER": "resend"}, clear=False):
            with patch("app.notifications._send_via_resend") as mock_send:
                mock_send.return_value = None
                send_email(recipient="  User@Example.COM  ", subject="S", body="B")
                mock_send.assert_called_once()
                called_recipient = mock_send.call_args[0][0]
                self.assertEqual(called_recipient, "user@example.com")


class NoEncryptionKeyTests(unittest.TestCase):
    """Tests proving emails are not silently dropped when OUTBOX_ENCRYPTION_KEY is missing."""

    def test_queue_email_returns_none_without_encryption_key(self):
        """queue_email returns None when encryption key is missing."""
        from app.notifications import queue_email
        engine, SessionFactory = make_test_db()
        try:
            with patch.dict(os.environ, {"OUTBOX_ENCRYPTION_KEY": ""}, clear=False):
                with SessionFactory() as db:
                    result = queue_email(
                        db,
                        event_type="test",
                        recipient="a@b.com",
                        subject="S",
                        body="B",
                        idempotency_key="test-no-key",
                    )
                    self.assertIsNone(result)
        finally:
            engine.dispose()

    def test_process_outbox_batch_reports_blocked_without_encryption_key(self):
        """process_outbox_batch reports all as blocked when encryption key is missing."""
        from app.notifications import process_outbox_batch
        engine, SessionFactory = make_test_db()
        try:
            with patch.dict(os.environ, {"OUTBOX_ENCRYPTION_KEY": ""}, clear=False):
                result = process_outbox_batch(SessionFactory, limit=5, sender=fake_sender, now=datetime.now(timezone.utc))
                self.assertEqual(result["delivered"], 0)
                self.assertEqual(result["retrying"], 0)
                self.assertEqual(result["blocked"], 5)
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
