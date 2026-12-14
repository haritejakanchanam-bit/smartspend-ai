from calendar import month_name
from datetime import date
from decimal import Decimal
from io import BytesIO
import re
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .auth import get_current_user
from .database import get_db
from .models.tax import GSTInvoice, TaxDeduction, TaxIncomeRecord, TaxPayment, TaxProfile
from .models.user import User
from .rate_limiting import limit_receipt_scan
from .tax_calculator import calculate_tax_estimate

router = APIRouter(prefix="/api/tax", tags=["Tax management"])
SUPPORTED_TAX_YEAR = "2026-27"
TAX_YEAR_START = date(2026, 4, 1)
TAX_YEAR_END = date(2027, 3, 31)
MAX_RECEIPT_BYTES = 5 * 1024 * 1024
ALLOWED_RECEIPT_TYPES = {"image/jpeg", "image/png", "image/webp"}

# File signature (magic-byte) validation for supported image formats
# JPEG: FF D8 FF
# PNG: 89 50 4E 47 0D 0A 1A 0A
# WebP: 52 49 46 46 ?? ?? ?? ?? 57 45 42 50 (RIFF header + WEBP)
_JPEG_SIGNATURE = b"\xFF\xD8\xFF"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_WEBP_RIFF_SIGNATURE = b"RIFF"
_WEBP_WEBP_SIGNATURE = b"WEBP"


def _validate_image_signature(image_bytes: bytes) -> str | None:
    """
    Validate image file signature (magic bytes) and return detected MIME type.
    Returns None if signature is not recognized or file is too short.
    Does not rely on filename, Content-Type header, or client metadata.
    """
    if len(image_bytes) < 12:
        return None

    # Check JPEG signature (FF D8 FF)
    if image_bytes.startswith(_JPEG_SIGNATURE):
        return "image/jpeg"

    # Check PNG signature (89 50 4E 47 0D 0A 1A 0A)
    if image_bytes.startswith(_PNG_SIGNATURE):
        return "image/png"

    # Check WebP signature (RIFF....WEBP)
    if (image_bytes.startswith(_WEBP_RIFF_SIGNATURE)
            and len(image_bytes) >= 12
            and image_bytes[8:12] == _WEBP_WEBP_SIGNATURE):
        return "image/webp"

    return None


class TaxProfileWrite(BaseModel):
    residential_status: Literal["resident", "resident_not_ordinary", "non_resident"]
    age_band: Literal["under_60", "60_to_79", "80_plus"]
    selected_regime: Literal["new", "old"] = "new"
    income_data_complete: bool = False


class TaxIncomeWrite(BaseModel):
    source: Literal["salary", "business", "freelance", "rental", "interest", "other", "capital_gains"]
    label: str = Field(min_length=1, max_length=120)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    amount_basis: Literal["salary_before_standard_deduction", "taxable_amount", "taxable_gain"]
    gain_type: Optional[Literal["stcg_196", "ltcg_197", "ltcg_198"]] = None
    income_date: date
    description: Optional[str] = Field(default=None, max_length=2000)
    confirmed_taxable: bool = False

    @model_validator(mode="after")
    def check_income_basis(self):
        if self.source == "salary" and self.amount_basis != "salary_before_standard_deduction":
            raise ValueError("Enter salary before the standard deduction")
        if self.source == "capital_gains" and (self.amount_basis != "taxable_gain" or not self.gain_type):
            raise ValueError("Choose the capital-gains type and enter the taxable gain")
        if self.source not in {"salary", "capital_gains"} and self.amount_basis != "taxable_amount":
            raise ValueError("Enter the taxable amount after eligible costs and exemptions")
        if self.source != "capital_gains" and self.gain_type is not None:
            raise ValueError("Capital-gains type can only be used for capital gains")
        return self


class TaxDeductionWrite(BaseModel):
    regime: Literal["old", "new"]
    category: str = Field(min_length=1, max_length=80)
    eligible_amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    description: Optional[str] = Field(default=None, max_length=2000)
    eligibility_confirmed: bool = False


class TaxPaymentWrite(BaseModel):
    payment_type: Literal["tds", "tcs", "advance_tax", "self_assessment", "other"]
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    payment_date: date
    reference: Optional[str] = Field(default=None, max_length=120)
    source_note: Optional[str] = Field(default=None, max_length=2000)
    user_marked_supported: bool = False


