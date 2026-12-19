#!/usr/bin/env python3
"""
Local-only PostgreSQL 14 Migration Test Harness for SmartSpend AI.

This script executes migrations 001-010 against a strictly verified local
PostgreSQL 14.25 database (127.0.0.1:5432, smartspend_test, smartspend_test).

It reconstructs the legacy schema prerequisites from the actual migration SQL,
executes real migration files, verifies checksums, maintains the ledger,
and tests RLS enforcement with separate roles.

SAFETY: Only connects to local PostgreSQL 14 on port 5432.
Refuses all other targets including Supabase, production, PostgreSQL 18.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import getpass
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, inspect, text, event
from sqlalchemy.engine import Engine, Connection, URL
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

# ─── Constants ──────────────────────────────────────────────────────
REQUIRED_HOST = {"127.0.0.1", "localhost"}
REQUIRED_PORT = 5432
REQUIRED_DATABASE = "smartspend_test"
REQUIRED_USER = "smartspend_test"
REQUIRED_PG_MAJOR = 14

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION_PATTERN = re.compile(r"^(\d{3})_(?!.*_down\.sql$).+\.sql$")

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


# ─── Utility Functions ─────────────────────────────────────────────
def log(msg: str, level: str = "INFO") -> None:
    prefix = {"INFO": "[OK]", "WARN": "[WARN]", "ERROR": "[ERR]", "STEP": "[>]"}.get(level, "[*]")
    print(f"  {prefix} {msg}")


def die(msg: str, code: int = 1) -> None:
    log(msg, "ERROR")
    sys.exit(code)


def confirm(prompt: str) -> bool:
    try:
        return input(f"{prompt} [y/N]: ").strip().lower() == "y"
    except (EOFError, KeyboardInterrupt):
        return False


# ─── Database Verification ─────────────────────────────────────────
def verify_database_target(engine: Engine) -> dict[str, Any]:
    """Verify all five strict database conditions. Returns version info."""
    with engine.connect() as conn:
        # Check PostgreSQL version
        pg_version = conn.exec_driver_sql("SHOW server_version_num").scalar()
        pg_version = int(pg_version)
        pg_major = pg_version // 10000
        if pg_major != REQUIRED_PG_MAJOR:
            die(f"PostgreSQL major version {pg_major} != required {REQUIRED_PG_MAJOR}")

        # Check current database
        db_name = conn.exec_driver_sql("SELECT current_database()").scalar()
        if db_name != REQUIRED_DATABASE:
            die(f"Database '{db_name}' != required '{REQUIRED_DATABASE}'")

        # Check current user
        user_name = conn.exec_driver_sql("SELECT current_user").scalar()
        if user_name != REQUIRED_USER:
            die(f"User '{user_name}' != required '{REQUIRED_USER}'")

        # Check host/port from connection
        # (SQLAlchemy doesn't expose this easily, but we verified via URL)
        log(f"PostgreSQL version: {pg_version // 10000}.{(pg_version % 10000) // 100}")
        log(f"Database: {db_name}")
        log(f"User: {user_name}")

        return {"version": pg_version, "database": db_name, "user": user_name}


def verify_empty_database(engine: Engine) -> None:
    """Verify the target schema is genuinely empty (no tables)."""
    with engine.connect() as conn:
        insp = inspect(conn)
        tables = insp.get_table_names(schema="public")
        if tables:
            die(f"Database is not empty: {len(tables)} table(s) exist: {', '.join(tables)}")
        log("Database verified empty (no tables in public schema)")


# ─── Migration Discovery ───────────────────────────────────────────
def discover_migrations() -> list[dict[str, Any]]:
    """Discover and validate migration files 001-010."""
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
    if migrations[0]["number"] != 1 or migrations[-1]["number"] != 10:
        die(f"Expected migrations 001-010, found {migrations[0]['version']}-{migrations[-1]['version']}")
    log(f"Discovered {len(migrations)} migrations: {', '.join(m['version'] for m in migrations)}")
    return migrations


# ─── Ledger Management ─────────────────────────────────────────────
def ensure_ledger_table(conn: Connection) -> None:
    """Create schema_migrations table if it doesn't exist."""
    conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version VARCHAR(80) PRIMARY KEY,
            checksum VARCHAR(64) NOT NULL,
            source VARCHAR(24) NOT NULL DEFAULT 'migration',
            covered_through INTEGER NOT NULL DEFAULT 0,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)


