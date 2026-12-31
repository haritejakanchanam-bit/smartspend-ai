from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .auth import get_current_user
from .database import get_db
from .models.user import User

router = APIRouter(tags=["Categories and transactions"])
APP_TIMEZONE = timezone(timedelta(hours=5, minutes=30))


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["expense", "income"]
    icon_key: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=240)


class CategoryUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    icon_key: Optional[str] = Field(default=None, min_length=1, max_length=40)
    description: Optional[str] = Field(default=None, max_length=240)
    is_active: Optional[bool] = None


class TransactionCreate(BaseModel):
    kind: Literal["expense", "income"]
    category_id: int = Field(gt=0)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    description: str = Field(min_length=1, max_length=240)
    transaction_date: date
    payment_method: Optional[str] = Field(default=None, max_length=80)
    notes: Optional[str] = Field(default=None, max_length=2000)


class TransactionUpdate(BaseModel):
    category_id: Optional[int] = Field(default=None, gt=0)
    amount: Optional[Decimal] = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    description: Optional[str] = Field(default=None, min_length=1, max_length=240)
    transaction_date: Optional[date] = None
    payment_method: Optional[str] = Field(default=None, max_length=80)
    notes: Optional[str] = Field(default=None, max_length=2000)


def month_span(today: date):
    start = today.replace(day=1)
    previous_end = start - timedelta(days=1)
    previous_start = previous_end.replace(day=1)
    return start, today, previous_start, previous_end


def _category_or_404(db: Session, user_id: int, category_id: int, kind: str, *, active=True):
    query = "SELECT id, user_id, name, kind, icon_key, description, is_default, is_active FROM categories WHERE id=:id AND user_id=:user_id AND kind=:kind"
    params = {"id": category_id, "user_id": user_id, "kind": kind}
    if active:
        query += " AND is_active=TRUE"
    row = db.execute(text(query), params).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Category not found or no longer available")
    return dict(row)


def _record(kind: str, row):
    result = dict(row)
    result["kind"] = kind
    result["amount"] = format(Decimal(result["amount"]), ".2f")
    return result


def _transaction_select(kind: str):
    if kind == "expense":
        return """SELECT e.id, e.user_id, e.category_id, c.name AS category_name,
                         e.amount, e.description, e.transaction_date, e.payment_method,
                         e.notes, e.created_at, e.updated_at
                  FROM expenses e JOIN categories c ON c.id=e.category_id
                  WHERE e.user_id=:user_id"""
    return """SELECT i.id, i.user_id, i.category_id, c.name AS category_name,
                     i.amount, i.description, i.transaction_date, i.payment_method,
                     i.notes, i.created_at, i.updated_at
              FROM income_transactions i JOIN categories c ON c.id=i.category_id
              WHERE i.user_id=:user_id"""


