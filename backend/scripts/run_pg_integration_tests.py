#!/usr/bin/env python3
"""Run PostgreSQL integration tests with explicit opt-in and a dedicated database.

No default database URL is ever supplied.  Two authorized modes:

  * GitHub Actions ephemeral PostgreSQL service: GITHUB_ACTIONS=true,
    SMARTSPEND_PG_INTEGRATION=1, ADMIN_DATABASE_URL and RLS_TEST_DATABASE_URL.
  * Local dedicated isolated instance: SMARTSPEND_PG_INTEGRATION=1,
    SMARTSPEND_PG_INTEGRATION_DATABASE_URL and
    SMARTSPEND_PG_INTEGRATION_RLS_DATABASE_URL pointing to a non-default port
    and a smartspend_pg_it_* / smartspend_isolated_* database.

Refuses shared local container ports, shared application database names, and
any production or staging target outside the ephemeral CI service.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

try:
    from scripts.db_safety import DatabaseSafetyError, get_validated_integration_urls
except ModuleNotFoundError:  # python scripts/run_pg_integration_tests.py
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from db_safety import DatabaseSafetyError, get_validated_integration_urls


def main() -> int:
    try:
        admin_url, rls_url = get_validated_integration_urls(require_rls_role=True)
    except DatabaseSafetyError as exc:
        print(f"[FAIL] Database safety guard: {exc}", file=sys.stderr)
        return 2
    assert rls_url is not None

    print("=== Step 1: Verifying PostgreSQL connection (credentials withheld) ===")
    try:
        engine = create_engine(admin_url, pool_pre_ping=True, connect_args={"connect_timeout": 10})
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version()")).scalar()
            db_name = conn.execute(text("SELECT current_database()")).scalar()
            print(f"[OK] Connected to PostgreSQL database '{db_name}': {version}")
        engine.dispose()
    except Exception as exc:
        print(f"[FAIL] Failed to connect to the validated PostgreSQL instance: {exc}", file=sys.stderr)
        return 1

    print("\n=== Step 2: Running PostgreSQL integration tests ===")
    env = os.environ.copy()
    env.update({
        "ADMIN_DATABASE_URL": admin_url,
        "RLS_TEST_DATABASE_URL": rls_url,
        "SMARTSPEND_PG_INTEGRATION": "1",
    })

    test_classes = [
        "tests/test_postgresql_migrations.py",
        "tests/test_rls_integration.py",
        "tests/test_monitoring.py::MonitoringTests::test_concurrent_alert_dispatch_postgres",
        "tests/test_monitoring.py::MonitoringTests::test_recovery_notification_dispatch_postgres",
        "tests/test_monitoring.py::MonitoringTests::test_redis_unavailable_fallback_to_postgres",
        "tests/test_monitoring.py::MonitoringTests::test_postgres_unavailable_fallback_to_inmemory",
    ]

    cmd = [sys.executable, "-m", "pytest", *test_classes, "-v", "--tb=short"]
    try:
        result = subprocess.run(cmd, env=env, timeout=300, cwd=".")
        return result.returncode
    except subprocess.TimeoutExpired:
        print("[FAIL] Tests timed out", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"[FAIL] Test execution failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
