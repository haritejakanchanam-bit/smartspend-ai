import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

# CRITICAL: Set environment variables BEFORE importing backend.app modules.
# The database engine and application are initialized at import time, so
# DATABASE_URL must be set before importing database.py or main.py.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///./test_account_recovery.db"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""

from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app.account_recovery import (
    EmailRequest, PasswordResetRequest, TokenRequest, _issue,
    confirm_email_verification, confirm_password_reset, request_password_reset,
)
from app.auth import hash_password, verify_password
from app.database import Base
from app.models.privacy import NotificationOutbox, OneTimeToken
from app.models.user import User
from app.notifications import process_outbox_batch, queue_email
from app.rate_limiting import rate_limiter


def fake_request():
    return Request({"type": "http", "method": "POST", "path": "/auth", "headers": [], "client": ("127.0.0.1", 1234), "server": ("testserver", 80), "scheme": "http", "query_string": b""})


class AccountRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.user = User(name="Recovery User", email="recover@example.test", password_hash=hash_password("Original-Password-123!"))
        self.db.add(self.user)
        self.db.commit()
        self.key = Fernet.generate_key().decode()
        self.env = patch.dict(os.environ, {"OUTBOX_ENCRYPTION_KEY": self.key, "FRONTEND_PUBLIC_URL": "https://app.example.test"})
        self.env.start()
        rate_limiter.clear_for_tests()

    def tearDown(self):
        self.env.stop()
        self.db.close()
        self.engine.dispose()

    def get_raw_token(self, purpose):
        row = self.db.query(OneTimeToken).filter_by(purpose=purpose).order_by(OneTimeToken.id.desc()).first()
        event = self.db.query(NotificationOutbox).order_by(NotificationOutbox.id.desc()).first()
        self.assertIsNotNone(row)
        self.assertIsNotNone(event)
        payload = json.loads(Fernet(self.key.encode()).decrypt(event.encrypted_payload.encode()))
        token = payload["body"].split("?")[-1].split("=", 1)[-1].split("\n", 1)[0]
        self.assertNotIn(token, event.encrypted_payload)
        return token, row

    def test_reset_is_neutral_single_use_and_revokes_existing_sessions(self):
        existing = User(name="Other", email="other@example.test", password_hash="unused")
        self.db.add(existing)
        self.db.commit()
        self.assertEqual(request_password_reset(EmailRequest(email="recover@example.test"), fake_request(), self.db),
                         request_password_reset(EmailRequest(email="missing@example.test"), fake_request(), self.db))
        raw, token_row = self.get_raw_token("password_reset")
        old_version = self.user.token_version
        result = confirm_password_reset(PasswordResetRequest(token=raw, new_password="New-Secure-Password-456!"), fake_request(), self.db)
        self.assertIn("Password updated", result["message"])
        self.assertEqual(self.user.token_version, old_version + 1)
        self.assertTrue(verify_password("New-Secure-Password-456!", self.user.password_hash))
        self.assertIsNotNone(token_row.consumed_at)
        with self.assertRaises(HTTPException):
            confirm_password_reset(PasswordResetRequest(token=raw, new_password="Another-Secure-Password-789!"), fake_request(), self.db)

    def test_verification_is_only_set_after_valid_one_time_token(self):
        self.assertFalse(self.user.email_verified)
        _issue(self.db, self.user, "email_verification", timedelta(hours=24))
        self.db.commit()
        raw, row = self.get_raw_token("email_verification")
        confirm_email_verification(TokenRequest(token=raw), fake_request(), self.db)
        self.assertTrue(self.user.email_verified)
        self.assertIsNotNone(row.consumed_at)
        with self.assertRaises(HTTPException):
            confirm_email_verification(TokenRequest(token=raw), fake_request(), self.db)

    def test_expired_token_is_rejected(self):
        _issue(self.db, self.user, "password_reset", timedelta(minutes=30))
        self.db.commit()
        raw, row = self.get_raw_token("password_reset")
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        self.db.commit()
        with self.assertRaises(HTTPException) as result:
            confirm_password_reset(PasswordResetRequest(token=raw, new_password="New-Secure-Password-456!"), fake_request(), self.db)
        self.assertEqual(result.exception.status_code, 400)

    def test_outbox_delivery_and_retry_store_only_aggregate_error_code(self):
        queue_email(self.db, event_type="test", recipient=self.user.email, subject="Hello", body="private payload", idempotency_key="test-outbox-1")
        self.db.commit()
        factory = sessionmaker(bind=self.engine)
        sent = []
        result = process_outbox_batch(factory, limit=10, sender=lambda *args: sent.append(args))
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(sent[0][2], "private payload")
        row = self.db.query(NotificationOutbox).filter_by(idempotency_key="test-outbox-1").one()
        self.assertEqual(row.status, "delivered")
        queue_email(self.db, event_type="test", recipient=self.user.email, subject="Retry", body="secret detail", idempotency_key="test-outbox-2")
        self.db.commit()
        def fail_delivery(*args):
            raise RuntimeError("provider error included sensitive content")
        result = process_outbox_batch(factory, limit=10, sender=fail_delivery)
        self.assertEqual(result["retrying"], 1)
        row = self.db.query(NotificationOutbox).filter_by(idempotency_key="test-outbox-2").one()
        self.assertEqual(row.status, "pending")
        self.assertEqual(row.last_error_code, "RuntimeError")
        self.assertNotIn("sensitive", row.last_error_code)


if __name__ == "__main__":
    unittest.main()
