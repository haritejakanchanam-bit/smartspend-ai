#!/usr/bin/env python3
"""
CI-only database initialization for GitHub Actions PostgreSQL service.

This script initializes the ephemeral CI PostgreSQL database (localhost:5432)
by creating the legacy prerequisite schema and running the full migration chain
(001-011). It NEVER connects to hosted databases and includes explicit
environment verification.

SAFETY:
- Only runs when CI=true and DATABASE_URL points to localhost:5432
- Rejects all non-localhost, non-CI database URLs
- Does not weaken production/staging migration guards
- Replays actual migration chain to prove schema matches expected result
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.engine import make_url

# Load .env from backend directory (CI workflow creates it there)
# Use override=False to preserve existing environment variables
load_dotenv(override=False)

# ─── Constants ──────────────────────────────────────────────────────
REQUIRED_CI_HOST = {"localhost", "127.0.0.1", "::1"}
REQUIRED_CI_PORT = 5432
REQUIRED_CI_DATABASE = "smartspend_test"
REQUIRED_CI_USER = "smartspend_test"

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION_PATTERN = re.compile(r"^(\d{3})_(?!.*_down\.sql$).+\.sql$")

# Legacy schema prerequisites for migrations 001-010
# Reconstructed from FK references and data migration logic in migration files
LEGACY_SCHEMA_SQL = """
-- Legacy schema prerequisites for migrations 001-010
-- Reconstructed from FK references and data migration logic in migration files

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    monthly_income DOUBLE PRECISION NOT NULL DEFAULT 0,
    token_version INTEGER NOT NULL DEFAULT 0,
    email_verified BOOLEAN NOT NULL DEFAULT FALSE,
    is_privacy_admin BOOLEAN NOT NULL DEFAULT FALSE,
    mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    mfa_secret_encrypted TEXT,
    pending_email VARCHAR(254)
);

