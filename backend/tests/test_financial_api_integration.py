import os

import unittest
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
from fastapi.routing import APIRoute
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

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

from app.category_api import (
    TransactionCreate,
    TransactionUpdate,
    category_summary,
    create_category,
    create_transaction,
    list_categories,
    list_transactions,
    update_transaction,
)

# CRITICAL: Set environment variables BEFORE importing backend.app modules.
# The database engine and application are initialized at import time, so
# DATABASE_URL must be set before importing database.py or main.py.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///:memory:financial_api_integration.db"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""

from app.database import Base
from app.finance_api import (
    BudgetWrite,
    SavingsGoalWrite,
    get_current_budget,
    get_savings_goal,
    save_current_budget,
    save_savings_goal,
)
from app.main import app
from app.models import finance, tax, transaction, user  # noqa: F401
from app.models.user import User
from app.rate_limiting import rate_limiter


class FinancialApiIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        rate_limiter.clear_for_tests()
        register(
            RegisterRequest(name="First User", email="first@example.test", password="Safe-Password-123!", privacy_notice_version="2026-12-06-v1"),
            self.db,
        )
        register(
            RegisterRequest(name="Second User", email="second@example.test", password="Safe-Password-123!", privacy_notice_version="2026-12-06-v1"),
            self.db,
        )
        self.user_a = self.db.query(User).filter_by(email="first@example.test").one()
        self.user_b = self.db.query(User).filter_by(email="second@example.test").one()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_account_flow_persists_and_isolates_records_and_logout_revokes_token(self):
        self.assertEqual(login(SimpleNamespace(username="FIRST@example.test", password="Safe-Password-123!"), self.db)["user"]["email"], "first@example.test")
        self.assertEqual(login(SimpleNamespace(username="second@example.test", password="Safe-Password-123!"), self.db)["user"]["email"], "second@example.test")
        token_a = create_access_token(self.user_a.id, self.user_a.token_version)
        token_b = create_access_token(self.user_b.id, self.user_b.token_version)
        self.assertEqual(get_current_user(token=token_a, db=self.db).id, self.user_a.id)

        expense_categories = list_categories("expense", self.db, self.user_a)
        income_categories = list_categories("income", self.db, self.user_a)
        food_id = next(row["id"] for row in expense_categories if row["name"] == "Food")
        salary_id = next(row["id"] for row in income_categories if row["name"] == "Salary")
        today = date.today()

        expense = create_transaction(
            TransactionCreate(kind="expense", category_id=food_id, amount="125.50", description="Lunch", transaction_date=today),
            self.db,
            self.user_a,
        )
        income = create_transaction(
            TransactionCreate(kind="income", category_id=salary_id, amount="2500.00", description="Pay", transaction_date=today),
            self.db,
            self.user_a,
        )
        self.assertEqual(expense["amount"], "125.50")
        self.assertEqual(income["amount"], "2500.00")

        save_current_budget(BudgetWrite(amount="1000.00"), self.db, self.user_a)
        save_savings_goal(SavingsGoalWrite(name="Trip", target="5000.00", saved="1200.00"), self.db, self.user_a)
        self.assertEqual(get_current_budget(self.db, self.user_a)["amount"], "1000.00")
        self.assertEqual(get_current_budget(self.db, self.user_b)["amount"], "0.00")
        self.assertEqual(get_savings_goal(self.db, self.user_a)["goal"]["name"], "Trip")
        self.assertIsNone(get_savings_goal(self.db, self.user_b)["goal"])

        self.assertEqual(list_transactions("expense", search=None, limit=50, offset=0, db=self.db, user=self.user_a)["total"], 1)
        self.assertEqual(list_transactions("expense", search=None, limit=50, offset=0, db=self.db, user=self.user_b)["total"], 0)
        summary = category_summary(food_id, self.db, self.user_a, today, today)
        self.assertEqual(summary["filtered_total"], "125.50")
        self.assertEqual(summary["filtered_count"], 1)
        with self.assertRaises(HTTPException) as denied:
            update_transaction("expense", expense["id"], TransactionUpdate(amount="1.00"), self.db, self.user_b)
        self.assertEqual(denied.exception.status_code, 404)

        logout(self.db, self.user_a)
        with self.assertRaises(HTTPException) as revoked:
            get_current_user(token=token_a, db=self.db)
        self.assertEqual(revoked.exception.status_code, 401)

        login(SimpleNamespace(username="first@example.test", password="Safe-Password-123!"), self.db)
        next_token = create_access_token(self.user_a.id, self.user_a.token_version)
        self.assertEqual(get_current_user(token=next_token, db=self.db).id, self.user_a.id)
        self.assertEqual(list_transactions("expense", search=None, limit=50, offset=0, db=self.db, user=self.user_a)["total"], 1)
        self.assertEqual(get_current_budget(self.db, self.user_a)["amount"], "1000.00")
        self.assertEqual(get_savings_goal(self.db, self.user_a)["goal"]["saved"], "1200.00")

    def test_tokens_with_invalid_signature_or_missing_claim_are_rejected(self):
        with self.assertRaises(HTTPException) as invalid:
            get_current_user(token="not-a-token", db=self.db)
        self.assertEqual(invalid.exception.status_code, 401)
        from datetime import datetime, timedelta, timezone
        legacy_token = jwt.encode(
            {"sub": str(self.user_a.id), "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
            SECRET_KEY,
            algorithm=ALGORITHM,
        )
        with self.assertRaises(HTTPException) as old:
            get_current_user(token=legacy_token, db=self.db)
        self.assertEqual(old.exception.status_code, 401)

    def test_all_live_financial_routes_require_verified_user_and_legacy_leaks_are_removed(self):
        legacy_paths = {"/expenses", "/dashboard", "/analytics", "/ai-insights", "/settings"}
        live_financial_prefixes = ("/categories", "/transactions", "/budgets", "/savings-goal", "/tax")
        for route in app.routes:
            if not isinstance(route, APIRoute):
                continue
            if route.path in legacy_paths:
                self.fail(f"Insecure legacy route is still registered: {route.path}")
            if route.path.startswith(live_financial_prefixes):
                dependencies = route.dependant.dependencies
                self.assertTrue(
                    any(dependency.call is get_current_user for dependency in dependencies),
                    f"Financial route is missing current-user authorization: {route.path}",
                )
            if route.path in {"/auth/me", "/auth/logout"}:
                self.assertTrue(
                    any(dependency.call is get_current_user for dependency in route.dependant.dependencies),
                    f"Authentication route is missing current-user authorization: {route.path}",
                )

    def test_login_attempts_are_rate_limited(self):
        request = SimpleNamespace(client=SimpleNamespace(host=f"test-{uuid4()}"))
        for _ in range(AUTH_RATE_LIMIT_PER_MINUTE):
            limit_login_attempts(request)
        with self.assertRaises(HTTPException) as limited:
            limit_login_attempts(request)
        self.assertEqual(limited.exception.status_code, 429)
        self.assertIn("Retry-After", limited.exception.headers)


if __name__ == "__main__":
    unittest.main()
