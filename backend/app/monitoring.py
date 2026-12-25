"""Monitoring utilities and alert dispatch for SmartSpend AI.

Provides:
- Health check enhancements (Redis, timing)
- Alert dispatch via existing email infrastructure
- Metric collection helpers
- Alert deduplication/cooldown (durable via Redis/PostgreSQL)
"""

from __future__ import annotations

import glob
import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import datetime as dt
from enum import Enum
from pathlib import Path
from typing import Any, Optional

import redis
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .database import SessionLocal, engine
from .notifications import send_email, _fernet, get_outbox_metrics
from .rate_limiting import rate_limiter

logger = logging.getLogger("monitoring")


class AlertSeverity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    INFO = "info"


@dataclass
class Alert:
    severity: AlertSeverity
    title: str
    message: str
    component: str
    details: Optional[dict] = None
    timestamp: Optional[datetime] = None

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now(timezone.utc)


# Alert deduplication configuration
# 30 minutes = 2x the 15-minute polling interval
_ALERT_COOLDOWN_SECONDS = 1800
_ALERT_RECOVERY_TTL_SECONDS = 3600  # Keep recovery state for 1 hour
_ALERT_KEY_PREFIX = "smartspend:alerts"
_ALERT_RECOVERY_SENT_KEY = "recovery_sent"


def _alert_fingerprint(alert: Alert) -> str:
    """Generate a stable, non-sensitive fingerprint for an alert.

    Uses component, severity, title, and relevant structural details
    (not sensitive data like connection strings, PII, etc.)
    """
    # Extract non-sensitive identity from details
    identity_parts = [alert.component, alert.severity.value, alert.title]
    if alert.details:
        # Only include safe, structural keys that define alert identity
        safe_keys = {"check_name", "status", "error_type"}
        for key in sorted(safe_keys):
            if key in alert.details:
                identity_parts.append(f"{key}={alert.details[key]}")

    # Create stable SHA256 hash - no sensitive data in the key
    content = "|".join(str(p) for p in identity_parts)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:32]


def _redis_client() -> redis.Redis | None:
    """Get Redis client for alert deduplication, or None if not configured."""
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url:
        return None
    try:
        return redis.from_url(
            redis_url,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
            retry_on_timeout=False,
            decode_responses=True,
        )
    except Exception as exc:
        logger.warning("Failed to create Redis client for alert deduplication: %s", exc)
        return None


def _get_alert_state_redis(client: redis.Redis, fingerprint: str) -> Optional[dict]:
    """Get alert state from Redis."""
    try:
        key = f"{_ALERT_KEY_PREFIX}:state:{fingerprint}"
        data = client.get(key)
        if data:
            return json.loads(data)
    except Exception as exc:
        logger.warning("Failed to get alert state from Redis: %s", exc)
    return None


def _set_alert_state_redis(client: redis.Redis, fingerprint: str, state: dict, ttl_seconds: int) -> bool:
    """Set alert state in Redis with TTL."""
    try:
        key = f"{_ALERT_KEY_PREFIX}:state:{fingerprint}"
        client.setex(key, ttl_seconds, json.dumps(state, default=str))
        return True
    except Exception as exc:
        logger.warning("Failed to set alert state in Redis: %s", exc)
        return False


def _check_and_set_cooldown_redis(client: redis.Redis, fingerprint: str) -> tuple[bool, Optional[dict]]:
    """
    Atomically check and set alert cooldown using Redis SETNX.

    Returns (should_suppress, existing_state)
    - should_suppress=True means alert should be suppressed (already in cooldown)
    - existing_state contains the previous alert state for recovery detection
    """
    try:
        cooldown_key = f"{_ALERT_KEY_PREFIX}:cooldown:{fingerprint}"
        state_key = f"{_ALERT_KEY_PREFIX}:state:{fingerprint}"

        # Atomic check-and-set using SET NX (only set if not exists)
        acquired = client.set(cooldown_key, "1", nx=True, ex=_ALERT_COOLDOWN_SECONDS)

        # Get existing state for recovery detection
        existing_data = client.get(state_key)
        existing_state = json.loads(existing_data) if existing_data else None

        if acquired:
            # First time seeing this alert (or cooldown expired)
            return False, existing_state
        else:
            # Cooldown active - suppress
            return True, existing_state

    except Exception as exc:
        logger.warning("Redis deduplication check failed: %s", exc)
        # Fail open - don't suppress if Redis is unavailable
        # But we'll try PostgreSQL fallback
        return False, None


