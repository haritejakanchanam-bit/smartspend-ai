import csv
import io
import logging
import os
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import inspect as sa_inspect, text
from sqlalchemy.orm import Session

from .audit import log_security_event
from .auth import get_current_user, get_stored_password_hash, verify_password
from .database import get_db
from .models.privacy import ConsentEvent, PrivacyRequest, PrivacyRequestHistory
from .models.user import User
from .rate_limiting import limit_sensitive_privacy_operation, request_ip
from .notifications import queue_email, render_email_template

router = APIRouter(prefix="/privacy", tags=["Privacy and data rights"])
logger = logging.getLogger("privacy_api")
NOTICE_VERSION = "2026-12-06-v1"
OPTIONAL_CONSENT_VERSION = "analytics-v1"


class ConsentChoice(BaseModel):
    granted: bool


class ProfileUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    monthly_income: Decimal = Field(ge=0, max_digits=14, decimal_places=2)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Enter a name with at least two characters")
        return value


class PrivacyRequestCreate(BaseModel):
    request_type: str = Field(pattern="^(access|correction|erasure|consent_withdrawal|grievance|other)$")
    message: str = Field(min_length=10, max_length=4000)

    @field_validator("message")
    @classmethod
    def clean_message(cls, value):
        value = value.strip()
        if len(value) < 10:
            raise ValueError("Please add a little more detail")
        return value


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=72)


class PrivacyRequestUpdate(BaseModel):
    status: str = Field(pattern="^(acknowledged|under_review|additional_information_required|approved|rejected|completed|cancelled)$")
    public_message: str = Field(min_length=3, max_length=2000)
    staff_note: str | None = Field(default=None, max_length=4000)


def require_privacy_admin(user: User = Depends(get_current_user), request: Request = None):
    if not user.is_privacy_admin:
        log_security_event(
            "authz.privacy_admin_denied",
            outcome="denied",
            user_id=user.id,
            ip_address=request_ip(request) if request is not None else None,
            resource="/privacy/admin",
        )
        raise HTTPException(status_code=403, detail="Privacy operations access is not enabled for this account")
    return user


PRIVACY_TRANSITIONS = {
    "submitted": {"acknowledged", "under_review", "cancelled"},
    "acknowledged": {"under_review", "additional_information_required", "approved", "rejected", "completed", "cancelled"},
    "under_review": {"additional_information_required", "approved", "rejected", "completed", "cancelled"},
    "additional_information_required": {"under_review", "approved", "rejected", "cancelled"},
    "approved": {"completed", "cancelled"},
    "rejected": set(), "completed": set(), "cancelled": set(),
}


@router.get("/config")
def privacy_public_config():
    """Expose intended public notice metadata and configured contact."""
    return {
        "notice_version": NOTICE_VERSION,
        "privacy_contact_email": os.getenv("PRIVACY_CONTACT_EMAIL", "").strip() or None,
    }


