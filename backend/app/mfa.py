"""Optional RFC 6238 TOTP multi-factor authentication with encrypted secret storage."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from datetime import datetime, timezone
from urllib.parse import quote

from cryptography.fernet import Fernet
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .audit import log_security_event
from .auth import SECRET_KEY, get_current_user, get_stored_password_hash, verify_password
from .database import get_db
from .models.privacy import MfaRecoveryCode
from .models.user import User
from .notifications import queue_email, render_email_template
from .rate_limiting import rate_limiter, request_ip

router = APIRouter(prefix="/auth/mfa", tags=["Multi-factor authentication"])


class MfaConfirmRequest(BaseModel):
    code: str = Field(min_length=6, max_length=12)


class MfaDisableRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=72)
    code: str = Field(min_length=6, max_length=24)


def _get_mfa_encryption_key() -> str | None:
    """Get MFA encryption key if configured and valid.

    Returns the key string if valid, None if not configured or invalid.
    Does not raise exceptions - used for health checks at startup.
    """
    key = os.getenv("MFA_ENCRYPTION_KEY", "").strip()
    if not key:
        return None
    try:
        Fernet(key.encode("ascii"))
        return key
    except (ValueError, UnicodeEncodeError):
        return None


def _mfa_fernet() -> Fernet:
    """Get Fernet cipher for MFA encryption.

    Raises HTTPException 503 if key is not configured or invalid.
    Use this for actual MFA operations that require encryption.
    """
    key = os.getenv("MFA_ENCRYPTION_KEY", "").strip()
    if not key:
        raise HTTPException(
            status_code=503,
            detail="MFA encryption key is not configured on this server.",
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise HTTPException(status_code=503, detail="MFA encryption key configuration is invalid.") from exc


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _totp_at(secret_b32: str, counter: int) -> str:
    padded = secret_b32.upper() + "=" * (-len(secret_b32) % 8)
    key = base64.b32decode(padded, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{code_int % 1_000_000:06d}"


def _matched_totp_counter(secret_b32: str, code: str, *, window: int = 1, now: int | None = None) -> int | None:
    """Return the TOTP counter the code matches, or None."""
    cleaned = code.strip().replace(" ", "")
    if not cleaned.isdigit() or len(cleaned) != 6:
        return None
    current_time = int(time.time()) if now is None else now
    counter = current_time // 30
    for step in range(-window, window + 1):
        if hmac.compare_digest(_totp_at(secret_b32, counter + step), cleaned):
            return counter + step
    return None


def verify_totp_code(secret_b32: str, code: str, *, window: int = 1, now: int | None = None) -> bool:
    return _matched_totp_counter(secret_b32, code, window=window, now=now) is not None


def _consume_totp_step(db: Session, user_id: int, counter: int) -> bool:
    """Atomically consume a TOTP counter; fail closed if schema/DB is unavailable."""
    try:
        if db.bind and db.bind.dialect.name == "postgresql":
            # Login has authenticated the user through auth_find_user_by_email,
            # before get_current_user has established transaction-local RLS context.
            db.execute(
                text("SELECT set_config('app.current_user_id', :uid, true)"),
                {"uid": str(user_id)},
            )
        result = db.execute(
            text("""
                UPDATE users
                SET mfa_last_totp_step = :step
                WHERE id = :uid
                  AND (mfa_last_totp_step IS NULL OR mfa_last_totp_step < :step)
            """),
            {"step": counter, "uid": user_id},
        )
        return result.rowcount == 1
    except Exception:
        # A missing migration or DB error must never turn replay protection off.
        db.rollback()
        return False


def _hash_recovery_code(user_id: int, code: str) -> str:
    normalized = code.strip().upper().replace("-", "")
    return hmac.new(SECRET_KEY.encode("utf-8"), f"mfa-recovery|{user_id}|{normalized}".encode("utf-8"), hashlib.sha256).hexdigest()


def verify_user_mfa_factor(db: Session, user: User, factor: str) -> bool:
    """Verify either a 6-digit TOTP code or a single-use recovery code."""
    if not user.mfa_enabled or not user.mfa_secret_encrypted:
        return False
    cipher = _mfa_fernet()
    secret_b32 = cipher.decrypt(user.mfa_secret_encrypted.encode("ascii")).decode("ascii")
    matched = _matched_totp_counter(secret_b32, factor)
    if matched is not None:
        # The conditional UPDATE is the serialization point: only one concurrent
        # request can advance a user's counter. Missing schema fails closed.
        return _consume_totp_step(db, user.id, matched)
    candidate_hash = _hash_recovery_code(user.id, factor)
    row = (
        db.query(MfaRecoveryCode)
        .filter(
            MfaRecoveryCode.user_id == user.id,
            MfaRecoveryCode.code_hash == candidate_hash,
            MfaRecoveryCode.used_at.is_(None),
        )
        .with_for_update()
        .first()
    )
    if row is not None:
        row.used_at = datetime.now(timezone.utc)
        log_security_event("auth.mfa.recovery_used", user_id=user.id, db=db)
        return True
    return False


@router.post("/enroll")
def enroll_mfa(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rate_limiter.enforce("mfa-enroll-user", str(user.id), 10, 3600)
    if user.mfa_enabled:
        raise HTTPException(status_code=409, detail="Two-factor authentication is already enabled")
    cipher = _mfa_fernet()
    secret_b32 = generate_totp_secret()
    encrypted_secret = cipher.encrypt(secret_b32.encode("ascii")).decode("ascii")
    db.execute(
        text("UPDATE users SET mfa_secret_encrypted=:secret WHERE id=:uid AND mfa_enabled=false"),
        {"secret": encrypted_secret, "uid": user.id},
    )
    user.mfa_secret_encrypted = encrypted_secret
    issuer = "SmartSpend AI"
    label = quote(f"{issuer}:{user.email}")
    uri = f"otpauth://totp/{label}?secret={secret_b32}&issuer={quote(issuer)}&digits=6&period=30"
    try:
        log_security_event("auth.mfa.enroll_started", user_id=user.id, ip_address=request_ip(request), db=db, required=True)
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to record security audit")
    return {
        "secret": secret_b32,
        "otpauth_uri": uri,
        "message": "Scan this URI in your authenticator app and confirm with a 6-digit code.",
    }


@router.post("/confirm")
def confirm_mfa(data: MfaConfirmRequest, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rate_limiter.enforce("mfa-confirm-user", str(user.id), 10, 3600)
    if user.mfa_enabled:
        raise HTTPException(status_code=409, detail="Two-factor authentication is already enabled")
    if not user.mfa_secret_encrypted:
        raise HTTPException(status_code=400, detail="Start MFA enrollment before confirming")
    cipher = _mfa_fernet()
    secret_b32 = cipher.decrypt(user.mfa_secret_encrypted.encode("ascii")).decode("ascii")
    if not verify_totp_code(secret_b32, data.code):
        log_security_event("auth.mfa.confirm_failed", outcome="failure", user_id=user.id, ip_address=request_ip(request), db=db)
        db.commit()
        raise HTTPException(status_code=400, detail="Invalid authenticator code")

    db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id).delete()
    recovery_codes = [f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}" for _ in range(8)]
    for code in recovery_codes:
        db.add(MfaRecoveryCode(user_id=user.id, code_hash=_hash_recovery_code(user.id, code)))
    enabled = db.execute(
        text("UPDATE users SET mfa_enabled=true WHERE id=:uid AND mfa_enabled=false AND mfa_secret_encrypted IS NOT NULL"),
        {"uid": user.id},
    )
    if enabled.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="MFA enrollment state changed; start enrollment again")
    user.mfa_enabled = True
    subj, text_body, html_body = render_email_template("mfa_enabled")
    queue_email(
        db, event_type="mfa_enabled", recipient=user.email,
        subject=subj, body=text_body, html_body=html_body,
        idempotency_key=f"mfa-enabled:{user.id}:{int(time.time())}",
    )
    try:
        log_security_event("auth.mfa.enabled", user_id=user.id, ip_address=request_ip(request), db=db, required=True)
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to record security audit")
    return {
        "mfa_enabled": True,
        "recovery_codes": recovery_codes,
        "message": "Two-factor authentication enabled. Store these recovery codes safely; they will not be shown again.",
    }


@router.post("/confirm")
def confirm_mfa(data: MfaConfirmRequest, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rate_limiter.enforce("mfa-confirm-user", str(user.id), 10, 3600)
    if user.mfa_enabled:
        raise HTTPException(status_code=409, detail="Two-factor authentication is already enabled")
    if not user.mfa_secret_encrypted:
        raise HTTPException(status_code=400, detail="Start MFA enrollment before confirming")
    cipher = _mfa_fernet()
    secret_b32 = cipher.decrypt(user.mfa_secret_encrypted.encode("ascii")).decode("ascii")
    if not verify_totp_code(secret_b32, data.code):
        log_security_event("auth.mfa.confirm_failed", outcome="failure", user_id=user.id, ip_address=request_ip(request), db=db)
        db.commit()
        raise HTTPException(status_code=400, detail="Invalid authenticator code")

    db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id).delete()
    recovery_codes = [f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}" for _ in range(8)]
    for code in recovery_codes:
        db.add(MfaRecoveryCode(user_id=user.id, code_hash=_hash_recovery_code(user.id, code)))
    enabled = db.execute(
        text("UPDATE users SET mfa_enabled=true WHERE id=:uid AND mfa_enabled=false AND mfa_secret_encrypted IS NOT NULL"),
        {"uid": user.id},
    )
    if enabled.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="MFA enrollment state changed; start enrollment again")
    user.mfa_enabled = True
    subj, text_body, html_body = render_email_template("mfa_enabled")
    queue_email(
        db, event_type="mfa_enabled", recipient=user.email,
        subject=subj, body=text_body, html_body=html_body,
        idempotency_key=f"mfa-enabled:{user.id}:{int(time.time())}",
    )
    try:
        log_security_event("auth.mfa.enabled", user_id=user.id, ip_address=request_ip(request), db=db, required=True)
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to record security audit")
    return {
        "mfa_enabled": True,
        "recovery_codes": recovery_codes,
        "message": "Two-factor authentication enabled. Store these recovery codes safely; they will not be shown again.",
    }


@router.post("/disable")
def disable_mfa(data: MfaDisableRequest, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rate_limiter.enforce("mfa-disable-user", str(user.id), 10, 3600)
    if not user.mfa_enabled:
        raise HTTPException(status_code=400, detail="Two-factor authentication is not enabled")
    if not verify_password(data.current_password, get_stored_password_hash(db, user.id, user.password_hash)):
        log_security_event("auth.mfa.disable_denied", outcome="failure", user_id=user.id, ip_address=request_ip(request), db=db)
        db.commit()
        raise HTTPException(status_code=403, detail="Current password did not match")
    if not verify_user_mfa_factor(db, user, data.code):
        log_security_event("auth.mfa.disable_denied", outcome="failure", user_id=user.id, ip_address=request_ip(request), db=db)
        db.commit()
        raise HTTPException(status_code=403, detail="Invalid MFA or recovery code")
    # Persist via SQL: on PostgreSQL get_current_user returns a transient
    # User object whose attribute mutations would not survive commit.
    db.execute(
        text("UPDATE users SET mfa_enabled=false, mfa_secret_encrypted=NULL, token_version=token_version+1 WHERE id=:uid"),
        {"uid": user.id},
    )
    user.mfa_enabled = False
    user.mfa_secret_encrypted = None
    user.token_version = (user.token_version or 0) + 1
    db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id).delete()
    subj, text_body, html_body = render_email_template("mfa_disabled")
    queue_email(
        db, event_type="mfa_disabled", recipient=user.email,
        subject=subj, body=text_body, html_body=html_body,
        idempotency_key=f"mfa-disabled:{user.id}:{int(time.time())}",
    )
    try:
        log_security_event("auth.mfa.disabled", user_id=user.id, ip_address=request_ip(request), db=db, required=True)
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to record security audit")
    return {"mfa_enabled": False, "message": "Two-factor authentication disabled. Sign in again."}