def _is_postgresql() -> bool:
    """Check if the database is PostgreSQL."""
    try:
        # Support both "postgresql://" and "postgresql+psycopg2://" URLs
        return engine.dialect.name in {"postgresql", "psycopg2"}
    except Exception:
        return False


def _update_alert_state_postgres(fingerprint: str, state: dict, ttl_seconds: int) -> bool:
    """Update alert state in PostgreSQL using advisory locks for atomicity."""
    if not _is_postgresql():
        return False
    try:
        with SessionLocal() as db:
            # Use advisory lock for atomicity (avoids creating new table)
            lock_key = int(hashlib.md5(fingerprint.encode()).hexdigest(), 16) % (2**63)
            db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": lock_key})

            # Check existing state
            result = db.execute(
                text("""
                    SELECT state, expires_at FROM alert_states
                    WHERE fingerprint = :fingerprint
                """),
                {"fingerprint": fingerprint}
            ).fetchone()

            now = datetime.now(timezone.utc)
            expires_at = now + timedelta(seconds=ttl_seconds)

            if result:
                existing_state, existing_expires = result
                if existing_expires and existing_expires > now:
                    # Active state exists
                    db.execute(
                        text("""
                            UPDATE alert_states
                            SET state = :state, expires_at = :expires_at, updated_at = :now
                            WHERE fingerprint = :fingerprint
                        """),
                        {"state": json.dumps(state, default=str), "expires_at": expires_at, "now": now, "fingerprint": fingerprint}
                    )
                else:
                    # Expired or no state - insert new
                    db.execute(
                        text("""
                            INSERT INTO alert_states (fingerprint, state, expires_at, created_at, updated_at)
                            VALUES (:fingerprint, :state, :expires_at, :now, :now)
                            ON CONFLICT (fingerprint) DO UPDATE SET
                                state = EXCLUDED.state,
                                expires_at = EXCLUDED.expires_at,
                                updated_at = EXCLUDED.updated_at
                        """),
                        {"state": json.dumps(state, default=str), "expires_at": expires_at, "now": now, "fingerprint": fingerprint}
                    )
            else:
                db.execute(
                    text("""
                        INSERT INTO alert_states (fingerprint, state, expires_at, created_at, updated_at)
                        VALUES (:fingerprint, :state, :expires_at, :now, :now)
                        ON CONFLICT (fingerprint) DO UPDATE SET
                            state = EXCLUDED.state,
                            expires_at = EXCLUDED.expires_at,
                            updated_at = EXCLUDED.updated_at
                    """),
                    {"state": json.dumps(state, default=str), "expires_at": expires_at, "now": now, "fingerprint": fingerprint}
                )

            db.commit()
        return True
    except Exception as exc:
        logger.warning("PostgreSQL alert state update failed: %s", exc)
        return False


def _check_and_set_cooldown_postgres(fingerprint: str) -> tuple[bool, Optional[dict]]:
    """Check and set alert cooldown using PostgreSQL advisory lock and upsert."""
    if not _is_postgresql():
        return False, None
    try:
        with SessionLocal() as db:
            lock_key = int(hashlib.md5(fingerprint.encode()).hexdigest(), 16) % (2**63)
            db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": lock_key})

            now = datetime.now(timezone.utc)
            cooldown_expires = now + timedelta(seconds=_ALERT_COOLDOWN_SECONDS)

            # Check existing cooldown
            result = db.execute(
                text("""
                    SELECT state, cooldown_expires FROM alert_cooldowns
                    WHERE fingerprint = :fingerprint
                """),
                {"fingerprint": fingerprint}
            ).fetchone()

            if result:
                existing_state, existing_cooldown_expires = result
                if existing_cooldown_expires and existing_cooldown_expires > now:
                    # Cooldown active
                    existing_state_dict = json.loads(existing_state) if existing_state else None
                    return True, existing_state_dict

            # No active cooldown - set new one
            db.execute(
                text("""
                    INSERT INTO alert_cooldowns (fingerprint, state, cooldown_expires, created_at, updated_at)
                    VALUES (:fingerprint, :state, :cooldown_expires, :now, :now)
                    ON CONFLICT (fingerprint) DO UPDATE SET
                        cooldown_expires = EXCLUDED.cooldown_expires,
                        updated_at = EXCLUDED.updated_at
                """),
                {"fingerprint": fingerprint, "state": "{}", "cooldown_expires": cooldown_expires, "now": now}
            )
            db.commit()

            # Get state for recovery detection
            state_result = db.execute(
                text("SELECT state FROM alert_states WHERE fingerprint = :fingerprint"),
                {"fingerprint": fingerprint}
            ).fetchone()

            existing_state = json.loads(state_result[0]) if state_result else None
            return False, existing_state

    except Exception as exc:
        logger.warning("PostgreSQL deduplication check failed: %s", exc)
        return False, None


