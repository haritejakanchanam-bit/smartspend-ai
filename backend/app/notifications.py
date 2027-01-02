"""Encrypted transactional outbox and configurable SMTP / Resend delivery."""

from __future__ import annotations

import html
import json
import logging
import os
import re
import smtplib
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import and_, or_, select

from .models.privacy import NotificationOutbox

logger = logging.getLogger("notifications")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DOT_DOT_RE = re.compile(r"\.\.")


def _fernet() -> Fernet | None:
    key = os.getenv("OUTBOX_ENCRYPTION_KEY", "").strip()
    if not key:
        logger.warning(
            "OUTBOX_ENCRYPTION_KEY is not configured; email outbox is disabled and "
            "queued emails cannot be encrypted or delivered."
        )
        return None
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("OUTBOX_ENCRYPTION_KEY must be a valid Fernet key") from exc


def notification_storage_ready() -> bool:
    return _fernet() is not None


def _validate_email_address(email: str) -> str:
    """Validate and normalize a recipient email address.

    Returns the normalized (lowercased, stripped) address.
    Raises ValueError if the address is malformed.
    """
    if not email or not isinstance(email, str):
        raise ValueError("Recipient email address is required")
    normalized = email.strip().lower()
    if not _EMAIL_RE.match(normalized):
        raise ValueError("Invalid recipient email address format")
    if _DOT_DOT_RE.search(normalized):
        raise ValueError("Invalid recipient email address format")
    return normalized


def render_email_template(event_type: str, **context: str) -> tuple[str, str, str]:
    """Return (subject, text_body, html_body) with SmartSpend AI branding and no financial data."""
    safe = {k: html.escape(str(v)) for k, v in context.items()}
    templates = {
        "email_verification": (
            "Verify your SmartSpend AI email address",
            f"Verify your SmartSpend AI email address using this one-time link (expires in 24 hours):\n{context.get('action_url', '')}\n\nIf you did not create a SmartSpend AI account, ignore this email.",
            f"<p>Verify your <strong>SmartSpend AI</strong> email address using the one-time link below (expires in 24 hours):</p><p><a href=\"{safe.get('action_url', '')}\">Verify email address</a></p><p>If you did not create a SmartSpend AI account, you can safely ignore this message.</p>",
        ),
        "password_reset": (
            "Reset your SmartSpend AI password",
            f"Use this one-time link within 30 minutes to reset your SmartSpend AI password:\n{context.get('action_url', '')}\n\nIf you did not request a password reset, ignore this email.",
            f"<p>Use this one-time link within 30 minutes to reset your <strong>SmartSpend AI</strong> password:</p><p><a href=\"{safe.get('action_url', '')}\">Reset password</a></p><p>If you did not request this, you can safely ignore this message.</p>",
        ),
        "password_changed": (
            "Your SmartSpend AI password was changed",
            "Your SmartSpend AI password was updated and all active sessions were signed out. If you did not make this change, reset your password immediately.",
            "<p>Your <strong>SmartSpend AI</strong> password was updated and all active sessions were signed out.</p><p>If you did not make this change, you can safely ignore this message.</p>",
        ),
        "email_change": (
            "Confirm your new SmartSpend AI email address",
            f"Confirm your new SmartSpend AI email address using this one-time link (expires in 24 hours):\n{context.get('action_url', '')}\n\nIf you did not request this change, ignore this email.",
            f"<p>Confirm your new <strong>SmartSpend AI</strong> email address using the one-time link below (expires in 24 hours):</p><p><a href=\"{safe.get('action_url', '')}\">Confirm email change</a></p><p>If you did not request this change, ignore this email.</p>",
        ),
        "mfa_enabled": (
            "Two-factor authentication enabled on SmartSpend AI",
            "Two-factor authentication (TOTP) has been enabled on your SmartSpend AI account. Keep your recovery codes in a safe place.",
            "<p>Two-factor authentication (TOTP) has been enabled on your <strong>SmartSpend AI</strong> account. Keep your recovery codes in a safe place.</p>",
        ),
        "mfa_disabled": (
            "Two-factor authentication disabled on SmartSpend AI",
            "Two-factor authentication has been disabled on your SmartSpend AI account and prior sessions were revoked. If you did not make this change, reset your password immediately.",
            "<p>Two-factor authentication has been disabled on your <strong>SmartSpend AI</strong> account and prior sessions were revoked.</p><p>If you did not make this change, reset your password immediately.</p>",
        ),
        "privacy_request_notice": (
            "SmartSpend AI privacy request received",
            f"A privacy request ({context.get('request_id', '')}) was submitted. Review it in the authorized operator dashboard.",
            f"<p>A privacy request (<code>{safe.get('request_id', '')}</code>) was submitted. Review it in the authorized operator dashboard.</p>",
        ),
        "privacy_request_status": (
            "An update to your SmartSpend AI privacy request",
            f"Your privacy request {context.get('request_id', '')} is now {context.get('status', '')}.\n\n{context.get('public_message', '')}",
            f"<p>Your privacy request <code>{safe.get('request_id', '')}</code> is now <strong>{safe.get('status', '')}</strong>.</p><p>{safe.get('public_message', '')}</p>",
        ),
    }
    subject, text_body, inner_html = templates.get(
        event_type,
        (
            context.get("subject", "SmartSpend AI security notification"),
            context.get("body", ""),
            f"<p>{safe.get('body', '')}</p>",
        ),
    )
    html_body = (
        "<!doctype html><html><body style=\"font-family:Arial,sans-serif;color:#111827;line-height:1.5;\">"
        "<div style=\"max-width:560px;margin:0 auto;padding:24px;border:1px solid #e5e7eb;border-radius:8px;\">"
        "<h2 style=\"margin-top:0;color:#0f172a;\">SmartSpend AI</h2>"
        f"{inner_html}"
        "<hr style=\"border:none;border-top:1px solid #e5e7eb;margin:20px 0;\"/>"
        "<p style=\"font-size:12px;color:#6b7280;\">This is an automated security/privacy message from SmartSpend AI. Do not reply with passwords, PINs, or financial credentials.</p>"
        "</div></body></html>"
    )
    return subject, text_body, html_body


