"""Pytest configuration for setting test environment before module imports.

IMPORTANT: This file MUST run before any test modules import backend.app.
The database engine is created at module import time, so environment variables
must be set BEFORE importing backend.app.database or backend.app.main.
"""

from __future__ import annotations

import os

# Set test environment variables BEFORE any project modules are imported.
# This ensures the SQLAlchemy engine is created with the test DATABASE_URL.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_security_suite.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars-long")
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""

# Ensure no production values persist
for key in ["APP_ENV", "DATABASE_URL", "JWT_SECRET_KEY"]:
    if key in os.environ:
        os.environ[key] = {
            "APP_ENV": "test",
            "DATABASE_URL": "sqlite:///./test_security_suite.db",
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-chars-long",
        }[key]