from datetime import datetime, timedelta, timezone
import os
import re
import secrets
import hmac
import hashlib
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
import jwt
from jwt.exceptions import InvalidTokenError
from passlib.context import CryptContext
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from .database import get_db
from .models.user import User
from .models.privacy import ConsentEvent
from sqlalchemy import text
from .audit import log_security_event
from .notifications import queue_email, render_email_template, notification_storage_ready
from .rate_limiting import (
    AUTH_RATE_LIMIT_PER_MINUTE,
    limit_login_account,
    limit_login_attempts,
    limit_registration_account,
    limit_registration_attempts,
    rate_limiter,
    request_ip,
)


# ============================================================
# CONFIG
# ============================================================

SECRET_KEY = os.getenv("JWT_SECRET_KEY")
if not SECRET_KEY or len(SECRET_KEY) < 32:
    raise RuntimeError("Set JWT_SECRET_KEY to a random secret of at least 32 characters in the backend environment.")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("JWT_ACCESS_TOKEN_MINUTES", "60"))
if ACCESS_TOKEN_EXPIRE_MINUTES < 1:
    raise RuntimeError("JWT_ACCESS_TOKEN_MINUTES must be at least 1")
# ============================================================
# PASSWORD SECURITY
# ============================================================

pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto",
)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return pwd_context.verify(password, hashed_password)


def get_stored_password_hash(db: Session, user_id: int, fallback: str = "") -> str:
    """Return the stored password hash for re-verification flows.

    On PostgreSQL, get_current_user() returns a transient User whose
    password_hash is deliberately empty (auth_find_user_by_id does not
    expose hashes). Operations that re-verify the current password
    (MFA disable, account erasure, email change) must fetch the hash
    for the authenticated user's own row instead of trusting the
    possibly-empty attribute. Fails closed (empty string) on error.
    """
    if fallback:
        return fallback
    try:
        row = db.query(User).filter(User.id == user_id).first()
        return row.password_hash if row is not None and row.password_hash else ""
    except Exception:
        db.rollback()
        return ""


# ============================================================
# JWT
# ============================================================

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)
COOKIE_SECURE = os.getenv("APP_ENV", "development").strip().lower() in {"staging", "production"}
COOKIE_SAMESITE = os.getenv("AUTH_COOKIE_SAMESITE", "lax").strip().lower()
if COOKIE_SAMESITE not in {"lax", "strict", "none"}:
    raise RuntimeError("AUTH_COOKIE_SAMESITE must be lax, strict, or none")
# SameSite is based on the site (scheme + registrable domain), not the origin.
# Thus app.smartspend.ai -> api.smartspend.ai can use Lax with credentialed CORS.
# Use None only when the frontend and API are truly cross-site (e.g. Netlify/Render defaults).
SESSION_COOKIE_NAME = "__Host-smartspend_session" if COOKIE_SECURE else "smartspend_session"
PREAUTH_COOKIE_NAME = "__Host-smartspend_preauth" if COOKIE_SECURE else "smartspend_preauth"
CSRF_HEADER_NAME = "X-CSRF-Token"
CSRF_TOKEN_TTL_SECONDS = 15 * 60
PREAUTH_COOKIE_TTL_SECONDS = 60 * 60
# Legacy bearer auth: disabled by default in staging/production, enabled by default otherwise.
# Browser clients should always use cookie-based auth (ALLOW_LEGACY_BEARER_AUTH=false).
# Non-browser clients can explicitly opt in via the env var.
legacy_bearer_default = "false" if COOKIE_SECURE else "true"
legacy_bearer_raw = os.getenv("ALLOW_LEGACY_BEARER_AUTH", legacy_bearer_default).strip().lower()
if legacy_bearer_raw not in {"true", "false"}:
    raise RuntimeError("ALLOW_LEGACY_BEARER_AUTH must be true or false")
ALLOW_LEGACY_BEARER_AUTH = legacy_bearer_raw == "true"


def _csrf_binding(request: Request, response: Response | None = None):
    session_token = request.cookies.get(SESSION_COOKIE_NAME)
    if session_token:
        return "session", session_token
    preauth_token = request.cookies.get(PREAUTH_COOKIE_NAME)
    if not preauth_token:
        preauth_token = secrets.token_urlsafe(32)
        if response is not None:
            response.set_cookie(
                PREAUTH_COOKIE_NAME, preauth_token,
                max_age=PREAUTH_COOKIE_TTL_SECONDS, httponly=True,
                secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE, path="/",
            )
    return "preauth", preauth_token


