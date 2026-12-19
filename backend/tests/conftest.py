"""Pytest configuration for setting test environment before module imports.

IMPORTANT: This file MUST run before any test modules import backend.app.
The database engine is created at module import time, so environment variables
must be set BEFORE importing backend.app.database or backend.app.main.
"""

from __future__ import annotations

import os

# Set test environment variables BEFORE any project modules are imported.
# This ensures the SQLAlchemy engine is created with the test DATABASE_URL.
# Only set DATABASE_URL to SQLite if it is not already a PostgreSQL URL,
# so that PostgreSQL integration tests can run with a real database.
if "DATABASE_URL" not in os.environ or not os.environ["DATABASE_URL"].startswith("postgresql"):
    os.environ.setdefault("DATABASE_URL", "sqlite:///./test_security_suite.db")

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars-long")
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""

# Ensure no production values persist, but respect an already-set PostgreSQL DATABASE_URL
for key in ["APP_ENV", "DATABASE_URL", "JWT_SECRET_KEY"]:
    if key in os.environ:
        override = {
            "APP_ENV": "test",
            "DATABASE_URL": "sqlite:///./test_security_suite.db",
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-chars-long",
        }[key]
        # Only override DATABASE_URL if it's not already a PostgreSQL URL
        if key == "DATABASE_URL" and os.environ.get("DATABASE_URL", "").startswith("postgresql"):
            continue
        os.environ[key] = override