"""Single-use password recovery and email verification endpoints."""

from __future__ import annotations

import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from sqlalchemy import text

from .audit import log_security_event
from .auth import get_current_user, get_stored_password_hash, hash_password, verify_password
from .database import get_db
from .models.privacy import OneTimeToken
from .models.user import User
from .notifications import notification_storage_ready, queue_email, render_email_template
from .rate_limiting import limit_recovery_operation, request_ip

router = APIRouter(prefix="/auth", tags=["Account recovery"])
RESET_TTL = timedelta(minutes=30)
VERIFY_TTL = timedelta(hours=24)


class EmailRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)

    @field_validator("email")
    @classmethod
    def normalize(cls, value):
        value = value.strip().lower()
        if ("@" not in value or value.startswith("@") or value.endswith("@") or
                any(ch.isspace() for ch in value) or len(value.rsplit("@", 1)[-1].split(".")) < 2):
            raise ValueError("Enter a valid email address")
        return value


class TokenRequest(BaseModel):
    token: str = Field(min_length=32, max_length=160)


class PasswordResetRequest(TokenRequest):
    new_password: str = Field(min_length=12, max_length=72)

    @field_validator("new_password")
    @classmethod
    def bcrypt_length(cls, value):
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be no longer than 72 bytes")
        return value


class EmailChangeRequest(EmailRequest):
    current_password: str = Field(min_length=1, max_length=72)


def _token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _issue(db: Session, user: User, purpose: str, lifetime: timedelta) -> str | None:
    # Without encryption configured, do not persist or reveal a token that
    # cannot be safely delivered through the outbox.
    base = os.getenv("FRONTEND_PUBLIC_URL", "").strip().rstrip("/")
    if not notification_storage_ready() or not base.startswith("https://"):
        return None
    now = datetime.now(timezone.utc)
    db.query(OneTimeToken).filter(
        OneTimeToken.user_id == user.id,
        OneTimeToken.purpose == purpose,
        OneTimeToken.consumed_at.is_(None),
    ).update({OneTimeToken.consumed_at: now}, synchronize_session=False)
    raw = secrets.token_urlsafe(48)
    token = OneTimeToken(
        user_id=user.id, purpose=purpose, token_hash=_token_hash(raw),
        expires_at=now + lifetime,
    )
    db.add(token)
    db.flush()
    query = {"password_reset": "reset_token", "email_change": "email_change_token"}.get(purpose, "verify_token")
    recipient = user.pending_email if (purpose == "email_change" and user.pending_email) else user.email
    subject, body, html_body = render_email_template(purpose, action_url=f"{base}/#{query}={raw}")
    queue_email(
        db, event_type=purpose, recipient=recipient,
        subject=subject,
        body=body,
        html_body=html_body,
        idempotency_key=f"{purpose}:{token.id}:{secrets.token_hex(8)}",
    )
    return raw


@router.post("/password-reset/request")
def request_password_reset(data: EmailRequest, request: Request, db: Session = Depends(get_db)):
    limit_recovery_operation("password-reset", request, data.email)
    # Use SECURITY DEFINER function for recovery lookup (prevents enumeration) - PostgreSQL only
    if db.bind and db.bind.dialect.name == "postgresql":
        user_data = db.execute(
            text("SELECT * FROM auth_get_user_for_recovery(:email)"),
            {"email": data.email}
        ).mappings().first()
    else:
        # Fallback for SQLite tests
        user_obj = db.query(User).filter(User.email == data.email).one_or_none()
        if user_obj:
            user_data = {"user_id": user_obj.id, "email": user_obj.email, "pending_email": user_obj.pending_email}
        else:
            user_data = None

    if user_data is not None:
        # Use SECURITY DEFINER function for token issuance - PostgreSQL only
        if db.bind and db.bind.dialect.name == "postgresql":
            raw_token = db.execute(
                text("SELECT auth_issue_token(:uid, :purpose, :expires)"),
                {"uid": user_data["user_id"], "purpose": "password_reset", "expires": datetime.now(timezone.utc) + RESET_TTL}
            ).scalar()
        else:
            # Fallback for SQLite tests
            user_obj = db.query(User).filter(User.id == user_data["user_id"]).one()
            raw_token = _issue(db, user_obj, "password_reset", RESET_TTL)

        if raw_token:
            # Queue email with the raw token
            base = os.getenv("FRONTEND_PUBLIC_URL", "").strip().rstrip("/")
            subject, body, html_body = render_email_template("password_reset", action_url=f"{base}/#reset_token={raw_token}")
            queue_email(
                db, event_type="password_reset", recipient=user_data["email"],
                subject=subject, body=body, html_body=html_body,
                idempotency_key=f"password_reset:{user_data['user_id']}:{secrets.token_hex(8)}",
            )
        db.commit()
    # Same body and status whether the account exists, or mail is configured.
    return {"message": "If the account is eligible, recovery instructions will be sent."}