@router.get("/data")
def data_inventory(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Return the signed-in user's data inventory without exposing other accounts."""
    inventories = [
        ("categories", "Expense and income categories", "Customisation of your finance tracker"),
        ("expenses", "Amounts, dates, categories, descriptions, payment methods and notes", "Spending history, summaries and local tips"),
        ("income_transactions", "Amounts, dates, categories, descriptions, payment methods and notes", "Income history and balance summaries"),
        ("budgets", "Monthly spending limits", "Budget tracking"),
        ("user_savings_goals", "Savings goal name, target and saved amount", "Savings progress"),
        ("tax_profiles", "Tax year, residency, age band and tax regime", "User-entered tax estimate inputs"),
        ("tax_income_records", "Tax income source, amounts, dates and notes", "Tax estimate and reports"),
        ("tax_deductions", "Deduction category, eligible amount and notes", "Tax estimate inputs"),
        ("tax_payments", "Payment type, amount, date, optional reference and note", "Tax payment totals and reports"),
        ("gst_invoices", "Supplier and invoice details, GSTIN if supplied, amounts and notes", "User-entered GST tracking"),
    ]
    items = []
    for table, description, purpose in inventories:
        count = db.execute(text(f"SELECT COUNT(*) FROM {table} WHERE user_id=:uid"), {"uid": user.id}).scalar_one()
        items.append({"category": table, "description": description, "purpose": purpose, "records": count})
    events = db.query(ConsentEvent).filter(ConsentEvent.user_id == user.id).order_by(ConsentEvent.created_at.desc(), ConsentEvent.id.desc()).all()
    requests = db.query(PrivacyRequest).filter(PrivacyRequest.user_id == user.id).order_by(PrivacyRequest.created_at.desc()).all()
    return {
        "notice_version": NOTICE_VERSION,
        "profile": {"name": user.name, "email": user.email, "monthly_income": str(user.monthly_income or 0)},
        "authentication": "A bcrypt password hash is stored; the original password is not stored. In production, the browser holds an expiring HttpOnly session cookie that frontend JavaScript cannot read.",
        "processing": [
            "Helpful Tips calculates suggestions in the browser from your account data; current code does not call an external AI provider.",
            "Receipt OCR sends the selected image to the SmartSpend API for temporary processing; the endpoint does not store the image or extracted text.",
            "The application uses Netlify, Render and Neon for hosting and database services. The owner must review applicable privacy terms and processor arrangements.",
            "No advertising or analytics SDK is currently integrated. Optional analytics consent is recorded for future use only and does not activate tracking.",
        ],
        "not_collected_by_current_application": ["UPI PINs", "banking passwords", "OTPs", "ATM/card PINs", "bank account credentials"],
        "ocr_image_retained": False,
        "ai_provider_data_sharing": False,
        "record_categories": items,
        "privacy_request_count": len(requests),
        "consent_history": [
            {"purpose": event.purpose, "action": event.action, "consent_version": event.consent_version,
             "notice_version": event.notice_version, "timestamp": event.created_at}
            for event in events
        ],
    }


@router.get("/export")
def export_personal_data(
    format: str = Query(default="json", pattern="^(json|csv)$"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    request: Request = None,
):
    """Export only the authenticated account's application records."""
    if request is not None:
        limit_sensitive_privacy_operation("privacy-export", request, user.id)
    log_security_event(
        "privacy.export",
        user_id=user.id,
        ip_address=request_ip(request) if request is not None else None,
        metadata={"format": format},
        db=db,
    )
    db.commit()
    expense_rows = db.execute(text("""SELECT id, amount, category, category_id, description, transaction_date,
        payment_method, notes, created_at, updated_at FROM expenses WHERE user_id=:uid ORDER BY transaction_date,id"""), {"uid": user.id}).mappings().all()
    income_rows = db.execute(text("""SELECT i.id, i.amount, c.name AS category, i.category_id, i.description,
        i.transaction_date, i.payment_method, i.notes, i.created_at, i.updated_at
        FROM income_transactions i LEFT JOIN categories c ON c.id=i.category_id
        WHERE i.user_id=:uid ORDER BY i.transaction_date,i.id"""), {"uid": user.id}).mappings().all()

    if format == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["type", "id", "amount", "category", "category_id", "description", "transaction_date", "payment_method", "notes"])
        for kind, rows in (("expense", expense_rows), ("income", income_rows)):
            for row in rows:
                values = [kind, row["id"], row["amount"], row["category"], row["category_id"], row["description"], row["transaction_date"], row["payment_method"], row["notes"]]
                writer.writerow([_csv_safe(value) for value in values])
        return StreamingResponse(
            iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="smartspend-transactions.csv"', "Cache-Control": "no-store"},
        )

    tables = {
        "categories": "SELECT id,name,kind,icon_key,description,is_default,is_active,created_at,updated_at FROM categories WHERE user_id=:uid ORDER BY kind,name",
        "budgets": "SELECT budget_month,amount,created_at,updated_at FROM budgets WHERE user_id=:uid ORDER BY budget_month",
        "savings_goals": "SELECT name,target_amount,current_amount,created_at,updated_at FROM user_savings_goals WHERE user_id=:uid",
        "tax_profiles": "SELECT tax_year,taxpayer_type,residential_status,age_band,selected_regime,income_data_complete,created_at,updated_at FROM tax_profiles WHERE user_id=:uid ORDER BY tax_year",
        "tax_income": "SELECT tax_year,source,label,amount,amount_basis,gain_type,income_date,description,confirmed_taxable,created_at,updated_at FROM tax_income_records WHERE user_id=:uid ORDER BY income_date",
        "tax_deductions": "SELECT tax_year,regime,category,eligible_amount,description,eligibility_confirmed,created_at,updated_at FROM tax_deductions WHERE user_id=:uid ORDER BY tax_year,category",
        "tax_payments": "SELECT tax_year,payment_type,amount,payment_date,reference,source_note,user_marked_supported,created_at,updated_at FROM tax_payments WHERE user_id=:uid ORDER BY payment_date",
        "gst_invoices": "SELECT invoice_date,supplier_name,invoice_number,supplier_gstin,invoice_value,cgst,sgst,igst,cess,notes,source,created_at,updated_at FROM gst_invoices WHERE user_id=:uid ORDER BY invoice_date",
    }
    payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "notice_version": NOTICE_VERSION,
        "profile": {"name": user.name, "email": user.email, "monthly_income": user.monthly_income},
        "transactions": {
            "expenses": [dict(row) for row in expense_rows],
            "income": [dict(row) for row in income_rows],
        },
        "consent_history": [
            {"purpose": row.purpose, "action": row.action, "consent_version": row.consent_version,
             "notice_version": row.notice_version, "created_at": row.created_at}
            for row in db.query(ConsentEvent).filter(ConsentEvent.user_id == user.id).order_by(ConsentEvent.created_at, ConsentEvent.id).all()
        ],
        "privacy_requests": [
            {"id": row.id, "type": row.request_type, "status": row.status, "message": row.message,
             "created_at": row.created_at, "updated_at": row.updated_at, "completed_at": row.completed_at,
             "history": [{"status": history.new_status, "message": history.public_message, "created_at": history.created_at}
                         for history in db.query(PrivacyRequestHistory).filter_by(request_id=row.id).order_by(PrivacyRequestHistory.created_at).all()]}
            for row in db.query(PrivacyRequest).filter(PrivacyRequest.user_id == user.id).order_by(PrivacyRequest.created_at).all()
        ],
    }
    for key, query in tables.items():
        payload[key] = [dict(row) for row in db.execute(text(query), {"uid": user.id}).mappings().all()]
    # Password hashes and authentication tokens are deliberately excluded.
    from fastapi.encoders import jsonable_encoder
    return JSONResponse(
        content=jsonable_encoder(payload),
        headers={"Content-Disposition": 'attachment; filename="smartspend-personal-data.json"', "Cache-Control": "no-store"},
    )


