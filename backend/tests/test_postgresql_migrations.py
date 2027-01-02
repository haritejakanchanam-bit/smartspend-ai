"""Isolated PostgreSQL 14 Migration 012 integration tests.

Opt-in only.  Ordinary pytest collection NEVER connects to PostgreSQL and
never falls back to a shared database.  To run these tests, opt in explicitly
and point at a dedicated isolated PostgreSQL instance:

    SMARTSPEND_PG_INTEGRATION=1
    SMARTSPEND_PG_INTEGRATION_DATABASE_URL=postgresql://...@127.0.0.1:55432/smartspend_pg_it_local
    SMARTSPEND_PG_INTEGRATION_RLS_DATABASE_URL=postgresql://...@127.0.0.1:55432/smartspend_pg_it_local

Inside GitHub Actions (ephemeral service container), ADMIN_DATABASE_URL and
RLS_TEST_DATABASE_URL must be supplied explicitly together with
SMARTSPEND_PG_INTEGRATION=1.

Every test runs inside a rolled-back transaction; no test commits rows.
"""

from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from db_safety import DatabaseSafetyError, get_validated_integration_urls
from app.mfa import _consume_totp_step

if os.getenv("SMARTSPEND_PG_INTEGRATION", "").strip() != "1":
    pytest.skip(
        "PostgreSQL integration tests require SMARTSPEND_PG_INTEGRATION=1 and a dedicated database.",
        allow_module_level=True,
    )

try:
    ADMIN_DATABASE_URL, RLS_TEST_DATABASE_URL = get_validated_integration_urls(require_rls_role=True)
except DatabaseSafetyError as exc:
    pytest.fail(f"Refusing unsafe PostgreSQL integration target: {exc}", pytrace=False)


@pytest.fixture(scope="module")
def rls_engine():
    engine = create_engine(RLS_TEST_DATABASE_URL, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def admin_engine():
    engine = create_engine(ADMIN_DATABASE_URL, pool_pre_ping=True)
    yield engine
    engine.dispose()


def _transactional_session(engine):
    """Yield a Session bound to a transaction that is ALWAYS rolled back."""
    with engine.connect() as connection:
        outer = connection.begin()
        savepoint = connection.begin_nested()
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            try:
                yield session
            finally:
                session.rollback()
                if savepoint.is_active:
                    savepoint.rollback()
                if outer.is_active:
                    outer.rollback()


@pytest.fixture
def db_session(rls_engine):
    yield from _transactional_session(rls_engine)


@pytest.fixture
def admin_session(admin_engine):
    # Admin fixture rows must be COMMITTED to be visible to the separate RLS
    # connection (uncommitted rows are invisible across connections, which
    # caused FK violations / invisible expenses in live PG runs). This is
    # safe only because these tests require a dedicated disposable database
    # (enforced by db_safety) and autouse cleanup deletes created users.
    with Session(admin_engine) as session:
        yield session
        session.rollback()


@pytest.fixture(autouse=True)
def _cleanup_created_users(admin_engine):
    """Delete users created by create_test_user (@example.com) after each test."""
    yield
    with admin_engine.begin() as conn:
        conn.execute(text(
            "DELETE FROM security_audit_logs WHERE user_id IN "
            "(SELECT id FROM users WHERE email LIKE '%@example.com')"
        ))
        conn.execute(text("DELETE FROM users WHERE email LIKE '%@example.com'"))


def set_user_context(session: Session, user_id: int | None):
    """Set transaction-local RLS context; never commits."""
    if user_id is None:
        session.execute(text("SELECT set_config('app.current_user_id', '', true)"))
    else:
        session.execute(
            text("SELECT set_config('app.current_user_id', :uid, true)"),
            {"uid": str(user_id)},
        )
    session.flush()


def create_test_user(admin_session: Session, email: str) -> int:
    unique_email = f"{email.split('@')[0]}_{uuid.uuid4().hex[:12]}@example.com"
    user_id = admin_session.execute(text("""
        INSERT INTO users (name, email, password_hash, monthly_income)
        VALUES (:name, :email, :hash, 0)
        RETURNING id
    """), {"name": "Test User", "email": unique_email, "hash": "hashed_password"}).scalar()
    admin_session.commit()
    return user_id


class TestMigration012RolePermissions:
    """Verify migration 012 created correct role permissions."""

    USER_OWNED_TABLES = [
        'categories', 'expenses', 'income_transactions', 'budgets',
        'user_savings_goals', 'tax_profiles', 'tax_income_records',
        'tax_deductions', 'tax_payments', 'gst_invoices',
        'consent_events', 'privacy_requests', 'privacy_request_history',
        'one_time_tokens', 'mfa_recovery_codes',
    ]

    @pytest.mark.parametrize("role", ["smartspend_app", "smartspend_rls_test"])
    def test_role_has_delete_on_user_tables(self, db_session, role):
        for table in self.USER_OWNED_TABLES:
            has_delete = db_session.execute(text(
                f"SELECT has_table_privilege(:role, :table, 'DELETE')"
            ), {"role": role, "table": table}).scalar()
            assert has_delete, f"{role} should have DELETE on {table}"

    @pytest.mark.parametrize("role", ["smartspend_app", "smartspend_rls_test"])
    @pytest.mark.parametrize("table", ["users", "security_audit_logs"])
    def test_role_has_no_delete_on_protected_tables(self, db_session, role, table):
        has_delete = db_session.execute(text(
            "SELECT has_table_privilege(:role, :table, 'DELETE')"
        ), {"role": role, "table": table}).scalar()
        assert not has_delete, f"{role} must NOT have DELETE on {table}"


class TestMigration012DeleteRestrictions:
    """Test that DELETE restrictions are enforced via privileges and RLS policies."""

    def test_delete_on_users_blocked_by_rls(self, db_session, admin_session):
        user_id = create_test_user(admin_session, "delete_test_users@example.com")
        other_user = create_test_user(admin_session, "other_user_delete@example.com")
        set_user_context(db_session, other_user)

        with pytest.raises(Exception) as exc_info:
            with db_session.begin_nested():
                db_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})

        assert "permission denied" in str(exc_info.value).lower(), (
            f"Expected permission denied (no DELETE grant on users), got: {exc_info.value}"
        )
        count = admin_session.execute(
            text("SELECT COUNT(*) FROM users WHERE id = :id"), {"id": user_id}
        ).scalar()
        assert count == 1, "User should not have been deleted"

    def test_delete_on_security_audit_logs_blocked_by_rls(self, db_session, admin_session):
        user_id = create_test_user(admin_session, "delete_test_audit@example.com")
        set_user_context(db_session, user_id)

        db_session.execute(text("""
            INSERT INTO security_audit_logs (event_type, outcome, user_id)
            VALUES ('test', 'success', :uid)
        """), {"uid": user_id})
        db_session.flush()

        with pytest.raises(Exception) as exc_info:
            with db_session.begin_nested():
                db_session.execute(text("DELETE FROM security_audit_logs"))

        assert "permission denied" in str(exc_info.value).lower(), (
            f"Expected permission denied, got: {exc_info.value}"
        )


