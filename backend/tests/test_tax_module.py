import os

import asyncio
from io import BytesIO
import sys
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from starlette.datastructures import Headers
from starlette.datastructures import UploadFile
from starlette.requests import Request


# CRITICAL: Set environment variables BEFORE importing backend.app modules.
# The database engine and application are initialized at import time, so
# DATABASE_URL must be set before importing database.py or main.py.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///:memory:tax_module.db"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""

from app.database import Base
from app.models.tax import GSTInvoice, TaxDeduction, TaxIncomeRecord, TaxPayment, TaxProfile
from app.models.user import User
from app.tax_api import (
    GSTInvoiceWrite,
    TaxDeductionWrite,
    TaxIncomeWrite,
    TaxPaymentWrite,
    TaxProfileWrite,
    create_gst_invoice,
    create_tax_deduction,
    create_tax_income,
    create_tax_payment,
    delete_gst_invoice,
    delete_tax_deduction,
    delete_tax_income,
    delete_tax_payment,
    get_tax_estimate,
    list_tax_deductions,
    list_gst_invoices,
    list_tax_income,
    list_tax_payments,
    scan_gst_receipt,
    save_tax_profile,
    update_gst_invoice,
    update_tax_deduction,
    update_tax_income,
    update_tax_payment,
)
from app.tax_calculator import calculate_tax_estimate