@router.get("/consents")
def get_consents(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    events = db.query(ConsentEvent).filter(ConsentEvent.user_id == user.id).order_by(ConsentEvent.created_at.desc(), ConsentEvent.id.desc()).all()
    latest = {}
    for event in events:
        if event.purpose not in latest:
            latest[event.purpose] = event
    analytics = latest.get("optional_analytics")
    return {
        "notice_version": NOTICE_VERSION,
        "choices": {"optional_analytics": bool(analytics and analytics.action == "granted")},
        "history": [
            {"purpose": event.purpose, "action": event.action, "consent_version": event.consent_version,
             "notice_version": event.notice_version, "timestamp": event.created_at}
            for event in events
        ],
    }


@router.put("/consents/optional_analytics")
def set_optional_analytics_consent(data: ConsentChoice, db: Session = Depends(get_db), user: User = Depends(get_current_user), request: Request = None):
    if request is not None:
        limit_sensitive_privacy_operation("privacy-consent", request, user.id)
    action = "granted" if data.granted else "withdrawn"
    try:
        db.add(ConsentEvent(
            user_id=user.id, purpose="optional_analytics", action=action,
            consent_version=OPTIONAL_CONSENT_VERSION, notice_version=NOTICE_VERSION,
        ))
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not save this privacy choice")
    return {"purpose": "optional_analytics", "granted": data.granted, "action": action}


@router.patch("/profile")
def correct_profile(data: ProfileUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user), request: Request = None):
    if request is not None:
        limit_sensitive_privacy_operation("privacy-correction", request, user.id)
    income = float(data.monthly_income)
    if db.bind and db.bind.dialect.name == "postgresql":
        updated = db.execute(
            text("UPDATE users SET name=:name, monthly_income=:income WHERE id=:uid"),
            {"name": data.name, "income": income, "uid": user.id},
        )
        if updated.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=404, detail="Account profile was not found")
        db.commit()
        user.name = data.name
        user.monthly_income = income
    else:
        user.name = data.name
        user.monthly_income = income
        db.commit()
        db.refresh(user)
    return {"id": user.id, "name": user.name, "email": user.email, "monthly_income": user.monthly_income,
            "email_verified": user.email_verified, "can_manage_privacy": user.is_privacy_admin}


