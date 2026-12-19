import os

import json
import unittest
from datetime import date
from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth import RegisterRequest, hash_password, register
from app.category_api import TransactionCreate, create_transaction, list_categories

# CRITICAL: Set environment variables BEFORE importing backend.app modules.
# The database engine and application are initialized at import time, so
# DATABASE_URL must be set before importing database.py or main.py.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///:memory:privacy_api.db"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""

from app.database import Base
from app.finance_api import BudgetWrite, SavingsGoalWrite, save_current_budget, save_savings_goal
from app.main import app
from app.models.privacy import ConsentEvent, PrivacyRequest
from app.models import transaction as transaction_models  # noqa: F401
from app.models import finance as finance_models, tax as tax_models, user as user_models  # noqa: F401
from app.models.user import User
from app.rate_limiting import rate_limiter
from app.privacy_api import (
    ConsentChoice,
    DeleteAccountRequest,
    PrivacyRequestCreate,
    ProfileUpdate,
    PrivacyRequestUpdate,
    require_privacy_admin,
    _csv_safe,
    correct_profile,
    create_privacy_request,
    admin_update_privacy_request,
    data_inventory,
    erase_account,
    export_personal_data,
    get_consents,
    list_privacy_requests,
    set_optional_analytics_consent,
)


class PrivacyApiTests(unittest.TestCase):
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

    def test_signup_records_notice_acknowledgement_not_optional_consent(self):
        events = self.db.query(ConsentEvent).filter(ConsentEvent.user_id == self.user_a.id).all()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].purpose, "service_notice")
        self.assertEqual(events[0].action, "notice_acknowledged")
        self.assertEqual(events[0].notice_version, "2026-12-06-v1")
        self.assertFalse(get_consents(self.db, self.user_a)["choices"]["optional_analytics"])

        with self.assertRaises(ValidationError):
            RegisterRequest(name="New User", email="new@example.test", password="Safe-Password-123!")

    def test_optional_analytics_consent_is_append_only_and_withdrawable(self):
        set_optional_analytics_consent(ConsentChoice(granted=True), self.db, self.user_a)
        self.assertTrue(get_consents(self.db, self.user_a)["choices"]["optional_analytics"])
        set_optional_analytics_consent(ConsentChoice(granted=False), self.db, self.user_a)
        result = get_consents(self.db, self.user_a)
        self.assertFalse(result["choices"]["optional_analytics"])
        self.assertEqual([row["action"] for row in result["history"][:2]], ["withdrawn", "granted"])

    def test_profile_correction_and_privacy_requests_are_scoped(self):
        updated = correct_profile(ProfileUpdate(name="Corrected Name", monthly_income="1200.00"), self.db, self.user_a)
        self.assertEqual(updated["name"], "Corrected Name")
        self.assertEqual(self.user_b.name, "Second User")

        request = create_privacy_request(
            PrivacyRequestCreate(request_type="correction", message="Please correct my account details."),
            self.db,
            self.user_a,
        )
        self.assertEqual(request["status"], "submitted")
        self.assertEqual(request["history"][0]["status"], "submitted")
        self.assertEqual(len(list_privacy_requests(self.db, self.user_a)), 1)
        self.assertEqual(list_privacy_requests(self.db, self.user_b), [])

    def test_privacy_operator_requires_explicit_role_and_transitions_are_audited(self):
        request = create_privacy_request(
            PrivacyRequestCreate(request_type="access", message="Please provide my saved account data."),
            self.db, self.user_a,
        )
        with self.assertRaises(HTTPException) as denied:
            require_privacy_admin(self.user_b)
        self.assertEqual(denied.exception.status_code, 403)
        self.user_b.is_privacy_admin = True
        self.db.commit()
        with self.assertRaises(HTTPException) as invalid:
            admin_update_privacy_request(request["id"], PrivacyRequestUpdate(status="rejected", public_message="Denied"), self.db, self.user_b)
        self.assertEqual(invalid.exception.status_code, 409)
        result = admin_update_privacy_request(request["id"], PrivacyRequestUpdate(status="acknowledged", public_message="We received your request."), self.db, self.user_b)
        self.assertEqual(result["status"], "acknowledged")
        self.assertEqual(list_privacy_requests(self.db, self.user_a)[0]["history"][-1]["message"], "We received your request.")
        self.assertNotIn("staff_note", list_privacy_requests(self.db, self.user_a)[0]["history"][-1])

    def test_export_contains_only_callers_data_and_never_password_hash(self):
        category = next(row for row in list_categories("expense", self.db, self.user_a) if row["name"] == "Food")
        create_transaction(
            TransactionCreate(kind="expense", category_id=category["id"], amount="25.00", description="Lunch", transaction_date=date.today()),
            self.db,
            self.user_a,
        )
        save_current_budget(BudgetWrite(amount="400.00"), self.db, self.user_a)
        save_savings_goal(SavingsGoalWrite(name="Trip", target="1000.00", saved="200.00"), self.db, self.user_a)

        response = export_personal_data("json", self.db, self.user_a)
        body = json.loads(response.body)
        self.assertEqual(body["profile"]["email"], "first@example.test")
        self.assertEqual(len(body["transactions"]["expenses"]), 1)
        self.assertEqual(body["transactions"]["expenses"][0]["description"], "Lunch")
        self.assertEqual(body["budgets"][0]["amount"], 400)
        self.assertEqual(body["savings_goals"][0]["name"], "Trip")
        self.assertNotIn("password_hash", response.body.decode())
        self.assertNotIn("Safe-Password-123!", response.body.decode())

        other_export = json.loads(export_personal_data("json", self.db, self.user_b).body)
        self.assertEqual(other_export["transactions"]["expenses"], [])

    def test_inventory_counts_only_the_authenticated_users_rows(self):
        category = next(row for row in list_categories("expense", self.db, self.user_a) if row["name"] == "Food")
        create_transaction(
            TransactionCreate(kind="expense", category_id=category["id"], amount="25.00", description="Lunch", transaction_date=date.today()),
            self.db,
            self.user_a,
        )
        inventory_a = data_inventory(self.db, self.user_a)
        inventory_b = data_inventory(self.db, self.user_b)
        counts_a = {row["category"]: row["records"] for row in inventory_a["record_categories"]}
        counts_b = {row["category"]: row["records"] for row in inventory_b["record_categories"]}
        self.assertEqual(counts_a["expenses"], 1)
        self.assertEqual(counts_b["expenses"], 0)
        self.assertFalse(inventory_a["ai_provider_data_sharing"])

    def test_account_erasure_requires_password_and_removes_only_its_financial_records(self):
        category_a = next(row for row in list_categories("expense", self.db, self.user_a) if row["name"] == "Food")
        category_b = next(row for row in list_categories("expense", self.db, self.user_b) if row["name"] == "Food")
        create_transaction(
            TransactionCreate(kind="expense", category_id=category_a["id"], amount="25.00", description="User A", transaction_date=date.today()),
            self.db,
            self.user_a,
        )
        create_transaction(
            TransactionCreate(kind="expense", category_id=category_b["id"], amount="50.00", description="User B", transaction_date=date.today()),
            self.db,
            self.user_b,
        )
        save_current_budget(BudgetWrite(amount="400.00"), self.db, self.user_a)
        save_savings_goal(SavingsGoalWrite(name="Trip", target="1000.00", saved="200.00"), self.db, self.user_a)
        self.user_a.password_hash = hash_password("Safe-Password-123!")
        self.db.commit()
        token_like_user = self.db.query(User).filter(User.id == self.user_a.id).one()

        with self.assertRaises(HTTPException) as denied:
            erase_account(DeleteAccountRequest(password="incorrect-password"), self.db, token_like_user)
        self.assertEqual(denied.exception.status_code, 403)
        self.assertIsNotNone(self.db.query(User).filter(User.id == self.user_a.id).first())

        receipt = erase_account(DeleteAccountRequest(password="Safe-Password-123!"), self.db, token_like_user)
        self.assertEqual(receipt["status"], "completed")
        self.assertIsNone(self.db.query(User).filter(User.id == self.user_a.id).first())
        self.assertIsNotNone(self.db.query(User).filter(User.id == self.user_b.id).first())
        self.assertEqual(self.db.execute(__import__("sqlalchemy").text("SELECT COUNT(*) FROM expenses WHERE user_id=:uid"), {"uid": self.user_a.id}).scalar_one(), 0)
        self.assertEqual(self.db.execute(__import__("sqlalchemy").text("SELECT COUNT(*) FROM expenses WHERE user_id=:uid"), {"uid": self.user_b.id}).scalar_one(), 1)
        tombstone = self.db.query(PrivacyRequest).filter(PrivacyRequest.id == receipt["request_id"]).one()
        self.assertEqual(tombstone.status, "completed")
        self.assertIsNone(tombstone.user_id)
        self.assertIsNone(tombstone.message)

    def test_csv_formula_cells_are_neutralized(self):
        self.assertEqual(_csv_safe("=1+1"), "'=1+1")
        self.assertEqual(_csv_safe("@SUM(A1:A2)"), "'@SUM(A1:A2)")

    def test_new_privacy_routes_require_authenticated_user(self):
        protected = {"/privacy/data", "/privacy/export", "/privacy/consents", "/privacy/profile", "/privacy/requests", "/privacy/account"}
        for route in app.routes:
            if getattr(route, "path", None) in protected:
                dependencies = route.dependant.dependencies
                self.assertTrue(any(dependency.call.__name__ == "get_current_user" for dependency in dependencies), route.path)


if __name__ == "__main__":
    unittest.main()

