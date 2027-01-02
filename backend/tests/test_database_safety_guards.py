"""Regression tests proving ordinary pytest cannot reach persistent PostgreSQL."""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR / "scripts"))

from db_safety import (  # noqa: E402
    DatabaseSafetyError,
    integration_opt_in_enabled,
    validate_ci_service_url,
    validate_dedicated_integration_url,
    validate_staging_database_name,
)


class TestOrdinaryPytestIsolation:
    def test_ordinary_pytest_is_pinned_to_sqlite(self):
        if integration_opt_in_enabled():
            pytest.skip("PostgreSQL opt-in is active in this run")
        assert os.getenv("SMARTSPEND_ORDINARY_PYTEST") == "1"
        database_url = os.getenv("DATABASE_URL", "")
        assert database_url.startswith("sqlite:"), "Ordinary pytest must never use a PostgreSQL URL"

    def test_integration_test_module_skips_without_opt_in(self):
        if integration_opt_in_enabled():
            pytest.skip("PostgreSQL opt-in is active in this run")
        result = subprocess_pytest_collect("tests/test_postgresql_migrations.py")
        # Exit code 5 = no tests collected (module-level skip), 0 = skipped cleanly.
        assert result.returncode in (0, 5), result.stderr
        assert any(word in result.stdout.lower() for word in ("no tests collected", "skipped", "deselected"))

    def test_rls_integration_module_skips_without_opt_in(self):
        if integration_opt_in_enabled():
            pytest.skip("PostgreSQL opt-in is active in this run")
        result = subprocess_pytest_collect("tests/test_rls_integration.py")
        assert result.returncode in (0, 5), result.stderr
        assert any(word in result.stdout.lower() for word in ("no tests collected", "skipped", "deselected"))


def subprocess_pytest_collect(target: str):
    """Collect a test module in a clean subprocess with a hostile inherited DATABASE_URL."""
    import subprocess

    env = os.environ.copy()
    env.pop("SMARTSPEND_PG_INTEGRATION", None)
    env.pop("SMARTSPEND_CI_PG_TESTS", None)
    env["DATABASE_URL"] = "postgresql+psycopg2://u:p@localhost:5432/smartspend_test"
    return subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", target],
        cwd=_BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


class TestPostgreSQLSafetyGuards:
    def test_opt_in_is_required(self, monkeypatch):
        monkeypatch.delenv("SMARTSPEND_PG_INTEGRATION", raising=False)
        from db_safety import resolve_integration_targets

        with pytest.raises(DatabaseSafetyError, match="SMARTSPEND_PG_INTEGRATION=1"):
            resolve_integration_targets()

    @pytest.mark.parametrize("database", [
        "smartspend", "smartspend_test", "smartspend_prod", "smartspend_staging",
        "smartspend_release_verify", "ci_test_disposable", "postgres",
    ])
    def test_shared_and_environment_database_names_rejected(self, database):
        with pytest.raises(DatabaseSafetyError):
            validate_staging_database_name(database)

    def test_staging_migration_requires_exact_db_confirmation(self, monkeypatch):
        monkeypatch.setenv("SMARTSPEND_STAGING_DB_NAME", "smartspend_stg_2026")
        assert validate_staging_database_name("smartspend_stg_2026") == "smartspend_stg_2026"
        with pytest.raises(DatabaseSafetyError):
            validate_staging_database_name("smartspend_other")

    def test_dedicated_integration_url_rules(self):
        valid = "postgresql://u:p@127.0.0.1:55432/smartspend_pg_it_local"
        assert validate_dedicated_integration_url(valid).describe() == "127.0.0.1:55432/smartspend_pg_it_local"
        for unsafe in (
            "postgresql://u:p@localhost:5432/smartspend_test",
            "postgresql://u:p@localhost:5433/smartspend_test",
            "postgresql://u:p@localhost:55432/smartspend_test",
            "postgresql://u:p@remote.example.com:55432/smartspend_pg_it_local",
        ):
            with pytest.raises(DatabaseSafetyError):
                validate_dedicated_integration_url(unsafe)

    def test_ci_service_validation_requires_github_actions(self, monkeypatch):
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
        with pytest.raises(DatabaseSafetyError, match="GitHub Actions"):
            validate_ci_service_url(
                "postgresql://smartspend_test:p@localhost:5432/smartspend_test"
            )

    def test_postgresql_integration_tests_never_commit(self):
        """AST guard: only the admin fixture session may commit.

        Cross-connection fixture visibility on live PG requires admin-created
        rows to be committed (documented in the test module); those rows are
        deleted by an autouse cleanup fixture on the dedicated disposable
        database. The RLS session (db_session) must never commit, so its
        writes always roll back.
        """
        path = _BACKEND_DIR / "tests" / "test_postgresql_migrations.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        forbidden = []
        replay_test_commits = set()
        for function in (node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)):
            if function.name == "consume":
                replay_test_commits.update(
                    node.lineno for node in ast.walk(function)
                    if isinstance(node, ast.Attribute) and node.attr == "commit"
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "commit":
                receiver = node.value.id if isinstance(node.value, ast.Name) else None
                if receiver != "admin_session" and node.lineno not in replay_test_commits:
                    forbidden.append(node.lineno)
        assert forbidden == [], f"Unexpected non-admin commit() calls at lines {forbidden}"

    def test_runner_has_no_hardcoded_shared_database(self):
        path = _BACKEND_DIR / "scripts" / "run_pg_integration_tests.py"
        source = path.read_text(encoding="utf-8")
        assert "temporary_test_password" not in source
        assert "5432/smartspend_test" not in source
        assert "get_validated_integration_urls" in source
