"""Regression tests for password-verified flows with a stripped-hash user.

On PostgreSQL, get_current_user() returns a transient User whose
password_hash is deliberately empty (auth_find_user_by_id does not
expose hashes). These tests reproduce that shape on SQLite: a transient
User copy with password_hash="" must still be able to re-verify the
current password (via get_stored_password_hash) and any mutations must
persist. They also cover TOTP replay protection.
"""

import os

# NOTE: deliberately no module-level DATABASE_URL assignment here.
# tests/conftest.py pins the shared app environment before any app
# import; overriding DATABASE_URL at module import time can hijack
# the process-wide app engine when this file is collected first.
# These tests use their own in-memory engine explicitly.

import time
import unittest

from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app.auth import RegisterRequest, register
from app.database import Base
from app.models import finance as finance_models  # noqa: F401
from app.models import privacy as privacy_models  # noqa: F401
from app.models import tax as tax_models  # noqa: F401
from app.models import transaction as transaction_models  # noqa: F401
from app.models import user as user_models  # noqa: F401
from app.models.user import User
from app.rate_limiting import rate_limiter
from app.account_recovery import EmailChangeRequest, request_email_change
from app.mfa import (
    MfaDisableRequest,
    _mfa_fernet,
    _totp_at,
    _consume_totp_step,
    disable_mfa,
    generate_totp_secret,
    verify_user_mfa_factor,
)
from app.privacy_api import DeleteAccountRequest, erase_account


def _request():
    return Request({
        "type": "http", "method": "POST", "path": "/",
        "headers": [], "query_string": b"",
        "server": ("test", 80), "client": ("127.0.0.1", 1), "scheme": "http",
    })


class PasswordVerifiedFlowTests(unittest.TestCase):
    def setUp(self):
        self._saved_mfa_key = os.environ.get("MFA_ENCRYPTION_KEY")
        os.environ["MFA_ENCRYPTION_KEY"] = Fernet.generate_key().decode("ascii")
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        rate_limiter.clear_for_tests()
        register(
            RegisterRequest(
                name="Flow User",
                email="flow@example.test",
                password="Safe-Password-123!",
                privacy_notice_version="2026-12-06-v1",
            ),
            self.db,
        )
        self.real_user = self.db.query(User).filter(User.email == "flow@example.test").one()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        if self._saved_mfa_key is None:
            os.environ.pop("MFA_ENCRYPTION_KEY", None)
        else:
            os.environ["MFA_ENCRYPTION_KEY"] = self._saved_mfa_key

    def stripped_user(self):
        """Transient copy mirroring the PostgreSQL get_current_user shape."""
        real = self.db.query(User).filter(User.id == self.real_user.id).one()
        return User(
            id=real.id,
            name=real.name,
            email=real.email,
            password_hash="",
            monthly_income=real.monthly_income,
            token_version=real.token_version,
            email_verified=real.email_verified,
            is_privacy_admin=real.is_privacy_admin,
            mfa_enabled=real.mfa_enabled,
            mfa_secret_encrypted=real.mfa_secret_encrypted,
            pending_email=real.pending_email,
        )

    def test_erase_account_with_stripped_user(self):
        uid = self.real_user.id
        stripped = self.stripped_user()
        with self.assertRaises(HTTPException) as denied:
            erase_account(DeleteAccountRequest(password="incorrect-password"), self.db, stripped)
        self.assertEqual(denied.exception.status_code, 403)
        self.assertIsNotNone(self.db.query(User).filter(User.id == uid).first())

        receipt = erase_account(DeleteAccountRequest(password="Safe-Password-123!"), self.db, stripped)
        self.assertEqual(receipt["status"], "completed")
        self.assertIsNone(self.db.query(User).filter(User.id == uid).first())

    def _enable_mfa(self):
        secret_b32 = generate_totp_secret()
        real = self.db.query(User).filter(User.id == self.real_user.id).one()
        real.mfa_secret_encrypted = _mfa_fernet().encrypt(secret_b32.encode("ascii")).decode("ascii")
        real.mfa_enabled = True
        self.db.commit()
        return secret_b32

    def test_disable_mfa_with_stripped_user_persists(self):
        secret_b32 = self._enable_mfa()
        old_version = self.db.query(User).filter(User.id == self.real_user.id).one().token_version
        code = _totp_at(secret_b32, int(time.time()) // 30)
        result = disable_mfa(
            MfaDisableRequest(current_password="Safe-Password-123!", code=code),
            _request(),
            self.db,
            self.stripped_user(),
        )
        self.assertFalse(result["mfa_enabled"])
        fresh = self.db.query(User).filter(User.id == self.real_user.id).one()
        self.assertFalse(fresh.mfa_enabled)
        self.assertIsNone(fresh.mfa_secret_encrypted)
        self.assertEqual(fresh.token_version, old_version + 1)

    def test_email_change_with_stripped_user_persists_pending(self):
        request_email_change(
            EmailChangeRequest(email="new-flow@example.test", current_password="Safe-Password-123!"),
            _request(),
            self.db,
            self.stripped_user(),
        )
        fresh = self.db.query(User).filter(User.id == self.real_user.id).one()
        self.assertEqual(fresh.pending_email, "new-flow@example.test")

    def test_totp_code_cannot_be_replayed(self):
        secret_b32 = self._enable_mfa()
        counter = int(time.time()) // 30
        code = _totp_at(secret_b32, counter)
        real = self.db.query(User).filter(User.id == self.real_user.id).one()
        self.assertTrue(verify_user_mfa_factor(self.db, real, code))
        self.db.commit()
        # Same step again must be rejected as a replay.
        self.assertFalse(verify_user_mfa_factor(self.db, real, code))
        fresh = self.db.query(User).filter(User.id == self.real_user.id).one()
        self.assertEqual(fresh.mfa_last_totp_step, counter)

    def test_totp_persistence_failure_fails_closed(self):
        # A schema missing the replay column must reject authentication.
        bare = create_engine("sqlite://")
        with bare.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")
            connection.exec_driver_sql("INSERT INTO users(id) VALUES (1)")
        session = Session(bare)
        self.assertFalse(_consume_totp_step(session, 1, int(time.time()) // 30))
        session.close()
        bare.dispose()


if __name__ == "__main__":
    unittest.main()