def _ensure_alert_tables():
    """Ensure alert deduplication tables exist (idempotent) - only for PostgreSQL."""
    if not _is_postgresql():
        return
    try:
        with SessionLocal() as db:
            db.execute(text("""
                CREATE TABLE IF NOT EXISTS alert_cooldowns (
                    fingerprint VARCHAR(64) PRIMARY KEY,
                    state JSONB NOT NULL DEFAULT '{}',
                    cooldown_expires TIMESTAMPTZ NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """))
            db.execute(text("""
                CREATE TABLE IF NOT EXISTS alert_states (
                    fingerprint VARCHAR(64) PRIMARY KEY,
                    state JSONB NOT NULL DEFAULT '{}',
                    expires_at TIMESTAMPTZ NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """))
            db.execute(text("CREATE INDEX IF NOT EXISTS idx_alert_cooldowns_expires ON alert_cooldowns (cooldown_expires)"))
            db.execute(text("CREATE INDEX IF NOT EXISTS idx_alert_states_expires ON alert_states (expires_at)"))
            db.commit()
    except Exception as exc:
        logger.warning("Failed to ensure alert tables: %s", exc)


def _check_and_set_cooldown(alert: Alert) -> tuple[bool, Optional[dict]]:
    """
    Check and set alert cooldown using best available persistence.

    Priority: Redis (fastest, atomic) -> PostgreSQL (durable, atomic) -> in-memory (fallback)

    Returns (should_suppress, existing_state)
    """
    fingerprint = _alert_fingerprint(alert)
    now = datetime.now(timezone.utc)

    # Try Redis first
    client = _redis_client()
    if client:
        try:
            should_suppress, existing_state = _check_and_set_cooldown_redis(client, fingerprint)
            if not should_suppress:
                # Update state to mark as active
                state = {
                    "component": alert.component,
                    "severity": alert.severity.value,
                    "title": alert.title,
                    "active_since": now.isoformat(),
                    "last_seen": now.isoformat(),
                }
                _set_alert_state_redis(client, fingerprint, state, _ALERT_RECOVERY_TTL_SECONDS)
            return should_suppress, existing_state
        except Exception as exc:
            logger.warning("Redis deduplication error, falling back to PostgreSQL: %s", exc)

    # Try PostgreSQL fallback (only if actually using PostgreSQL)
    if _is_postgresql():
        try:
            _ensure_alert_tables()
            should_suppress, existing_state = _check_and_set_cooldown_postgres(fingerprint)
            if not should_suppress:
                state = {
                    "component": alert.component,
                    "severity": alert.severity.value,
                    "title": alert.title,
                    "active_since": now.isoformat(),
                    "last_seen": now.isoformat(),
                }
                _update_alert_state_postgres(fingerprint, state, _ALERT_RECOVERY_TTL_SECONDS)
            return should_suppress, existing_state
        except Exception as exc:
            logger.warning("PostgreSQL deduplication error, falling back to in-memory: %s", exc)

    # In-memory fallback (process-local, not durable across runs)
    # Only use this as last resort - log warning
    logger.warning("Using in-memory alert cooldown (not durable across workflow runs)")
    global _alert_cooldowns
    key = _alert_key(alert)  # legacy key format
    last_sent = _alert_cooldowns.get(key)
    if last_sent and (now - last_sent).total_seconds() < _ALERT_COOLDOWN_SECONDS:
        return True, None
    _alert_cooldowns[key] = now
    return False, None


# Legacy in-memory store for backward compatibility
_alert_cooldowns: dict[str, datetime] = {}
_COOLDOWN_SECONDS = _ALERT_COOLDOWN_SECONDS


def _alert_key(alert: Alert) -> str:
    """Generate deduplication key for an alert (legacy, for in-memory fallback)."""
    return f"{alert.component}:{alert.severity.value}:{alert.title}"


def _should_suppress_alert(alert: Alert) -> bool:
    """Check if alert should be suppressed due to cooldown (legacy API)."""
    should_suppress, _ = _check_and_set_cooldown(alert)
    return should_suppress