def queue_email(
    db,
    *,
    event_type: str,
    recipient: str,
    subject: str,
    body: str,
    idempotency_key: str,
    html_body: str | None = None,
):
    cipher = _fernet()
    if cipher is None:
        return None
    payload_dict = {"subject": subject, "body": body}
    if html_body:
        payload_dict["html_body"] = html_body
    payload = cipher.encrypt(json.dumps(payload_dict).encode()).decode("ascii")
    current = db.query(NotificationOutbox).filter_by(idempotency_key=idempotency_key).one_or_none()
    if current:
        return current
    event = NotificationOutbox(
        event_type=event_type,
        recipient=recipient,
        encrypted_payload=payload,
        idempotency_key=idempotency_key,
        status="pending",
    )
    db.add(event)
    db.flush()
    return event


def _smtp_config():
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("EMAIL_SENDER", "").strip()
    if not host or not sender:
        raise RuntimeError("SMTP_HOST and EMAIL_SENDER must be configured")
    port = int(os.getenv("SMTP_PORT", "587"))
    if not 1 <= port <= 65535:
        raise RuntimeError("SMTP_PORT is invalid")
    return host, port, sender, os.getenv("SMTP_USERNAME", "").strip(), os.getenv("SMTP_PASSWORD", "")


def _send_via_smtp(recipient: str, subject: str, body: str, html_body: str | None = None):
    host, port, sender, username, password = _smtp_config()
    reply_to = os.getenv("EMAIL_REPLY_TO", "").strip()
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    if reply_to:
        message["Reply-To"] = reply_to
    message.set_content(body)
    if html_body:
        message.add_alternative(html_body, subtype="html")
    context = ssl.create_default_context()
    with smtplib.SMTP(host, port, timeout=15) as client:
        client.starttls(context=context)
        if username:
            client.login(username, password)
        client.send_message(message)


def _send_via_resend(recipient: str, subject: str, body: str, html_body: str | None = None):
    api_key = os.getenv("EMAIL_API_KEY", "").strip()
    sender = os.getenv("EMAIL_SENDER", "").strip()
    if not api_key or not sender:
        raise RuntimeError("EMAIL_API_KEY and EMAIL_SENDER must be configured for Resend")
    payload = {
        "from": sender,
        "to": [recipient],
        "subject": subject,
        "text": body,
    }
    if html_body:
        payload["html"] = html_body
    reply_to = os.getenv("EMAIL_REPLY_TO", "").strip()
    if reply_to:
        payload["reply_to"] = reply_to
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "SmartSpend-AI/2.0",
        },
        method="POST",
    )
    context = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=15, context=context) as resp:
        if resp.status < 200 or resp.status >= 300:
            raise RuntimeError(f"Resend returned HTTP {resp.status}")


