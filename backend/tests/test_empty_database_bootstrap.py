import hashlib
import os
import unittest
from unittest.mock import patch, MagicMock, ANY

from sqlalchemy import create_engine, inspect, text


# CRITICAL: Set environment variables BEFORE importing backend.app modules.
# The database engine and application are initialized at import time, so
# DATABASE_URL must be set before importing database.py or main.py.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""

from app.database import Base, get_db
from app.models import finance, tax, transaction, user, privacy, schema_migration  # noqa: F401
from app.models.schema_migration import SchemaMigration
from scripts.bootstrap_empty_database import initialize_empty_database


class EmptyDatabaseBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")

    def tearDown(self):
        self.engine.dispose()

    def test_creates_latest_schema_only_after_explicit_confirmation(self):
        with self.assertRaisesRegex(ValueError, "Explicit confirmation"):
            initialize_empty_database(self.engine, confirmed_empty_database=False)

        table_count = initialize_empty_database(
            self.engine,
            confirmed_empty_database=True,
            app_env="staging",
            smartspend_migration_target="staging",
            test_mode=True,
        )
        self.assertEqual(table_count, len(Base.metadata.tables))

    def test_refuses_any_existing_table_without_changing_its_data(self):
        with self.engine.begin() as connection:
            connection.execute(text("CREATE TABLE keep_me (value TEXT NOT NULL)"))
            connection.execute(text("INSERT INTO keep_me (value) VALUES ('preserve')"))

        with self.assertRaisesRegex(RuntimeError, "No changes were made"):
            initialize_empty_database(self.engine, confirmed_empty_database=True)

        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(text("SELECT value FROM keep_me")).scalar_one(), "preserve")
            self.assertEqual(set(inspect(connection).get_table_names()), {"keep_me"})

    def test_sqlite_normal_mode_rejected_without_test_mode_flag(self):
        """Non-test callers cannot bootstrap SQLite without explicit test_mode=True."""
        with self.assertRaisesRegex(RuntimeError, "Bootstrap requires PostgreSQL"):
            initialize_empty_database(self.engine, confirmed_empty_database=True)

    def test_sqlite_test_mode_records_baseline_after_schema_creation(self):
        """test_mode=True creates schema then records bootstrap baseline."""
        table_count = initialize_empty_database(
            self.engine,
            confirmed_empty_database=True,
            app_env="staging",
            smartspend_migration_target="staging",
            test_mode=True,
        )
        self.assertEqual(table_count, len(Base.metadata.tables))

        # Verify bootstrap baseline was recorded using same engine
        from app.models.schema_migration import SchemaMigration
        from sqlalchemy.orm import Session
        with Session(self.engine) as db:
            baseline = db.query(SchemaMigration).filter(SchemaMigration.version == "bootstrap-current").first()
            self.assertIsNotNone(baseline)
            self.assertEqual(baseline.source, "bootstrap")
            self.assertEqual(baseline.covered_through, 11)
            self.assertEqual(baseline.checksum, hashlib.sha256(b"sqlite-test-bootstrap").hexdigest())

    def test_unsupported_dialect_with_test_mode_rejected_without_mutation(self):
        """Non-PostgreSQL, non-SQLite dialects are rejected even with test_mode=True."""
        # Create a fresh in-memory engine for this test
        mock_engine = create_engine("sqlite://")

        # Patch the dialect name to simulate an unsupported dialect
        with patch.object(mock_engine.dialect, 'name', 'mysql'):
            with self.assertRaisesRegex(RuntimeError, "Bootstrap requires PostgreSQL"):
                initialize_empty_database(
                    mock_engine,
                    confirmed_empty_database=True,
                    app_env="staging",
                    smartspend_migration_target="staging",
                    test_mode=True,
                )

            # Verify no tables were created (no mutation)
            from sqlalchemy import inspect
            tables = inspect(mock_engine).get_table_names()
            self.assertEqual(len(tables), 0)

    def test_postgresql_bootstrap_invokes_apply_pending(self):
        """PostgreSQL bootstrap path calls apply_pending() and does not use SQLite test-mode branch."""
        # Create a fresh in-memory engine
        pg_engine = create_engine("sqlite://")

        # Patch dialect to report postgresql
        with patch.object(pg_engine.dialect, 'name', 'postgresql'):
            # Patch apply_pending to track calls (it's imported from scripts.migrate inside the function)
            with patch('scripts.migrate.apply_pending') as mock_apply_pending:
                # Call initialize_empty_database with PostgreSQL dialect
                initialize_empty_database(
                    pg_engine,
                    confirmed_empty_database=True,
                    app_env="staging",
                    smartspend_migration_target="staging",
                    test_mode=False,
                )

            # Assert apply_pending was called exactly once with the engine
            # and the bootstrapping connection. Passing the connection is
            # required so the runner can see the just-created ledger table
            # inside the same transaction (previously a separate
            # connection reported "empty database").
            mock_apply_pending.assert_called_once_with(pg_engine, connection=ANY)

            # Verify SQLite test-mode branch was NOT used
            # (no bootstrap-current record should be created)
            from app.models.schema_migration import SchemaMigration
            from sqlalchemy.orm import Session
            with Session(pg_engine) as db:
                baseline = db.query(SchemaMigration).filter(SchemaMigration.version == "bootstrap-current").first()
                self.assertIsNone(baseline)


if __name__ == "__main__":
    unittest.main()