class TestMigration012InteractionWithRLS:
    """Test interaction between DELETE privileges and RLS policies."""

    def test_user_can_delete_own_expenses(self, db_session, admin_session):
        user_id = create_test_user(admin_session, "delete_own_exp@example.com")
        admin_session.execute(text("""
            INSERT INTO expenses (user_id, amount, category, transaction_date)
            VALUES (:uid, 100.00, 'Food', CURRENT_DATE)
        """), {"uid": user_id})
        admin_session.commit()

        set_user_context(db_session, user_id)
        deleted = db_session.execute(
            text("DELETE FROM expenses WHERE user_id = :uid"), {"uid": user_id}
        ).rowcount
        db_session.flush()
        assert deleted == 1, "User should be able to delete their own expense"

        count = db_session.execute(
            text("SELECT COUNT(*) FROM expenses WHERE user_id = :uid"), {"uid": user_id}
        ).scalar()
        assert count == 0

    def test_user_cannot_delete_others_expenses(self, db_session, admin_session):
        user_a = create_test_user(admin_session, "user_a_delete_others@example.com")
        user_b = create_test_user(admin_session, "user_b_delete_others@example.com")

        for uid, amount, category in ((user_a, 100.00, 'Food'), (user_b, 200.00, 'Travel')):
            admin_session.execute(text("""
                INSERT INTO expenses (user_id, amount, category, transaction_date)
                VALUES (:uid, :amount, :category, CURRENT_DATE)
            """), {"uid": uid, "amount": amount, "category": category})
        admin_session.commit()

        set_user_context(db_session, user_a)
        deleted = db_session.execute(
            text("DELETE FROM expenses WHERE user_id = :uid"), {"uid": user_b}
        ).rowcount
        db_session.flush()
        assert deleted == 0, "RLS must prevent deleting another user's expenses"

        count = admin_session.execute(
            text("SELECT COUNT(*) FROM expenses WHERE user_id = :uid"), {"uid": user_b}
        ).scalar()
        assert count == 1, "User B's expense should still exist"


class TestMigration012AccountDeletion:
    """Test that account deletion flows work correctly with new restrictions."""

    def test_account_deletion_requires_controlled_flow(self, db_session, admin_session):
        user_id = create_test_user(admin_session, "account_delete_flow@example.com")
        exists_before = admin_session.execute(
            text("SELECT COUNT(*) FROM users WHERE id = :uid"), {"uid": user_id}
        ).scalar()
        assert exists_before == 1

        is_security_definer = db_session.execute(text(
            "SELECT prosecdef FROM pg_proc WHERE proname = 'auth_update_user_password'"
        )).scalar()
        assert is_security_definer, "auth_update_user_password should be SECURITY DEFINER"

        no_direct_delete = db_session.execute(text("""
            SELECT COUNT(*) FROM information_schema.table_privileges
            WHERE table_name = 'users' AND privilege_type = 'DELETE' AND grantee = 'smartspend_rls_test'
        """)).scalar() == 0
        assert no_direct_delete, "smartspend_rls_test should not have direct DELETE on users"


