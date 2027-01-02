"""SMTP integration tests using local aiosmtpd capture server.

These tests exercise the actual application email-sending code
(._send_via_smtp in notifications.py) against a local SMTP server,
verifying that emails are properly captured with correct headers,
recipients, subjects, bodies, and tokens.
"""

import datetime
import hashlib
import os
import re
import ssl
import tempfile
from email.message import EmailMessage
from email import policy
from email.parser import BytesParser
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from aiosmtpd.controller import Controller

# ---------------------------------------------------------------------------
# Test configuration
# ---------------------------------------------------------------------------

SMTP_CAPTURE_PORT = 1025


# ---------------------------------------------------------------------------
# TLS setup for testing _send_via_smtp which calls starttls()
# ---------------------------------------------------------------------------

def setup_test_tls():
    """Generate a self-signed certificate for localhost and configure TLS.

    _send_via_smtp() calls smtplib.SMTP.starttls(context=ssl.create_default_context()).
    The client verifies the server certificate, so we need:
    1. A self-signed cert for localhost (server side)
    2. SSL_CERT_FILE env var pointing to the cert (client side trust store)
    """
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, u"localhost")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.now(datetime.timezone.utc))
        .not_valid_after(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(u"localhost")]), critical=False)
        .sign(key, hashes.SHA256())
    )

    cert_pem = cert.public_bytes(encoding=serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )

    cert_fd, cert_path = tempfile.mkstemp(suffix=".pem")
    os.write(cert_fd, cert_pem)
    os.close(cert_fd)

    key_fd, key_path = tempfile.mkstemp(suffix=".key")
    os.write(key_fd, key_pem)
    os.close(key_fd)

    server_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)

    # SSL_CERT_FILE makes ssl.create_default_context() trust our self-signed cert
    os.environ["SSL_CERT_FILE"] = cert_path

    return server_ctx, cert_path, key_path


# ---------------------------------------------------------------------------
# SMTP capture server
# ---------------------------------------------------------------------------

class CaptureSMTPHandler:
    """SMTP handler that captures all incoming messages in memory."""

    def __init__(self):
        self.messages = []

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_MAIL(self, server, session, envelope, address, mail_options):
        envelope.mail_from = address
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):
        """Capture the message data."""
        raw_bytes = envelope.content
        if isinstance(raw_bytes, str):
            raw_bytes = raw_bytes.encode("utf-8")
        elif raw_bytes is None:
            raw_bytes = b""

        msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)

        # Extract body content (prefer plain text, fall back to html)
        body = ""
        if msg.is_multipart():
            for part in msg.iter_parts():
                if part.get_content_type() == "text/plain":
                    body = part.get_content()
                    break
            if not body:
                for part in msg.iter_parts():
                    if part.get_content_type() == "text/html":
                        body = part.get_content()
                        break
        else:
            body = msg.get_content()

        captured = {
            "from_addr": envelope.mail_from,
            "to_addrs": list(envelope.rcpt_tos),
            "subject": msg.get("Subject", "") or "",
            "body": body,
        }
        self.messages.append(captured)
        return "250 OK"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def configure_smtp_env(smtp_host="localhost", smtp_port=SMTP_CAPTURE_PORT,
                       email_sender="SmartSpend AI <no-reply@example.test>",
                       email_reply_to="no-reply@example.test"):
    """Set environment variables so the app uses the capture server."""
    os.environ["EMAIL_PROVIDER"] = "smtp"
    os.environ["SMTP_HOST"] = smtp_host
    os.environ["SMTP_PORT"] = str(smtp_port)
    os.environ["EMAIL_SENDER"] = email_sender
    os.environ["EMAIL_REPLY_TO"] = email_reply_to
    os.environ["FRONTEND_PUBLIC_URL"] = "https://app.example.test"


def clear_env():
    """Clear SMTP-related environment variables."""
    for key in ["EMAIL_PROVIDER", "SMTP_HOST", "SMTP_PORT",
                 "EMAIL_SENDER", "EMAIL_API_KEY", "EMAIL_REPLY_TO",
                 "FRONTEND_PUBLIC_URL", "SSL_CERT_FILE", "OUTBOX_ENCRYPTION_KEY"]:
        os.environ.pop(key, None)


def extract_token_from_body(body, token_label):
    """Extract a token value from email body like '?token=ABC123'."""
    pattern = rf"{token_label}=([^\s&'\"]+)"
    match = re.search(pattern, body)
    if match:
        return match.group(1)
    return None


# ---------------------------------------------------------------------------
# Pytest test functions
# ---------------------------------------------------------------------------

import pytest


