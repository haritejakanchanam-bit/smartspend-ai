"""Pytest configuration for setting test environment before module imports.

IMPORTANT: This file MUST run before any test modules import backend.app.
The database engine is created at module import time, so environment variables
must be set BEFORE importing backend.app.database or backend.app.main.

SAFETY: ordinary pytest runs are pinned to SQLite. A PostgreSQL connection is
permitted ONLY with explicit opt-in (SMARTSPEND_PG_INTEGRATION=1) plus a
validated dedicated database, or inside the ephemeral GitHub Actions service.
An inherited DATABASE_URL or backend/.env value can never redirect ordinary
pytest onto a persistent/shared PostgreSQL database.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Make backend/scripts importable for shared database safety guards.
_SCRIPTS_DIR = str(Path(__file__).resolve().parents[1] / "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from db_safety import (  # noqa: E402
    DatabaseSafetyError,
    integration_opt_in_enabled,
    is_ci_service,
    resolve_integration_targets,
)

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
os.environ["APP_ENV"] = "test"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# app.main fails fast at import when FRONTEND_ORIGINS is unset; a clean
# checkout has no backend/.env, so provide the same local test defaults
# already used for APP_ENV/JWT above. Tests that verify missing-origin
# rejection manipulate this variable explicitly and reload the module.
os.environ.setdefault("FRONTEND_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
os.environ.setdefault("FRONTEND_PUBLIC_URL", "http://localhost:5173")

_pg_allowed = False
if integration_opt_in_enabled():
    # Fail fast if an opted-in run points at an unsafe database.
    resolve_integration_targets()
    _pg_allowed = True
elif is_ci_service() and os.getenv("SMARTSPEND_CI_PG_TESTS", "").strip() == "1":
    # Only the ephemeral GitHub Actions PostgreSQL service, explicitly enabled by CI.
    resolve_integration_targets()
    _pg_allowed = True

if _pg_allowed:
    os.environ["SMARTSPEND_ORDINARY_PYTEST"] = "0"
else:
    os.environ["SMARTSPEND_ORDINARY_PYTEST"] = "1"
    # Only override DATABASE_URL if it's not already a PostgreSQL URL
    if not os.environ.get("DATABASE_URL", "").startswith("postgresql"):
        os.environ["DATABASE_URL"] = "sqlite:///./test_security_suite.db"