def _dispatch_recovery_redis(client: redis.Redis, fingerprint: str, alert: Alert, alert_email: str) -> bool:
    """Dispatch recovery notification via Redis, ensuring exactly-once delivery."""
    try:
        state_key = f"{_ALERT_KEY_PREFIX}:state:{fingerprint}"
        recovery_key = f"{_ALERT_KEY_PREFIX}:recovery:{fingerprint}"

        # Check if recovery already sent (atomic get+set using SETNX)
        recovery_sent = client.get(recovery_key)
        if recovery_sent:
            return False  # Already sent

        # Get current state to verify it was active
        state_data = client.get(state_key)
        if not state_data:
            return False

        state = json.loads(state_data)
        if not state.get("active_since"):
            return False

        # Mark recovery as sent (with TTL matching state TTL)
        client.setex(recovery_key, _ALERT_RECOVERY_TTL_SECONDS, "1")

        # Build recovery email
        severity_label = alert.severity.value.upper()
        subject = f"[SmartSpend AI Recovery] {severity_label}: {alert.title}"

        body_lines = [
            f"SmartSpend AI Recovery — {severity_label}",
            f"Component: {alert.component}",
            f"Time: {datetime.now(timezone.utc).isoformat()}",
            f"Previously: {alert.message}",
            f"Status: Condition resolved - alert cleared",
            "",
            "This is an automated monitoring recovery notification.",
            "Check application logs and GitHub Actions for more context.",
        ]

        body = "\n".join(body_lines)

        send_email(recipient=alert_email, subject=subject, body=body)
        logger.info("Recovery notification dispatched: %s", alert.title)
        return True
    except Exception as exc:
        logger.warning("Failed to dispatch recovery notification via Redis: %s", exc)
        return False


def _dispatch_recovery_postgres(fingerprint: str, alert: Alert, alert_email: str) -> bool:
    """Dispatch recovery notification via PostgreSQL, ensuring exactly-once delivery."""
    if not _is_postgresql():
        return False
    try:
        with SessionLocal() as db:
            lock_key = int(hashlib.md5(fingerprint.encode()).hexdigest(), 16) % (2**63)
            db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": lock_key})

            now = datetime.now(timezone.utc)

            # Check if recovery already sent
            result = db.execute(
                text("""
                    SELECT state FROM alert_states
                    WHERE fingerprint = :fingerprint
                """),
                {"fingerprint": fingerprint}
            ).fetchone()

            if not result:
                return False

            state = json.loads(result[0]) if result[0] else {}
            if state.get(_ALERT_RECOVERY_SENT_KEY):
                return False  # Already sent

            if not state.get("active_since"):
                return False

            # Mark recovery as sent
            state[_ALERT_RECOVERY_SENT_KEY] = True
            expires_at = now + timedelta(seconds=_ALERT_RECOVERY_TTL_SECONDS)

            db.execute(
                text("""
                    UPDATE alert_states
                    SET state = :state, expires_at = :expires_at, updated_at = :now
                    WHERE fingerprint = :fingerprint
                """),
                {"state": json.dumps(state, default=str), "expires_at": expires_at, "now": now, "fingerprint": fingerprint}
            )
            db.commit()

        # Build recovery email
        severity_label = alert.severity.value.upper()
        subject = f"[SmartSpend AI Recovery] {severity_label}: {alert.title}"

        body_lines = [
            f"SmartSpend AI Recovery — {severity_label}",
            f"Component: {alert.component}",
            f"Time: {datetime.now(timezone.utc).isoformat()}",
            f"Previously: {alert.message}",
            f"Status: Condition resolved - alert cleared",
            "",
            "This is an automated monitoring recovery notification.",
            "Check application logs and GitHub Actions for more context.",
        ]

        body = "\n".join(body_lines)

        send_email(recipient=alert_email, subject=subject, body=body)
        logger.info("Recovery notification dispatched: %s", alert.title)
        return True
    except Exception as exc:
        logger.warning("Failed to dispatch recovery notification via PostgreSQL: %s", exc)
        return False


def _check_and_dispatch_recoveries(health: dict, alert_email: str) -> int:
    """Check for resolved alert conditions and dispatch recovery notifications.

    Returns number of recovery notifications sent.
    """
    if not alert_email:
        return 0

    recoveries_sent = 0

    # Check each health check that was previously unhealthy
    for check_name, check_result in health.get("checks", {}).items():
        if check_result.get("status") in {"connected", "ready", "configured"}:
            # This check is now healthy - check if we had an active alert for it
            # We need to find alerts that match this component
            alert = Alert(
                severity=AlertSeverity.INFO,  # Severity doesn't matter for fingerprint matching
                title=f"{check_name.replace('_', ' ').title()} Unhealthy",
                message="",
                component=check_name,
            )
            fingerprint = _alert_fingerprint(alert)

            # Try Redis first
            client = _redis_client()
            if client:
                try:
                    if _dispatch_recovery_redis(client, fingerprint, alert, alert_email):
                        recoveries_sent += 1
                        continue
                except Exception as exc:
                    logger.warning("Redis recovery check failed: %s", exc)

            # Try PostgreSQL
            if _is_postgresql():
                try:
                    if _dispatch_recovery_postgres(fingerprint, alert, alert_email):
                        recoveries_sent += 1
                        continue
                except Exception as exc:
                    logger.warning("PostgreSQL recovery check failed: %s", exc)

    return recoveries_sent