@router.get("/requests")
def list_privacy_requests(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(PrivacyRequest).filter(PrivacyRequest.user_id == user.id).order_by(PrivacyRequest.created_at.desc()).all()
    result = []
    for row in rows:
        history = db.query(PrivacyRequestHistory).filter_by(request_id=row.id).order_by(PrivacyRequestHistory.created_at).all()
        result.append({"id": row.id, "type": row.request_type, "status": row.status, "message": row.message,
                      "created_at": row.created_at, "updated_at": row.updated_at, "completed_at": row.completed_at,
                      "history": [{"status": item.new_status, "message": item.public_message, "created_at": item.created_at} for item in history]})
    return result


@router.post("/requests", status_code=status.HTTP_201_CREATED)
def create_privacy_request(data: PrivacyRequestCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user), request: Request = None):
    if request is not None:
        limit_sensitive_privacy_operation("privacy-request", request, user.id)
    row = PrivacyRequest(id=str(uuid4()), user_id=user.id, request_type=data.request_type, message=data.message, status="submitted")
    try:
        db.add(row)
        db.flush()
        db.add(PrivacyRequestHistory(request_id=row.id, actor_user_id=user.id, actor_type="user", old_status=None, new_status="submitted", public_message="Request submitted."))
        contact = os.getenv("PRIVACY_CONTACT_EMAIL", "").strip()
        if contact:
            subj, text_body, html_body = render_email_template("privacy_request_notice", request_id=row.id)
            queue_email(db, event_type="privacy_request_notice", recipient=contact,
                        subject=subj,
                        body=text_body,
                        html_body=html_body,
                        idempotency_key=f"privacy-created:{row.id}")
        db.commit()
        db.refresh(row)
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not save your privacy request")
    return {"id": row.id, "type": row.request_type, "status": row.status, "message": row.message,
            "created_at": row.created_at, "updated_at": row.updated_at, "completed_at": row.completed_at,
            "history": [{"status": "submitted", "message": "Request submitted."}],
            "notice": "This request is recorded under your account. Staff access is restricted to explicitly authorized privacy operators."}


@router.post("/requests/{request_id}/cancel")
def cancel_privacy_request(request_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), request: Request = None):
    if request is not None:
        limit_sensitive_privacy_operation("privacy-request-cancel", request, user.id)
    row = db.query(PrivacyRequest).filter_by(id=request_id, user_id=user.id).with_for_update().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Privacy request not found")
    if "cancelled" not in PRIVACY_TRANSITIONS.get(row.status, set()):
        raise HTTPException(status_code=409, detail="This request can no longer be cancelled")
    previous = row.status
    row.status = "cancelled"
    row.updated_at = datetime.now(timezone.utc)
    db.add(PrivacyRequestHistory(request_id=row.id, actor_user_id=user.id, actor_type="user", old_status=previous, new_status="cancelled", public_message="Request cancelled by the account holder."))
    db.commit()
    return {"id": row.id, "status": row.status}


@router.get("/admin/requests")
def admin_list_privacy_requests(
    status_filter: str | None = Query(default=None, alias="status"),
    request_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    staff: User = Depends(require_privacy_admin),
):
    query = db.query(PrivacyRequest)
    if status_filter:
        query = query.filter(PrivacyRequest.status == status_filter)
    if request_type:
        query = query.filter(PrivacyRequest.request_type == request_type)
    rows = query.order_by(PrivacyRequest.created_at.asc()).offset(offset).limit(limit).all()
    return [{"id": row.id, "user_id": row.user_id, "type": row.request_type, "status": row.status,
              "message": row.message, "created_at": row.created_at, "updated_at": row.updated_at,
              "history": [{"status": h.new_status, "message": h.public_message, "staff_note": h.staff_note, "created_at": h.created_at}
                          for h in db.query(PrivacyRequestHistory).filter_by(request_id=row.id).order_by(PrivacyRequestHistory.created_at).all()]}
             for row in rows]


@router.patch("/admin/requests/{request_id}")
def admin_update_privacy_request(request_id: str, data: PrivacyRequestUpdate, db: Session = Depends(get_db), staff: User = Depends(require_privacy_admin)):
    row = db.query(PrivacyRequest).filter_by(id=request_id).with_for_update().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Privacy request not found")
    if data.status not in PRIVACY_TRANSITIONS.get(row.status, set()):
        raise HTTPException(status_code=409, detail="That privacy request status transition is not allowed")
    old_status = row.status
    row.status = data.status
    row.updated_at = datetime.now(timezone.utc)
    if data.status == "completed":
        row.completed_at = row.updated_at
    db.add(PrivacyRequestHistory(request_id=row.id, actor_user_id=staff.id, actor_type="staff", old_status=old_status,
                                 new_status=data.status, public_message=data.public_message.strip(), staff_note=(data.staff_note or "").strip() or None))
    if row.user_id is not None:
        account = db.query(User).filter_by(id=row.user_id).one_or_none()
        if account:
            subj, text_body, html_body = render_email_template(
                "privacy_request_status",
                request_id=row.id,
                status=data.status,
                public_message=data.public_message.strip(),
            )
            queue_email(db, event_type="privacy_request_status", recipient=account.email,
                        subject=subj,
                        body=text_body,
                        html_body=html_body,
                        idempotency_key=f"privacy-status:{row.id}:{data.status}:{uuid4()}")
    log_security_event(
        "privacy.request.admin_updated",
        user_id=staff.id,
        resource=f"privacy_request:{row.id}",
        metadata={"old_status": old_status, "new_status": data.status},
        db=db,
    )
    db.commit()
    return {"id": row.id, "status": row.status, "updated_at": row.updated_at}