@router.get("/categories")
def list_categories(
    kind: Literal["expense", "income"] = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = db.execute(text("""SELECT id,name,kind,icon_key,description,is_default,is_active
        FROM categories WHERE user_id=:uid AND kind=:kind ORDER BY is_default DESC, name"""),
        {"uid": user.id, "kind": kind}).mappings().all()
    return [dict(row) for row in rows]


@router.post("/categories", status_code=status.HTTP_201_CREATED)
def create_category(
    data: CategoryCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Category name cannot be empty")
    try:
        row = db.execute(text("""INSERT INTO categories(user_id,name,kind,icon_key,description,is_default)
            VALUES(:uid,:name,:kind,:icon,:description,FALSE)
            RETURNING id,name,kind,icon_key,description,is_default,is_active"""),
            {"uid": user.id, "name": name, "kind": data.kind,
             "icon": data.icon_key, "description": data.description.strip()}).mappings().one()
        db.commit()
        return dict(row)
    except Exception as exc:
        db.rollback()
        if "categories_user_kind_name_uq" in str(exc) or "unique" in str(exc).lower():
            raise HTTPException(status_code=409, detail="A category with this name already exists") from exc
        raise HTTPException(status_code=500, detail="Could not save this category") from exc


@router.patch("/categories/{category_id}")
def update_category(
    category_id: int,
    data: CategoryUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="Choose a category detail to change")
    existing = db.execute(text("SELECT id,is_default FROM categories WHERE id=:id AND user_id=:uid"),
                          {"id": category_id, "uid": user.id}).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Category not found")
    if existing["is_default"] and updates.keys() - {"is_active"}:
        raise HTTPException(status_code=400, detail="Default category names and icons cannot be changed")
    fields = {"name": "name", "icon_key": "icon_key", "description": "description", "is_active": "is_active"}
    assignments = []
    params = {"id": category_id, "uid": user.id}
    for key, value in updates.items():
        if key == "name" and not value.strip():
            raise HTTPException(status_code=400, detail="Category name cannot be empty")
        assignments.append(f"{fields[key]}=:{key}")
        params[key] = value.strip() if isinstance(value, str) else value
    assignments.append("updated_at=CURRENT_TIMESTAMP")
    try:
        row = db.execute(text(f"UPDATE categories SET {','.join(assignments)} WHERE id=:id AND user_id=:uid RETURNING id,name,kind,icon_key,description,is_default,is_active"), params).mappings().one()
        db.commit()
        return dict(row)
    except Exception as exc:
        db.rollback()
        if "categories_user_kind_name_uq" in str(exc) or "unique" in str(exc).lower():
            raise HTTPException(status_code=409, detail="A category with this name already exists") from exc
        raise HTTPException(status_code=500, detail="Could not update this category") from exc


@router.get("/categories/{category_id}/summary")
def category_summary(
    category_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=400, detail="Start date must be on or before end date")
    category = db.execute(text("SELECT id,name,kind,icon_key,description,is_active FROM categories WHERE id=:id AND user_id=:uid"),
                          {"id": category_id, "uid": user.id}).mappings().first()
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
    kind = category["kind"]
    table = "expenses" if kind == "expense" else "income_transactions"
    today = datetime.now(APP_TIMEZONE).date()
    month_start, today, previous_start, previous_end = month_span(today)
    sums = db.execute(text(f"""SELECT COALESCE(SUM(amount),0) AS total,
        COUNT(*) AS count,
        COALESCE(SUM(amount) FILTER (WHERE transaction_date BETWEEN :month_start AND :today),0) AS current_month,
        COALESCE(SUM(amount) FILTER (WHERE transaction_date BETWEEN :previous_start AND :previous_end),0) AS previous_month,
        COUNT(*) FILTER (WHERE transaction_date BETWEEN :month_start AND :today) AS current_count,
        COUNT(*) FILTER (WHERE transaction_date BETWEEN :previous_start AND :previous_end) AS previous_count
        FROM {table} WHERE user_id=:uid AND category_id=:cid"""),
        {"uid": user.id, "cid": category_id, "month_start": month_start.isoformat(),
         "today": today.isoformat(), "previous_start": previous_start.isoformat(), "previous_end": previous_end.isoformat()}).mappings().one()
    filtered_conditions = ["user_id=:uid", "category_id=:cid"]
    filtered_params = {"uid": user.id, "cid": category_id}
    if start_date:
        filtered_conditions.append("transaction_date>=:start_date")
        filtered_params["start_date"] = start_date.isoformat()
    if end_date:
        filtered_conditions.append("transaction_date<=:end_date")
        filtered_params["end_date"] = end_date.isoformat()
    filtered = db.execute(text(f"SELECT COALESCE(SUM(amount),0) AS total, COUNT(*) AS count FROM {table} WHERE {' AND '.join(filtered_conditions)}"), filtered_params).mappings().one()
    recent = db.execute(text(_transaction_select(kind) + " AND " + ("e" if kind == "expense" else "i") + ".category_id=:cid ORDER BY "+("e" if kind == "expense" else "i")+".transaction_date DESC NULLS LAST, "+("e" if kind == "expense" else "i")+".id DESC LIMIT 10"),
        {"user_id": user.id, "cid": category_id}).mappings().all()
    total = Decimal(sums["total"])
    count = int(sums["count"])
    return {
        "category": dict(category), "total": format(total, ".2f"),
        "current_month": format(Decimal(sums["current_month"]), ".2f"),
        "previous_month": format(Decimal(sums["previous_month"]), ".2f"),
        "filtered_total": format(Decimal(filtered["total"]), ".2f"),
        "filtered_count": int(filtered["count"]),
        "transaction_count": count,
        "average_transaction": format((total / count).quantize(Decimal("0.01")) if count else Decimal("0.00"), ".2f"),
        "current_month_count": int(sums["current_count"]),
        "previous_month_count": int(sums["previous_count"]),
        "recent_transactions": [_record(kind, row) for row in recent],
        "period": {"current_start": month_start, "current_end": today,
                   "previous_start": previous_start, "previous_end": previous_end},
    }


@router.get("/transactions")
def list_transactions(
    kind: Literal["expense", "income"],
    category_id: Optional[int] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    search: Optional[str] = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=400, detail="Start date must be on or before end date")
    alias = "e" if kind == "expense" else "i"
    base = _transaction_select(kind)
    conditions = []
    params = {"user_id": user.id, "limit": limit, "offset": offset}
    if category_id is not None:
        conditions.append(f"{alias}.category_id=:category_id")
        params["category_id"] = category_id
    if start_date:
        conditions.append(f"{alias}.transaction_date>=:start_date")
        params["start_date"] = start_date.isoformat()
    if end_date:
        conditions.append(f"{alias}.transaction_date<=:end_date")
        params["end_date"] = end_date.isoformat()
    if search:
        conditions.append(f"({alias}.description ILIKE :search OR {alias}.notes ILIKE :search)")
        params["search"] = f"%{search.strip()}%"
    where = " AND " + " AND ".join(conditions) if conditions else ""
    rows = db.execute(text(base + where + f" ORDER BY {alias}.transaction_date DESC NULLS LAST,{alias}.id DESC LIMIT :limit OFFSET :offset"), params).mappings().all()
    count = db.execute(text(f"SELECT COUNT(*) FROM {('expenses' if kind == 'expense' else 'income_transactions')} {alias} WHERE {alias}.user_id=:user_id" + where), params).scalar_one()
    return {"items": [_record(kind, row) for row in rows], "total": count, "limit": limit, "offset": offset}


@router.get("/transactions/{kind}/{transaction_id}")
def get_transaction(
    kind: Literal["expense", "income"], transaction_id: int,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    alias = "e" if kind == "expense" else "i"
    row = db.execute(text(_transaction_select(kind) + f" AND {alias}.id=:id"), {"user_id": user.id, "id": transaction_id}).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return _record(kind, row)


def _active_category(db: Session, user_id: int, category_id: int, kind: str):
    return _category_or_404(db, user_id, category_id, kind, active=True)


@router.post("/transactions", status_code=status.HTTP_201_CREATED)
def create_transaction(data: TransactionCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    category = _active_category(db, user.id, data.category_id, data.kind)
    params = {"uid": user.id, "cid": category["id"], "amount": format(data.amount, ".2f"),
              "description": data.description.strip(), "day": data.transaction_date.isoformat(),
              "payment": data.payment_method, "notes": data.notes}
    if data.kind == "expense":
        query = """INSERT INTO expenses(user_id,amount,category,category_id,description,transaction_date,payment_method,notes,created_at,updated_at)
        VALUES(:uid,:amount,:category,:cid,:description,:day,:payment,:notes,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
        RETURNING id"""
        params["category"] = category["name"]
    else:
        query = """INSERT INTO income_transactions(user_id,category_id,amount,description,transaction_date,payment_method,notes)
        VALUES(:uid,:cid,:amount,:description,:day,:payment,:notes) RETURNING id"""
    transaction_id = db.execute(text(query), params).scalar_one()
    db.commit()
    return get_transaction(data.kind, transaction_id, db, user)


@router.patch("/transactions/{kind}/{transaction_id}")
def update_transaction(kind: Literal["expense", "income"], transaction_id: int, data: TransactionUpdate,
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    table = "expenses" if kind == "expense" else "income_transactions"
    current = db.execute(text(f"SELECT id,category_id FROM {table} WHERE id=:id AND user_id=:uid"), {"id": transaction_id, "uid": user.id}).mappings().first()
    if not current:
        raise HTTPException(status_code=404, detail="Transaction not found")
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="Choose a transaction detail to change")
    params = {"id": transaction_id, "uid": user.id}
    if "category_id" in updates:
        category = _active_category(db, user.id, updates["category_id"], kind)
        updates["category_id"] = category["id"]
        if kind == "expense":
            updates["category"] = category["name"]
    assignments = []
    allowed = {"amount", "category_id", "description", "transaction_date", "payment_method", "notes", "category"}
    for key, value in updates.items():
        if key not in allowed:
            continue
        assignments.append(f"{key}=:{key}")
        if key == "transaction_date" and isinstance(value, date):
            value = value.isoformat()
        if key == "amount" and isinstance(value, Decimal):
            # Raw SQL parameter binding: sqlite3 cannot bind Decimal
            # (psycopg2 can). Format like create_transaction does.
            value = format(value, ".2f")
        params[key] = value.strip() if isinstance(value, str) and key == "description" else value
    assignments.append("updated_at=CURRENT_TIMESTAMP")
    db.execute(text(f"UPDATE {table} SET {','.join(assignments)} WHERE id=:id AND user_id=:uid"), params)
    db.commit()
    return get_transaction(kind, transaction_id, db, user)


@router.delete("/transactions/{kind}/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(kind: Literal["expense", "income"], transaction_id: int,
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    table = "expenses" if kind == "expense" else "income_transactions"
    result = db.execute(text(f"DELETE FROM {table} WHERE id=:id AND user_id=:uid"), {"id": transaction_id, "uid": user.id})
    if result.rowcount == 0:
        db.rollback()
        raise HTTPException(status_code=404, detail="Transaction not found")
    db.commit()