def _sign_csrf_token(context: str, binding: str, issued_at: int, nonce: str) -> str:
    message = f"csrf-v1|{context}|{binding}|{issued_at}|{nonce}".encode()
    signature = hmac.new(SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()
    return f"{issued_at}.{nonce}.{signature}"


def issue_csrf_token(request: Request, response: Response):
    context, binding = _csrf_binding(request, response)
    issued_at = int(time.time())
    nonce = secrets.token_urlsafe(24)
    value = _sign_csrf_token(context, binding, issued_at, nonce)
    response.headers["Cache-Control"] = "no-store"
    return {"csrf_token": value}


def validate_csrf_token(request: Request, value: str, *, now: int | None = None) -> bool:
    try:
        issued_at_text, nonce, signature = value.split(".", 2)
        issued_at = int(issued_at_text)
    except (AttributeError, TypeError, ValueError):
        return False
    current_time = int(time.time()) if now is None else now
    if issued_at > current_time + 30 or current_time - issued_at > CSRF_TOKEN_TTL_SECONDS:
        return False
    context, binding = _csrf_binding(request)
    expected = _sign_csrf_token(context, binding, issued_at, nonce).rsplit(".", 1)[1]
    return hmac.compare_digest(expected, signature)


def set_session_cookie(response: Response, token: str):
    response.set_cookie(
        SESSION_COOKIE_NAME, token, max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE, path="/",
    )
    response.headers["Cache-Control"] = "no-store"


def clear_auth_cookies(response: Response):
    response.delete_cookie(SESSION_COOKIE_NAME, path="/", secure=COOKIE_SECURE, httponly=True, samesite=COOKIE_SAMESITE)
    response.delete_cookie(PREAUTH_COOKIE_NAME, path="/", secure=COOKIE_SECURE, httponly=True, samesite=COOKIE_SAMESITE)
    response.headers["Cache-Control"] = "no-store"


def create_access_token(user_id: int, token_version: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )

    payload = {
        "sub": str(user_id),
        "ver": token_version,
        "iss": "smartspend-api",
        "aud": "smartspend-app",
        "iat": datetime.now(timezone.utc),
        "exp": expire,
    }

    return jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


# ============================================================
# SCHEMAS
# ============================================================

class RegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=72)
    privacy_notice_version: Literal["2026-12-06-v1"]

    @field_validator("name")
    @classmethod
    def trim_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Enter your name")
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address")
        return value

    @field_validator("password")
    @classmethod
    def validate_bcrypt_length(cls, value):
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be no longer than 72 bytes")
        return value


class UserResponse(BaseModel):
    id: int
    name: str
    email: str
    monthly_income: float = 0
    email_verified: bool = False
    can_manage_privacy: bool = False
    mfa_enabled: bool = False

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# ROUTER
# ============================================================

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


@router.get("/csrf")
def csrf_bootstrap(request: Request, response: Response):
    """Return a short-lived token signed for this pre-auth or authenticated session."""
    return issue_csrf_token(request, response)


# ============================================================
# REGISTER
# ============================================================

