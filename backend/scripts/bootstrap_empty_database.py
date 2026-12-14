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


def initialize_empty_database(engine: Engine, *, confirmed_empty_database: bool) -> int:
    """Create all current ORM tables, but only when the target schema is empty."""
    if not confirmed_empty_database:
        raise ValueError("Explicit confirmation is required before bootstrapping a database")

    from backend.app.database import Base
    from backend.app.models import finance, privacy, tax, transaction, user, schema_migration  # noqa: F401
    from backend.app.models.schema_migration import SchemaMigration

    with engine.begin() as connection:
        existing_tables = inspect(connection).get_table_names()
        if existing_tables:
            raise RuntimeError(
                f"Refusing to bootstrap: the target schema already contains "
                f"{len(existing_tables)} table(s). No changes were made."
            )

        Base.metadata.create_all(bind=connection)
        created_tables = set(inspect(connection).get_table_names())
        expected_tables = set(Base.metadata.tables)
        missing_tables = expected_tables - created_tables
        if missing_tables:
            raise RuntimeError(
                "Schema bootstrap did not create every expected table. "
                "The transaction was rolled back."
            )
        schema_signature = "|".join(
            f"{table.name}:{','.join(column.name for column in table.columns)}"
            for table in sorted(Base.metadata.tables.values(), key=lambda item: item.name)
        )
        connection.execute(SchemaMigration.__table__.insert().values(
            version="bootstrap-current",
            checksum=hashlib.sha256(schema_signature.encode()).hexdigest(),
            source="bootstrap",
            covered_through=11,
        ))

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
    os.environ["APP_ENV"] = "production"
    try:
        from backend.app.database import build_database_url, engine

        parsed_url = build_database_url(database_url, "production")
        if parsed_url.get_backend_name() != "postgresql":
            raise ValueError("Only a hosted PostgreSQL database can be bootstrapped")
        if (parsed_url.host or "").lower() in {"localhost", "127.0.0.1", "::1"}:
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
        table_count = initialize_empty_database(engine, confirmed_empty_database=True)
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
