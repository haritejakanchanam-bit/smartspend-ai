"""Verify staging/production environment separation and security configuration."""

from __future__ import annotations

import os
import sys
from urllib.parse import urlsplit


def validate_environment_separation(
    *,
    app_env: str,
    database_url: str,
    redis_url: str,
    frontend_origins: str,
    frontend_public_url: str,
    allow_legacy_bearer: str,
    prod_database_url: str = "",
    prod_redis_url: str = "",
    prod_jwt_secret: str = "",
    staging_jwt_secret: str = "",
) -> list[str]:
    errors: list[str] = []
    env = app_env.strip().lower()
    if env not in {"staging", "production"}:
        return errors

    if allow_legacy_bearer.strip().lower() != "false":
        errors.append(f"{env}: ALLOW_LEGACY_BEARER_AUTH must be false")

    if not database_url.strip():
        errors.append(f"{env}: DATABASE_URL is missing")
    elif "localhost" in database_url or "127.0.0.1" in database_url:
        errors.append(f"{env}: DATABASE_URL must not point to localhost")

    if not redis_url.strip():
        errors.append(f"{env}: REDIS_URL is missing")
    elif "localhost" in redis_url or "127.0.0.1" in redis_url:
        errors.append(f"{env}: REDIS_URL must not point to localhost")

    for url_label, raw in (("FRONTEND_PUBLIC_URL", frontend_public_url),):
        parsed = urlsplit(raw.strip())
        if parsed.scheme != "https" or not parsed.hostname:
            errors.append(f"{env}: {url_label} must be an HTTPS URL")

    if env == "staging":
        for origin in frontend_origins.split(","):
            if "app.smartspend.ai" in origin and "staging" not in origin:
                errors.append("staging: FRONTEND_ORIGINS must not point to production app.smartspend.ai")
        if prod_database_url and database_url.strip() == prod_database_url.strip():
            errors.append("staging: DATABASE_URL matches production DATABASE_URL")
        if prod_redis_url and redis_url.strip() == prod_redis_url.strip():
            errors.append("staging: REDIS_URL matches production REDIS_URL")
        if prod_jwt_secret and staging_jwt_secret and prod_jwt_secret == staging_jwt_secret:
            errors.append("staging: JWT_SECRET_KEY matches production JWT_SECRET_KEY")

    return errors


def main() -> int:
    errors = validate_environment_separation(
        app_env=os.getenv("APP_ENV", "development"),
        database_url=os.getenv("DATABASE_URL", ""),
        redis_url=os.getenv("REDIS_URL", ""),
        frontend_origins=os.getenv("FRONTEND_ORIGINS", ""),
        frontend_public_url=os.getenv("FRONTEND_PUBLIC_URL", ""),
        allow_legacy_bearer=os.getenv("ALLOW_LEGACY_BEARER_AUTH", "false"),
        prod_database_url=os.getenv("PROD_DATABASE_URL", ""),
        prod_redis_url=os.getenv("PROD_REDIS_URL", ""),
        prod_jwt_secret=os.getenv("PROD_JWT_SECRET_KEY", ""),
        staging_jwt_secret=os.getenv("JWT_SECRET_KEY", ""),
    )
    if errors:
        for err in errors:
            print(f"CONFIG_ERROR: {err}", file=sys.stderr)
        return 1
    print("Configuration separation check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
