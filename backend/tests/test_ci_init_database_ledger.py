"""Isolated ledger tests for ci_init_database — never touches PostgreSQL.

Regression coverage for the destructive setUp() that previously dropped the
migration ledger in the shared local PostgreSQL test database.
"""

from __future__ import annotations

import ast
import os
import sys
import unittest
from pathlib import Path

from sqlalchemy import create_engine, text

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR / "scripts"))

import ci_init_database  # noqa: E402
from db_safety import DatabaseSafetyError, validate_dedicated_integration_url  # noqa: E402


class TestCiInitDatabaseLedger(unittest.TestCase):
    def setUp(self):
        # Genuinely isolated in-memory SQLite database — no shared target.
        self.engine = create_engine("sqlite:///:memory:")
        with self.engine.begin() as conn:
            ci_init_database.ensure_ledger_table(conn)

    def tearDown(self):
        self.engine.dispose()

    def test_migration_012_not_marked_as_executed(self):
        # Migration 012 exists as a file but is absent from the database ledger.
        migrations = [
            {"number": 12, "version": "012", "checksum": "abc", "path": Path("012.sql"), "sql": "SELECT 1;"}
        ]
        executed = ci_init_database.get_executed_migration_numbers(self.engine, migrations)
        self.assertNotIn(12, executed)

    def test_migration_012_marked_as_executed(self):
        # Only source='migration' proves actual execution; baseline rows are excluded.
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO schema_migrations (version, checksum, source) "
                "VALUES ('012', 'abc', 'migration'), ('bootstrap-current', 'sig', 'bootstrap')"
            ))
        migrations = [
            {"number": 12, "version": "012", "checksum": "abc", "path": Path("012.sql"), "sql": "SELECT 1;"}
        ]
        executed = ci_init_database.get_executed_migration_numbers(self.engine, migrations)
        self.assertEqual(executed, {12})


class TestDestructiveTestHarnessPrevented(unittest.TestCase):
    """Prove the destructive shared-PostgreSQL test harness cannot return."""

    def test_ci_ledger_test_file_has_no_destructive_or_shared_db_statements(self):
        """AST guard: no DDL string is executed and no PostgreSQL engine is created."""
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        forbidden_ddl = ("DROP " + "TABLE", "TRUNCATE ", "DELETE " + "FROM ")
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                stripped = node.value.lstrip().upper()
                if "SCHEMA_MIGRATIONS" in stripped:
                    for ddl in forbidden_ddl:
                        self.assertFalse(
                            stripped.startswith(ddl),
                            f"Forbidden DDL literal: {ddl}",
                        )
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "create_engine":
                args = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                for url in args:
                    self.assertTrue(url.startswith("sqlite:"), "Only isolated SQLite engines are permitted")

    def test_ci_init_database_main_refuses_non_ci_environment(self):
        env_backup = {k: os.environ.get(k) for k in ("CI", "GITHUB_ACTIONS", "DATABASE_URL")}
        try:
            os.environ["CI"] = ""
            os.environ["GITHUB_ACTIONS"] = ""
            os.environ["DATABASE_URL"] = "sqlite:///:memory:"
            with self.assertRaises(SystemExit) as ctx:
                ci_init_database.main()
            self.assertEqual(ctx.exception.code, 1)
        finally:
            for key, value in env_backup.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_ci_init_database_main_refuses_non_local_host_before_connecting(self):
        env_backup = {k: os.environ.get(k) for k in ("CI", "GITHUB_ACTIONS", "DATABASE_URL")}
        try:
            os.environ["CI"] = "true"
            os.environ["GITHUB_ACTIONS"] = "true"
            os.environ["DATABASE_URL"] = "postgresql://user:pass@db.internal.example.com:5432/smartspend"
            with self.assertRaises(SystemExit) as ctx:
                ci_init_database.main()
            self.assertEqual(ctx.exception.code, 1)
        finally:
            for key, value in env_backup.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_ci_init_database_verify_database_empty_never_drops_tables(self):
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as conn:
                conn.exec_driver_sql("CREATE TABLE schema_migrations (version VARCHAR(80) PRIMARY KEY)")
            with self.assertRaises(SystemExit) as ctx:
                ci_init_database.verify_database_empty(engine)
            self.assertEqual(ctx.exception.code, 1)
            with engine.connect() as conn:
                tables = __import__("sqlalchemy").inspect(conn).get_table_names()
            self.assertIn("schema_migrations", tables, "Ledger table must not be dropped")
        finally:
            engine.dispose()

    def test_no_test_module_in_collection_drops_schema_migrations(self):
        """Static AST guard: no test file may execute DROP/TRUNCATE on the ledger."""
        forbidden = []
        for path in (_BACKEND_DIR / "tests").glob("test_*.py"):
            text_sql = path.read_text(encoding="utf-8")
            for stmt in (
                "DROP " + "TABLE IF EXISTS schema_migrations",
                "TRUNCATE " + "schema_migrations",
                "DELETE " + "FROM schema_migrations",
            ):
                if stmt.lower() in text_sql.lower():
                    forbidden.append(f"{path.name}: {stmt}")
        self.assertEqual(forbidden, [], f"Destructive ledger statements found: {forbidden}")

    def test_validator_rejects_shared_database_names_and_ports(self):
        unsafe = (
            "postgresql://u:p@localhost:5432/smartspend_test",
            "postgresql://u:p@localhost:5433/smartspend_test",
            "postgresql://u:p@localhost:55432/smartspend",
            "postgresql://u:p@localhost:55432/smartspend_production",
            "postgresql://u:p@db.example.com:55432/smartspend_pg_it_dedicated",
        )
        for url in unsafe:
            with self.subTest(url=url.replace("u:p@", "***@")):
                with self.assertRaises(DatabaseSafetyError):
                    validate_dedicated_integration_url(url)

        target = validate_dedicated_integration_url(
            "postgresql://u:p@127.0.0.1:55432/smartspend_pg_it_isolated"
        )
        self.assertEqual(target.describe(), "127.0.0.1:55432/smartspend_pg_it_isolated")

    def test_no_test_file_parses_python_forbidden_drop_pattern(self):
        """AST guard: this test module itself must not call DROP TABLE."""
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                self.assertNotIn("DROP " + "TABLE IF EXISTS schema_migrations", node.value)


if __name__ == "__main__":
    unittest.main()