@router.post("/register", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(limit_registration_attempts)])
def register(
    data: RegisterRequest,
    db: Session = Depends(get_db),
):
    limit_registration_account(data.email)
    # Check for existing user via SECURITY DEFINER function (prevents enumeration via function behavior) - PostgreSQL only
    if db.bind and db.bind.dialect.name == "postgresql":
        result = db.execute(
            text("SELECT * FROM auth_find_user_by_email(CAST(:email AS text))"),
            {"email": data.email}
        ).mappings().first()
    else:
        # Fallback for SQLite tests
        user_obj = db.query(User).filter(User.email == data.email).first()
        if user_obj:
            result = {
                "id": user_obj.id,
                "email": user_obj.email,
                "password_hash": user_obj.password_hash,
                "mfa_enabled": user_obj.mfa_enabled,
                "token_version": user_obj.token_version,
                "email_verified": user_obj.email_verified,
                "is_privacy_admin": user_obj.is_privacy_admin,
                "name": user_obj.name,
                "monthly_income": user_obj.monthly_income,
            }
        else:
            result = None

    # Keep this response indistinguishable from the successful registration
    # path so callers cannot use signup as an account-enumeration endpoint.
    generic_response = {"message": "If registration can proceed, continue to sign in."}
    if result:
        return generic_response

    # Use atomic SECURITY DEFINER function for registration - PostgreSQL only
    password_hash = hash_password(data.password)
    if db.bind and db.bind.dialect.name == "postgresql":
        user_id = db.execute(
            text("SELECT auth_register_user(:name, :email, :hash, :version)"),
            {"name": data.name, "email": data.email, "hash": password_hash, "version": data.privacy_notice_version}
        ).scalar()
    else:
        # Fallback for SQLite tests - original registration logic
        new_user = User(
            name=data.name,
            email=data.email,
            password_hash=password_hash,
        )
        default_categories = [
            ("Food", "expense", "Utensils", "Food, groceries, and meals"),
            ("Travel", "expense", "Car", "Getting around or travelling"),
            ("Shopping", "expense", "ShoppingBag", "Things you buy"),
            ("Home", "expense", "House", "Rent and home costs"),
            ("Bills", "expense", "Lightbulb", "Electricity, phone, internet, and other bills"),
            ("Health", "expense", "Pill", "Medicine and health care"),
            ("Entertainment", "expense", "Gamepad2", "Games, films, and fun activities"),
            ("Education", "expense", "BookOpen", "Classes, books, and learning"),
            ("Personal Care", "expense", "SprayCan", "Haircuts and personal care"),
            ("Other Expenses", "expense", "Package", "Spending that fits no other group"),
            ("Salary", "income", "Banknote", "Pay from a job"),
            ("Business Income", "income", "BriefcaseBusiness", "Money earned from a business"),
            ("Freelance Income", "income", "Laptop", "Money earned from freelance work"),
            ("Investments", "income", "ChartNoAxesCombined", "Money earned from investments"),
            ("Gifts", "income", "Gift", "Money received as a gift"),
            ("Other Income", "income", "HandCoins", "Money received from another source"),
        ]
        db.add(new_user)
        db.flush()
        db.add(ConsentEvent(
            user_id=new_user.id,
            purpose="service_notice",
            action="notice_acknowledged",
            consent_version="not_applicable",
            notice_version=data.privacy_notice_version,
        ))
        for name, kind, icon_key, description in default_categories:
            db.execute(text("""INSERT INTO categories(user_id,name,kind,icon_key,description,is_default,is_active)
                VALUES(:uid,:name,:kind,:icon,:description,TRUE,TRUE)"""), {
                "uid": new_user.id, "name": name, "kind": kind,
                "icon": icon_key, "description": description,
            })
        user_id = new_user.id

    if user_id == 0:
        return generic_response

    # Email verification is issued only when encrypted outbox delivery is
    # configured. Existing users are not silently marked as verified and
    # verification is not required to keep legacy sign-in working.
    # Use SECURITY DEFINER function for PostgreSQL, fallback for SQLite (tests)
    if db.bind and db.bind.dialect.name == "postgresql":
        raw_token = db.execute(
            text("SELECT auth_issue_token(:uid, :purpose, :expires)"),
            {"uid": user_id, "purpose": "email_verification", "expires": datetime.now(timezone.utc) + timedelta(hours=24)}
        ).scalar()
    else:
        # Fallback for SQLite tests - use the original _issue logic
        from .account_recovery import VERIFY_TTL, _issue
        new_user = db.query(User).filter(User.id == user_id).first()
        if new_user:
            raw_token = _issue(db, new_user, "email_verification", VERIFY_TTL)
        else:
            raw_token = None

    # Commit the user creation before email verification
    db.commit()

    if raw_token:
        # Queue email with the raw token
        base = os.getenv("FRONTEND_PUBLIC_URL", "").strip().rstrip("/")
        subject, body, html_body = render_email_template("email_verification", action_url=f"{base}/#verify_token={raw_token}")
        queue_email(
            db, event_type="email_verification", recipient=data.email,
            subject=subject, body=body, html_body=html_body,
            idempotency_key=f"email_verification:{user_id}:{secrets.token_hex(8)}",
        )
        db.commit()

    return generic_response


# ============================================================
# LOGIN
# ============================================================