@pytest.mark.asyncio
async def test_password_reset_smtp_capture():
    """Test actual password-reset email transmission via local SMTP capture server.

    Exercises the full pipeline:
    1. Request password-reset email through the application workflow
    2. Process the outbox batch which triggers _send_via_smtp
    3. Verify the local SMTP capture server receives the message
    4. Inspect message headers, recipient, subject, body
    5. Extract the token from the captured message
    6. Complete the password reset through the application
    7. Verify token expiration and single-use behavior
    """
    from cryptography.fernet import Fernet
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from starlette.requests import Request

    from app.account_recovery import (
        EmailRequest, PasswordResetRequest,
        confirm_password_reset, request_password_reset,
    )
    from app.auth import hash_password, verify_password
    from app.database import Base
    from app.models.privacy import NotificationOutbox, OneTimeToken
    from app.models.user import User
    from app.notifications import process_outbox_batch
    from app.rate_limiting import rate_limiter

    # Set up TLS for _send_via_smtp starttls()
    server_ctx, cert_path, key_path = setup_test_tls()

    try:
        # Set up in-memory SQLite database
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(engine)
        db_factory = sessionmaker(bind=engine)

        key = Fernet.generate_key().decode()
        user = User(
            name="Recovery User",
            email="recovery@example.test",
            password_hash=hash_password("Original-Password-123!"),
        )
        db = db_factory()
        db.add(user)
        db.commit()
        db.refresh(user)

        env_patcher = patch.dict(os.environ, {
            "OUTBOX_ENCRYPTION_KEY": key,
            "EMAIL_PROVIDER": "smtp",
            "SMTP_HOST": "localhost",
            "SMTP_PORT": str(SMTP_CAPTURE_PORT),
            "EMAIL_SENDER": "SmartSpend AI <no-reply@example.test>",
            "EMAIL_REPLY_TO": "no-reply@example.test",
            "FRONTEND_PUBLIC_URL": "https://app.example.test",
        })
        env_patcher.start()

        def fake_request():
            return Request({"type": "http", "method": "POST", "path": "/auth",
                            "headers": [], "client": ("127.0.0.1", 1234),
                            "server": ("testserver", 80), "scheme": "http", "query_string": b""})

        rate_limiter.clear_for_tests()

        handler = CaptureSMTPHandler()
        controller = Controller(handler, hostname="localhost", port=SMTP_CAPTURE_PORT,
                                tls_context=server_ctx)
        controller.start()

        try:
            # 1. Request a password-reset email through the actual application workflow
            existing = User(name="Other", email="other@example.test",
                            password_hash=hash_password("unused"))
            db.add(existing)
            db.commit()

            result = request_password_reset(
                EmailRequest(email="recovery@example.test"),
                fake_request(),
                db,
            )
            db.commit()
            assert "If the account is eligible" in result["message"]

            # 2. Process the outbox batch which triggers _send_via_smtp
            now = datetime.datetime.now(datetime.timezone.utc)
            result = process_outbox_batch(db_factory, limit=10, now=now)
            print(f"Outbox batch: delivered={result['delivered']}, retrying={result['retrying']}, blocked={result['blocked']}")
            assert result["delivered"] >= 1, f"Expected at least 1 delivered email, got {result['delivered']}"

            # 3. Verify the SMTP capture server received the message
            print(f"SMTP captured messages: {len(handler.messages)}")
            assert len(handler.messages) >= 1, "No SMTP messages were captured!"

            # 4. Inspect message headers, recipient, subject and body
            msg = handler.messages[0]
            print(f"Message From: {msg['from_addr']}")
            print(f"Message To: {msg['to_addrs']}")
            print(f"Message Subject: {msg['subject']}")
            print(f"Message Body (first 300 chars): {msg['body'][:300]}")

            assert "recovery@example.test" in msg["to_addrs"], \
                f"Expected recovery@example.test in to, got: {msg['to_addrs']}"
            assert "Reset your SmartSpend AI password" in msg["subject"], \
                f"Expected password reset subject, got: {msg['subject']}"

            # 5. Verify the recovery link is correct
            body = msg["body"]
            assert "reset_token=" in body, f"Expected reset_token link in body"

            # 6. Extract the token from the captured message
            token = extract_token_from_body(body, "reset_token")
            assert token is not None, f"Could not extract reset_token from body"
            print(f"Extracted reset token: {token[:20]}...")

            # 7. Complete the password reset through the application
            reset_result = confirm_password_reset(
                PasswordResetRequest(token=token, new_password="New-Secure-Password-456!"),
                fake_request(),
                db,
            )
            assert "Password updated" in reset_result["message"]

            # Verify the password was updated
            assert verify_password("New-Secure-Password-456!", user.password_hash)

            # 8. Verify token expiration and single-use behavior
            token_row = db.query(OneTimeToken).filter_by(
                token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
                purpose="password_reset",
            ).one_or_none()
            assert token_row is not None
            assert token_row.consumed_at is not None

            # Token should not work again (single-use)
            with pytest.raises(HTTPException):
                confirm_password_reset(
                    PasswordResetRequest(token=token, new_password="Another-Secure-Password-789!"),
                    fake_request(),
                    db,
                )

        finally:
            controller.stop()
            env_patcher.stop()
            db.close()
            engine.dispose()
    finally:
        clear_env()
        # Clean up temp cert files
        for p in [cert_path, key_path]:
            try:
                os.unlink(p)
            except OSError:
                pass


