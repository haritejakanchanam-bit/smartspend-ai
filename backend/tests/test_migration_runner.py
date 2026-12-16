import os

import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, inspect, text


# CRITICAL: Set environment variables BEFORE importing backend.app modules.
# The database engine and application are initialized at import time, so
# DATABASE_URL must be set before importing database.py or main.py.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///:memory:migration_runner.db"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""

from app.database import Base
from app.models import finance, privacy, schema_migration, tax, transaction, user  # noqa: F401
from scripts.bootstrap_empty_database import initialize_empty_database
from scripts.migrate import discover_migrations, plan, strip_transaction_wrappers


class MigrationRunnerTests(unittest.TestCase):
    def test_discovery_orders_up_migrations_and_ignores_down_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "002_second_up.sql").write_text("SELECT 2;", encoding="utf-8")
            (root / "001_first_up.sql").write_text("SELECT 1;", encoding="utf-8")
            (root / "001_first_down.sql").write_text("DROP TABLE x;", encoding="utf-8")
            migrations = discover_migrations(root)
        self.assertEqual([item["version"] for item in migrations], ["001", "002"])

    def test_transaction_wrappers_are_left_to_the_runner_transaction(self):
        sql = "-- note\nBEGIN;\nCREATE TABLE sample(id INTEGER);\nCOMMIT;\n"
        self.assertEqual(strip_transaction_wrappers(sql), "-- note\nCREATE TABLE sample(id INTEGER);")

    def test_bootstrap_ledger_covers_existing_current_schema_without_rerunning_sql(self):
        engine = create_engine("sqlite://")
        try:
            initialize_empty_database(engine, confirmed_empty_database=True)
            with engine.connect() as connection:
                state = plan(connection)
            self.assertIsNone(state["blocked"])
            # Migrations whose version number <= covered_through (11) are
            # covered by the bootstrap baseline; migrations > 11 are pending
            # until their actual SQL executes (e.g. migration 012).
            for item in state["items"]:
                num = int(item["version"])
                if num <= 11:
                    self.assertEqual(item["state"], "covered-by-baseline",
                                     f"Migration {item['version']} should be covered-by-baseline")
                else:
                    self.assertEqual(item["state"], "pending",
                                     f"Migration {item['version']} should be pending until SQL executes")
        finally:
            engine.dispose()

    def test_untracked_existing_schema_is_blocked_without_mutation(self):
        engine = create_engine("sqlite://")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE existing_data(id INTEGER PRIMARY KEY)"))
                connection.execute(text("INSERT INTO existing_data(id) VALUES(7)"))
            with engine.connect() as connection:
                state = plan(connection)
                table_names = set(inspect(connection).get_table_names())
                existing_id = connection.execute(text("SELECT id FROM existing_data")).scalar_one()
            self.assertIn("no migration ledger", state["blocked"])
            self.assertEqual(table_names, {"existing_data"})
            self.assertEqual(existing_id, 7)
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