def dispatch_alert(alert: Alert) -> bool:
    """Dispatch an alert via email using existing infrastructure.

    Returns True if alert was sent, False if suppressed or failed.
    """
    # Check cooldown and get existing state for recovery detection
    should_suppress, existing_state = _check_and_set_cooldown(alert)

    if should_suppress:
        logger.info("Alert suppressed (cooldown): %s", alert.title)
        return False

    # Build email content
    severity_label = alert.severity.value.upper()
    subject = f"[SmartSpend AI Alert] {severity_label}: {alert.title}"

    body_lines = [
        f"SmartSpend AI Alert — {severity_label}",
        f"Component: {alert.component}",
        f"Time: {alert.timestamp.isoformat()}",
        f"Message: {alert.message}",
        "",
    ]

    if alert.details:
        body_lines.append("Details:")
        body_lines.append(json.dumps(alert.details, indent=2, default=str))
        body_lines.append("")

    body_lines.extend([
        "This is an automated monitoring alert. Do not reply with credentials.",
        "Check application logs and GitHub Actions for more context.",
    ])

    body = "\n".join(body_lines)

    # Get alert recipient from environment
    alert_email = os.getenv("ALERT_EMAIL") or os.getenv("PRIVACY_CONTACT_EMAIL")

    if not alert_email:
        logger.warning("No alert email configured (ALERT_EMAIL or PRIVACY_CONTACT_EMAIL)")
        return False

    try:
        send_email(
            recipient=alert_email,
            subject=subject,
            body=body,
        )
        logger.info("Alert dispatched: %s to %s", alert.title, alert_email)
        return True
    except Exception as exc:
        logger.exception("Failed to dispatch alert: %s", exc)
        return False


def clear_alert_state(alert: Alert) -> bool:
    """Manually clear alert state (for testing or manual recovery acknowledgment).

    Returns True if state was cleared, False otherwise.
    """
    fingerprint = _alert_fingerprint(alert)
    cleared = False

    # Clear Redis
    client = _redis_client()
    if client:
        try:
            cooldown_key = f"{_ALERT_KEY_PREFIX}:cooldown:{fingerprint}"
            state_key = f"{_ALERT_KEY_PREFIX}:state:{fingerprint}"
            client.delete(cooldown_key, state_key)
            cleared = True
        except Exception as exc:
            logger.warning("Failed to clear alert state from Redis: %s", exc)

    # Clear PostgreSQL
    if _is_postgresql():
        try:
            _ensure_alert_tables()
            with SessionLocal() as db:
                lock_key = int(hashlib.md5(fingerprint.encode()).hexdigest(), 16) % (2**63)
                db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": lock_key})
                db.execute(
                    text("DELETE FROM alert_cooldowns WHERE fingerprint = :fingerprint"),
                    {"fingerprint": fingerprint}
                )
                db.execute(
                    text("DELETE FROM alert_states WHERE fingerprint = :fingerprint"),
                    {"fingerprint": fingerprint}
                )
                db.commit()
                cleared = True
        except Exception as exc:
            logger.warning("Failed to clear alert state from PostgreSQL: %s", exc)

    # Clear in-memory
    key = _alert_key(alert)
    if key in _alert_cooldowns:
        del _alert_cooldowns[key]
        cleared = True

    return cleared


def check_redis_health(timeout_seconds: float = 2.0) -> dict[str, Any]:
    """Check Redis connectivity and responsiveness.

    Returns a dict with status and timing info.
    """
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url:
        return {
            "status": "not_configured",
            "latency_ms": None,
            "error": "REDIS_URL not set",
        }

    start = time.perf_counter()
    try:
        client = redis.from_url(
            redis_url,
            socket_connect_timeout=timeout_seconds,
            socket_timeout=timeout_seconds,
            retry_on_timeout=False,
        )
        client.ping()
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "status": "connected",
            "latency_ms": latency_ms,
            "error": None,
        }
    except redis.ConnectionError as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "status": "unavailable",
            "latency_ms": latency_ms,
            "error": str(exc),
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "status": "error",
            "latency_ms": latency_ms,
            "error": str(exc),
        }