CREATE TABLE IF NOT EXISTS expenses (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    amount NUMERIC(14, 2) NOT NULL,
    category VARCHAR(255) NOT NULL DEFAULT '',
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Legacy savings_goals referenced by migration 006
CREATE TABLE IF NOT EXISTS savings_goals (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(120) NOT NULL,
    target_amount NUMERIC(14, 2) NOT NULL,
    current_amount NUMERIC(14, 2) NOT NULL DEFAULT 0
);
"""

SYNTHETIC_TEST_DATA_SQL = """
-- Synthetic test data to exercise data migrations
INSERT INTO users (id, name, email, password_hash, monthly_income)
VALUES
    (1, 'Test User One', 'user1@test.local', 'hash1', 50000),
    (2, 'Test User Two', 'user2@test.local', 'hash2', 75000)
ON CONFLICT (id) DO NOTHING;

-- Insert legacy expenses with various categories (to test 001 category migration)
INSERT INTO expenses (user_id, amount, category, description, created_at)
VALUES
    (1, 125.50, 'Food & Dining', 'Lunch', '2026-01-15 12:00:00+00'),
    (1, 45.00, 'Transport', 'Bus fare', '2026-01-16 10:00:00+00'),
    (1, 200.00, 'Shopping', 'Clothes', '2026-01-17 14:00:00+00'),
    (1, 1500.00, 'Home & Rent', 'Rent', '2026-01-01 09:00:00+00'),
    (1, 89.99, 'Bills & Utilities', 'Electric', '2026-01-20 16:00:00+00'),
    (1, 35.00, 'Health & Medical', 'Pharmacy', '2026-01-22 11:00:00+00'),
    (1, 50.00, 'Entertainment', 'Movie', '2026-01-25 19:00:00+00'),
    (1, 100.00, 'Education', 'Course', '2026-01-28 10:00:00+00'),
    (1, 60.00, 'Personal Care', 'Haircut', '2026-01-30 15:00:00+00'),
    (1, 25.00, 'Other', 'Misc', '2026-02-01 12:00:00+00'),
    (2, 200.00, 'Food', 'Groceries', '2026-01-10 10:00:00+00'),
    (2, 500.00, 'Travel', 'Flight', '2026-02-05 08:00:00+00')
ON CONFLICT DO NOTHING;

-- Insert legacy savings_goals (for migration 006 copy logic)
INSERT INTO savings_goals (user_id, name, target_amount, current_amount)
VALUES
    (1, 'Emergency Fund', 10000.00, 2500.00),
    (2, 'Vacation', 5000.00, 1200.00)
ON CONFLICT DO NOTHING;
"""


def log(msg: str, level: str = "INFO") -> None:
    prefix = {"INFO": "[OK]", "WARN": "[WARN]", "ERROR": "[ERR]", "STEP": "[>]"}.get(level, "[*]")
    print(f"  {prefix} {msg}", flush=True)


def die(msg: str, code: int = 1) -> None:
    log(msg, "ERROR")
    sys.exit(code)


def verify_ci_environment() -> None:
    """Verify we are running inside the ephemeral GitHub Actions CI environment."""
    if os.getenv("GITHUB_ACTIONS", "").strip().lower() != "true":
        die("This script only runs inside GitHub Actions CI (GITHUB_ACTIONS=true)")


def verify_database_identity(engine: Engine) -> dict[str, Any]:
    """Verify the database is the isolated GitHub Actions PostgreSQL service."""
    with engine.connect() as conn:
        # Check current database
        db_name = conn.exec_driver_sql("SELECT current_database()").scalar()
        if db_name != REQUIRED_CI_DATABASE:
            die(f"Database '{db_name}' != required '{REQUIRED_CI_DATABASE}'")

        # Check current user
        user_name = conn.exec_driver_sql("SELECT current_user").scalar()
        if user_name != REQUIRED_CI_USER:
            die(f"User '{user_name}' != required '{REQUIRED_CI_USER}'")

        # Check PostgreSQL version
        pg_version = conn.exec_driver_sql("SHOW server_version_num").scalar()
        pg_version = int(pg_version)
        pg_major = pg_version // 10000
        log(f"PostgreSQL version: {pg_major}.{(pg_version % 10000) // 100}")

        log(f"Database: {db_name}")
        log(f"User: {user_name}")
        log("Database identity verified: GitHub Actions PostgreSQL service")

        return {"version": pg_version, "database": db_name, "user": user_name}


def verify_database_empty(engine: Engine) -> None:
    """Verify the target schema is genuinely empty (no tables)."""
    with engine.connect() as conn:
        insp = inspect(conn)
        schema = "public" if getattr(conn.dialect, "name", "") == "postgresql" else None
        tables = insp.get_table_names(schema=schema)
        if tables:
            die(f"Database is not empty: {len(tables)} table(s) exist: {', '.join(tables)}")
        log("Database verified empty (no tables in public schema)")


def discover_migrations() -> list[dict[str, Any]]:
    """Discover and validate migration files 001-011."""
    migrations = []
    for path in MIGRATIONS_DIR.iterdir():
        match = MIGRATION_PATTERN.fullmatch(path.name)
        if match:
            content = path.read_bytes()
            migrations.append({
                "number": int(match.group(1)),
                "version": match.group(1),
                "path": path,
                "checksum": hashlib.sha256(content).hexdigest(),
                "sql": content.decode("utf-8-sig"),
            })
    migrations.sort(key=lambda m: m["number"])
    if not migrations:
        die("No migration files found")
    if migrations[0]["number"] != 1:
        die(f"Expected migration 001 as first, found {migrations[0]['version']}")
    # We need at least 001-010 for full schema, 011 for RLS
    log(f"Discovered {len(migrations)} migrations: {', '.join(m['version'] for m in migrations)}")
    return migrations


def ensure_ledger_table(conn) -> None:
    """Create schema_migrations table if it doesn't exist (dialect-aware for isolated tests)."""
    if getattr(conn.dialect, "name", "") == "postgresql":
        timestamp_column = "applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()"
    else:
        timestamp_column = "applied_at TEXT NOT NULL DEFAULT (datetime('now'))"
    conn.exec_driver_sql(f"""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version VARCHAR(80) PRIMARY KEY,
            checksum VARCHAR(64) NOT NULL,
            source VARCHAR(24) NOT NULL DEFAULT 'migration',
            covered_through INTEGER NOT NULL DEFAULT 0,
            {timestamp_column}
        )
    """)


def get_applied_migrations(conn) -> dict[str, dict]:
    """Return dict of version -> row for applied migrations."""
    ensure_ledger_table(conn)
    rows = conn.execute(text("SELECT version, checksum, source, covered_through FROM schema_migrations")).mappings().all()
    return {row["version"]: dict(row) for row in rows}


def record_migration(conn, version: str, checksum: str, covered_through: int = 0) -> None:
    """Insert a migration ledger entry."""
    conn.execute(text("""
        INSERT INTO schema_migrations (version, checksum, source, covered_through)
        VALUES (:version, :checksum, 'migration', :covered_through)
        ON CONFLICT (version) DO UPDATE SET
            checksum = EXCLUDED.checksum,
            source = EXCLUDED.source,
            covered_through = EXCLUDED.covered_through,
            applied_at = NOW()
    """), {"version": version, "checksum": checksum, "covered_through": covered_through})


def strip_transaction_wrappers(sql: str) -> str:
    """Remove BEGIN;/COMMIT; lines from migration SQL."""
    lines = [line for line in sql.splitlines() if line.strip().upper() not in {"BEGIN;", "COMMIT;"}]
    return "\n".join(lines)


def setup_legacy_schema(engine: Engine) -> None:
    """Create the legacy prerequisite tables (users, expenses, savings_goals)."""
    log("Setting up legacy prerequisite schema...")
    with engine.begin() as conn:
        conn.exec_driver_sql(LEGACY_SCHEMA_SQL)
    log("Legacy schema created: users, expenses, savings_goals")


def insert_synthetic_test_data(engine: Engine) -> None:
    """Insert synthetic test data to exercise data migrations."""
    log("Inserting synthetic test data...")
    with engine.begin() as conn:
        conn.exec_driver_sql(SYNTHETIC_TEST_DATA_SQL)
    # Dynamically synchronize the users ID sequence after synthetic data insertion.
    # Uses pg_get_serial_sequence() to discover the sequence name, and sets it
    # to MAX(users.id) (or 0 if the table is empty) so that subsequent SERIAL
    # inserts do not collide with existing explicit IDs.
    with engine.begin() as conn:
        seq_result = conn.exec_driver_sql(
            "SELECT pg_get_serial_sequence('users', 'id')"
        ).scalar()
        if seq_result:
            max_id = conn.exec_driver_sql("SELECT COALESCE(MAX(id), 0) FROM users").scalar()
            conn.exec_driver_sql(
                "SELECT setval(%s, %s, true)", (seq_result, int(max_id))
            )
    log("Synthetic test data inserted: 2 users, 12 expenses, 2 savings goals")


def execute_migrations(engine: Engine, migrations: list[dict]) -> list[str]:
    """Execute pending migrations sequentially."""
    applied = []
    with engine.begin() as conn:
        ensure_ledger_table(conn)
        applied_rows = get_applied_migrations(conn)

        for migration in migrations:
            version = migration["version"]
            checksum = migration["checksum"]
            sql = strip_transaction_wrappers(migration["sql"])

            # Check if already applied
            if version in applied_rows:
                existing = applied_rows[version]
                if existing["checksum"] != checksum:
                    die(f"Checksum mismatch for {version}: ledger={existing['checksum'][:16]}... file={checksum[:16]}...")
                log(f"Migration {version} already applied (checksum verified)")
                applied.append(version)
                continue

            log(f"Executing migration {version}...")
            try:
                # Advisory lock for PostgreSQL
                conn.exec_driver_sql("SELECT pg_advisory_xact_lock(hashtext('smartspend:migrations'))")

                # Use raw connection cursor for DO blocks with FOREACH (exec_driver_sql fails on these)
                # Check if SQL contains FOREACH in a DO block
                if "FOREACH" in sql and "DO $$" in sql:
                    # In SQLAlchemy 2.0+ with psycopg 3, conn.connection is a DBAPIConnection wrapper
                    # The actual psycopg connection is at dbapi_connection
                    raw_conn = conn.connection.dbapi_connection
                    cursor = raw_conn.cursor()
                    # Stay inside the surrounding SQLAlchemy transaction so a
                    # failure rolls back atomically.
                    cursor.execute(sql)
                    cursor.close()
                else:
                    conn.exec_driver_sql(sql)

                record_migration(conn, version, checksum)
                applied.append(version)
                log(f"  Migration {version} applied successfully")
            except Exception as e:
                die(f"Migration {version} failed: {e}")

    return applied


def get_executed_migration_numbers(engine: Engine, migrations: list[dict]) -> set[int]:
    """Return the set of migration numbers that were actually executed (not baseline).

    This function queries the database's ``schema_migrations`` table to determine
    which migrations have actually been executed, rather than simply filtering
    the discovered file list by version number.  This prevents a migration that
    exists as a file but was never run from being counted as executed.

    Only migrations with source='migration' are counted (baseline entries are excluded).

    Parameters
    ----------
    engine : Engine
        The SQLAlchemy engine connected to the CI PostgreSQL database.
    migrations : list[dict[str, Any]]
        The full list of discovered migrations (as returned by :func:`discover_migrations`).

    Returns
    -------
    set[int]
        The set of migration numbers that appear in the ``schema_migrations`` ledger
        with source='migration'.
    """
    executed: set[int] = set()
    with engine.begin() as conn:
        applied_rows = conn.execute(text("SELECT version, source FROM schema_migrations")).fetchall()
        for row in applied_rows:
            version: str = row[0]
            source: str = row[1]
            # Only count actual migrations, not bootstrap entries
            if source != 'migration':
                continue
            # Strip leading zeros for comparison, e.g. "012" -> 12
            try:
                num = int(version)
            except ValueError:
                continue
            executed.add(num)
    return executed


def record_bootstrap_baseline(engine: Engine, migrations: list[dict]) -> None:
    """Record a bootstrap baseline covering through the last actually-executed migration.

    Only migrations that have source='migration' in the schema_migrations ledger
    are considered "covered by baseline".  Migration 012 is only marked as covered
    if its successful execution is recorded in the ledger.

    Parameters
    ----------
    engine : Engine
        The SQLAlchemy engine connected to the CI PostgreSQL database.
    migrations : list[dict]
        The full list of discovered migrations.
    """
    log("Recording bootstrap baseline (covers through last executed migration)...")

    # Determine which migrations were actually executed (source='migration')
    executed = get_executed_migration_numbers(engine, migrations)

    # Find the highest executed migration number <= 11 (baseline only covers through 011)
    executed_up_to_11 = {n for n in executed if n <= 11}
    if executed_up_to_11:
        covered_through = max(executed_up_to_11)
    else:
        # No migrations executed yet - cover through legacy schema (010)
        # but we need at least the legacy tables, so cover through 011 as minimum
        covered_through = 11

    log(f"Last executed migration (<=11): {covered_through}, executing: {sorted(executed)}")

    # Build schema signature from actually-executed migrations only (<= 11)
    executed_migrations = [m for m in migrations if int(m["version"]) in executed and int(m["version"]) <= 11]
    schema_signature_parts = []
    for migration in executed_migrations:
        schema_signature_parts.append(f"{migration['version']}:{migration['checksum'][:16]}")
    schema_signature = "|".join(schema_signature_parts)

    with engine.begin() as conn:
        ensure_ledger_table(conn)
        conn.execute(text("""
            INSERT INTO schema_migrations (version, checksum, source, covered_through)
            VALUES ('bootstrap-current', :checksum, 'bootstrap', :covered_through)
            ON CONFLICT (version) DO UPDATE SET
                checksum = EXCLUDED.checksum,
                source = EXCLUDED.source,
                covered_through = EXCLUDED.covered_through,
                applied_at = NOW()
        """), {"checksum": hashlib.sha256(schema_signature.encode()).hexdigest(), "covered_through": covered_through})
    log("Bootstrap baseline recorded")


def verify_schema(engine: Engine) -> dict[str, Any]:
    """Verify tables, indexes, FKs, constraints after migrations."""
    log("Verifying final schema...")
    results = {
        "tables": [],
        "indexes": [],
        "foreign_keys": [],
        "check_constraints": [],
        "unique_constraints": [],
        "rls_policies": [],
        "issues": []
    }

    with engine.connect() as conn:
        insp = inspect(conn)

        # Tables
        tables = insp.get_table_names(schema="public")
        results["tables"] = sorted(tables)
        log(f"  Tables ({len(tables)}): {', '.join(tables)}")

        # Indexes, FKs, constraints per table
        for table in tables:
            for idx in insp.get_indexes(table):
                if idx.get("name"):
                    results["indexes"].append(f"{table}.{idx['name']}")

            for fk in insp.get_foreign_keys(table):
                cols = ",".join(fk.get("constrained_columns", []))
                ref_cols = ",".join(fk.get("referred_columns", []))
                results["foreign_keys"].append(f"{table}.{cols} -> {fk['referred_table']}.{ref_cols}")

            for cc in insp.get_check_constraints(table):
                results["check_constraints"].append(f"{table}.{cc.get('name', 'unnamed')}")

            for uc in insp.get_unique_constraints(table):
                results["unique_constraints"].append(f"{table}.{uc.get('name', 'unnamed')}")

        # RLS policies (migration 011)
        rls_rows = conn.exec_driver_sql("""
            SELECT schemaname, tablename, policyname, permissive, roles, cmd, qual, with_check
            FROM pg_policies WHERE schemaname = 'public'
        """).mappings().all()
        results["rls_policies"] = [
            f"{r['tablename']}.{r['policyname']} ({r['cmd']})" for r in rls_rows
        ]
        log(f"  RLS policies: {len(results['rls_policies'])}")

        # Verify critical tables exist
        required_tables = [
            "users", "categories", "expenses", "income_transactions",
            "budgets", "user_savings_goals", "tax_profiles", "tax_income_records",
            "tax_deductions", "tax_payments", "gst_invoices",
            "consent_events", "privacy_requests", "privacy_request_history",
            "one_time_tokens", "mfa_recovery_codes", "security_audit_logs",
            "schema_migrations", "alert_cooldowns", "alert_states", "notification_outbox"
        ]
        for t in required_tables:
            if t not in tables:
                results["issues"].append(f"Missing required table: {t}")

        # Verify roles exist (migration 011)
        roles = conn.execute(text("SELECT rolname FROM pg_roles WHERE rolname IN ('smartspend_app', 'smartspend_rls_test', 'smartspend_worker', 'smartspend_auth')")).scalars().all()
        expected_roles = {"smartspend_app", "smartspend_rls_test", "smartspend_worker", "smartspend_auth"}
        missing_roles = expected_roles - set(roles)
        if missing_roles:
            results["issues"].append(f"Missing roles: {', '.join(missing_roles)}")
        else:
            log(f"  Roles verified: {', '.join(sorted(roles))}")

        # Verify SECURITY DEFINER functions exist
        funcs = conn.execute(text("""
            SELECT proname FROM pg_proc
            WHERE pronamespace = 'public'::regnamespace
            AND prokind = 'f'
            AND prosecdef = true
            AND proname LIKE 'auth_%'
        """)).scalars().all()
        expected_funcs = {
            "auth_find_user_by_email", "auth_find_user_by_id", "auth_register_user",
            "auth_issue_token", "auth_verify_and_consume_token", "auth_update_user_password",
            "auth_verify_email", "auth_confirm_email_change", "auth_get_user_for_recovery"
        }
        missing_funcs = expected_funcs - set(funcs)
        if missing_funcs:
            results["issues"].append(f"Missing SECURITY DEFINER functions: {', '.join(missing_funcs)}")
        else:
            log(f"  SECURITY DEFINER functions verified: {len(funcs)}")

    return results


def main() -> int:
    # ─── Pre-flight checks ──────────────────────────────────────────
    verify_ci_environment()

    # Get DATABASE_URL from environment
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        die("DATABASE_URL environment variable not set")

    # Parse and verify URL points to localhost
    try:
        url = make_url(database_url)
    except Exception as e:
        die(f"Failed to parse DATABASE_URL: {e}")

    # Verify host is localhost
    host = (url.host or "").lower()
    if host not in REQUIRED_CI_HOST:
        die(f"Refusing non-localhost database: host='{host}'. CI bootstrap only runs against GitHub Actions PostgreSQL service.")

    # Verify port is 5432
    port = url.port
    if port != REQUIRED_CI_PORT:
        die(f"Refusing non-standard port: {port}. CI bootstrap expects port {REQUIRED_CI_PORT}.")

    # Verify database name
    database = url.database
    if database != REQUIRED_CI_DATABASE:
        die(f"Refusing wrong database: '{database}'. Expected '{REQUIRED_CI_DATABASE}'.")

    # Verify user
    username = url.username
    if username != REQUIRED_CI_USER:
        die(f"Refusing wrong user: '{username}'. Expected '{REQUIRED_CI_USER}'.")

    log(f"Target verified: {username}@{host}:{port}/{database}")

    # ─── Build engine ───────────────────────────────────────────────
    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 10})

    try:
        # Verify database identity
        log("Verifying database identity...")
        verify_database_identity(engine)

        # Verify empty
        log("Verifying database is empty...")
        verify_database_empty(engine)

        # Discover migrations
        migrations = discover_migrations()

        # Setup legacy schema
        setup_legacy_schema(engine)

        # Insert synthetic test data
        insert_synthetic_test_data(engine)

        # Execute migrations
        applied = execute_migrations(engine, migrations)
        log(f"Applied {len(applied)} migrations: {', '.join(applied) if applied else 'none'}")

        # Configure a disposable CI-only password for the RLS integration role.
        # This script refuses non-CI and non-local databases; never used in staging/production.
        # Wrap in try/except so a failure here does not sink the entire initialization.
        try:
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    "ALTER ROLE smartspend_rls_test WITH PASSWORD 'temporary_test_password'"
                )
            log("Disposable CI RLS test role credential configured")
        except Exception as e:
            log(f"Warning: ALTER ROLE for smartspend_rls_test password failed: {e}", "WARN")

        # Record bootstrap baseline covering through migration 011
        record_bootstrap_baseline(engine, migrations)

        # Verify schema
        results = verify_schema(engine)

        if results["issues"]:
            log("Schema verification issues found:", "WARN")
            for issue in results["issues"]:
                log(f"  - {issue}", "WARN")
            die("Schema verification failed")

        log("CI database initialization complete. All migrations applied and verified.")
        return 0

    except KeyboardInterrupt:
        log("Interrupted by user", "WARN")
        return 130
    except Exception as e:
        log(f"CI initialization failed: {e}", "ERROR")
        import traceback
        traceback.print_exc()
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())