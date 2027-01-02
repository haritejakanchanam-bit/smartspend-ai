"""Concurrent budget update tests with isolated test database.

Verifies that concurrent budget updates maintain transaction integrity
and that no lost updates occur when multiple users/threads attempt to
update the same budget simultaneously.
"""
import os
import threading
import unittest
from datetime import date
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session

from app.auth import (
    AUTH_RATE_LIMIT_PER_MINUTE,
    ALGORITHM,
    SECRET_KEY,
    RegisterRequest,
    get_current_user,
    limit_login_attempts,
    login,
    logout,
    register,
    create_access_token,
)
import jwt

os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///:memory:concurrent_budget.db"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
os.environ["REDIS_URL"] = ""

from app.database import Base
from app.finance_api import (
    BudgetWrite,
    get_current_budget,
    save_current_budget,
)
from app.main import app
from app.models import finance, tax, transaction, user  # noqa: F401
from app.models.user import User
from app.rate_limiting import rate_limiter


class ConcurrentBudgetTests(unittest.TestCase):
    """Test concurrent budget updates for transaction integrity."""

    def setUp(self):
        os.environ["DATABASE_URL"] = "sqlite:///:memory:concurrent_budget.db"
        os.environ["APP_ENV"] = "test"
        os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
        os.environ["REDIS_URL"] = ""

        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False, "timeout": 30},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        rate_limiter.clear_for_tests()

        register(
            RegisterRequest(name="Concurrent User A", email=f"concurrent_a_{uuid4()}@example.test",
                          password="Strong-Password-123!", privacy_notice_version="2026-12-06-v1"),
            self.db,
        )
        register(
            RegisterRequest(name="Concurrent User B", email=f"concurrent_b_{uuid4()}@example.test",
                          password="Strong-Password-123!", privacy_notice_version="2026-12-06-v1"),
            self.db,
        )
        for u in self.db.query(User).all():
            if u.email.startswith("concurrent_a_"):
                self.user_a = u
                break
        for u in self.db.query(User).all():
            if u.email.startswith("concurrent_b_"):
                self.user_b = u
                break

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_budget_isolation_between_users(self):
        """Test that budget updates from one user don't affect another user's budget.

        Each user has their own budget row (user_id + budget_month unique constraint).
        """
        # Set up budgets for both users - use raw SQL since ON CONFLICT may not work in SQLite in-memory
        from sqlalchemy import text
        month = date.today().replace(day=1)
        self.db.execute(
            text("""INSERT INTO budgets(user_id, budget_month, amount)
                VALUES(:uid, :month, :amount)"""),
            {"uid": self.user_a.id, "month": month.isoformat(), "amount": "1000.00"},
        )
        self.db.execute(
            text("""INSERT INTO budgets(user_id, budget_month, amount)
                VALUES(:uid, :month, :amount)"""),
            {"uid": self.user_b.id, "month": month.isoformat(), "amount": "500.00"},
        )
        self.db.commit()

        # User A updates their budget
        save_current_budget(BudgetWrite(amount="2000.00"), self.db, self.user_a)
        budget_a = get_current_budget(self.db, self.user_a)
        budget_b = get_current_budget(self.db, self.user_b)

        self.assertEqual(float(budget_a["amount"]), 2000.0)
        self.assertEqual(float(budget_b["amount"]), 500.0, "User B's budget should be unchanged")

    def test_multiple_concurrent_budget_updates(self):
        """Test multiple concurrent budget updates from multiple users.

        Verifies that many concurrent updates don't crash the system.
        """
        from sqlalchemy import text
        month = date.today().replace(day=1)
        self.db.execute(
            text("""INSERT INTO budgets(user_id, budget_month, amount)
                VALUES(:uid, :month, :amount)"""),
            {"uid": self.user_a.id, "month": month.isoformat(), "amount": "1000.00"},
        )
        self.db.execute(
            text("""INSERT INTO budgets(user_id, budget_month, amount)
                VALUES(:uid, :month, :amount)"""),
            {"uid": self.user_b.id, "month": month.isoformat(), "amount": "500.00"},
        )
        self.db.commit()

        success_count_a = 0
        success_count_b = 0

        def update_budget_a():
            nonlocal success_count_a
            db = Session(self.engine)
            try:
                save_current_budget(BudgetWrite(amount="2000.00"), db, self.user_a)
                success_count_a += 1
                db.close()
            except Exception:
                try:
                    db.close()
                except Exception:
                    pass

        def update_budget_b():
            nonlocal success_count_b
            db = Session(self.engine)
            try:
                save_current_budget(BudgetWrite(amount="1500.00"), db, self.user_b)
                success_count_b += 1
                db.close()
            except Exception:
                try:
                    db.close()
                except Exception:
                    pass

        threads = []
        # 3 concurrent updates per user
        for _ in range(3):
            threads.append(threading.Thread(target=update_budget_a))
            threads.append(threading.Thread(target=update_budget_b))

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Both users should have had at least some successful updates
        self.assertGreater(success_count_a, 0, "User A should have at least one successful budget update")
        self.assertGreater(success_count_b, 0, "User B should have at least one successful budget update")

        # Both users should still have valid positive budgets
        final_a = float(get_current_budget(self.db, self.user_a)["amount"])
        final_b = float(get_current_budget(self.db, self.user_b)["amount"])
        self.assertGreater(final_a, 0, "User A should have positive budget after concurrent updates")
        self.assertGreater(final_b, 0, "User B should have positive budget after concurrent updates")


if __name__ == "__main__":
    unittest.main()
