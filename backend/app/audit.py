"""Structured security audit logging without leaking credentials or financial data."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import inspect
from sqlalchemy.orm import Session

logger = logging.getLogger("smartspend.audit")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


REDACTED_KEYS = frozenset({
    "password", "new_password", "password_hash", "token", "jwt", "cookie",
    "secret", "api_key", "csrf", "totp_code", "recovery_code", "mfa_secret",
    "authorization", "database_url", "redis_url", "smtp_password",
})


def actor_hash(value: str | int | None) -> str | None:
    if value is None:
        return None
    return hashlib.sha256(str(value).encode("utf-8", errors="replace")).hexdigest()[:16]


def _sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    if not metadata:
        return {}
    clean: dict[str, Any] = {}
    for key, value in metadata.items():
        lowered = str(key).lower()
        if any(bad in lowered for bad in REDACTED_KEYS):
            clean[key] = "[REDACTED]"
        elif isinstance(value, (str, int, float, bool)) or value is None:
            clean[key] = value[:200] if isinstance(value, str) else value
        else:
            clean[key] = str(value)[:200]
    return clean


def log_security_event(
    event_type: str,
    *,
    outcome: str = "success",
    user_id: int | None = None,
    ip_address: str | None = None,
    resource: str | None = None,
    metadata: dict[str, Any] | None = None,
    db: Session | None = None,
    required: bool = False,
) -> dict[str, Any]:
    """Emit a structured JSON security audit log and optionally persist to DB.

    Args:
        event_type: Type of security event being logged
        outcome: "success" or "failure"
        user_id: ID of the user involved
        ip_address: Client IP address (will be hashed)
        resource: Resource being accessed
        metadata: Additional context to log
        db: Database session for persistence
        required: If True, exceptions during audit persistence are NOT suppressed.
                  Use for audit events critical to security (e.g., MFA enrollment).
                  Default False maintains backward compatibility with best-effort logging.

    Returns:
        The log entry dict (for programmatic access to timestamp/event info)

    Raises:
        Exception: If required=True and the audit database operation fails
    """
    safe_meta = _sanitize_metadata(metadata)
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event_type,
        "outcome": outcome,
        "user_id": user_id,
        "ip_hash": actor_hash(ip_address) if ip_address else None,
        "resource": resource,
        "metadata": safe_meta,
    }
    logger.info(json.dumps(entry, sort_keys=True))

    if db is not None:
        conn = db.connection()
        has_table = inspect(conn).has_table("security_audit_logs")
        if required:
            if not has_table:
                raise RuntimeError("security_audit_logs table does not exist (required for this operation)")
            from .models.privacy import SecurityAuditLog
            db.add(SecurityAuditLog(
                event_type=event_type[:64],
                outcome=outcome[:24],
                user_id=user_id,
                ip_hash=entry["ip_hash"],
                resource=resource[:120] if resource else None,
                metadata_json=json.dumps(safe_meta, sort_keys=True),
            ))
            db.flush()
        else:
            # Best-effort: skip audit if table doesn't exist or any error occurs
            if has_table:
                try:
                    from .models.privacy import SecurityAuditLog
                    # Isolate optional audit persistence so a rejected audit
                    # insert cannot leave the caller's transaction in
                    # PendingRollbackError after its primary operation worked.
                    with db.begin_nested():
                        db.add(SecurityAuditLog(
                            event_type=event_type[:64],
                            outcome=outcome[:24],
                            user_id=user_id,
                            ip_hash=entry["ip_hash"],
                            resource=resource[:120] if resource else None,
                            metadata_json=json.dumps(safe_meta, sort_keys=True),
                        ))
                        db.flush()
                except Exception:
                    pass
    return entry
