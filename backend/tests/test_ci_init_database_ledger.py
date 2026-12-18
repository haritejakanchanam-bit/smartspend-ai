
import unittest
from pathlib import Path
import sys
from sqlalchemy import create_engine, text

# Add backend/scripts to path to import ci_init_database
sys.path.append(str(Path(__file__).resolve().parents[1] / "scripts"))
import ci_init_database

class TestCiInitDatabaseLedger(unittest.TestCase):
    def setUp(self):
        # Using a test postgres instance for ledger validation
        self.db_url = "postgresql://smartspend_test:temporary_test_password@localhost:5432/smartspend_test"
        self.engine = create_engine(self.db_url)
        with self.engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS schema_migrations CASCADE"))
            ci_init_database.ensure_ledger_table(conn)

    def test_migration_012_not_marked_as_executed(self):
        # Migration 012 exists as a file but is absent from the database ledger.
        migrations = [
            {"number": 12, "version": "012", "checksum": "abc", "path": Path("012.sql"), "sql": "SELECT 1;"}
        ]

        executed = ci_init_database.get_executed_migration_numbers(self.engine, migrations)
        # It must NOT be marked as executed.
        self.assertNotIn(12, executed)

    def test_migration_012_marked_as_executed(self):
        # Migration 012 exists in the ledger with source='migration'.
        with self.engine.begin() as conn:
            conn.execute(text("INSERT INTO schema_migrations (version, checksum, source) VALUES ('012', 'abc', 'migration')"))

        migrations = [
            {"number": 12, "version": "012", "checksum": "abc", "path": Path("012.sql"), "sql": "SELECT 1;"}
        ]

        executed = ci_init_database.get_executed_migration_numbers(self.engine, migrations)
        # It must be recognized as executed.
        self.assertIn(12, executed)

if __name__ == "__main__":
    unittest.main()
