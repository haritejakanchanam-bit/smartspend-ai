"""Shared guardrails for PostgreSQL integration tests and migration execution.

Ordinary unit tests and local development commands must never connect to a
persistent/shared PostgreSQL database.  Explicit opt-in plus a dedicated,
non-default database is required for every potentially mutating operation.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from sqlalchemy.engine import make_url

INTEGRATION_OPT_IN_ENV = "SMARTSPEND_PG_INTEGRATION"
INTEGRATION_ADMIN_URL_ENV = "SMARTSPEND_PG_INTEGRATION_DATABASE_URL"
INTEGRATION_RLS_URL_ENV = "SMARTSPEND_PG_INTEGRATION_RLS_DATABASE_URL"
STAGING_DB_CONFIRM_ENV = "SMARTSPEND_STAGING_DB_NAME"

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
# Existing local containers (populated shared test DB and empty 5433 DB).
SHARED_LOCAL_PORTS = frozenset({5432, 5433})
CI_SERVICE_PORT = 5432
CI_SERVICE_DATABASE = "smartspend_test"
CI_SERVICE_ADMIN_USER = "smartspend_test"
CI_SERVICE_RLS_USER = "smartspend_rls_test"

FORBIDDEN_DATABASE_NAMES = frozenset({
    "smartspend",
    "smartspend_test",
    "smartspend_release_verify",
    "ci_test_disposable",
    "smartspend_prod",
    "smartspend_production",
    "smartspend_staging",
    "postgres",
    "template0",
    "template1",
})

# Dedicated integration databases must follow an explicit naming convention.
DEDICATED_INTEGRATION_DB = re.compile(r"^smartspend_(?:pg_it|isolated)_[a-z0-9_]{3,64}$")
ENVIRONMENT_MARKERS = re.compile(r"(?i)(?:prod|staging|live|main|release)")


class DatabaseSafetyError(RuntimeError):
    """Raised when a database target violates isolation or opt-in policy."""


@dataclass(frozen=True)
class PgTarget:
    """Non-secret identifier for a validated PostgreSQL target."""

    host: str
    port: int
    database: str
    username: str

    def describe(self) -> str:
        """Return a credential-free target identifier."""
        return f"{self.host}:{self.port}/{self.database}"


def parse_pg_target(url: str) -> PgTarget:
    """Parse a PostgreSQL URL without retaining or exposing credentials."""
    if not url or not isinstance(url, str):
        raise DatabaseSafetyError("A PostgreSQL URL is required; no default target is permitted.")
    try:
        parsed = make_url(url)
    except Exception as exc:
        raise DatabaseSafetyError("Could not parse the PostgreSQL target URL.") from exc
    driver = (parsed.drivername or "").lower()
    if not (driver.startswith("postgresql+") or driver == "postgresql"):
        raise DatabaseSafetyError("Target must be a PostgreSQL URL.")
    if not parsed.host or parsed.port is None or not parsed.database or not parsed.username:
        raise DatabaseSafetyError("Target URL must specify host, port, database, and username.")
    return PgTarget(
        host=parsed.host.lower(),
        port=int(parsed.port),
        database=parsed.database,
        username=parsed.username,
    )


def is_ci_service() -> bool:
    """True only inside the ephemeral GitHub Actions runner."""
    return os.getenv("GITHUB_ACTIONS", "").strip().lower() == "true"


def integration_opt_in_enabled() -> bool:
    return os.getenv(INTEGRATION_OPT_IN_ENV, "").strip() == "1"


def validate_ci_service_url(url: str, *, role: str = "admin") -> PgTarget:
    """Allow only the ephemeral GitHub Actions PostgreSQL service container.

    Two explicitly defined CI identities are supported:
    - Admin role (smartspend_test): for schema creation and migration execution
    - RLS role (smartspend_rls_test): for RLS policy integration tests
    """
    if not is_ci_service():
        raise DatabaseSafetyError("CI service target is permitted only inside GitHub Actions.")
    target = parse_pg_target(url)
    if target.host not in LOOPBACK_HOSTS:
        raise DatabaseSafetyError("CI service target must use loopback host.")
    if target.port != CI_SERVICE_PORT or target.database != CI_SERVICE_DATABASE:
        raise DatabaseSafetyError(
            "CI service target must be the ephemeral GitHub Actions PostgreSQL service "
            f"on port {CI_SERVICE_PORT} with database '{CI_SERVICE_DATABASE}'."
        )
    expected_user = CI_SERVICE_ADMIN_USER if role == "admin" else CI_SERVICE_RLS_USER
    if target.username != expected_user:
        raise DatabaseSafetyError(
            f"CI service {role} role must use user '{expected_user}', got '{target.username}'."
        )
    return target


def validate_dedicated_integration_url(url: str) -> PgTarget:
    """Validate a dedicated, non-shared local PostgreSQL integration database."""
    target = parse_pg_target(url)
    if target.host not in LOOPBACK_HOSTS:
        raise DatabaseSafetyError("Dedicated integration target must use loopback host; remote databases are refused.")
    if target.port in SHARED_LOCAL_PORTS:
        raise DatabaseSafetyError(
            f"Port {target.port} is reserved for existing local/shared PostgreSQL containers; "
            "use a dedicated isolated PostgreSQL instance on another port."
        )
    if target.database in FORBIDDEN_DATABASE_NAMES:
        raise DatabaseSafetyError("Refusing known application/shared database name.")
    if ENVIRONMENT_MARKERS.search(target.database):
        raise DatabaseSafetyError("Refusing database name containing a production/staging environment marker.")
    if not DEDICATED_INTEGRATION_DB.fullmatch(target.database):
        raise DatabaseSafetyError(
            "Dedicated integration database must be named smartspend_pg_it_<name> or "
            "smartspend_isolated_<name>."
        )
    return target


def resolve_integration_targets(*, require_rls_role: bool = False) -> tuple[PgTarget, PgTarget | None]:
    """Resolve and validate integration targets, or fail closed.

    Two explicitly authorized modes exist:
      1. GitHub Actions ephemeral service (GITHUB_ACTIONS=true, SMARTSPEND_PG_INTEGRATION=1,
         ADMIN_DATABASE_URL and RLS_TEST_DATABASE_URL explicitly provided).
      2. Local dedicated isolated instance (SMARTSPEND_PG_INTEGRATION=1 and
         SMARTSPEND_PG_INTEGRATION_DATABASE_URL / SMARTSPEND_PG_INTEGRATION_RLS_DATABASE_URL
         pointing to a dedicated port and database name).
    """
    if not integration_opt_in_enabled():
        raise DatabaseSafetyError(
            f"PostgreSQL integration tests require {INTEGRATION_OPT_IN_ENV}=1 and explicit "
            "dedicated database URLs. Ordinary pytest never connects to PostgreSQL."
        )

    if is_ci_service():
        admin_url = os.getenv("ADMIN_DATABASE_URL")
        rls_url = os.getenv("RLS_TEST_DATABASE_URL") if require_rls_role else None
        admin = validate_ci_service_url(admin_url, role="admin")
        rls = validate_ci_service_url(rls_url, role="rls") if require_rls_role else None
    else:
        admin_url = os.getenv(INTEGRATION_ADMIN_URL_ENV)
        rls_url = os.getenv(INTEGRATION_RLS_URL_ENV) if require_rls_role else None
        validator = validate_dedicated_integration_url
        admin = validator(admin_url)
        rls = validator(rls_url) if require_rls_role else None

    if rls is not None and (rls.host, rls.port, rls.database) != (admin.host, admin.port, admin.database):
        raise DatabaseSafetyError("RLS role and admin URLs must target the same isolated database.")
    return admin, rls


def get_validated_integration_urls(*, require_rls_role: bool = False) -> tuple[str, str | None]:
    """Return validated (admin_url, rls_url) without ever defaulting to a shared database."""
    admin, rls = resolve_integration_targets(require_rls_role=require_rls_role)
    if is_ci_service():
        return os.environ["ADMIN_DATABASE_URL"], os.environ.get("RLS_TEST_DATABASE_URL") if require_rls_role else None
    return os.environ[INTEGRATION_ADMIN_URL_ENV], os.environ.get(INTEGRATION_RLS_URL_ENV) if require_rls_role else None


def validate_staging_database_name(database: str) -> str:
    """Validate an explicitly confirmed, dedicated staging database name for migration writes."""
    name = (database or "").strip()
    if not name:
        raise DatabaseSafetyError("Cannot determine the target database name; refusing migration writes.")
    if name in FORBIDDEN_DATABASE_NAMES:
        raise DatabaseSafetyError("Refusing known application/shared database name for migration writes.")
    if ENVIRONMENT_MARKERS.search(name):
        raise DatabaseSafetyError("Refusing database name containing a production/staging environment marker.")
    confirmed = os.getenv(STAGING_DB_CONFIRM_ENV, "").strip()
    if not confirmed or confirmed != name:
        raise DatabaseSafetyError(
            f"Set {STAGING_DB_CONFIRM_ENV} to the exact dedicated staging database name before migrating."
        )
    return name


def validate_staging_migration_url(url: str) -> PgTarget:
    """Validate an explicitly confirmed, dedicated staging database for migration writes."""
    target = parse_pg_target(url)
    if ENVIRONMENT_MARKERS.search(target.host):
        raise DatabaseSafetyError("Refusing migration target whose host contains a production/staging marker.")
    validate_staging_database_name(target.database)
    return target