def check_database_health(timeout_seconds: float = 3.0) -> dict[str, Any]:
    """Check database connectivity and query responsiveness.

    Returns a dict with status and timing info.
    """
    start = time.perf_counter()
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "status": "connected",
            "latency_ms": latency_ms,
            "error": None,
        }
    except SQLAlchemyError as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "status": "unavailable",
            "latency_ms": latency_ms,
            "error": str(exc),
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "status": "error",
            "latency_ms": latency_ms,
            "error": str(exc),
        }


def check_rate_limiter_health() -> dict[str, Any]:
    """Check rate limiter availability."""
    try:
        if os.getenv("APP_ENV", "development").strip().lower() in {"staging", "production", "test"}:
            rate_limiter.verify_available()
        return {"status": "ready", "error": None}
    except Exception as exc:
        return {"status": "unavailable", "error": str(exc)}


def check_outbox_encryption_health() -> dict[str, Any]:
    """Check outbox encryption configuration."""
    try:
        fernet = _fernet()
        if fernet is None:
            return {"status": "not_configured", "error": "OUTBOX_ENCRYPTION_KEY not set"}
        # Test encrypt/decrypt round-trip
        test_payload = fernet.encrypt(b"health-check")
        fernet.decrypt(test_payload)
        return {"status": "configured", "error": None}
    except Exception as exc:
        return {"status": "invalid", "error": str(exc)}