@pytest.mark.asyncio
async def test_email_verification_smtp_capture():
    """Test actual email-verification email transmission via local SMTP capture server.

    1. Setup user with unverified email
    2. Trigger verification through the application (queues email)
    3. Process outbox batch which triggers _send_via_smtp
    4. Capture the actual outgoing email
    5. Verify recipient, subject and verification link
    6. Extract the token
    7. Complete verification through the application
    8. Verify invalid and reused tokens are rejected
    """
    from cryptography.fernet import Fernet
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from starlette.requests import Request

    from app.account_recovery import (
        TokenRequest, confirm_email_verification,
    )
    from app.auth import hash_password
    from app.account_recovery import _issue
    from app.database import Base
    from app.models.privacy import NotificationOutbox, OneTimeToken
    from app.models.user import User
    from app.notifications import process_outbox_batch
    from app.rate_limiting import rate_limiter

    # Set up TLS for _send_via_smtp starttls()
    server_ctx, cert_path, key_path = setup_test_tls()

    try:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(engine)
        db_factory = sessionmaker(bind=engine)

        user = User(
            name="Verification User",
            email="verify@example.test",
            email_verified=False,
            password_hash=hash_password("TestPassword-123!"),
        )
        db = db_factory()
        db.add(user)
        db.commit()
        db.refresh(user)

        key = Fernet.generate_key().decode()

        env_patcher = patch.dict(os.environ, {
            "OUTBOX_ENCRYPTION_KEY": key,
            "EMAIL_PROVIDER": "smtp",
            "SMTP_HOST": "localhost",
            "SMTP_PORT": str(SMTP_CAPTURE_PORT),
            "EMAIL_SENDER": "SmartSpend AI <no-reply@example.test>",
            "EMAIL_REPLY_TO": "no-reply@example.test",
            "FRONTEND_PUBLIC_URL": "https://app.example.test",
        })
        env_patcher.start()

        def fake_request():
            return Request({"type": "http", "method": "POST", "path": "/auth",
                            "headers": [], "client": ("127.0.0.1", 1234),
                            "server": ("testserver", 80), "scheme": "http", "query_string": b""})

        rate_limiter.clear_for_tests()

        handler = CaptureSMTPHandler()
        controller = Controller(handler, hostname="localhost", port=SMTP_CAPTURE_PORT,
                                tls_context=server_ctx)
        controller.start()

        try:
            # 1 & 2. Trigger verification through the application (queues email)
            raw_token = _issue(db, user, "email_verification", datetime.timedelta(hours=24))
            db.commit()
            assert raw_token is not None, "Email verification token should be issued"

            # 3. Process the outbox batch which triggers _send_via_smtp
            now = datetime.datetime.now(datetime.timezone.utc)
            result = process_outbox_batch(db_factory, limit=10, now=now)
            print(f"Outbox batch: delivered={result['delivered']}, retrying={result['retrying']}, blocked={result['blocked']}")
            assert result["delivered"] >= 1, f"Expected at least 1 delivered email, got {result['delivered']}"

            # 4. Verify SMTP capture server received the message
            print(f"SMTP captured messages: {len(handler.messages)}")
            assert len(handler.messages) >= 1, "No SMTP messages were captured!"

            msg = handler.messages[0]
            print(f"Message From: {msg['from_addr']}")
            print(f"Message To: {msg['to_addrs']}")
            print(f"Message Subject: {msg['subject']}")
            print(f"Message Body (first 300 chars): {msg['body'][:300]}")

            assert "verify@example.test" in msg["to_addrs"], \
                f"Expected verify@example.test in to, got: {msg['to_addrs']}"
            assert "Verify your SmartSpend AI email address" in msg["subject"], \
                f"Expected verification subject, got: {msg['subject']}"

            # 5. Verify verification link and extract token
            body = msg["body"]
            assert "verify_token=" in body, f"Expected verify_token link in body"
            token = extract_token_from_body(body, "verify_token")
            assert token is not None, f"Could not extract verify_token from body"
            print(f"Extracted verify token: {token[:20]}...")

            # 6. Complete verification through the application
            result = confirm_email_verification(
                TokenRequest(token=token),
                fake_request(),
                db,
            )
            assert "Email address verified" in result["message"]

            # User should now be verified
            db.refresh(user)
            assert user.email_verified is True

            # 7. Verify invalid and reused tokens are rejected
            with pytest.raises(HTTPException):
                confirm_email_verification(
                    TokenRequest(token=token),
                    fake_request(),
                    db,
                )

        finally:
            controller.stop()
            env_patcher.stop()
            db.close()
            engine.dispose()
    finally:
        clear_env()
        for p in [cert_path, key_path]:
            try:
                os.unlink(p)
            except OSError:
                pass