@router.post("/login", dependencies=[Depends(limit_login_attempts)])
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
    response: Response = None,
    request: Request = None,
):
    normalized_email = form_data.username.strip().lower()
    limit_login_account(normalized_email)
    ip_addr = request_ip(request) if request is not None else None

    # Use SECURITY DEFINER function for PostgreSQL, fallback for SQLite (tests)
    if db.bind and db.bind.dialect.name == "postgresql":
        user_data = db.execute(
            text("SELECT * FROM auth_find_user_by_email(CAST(:email AS text))"),
            {"email": normalized_email}
        ).mappings().first()
    else:
        # Fallback for SQLite tests - return the session-tracked object
        user_obj = db.query(User).filter(User.email == normalized_email).first()
        if not user_obj:
            log_security_event("auth.login.failed", outcome="failure", ip_address=ip_addr)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        # Verify password
        if not verify_password(form_data.password, user_obj.password_hash):
            log_security_event("auth.login.failed", outcome="failure", user_id=user_obj.id, ip_address=ip_addr, db=db)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        user = user_obj

        if user.mfa_enabled:
            from .mfa import verify_user_mfa_factor
            mfa_code = request.headers.get("X-MFA-Code", "").strip() if request is not None else ""
            if not mfa_code or not verify_user_mfa_factor(db, user, mfa_code):
                log_security_event("auth.login.mfa_required_or_failed", outcome="failure", user_id=user.id, ip_address=ip_addr, db=db)
                db.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Multi-factor authentication code required",
                    headers={"X-MFA-Required": "true"},
                )

        token = create_access_token(user.id, user.token_version)
        log_security_event("auth.login.success", user_id=user.id, ip_address=ip_addr, db=db)
        db.commit()

        if response is not None:
            set_session_cookie(response, token)
            response.delete_cookie(PREAUTH_COOKIE_NAME, path="/", secure=COOKIE_SECURE, httponly=True, samesite=COOKIE_SAMESITE)

        # Browser clients (with credentials + Origin) receive JWT only in HttpOnly cookie.
        # Legacy non-browser clients (ALLOW_LEGACY_BEARER_AUTH) still receive access_token in JSON.
        from .main import ALLOWED_ORIGINS

        is_browser_client = (
            request is not None
            and request.headers.get("Origin") in ALLOWED_ORIGINS
        )

        response_body = {
            "user": {
                "id": user.id,
                "name": user.name,
                "email": user.email,
                "email_verified": user.email_verified,
                "can_manage_privacy": user.is_privacy_admin,
                "mfa_enabled": bool(user.mfa_enabled),
            },
        }

        # Only include access_token for legacy bearer clients (not browser sessions)
        if not is_browser_client or ALLOW_LEGACY_BEARER_AUTH:
            response_body["access_token"] = token
            response_body["token_type"] = "bearer"

        return response_body

    if not user_data:
        log_security_event("auth.login.failed", outcome="failure", ip_address=ip_addr)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # Verify password against hash
    if not verify_password(
        form_data.password,
        user_data["password_hash"],
    ):
        log_security_event("auth.login.failed", outcome="failure", user_id=user_data["id"], ip_address=ip_addr, db=db)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # Create a user-like object for the rest of the login logic
    user = User(
        id=user_data["id"],
        name=user_data["name"],
        email=user_data["email"],
        password_hash=user_data["password_hash"],
        mfa_enabled=user_data["mfa_enabled"],
        token_version=user_data["token_version"],
        email_verified=user_data["email_verified"],
        is_privacy_admin=user_data["is_privacy_admin"],
        monthly_income=user_data["monthly_income"],
        mfa_secret_encrypted=(
            db.execute(
                text("SELECT auth_get_mfa_secret_for_login(:uid)"),
                {"uid": user_data["id"]},
            ).scalar_one_or_none()
            if user_data["mfa_enabled"] else None
        ),
    )

    if user.mfa_enabled:
        from .mfa import verify_user_mfa_factor
        mfa_code = request.headers.get("X-MFA-Code", "").strip() if request is not None else ""
        if not mfa_code or not verify_user_mfa_factor(db, user, mfa_code):
            log_security_event("auth.login.mfa_required_or_failed", outcome="failure", user_id=user.id, ip_address=ip_addr, db=db)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Multi-factor authentication code required",
                headers={"X-MFA-Required": "true"},
            )

    token = create_access_token(user.id, user.token_version or 0)
    log_security_event("auth.login.success", user_id=user.id, ip_address=ip_addr, db=db)
    db.commit()

    if response is not None:
        set_session_cookie(response, token)
        response.delete_cookie(PREAUTH_COOKIE_NAME, path="/", secure=COOKIE_SECURE, httponly=True, samesite=COOKIE_SAMESITE)

    # Browser clients (with credentials + Origin) receive JWT only in HttpOnly cookie.
    # Legacy non-browser clients (ALLOW_LEGACY_BEARER_AUTH) still receive access_token in JSON.
    from .main import ALLOWED_ORIGINS

    is_browser_client = (
        request is not None
        and request.headers.get("Origin") in ALLOWED_ORIGINS
    )

    response_body = {
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "email_verified": user.email_verified,
            "can_manage_privacy": user.is_privacy_admin,
            "mfa_enabled": bool(user.mfa_enabled),
        },
    }

    # Only include access_token for legacy bearer clients (not browser sessions)
    if not is_browser_client or ALLOW_LEGACY_BEARER_AUTH:
        response_body["access_token"] = token
        response_body["token_type"] = "bearer"

    return response_body


