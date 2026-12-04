from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from .auth import get_current_user
from .database import get_db
from .models.user import User


router = APIRouter(tags=["Budgets and savings goals"])
APP_TIMEZONE = timezone(timedelta(hours=5, minutes=30))


class BudgetWrite(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)


class SavingsGoalWrite(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    target: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    saved: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)

    @model_validator(mode="after")
    def saved_cannot_exceed_target(self):
        if self.saved > self.target:
            raise ValueError("Saved amount cannot be greater than the goal amount")
        if not self.name.strip():
            raise ValueError("Enter a name for your savings goal")
        return self


def current_month_start(today: date | None = None) -> date:
    today = today or datetime.now(APP_TIMEZONE).date()
    return today.replace(day=1)


@router.get("/budgets/current")
def get_current_budget(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    month = current_month_start()
    row = db.execute(
        text("""SELECT amount FROM budgets
            WHERE user_id=:uid AND budget_month<=:month
            ORDER BY budget_month DESC LIMIT 1"""),
        {"uid": user.id, "month": month.isoformat()},
    ).first()
    return {"month": month.isoformat(), "amount": format(Decimal(row.amount), ".2f") if row else "0.00"}


@router.put("/budgets/current")
def save_current_budget(
    data: BudgetWrite,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    month = current_month_start()
    try:
        row = db.execute(
            text("""INSERT INTO budgets(user_id,budget_month,amount)
                VALUES(:uid,:month,:amount)
                ON CONFLICT(user_id,budget_month) DO UPDATE
                    SET amount=excluded.amount, updated_at=CURRENT_TIMESTAMP
                RETURNING budget_month,amount"""),
            {"uid": user.id, "month": month.isoformat(), "amount": format(data.amount, ".2f")},
        ).mappings().one()
        db.commit()
        saved_month = row["budget_month"]
        month_text = saved_month.isoformat() if isinstance(saved_month, date) else str(saved_month)
        return {"month": month_text, "amount": format(Decimal(row["amount"]), ".2f")}
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not save this spending limit") from exc


@router.get("/savings-goal")
def get_savings_goal(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    row = db.execute(
        text("SELECT id,name,target_amount,current_amount FROM user_savings_goals WHERE user_id=:uid"),
        {"uid": user.id},
    ).mappings().first()
    if row is None:
        return {"goal": None}
    target = Decimal(row["target_amount"])
    saved = Decimal(row["current_amount"])
    return {
        "goal": {
            "id": row["id"],
            "name": row["name"],
            "target": format(target, ".2f"),
            "saved": format(saved, ".2f"),
            "remaining": format(max(target - saved, Decimal("0")), ".2f"),
            "percentage": round(min(float(saved / target * 100), 100), 1),
        }
    }


@router.put("/savings-goal")
def save_savings_goal(
    data: SavingsGoalWrite,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        row = db.execute(
            text("""INSERT INTO user_savings_goals(user_id,name,target_amount,current_amount)
                VALUES(:uid,:name,:target,:saved)
                ON CONFLICT(user_id) DO UPDATE SET
                    name=excluded.name,
                    target_amount=excluded.target_amount,
                    current_amount=excluded.current_amount,
                    updated_at=CURRENT_TIMESTAMP
                RETURNING id,name,target_amount,current_amount"""),
            {"uid": user.id, "name": data.name.strip(), "target": format(data.target, ".2f"), "saved": format(data.saved, ".2f")},
        ).mappings().one()
        db.commit()
        target = Decimal(row["target_amount"])
        saved = Decimal(row["current_amount"])
        return {
            "goal": {
                "id": row["id"],
                "name": row["name"],
                "target": format(target, ".2f"),
                "saved": format(saved, ".2f"),
                "remaining": format(max(target - saved, Decimal("0")), ".2f"),
                "percentage": round(min(float(saved / target * 100), 100), 1),
            }
        }
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not save this savings goal") from exc