class GSTInvoiceWrite(BaseModel):
    invoice_date: date
    supplier_name: str = Field(min_length=1, max_length=160)
    invoice_number: Optional[str] = Field(default=None, max_length=100)
    supplier_gstin: Optional[str] = Field(default=None, min_length=15, max_length=15)
    invoice_value: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    cgst: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    sgst: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    igst: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    cess: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    notes: Optional[str] = Field(default=None, max_length=2000)
    source: Literal["manual", "ocr_reviewed"] = "manual"

    @model_validator(mode="after")
    def check_gst_components(self):
        if self.igst > 0 and (self.cgst > 0 or self.sgst > 0):
            raise ValueError("Use IGST or CGST and SGST, as shown on the invoice")
        if (self.cgst > 0) != (self.sgst > 0):
            raise ValueError("Enter both CGST and SGST, or use IGST")
        return self


def _check_tax_year(tax_year: str):
    if tax_year != SUPPORTED_TAX_YEAR:
        raise HTTPException(status_code=422, detail="This version has verified rules for Tax Year 2026–27 only.")
    return tax_year


def _check_date(value: date, field_name: str):
    if value < TAX_YEAR_START or value > TAX_YEAR_END:
        raise HTTPException(status_code=422, detail=f"{field_name} must fall between 1 April 2026 and 31 March 2027.")


def _invalidate_income_completeness(db, user_id, tax_year):
    profile = db.query(TaxProfile).filter_by(user_id=user_id, tax_year=tax_year).first()
    if profile is not None and profile.income_data_complete:
        profile.income_data_complete = False
        profile.updated_at = func.now()


def _money(value):
    return format(Decimal(value or 0).quantize(Decimal("0.01")), ".2f")


def _profile_dict(row):
    if row is None:
        return None
    return {"id": row.id, "tax_year": row.tax_year, "residential_status": row.residential_status,
            "age_band": row.age_band, "selected_regime": row.selected_regime,
            "income_data_complete": row.income_data_complete, "taxpayer_type": row.taxpayer_type}


def _income_dict(row):
    return {"id": row.id, "tax_year": row.tax_year, "source": row.source, "label": row.label,
            "amount": _money(row.amount), "amount_basis": row.amount_basis, "gain_type": row.gain_type,
            "income_date": row.income_date.isoformat(), "description": row.description,
            "confirmed_taxable": row.confirmed_taxable}


def _deduction_dict(row):
    return {"id": row.id, "tax_year": row.tax_year, "regime": row.regime, "category": row.category,
            "eligible_amount": _money(row.eligible_amount), "description": row.description,
            "eligibility_confirmed": row.eligibility_confirmed}


def _payment_dict(row):
    return {"id": row.id, "tax_year": row.tax_year, "payment_type": row.payment_type,
            "amount": _money(row.amount), "payment_date": row.payment_date.isoformat(),
            "reference": row.reference, "source_note": row.source_note,
            "user_marked_supported": row.user_marked_supported}


def _invoice_dict(row):
    return {"id": row.id, "invoice_date": row.invoice_date.isoformat(), "supplier_name": row.supplier_name,
            "invoice_number": row.invoice_number, "supplier_gstin": row.supplier_gstin,
            "invoice_value": _money(row.invoice_value), "cgst": _money(row.cgst), "sgst": _money(row.sgst),
            "igst": _money(row.igst), "cess": _money(row.cess),
            "gst_total": _money(row.cgst + row.sgst + row.igst + row.cess),
            "notes": row.notes, "source": row.source}


def _owned_record(db, model, record_id, user_id, tax_year=None):
    query = db.query(model).filter(model.id == record_id, model.user_id == user_id)
    if tax_year is not None and hasattr(model, "tax_year"):
        query = query.filter(model.tax_year == tax_year)
    row = query.first()
    if row is None:
        raise HTTPException(status_code=404, detail="Record not found")
    return row


