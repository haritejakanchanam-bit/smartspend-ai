"""Review and apply tracked SQL migrations with explicit staging-only writes."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

from sqlalchemy import inspect, select

from scripts.db_safety import DatabaseSafetyError, validate_staging_database_name


ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = ROOT / "migrations"
MIGRATION_PATTERN = re.compile(r"^(\d{3})_(?!.*_down\.sql$).+\.sql$")


def discover_migrations(directory: Path = MIGRATIONS_DIR):
    migrations = []
    for path in directory.iterdir():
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
    return sorted(migrations, key=lambda item: item["number"])


def _ledger_rows(connection):
    from app.models.schema_migration import SchemaMigration

    if not inspect(connection).has_table(SchemaMigration.__tablename__):
        return None
    return connection.execute(select(SchemaMigration.__table__)).mappings().all()


def plan(connection, migrations=None):
    migrations = migrations if migrations is not None else discover_migrations()
    rows = _ledger_rows(connection)
    if rows is None:
        existing = set(inspect(connection).get_table_names())
        if existing:
            return {"blocked": "existing tables have no migration ledger; verify schema and history before baseline", "items": []}
        return {"blocked": "empty database; use the confirmation-based empty-database bootstrap", "items": []}

    applied = {row["version"]: row for row in rows}
    covered_through = max((row["covered_through"] for row in rows), default=0)
    items = []
    for migration in migrations:
        row = applied.get(migration["version"])
        if row:
            if row["source"] == "migration" and row["checksum"] != migration["checksum"]:
                return {"blocked": f"applied migration {migration['version']} checksum differs from the repository", "items": items}
            items.append({"version": migration["version"], "state": "applied"})
        elif migration["number"] <= covered_through:
            items.append({"version": migration["version"], "state": "covered-by-baseline"})
        else:
            items.append({"version": migration["version"], "state": "pending"})
    unknown = set(applied) - {m["version"] for m in migrations} - {row["version"] for row in rows if row["source"] in {"bootstrap", "baseline"}}
    if unknown:
        return {"blocked": f"ledger contains migration versions missing from this checkout: {', '.join(sorted(unknown))}", "items": items}
    return {"blocked": None, "items": items}


def strip_transaction_wrappers(sql: str) -> str:
    lines = [line for line in sql.splitlines() if line.strip().upper() not in {"BEGIN;", "COMMIT;"}]
    return "\n".join(lines)


def _execute_migration_sql(conn, sql: str) -> None:
    """Execute one migration script on an open connection.

    DO blocks containing FOREACH fail through SQLAlchemy's
    exec_driver_sql path with psycopg2 (same issue documented in
    ci_init_database.py); route those through the raw DBAPI cursor
    while staying inside the caller's transaction.
    """
    if "FOREACH" in sql and "DO $$" in sql:
        raw_conn = conn.connection.dbapi_connection
        cursor = raw_conn.cursor()
        try:
            cursor.execute(sql)
        finally:
            cursor.close()
    else:
        conn.exec_driver_sql(sql)


def apply_pending(engine, *, directory: Path = MIGRATIONS_DIR, connection: object = None):
    if os.getenv("APP_ENV", "").strip().lower() != "staging":
        raise RuntimeError("Migration writes are permitted only with APP_ENV=staging")
    if os.getenv("SMARTSPEND_MIGRATION_TARGET", "").strip().lower() != "staging":
        raise RuntimeError("Set SMARTSPEND_MIGRATION_TARGET=staging after verifying the target privately")
    if engine.dialect.name == "postgresql":
        if connection is not None:
            db_name = connection.exec_driver_sql("SELECT current_database()").scalar()
        else:
            with engine.connect() as check_conn:
                db_name = check_conn.exec_driver_sql("SELECT current_database()").scalar()
        try:
            validate_staging_database_name(db_name)
        except DatabaseSafetyError as exc:
            raise RuntimeError(str(exc)) from exc
    migrations = discover_migrations(directory)
    applied_versions = []

    def apply_one(conn, migration):
        status = plan(conn, migrations)
        if status["blocked"]:
            raise RuntimeError(status["blocked"])
        state = next(item["state"] for item in status["items"] if item["version"] == migration["version"])
        if state != "pending":
            return False
        _execute_migration_sql(conn, strip_transaction_wrappers(migration["sql"]))
        from app.models.schema_migration import SchemaMigration
        conn.execute(SchemaMigration.__table__.insert().values(
            version=migration["version"], checksum=migration["checksum"],
            source="migration", covered_through=0,
        ))
        return True

    for migration in migrations:
        if connection is not None:
            conn = connection
            if conn.dialect.name == "postgresql":
                conn.exec_driver_sql("SELECT pg_advisory_xact_lock(hashtext('smartspend:migrations'))")
            if apply_one(conn, migration):
                applied_versions.append(migration["version"])
        else:
            # The plan/execute work must stay inside the transaction block;
            # using conn after the with-block exits raises ResourceClosedError.
            with engine.begin() as conn:
                if conn.dialect.name == "postgresql":
                    conn.exec_driver_sql("SELECT pg_advisory_xact_lock(hashtext('smartspend:migrations'))")
                if apply_one(conn, migration):
                    applied_versions.append(migration["version"])
    return applied_versions


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Inspect migrations; writes are explicit and staging-only.")
    parser.add_argument("--execute", action="store_true", help="Apply pending migrations after confirmation (staging only).")
    parser.add_argument("--validate", action="store_true", help="Validate migration ordering, checksums, and state without making changes.")
    parser.add_argument("--dry-run", action="store_true", help="Alias for --validate (CI compatibility).")
    parser.add_argument("--target", choices=("staging",), help="Explicitly attest the selected target is staging.")
    parser.add_argument("--yes", action="store_true", help="Skip confirmation prompt (CI use only).")
    args = parser.parse_args(argv)
    try:
        from app.database import engine

        with engine.connect() as connection:
            database_name = connection.exec_driver_sql("SELECT current_database()" if connection.dialect.name == "postgresql" else "SELECT 'sqlite-test-database'").scalar()
            state = plan(connection)
        print(f"Database target: {database_name or 'local SQLite'} (connection details withheld)")
        for item in state["items"]:
            print(f"{item['version']}: {item['state']}")
        if state["blocked"]:
            print(f"Blocked: {state['blocked']}", file=sys.stderr)
            return 2
        if args.validate or args.dry_run:
            print("Validation passed: migration ordering and checksums are correct.")
            return 0
        if not args.execute:
            print("Dry run only; no database changes made.")
            return 0
        if args.target != "staging":
            raise RuntimeError("Pass --target staging; production targets are not accepted")
        if os.getenv("APP_ENV", "").strip().lower() != "staging":
            raise RuntimeError("Set APP_ENV=staging; production mode is not accepted by this migration runner")
        if engine.dialect.name == "postgresql":
            validate_staging_database_name(database_name)
        if not args.yes:
            confirmation = input(f"Type STAGING::{database_name} to apply the listed pending migrations: ").strip()
            if confirmation != f"STAGING::{database_name}":
                print("Confirmation did not match; no changes made.", file=sys.stderr)
                return 2
        applied = apply_pending(engine)
        print(f"Applied {len(applied)} migration(s): {', '.join(applied) if applied else 'none'}")
        return 0
    except Exception:
        print("Migration operation stopped. Check staging target, schema and credentials privately; no connection string is printed.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
