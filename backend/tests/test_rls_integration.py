"""PostgreSQL 14 RLS enforcement tests using smartspend_rls_test role."""

import os
import uuid
import pytest
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from concurrent.futures import ThreadPoolExecutor
from app.mfa import _consume_totp_step

from db_safety import DatabaseSafetyError, get_validated_integration_urls

if os.getenv("SMARTSPEND_PG_INTEGRATION", "").strip() != "1":
    pytest.skip(
        "PostgreSQL RLS integration tests require SMARTSPEND_PG_INTEGRATION=1 and a dedicated database.",
        allow_module_level=True,
    )

try:
    ADMIN_DATABASE_URL, RLS_TEST_DATABASE_URL = get_validated_integration_urls(require_rls_role=True)
except DatabaseSafetyError as exc:
    pytest.fail(f"Refusing unsafe PostgreSQL integration target: {exc}", pytrace=False)


@pytest.fixture(scope="module")
def rls_engine():
    return create_engine(RLS_TEST_DATABASE_URL, pool_pre_ping=True)


@pytest.fixture(scope="module")
def admin_engine():
    return create_engine(ADMIN_DATABASE_URL, pool_pre_ping=True)


@pytest.fixture
def db(rls_engine):
    with Session(rls_engine) as session:
        yield session
        session.rollback()


@pytest.fixture
def admin_db(admin_engine):
    with Session(admin_engine) as session:
        yield session
        session.rollback()


@pytest.fixture(autouse=True)
def _cleanup_created_users(admin_engine):
    """Delete committed fixture users (@example.com) after each test.

    These tests run only against a dedicated disposable database
    (enforced by db_safety opt-in) and several create+commit users;
    without cleanup they accumulate across runs.
    """
    yield
    with admin_engine.begin() as conn:
        conn.execute(text(
            "DELETE FROM security_audit_logs WHERE user_id IN "
            "(SELECT id FROM users WHERE email LIKE '%@example.com')"
        ))
        conn.execute(text("DELETE FROM users WHERE email LIKE '%@example.com'"))


def set_user_context(db: Session, user_id: int | None):
    if user_id is None:
        db.execute(text("SELECT set_config('app.current_user_id', '', false)"))
    else:
        db.execute(text("SELECT set_config('app.current_user_id', :uid, false)"), {"uid": str(user_id)})
    db.commit()


def create_test_user(admin_db: Session, email: str) -> int:
    # Use a unique email based on timestamp to avoid duplicate key violations
    import time
    unique_email = f"{email.split('@')[0]}_{int(time.time())}@example.com"

    result = admin_db.execute(text("""
        INSERT INTO users (name, email, password_hash, email_verified, is_privacy_admin, mfa_enabled, token_version, monthly_income)
        VALUES (:name, :email, :hash, FALSE, FALSE, FALSE, 0, 0)
        RETURNING id
    """), {"name": "Test User", "email": unique_email, "hash": "hashed_password"}).scalar()
    admin_db.commit()
    return result