@router.post("/password-reset/confirm")
def confirm_password_reset(data: PasswordResetRequest, request: Request, db: Session = Depends(get_db)):
    limit_recovery_operation("password-reset-confirm", request, _token_hash(data.token))
    # Use SECURITY DEFINER function for atomic token verification and consumption - PostgreSQL only
    if db.bind and db.bind.dialect.name == "postgresql":
        result = db.execute(
            text("SELECT * FROM auth_verify_and_consume_token(:token, :purpose)"),
            {"token": data.token, "purpose": "password_reset"}
        ).mappings().first()
    else:
        # Fallback for SQLite tests - use original logic
        row = db.query(OneTimeToken).filter_by(
            token_hash=_token_hash(data.token), purpose="password_reset",
        ).with_for_update().one_or_none()
        now = datetime.now(timezone.utc)
        if row is None or row.consumed_at is not None or row.expires_at.replace(tzinfo=timezone.utc) <= now:
            raise HTTPException(status_code=400, detail="This recovery link is invalid or expired")
        user = db.query(User).filter(User.id == row.user_id).with_for_update().one_or_none()
        if user is None:
            raise HTTPException(status_code=400, detail="This recovery link is invalid or expired")
        result = {"user_id": user.id, "email": user.email}

    if not result or result["user_id"] == 0:
        raise HTTPException(status_code=400, detail="This recovery link is invalid or expired")

    # Use SECURITY DEFINER function for atomic password update with token_version increment - PostgreSQL only
    if db.bind and db.bind.dialect.name == "postgresql":
        updated = db.execute(
            text("SELECT auth_update_user_password(:uid, :hash)"),
            {"uid": result["user_id"], "hash": hash_password(data.new_password)}
        ).scalar()
    else:
        # Fallback for SQLite tests
        user = db.query(User).filter(User.id == result["user_id"]).one()
        user.password_hash = hash_password(data.new_password)
        user.token_version = (user.token_version or 0) + 1
        db.query(OneTimeToken).filter(
            OneTimeToken.user_id == user.id,
            OneTimeToken.purpose == "password_reset",
            OneTimeToken.consumed_at.is_(None),
        ).update({OneTimeToken.consumed_at: now}, synchronize_session=False)
        updated = True

    if not updated:
        raise HTTPException(status_code=400, detail="This recovery link is invalid or expired")

    # Send password changed notification
    subj, text_body, html_body = render_email_template("password_changed")
    queue_email(
        db, event_type="password_changed", recipient=result["email"],
        subject=subj, body=text_body, html_body=html_body,
        idempotency_key=f"password_changed:{result['user_id']}:{data.token[:16]}",
    )
    log_security_event("auth.password_reset.completed", user_id=result["user_id"], ip_address=request_ip(request), db=db)
    db.commit()
    return {"message": "Password updated. Sign in again with your new password."}