def send_email(recipient: str, subject: str, body: str, html_body: str | None = None):
    recipient = _validate_email_address(recipient)
    provider = os.getenv("EMAIL_PROVIDER", "").strip().lower()
    if provider == "smtp":
        return _send_via_smtp(recipient, subject, body, html_body)
    if provider == "resend":
        return _send_via_resend(recipient, subject, body, html_body)
    raise RuntimeError("EMAIL_PROVIDER must be configured as smtp or resend")


def process_outbox_batch(db_factory, *, limit: int = 20, sender=send_email, now=None):
    """Process one bounded batch. Exceptions are stored as class codes only."""
    cipher = _fernet()
    if cipher is None:
        return {"delivered": 0, "retrying": 0, "blocked": limit}
    now = now or datetime.now(timezone.utc)
    delivered = retrying = blocked = 0
    db = db_factory()
    try:
        query = select(NotificationOutbox).where(
            or_(
                and_(NotificationOutbox.status == "pending", NotificationOutbox.next_attempt_at <= now),
                and_(NotificationOutbox.status == "sending", NotificationOutbox.locked_at < now - timedelta(minutes=15)),
            ),
        ).order_by(NotificationOutbox.id).limit(limit)
        if db.bind and db.bind.dialect.name == "postgresql":
            query = query.with_for_update(skip_locked=True)
        events = db.execute(query).scalars().all()
        for event in events:
            event.status = "sending"
            event.attempts += 1
            event.locked_at = now
        db.commit()

        for event_id in [event.id for event in events]:
            event = db.get(NotificationOutbox, event_id)
            if event is None or event.status != "sending":
                continue
            try:
                if not event.encrypted_payload:
                    raise InvalidToken
                payload = json.loads(cipher.decrypt(event.encrypted_payload.encode("ascii")))
                try:
                    sender(event.recipient, payload["subject"], payload["body"], payload.get("html_body"))
                except TypeError:
                    # Backward compatibility with 3-arg test doubles
                    sender(event.recipient, payload["subject"], payload["body"])
                event.status = "delivered"
                event.delivered_at = now
                event.locked_at = None
                event.last_error_code = None
                delivered += 1
            except Exception as exc:  # do not persist provider error strings or message contents
                if isinstance(exc, InvalidToken):
                    event.status = "blocked_configuration"
                    event.locked_at = None
                    event.last_error_code = "payload_unavailable"
                    blocked += 1
                else:
                    event.last_error_code = type(exc).__name__[:80]
                    event.locked_at = None
                    if event.attempts >= 5:
                        event.status = "failed"
                    else:
                        event.status = "pending"
                        event.next_attempt_at = now + timedelta(minutes=min(60, 2 ** event.attempts))
                    retrying += int(event.status == "pending")
            db.commit()
        return {"delivered": delivered, "retrying": retrying, "blocked": blocked}
    finally:
        db.close()


def get_outbox_metrics(db_factory) -> dict[str, Any]:
    """Get outbox processing metrics from database.

    Returns counts by status and oldest pending age.
    """
    from .models.privacy import NotificationOutbox
    from sqlalchemy import func, select
    from datetime import datetime, timezone

    db = None
    try:
        db = db_factory()
        # Count by status
        status_counts = db.execute(
            select(NotificationOutbox.status, func.count(NotificationOutbox.id))
            .group_by(NotificationOutbox.status)
        ).all()

        counts = {status: count for status, count in status_counts}

        # Oldest pending
        oldest_pending = db.execute(
            select(func.min(NotificationOutbox.created_at))
            .where(NotificationOutbox.status.in_(["pending", "sending"]))
        ).scalar()

        oldest_pending_age_seconds = None
        if oldest_pending:
            age = datetime.now(timezone.utc) - oldest_pending.replace(tzinfo=timezone.utc)
            oldest_pending_age_seconds = int(age.total_seconds())

        # Failed count (permanently failed)
        failed_count = counts.get("failed", 0)
        blocked_count = counts.get("blocked_configuration", 0)

        return {
            "counts_by_status": counts,
            "oldest_pending_age_seconds": oldest_pending_age_seconds,
            "failed_count": failed_count,
            "blocked_count": blocked_count,
            "total_pending": counts.get("pending", 0) + counts.get("sending", 0),
        }
    except Exception:
        import logging
        logging.getLogger("notifications").exception("Failed to get outbox metrics")
        # Never surface raw exception text (may contain connection details) to callers.
        return {"error": "metrics_unavailable"}
    finally:
        if db is not None:
            db.close()