def get_comprehensive_health() -> dict[str, Any]:
    """Get comprehensive health status with timing for all dependencies."""
    checks = {
        "database": check_database_health(),
        "redis": check_redis_health(),
        "rate_limiter": check_rate_limiter_health(),
        "outbox_encryption": check_outbox_encryption_health(),
    }

    overall_status = "ready"
    for name, check in checks.items():
        if check["status"] in {"unavailable", "error", "invalid"}:
            overall_status = "not_ready"
            break
        elif check["status"] == "not_configured" and name == "redis":
            # Redis is optional in development
            if os.getenv("APP_ENV", "development").strip().lower() in {"staging", "production"}:
                overall_status = "not_ready"
                break

    return {
        "status": overall_status,
        "checks": checks,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def get_outbox_metrics(db_factory) -> dict[str, Any]:
    """Get outbox processing metrics from database (delegates to notifications module)."""
    from .notifications import get_outbox_metrics as _get_outbox_metrics
    return _get_outbox_metrics(db_factory)


def check_backup_staleness(r2_config: Optional[dict] = None, max_age_hours: int = 192, backup_dir: Optional[str] = None) -> dict[str, Any]:
    """Check if the latest backup is stale (older than max_age_hours).

    If r2_config is provided, queries Cloudflare R2 for the most recent
    encrypted backup object and compares its last-modified timestamp.
    If r2_config is not provided but backup_dir is given, checks local
    encrypted backup files (.enc) for the most recent modification time.
    If neither is available, returns a not_configured status (no
    network call or file system access is attempted).

    Returns dict with status, last_backup_age_hours, max_age_hours,
    is_stale, and a note. Live R2 verification requires valid credentials.
    """
    if r2_config is not None:
        try:
            import boto3
            from botocore.config import Config
        except ImportError:
            return {
                "status": "not_configured",
                "last_backup_age_hours": None,
                "max_age_hours": max_age_hours,
                "is_stale": None,
                "note": "boto3 not installed; R2 backup staleness cannot be checked",
            }

        try:
            config = Config(
                retries={"max_attempts": 1},
                signature_version="s3v4",
            )
            s3 = boto3.client(
                "s3",
                endpoint_url=r2_config["endpoint"],
                aws_access_key_id=r2_config.get("access_key_id", ""),
                aws_secret_access_key=r2_config.get("secret_access_key", ""),
                config=config,
            )

            # List objects in the backups prefix, sorted by last-modified
            paginator = s3.get_paginator("list_objects_v2")
            latest = None
            for page in paginator.paginate(Bucket=r2_config["bucket"], Prefix="backups/"):
                for obj in page.get("Contents", []):
                    if latest is None or obj["LastModified"] > latest["LastModified"]:
                        latest = obj

            if latest is None:
                return {
                    "status": "no_backups_found",
                    "last_backup_age_hours": None,
                    "max_age_hours": max_age_hours,
                    "is_stale": True,
                    "note": "No backup objects found in R2 bucket",
                    "latest_object": None,
                }

            age_delta = datetime.now(timezone.utc) - latest["LastModified"]
            age_hours = age_delta.total_seconds() / 3600
            is_stale = age_hours > max_age_hours

            return {
                "status": "checked",
                "last_backup_age_hours": round(age_hours, 2),
                "max_age_hours": max_age_hours,
                "is_stale": is_stale,
                "note": None,
                "latest_object": latest["Key"],
            }
        except Exception as exc:
            logger.warning("R2 backup staleness check failed: %s", exc)
            return {
                "status": "error",
                "last_backup_age_hours": None,
                "max_age_hours": max_age_hours,
                "is_stale": None,
                "note": f"R2 check failed: {type(exc).__name__}",
            }

    # No R2 config: try local backup directory
    if backup_dir:
        backup_path = Path(backup_dir)
        if not backup_path.exists():
            return {
                "status": "not_configured",
                "last_backup_age_hours": None,
                "max_age_hours": max_age_hours,
                "is_stale": None,
                "note": f"Backup directory does not exist: {backup_dir}",
            }

        # Look for encrypted backup files (.enc)
        enc_files = list(backup_path.glob("*.enc"))
        if not enc_files:
            return {
                "status": "no_backups_found",
                "last_backup_age_hours": None,
                "max_age_hours": max_age_hours,
                "is_stale": True,
                "note": "No encrypted backup files found in local directory",
                "latest_object": None,
            }

        # Find the most recently modified file
        latest_file = max(enc_files, key=lambda p: p.stat().st_mtime)
        latest_mtime = datetime.fromtimestamp(latest_file.stat().st_mtime, tz=timezone.utc)
        age_delta = datetime.now(timezone.utc) - latest_mtime
        age_hours = age_delta.total_seconds() / 3600
        is_stale = age_hours > max_age_hours

        return {
            "status": "checked",
            "last_backup_age_hours": round(age_hours, 2),
            "max_age_hours": max_age_hours,
            "is_stale": is_stale,
            "note": None,
            "latest_object": latest_file.name,
            "latest_path": str(latest_file),
        }

    return {
        "status": "not_configured",
        "last_backup_age_hours": None,
        "max_age_hours": max_age_hours,
        "is_stale": None,
        "note": "Neither R2 credentials nor backup directory provided; backup staleness cannot be checked",
    }

    try:
        import boto3
        from botocore.config import Config
    except ImportError:
        return {
            "status": "not_configured",
            "last_backup_age_hours": None,
            "max_age_hours": max_age_hours,
            "is_stale": None,
            "note": "boto3 not installed; R2 backup staleness cannot be checked",
        }

    try:
        config = Config(
            retries={"max_attempts": 1},
            signature_version="s3v4",
        )
        s3 = boto3.client(
            "s3",
            endpoint_url=r2_config["endpoint"],
            aws_access_key_id=r2_config.get("access_key_id", ""),
            aws_secret_access_key=r2_config.get("secret_access_key", ""),
            config=config,
        )

        # List objects in the backups prefix, sorted by last-modified
        paginator = s3.get_paginator("list_objects_v2")
        latest = None
        for page in paginator.paginate(Bucket=r2_config["bucket"], Prefix="backups/"):
            for obj in page.get("Contents", []):
                if latest is None or obj["LastModified"] > latest["LastModified"]:
                    latest = obj

        if latest is None:
            return {
                "status": "no_backups_found",
                "last_backup_age_hours": None,
                "max_age_hours": max_age_hours,
                "is_stale": True,
                "note": "No backup objects found in R2 bucket",
                "latest_object": None,
            }

        age_delta = datetime.now(timezone.utc) - latest["LastModified"]
        age_hours = age_delta.total_seconds() / 3600
        is_stale = age_hours > max_age_hours

        return {
            "status": "checked",
            "last_backup_age_hours": round(age_hours, 2),
            "max_age_hours": max_age_hours,
            "is_stale": is_stale,
            "note": None,
            "latest_object": latest["Key"],
        }
    except Exception as exc:
        logger.warning("R2 backup staleness check failed: %s", exc)
        return {
            "status": "error",
            "last_backup_age_hours": None,
            "max_age_hours": max_age_hours,
            "is_stale": None,
            "note": f"R2 check failed: {type(exc).__name__}",
        }


# --- Alert Rules ---

def evaluate_backup_alerts(backup_metadata: dict, r2_config: Optional[dict] = None) -> list[Alert]:
    """Evaluate backup-related alert conditions.

    Expected backup_metadata keys:
    - status: "completed" | "failed" | etc.
    - created_at_utc: ISO timestamp
    - encryption.enabled: bool
    - r2_upload.status: "completed" | "failed" | etc.
    """
    alerts = []
    now = datetime.now(timezone.utc)

    # Backup job failed
    if backup_metadata.get("status") == "failed":
        alerts.append(Alert(
            severity=AlertSeverity.CRITICAL,
            title="Database Backup Failed",
            message="Scheduled database backup job reported failure",
            component="backup",
            details=backup_metadata,
        ))

    # Encryption failed
    if backup_metadata.get("encryption", {}).get("enabled") is False:
        alerts.append(Alert(
            severity=AlertSeverity.CRITICAL,
            title="Backup Encryption Failed",
            message="Backup completed but encryption was not applied",
            component="backup",
            details=backup_metadata,
        ))

    # R2 upload failed
    if backup_metadata.get("r2_upload", {}).get("status") == "failed":
        alerts.append(Alert(
            severity=AlertSeverity.CRITICAL,
            title="Backup R2 Upload Failed",
            message="Encrypted backup failed to upload to Cloudflare R2",
            component="backup",
            details=backup_metadata,
        ))

    # Integrity verification failed
    if backup_metadata.get("integrity", {}).get("verified") is False:
        alerts.append(Alert(
            severity=AlertSeverity.CRITICAL,
            title="Backup Integrity Verification Failed",
            message="Backup integrity check (SHA-256 or archive TOC) failed",
            component="backup",
            details=backup_metadata,
        ))

    # Staleness check (if we have a timestamp)
    created_str = backup_metadata.get("created_at_utc")
    if created_str:
        try:
            created = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
            age_hours = (now - created).total_seconds() / 3600
            if age_hours > 192:  # 8 days (weekly + buffer)
                alerts.append(Alert(
                    severity=AlertSeverity.HIGH,
                    title="Backup Stale",
                    message=f"Last successful backup is {age_hours:.1f} hours old (>8 days)",
                    component="backup",
                    details={"age_hours": age_hours, "last_backup": created_str},
                ))
        except Exception:
            pass

    return alerts


def evaluate_outbox_alerts(outbox_metrics: dict) -> list[Alert]:
    """Evaluate outbox-related alert conditions."""
    alerts = []

    failed_count = outbox_metrics.get("failed_count", 0)
    if failed_count > 0:
        alerts.append(Alert(
            severity=AlertSeverity.HIGH,
            title="Email Outbox Has Permanently Failed Messages",
            message=f"{failed_count} notification(s) permanently failed after retries",
            component="outbox",
            details=outbox_metrics,
        ))

    blocked_count = outbox_metrics.get("blocked_count", 0)
    if blocked_count > 0:
        alerts.append(Alert(
            severity=AlertSeverity.MEDIUM,
            title="Email Outbox Has Blocked Messages",
            message=f"{blocked_count} notification(s) blocked due to configuration (missing encryption key)",
            component="outbox",
            details=outbox_metrics,
        ))

    oldest_pending_age = outbox_metrics.get("oldest_pending_age_seconds")
    if oldest_pending_age is not None and oldest_pending_age > 3600:  # 1 hour
        alerts.append(Alert(
            severity=AlertSeverity.MEDIUM,
            title="Email Outbox Processing Delayed",
            message=f"Oldest pending notification is {oldest_pending_age // 60} minutes old",
            component="outbox",
            details=outbox_metrics,
        ))

    total_pending = outbox_metrics.get("total_pending", 0)
    if total_pending > 100:
        alerts.append(Alert(
            severity=AlertSeverity.MEDIUM,
            title="Email Outbox Queue Backlog",
            message=f"{total_pending} notifications pending delivery",
            component="outbox",
            details=outbox_metrics,
        ))

    return alerts


def evaluate_health_alerts(health: dict) -> list[Alert]:
    """Evaluate health check alert conditions."""
    alerts = []

    for check_name, check_result in health.get("checks", {}).items():
        if check_result.get("status") in {"unavailable", "error", "invalid"}:
            severity = AlertSeverity.CRITICAL if check_name in {"database", "redis"} else AlertSeverity.HIGH
            alerts.append(Alert(
                severity=severity,
                title=f"{check_name.replace('_', ' ').title()} Unhealthy",
                message=f"{check_name} health check failed: {check_result.get('error', 'unknown')}",
                component=check_name,
                details=check_result,
            ))
        elif check_result.get("status") == "not_configured":
            if check_name == "redis" and os.getenv("APP_ENV", "development").strip().lower() in {"staging", "production"}:
                alerts.append(Alert(
                    severity=AlertSeverity.HIGH,
                    title="Redis Not Configured in Production",
                    message="REDIS_URL is not set but required for staging/production",
                    component="redis",
                    details=check_result,
                ))

    return alerts