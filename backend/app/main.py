
"""Main SmartSpend API application module."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .database import engine
from . import auth
from .account_recovery import router as account_recovery_router
from .audit import log_security_event
from .category_api import router as category_router
from .finance_api import router as finance_router
from .mfa import router as mfa_router
from .notifications import notification_storage_ready
from .monitoring import get_comprehensive_health
from .secrets_validation import validate_production_secrets
from .tax_api import router as tax_router
from .privacy_api import router as privacy_router
from .ai_api import router as ai_router
from .rate_limiting import rate_limiter, request_ip


APP_ENV = os.getenv("APP_ENV", "development").strip().lower()

if APP_ENV not in {"development", "test", "staging", "production"}:
    raise RuntimeError(
        "APP_ENV must be development, test, staging, or production"
    )

SECURE_ENVIRONMENTS = {"staging", "production", "test"}


def parse_frontend_origins(raw_origins: str, app_env: str) -> list[str]:
    raw_origins = raw_origins.strip()

    if not raw_origins:
        raise RuntimeError(
            "FRONTEND_ORIGINS must be explicitly configured. "
            "Empty or missing configuration is not allowed."
        )

    origins = []

    for candidate in raw_origins.split(","):
        origin = candidate.strip()

        if not origin or "*" in origin or origin.endswith("/"):
            raise RuntimeError(
                "FRONTEND_ORIGINS must contain exact origins "
                "without wildcards or trailing slashes"
            )

        parsed = urlsplit(origin)

        try:
            port = parsed.port
        except ValueError as exc:
            raise RuntimeError(
                "FRONTEND_ORIGINS contains an invalid port"
            ) from exc

        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise RuntimeError(
                "FRONTEND_ORIGINS must contain only exact "
                "scheme/host/port origins"
            )

        if app_env in SECURE_ENVIRONMENTS - {"test"} and parsed.scheme != "https":
            raise RuntimeError(
                "Staging/production FRONTEND_ORIGINS must use HTTPS"
            )

        if port == (443 if parsed.scheme == "https" else 80):
            raise RuntimeError(
                "Omit default ports from FRONTEND_ORIGINS"
            )

        hostname = parsed.hostname.lower()

        if ":" in hostname:
            hostname = f"[{hostname}]"

        canonical = (
            f"{parsed.scheme}://{hostname}"
            + (f":{port}" if port else "")
        )

        if origin != canonical:
            raise RuntimeError(
                "FRONTEND_ORIGINS must use canonical lowercase host origins"
            )

        origins.append(origin)

    if len(origins) != len(set(origins)):
        raise RuntimeError(
            "FRONTEND_ORIGINS must not contain duplicate origins"
        )

    return origins


ALLOWED_ORIGINS = parse_frontend_origins(
    os.getenv("FRONTEND_ORIGINS", ""),
    APP_ENV,
)


if APP_ENV in SECURE_ENVIRONMENTS - {"test"}:
    if engine.url.get_backend_name() != "postgresql":
        raise RuntimeError(
            "Production DATABASE_URL must use PostgreSQL"
        )

    if engine.url.query.get("sslmode") not in {
        "require",
        "verify-ca",
        "verify-full",
    }:
        raise RuntimeError(
            "Production DATABASE_URL must require PostgreSQL TLS "
            "with sslmode=require or stronger"
        )


# ============================================================
# APPLICATION LIFESPAN
# ============================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    if APP_ENV in SECURE_ENVIRONMENTS:
        validate_production_secrets(APP_ENV)
        rate_limiter.verify_available()

    yield


app = FastAPI(
    title="SmartSpend API",
    description="SmartSpend Personal Finance API",
    version="2.0.0",
    lifespan=lifespan,
)


# ============================================================
# AUTHENTICATION ROUTER
# ============================================================

app.include_router(auth.router)
app.include_router(account_recovery_router)
app.include_router(mfa_router)
app.include_router(category_router)
app.include_router(finance_router)
app.include_router(tax_router)
app.include_router(privacy_router)
app.include_router(ai_router)


# ============================================================
# CORS
# ============================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        auth.CSRF_HEADER_NAME,
        "X-MFA-Code",
    ],
)


# ============================================================
# SECURITY HEADERS AND CSRF
# ============================================================

@app.middleware("http")
async def add_security_headers(request, call_next):
    unsafe_method = request.method.upper() in {
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
    }

    session_cookie = request.cookies.get(auth.SESSION_COOKIE_NAME)

    auth_entrypoint = request.url.path in {
        "/auth/login",
        "/auth/register",
        "/auth/password-reset/request",
        "/auth/password-reset/confirm",
        "/auth/email-verification/confirm",
        "/auth/email-change/confirm",
    }

    if unsafe_method and (session_cookie or auth_entrypoint):
        origin = request.headers.get("Origin")

        if origin not in ALLOWED_ORIGINS:
            log_security_event(
                "authz.untrusted_origin",
                outcome="denied",
                ip_address=request_ip(request),
                resource=request.url.path,
            )

            return JSONResponse(
                status_code=403,
                content={"detail": "Untrusted request origin"},
            )

        header_token = request.headers.get(auth.CSRF_HEADER_NAME, "")

        if not header_token or not auth.validate_csrf_token(
            request, header_token
        ):
            log_security_event(
                "authz.csrf_failed",
                outcome="denied",
                ip_address=request_ip(request),
                resource=request.url.path,
            )

            response = JSONResponse(
                status_code=403,
                content={"detail": "CSRF validation failed"},
            )

            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"

            if origin in ALLOWED_ORIGINS:
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Access-Control-Allow-Credentials"] = "true"
                response.headers["Vary"] = "Origin"

            if APP_ENV in SECURE_ENVIRONMENTS:
                response.headers["Strict-Transport-Security"] = (
                    "max-age=31536000; includeSubDomains"
                )

            return response

    response = await call_next(request)

    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault(
        "Referrer-Policy",
        "strict-origin-when-cross-origin",
    )
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=()",
    )

    if request.url.path.startswith(
        (
            "/auth",
            "/privacy",
            "/transactions",
            "/categories",
            "/budgets",
            "/savings-goal",
            "/api/tax",
            "/ai",
        )
    ):
        response.headers.setdefault("Cache-Control", "no-store")

    if APP_ENV in SECURE_ENVIRONMENTS:
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )

    return response


# ============================================================
# ROOT AND HEALTH ENDPOINTS
# ============================================================

@app.get("/")
def home():
    return {
        "message": "SmartSpend API is running",
        "status": "success",
        "version": "2.0.0",
    }


@app.get("/health")
def health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": "connected",
        }

    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "unavailable",
                "database": "unavailable",
            },
        ) from exc


@app.get("/health/live")
def health_live():
    return {"status": "alive"}


@app.get("/health/ready")
def health_ready():
    """Readiness check — validates all required dependencies for serving requests."""
    health = get_comprehensive_health()

    if health["status"] != "ready":
        # Sanitize error details to prevent leaking connection strings/hostnames
        sanitized_checks = {
            name: check["status"] for name, check in health["checks"].items()
        }
        raise HTTPException(
            status_code=503,
            detail={"status": "not_ready", "checks": sanitized_checks},
        )

    # Return simplified ready response (backward compatible with existing tests)
    simplified_checks = {
        name: check["status"] for name, check in health["checks"].items()
    }
    return {
        "status": "ready",
        **simplified_checks,
    }


@app.get("/health/detail")
def health_detail():
    """Detailed health check with timing — for monitoring/debugging."""
    if APP_ENV == "production":
        raise HTTPException(status_code=404)
    health = get_comprehensive_health()
    return health


# ============================================================
# API STATUS
# ============================================================

@app.get("/api")
def api_status():
    return {
        "message": "SmartSpend API",
        "version": "2.0.0",
        "endpoints": {
            "authentication": "/auth",
            "transactions": "/transactions",
            "categories": "/categories",
            "budgets": "/budgets",
            "savings_goal": "/savings-goal",
            "tax": "/tax",
            "ai": "/ai",
        },
    }


# ============================================================
# DEVELOPMENT-ONLY TEST ENDPOINT
# ============================================================

if APP_ENV in {"development", "test"}:

    @app.get("/test")
    def test():
        return {
            "message": "SmartSpend backend is working correctly"
        }