@router.post("/email-verification/request")
def request_email_verification(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    limit_recovery_operation("email-verification", request, user.email)
    if not user.email_verified:
        # Use SECURITY DEFINER function for token issuance - PostgreSQL only
        if db.bind and db.bind.dialect.name == "postgresql":
            raw_token = db.execute(
                text("SELECT auth_issue_token(:uid, :purpose, :expires)"),
                {"uid": user.id, "purpose": "email_verification", "expires": datetime.now(timezone.utc) + VERIFY_TTL}
            ).scalar()
        else:
            # Fallback for SQLite tests
            raw_token = _issue(db, user, "email_verification", VERIFY_TTL)
        if raw_token:
            # Queue email with the raw token
            base = os.getenv("FRONTEND_PUBLIC_URL", "").strip().rstrip("/")
            subject, body, html_body = render_email_template("email_verification", action_url=f"{base}/#verify_token={raw_token}")
            queue_email(
                db, event_type="email_verification", recipient=user.email,
                subject=subject, body=body, html_body=html_body,
                idempotency_key=f"email_verification:{user.id}:{secrets.token_hex(8)}",
            )
        db.commit()
    return {"message": "If verification is available, instructions will be sent."}


@router.post("/email-verification/confirm")
def confirm_email_verification(data: TokenRequest, request: Request, db: Session = Depends(get_db)):
    limit_recovery_operation("email-verification-confirm", request, _token_hash(data.token))
    # Use SECURITY DEFINER function for atomic token verification and consumption - PostgreSQL only
    if db.bind and db.bind.dialect.name == "postgresql":
        result = db.execute(
            text("SELECT * FROM auth_verify_and_consume_token(:token, :purpose)"),
            {"token": data.token, "purpose": "email_verification"}
        ).mappings().first()
    else:
        # Fallback for SQLite tests
        row = db.query(OneTimeToken).filter_by(
            token_hash=_token_hash(data.token), purpose="email_verification",
        ).with_for_update().one_or_none()
        now = datetime.now(timezone.utc)
        if row is None or row.consumed_at is not None or row.expires_at.replace(tzinfo=timezone.utc) <= now:
            raise HTTPException(status_code=400, detail="This verification link is invalid or expired")
        user = db.query(User).filter(User.id == row.user_id).with_for_update().one_or_none()
        if user is None:
            raise HTTPException(status_code=400, detail="This verification link is invalid or expired")
        result = {"user_id": user.id, "email": user.email}

    if not result or result["user_id"] == 0:
        raise HTTPException(status_code=400, detail="This verification link is invalid or expired")

    # Use SECURITY DEFINER function for email verification - PostgreSQL only
    if db.bind and db.bind.dialect.name == "postgresql":
        verified = db.execute(
            text("SELECT auth_verify_email(:uid)"),
            {"uid": result["user_id"]}
        ).scalar()
    else:
        # Fallback for SQLite tests
        user = db.query(User).filter(User.id == result["user_id"]).one()
        user.email_verified = True
        row.consumed_at = now
        verified = True

    if not verified:
        raise HTTPException(status_code=400, detail="This verification link is invalid or expired")

    log_security_event("auth.email_verification.completed", user_id=result["user_id"], ip_address=request_ip(request), db=db)
    db.commit()
    return {"message": "Email address verified."}


@router.post("/email-change/request")
def request_email_change(data: EmailChangeRequest, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    limit_recovery_operation("email-change", request, str(user.id))
    if not verify_password(data.current_password, get_stored_password_hash(db, user.id, user.password_hash)):
        log_security_event("auth.email_change.request_denied", outcome="failure", user_id=user.id, ip_address=request_ip(request), db=db)
        db.commit()
        raise HTTPException(status_code=403, detail="Current password did not match")
    if data.email != user.email:
        existing = db.query(User).filter(User.email == data.email).one_or_none()
        if existing is None:
            user.pending_email = data.email
            # Persist by SQL as well: on PostgreSQL the current user is a
            # transient object whose attribute changes would be lost.
            db.execute(
                text("UPDATE users SET pending_email=:email WHERE id=:uid"),
                {"email": data.email, "uid": user.id},
            )
            # Use SECURITY DEFINER function for token issuance - PostgreSQL only
            if db.bind and db.bind.dialect.name == "postgresql":
                raw_token = db.execute(
                    text("SELECT auth_issue_token(:uid, :purpose, :expires)"),
                    {"uid": user.id, "purpose": "email_change", "expires": datetime.now(timezone.utc) + VERIFY_TTL}
                ).scalar()
                if raw_token:
                    # Queue email with the raw token
                    base = os.getenv("FRONTEND_PUBLIC_URL", "").strip().rstrip("/")
                    subject, body, html_body = render_email_template("email_change", action_url=f"{base}/#email_change_token={raw_token}")
                    queue_email(
                        db, event_type="email_change", recipient=data.email,
                        subject=subject, body=body, html_body=html_body,
                        idempotency_key=f"email_change:{user.id}:{secrets.token_hex(8)}",
                    )
            else:
                # Fallback for SQLite tests - _issue already queues the email
                raw_token = _issue(db, user, "email_change", VERIFY_TTL)
            log_security_event("auth.email_change.requested", user_id=user.id, ip_address=request_ip(request), db=db)
            db.commit()
    return {"message": "If the new email address is eligible, confirmation instructions will be sent."}


@router.post("/email-change/confirm")
def confirm_email_change(data: TokenRequest, request: Request, db: Session = Depends(get_db)):
    limit_recovery_operation("email-change-confirm", request, _token_hash(data.token))
    # Use SECURITY DEFINER function for atomic token verification and consumption - PostgreSQL only
    if db.bind and db.bind.dialect.name == "postgresql":
        result = db.execute(
            text("SELECT * FROM auth_verify_and_consume_token(:token, :purpose)"),
            {"token": data.token, "purpose": "email_change"}
        ).mappings().first()
    else:
        # Fallback for SQLite tests
        row = db.query(OneTimeToken).filter_by(
            token_hash=_token_hash(data.token), purpose="email_change",
        ).with_for_update().one_or_none()
        now = datetime.now(timezone.utc)
        if row is None or row.consumed_at is not None or row.expires_at.replace(tzinfo=timezone.utc) <= now:
            raise HTTPException(status_code=400, detail="This email change link is invalid or expired")
        user = db.query(User).filter(User.id == row.user_id).with_for_update().one_or_none()
        if user is None or not user.pending_email:
            raise HTTPException(status_code=400, detail="This email change link is invalid or expired")
        result = {"user_id": user.id, "email": user.pending_email}

    if not result or result["user_id"] == 0:
        raise HTTPException(status_code=400, detail="This email change link is invalid or expired")

    # The SECURITY DEFINER function already returns the correct email (pending_email for email_change)
    # and has consumed the token atomically
    # Now use SECURITY DEFINER function to confirm email change - PostgreSQL only
    if db.bind and db.bind.dialect.name == "postgresql":
        confirmed = db.execute(
            text("SELECT auth_confirm_email_change(:uid)"),
            {"uid": result["user_id"]}
        ).scalar()
    else:
        # Fallback for SQLite tests
        user = db.query(User).filter(User.id == result["user_id"]).one()
        conflict = db.query(User).filter(User.email == user.pending_email, User.id != user.id).one_or_none()
        if conflict is not None:
            raise HTTPException(status_code=409, detail="This email address is no longer available")
        user.email = user.pending_email
        user.pending_email = None
        user.email_verified = True
        user.token_version = (user.token_version or 0) + 1
        row.consumed_at = now
        confirmed = True

    if not confirmed:
        # Check if email is no longer available (conflict)
        conflict = db.query(User).filter(User.email == result["email"], User.id != result["user_id"]).one_or_none()
        if conflict is not None:
            raise HTTPException(status_code=409, detail="This email address is no longer available")
        raise HTTPException(status_code=400, detail="This email change link is invalid or expired")

    log_security_event("auth.email_change.completed", user_id=result["user_id"], ip_address=request_ip(request), db=db)
    db.commit()
    return {"message": "Email address updated. Sign in again with your new email."}