@router.delete("/account")
def erase_account(data: DeleteAccountRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user), request: Request = None):
    if request is not None:
        limit_sensitive_privacy_operation("privacy-erasure", request, user.id)
    if not verify_password(data.password, get_stored_password_hash(db, user.id, user.password_hash)):
        raise HTTPException(status_code=403, detail="Password did not match. Your account was not deleted.")

    request_id = str(uuid4())
    try:
        db.add(PrivacyRequest(
            id=request_id, user_id=user.id, request_type="erasure", status="under_review",
            message="Account erasure requested by the authenticated user.",
        ))
        db.flush()
        prior_requests = db.query(PrivacyRequest).filter(PrivacyRequest.user_id == user.id).all()
        for privacy_request in prior_requests:
            final_status = "completed" if privacy_request.id == request_id else "cancelled"
            db.add(PrivacyRequestHistory(
                request_id=privacy_request.id, actor_user_id=user.id, actor_type="system",
                old_status=privacy_request.status, new_status=final_status,
                public_message="Account erasure completed; request receipt anonymized." if privacy_request.id == request_id else "Closed when the account was erased.",
            ))
        # Flush history rows while the account row still exists so their
        # actor_user_id FK is valid; they are anonymized to NULL below
        # before the users row is deleted.
        db.flush()
        # NULL any history rows acting on this account before the row is
        # deleted, so the FK on privacy_request_history.actor_user_id is
        # preserved. Requests are also anonymized below.
        db.execute(
            text("UPDATE privacy_request_history SET actor_user_id=NULL WHERE actor_user_id=:uid"),
            {"uid": user.id},
        )
        # Remove children before categories because income rows restrict category deletion.
        for table in (
            "tax_income_records", "tax_deductions", "tax_payments", "gst_invoices", "tax_profiles",
            "budgets", "user_savings_goals", "income_transactions", "expenses", "consent_events", "categories",
        ):
            db.execute(text(f"DELETE FROM {table} WHERE user_id=:uid"), {"uid": user.id})
        # Retain only a non-identifying completion receipt, without user linkage or request text.
        # Delete and anonymize account rows using a session-bound SECURITY
        # DEFINER function. The regular privacy_requests RLS policy correctly
        # prevents an app-role UPDATE from changing ownership to NULL.
        if sa_inspect(user).persistent:
            db.execute(text("""UPDATE privacy_requests SET user_id=NULL, message=NULL,
                status=CASE WHEN id=:request_id THEN 'completed' ELSE 'cancelled' END,
                completed_at=CURRENT_TIMESTAMP, updated_at=CURRENT_TIMESTAMP
                WHERE user_id=:uid"""), {"uid": user.id, "request_id": request_id})
            db.delete(user)
        elif db.bind and db.bind.dialect.name == "postgresql":
            deleted = db.execute(
                text("SELECT auth_complete_privacy_erasure(:uid, :request_id)"),
                {"uid": user.id, "request_id": request_id},
            ).scalar_one()
            if not deleted:
                raise RuntimeError("Controlled account deletion did not remove the account")
        else:
            db.execute(text("DELETE FROM users WHERE id=:uid"), {"uid": user.id})
        log_security_event(
            "privacy.account_erased",
            user_id=None,
            ip_address=request_ip(request) if request is not None else None,
            resource=f"privacy_request:{request_id}",
            db=db,
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        original = getattr(exc, "orig", None)
        logger.error(
            "Account erasure transaction failed (type=%s, sqlstate=%s, constraint=%s)",
            type(exc).__name__,
            getattr(original, "pgcode", None),
            getattr(getattr(original, "diag", None), "constraint_name", None),
        )
        raise HTTPException(status_code=500, detail="Account deletion did not complete. Your account was not changed.")
    return {
        "request_id": request_id,
        "status": "completed",
        "message": "Your SmartSpend account and application records were deleted. Backups and infrastructure logs may follow the hosting providers' documented retention cycles.",
    }


def _csv_safe(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = value.isoformat()
    elif hasattr(value, "isoformat"):
        value = value.isoformat()
    elif isinstance(value, Decimal):
        value = format(value, "f")
    else:
        value = str(value)
    if value.startswith(("=", ",", "-", "@", "\t", "\r")):
        return "'" + value
    return value