import unittest

from sqlalchemy import create_engine

from app.database import Base
from app.models import finance, privacy, schema_migration, tax, transaction, user  # noqa: F401
from scripts.inspect_schema import inspect_schema


class SchemaInspectionTests(unittest.TestCase):
    def test_inspector_detects_schema_and_is_read_only(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.connect() as connection:
            before = set(connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table'").scalars())
            result = inspect_schema(connection)
            after = set(connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table'").scalars())
        self.assertEqual(before, after)
        self.assertIn("privacy_request_history", result["tables"])
        self.assertIn("privacy_request_history_request_time_idx", result["tables"]["privacy_request_history"]["indexes"])
        self.assertEqual(result["model_drift"], [])
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