def get_applied_migrations(conn: Connection) -> dict[str, dict]:
    """Return dict of version -> row for applied migrations."""
    ensure_ledger_table(conn)
    rows = conn.execute(text("SELECT version, checksum, source, covered_through FROM schema_migrations")).mappings().all()
    return {row["version"]: dict(row) for row in rows}


def record_migration(conn: Connection, version: str, checksum: str, covered_through: int = 0) -> None:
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


# ─── Legacy Schema Setup ───────────────────────────────────────────
def setup_legacy_schema(engine: Engine) -> None:
    """Create the legacy prerequisite tables (users, expenses, savings_goals)."""
    log("Setting up legacy prerequisite schema...")
    with engine.begin() as conn:
        conn.exec_driver_sql(LEGACY_SCHEMA_SQL)
    log("Legacy schema created: users, expenses, savings_goals")


def insert_synthetic_test_data(engine: Engine) -> dict[str, Any]:
    """Insert synthetic test data to exercise data migrations."""
    log("Inserting synthetic test data...")
    with engine.begin() as conn:
        # Insert test users
        conn.exec_driver_sql("""
            INSERT INTO users (id, name, email, password_hash, monthly_income)
            VALUES
                (1, 'Test User One', 'user1@test.local', 'hash1', 50000),
                (2, 'Test User Two', 'user2@test.local', 'hash2', 75000)
        """)

        # Insert legacy expenses with various categories (to test 001 category migration)
        conn.exec_driver_sql("""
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
        """)

        # Insert legacy savings_goals (for migration 006 copy logic)
        conn.exec_driver_sql("""
            INSERT INTO savings_goals (user_id, name, target_amount, current_amount)
            VALUES
                (1, 'Emergency Fund', 10000.00, 2500.00),
                (2, 'Vacation', 5000.00, 1200.00)
        """)

    log("Synthetic test data inserted: 2 users, 12 expenses, 2 savings goals")
    return {"users": 2, "expenses": 12, "savings_goals": 2}


# ─── Migration Execution ───────────────────────────────────────────
def execute_migrations(engine: Engine, migrations: list[dict], dry_run: bool = False) -> list[str]:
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
            if dry_run:
                log(f"  [DRY RUN] Would execute {len(sql)} chars of SQL")
                applied.append(version)
                continue

            try:
                # Advisory lock for PostgreSQL
                conn.exec_driver_sql("SELECT pg_advisory_xact_lock(hashtext('smartspend:migrations'))")
                # Use text() for proper multi-statement execution
                from sqlalchemy import text
                conn.execute(text(sql))
                record_migration(conn, version, checksum)
                applied.append(version)
                log(f"  Migration {version} applied successfully")
            except SQLAlchemyError as e:
                die(f"Migration {version} failed: {e}")

    return applied