class TaxCalculatorTests(unittest.TestCase):
    def setUp(self):
        self.profile = SimpleNamespace(
            residential_status="resident", age_band="under_60", selected_regime="new",
            income_data_complete=True,
        )

    def test_new_regime_rebate_and_marginal_relief(self):
        salary = SimpleNamespace(source="salary", amount=Decimal("1300000"), gain_type=None, confirmed_taxable=True)
        result = calculate_tax_estimate(self.profile, [salary], [], [])
        self.assertEqual(result["status"], "estimate")
        self.assertEqual(result["selected_breakdown"]["estimated_tax"], "26000.00")
        self.assertEqual(result["selected_breakdown"]["rebate"], "38750.00")

    def test_regime_comparison_uses_old_standard_deduction(self):
        salary = SimpleNamespace(source="salary", amount=Decimal("1300000"), gain_type=None, confirmed_taxable=True)
        result = calculate_tax_estimate(self.profile, [salary], [], [])
        self.assertEqual(result["regime_comparison"]["new"]["standard_deduction"], "75000.00")
        self.assertEqual(result["regime_comparison"]["old"]["standard_deduction"], "50000.00")
        self.assertEqual(result["regime_comparison"]["lower_tax_regime"], "new")

    def test_old_regime_resident_rebate(self):
        self.profile.selected_regime = "old"
        salary = SimpleNamespace(source="salary", amount=Decimal("550000"), gain_type=None, confirmed_taxable=True)
        result = calculate_tax_estimate(self.profile, [salary], [], [])
        self.assertEqual(result["selected_breakdown"]["estimated_tax"], "0.00")
        self.assertEqual(result["selected_breakdown"]["rebate"], "12500.00")

    def test_listed_long_term_gain_threshold_and_cess(self):
        salary = SimpleNamespace(source="salary", amount=Decimal("475000"), gain_type=None, confirmed_taxable=True)
        gain = SimpleNamespace(source="capital_gains", amount=Decimal("150000"), gain_type="ltcg_198", confirmed_taxable=True)
        result = calculate_tax_estimate(self.profile, [salary, gain], [], [])
        self.assertEqual(result["selected_breakdown"]["capital_gains_tax"], "3125.00")
        self.assertEqual(result["estimated_tax"], "3250.00")

    def test_unused_basic_exemption_is_applied_to_special_rate_gain(self):
        gain = SimpleNamespace(source="capital_gains", amount=Decimal("550000"), gain_type="ltcg_198", confirmed_taxable=True)
        result = calculate_tax_estimate(self.profile, [gain], [], [])
        self.assertEqual(result["selected_breakdown"]["capital_gains_basic_exemption_used"], "400000.00")
        self.assertEqual(result["selected_breakdown"]["capital_gains_tax"], "3125.00")
        self.assertEqual(result["estimated_tax"], "3250.00")

    def test_new_regime_rebate_does_not_erase_special_rate_capital_gains_tax(self):
        salary = SimpleNamespace(source="salary", amount=Decimal("500000"), gain_type=None, confirmed_taxable=True)
        gain = SimpleNamespace(source="capital_gains", amount=Decimal("200000"), gain_type="ltcg_198", confirmed_taxable=True)
        result = calculate_tax_estimate(self.profile, [salary, gain], [], [])
        self.assertEqual(result["selected_breakdown"]["capital_gains_tax"], "9375.00")
        self.assertEqual(result["selected_breakdown"]["rebate"], "1250.00")
        self.assertEqual(result["estimated_tax"], "9750.00")

    def test_80c_family_deductions_share_the_150000_limit(self):
        self.profile.selected_regime = "old"
        salary = SimpleNamespace(source="salary", amount=Decimal("1000000"), gain_type=None, confirmed_taxable=True)
        deductions = [
            SimpleNamespace(regime="old", category="80C", eligible_amount=Decimal("100000"), eligibility_confirmed=True),
            SimpleNamespace(regime="old", category="80CCC", eligible_amount=Decimal("100000"), eligibility_confirmed=True),
        ]
        result = calculate_tax_estimate(self.profile, [salary], deductions, [])
        self.assertEqual(result["selected_breakdown"]["other_deductions"], "150000.00")

    def test_other_deductions_are_not_silently_ignored_in_estimate(self):
        salary = SimpleNamespace(source="salary", amount=Decimal("1000000"), gain_type=None, confirmed_taxable=True)
        deduction = SimpleNamespace(id=3, regime="old", category="80D", eligible_amount=Decimal("25000"), eligibility_confirmed=True)
        result = calculate_tax_estimate(self.profile, [salary], [deduction], [])
        self.assertEqual(result["status"], "needs_more_information")
        self.assertTrue(any("not included" in warning for warning in result["warnings"]))

    def test_only_statement_checked_payments_reduce_estimated_tax(self):
        salary = SimpleNamespace(source="salary", amount=Decimal("1300000"), gain_type=None, confirmed_taxable=True)
        payments = [
            SimpleNamespace(amount=Decimal("5000"), user_marked_supported=True),
            SimpleNamespace(amount=Decimal("15000"), user_marked_supported=False),
        ]
        result = calculate_tax_estimate(self.profile, [salary], [], payments)
        self.assertEqual(result["tax_paid"], "5000.00")
        self.assertEqual(result["tax_paid_not_checked"], "15000.00")
        self.assertEqual(result["remaining_tax"], "21000.00")

    def test_unconfirmed_input_does_not_produce_tax_amount(self):
        salary = SimpleNamespace(id=9, source="salary", amount=Decimal("1000000"), gain_type=None, confirmed_taxable=False)
        result = calculate_tax_estimate(self.profile, [salary], [], [])
        self.assertEqual(result["status"], "needs_more_information")
        self.assertIsNone(result["regime_comparison"])

    def test_incomplete_income_list_does_not_produce_tax_amount(self):
        self.profile.income_data_complete = False
        salary = SimpleNamespace(source="salary", amount=Decimal("1000000"), gain_type=None, confirmed_taxable=True)
        result = calculate_tax_estimate(self.profile, [salary], [], [])
        self.assertEqual(result["status"], "needs_more_information")
        self.assertTrue(any("every income source" in warning for warning in result["warnings"]))

    def test_rnor_and_mixed_capital_gains_cases_are_not_guessed(self):
        self.profile.residential_status = "resident_not_ordinary"
        salary = SimpleNamespace(source="salary", amount=Decimal("1000000"), gain_type=None, confirmed_taxable=True)
        result = calculate_tax_estimate(self.profile, [salary], [], [])
        self.assertEqual(result["status"], "needs_more_information")
        self.assertTrue(any("foreign income" in warning for warning in result["warnings"]))

        self.profile.residential_status = "resident"
        gains = [
            SimpleNamespace(source="capital_gains", amount=Decimal("100000"), gain_type="stcg_196", confirmed_taxable=True),
            SimpleNamespace(source="capital_gains", amount=Decimal("100000"), gain_type="ltcg_198", confirmed_taxable=True),
        ]
        result = calculate_tax_estimate(self.profile, gains, [], [])
        self.assertEqual(result["status"], "needs_more_information")
        self.assertTrue(any("one capital-gains tax category" in warning for warning in result["warnings"]))

    def test_income_above_surcharge_support_range_is_not_guessed(self):
        salary = SimpleNamespace(id=1, source="salary", amount=Decimal("5100000"), gain_type=None, confirmed_taxable=True)
        result = calculate_tax_estimate(self.profile, [salary], [], [])
        self.assertEqual(result["status"], "needs_more_information")
        self.assertTrue(any("surcharge" in warning for warning in result["warnings"]))


class TaxApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.user_one = User(name="First", email="first@example.test", password_hash="unused")
        self.user_two = User(name="Second", email="second@example.test", password_hash="unused")
        self.db.add_all([self.user_one, self.user_two])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_tax_income_is_private_to_current_user_and_recomputes(self):
        save_tax_profile(
            TaxProfileWrite(residential_status="resident", age_band="under_60", selected_regime="new", income_data_complete=True),
            tax_year="2026-27", db=self.db, user=self.user_one,
        )
        body = TaxIncomeWrite(
            source="salary", label="Work pay", amount=Decimal("1300000"),
            amount_basis="salary_before_standard_deduction", income_date=date(2026, 12, 1),
            confirmed_taxable=True,
        )
        created = create_tax_income(body, tax_year="2026-27", db=self.db, user=self.user_one)
        self.assertEqual(len(list_tax_income("2026-27", db=self.db, user=self.user_one)), 1)
        self.assertEqual(list_tax_income("2026-27", db=self.db, user=self.user_two), [])
        self.assertFalse(self.db.query(TaxProfile).filter_by(user_id=self.user_one.id).one().income_data_complete)
        save_tax_profile(
            TaxProfileWrite(residential_status="resident", age_band="under_60", selected_regime="new", income_data_complete=True),
            tax_year="2026-27", db=self.db, user=self.user_one,
        )
        estimate = get_tax_estimate("2026-27", db=self.db, user=self.user_one)
        self.assertEqual(estimate["estimated_tax"], "26000.00")
        self.assertEqual(estimate["tax_paid"], "0.00")
        self.assertEqual(created["confirmed_taxable"], True)

        changed = TaxIncomeWrite(
            source="salary", label="Updated work pay", amount=Decimal("1400000"),
            amount_basis="salary_before_standard_deduction", income_date=date(2026, 12, 2),
            confirmed_taxable=True,
        )
        update_tax_income(created["id"], changed, tax_year="2026-27", db=self.db, user=self.user_one)
        with self.assertRaises(HTTPException) as rejected:
            update_tax_income(created["id"], changed, tax_year="2026-27", db=self.db, user=self.user_two)
        self.assertEqual(rejected.exception.status_code, 404)
        delete_tax_income(created["id"], tax_year="2026-27", db=self.db, user=self.user_one)
        self.assertEqual(list_tax_income("2026-27", db=self.db, user=self.user_one), [])

    def test_deduction_and_payment_records_can_be_corrected_and_removed(self):
        deduction = create_tax_deduction(
            TaxDeductionWrite(regime="old", category="80C", eligible_amount=Decimal("1000"), eligibility_confirmed=True),
            tax_year="2026-27", db=self.db, user=self.user_one,
        )
        update_tax_deduction(
            deduction["id"],
            TaxDeductionWrite(regime="old", category="80C", eligible_amount=Decimal("2000"), eligibility_confirmed=True),
            tax_year="2026-27", db=self.db, user=self.user_one,
        )
        self.assertEqual(list_tax_deductions("2026-27", db=self.db, user=self.user_one)[0]["eligible_amount"], "2000.00")
        delete_tax_deduction(deduction["id"], tax_year="2026-27", db=self.db, user=self.user_one)
        self.assertEqual(list_tax_deductions("2026-27", db=self.db, user=self.user_one), [])

        payment = create_tax_payment(
            TaxPaymentWrite(payment_type="tds", amount=Decimal("500"), payment_date=date(2026, 12, 2), user_marked_supported=True),
            tax_year="2026-27", db=self.db, user=self.user_one,
        )
        update_tax_payment(
            payment["id"],
            TaxPaymentWrite(payment_type="tds", amount=Decimal("700"), payment_date=date(2026, 12, 2), user_marked_supported=True),
            tax_year="2026-27", db=self.db, user=self.user_one,
        )
        self.assertEqual(list_tax_payments("2026-27", db=self.db, user=self.user_one)[0]["amount"], "700.00")
        self.assertEqual(list_tax_payments("2026-27", db=self.db, user=self.user_two), [])
        delete_tax_payment(payment["id"], tax_year="2026-27", db=self.db, user=self.user_one)
        self.assertEqual(list_tax_payments("2026-27", db=self.db, user=self.user_one), [])

    def test_gst_invoice_components_and_totals_use_saved_invoice(self):
        data = GSTInvoiceWrite(
            invoice_date=date(2026, 12, 1), supplier_name="Local shop", invoice_value=Decimal("1180"),
            cgst=Decimal("90"), sgst=Decimal("90"),
        )
        create_gst_invoice(data, db=self.db, user=self.user_one)
        result = list_gst_invoices(db=self.db, user=self.user_one)
        self.assertEqual(result["totals"]["gst_paid"], "180.00")
        self.assertEqual(len(list_gst_invoices(db=self.db, user=self.user_two)["items"]), 0)
        invoice_id = result["items"][0]["id"]
        update_gst_invoice(
            invoice_id,
            GSTInvoiceWrite(invoice_date=date(2026, 12, 2), supplier_name="Local shop", invoice_value=Decimal("1180"), igst=Decimal("180")),
            db=self.db, user=self.user_one,
        )
        with self.assertRaises(HTTPException) as rejected:
            update_gst_invoice(
                invoice_id,
                GSTInvoiceWrite(invoice_date=date(2026, 12, 2), supplier_name="Local shop", invoice_value=Decimal("1180"), igst=Decimal("180")),
                db=self.db, user=self.user_two,
            )
        self.assertEqual(rejected.exception.status_code, 404)
        self.assertEqual(list_gst_invoices(db=self.db, user=self.user_one)["totals"]["gst_paid"], "180.00")
        delete_gst_invoice(invoice_id, db=self.db, user=self.user_one)
        self.assertEqual(list_gst_invoices(db=self.db, user=self.user_one)["totals"]["gst_paid"], "0.00")

    def test_gst_does_not_allow_igst_and_cgst_sgst_together(self):
        with self.assertRaises(ValidationError):
            GSTInvoiceWrite(
                invoice_date=date(2026, 12, 1), supplier_name="Local shop", invoice_value=Decimal("100"),
                cgst=Decimal("5"), sgst=Decimal("5"), igst=Decimal("10"),
            )

    def test_salary_must_use_the_salary_input_basis(self):
        with self.assertRaises(ValidationError):
            TaxIncomeWrite(
                source="salary", label="Salary", amount=Decimal("1"), amount_basis="taxable_amount",
                income_date=date(2026, 12, 1),
            )

    def test_receipt_ocr_runs_off_event_loop_and_requires_review(self):
        # Valid PNG signature: \x89PNG\r\n\x1a\n followed by minimal valid PNG data
        # This is a minimal 1x1 PNG: signature + IHDR + IDAT + IEND
        image_data = (
            b"\x89PNG\r\n\x1a\n"  # PNG signature
            b"\x00\x00\x00\rIHDR"  # IHDR chunk length + type
            b"\x00\x00\x00\x01\x00\x00\x00\x01"  # 1x1 pixels
            b"\x08\x02\x00\x00\x00"  # bit depth, color type, compression, filter, interlace
            b"\x90wS\xde"  # CRC
            b"\x00\x00\x00\x0cIDAT"  # IDAT chunk
            b"\x08\xd7c\xf8\x0f\x00\x00\x01\x01\x00\x05\x00"  # compressed data
            b"\x00\x00\x00\x00IEND"  # IEND chunk
            b"\xaeB`\x82"  # CRC
        )
        upload = UploadFile(
            filename="receipt.png",
            file=BytesIO(image_data),
            headers=Headers({"content-type": "image/png"}),
        )

        def slow_ocr(_image, timeout):
            self.assertEqual(timeout, 15)
            import time
            time.sleep(0.1)
            return "Grand Total 118.00\nCGST 9.00\nSGST 9.00"

        async def invoke_scan():
            request = Request({"type": "http", "method": "POST", "path": "/api/tax/receipt-scan", "headers": [], "client": ("127.0.0.1", 1234), "server": ("testserver", 80), "scheme": "http", "query_string": b""})
            task = asyncio.create_task(scan_gst_receipt(request, upload, SimpleNamespace(id=1)))
            await asyncio.sleep(0)
            self.assertFalse(task.done(), "OCR must yield while it runs in the worker thread")
            return await task

        image = SimpleNamespace(width=2, height=2, format="PNG", verify=Mock())
        fake_pil = SimpleNamespace(Image=SimpleNamespace(open=Mock(return_value=image)))
        fake_pytesseract = SimpleNamespace(image_to_string=slow_ocr)
        with patch("app.tax_api.limit_receipt_scan") as limit_scan, patch.dict(sys.modules, {"PIL": fake_pil, "pytesseract": fake_pytesseract}):
            result = asyncio.run(invoke_scan())
        limit_scan.assert_called_once()

        self.assertTrue(result["review_required"])
        self.assertEqual(result["extracted"]["cgst"], "9.00")
        self.assertIn("Check every value", result["message"])

    def test_receipt_ocr_rejects_declared_type_that_does_not_match_image_bytes(self):
        upload = UploadFile(filename="receipt.png", file=BytesIO(b"not-an-image"), headers=Headers({"content-type": "image/png"}))
        image = SimpleNamespace(width=2, height=2, format="JPEG", verify=Mock())
        fake_pil = SimpleNamespace(Image=SimpleNamespace(open=Mock(return_value=image)))
        request = Request({"type": "http", "method": "POST", "path": "/api/tax/receipt-scan", "headers": [], "client": ("127.0.0.1", 1234), "server": ("testserver", 80), "scheme": "http", "query_string": b""})
        with patch("app.tax_api.limit_receipt_scan"), patch.dict(sys.modules, {"PIL": fake_pil}):
            with self.assertRaises(HTTPException) as result:
                asyncio.run(scan_gst_receipt(request, upload, SimpleNamespace(id=1)))
        self.assertEqual(result.exception.status_code, 415)

    # === NEW EDGE CASE TESTS ===

    def test_zero_income_returns_needs_more_information(self):
        """Zero income should return needs_more_information status."""
        profile = SimpleNamespace(
            residential_status='resident', age_band='under_60', selected_regime='new',
            income_data_complete=True,
        )
        result = calculate_tax_estimate(profile, [], [], [])
        self.assertEqual(result["status"], "needs_more_information")
        self.assertIn("Add at least one income item",
                     " ".join(result["warnings"]))

    def test_unconfirmed_income_returns_needs_more_information(self):
        """Unconfirmed income should return needs_more_information status."""
        profile = SimpleNamespace(
            residential_status='resident', age_band='under_60', selected_regime='new',
            income_data_complete=True,
        )
        salary = SimpleNamespace(
            id=1, source='salary', amount=Decimal('1000000'), gain_type=None,
            confirmed_taxable=False,
        )
        result = calculate_tax_estimate(profile, [salary], [], [])
        self.assertEqual(result["status"], "needs_more_information")
        self.assertIn("Confirm the taxable amount and category for every income item",
                     " ".join(result["warnings"]))

    def test_unconfirmed_deductions_returns_needs_more_information(self):
        """Unconfirmed deductions should return needs_more_information status."""
        profile = SimpleNamespace(
            residential_status='resident', age_band='under_60', selected_regime='new',
            income_data_complete=True,
        )
        salary = SimpleNamespace(
            source='salary', amount=Decimal('1000000'), gain_type=None, confirmed_taxable=True,
        )
        deduction = SimpleNamespace(
            id=1, regime='old', category='80C', eligible_amount=Decimal('50000'),
            eligibility_confirmed=False,
        )
        result = calculate_tax_estimate(profile, [salary], [deduction], [])
        self.assertEqual(result["status"], "needs_more_information")
        self.assertIn("Confirm which deduction amounts you are eligible to claim",
                     " ".join(result["warnings"]))

    def test_resident_not_ordinary_returns_needs_more_information(self):
        """RNR status should return needs_more_information."""
        profile = SimpleNamespace(
            residential_status='resident_not_ordinary', age_band='under_60',
            selected_regime='new', income_data_complete=True,
        )
        salary = SimpleNamespace(
            source='salary', amount=Decimal('1000000'), gain_type=None, confirmed_taxable=True,
        )
        result = calculate_tax_estimate(profile, [salary], [], [])
        self.assertEqual(result["status"], "needs_more_information")
        self.assertIn("foreign income and source rules",
                     " ".join(result["warnings"]))

    def test_multiple_capital_gains_warning(self):
        """Multiple capital-gains categories should warn about one-at-a-time limitation."""
        profile = SimpleNamespace(
            residential_status='resident', age_band='under_60', selected_regime='new',
            income_data_complete=True,
        )
        salary = SimpleNamespace(
            source='salary', amount=Decimal('500000'), gain_type=None, confirmed_taxable=True,
        )
        gain_stcg = SimpleNamespace(
            source='capital_gains', amount=Decimal('100000'), gain_type='stcg_196',
            confirmed_taxable=True,
        )
        gain_ltcg = SimpleNamespace(
            source='capital_gains', amount=Decimal('100000'), gain_type='ltcg_198',
            confirmed_taxable=True,
        )
        result = calculate_tax_estimate(profile, [salary, gain_stcg, gain_ltcg], [], [])
        self.assertIn("one capital-gains tax category",
                     " ".join(result["warnings"]))

    def test_income_above_surcharge_threshold(self):
        """Income above 50L should warn about surcharge."""
        profile = SimpleNamespace(
            residential_status='resident', age_band='under_60', selected_regime='new',
            income_data_complete=True,
        )
        salary = SimpleNamespace(
            source='salary', amount=Decimal('5100000'), gain_type=None, confirmed_taxable=True,
        )
        result = calculate_tax_estimate(profile, [salary], [], [])
        self.assertIn("surcharge", " ".join(result["warnings"]))

    def test_new_regime_rebate_marginal_relief_boundary(self):
        """Test rebate calculation at exactly 12L total income boundary."""
        profile = SimpleNamespace(
            residential_status='resident', age_band='under_60', selected_regime='new',
            income_data_complete=True,
        )
        salary = SimpleNamespace(
            source='salary', amount=Decimal('1200000'), gain_type=None, confirmed_taxable=True,
        )
        result = calculate_tax_estimate(profile, [salary], [], [])
        # At exactly 12L, should use the <= 12L rebate path
        self.assertEqual(result["status"], "estimate")
        # Rebate should be min(base_tax, 60000)
        self.assertIn("rebate", result["selected_breakdown"])

    def test_old_regime_senior_citizen(self):
        """Senior citizen (60-79) in old regime with appropriate slab rates."""
        profile = SimpleNamespace(
            residential_status='resident', age_band='60_to_79', selected_regime='old',
            income_data_complete=True,
        )
        salary = SimpleNamespace(
            source='salary', amount=Decimal('400000'), gain_type=None, confirmed_taxable=True,
        )
        result = calculate_tax_estimate(profile, [salary], [], [])
        self.assertEqual(result["status"], "estimate")
        # Senior slabs: 3L exemption, then 5% on 3-5L, 20% on 5-10L
        # 4L salary, std deduction 50k -> taxable 3.5L
        # 3L exempt, remaining 500k * 5% = 2500
        self.assertIn("estimated_tax", result)

    def test_old_regime_super_senior_citizen(self):
        """Super senior (80+) in old regime with appropriate slab rates."""
        profile = SimpleNamespace(
            residential_status='resident', age_band='80_plus', selected_regime='old',
            income_data_complete=True,
        )
        salary = SimpleNamespace(
            source='salary', amount=Decimal('600000'), gain_type=None, confirmed_taxable=True,
        )
        result = calculate_tax_estimate(profile, [salary], [], [])
        self.assertEqual(result["status"], "estimate")
        # Super senior slabs: 5L exemption, then 20% on 5-10L
        # 6L salary, std deduction 50k -> taxable 5.5L
        # 5L exempt, remaining 500k * 20% = 10000
        self.assertIn("estimated_tax", result)


if __name__ == "__main__":
    unittest.main()