# ============================================================
# CURRENT USER
# ============================================================

def get_current_user(
    request: Request = None,
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={
            "WWW-Authenticate": "Bearer"
        },
    )

    # Keep Bearer support during migration for existing non-browser clients.
    # New browser sessions use an HttpOnly cookie and never receive its JWT in JSON.
    if not ALLOW_LEGACY_BEARER_AUTH:
        token = None
    token = token or (request.cookies.get(SESSION_COOKIE_NAME) if request is not None else None)
    if not token:
        raise credentials_exception

    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            audience="smartspend-app",
            issuer="smartspend-api",
            options={"require": ["exp", "sub", "ver"]},
        )

        user_id = payload.get("sub")

        if user_id is None:
            raise credentials_exception

        user_id = int(user_id)
        token_version = payload.get("ver")
        if not isinstance(token_version, int):
            raise credentials_exception

    except (InvalidTokenError, ValueError):
        raise credentials_exception

    # Use SECURITY DEFINER function for PostgreSQL, fallback for SQLite (tests)
    if db.bind and db.bind.dialect.name == "postgresql":
        user_data = db.execute(
            text("SELECT * FROM auth_find_user_by_id(:uid)"),
            {"uid": user_id}
        ).mappings().first()

        if user_data is None or user_data["token_version"] != token_version:
            raise credentials_exception

        if db.bind and db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT set_config('app.current_user_id', :uid, true)"), {"uid": str(user_id)})

        # auth_find_user_by_id intentionally omits MFA material. Once the
        # verified identity is bound to transaction-local RLS context, read
        # only this user's encrypted enrollment secret through the ordinary
        # row policy so confirmation and disable flows can operate correctly.
        mfa_secret = db.execute(
            text("SELECT mfa_secret_encrypted FROM users WHERE id=:uid"),
            {"uid": user_id},
        ).scalar_one_or_none()

        # Return a User object with minimal data from the SECURITY DEFINER function
        return User(
            id=user_data["id"],
            name=user_data["name"],
            email=user_data["email"],
            password_hash="",  # Not returned by auth_find_user_by_id
            mfa_enabled=user_data["mfa_enabled"],
            token_version=user_data["token_version"],
            email_verified=user_data["email_verified"],
            is_privacy_admin=user_data["is_privacy_admin"],
            monthly_income=user_data["monthly_income"],
            mfa_secret_encrypted=mfa_secret,
        )
    else:
        # Fallback for SQLite tests - return the session-tracked object
        user_obj = db.query(User).filter(User.id == user_id).first()
        if user_obj is None or user_obj.token_version != token_version:
            raise credentials_exception
        return user_obj


def get_optional_current_user(
    request: Request = None,
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME) if request is not None else None
    if not token and not cookie_token:
        return None
    try:
        return get_current_user(request=request, token=token, db=db)
    except HTTPException:
        return None


@router.get(
    "/me",
    response_model=UserResponse,
)
def get_me(
    current_user: User = Depends(get_current_user),
):
    return current_user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
    response: Response = None,
):
    if current_user is not None:
        current_user.token_version = (current_user.token_version or 0) + 1
        db.commit()
    if response is not None:
        clear_auth_cookies(response)
        response.status_code = status.HTTP_204_NO_CONTENT
        return response
    return Response(status_code=status.HTTP_204_NO_CONTENT)