@router.get("/profile")
def get_tax_profile(tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    row = db.query(TaxProfile).filter_by(user_id=user.id, tax_year=tax_year).first()
    return _profile_dict(row)


@router.put("/profile")
def save_tax_profile(data: TaxProfileWrite, tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                     db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    row = db.query(TaxProfile).filter_by(user_id=user.id, tax_year=tax_year).first()
    if row is None:
        row = TaxProfile(user_id=user.id, tax_year=tax_year, taxpayer_type="individual")
        db.add(row)
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    row.updated_at = func.now()
    db.commit()
    db.refresh(row)
    return _profile_dict(row)


@router.get("/income")
def list_tax_income(tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    rows = db.query(TaxIncomeRecord).filter_by(user_id=user.id, tax_year=tax_year).order_by(TaxIncomeRecord.income_date, TaxIncomeRecord.id).all()
    return [_income_dict(row) for row in rows]


@router.post("/income", status_code=status.HTTP_201_CREATED)
def create_tax_income(data: TaxIncomeWrite, tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                      db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    _check_date(data.income_date, "Income date")
    row = TaxIncomeRecord(user_id=user.id, tax_year=tax_year, **data.model_dump())
    db.add(row)
    _invalidate_income_completeness(db, user.id, tax_year)
    db.commit()
    db.refresh(row)
    return _income_dict(row)


@router.put("/income/{record_id}")
def update_tax_income(record_id: int, data: TaxIncomeWrite, tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                      db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    _check_date(data.income_date, "Income date")
    row = _owned_record(db, TaxIncomeRecord, record_id, user.id, tax_year)
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    row.updated_at = func.now()
    _invalidate_income_completeness(db, user.id, tax_year)
    db.commit()
    db.refresh(row)
    return _income_dict(row)


@router.delete("/income/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tax_income(record_id: int, tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                      db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    db.delete(_owned_record(db, TaxIncomeRecord, record_id, user.id, tax_year))
    _invalidate_income_completeness(db, user.id, tax_year)
    db.commit()


@router.get("/deductions")
def list_tax_deductions(tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    rows = db.query(TaxDeduction).filter_by(user_id=user.id, tax_year=tax_year).order_by(TaxDeduction.regime, TaxDeduction.id).all()
    return [_deduction_dict(row) for row in rows]


@router.post("/deductions", status_code=status.HTTP_201_CREATED)
def create_tax_deduction(data: TaxDeductionWrite, tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    row = TaxDeduction(user_id=user.id, tax_year=tax_year, **data.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return _deduction_dict(row)


@router.put("/deductions/{record_id}")
def update_tax_deduction(record_id: int, data: TaxDeductionWrite, tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    row = _owned_record(db, TaxDeduction, record_id, user.id, tax_year)
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    row.updated_at = func.now()
    db.commit()
    db.refresh(row)
    return _deduction_dict(row)


@router.delete("/deductions/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tax_deduction(record_id: int, tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    db.delete(_owned_record(db, TaxDeduction, record_id, user.id, tax_year))
    db.commit()


@router.get("/payments")
def list_tax_payments(tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                      db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    rows = db.query(TaxPayment).filter_by(user_id=user.id, tax_year=tax_year).order_by(TaxPayment.payment_date.desc(), TaxPayment.id.desc()).all()
    return [_payment_dict(row) for row in rows]


@router.post("/payments", status_code=status.HTTP_201_CREATED)
def create_tax_payment(data: TaxPaymentWrite, tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    _check_date(data.payment_date, "Payment date")
    row = TaxPayment(user_id=user.id, tax_year=tax_year, **data.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return _payment_dict(row)


@router.put("/payments/{record_id}")
def update_tax_payment(record_id: int, data: TaxPaymentWrite, tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    _check_date(data.payment_date, "Payment date")
    row = _owned_record(db, TaxPayment, record_id, user.id, tax_year)
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    row.updated_at = func.now()
    db.commit()
    db.refresh(row)
    return _payment_dict(row)


@router.delete("/payments/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tax_payment(record_id: int, tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    db.delete(_owned_record(db, TaxPayment, record_id, user.id, tax_year))
    db.commit()


@router.get("/estimate")
def get_tax_estimate(tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                     db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    profile = db.query(TaxProfile).filter_by(user_id=user.id, tax_year=tax_year).first()
    if profile is None:
        return {"tax_year": tax_year, "status": "needs_profile", "message": "Add your age group and tax residency to compare regimes.",
                "sources": [
                    "https://www.indiabudget.gov.in/doc/memo.pdf#page=9",
                    "https://www.incometaxindia.gov.in/documents/20117/43006/Income-tax-Act-2025_2026_2026-08-25_10-41-45_a1d3cd_en.pdf/b6240d88-c54c-d2b6-04ee-5703d0bcde4f#page=195",
                    "https://www.incometaxindia.gov.in/documents/d/guest/income_tax_act_2025_as_amended_by_fa_act_2026-pdf#page=258",
                    "https://www.incometax.gov.in/iec/foportal/help/all-topics/e-filing-services/income-and-tax-estimator-um",
                    "https://cbic-gst.gov.in/gst-invoice-rules.html",
                    "https://www.incometax.gov.in/iec/foportal/help/all-topics/e-filing-services/tax-payments?mobile-app=1",
                    "https://www.incometaxindia.gov.in/w/section-80cce-21",
                    "https://www.incometax.gov.in/iec/foportal/help/individual-business-profession?mobile-app=1",
                ]}
    incomes = db.query(TaxIncomeRecord).filter_by(user_id=user.id, tax_year=tax_year).all()
    deductions = db.query(TaxDeduction).filter_by(user_id=user.id, tax_year=tax_year).all()
    payments = db.query(TaxPayment).filter_by(user_id=user.id, tax_year=tax_year).all()
    return calculate_tax_estimate(profile, incomes, deductions, payments)


@router.get("/gst-invoices")
def list_gst_invoices(start_date: Optional[date] = None, end_date: Optional[date] = None,
                      db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=400, detail="Start date must be on or before end date")
    query = db.query(GSTInvoice).filter(GSTInvoice.user_id == user.id)
    if start_date:
        query = query.filter(GSTInvoice.invoice_date >= start_date)
    if end_date:
        query = query.filter(GSTInvoice.invoice_date <= end_date)
    rows = query.order_by(GSTInvoice.invoice_date.desc(), GSTInvoice.id.desc()).all()
    totals = db.query(func.coalesce(func.sum(GSTInvoice.cgst), 0), func.coalesce(func.sum(GSTInvoice.sgst), 0),
                      func.coalesce(func.sum(GSTInvoice.igst), 0), func.coalesce(func.sum(GSTInvoice.cess), 0)).filter(GSTInvoice.user_id == user.id)
    if start_date:
        totals = totals.filter(GSTInvoice.invoice_date >= start_date)
    if end_date:
        totals = totals.filter(GSTInvoice.invoice_date <= end_date)
    cgst, sgst, igst, cess = totals.one()
    return {"items": [_invoice_dict(row) for row in rows],
            "totals": {"cgst": _money(cgst), "sgst": _money(sgst), "igst": _money(igst),
                       "cess": _money(cess), "gst_paid": _money(cgst + sgst + igst + cess)}}


@router.post("/gst-invoices", status_code=status.HTTP_201_CREATED)
def create_gst_invoice(data: GSTInvoiceWrite, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = GSTInvoice(user_id=user.id, **data.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return _invoice_dict(row)


@router.put("/gst-invoices/{invoice_id}")
def update_gst_invoice(invoice_id: int, data: GSTInvoiceWrite,
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _owned_record(db, GSTInvoice, invoice_id, user.id)
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    row.updated_at = func.now()
    db.commit()
    db.refresh(row)
    return _invoice_dict(row)


@router.delete("/gst-invoices/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_gst_invoice(invoice_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    db.delete(_owned_record(db, GSTInvoice, invoice_id, user.id))
    db.commit()


@router.get("/reports")
def get_tax_reports(tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    incomes = db.query(TaxIncomeRecord).filter_by(user_id=user.id, tax_year=tax_year).all()
    payments = db.query(TaxPayment).filter_by(user_id=user.id, tax_year=tax_year).all()
    invoices = db.query(GSTInvoice).filter(GSTInvoice.user_id == user.id,
        GSTInvoice.invoice_date >= TAX_YEAR_START, GSTInvoice.invoice_date <= TAX_YEAR_END).all()
    months = []
    for offset in range(12):
        month_number = ((3 + offset) % 12) + 1
        year_number = 2026 if month_number >= 4 else 2027
        month_key = f"{year_number}-{month_number:02d}"
        income_total = sum((Decimal(row.amount) for row in incomes if row.income_date.strftime("%Y-%m") == month_key), Decimal("0"))
        paid_total = sum((Decimal(row.amount) for row in payments if row.user_marked_supported and row.payment_date.strftime("%Y-%m") == month_key), Decimal("0"))
        gst_total = sum((Decimal(row.cgst) + Decimal(row.sgst) + Decimal(row.igst) + Decimal(row.cess)
                         for row in invoices if row.invoice_date.strftime("%Y-%m") == month_key), Decimal("0"))
        months.append({"year": year_number, "month": month_number,
                       "label": f"{month_name[month_number]} {year_number}",
                       "income_entered": _money(income_total), "tax_paid_checked": _money(paid_total),
                       "gst_on_invoices": _money(gst_total)})
    return {"tax_year": tax_year, "months": months,
            "source_note": "These charts include only the entries you saved in SmartSpend."}


@router.get("/reminders")
def get_tax_reminders(tax_year: str = Query(default=SUPPORTED_TAX_YEAR),
                      user: User = Depends(get_current_user)):
    _check_tax_year(tax_year)
    today = date.today()
    due_dates = [
        (date(2026, 6, 15), "Advance tax instalment 1", "Pay at least 15% of your estimated advance tax by this date."),
        (date(2026, 9, 15), "Advance tax instalment 2", "Pay at least 45% of your estimated advance tax by this date."),
        (date(2026, 12, 15), "Advance tax instalment 3", "Pay at least 75% of your estimated advance tax by this date."),
        (date(2027, 3, 15), "Advance tax instalment 4", "Pay the full estimated advance tax by this date."),
    ]
    return [{"due_date": due.isoformat(), "title": title, "explanation": explanation,
             "status": "upcoming" if due >= today else "past"}
            for due, title, explanation in due_dates]


def _parse_receipt_text(text):
    gstin = re.search(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", text.upper())
    date_match = re.search(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b", text)

    def amount_for(pattern):
        found = re.search(pattern + r"[^\d]{0,20}(\d[\d,]*(?:\.\d{1,2})?)", text, re.IGNORECASE)
        return found.group(1).replace(",", "") if found else None

    return {"supplier_gstin": gstin.group(0) if gstin else None,
            "invoice_date": date_match.group(1) if date_match else None,
            "invoice_number": None,
            "invoice_value": amount_for(r"(?:grand\s*total|invoice\s*value|total\s*amount)"),
            "cgst": amount_for(r"\bcgst\b"), "sgst": amount_for(r"\bsgst\b"),
            "igst": amount_for(r"\bigst\b"), "cess": amount_for(r"\bcess\b")}


@router.post("/receipt-scan")
async def scan_gst_receipt(request: Request, file: UploadFile = File(...), user: User = Depends(get_current_user)):
    limit_receipt_scan(request, user.id)
    # The image and extracted text are not stored by the API.
    if file.content_type not in ALLOWED_RECEIPT_TYPES:
        raise HTTPException(status_code=415, detail="Upload a JPG, PNG or WebP receipt image.")
    image_bytes = await file.read(MAX_RECEIPT_BYTES + 1)
    if len(image_bytes) > MAX_RECEIPT_BYTES:
        raise HTTPException(status_code=413, detail="This image is too large. Choose one under 5 MB.")

    # Magic-byte (file signature) validation — must match declared content type
    detected_type = _validate_image_signature(image_bytes)
    if detected_type is None:
        raise HTTPException(status_code=415, detail="Unsupported or unrecognized image format. Upload a valid JPG, PNG or WebP file.")
    if detected_type != file.content_type:
        raise HTTPException(status_code=415, detail="The uploaded image content does not match its declared type.")

    try:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = 20_000_000
        image = Image.open(BytesIO(image_bytes))
        if image.width > 10_000 or image.height > 10_000 or (image.width * image.height) > 20_000_000:
            raise HTTPException(status_code=413, detail="This image has too many pixels to scan safely.")
        image.verify()
        image = Image.open(BytesIO(image_bytes))
        actual_content_type = {
            "JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp",
        }.get(image.format)
        if actual_content_type != file.content_type:
            raise HTTPException(status_code=415, detail="The uploaded image content does not match its declared type.")
        if image.width * image.height > 20_000_000:
            raise HTTPException(status_code=413, detail="This image has too many pixels to scan safely.")
        import pytesseract
        raw_text = await run_in_threadpool(pytesseract.image_to_string, image, timeout=15)
    except HTTPException:
        raise
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="Local OCR is not installed. Install the OCR packages and Tesseract before scanning receipts.") from exc
    except Exception as exc:
        if exc.__class__.__name__ == "DecompressionBombError":
            raise HTTPException(status_code=413, detail="This image has too many pixels to scan safely.") from exc
        if exc.__class__.__name__ == "TesseractNotFoundError":
            raise HTTPException(status_code=503, detail="Tesseract OCR is not installed or is not on PATH.") from exc
        raise HTTPException(status_code=422, detail="SmartSpend could not read this image. Enter the bill details by hand.") from exc
    return {"review_required": True, "message": "Check every value against your bill before saving it.",
            "extracted": _parse_receipt_text(raw_text), "raw_text": raw_text[:12000]}
