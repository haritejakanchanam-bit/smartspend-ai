"""Create the current SmartSpend schema in a confirmed empty PostgreSQL DB.

This is a one-time bootstrap for a brand-new database. It never runs during
application startup and refuses to change a database that already has tables.
It does not copy or migrate any user records.
"""

import argparse
import hashlib
import getpass
import os
import sys

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def initialize_empty_database(
    engine: Engine,
    *,
    confirmed_empty_database: bool,
    app_env: str | None = None,
    smartspend_migration_target: str | None = None,
    test_mode: bool = False,
) -> int:
    """Create all current ORM tables in a confirmed empty PostgreSQL database,
    then execute migrations 001-012 using the official migration runner so that
    all PostgreSQL roles, extensions, grants, and SECURITY DEFINER functions
    (including auth_find_user_by_email) are properly installed.

    The function is idempotent: it refuses to run if the target schema already
    contains tables (existing-database protection).

    Args:
        engine: The PostgreSQL engine to use.
        confirmed_empty_database: Must be True to proceed.
        app_env: Optional APP_ENV override (e.g. "staging" for testing).
            If None, the current environment variable is used.
        smartspend_migration_target: Optional SMARTSPEND_MIGRATION_TARGET
            override (e.g. "staging" for testing). If None, the current
            environment variable is used.
        test_mode: Explicit test-mode flag. When True, allows SQLite dialect
            and records a bootstrap baseline without executing migrations.
            Required for SQLite test fixtures. Must be passed explicitly by
            test callers; not inferred from dialect.

    """
    if not confirmed_empty_database:
        raise ValueError("Explicit confirmation is required before bootstrapping a database")

    # Apply env overrides if provided (for test mode)
    env_overs = {}
    if app_env is not None:
        env_overs["APP_ENV"] = app_env
    if smartspend_migration_target is not None:
        env_overs["SMARTSPEND_MIGRATION_TARGET"] = smartspend_migration_target
    # Save and apply overrides
    old_env = {}
    for k, v in env_overs.items():
        old_env[k] = os.environ.get(k)
        os.environ[k] = v

    try:
        from app.database import Base
        from app.models import finance, privacy, tax, transaction, user, schema_migration  # noqa: F401
        from app.models.schema_migration import SchemaMigration
        from scripts.migrate import apply_pending, discover_migrations
        from scripts.ci_init_database import LEGACY_SCHEMA_SQL

        with engine.begin() as connection:
            existing_tables = inspect(connection).get_table_names()
            if existing_tables:
                raise RuntimeError(
                    f"Refusing to bootstrap: the target schema already contains "
                    f"{len(existing_tables)} table(s). No changes were made."
                )

            # 0. Dialect guard - reject unsupported dialects BEFORE creating tables
            is_postgresql = connection.dialect.name == "postgresql"
            is_sqlite = connection.dialect.name == "sqlite"
            if not is_postgresql and not (test_mode and is_sqlite):
                # Non-PostgreSQL or non-test SQLite: reject without mutation
                raise RuntimeError(
                    "Bootstrap requires PostgreSQL. "
                    "Use test_mode=True only for SQLite test fixtures."
                )

            # 1. PostgreSQL: create ONLY the migration ledger, then replay
            #    migrations 001-012 on the empty database. Creating the full
            #    current ORM schema first breaks historical migrations that
            #    add columns/tables without IF NOT EXISTS guards (e.g. 001
            #    ALTERs expenses and CREATEs income_transactions).
            #    SQLite test mode keeps the create_all + baseline shortcut
            #    because the PostgreSQL migrations cannot run on SQLite.
            expected_tables = set(Base.metadata.tables)
            if is_postgresql:
                SchemaMigration.__table__.create(bind=connection, checkfirst=True)
                # Migrations 001+ assume the legacy users/expenses/
                # savings_goals tables exist (e.g. 001 references users).
                # Create that idempotent legacy baseline first, exactly as
                # ci_init_database does; synthetic CI test data is NOT
                # inserted by a real bootstrap.
                from scripts.ci_init_database import LEGACY_SCHEMA_SQL
                # Execute statement-by-statement: some drivers (and the
                # SQLite-backed dialect double used in unit tests) reject
                # multi-statement strings. The legacy DDL contains no
                # semicolons inside literals, so splitting on ";\n" is safe.
                for statement in LEGACY_SCHEMA_SQL.split(";\n"):
                    statement = statement.strip()
                    if statement:
                        connection.exec_driver_sql(statement)
                # Pass the bootstrapping connection so plan() can see the
                # just-created schema_migrations table; a separate
                # connection would not see this uncommitted transaction
                # and would report "empty database". The runner installs
                # the pgcrypto extension, roles, RLS policies and SECURITY
                # DEFINER functions, and populates the ledger checksums.
                apply_pending(engine, connection=connection)
                # Create any model tables the migration chain does not
                # provide (no-op when migrations already created them).
                Base.metadata.create_all(bind=connection, checkfirst=True)
            elif test_mode and is_sqlite:
                Base.metadata.create_all(bind=connection)
                # Explicit test mode: record a bootstrap baseline for SQLite test fixtures
                # so that migrations 001-011 are considered "covered-by-baseline"
                connection.execute(SchemaMigration.__table__.insert().values(
                    version="bootstrap-current",
                    checksum=hashlib.sha256(b"sqlite-test-bootstrap").hexdigest(),
                    source="bootstrap",
                    covered_through=11,
                ))

            created_tables = set(inspect(connection).get_table_names())
            missing_tables = expected_tables - created_tables
            if missing_tables:
                raise RuntimeError(
                    "Schema bootstrap did not create every expected table. "
                    "The transaction was rolled back."
                )

            # 3. Determine covered_through from the ledger after apply_pending has run.
            # Read on the same connection: ledger rows are written by
            # apply_pending inside this transaction and are not yet visible
            # to a separate connection.
            ledger_rows = connection.execute(
                text("SELECT version, checksum, source, covered_through FROM schema_migrations")
            ).mappings().all()
            if ledger_rows:
                covered = max((row["covered_through"] for row in ledger_rows), default=0)
            else:
                covered = 0
    finally:
        # Restore original environment values
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    return len(expected_tables)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Bootstrap SmartSpend tables in a brand-new, empty PostgreSQL database."
    )
    parser.add_argument(
        "--confirm-empty-database",
        action="store_true",
        help="Confirm this is a new, empty database with no records to preserve.",
    )
    parser.add_argument(
        "--test-mode",
        action="store_true",
        help="Run in test mode with APP_ENV=staging and SMARTSPEND_MIGRATION_TARGET=staging. Allows localhost databases.",
    )
    args = parser.parse_args(argv)
    if not args.confirm_empty_database:
        parser.error("Pass --confirm-empty-database only for a new test database.")

    database_url = getpass.getpass("Hosted PostgreSQL URL (input hidden): ").strip()
    if not database_url:
        print("No database URL entered; no connection was made.", file=sys.stderr)
        return 2

    # Import database configuration only after the URL is supplied so it
    # cannot be echoed into a command line or written into a project .env file.
    os.environ["DATABASE_URL"] = database_url

    # Set APP_ENV and SMARTSPEND_MIGRATION_TARGET based on test mode
    if args.test_mode:
        os.environ["APP_ENV"] = "staging"
        os.environ["SMARTSPEND_MIGRATION_TARGET"] = "staging"
    else:
        os.environ["APP_ENV"] = "production"

    try:
        from app.database import build_database_url, engine

        parsed_url = build_database_url(database_url, os.getenv("APP_ENV", "development"))
        if parsed_url.get_backend_name() != "postgresql":
            raise ValueError("Only a hosted PostgreSQL database can be bootstrapped")
        # Allow localhost in test mode
        if not args.test_mode and (parsed_url.host or "").lower() in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Refusing a localhost database; use the hosted test database URL")
        if not parsed_url.database:
            raise ValueError("The database URL must name a database")

        # Validate Supabase pooler configuration (port 6543 for transaction pooling)
        # Supabase free tier requires pooler for serverless compatibility
        if parsed_url.port not in {5432, 6543}:
            print(
                f"Warning: Non-standard PostgreSQL port {parsed_url.port}. "
                "Supabase pooler uses port 6543 (transaction) or 5432 (direct).",
                file=sys.stderr,
            )

        print(
            f"Target: hosted PostgreSQL database '{parsed_url.database}' on port {parsed_url.port}. "
            "TLS is required; the URL itself will not be displayed."
        )
        confirmation = input(
            f"Type the database name '{parsed_url.database}' to continue: "
        ).strip()
        if confirmation != parsed_url.database:
            print("Confirmation did not match; no database changes were made.", file=sys.stderr)
            return 2

        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        table_count = initialize_empty_database(
            engine,
            confirmed_empty_database=True,
            app_env=os.getenv("APP_ENV"),
            smartspend_migration_target=os.getenv("SMARTSPEND_MIGRATION_TARGET")
        )
        print(
            f"Created the current SmartSpend schema ({table_count} tables). "
            "No local user or financial records were copied."
        )
        return 0
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception:
        print(
            "Database setup stopped. Check the URL, TLS settings, and provider "
            "privileges privately; no credentials or connection details were printed.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())