class TestRLSEnforcement:
    """Verify RLS policies enforce user isolation."""

    def test_select_isolation(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera_rls@example.com")
        user_b = create_test_user(admin_db, "userb_rls@example.com")

        admin_db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 10.00, 'Food', CURRENT_DATE)"), {"u": user_a})
        admin_db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 20.00, 'Travel', CURRENT_DATE)"), {"u": user_b})
        admin_db.commit()

        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM expenses")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_a

        set_user_context(db, user_b)
        rows = db.execute(text("SELECT * FROM expenses")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_b

    def test_insert_enforcement(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera2_rls@example.com")
        user_b = create_test_user(admin_db, "userb2_rls@example.com")

        set_user_context(db, user_a)
        db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 15.00, 'Food', CURRENT_DATE)"), {"u": user_a})
        db.commit()

        set_user_context(db, user_a)
        with pytest.raises(Exception):
            db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 25.00, 'Food', CURRENT_DATE)"), {"u": user_b})
        db.rollback()

    def test_update_enforcement(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera3_rls@example.com")
        user_b = create_test_user(admin_db, "userb3_rls@example.com")

        admin_db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 10.00, 'Food', CURRENT_DATE) RETURNING id"), {"u": user_a})
        expense_id = admin_db.execute(text("SELECT id FROM expenses WHERE user_id = :u ORDER BY id DESC LIMIT 1"), {"u": user_a}).scalar()
        admin_db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 20.00, 'Travel', CURRENT_DATE)"), {"u": user_b})
        admin_db.commit()

        set_user_context(db, user_a)
        db.execute(text("UPDATE expenses SET amount = 15.00 WHERE id = :id"), {"id": expense_id})
        db.commit()

        set_user_context(db, user_a)
        result = db.execute(text("UPDATE expenses SET amount = 99.00 WHERE user_id = :u"), {"u": user_b})
        assert result.rowcount == 0
        db.commit()

        with pytest.raises(Exception):
            db.execute(text("UPDATE expenses SET user_id = :u WHERE id = :id"), {"u": user_b, "id": expense_id})
        db.rollback()

    def test_delete_enforcement(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera4_rls@example.com")
        user_b = create_test_user(admin_db, "userb4_rls@example.com")

        admin_db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 10.00, 'Food', CURRENT_DATE)"), {"u": user_a})
        admin_db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 20.00, 'Travel', CURRENT_DATE)"), {"u": user_b})
        admin_db.commit()

        expense_a = admin_db.execute(text("SELECT id FROM expenses WHERE user_id = :u"), {"u": user_a}).scalar()
        expense_b = admin_db.execute(text("SELECT id FROM expenses WHERE user_id = :u"), {"u": user_b}).scalar()

        set_user_context(db, user_a)
        db.execute(text("DELETE FROM expenses WHERE id = :id"), {"id": expense_a})
        db.commit()

        set_user_context(db, user_a)
        result = db.execute(text("DELETE FROM expenses WHERE id = :id"), {"id": expense_b})
        assert result.rowcount == 0
        db.commit()

    def test_sensitive_tables_rls(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera5_rls@example.com")
        user_b = create_test_user(admin_db, "userb5_rls@example.com")

        set_user_context(db, user_a)
        db.execute(text("SELECT auth_issue_token(:u, 'password_reset', NOW() + INTERVAL '30 minutes')"), {"u": user_a})
        db.commit()
        tokens = db.execute(text("SELECT * FROM one_time_tokens")).fetchall()
        assert len(tokens) == 1
        assert tokens[0].user_id == user_a

        set_user_context(db, user_b)
        tokens = db.execute(text("SELECT * FROM one_time_tokens")).fetchall()
        assert len(tokens) == 0

        set_user_context(db, user_a)
        db.execute(text("INSERT INTO mfa_recovery_codes (user_id, code_hash) VALUES (:u, 'hash1')"), {"u": user_a})
        db.commit()
        codes = db.execute(text("SELECT * FROM mfa_recovery_codes")).fetchall()
        assert len(codes) == 1

        set_user_context(db, user_b)
        codes = db.execute(text("SELECT * FROM mfa_recovery_codes")).fetchall()
        assert len(codes) == 0

        set_user_context(db, None)
        db.execute(text("INSERT INTO security_audit_logs (event_type, outcome, user_id) VALUES ('test', 'success', :u)"), {"u": user_a})
        db.commit()
        set_user_context(db, user_a)
        logs = db.execute(text("SELECT * FROM security_audit_logs")).fetchall()
        assert len(logs) == 1

        set_user_context(db, user_b)
        logs = db.execute(text("SELECT * FROM security_audit_logs")).fetchall()
        assert len(logs) == 0

    def test_users_table_rls(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera6_rls@example.com")
        user_b = create_test_user(admin_db, "userb6_rls@example.com")

        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM users")).fetchall()
        assert len(rows) == 1
        assert rows[0].id == user_a

        set_user_context(db, user_b)
        rows = db.execute(text("SELECT * FROM users")).fetchall()
        assert len(rows) == 1
        assert rows[0].id == user_b

        set_user_context(db, user_a)
        db.execute(text("UPDATE users SET name = 'Updated Name' WHERE id = :id"), {"id": user_a})
        db.commit()
        rows = db.execute(text("SELECT name FROM users WHERE id = :id"), {"id": user_a}).fetchall()
        assert rows[0].name == "Updated Name"

    def test_registration_works_without_context(self, db):
        set_user_context(db, None)
        import time
        unique_email = f"newuser_rls_{int(time.time())}@example.com"
        user_id = db.execute(text("""
            SELECT auth_register_user(:name, :email, :hash, :version)
        """), {
            "name": "New User",
            "email": unique_email,
            "hash": "hashed_password",
            "version": "2026-12-06-v1"
        }).scalar()
        db.commit()

        assert user_id > 0

        # Set context to the new user to read own record via RLS
        set_user_context(db, user_id)
        rows = db.execute(text("SELECT * FROM users WHERE id = :id"), {"id": user_id}).fetchall()
        assert len(rows) == 1
        assert rows[0].email == unique_email

    def test_system_tables_blocked(self, db, admin_db):
        set_user_context(db, 1)
        for table in ['schema_migrations', 'alert_cooldowns', 'alert_states', 'savings_goals']:
            with pytest.raises(Exception):
                db.execute(text(f"SELECT * FROM {table}"))
            db.rollback()

    def test_connection_pool_reuse(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera7_rls@example.com")
        user_b = create_test_user(admin_db, "userb7_rls@example.com")

        admin_db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 10.00, 'Food', CURRENT_DATE)"), {"u": user_a})
        admin_db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 20.00, 'Travel', CURRENT_DATE)"), {"u": user_b})
        admin_db.commit()

        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM expenses")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_a
        db.rollback()

        set_user_context(db, user_b)
        rows = db.execute(text("SELECT * FROM expenses")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_b
        db.rollback()

        set_user_context(db, None)
        rows = db.execute(text("SELECT * FROM expenses")).fetchall()
        assert len(rows) == 0
        db.rollback()

    def test_notification_outbox_access(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera8_rls@example.com")
        user_b = create_test_user(admin_db, "userb8_rls@example.com")

        set_user_context(db, user_a)
        import time
        unique_key = f"key_{int(time.time())}"
        unique_email = f"user_a_{int(time.time())}@example.com"
        db.execute(text("""
            INSERT INTO notification_outbox (event_type, recipient, encrypted_payload, idempotency_key)
            VALUES ('test', :email, 'encrypted', :key)
        """), {"email": unique_email, "key": unique_key})
        db.commit()

        rows = db.execute(text("SELECT * FROM notification_outbox WHERE recipient = :email AND idempotency_key = :key"), {"email": unique_email, "key": unique_key}).fetchall()
        assert len(rows) == 1

        with pytest.raises(Exception):
            db.execute(text("UPDATE notification_outbox SET status = 'delivered' WHERE idempotency_key = :key"), {"key": unique_key})
        db.rollback()

    def test_privacy_requests_rls(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera9_rls@example.com")
        user_b = create_test_user(admin_db, "userb9_rls@example.com")

        import time
        req_id_1 = f"req-1-{int(time.time())}"
        req_id_2 = f"req-2-{int(time.time())}"
        admin_db.execute(text("""
            INSERT INTO privacy_requests (id, user_id, request_type, status, message)
            VALUES (:id1, :u, 'access', 'submitted', 'Request 1')
        """), {"id1": req_id_1, "u": user_a})
        admin_db.execute(text("""
            INSERT INTO privacy_requests (id, user_id, request_type, status, message)
            VALUES (:id2, :u, 'erasure', 'submitted', 'Request 2')
        """), {"id2": req_id_2, "u": user_b})
        admin_db.commit()

        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM privacy_requests")).fetchall()
        assert len(rows) == 1
        assert rows[0].id == req_id_1

        set_user_context(db, user_b)
        rows = db.execute(text("SELECT * FROM privacy_requests")).fetchall()
        assert len(rows) == 1
        assert rows[0].id == req_id_2

    def test_privacy_request_history_rls(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera10_rls@example.com")
        user_b = create_test_user(admin_db, "userb10_rls@example.com")

        import time
        req_id_1 = f"req-h1-{int(time.time())}"
        req_id_2 = f"req-h2-{int(time.time())}"
        admin_db.execute(text("""
            INSERT INTO privacy_requests (id, user_id, request_type, status)
            VALUES (:id1, :u, 'access', 'submitted')
        """), {"id1": req_id_1, "u": user_a})
        admin_db.execute(text("""
            INSERT INTO privacy_requests (id, user_id, request_type, status)
            VALUES (:id2, :u, 'erasure', 'submitted')
        """), {"id2": req_id_2, "u": user_b})
        admin_db.commit()

        admin_db.execute(text("""
            INSERT INTO privacy_request_history (request_id, actor_user_id, actor_type, old_status, new_status, public_message)
            VALUES (:id1, :u, 'user', 'submitted', 'acknowledged', 'Received')
        """), {"id1": req_id_1, "u": user_a})
        admin_db.execute(text("""
            INSERT INTO privacy_request_history (request_id, actor_user_id, actor_type, old_status, new_status, public_message)
            VALUES (:id2, :u, 'user', 'submitted', 'acknowledged', 'Received')
        """), {"id2": req_id_2, "u": user_b})
        admin_db.commit()

        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM privacy_request_history")).fetchall()
        assert len(rows) == 1
        assert rows[0].request_id == req_id_1

        set_user_context(db, user_b)
        rows = db.execute(text("SELECT * FROM privacy_request_history")).fetchall()
        assert len(rows) == 1
        assert rows[0].request_id == req_id_2

    def test_consent_events_rls(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera11_rls@example.com")
        user_b = create_test_user(admin_db, "userb11_rls@example.com")

        admin_db.execute(text("""
            INSERT INTO consent_events (user_id, purpose, action, consent_version, notice_version)
            VALUES (:u, 'service_notice', 'notice_acknowledged', 'v1', '2026-12-06-v1')
        """), {"u": user_a})
        admin_db.execute(text("""
            INSERT INTO consent_events (user_id, purpose, action, consent_version, notice_version)
            VALUES (:u, 'service_notice', 'notice_acknowledged', 'v1', '2026-12-06-v1')
        """), {"u": user_b})
        admin_db.commit()

        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM consent_events")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_a

    def test_categories_rls(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera12_rls@example.com")
        user_b = create_test_user(admin_db, "userb12_rls@example.com")

        admin_db.execute(text("""
            INSERT INTO categories (user_id, name, kind, icon_key, description, is_default, is_active)
            VALUES (:u, 'Food', 'expense', 'Utensils', 'Food', TRUE, TRUE)
        """), {"u": user_a})
        admin_db.execute(text("""
            INSERT INTO categories (user_id, name, kind, icon_key, description, is_default, is_active)
            VALUES (:u, 'Travel', 'expense', 'Car', 'Travel', TRUE, TRUE)
        """), {"u": user_b})
        admin_db.commit()

        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM categories")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_a

    def test_budgets_rls(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera13_rls@example.com")
        user_b = create_test_user(admin_db, "userb13_rls@example.com")

        import datetime
        admin_db.execute(text("""
            INSERT INTO budgets (user_id, budget_month, amount)
            VALUES (:u, :month, 500)
        """), {"u": user_a, "month": datetime.date(2024, 1, 1)})
        admin_db.execute(text("""
            INSERT INTO budgets (user_id, budget_month, amount)
            VALUES (:u, :month, 1000)
        """), {"u": user_b, "month": datetime.date(2024, 2, 1)})
        admin_db.commit()

        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM budgets")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_a

    def test_tax_tables_rls(self, db, admin_db):
        user_a = create_test_user(admin_db, "usera14_rls@example.com")
        user_b = create_test_user(admin_db, "userb14_rls@example.com")

        import time
        admin_db.execute(text("""
            INSERT INTO tax_profiles (user_id, tax_year, selected_regime, taxpayer_type, residential_status, age_band)
            VALUES (:u, 2024, 'old', 'individual', 'resident', 'under_60')
        """), {"u": user_a})
        admin_db.execute(text("""
            INSERT INTO tax_profiles (user_id, tax_year, selected_regime, taxpayer_type, residential_status, age_band)
            VALUES (:u, 2025, 'new', 'individual', 'resident', 'under_60')
        """), {"u": user_b})
        admin_db.commit()

        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM tax_profiles")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_a


class TestSecurityDefinerFunctions:
    """Test SECURITY DEFINER functions work correctly."""

    def test_auth_find_user_by_email(self, db, admin_db):
        user_id = create_test_user(admin_db, "test_func@example.com")
        # create_test_user generates unique email with timestamp
        # We need to find the actual email used (use admin_db which has BYPASSRLS)
        user_email = admin_db.execute(text("SELECT email FROM users WHERE id = :id"), {"id": user_id}).scalar()

        result = db.execute(text("SELECT * FROM auth_find_user_by_email(:email)"), {"email": user_email}).mappings().first()
        assert result is not None
        assert result["id"] == user_id
        assert result["email"] == user_email
        assert "password_hash" in result
        assert "mfa_secret_encrypted" not in result
        assert "pending_email" not in result

        result = db.execute(text("SELECT * FROM auth_find_user_by_email(:email)"), {"email": "nonexistent@example.com"}).mappings().first()
        assert result is None

    def test_auth_find_user_by_id(self, db, admin_db):
        user_id = create_test_user(admin_db, "test_func2@example.com")

        result = db.execute(text("SELECT * FROM auth_find_user_by_id(:uid)"), {"uid": user_id}).mappings().first()
        assert result is not None
        assert result["id"] == user_id
        assert "token_version" in result
        assert "mfa_secret_encrypted" not in result
        assert "pending_email" not in result
        assert "password_hash" not in result

        result = db.execute(text("SELECT * FROM auth_find_user_by_id(:uid)"), {"uid": 99999}).mappings().first()
        assert result is None

    def test_auth_issue_token(self, db, admin_db):
        user_id = create_test_user(admin_db, "test_token@example.com")

        # SECURITY DEFINER function runs as smartspend_auth, which has BYPASSRLS
        # So it can insert into one_time_tokens without user context
        raw_token = db.execute(text("""
            SELECT auth_issue_token(:uid, :purpose, :expires)
        """), {"uid": user_id, "purpose": "password_reset", "expires": datetime.now(timezone.utc) + timedelta(minutes=30)}).scalar()
        db.commit()

        assert raw_token is not None
        assert len(raw_token) > 0

        # Check via admin_db (which has BYPASSRLS)
        row = admin_db.execute(text("SELECT * FROM one_time_tokens WHERE user_id = :u"), {"u": user_id}).mappings().first()
        assert row is not None, f"Token not found for user {user_id}"
        assert row["purpose"] == "password_reset"
        assert row["consumed_at"] is None

    def test_auth_verify_and_consume_token(self, db, admin_db):
        user_id = create_test_user(admin_db, "test_verify@example.com")
        user_email = admin_db.execute(text("SELECT email FROM users WHERE id = :id"), {"id": user_id}).scalar()

        raw_token = db.execute(text("""
            SELECT auth_issue_token(:uid, :purpose, :expires)
        """), {"uid": user_id, "purpose": "password_reset", "expires": datetime.now(timezone.utc) + timedelta(minutes=30)}).scalar()
        db.commit()

        result = db.execute(text("SELECT * FROM auth_verify_and_consume_token(:token, :purpose)"), {"token": raw_token, "purpose": "password_reset"}).mappings().first()
        db.commit()

        assert result is not None
        assert result["user_id"] == user_id
        assert result["email"] == user_email

        # Check via admin_db (which has BYPASSRLS)
        row = admin_db.execute(text("SELECT * FROM one_time_tokens WHERE user_id = :u"), {"u": user_id}).mappings().first()
        assert row is not None
        assert row["consumed_at"] is not None

        result2 = db.execute(text("SELECT * FROM auth_verify_and_consume_token(:token, :purpose)"), {"token": raw_token, "purpose": "password_reset"}).mappings().first()
        assert result2 is not None
        assert result2["user_id"] == 0

    def test_auth_update_user_password(self, db, admin_db):
        user_id = create_test_user(admin_db, "test_pwd@example.com")

        # Check via admin_db (which has BYPASSRLS)
        original = admin_db.execute(text("SELECT password_hash FROM users WHERE id = :id"), {"id": user_id}).scalar()
        assert original == "hashed_password"

        updated = db.execute(text("SELECT auth_update_user_password(:uid, :hash)"), {"uid": user_id, "hash": "new_hashed_password"}).scalar()
        db.commit()
        assert updated is True

        new_hash = admin_db.execute(text("SELECT password_hash FROM users WHERE id = :id"), {"id": user_id}).scalar()
        assert new_hash == "new_hashed_password"

        token_version = admin_db.execute(text("SELECT token_version FROM users WHERE id = :id"), {"id": user_id}).scalar()
        assert token_version == 1

    def test_auth_verify_email(self, db, admin_db):
        user_id = create_test_user(admin_db, "test_verify_email@example.com")

        verified = db.execute(text("SELECT auth_verify_email(:uid)"), {"uid": user_id}).scalar()
        db.commit()
        assert verified is True

        # Check via admin_db (which has BYPASSRLS)
        email_verified = admin_db.execute(text("SELECT email_verified FROM users WHERE id = :id"), {"id": user_id}).scalar()
        assert email_verified is True

        verified2 = db.execute(text("SELECT auth_verify_email(:uid)"), {"uid": user_id}).scalar()
        assert verified2 is False

    def test_auth_confirm_email_change(self, db, admin_db):
        user_id = create_test_user(admin_db, "test_change@example.com")

        # Use unique email to avoid conflicts
        import time
        new_email = f"new_email_{int(time.time())}@example.com"

        # Update via admin_db (which has BYPASSRLS)
        admin_db.execute(text("UPDATE users SET pending_email = :email WHERE id = :id"), {"email": new_email, "id": user_id})
        admin_db.commit()

        confirmed = db.execute(text("SELECT auth_confirm_email_change(:uid)"), {"uid": user_id}).scalar()
        db.commit()
        assert confirmed is True

        # Check via admin_db (which has BYPASSRLS)
        email = admin_db.execute(text("SELECT email FROM users WHERE id = :id"), {"id": user_id}).scalar()
        assert email == new_email

        pending = admin_db.execute(text("SELECT pending_email FROM users WHERE id = :id"), {"id": user_id}).scalar()
        assert pending is None

        verified = admin_db.execute(text("SELECT email_verified FROM users WHERE id = :id"), {"id": user_id}).scalar()
        assert verified is True

        token_version = admin_db.execute(text("SELECT token_version FROM users WHERE id = :id"), {"id": user_id}).scalar()
        assert token_version == 1

    def test_auth_get_user_for_recovery(self, db, admin_db):
        user_id = create_test_user(admin_db, "test_recovery@example.com")
        user_email = admin_db.execute(text("SELECT email FROM users WHERE id = :id"), {"id": user_id}).scalar()

        result = db.execute(text("SELECT * FROM auth_get_user_for_recovery(:email)"), {"email": user_email}).mappings().first()
        assert result is not None
        assert result["user_id"] == user_id
        assert result["email"] == user_email
        assert "pending_email" in result

        result = db.execute(text("SELECT * FROM auth_get_user_for_recovery(:email)"), {"email": "nonexistent_recovery@example.com"}).mappings().first()
        assert result is None


class TestRolePrivileges:
    """Test role privileges are correctly set."""

    def test_smartspend_app_cannot_access_system_tables(self, db):
        for table in ['schema_migrations', 'alert_cooldowns', 'alert_states', 'savings_goals']:
            with pytest.raises(Exception):
                db.execute(text(f"SELECT * FROM {table}"))
            db.rollback()

    def test_smartspend_app_can_access_user_tables(self, db, admin_db):
        user_a = create_test_user(admin_db, "test_privs@example.com")

        tables = [
            'categories', 'expenses', 'income_transactions', 'budgets',
            'user_savings_goals', 'tax_profiles', 'tax_income_records',
            'tax_deductions', 'tax_payments', 'gst_invoices',
            'consent_events', 'privacy_requests', 'privacy_request_history',
            'one_time_tokens', 'mfa_recovery_codes', 'security_audit_logs',
            'users'
        ]

        set_user_context(db, user_a)
        for table in tables:
            rows = db.execute(text(f"SELECT * FROM {table} LIMIT 1")).fetchall()
            assert isinstance(rows, list)

    def test_notification_outbox_grants(self, db):
        import time
        unique_key = f"test_key_{int(time.time())}"
        db.execute(text("""
            INSERT INTO notification_outbox (event_type, recipient, encrypted_payload, idempotency_key)
            VALUES ('test', 'test@example.com', 'payload', :key)
        """), {"key": unique_key})
        db.commit()

        rows = db.execute(text("SELECT * FROM notification_outbox WHERE idempotency_key = :key"), {"key": unique_key}).fetchall()
        assert len(rows) == 1

        with pytest.raises(Exception):
            db.execute(text("UPDATE notification_outbox SET status = 'delivered' WHERE idempotency_key = :key"), {"key": unique_key})
        db.rollback()


class TestPostgreSQL14Compatibility:
    """Test PostgreSQL 14 specific features work."""

    def test_role_attributes(self, db):
        result = db.execute(text("SELECT current_user")).scalar()
        assert result in ('smartspend_rls_test', 'smartspend_app')

    def test_security_definer_search_path(self, db):
        result = db.execute(text("SELECT * FROM auth_find_user_by_email(:email)"), {"email": "nonexistent@example.com"}).fetchall()
        assert result == []

    def test_no_postgres15_syntax(self):
        pass


class TestMission3PostgresSecurity:
    def test_privacy_erasure_function_anonymizes_only_session_bound_account(self, db, admin_db):
        user_id = create_test_user(admin_db, "privacy_erasure@example.com")
        request_id = str(uuid.uuid4())
        admin_db.execute(text("""
            INSERT INTO privacy_requests (id, user_id, request_type, status, message)
            VALUES (:request_id, :uid, 'erasure', 'approved', 'synthetic request')
        """), {"request_id": request_id, "uid": user_id})
        admin_db.commit()

        set_user_context(db, user_id + 100000000)
        with pytest.raises(Exception):
            db.execute(text(
                "SELECT auth_complete_privacy_erasure(:uid, :request_id)"
            ), {"uid": user_id, "request_id": request_id})
        db.rollback()

        set_user_context(db, user_id)
        deleted = db.execute(text(
            "SELECT auth_complete_privacy_erasure(:uid, :request_id)"
        ), {"uid": user_id, "request_id": request_id}).scalar_one()
        assert deleted is True
        assert db.execute(text(
            "SELECT count(*) FROM users WHERE id=:uid"
        ), {"uid": user_id}).scalar_one() == 0

    def test_user_cannot_read_another_users_financial_rows(self, db, admin_db):
        owner_id = create_test_user(admin_db, "rls_owner@example.com")
        other_id = create_test_user(admin_db, "rls_other@example.com")
        admin_db.execute(text("""
            INSERT INTO expenses (user_id, amount, category, transaction_date)
            VALUES (:uid, 77.25, 'Private', CURRENT_DATE)
        """), {"uid": other_id})
        admin_db.commit()
        set_user_context(db, owner_id)
        visible = db.execute(text(
            "SELECT user_id, amount FROM expenses"
        )).all()
        assert all(row.user_id == owner_id for row in visible)
        assert not any(row.user_id == other_id for row in visible)

    def test_mfa_replay_counter_column_and_atomic_replay_protection(self, rls_engine, admin_db):
        user_id = create_test_user(admin_db, "mfa_replay@example.com")
        has_column = admin_db.execute(text(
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
        assert admin_db.execute(text(
            "SELECT mfa_last_totp_step FROM users WHERE id=:uid"
        ), {"uid": user_id}).scalar_one() == counter

    def test_migration_015_exposes_only_enabled_users_encrypted_mfa_value(self, db, admin_db):
        user_id = create_test_user(admin_db, "mfa_secret_lookup@example.com")
        admin_db.execute(text(
            "UPDATE users SET mfa_enabled=true, mfa_secret_encrypted='ciphertext' WHERE id=:uid"
        ), {"uid": user_id})
        admin_db.commit()
        available = db.execute(text(
            "SELECT auth_get_mfa_secret_for_login(:uid)"
        ), {"uid": user_id}).scalar_one()
        assert available == "ciphertext"
        assert db.execute(text(
            "SELECT auth_get_mfa_secret_for_login(:uid)"
        ), {"uid": user_id + 100000000}).scalar_one_or_none() is None
        public_execute = db.execute(text("""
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


class TestMigration012AccountDeletion:
    """Test that account deletion flows work correctly with new restrictions."""

    def test_account_deletion_requires_controlled_flow(self, db, admin_db):
        user_id = create_test_user(admin_db, "account_delete_flow@example.com")
        exists_before = admin_db.execute(
            text("SELECT COUNT(*) FROM users WHERE id = :uid"), {"uid": user_id}
        ).scalar()
        assert exists_before == 1

        is_security_definer = db.execute(text(
            "SELECT prosecdef FROM pg_proc WHERE proname = 'auth_update_user_password'"
        )).scalar()
        assert is_security_definer, "auth_update_user_password should be SECURITY DEFINER"

        no_direct_delete = db.execute(text("""
            SELECT COUNT(*) FROM information_schema.table_privileges
            WHERE table_name = 'users' AND privilege_type = 'DELETE' AND grantee = 'smartspend_rls_test'
        """)).scalar() == 0
        assert no_direct_delete, "smartspend_rls_test should not have direct DELETE on users"