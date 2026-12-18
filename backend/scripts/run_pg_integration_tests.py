#!/usr/bin/env python3
"""Run PostgreSQL integration tests against local Docker PostgreSQL 14.

This script sets up the environment and runs the PostgreSQL-specific tests
that are skipped in the normal CI environment (which uses SQLite).

Usage:
    python scripts/run_pg_integration_tests.py

Prerequisites:
- Docker running with postgres-smartspend container on localhost:5432
- Database: smartspend_test
- User: smartspend_test
- Password: temporary_test_password

The script will:
1. Verify PostgreSQL connection
2. Run migrations against the test database
3. Execute the PostgreSQL-specific monitoring tests
"""

from __future__ import annotations

import os
import subprocess
import sys
import time


def main() -> int:
    # Local PostgreSQL 14 connection details (from Docker container)
    pg_host = os.getenv("PG_HOST", "127.0.0.1")
    pg_port = os.getenv("PG_PORT", "5432")
    pg_db = os.getenv("PG_DATABASE", "smartspend_test")
    pg_user = os.getenv("PG_USER", "smartspend_test")
    pg_password = os.getenv("PG_PASSWORD", "temporary_test_password")

    database_url = f"postgresql+psycopg2://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{pg_db}"

    print(f"Connecting to PostgreSQL at {pg_host}:{pg_port}/{pg_db}")
    print(f"Database URL: postgresql+psycopg2://{pg_user}:***@{pg_host}:{pg_port}/{pg_db}")

    # Set required environment variables
    env = os.environ.copy()
    env.update({
        "DATABASE_URL": database_url,
        "APP_ENV": "test",
        "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-characters-long",
        "OUTBOX_ENCRYPTION_KEY": "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg=",
        "MFA_ENCRYPTION_KEY": "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg=",
        "FRONTEND_PUBLIC_URL": "https://app-staging.smartspend.ai",
        "BACKUP_ENCRYPTION_KEY": "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg=",
        "ALERT_EMAIL": "alerts@test.example.com",
        "PRIVACY_CONTACT_EMAIL": "privacy@test.example.com",
        "EMAIL_PROVIDER": "smtp",
        "EMAIL_API_KEY": "test-key",
        "EMAIL_SENDER": "test@example.com",
        "REDIS_URL": "",  # Empty = not configured, will test in-memory fallback
    })

    # Step 1: Verify PostgreSQL connection
    print("\n=== Step 1: Verifying PostgreSQL connection ===")
    try:
        import psycopg2
        conn = psycopg2.connect(
            host=pg_host,
            port=int(pg_port),
            user=pg_user,
            password=pg_password,
            dbname=pg_db,
            connect_timeout=10,
        )
        with conn.cursor() as cur:
            cur.execute("SELECT version();")
            version = cur.fetchone()[0]
            print(f"[OK] Connected to: {version}")
        conn.close()
    except Exception as e:
        print(f"[FAIL] Failed to connect to PostgreSQL: {e}")
        print("Make sure the Docker container 'postgres-smartspend' is running on port 5432")
        return 1

    # Step 2: Run migrations
    print("\n=== Step 2: Running database migrations ===")
    try:
        # First check migration status
        result = subprocess.run([
            sys.executable, "-m", "scripts.migrate"
        ], cwd="backend", env=env, capture_output=True, text=True, timeout=60)
        print(result.stdout)
        if result.stderr:
            print(result.stderr, file=sys.stderr)

        # Apply pending migrations
        print("Applying pending migrations...")
        result = subprocess.run([
            sys.executable, "-m", "scripts.migrate", "--execute", "--target", "staging"
        ], cwd="backend", env=env, capture_output=True, text=True, timeout=120)
        print(result.stdout)
        if result.stderr:
            print(result.stderr, file=sys.stderr)
        if result.returncode != 0:
            print("Note: Migration may have already been applied or no pending migrations")
    except subprocess.TimeoutExpired:
        print("[FAIL] Migration timed out")
        return 1
    except Exception as e:
        print(f"[FAIL] Migration failed: {e}")
        return 1

    # Step 3: Run PostgreSQL-specific tests
    print("\n=== Step 3: Running PostgreSQL monitoring tests ===")
    test_classes = [
        "tests.test_monitoring.MonitoringTests.test_concurrent_alert_dispatch_postgres",
        "tests.test_monitoring.MonitoringTests.test_recovery_notification_dispatch_postgres",
    ]

    test_path = " ".join(test_classes)
    cmd = [
        sys.executable, "-m", "pytest",
        test_path,
        "-v", "--tb=short"
    ]

    try:
        result = subprocess.run(cmd, cwd="backend", env=env, timeout=120)
        return result.returncode
    except subprocess.TimeoutExpired:
        print("[FAIL] Tests timed out")
        return 1
    except Exception as e:
        print(f"[FAIL] Test execution failed: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())