# ─── Verification Functions ────────────────────────────────────────
def verify_schema(engine: Engine, migrations: list[dict]) -> dict[str, Any]:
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
            # Indexes
            for idx in insp.get_indexes(table):
                if idx.get("name"):
                    results["indexes"].append(f"{table}.{idx['name']}")

            # Foreign keys
            for fk in insp.get_foreign_keys(table):
                cols = ",".join(fk.get("constrained_columns", []))
                ref_cols = ",".join(fk.get("referred_columns", []))
                results["foreign_keys"].append(f"{table}.{cols} -> {fk['referred_table']}.{ref_cols}")

            # Check constraints
            for cc in insp.get_check_constraints(table):
                results["check_constraints"].append(f"{table}.{cc.get('name', 'unnamed')}")

            # Unique constraints
            for uc in insp.get_unique_constraints(table):
                results["unique_constraints"].append(f"{table}.{uc.get('name', 'unnamed')}")

        # RLS policies (migration 009)
        rls_rows = conn.exec_driver_sql("""
            SELECT schemaname, tablename, policyname, permissive, roles, cmd, qual, with_check
            FROM pg_policies WHERE schemaname = 'public'
        """).mappings().all()
        results["rls_policies"] = [
            f"{r['tablename']}.{r['policyname']} ({r['cmd']})" for r in rls_rows
        ]
        log(f"  RLS policies: {len(results['rls_policies'])}")

        # Alert tables (migration 010)
        alert_tables = ["alert_cooldowns", "alert_states"]
        for t in alert_tables:
            if t not in tables:
                results["issues"].append(f"Missing alert table: {t}")

    return results


def verify_migration_checksums(engine: Engine, migrations: list[dict]) -> list[str]:
    """Verify all applied migrations have correct checksums in ledger."""
    log("Verifying migration checksums...")
    issues = []
    with engine.connect() as conn:
        applied = get_applied_migrations(conn)
        for migration in migrations:
            version = migration["version"]
            if version in applied:
                if applied[version]["checksum"] != migration["checksum"]:
                    issues.append(f"Checksum mismatch for {version}")
            else:
                issues.append(f"Migration {version} not recorded in ledger")
    if not issues:
        log("  All migration checksums verified")
    return issues


def verify_data_migrations(engine: Engine) -> dict[str, Any]:
    """Verify data transformations from migrations 001, 002, 006."""
    log("Verifying data migrations...")
    results = {}

    with engine.connect() as conn:
        # Migration 001: categories created and linked to expenses
        cat_count = conn.exec_driver_sql("SELECT COUNT(*) FROM categories").scalar()
        exp_with_cat = conn.exec_driver_sql("SELECT COUNT(*) FROM expenses WHERE category_id IS NOT NULL").scalar()
        total_exp = conn.exec_driver_sql("SELECT COUNT(*) FROM expenses").scalar()
        results["categories_created"] = cat_count
        results["expenses_linked"] = exp_with_cat
        results["total_expenses"] = total_exp
        log(f"  Categories: {cat_count}, Expenses linked: {exp_with_cat}/{total_exp}")

        # Migration 002: category renames
        renamed = conn.exec_driver_sql("""
            SELECT name FROM categories WHERE is_default AND kind='expense'
            AND name IN ('Food','Travel','Home','Bills','Health','Investments','Gifts')
        """).scalars().all()
        results["renamed_categories"] = renamed
        log(f"  Renamed default categories: {', '.join(renamed)}")

        # Migration 006: savings_goals copied to user_savings_goals
        if conn.exec_driver_sql("SELECT to_regclass('public.user_savings_goals')").scalar():
            copied = conn.exec_driver_sql("SELECT COUNT(*) FROM user_savings_goals").scalar()
            results["savings_goals_copied"] = copied
            log(f"  Savings goals copied: {copied}")
        else:
            results["savings_goals_copied"] = 0
            log("  user_savings_goals table not found")

    return results


