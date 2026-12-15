import os

import unittest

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

from app.database import Base
from app.models import finance, tax, transaction, user, privacy, schema_migration  # noqa: F401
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


if __name__ == "__main__":
    unittest.main()