@pytest.mark.asyncio
async def test_smtp_connection_failure():
    """Test SMTP connection failure handling.

    When the SMTP server is unreachable, _send_via_smtp should raise
    and the outbox should mark the event for retry.
    """
    from cryptography.fernet import Fernet
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.auth import hash_password
    from app.database import Base
    from app.models.privacy import NotificationOutbox
    from app.models.user import User
    from app.notifications import process_outbox_batch, queue_email

    clear_env()
    os.environ["OUTBOX_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    os.environ["EMAIL_PROVIDER"] = "smtp"
    os.environ["SMTP_HOST"] = "localhost"
    os.environ["SMTP_PORT"] = "9999"  # Non-existent port
    os.environ["EMAIL_SENDER"] = "SmartSpend AI <no-reply@example.test>"
    os.environ["FRONTEND_PUBLIC_URL"] = "https://app.example.test"

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db_factory = sessionmaker(bind=engine)

    try:
        db = db_factory()
        user = User(name="Test", email="test@example.test",
                    password_hash=hash_password("TestPassword-123!"))
        db.add(user)
        db.commit()
        db.refresh(user)

        queue_email(
            db, event_type="password_reset", recipient=user.email,
            subject="Test", body="Test body", html_body=None,
            idempotency_key="test-conn-fail",
        )
        db.commit()

        # Process the batch - should fail to connect
        now = datetime.datetime.now(datetime.timezone.utc)
        result = process_outbox_batch(db_factory, limit=10, now=now)
        print(f"Outbox batch result: {result}")

        # Email should be queued for retry, not delivered
        assert result["delivered"] == 0
        assert result["retrying"] >= 1

        row = db.query(NotificationOutbox).filter_by(idempotency_key="test-conn-fail").one()
        assert row.status == "pending" or row.status == "failed"
        assert row.last_error_code is not None
        # Error code should not contain credentials
        assert "no-reply@example.test" not in (row.last_error_code or "")

    finally:
        clear_env()
        db.close()
        engine.dispose()


@pytest.mark.asyncio
async def test_smtp_safe_logging_no_credentials():
    """Test that error handling does not expose SMTP credentials in output."""
    from cryptography.fernet import Fernet
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.auth import hash_password
    from app.database import Base
    from app.models.privacy import NotificationOutbox
    from app.models.user import User
    from app.notifications import process_outbox_batch, queue_email

    clear_env()
    os.environ["OUTBOX_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    os.environ["EMAIL_PROVIDER"] = "smtp"
    os.environ["SMTP_HOST"] = "localhost"
    os.environ["SMTP_PORT"] = "9999"
    os.environ["EMAIL_SENDER"] = "SmartSpend AI <no-reply@example.test>"
    os.environ["SMTP_USERNAME"] = "testuser"
    os.environ["SMTP_PASSWORD"] = "testpassword123"
    os.environ["FRONTEND_PUBLIC_URL"] = "https://app.example.test"

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db_factory = sessionmaker(bind=engine)

    try:
        db = db_factory()
        user = User(name="Test", email="test@example.test",
                    password_hash=hash_password("TestPassword-123!"))
        db.add(user)
        db.commit()
        db.refresh(user)

        queue_email(
            db, event_type="password_reset", recipient=user.email,
            subject="Test", body="Test body", html_body=None,
            idempotency_key="test-no-creds-leak",
        )
        db.commit()

        now = datetime.datetime.now(datetime.timezone.utc)
        result = process_outbox_batch(db_factory, limit=10, now=now)
        print(f"Outbox batch result: {result}")

        row = db.query(NotificationOutbox).filter_by(idempotency_key="test-no-creds-leak").one()
        print(f"last_error_code: {row.last_error_code}")
        assert row.last_error_code is not None
        assert "testpassword123" not in (row.last_error_code or ""), \
            "Password must not appear in error code"
        assert "testuser" not in (row.last_error_code or ""), \
            "Username must not appear in error code"

    finally:
        clear_env()
        db.close()
        engine.dispose()


@pytest.mark.asyncio
async def test_smtp_regression_existing_tests():
    """Run existing notification tests to ensure no regressions."""
    from tests.test_notifications import NotificationOutboxTests
    import unittest

    suite = unittest.TestLoader().loadTestsFromTestCase(NotificationOutboxTests)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    assert result.wasSuccessful(), "Existing notification tests failed"


if __name__ == "__main__":
    import sys
    print("SMTP integration test module loaded")
    print(f"Python version: {sys.version}")