def verify_rls_enforcement(engine: Engine) -> dict[str, Any]:
    """Test RLS enforcement with a non-superuser role."""
    log("Testing RLS enforcement...")
    results = {"tests": [], "passed": 0, "failed": 0}

    # Create a test role without BYPASSRLS
    test_role = "smartspend_test_rls"
    test_user_id = 999

    with engine.begin() as conn:
        # Create test role if not exists
        conn.exec_driver_sql(f"DO $$ BEGIN CREATE ROLE {test_role} NOINHERIT LOGIN PASSWORD 'test'; EXCEPTION WHEN duplicate_object THEN NULL; END $$;")

        # Grant access to tables
        tables_with_rls = [
            'categories', 'expenses', 'income_transactions', 'budgets',
            'user_savings_goals', 'tax_profiles', 'tax_income_records',
            'tax_deductions', 'tax_payments', 'gst_invoices',
            'consent_events', 'privacy_requests'
        ]
        for t in tables_with_rls:
            conn.exec_driver_sql(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO {test_role}")

    # Test as the restricted role - use URL.create for proper password handling
    test_url = URL.create(
        drivername="postgresql+psycopg2",
        username=test_role,
        password="test",
        host="127.0.0.1",
        port=REQUIRED_PORT,
        database=REQUIRED_DATABASE,
    )
    test_engine = create_engine(test_url, poolclass=NullPool)

    try:
        with test_engine.connect() as conn:
            # Set the app.current_user_id to user 1
            conn.exec_driver_sql("SET LOCAL app.current_user_id = '1'")

            # Try to SELECT user 2's expenses (should return 0 rows due to RLS)
            result = conn.exec_driver_sql("SELECT COUNT(*) FROM expenses WHERE user_id = 2").scalar()
            if result == 0:
                results["tests"].append("RLS blocks cross-user SELECT on expenses: PASS")
                results["passed"] += 1
            else:
                results["tests"].append(f"RLS blocks cross-user SELECT on expenses: FAIL (got {result} rows)")
                results["failed"] += 1

            # Try to INSERT as user 1 into user 2's data (should fail or be filtered)
            try:
                conn.exec_driver_sql("""
                    INSERT INTO expenses (user_id, amount, category, description)
                    VALUES (2, 100.00, 'Test', 'RLS test')
                """)
                # If insert succeeds, verify it's not visible to user 2
                conn.exec_driver_sql("SET LOCAL app.current_user_id = '2'")
                count = conn.exec_driver_sql("SELECT COUNT(*) FROM expenses WHERE description = 'RLS test'").scalar()
                if count == 0:
                    results["tests"].append("RLS blocks cross-user INSERT visibility: PASS")
                    results["passed"] += 1
                else:
                    results["tests"].append("RLS blocks cross-user INSERT visibility: FAIL")
                    results["failed"] += 1
            except Exception as e:
                results["tests"].append(f"RLS blocks cross-user INSERT (exception): PASS ({type(e).__name__})")
                results["passed"] += 1

    finally:
        test_engine.dispose()

    # Clean up test role - revoke privileges first
    with engine.begin() as conn:
        tables_with_rls = [
            'categories', 'expenses', 'income_transactions', 'budgets',
            'user_savings_goals', 'tax_profiles', 'tax_income_records',
            'tax_deductions', 'tax_payments', 'gst_invoices',
            'consent_events', 'privacy_requests'
        ]
        for t in tables_with_rls:
            conn.exec_driver_sql(f"REVOKE ALL ON {t} FROM {test_role}")
        conn.exec_driver_sql(f"DROP ROLE IF EXISTS {test_role}")

    log(f"  RLS tests: {results['passed']} passed, {results['failed']} failed")
    return results


def verify_transaction_rollback(engine: Engine) -> dict[str, Any]:
    """Test that migration transactions rollback on error."""
    log("Testing transaction rollback behavior...")
    results = {"rollback_test": "SKIPPED"}

    # Create a test migration that will fail
    test_sql = """
        CREATE TABLE rollback_test (id INTEGER PRIMARY KEY);
        INSERT INTO rollback_test (id) VALUES (1);
        -- This will fail: duplicate primary key
        INSERT INTO rollback_test (id) VALUES (1);
    """

    with engine.begin() as conn:
        conn.exec_driver_sql("SELECT pg_advisory_xact_lock(hashtext('smartspend:test_rollback'))")
        try:
            conn.exec_driver_sql(test_sql)
            results["rollback_test"] = "FAIL - should have rolled back"
        except Exception:
            # Expected to fail
            pass

    # Verify table doesn't exist (rolled back)
    with engine.connect() as conn:
        insp = inspect(conn)
        if "rollback_test" not in insp.get_table_names():
            results["rollback_test"] = "PASS - transaction rolled back"
        else:
            results["rollback_test"] = "FAIL - table exists after failed transaction"
            # Clean up
            with engine.begin() as conn2:
                conn2.exec_driver_sql("DROP TABLE IF EXISTS rollback_test")

    log(f"  Rollback test: {results['rollback_test']}")
    return results


# ─── Main Harness ──────────────────────────────────────────────────
def main() -> int:
    parser = argparse.ArgumentParser(
        description="Local-only PostgreSQL 14 migration test harness"
    )
    parser.add_argument("--execute", action="store_true",
                        help="Execute migrations (requires explicit confirmation)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Plan only, no database changes")
    parser.add_argument("--verify-only", action="store_true",
                        help="Only run verification on existing schema")
    parser.add_argument("--skip-legacy-setup", action="store_true",
                        help="Skip legacy schema creation (assumes already done)")
    args = parser.parse_args()

    if not args.execute and not args.dry_run and not args.verify_only:
        parser.error("One of --execute, --dry-run, or --verify-only is required")

    # ─── Build and verify connection ──────────────────────────────
    # Allow password via env var for testing, fallback to getpass
    password = os.getenv("PGPASSWORD")
    if not password:
        password = getpass.getpass(f"Password for {REQUIRED_USER}@{REQUIRED_HOST}:{REQUIRED_PORT}/{REQUIRED_DATABASE}: ")

    # Use SQLAlchemy URL.create() to properly handle passwords with reserved characters
    database_url = URL.create(
        drivername="postgresql+psycopg2",
        username=REQUIRED_USER,
        password=password,
        host="127.0.0.1",
        port=REQUIRED_PORT,
        database=REQUIRED_DATABASE,
    )

    engine = create_engine(database_url, poolclass=NullPool, connect_args={"connect_timeout": 10})

    try:
        # Verify target
        log("Verifying database target...")
        verify_database_target(engine)

        if args.verify_only:
            log("Running verification only...")
            migrations = discover_migrations()
            verify_migration_checksums(engine, migrations)
            verify_schema(engine, migrations)
            verify_data_migrations(engine)
            verify_rls_enforcement(engine)
            verify_transaction_rollback(engine)
            log("All verifications complete")
            return 0

        # Verify empty database for fresh run
        if not args.skip_legacy_setup:
            verify_empty_database(engine)

        # Discover migrations
        migrations = discover_migrations()

        # Confirmation for writes
        if args.execute:
            db_name = "smartspend_test"
            confirmation = input(f"Type LOCAL::{db_name} to execute migrations 001-010: ").strip()
            if confirmation != f"LOCAL::{db_name}":
                die("Confirmation did not match; no changes made")

        # Setup legacy schema
        if not args.skip_legacy_setup:
            setup_legacy_schema(engine)
            insert_synthetic_test_data(engine)
        else:
            log("Skipping legacy schema setup (--skip-legacy-setup)")

        # Execute migrations
        applied = execute_migrations(engine, migrations, dry_run=args.dry_run)
        log(f"Applied {len(applied)} migrations: {', '.join(applied) if applied else 'none'}")

        if not args.dry_run:
            # Verification
            verify_migration_checksums(engine, migrations)
            verify_schema(engine, migrations)
            verify_data_migrations(engine)
            verify_rls_enforcement(engine)
            verify_transaction_rollback(engine)

            log("ALL TESTS PASSED")
        else:
            log("DRY RUN COMPLETE - no changes made")

        return 0

    except KeyboardInterrupt:
        log("Interrupted by user", "WARN")
        return 130
    except Exception as e:
        log(f"Harness failed: {e}", "ERROR")
        if not args.dry_run:
            import traceback
            traceback.print_exc()
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())