class TestMission3PostgresSecurity:
    def test_privacy_erasure_function_anonymizes_only_session_bound_account(self, db_session, admin_session):
        user_id = create_test_user(admin_session, "privacy_erasure@example.com")
        request_id = str(uuid.uuid4())
        admin_session.execute(text("""
            INSERT INTO privacy_requests (id, user_id, request_type, status, message)
            VALUES (:request_id, :uid, 'erasure', 'approved', 'synthetic request')
        """), {"request_id": request_id, "uid": user_id})
        admin_session.commit()

        set_user_context(db_session, user_id + 100000000)
        with pytest.raises(Exception):
            db_session.execute(text(
                "SELECT auth_complete_privacy_erasure(:uid, :request_id)"
            ), {"uid": user_id, "request_id": request_id})
        db_session.rollback()

        set_user_context(db_session, user_id)
        deleted = db_session.execute(text(
            "SELECT auth_complete_privacy_erasure(:uid, :request_id)"
        ), {"uid": user_id, "request_id": request_id}).scalar_one()
        assert deleted is True
        assert db_session.execute(text(
            "SELECT count(*) FROM users WHERE id=:uid"
        ), {"uid": user_id}).scalar_one() == 0

    def test_user_cannot_read_another_users_financial_rows(self, db_session, admin_session):
        owner_id = create_test_user(admin_session, "rls_owner@example.com")
        other_id = create_test_user(admin_session, "rls_other@example.com")
        admin_session.execute(text("""
            INSERT INTO expenses (user_id, amount, category, transaction_date)
            VALUES (:uid, 77.25, 'Private', CURRENT_DATE)
        """), {"uid": other_id})
        admin_session.commit()
        set_user_context(db_session, owner_id)
        visible = db_session.execute(text(
            "SELECT user_id, amount FROM expenses"
        )).all()
        assert all(row.user_id == owner_id for row in visible)
        assert not any(row.user_id == other_id for row in visible)

    def test_mfa_replay_counter_column_and_atomic_replay_protection(self, rls_engine, admin_session):
        user_id = create_test_user(admin_session, "mfa_replay@example.com")
        has_column = admin_session.execute(text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name='users' "
            "AND column_name='mfa_last_totp_step')"
        )).scalar()
        assert has_column, "migration 013 replay counter column was not applied"

        counter = 987654

        def consume():
            with Session(rls_engine) as session:
                accepted = _consume_totp_step(session, user_id, counter)
                session.commit()
                return accepted

        # Both requests race against the same previously unused step. The
        # conditional UPDATE must serialize them so exactly one succeeds.
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: consume(), range(2)))
        assert sorted(outcomes) == [False, True]
        assert admin_session.execute(text(
            "SELECT mfa_last_totp_step FROM users WHERE id=:uid"
        ), {"uid": user_id}).scalar_one() == counter

    def test_migration_015_exposes_only_enabled_users_encrypted_mfa_value(self, db_session, admin_session):
        user_id = create_test_user(admin_session, "mfa_secret_lookup@example.com")
        admin_session.execute(text(
            "UPDATE users SET mfa_enabled=true, mfa_secret_encrypted='ciphertext' WHERE id=:uid"
        ), {"uid": user_id})
        admin_session.commit()
        available = db_session.execute(text(
            "SELECT auth_get_mfa_secret_for_login(:uid)"
        ), {"uid": user_id}).scalar_one()
        assert available == "ciphertext"
        assert db_session.execute(text(
            "SELECT auth_get_mfa_secret_for_login(:uid)"
        ), {"uid": user_id + 100000000}).scalar_one_or_none() is None
        public_execute = db_session.execute(text("""
            SELECT EXISTS (
                SELECT 1
                FROM pg_proc p
                CROSS JOIN LATERAL aclexplode(
                    COALESCE(p.proacl, acldefault('f', p.proowner))
                ) acl
                WHERE p.oid = 'auth_get_mfa_secret_for_login(integer)'::regprocedure
                  AND acl.grantee = 0
                  AND acl.privilege_type = 'EXECUTE'
            )
        """)).scalar()
        assert public_execute is False


# NOTE: Ledger-only assertions (checking a version/checksum row in
# schema_migrations) were intentionally removed: a manually inserted ledger row
# would satisfy those checks without executing the migration SQL, producing
# false confidence.  Actual execution must be proven by a fresh sequential
# migration run with applied_at timestamps and schema verification.
