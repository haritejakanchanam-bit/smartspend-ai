from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import text

from .database import engine, Base
from . import auth


# ============================================================
# SMARTSPEND API
# ============================================================

app = FastAPI(
    title="SmartSpend API",
    description="SmartSpend Personal Finance API",
    version="2.0.0",
)


# ============================================================
# AUTHENTICATION ROUTER
# ============================================================

app.include_router(auth.router)


# ============================================================
# CORS
# ============================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# DATABASE
# ============================================================

Base.metadata.create_all(bind=engine)


# ============================================================
# PYDANTIC MODELS
# ============================================================

class ExpenseCreate(BaseModel):
    amount: float = Field(gt=0)
    category: str = Field(min_length=1)
    description: Optional[str] = None
    user_id: Optional[int] = None


class ExpenseUpdate(BaseModel):
    amount: Optional[float] = Field(default=None, gt=0)
    category: Optional[str] = Field(default=None, min_length=1)
    description: Optional[str] = None


class IncomeUpdate(BaseModel):
    monthly_income: float = Field(ge=0)


class SavingsGoalUpdate(BaseModel):
    target: float = Field(gt=0)


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def row_to_expense(row):
    return {
        "id": row.id,
        "user_id": row.user_id,
        "amount": float(row.amount or 0),
        "category": row.category,
        "description": row.description,
        "created_at": (
            row.created_at.isoformat()
            if row.created_at
            else None
        ),
    }


def get_default_user(connection, user_id=None):
    if user_id is None:
        result = connection.execute(
            text(
                """
                SELECT id, name, email, monthly_income
                FROM users
                ORDER BY id
                LIMIT 1
                """
            )
        )
    else:
        result = connection.execute(
            text(
                """
                SELECT id, name, email, monthly_income
                FROM users
                WHERE id = :user_id
                LIMIT 1
                """
            ),
            {"user_id": user_id},
        )

    return result.fetchone()


def get_user_or_404(connection, user_id=None):
    user = get_default_user(connection, user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found",
        )

    return user


def calculate_savings(income, expenses):
    income = float(income or 0)
    expenses = float(expenses or 0)

    balance = income - expenses

    if income > 0:
        rate = (balance / income) * 100
    else:
        rate = 0

    return balance, round(rate, 1)


# ============================================================
# HOME
# ============================================================

@app.get("/")
def home():
    return {
        "message": "SmartSpend API is running",
        "status": "success",
        "version": "2.0.0",
    }


@app.get("/health")
def health():
    return {
        "status": "healthy",
        "database": "connected",
    }


@app.get("/api")
def api_status():
    return {
        "message": "SmartSpend API",
        "version": "2.0.0",
        "endpoints": {
            "dashboard": "/dashboard",
            "expenses": "/expenses",
            "summary": "/expenses/summary/{user_id}",
            "settings": "/settings",
            "income": "/settings/income",
            "analytics": "/analytics",
            "ai_insights": "/ai-insights",
            "savings_goal": "/savings-goal",
        },
    }


# ============================================================
# SETTINGS
# ============================================================

@app.get("/settings")
def get_settings():
    try:
        with engine.connect() as connection:
            user = get_default_user(connection)

            if user is None:
                return {
                    "id": 1,
                    "name": "SmartSpend User",
                    "email": "",
                    "monthly_income": 0,
                }

            return {
                "id": user.id,
                "name": user.name,
                "email": user.email,
                "monthly_income": float(
                    user.monthly_income or 0
                ),
            }

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not load settings: {exc}",
        )


# ============================================================
# UPDATE MONTHLY INCOME
# ============================================================

@app.put("/settings/income")
def update_income(data: IncomeUpdate):
    try:
        with engine.begin() as connection:
            user = get_user_or_404(connection)

            connection.execute(
                text(
                    """
                    UPDATE users
                    SET monthly_income = :monthly_income
                    WHERE id = :user_id
                    """
                ),
                {
                    "monthly_income": data.monthly_income,
                    "user_id": user.id,
                },
            )

            return {
                "message": "Monthly income updated successfully",
                "monthly_income": data.monthly_income,
            }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not update income: {exc}",
        )


# ============================================================
# GET ALL EXPENSES
# ============================================================

@app.get("/expenses")
def get_all_expenses():
    try:
        with engine.connect() as connection:
            result = connection.execute(
                text(
                    """
                    SELECT
                        id,
                        user_id,
                        amount,
                        category,
                        description,
                        created_at
                    FROM expenses
                    ORDER BY created_at DESC NULLS LAST, id DESC
                    """
                )
            )

            return [
                row_to_expense(row)
                for row in result.fetchall()
            ]

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not load expenses: {exc}",
        )


# ============================================================
# GET EXPENSES BY USER
# ============================================================

@app.get("/expenses/{user_id}")
@app.get("/expenses/user/{user_id}")
def get_user_expenses(user_id: int):
    try:
        with engine.connect() as connection:
            result = connection.execute(
                text(
                    """
                    SELECT
                        id,
                        user_id,
                        amount,
                        category,
                        description,
                        created_at
                    FROM expenses
                    WHERE user_id = :user_id
                    ORDER BY created_at DESC NULLS LAST, id DESC
                    """
                ),
                {"user_id": user_id},
            )

            return [
                row_to_expense(row)
                for row in result.fetchall()
            ]

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not load user expenses: {exc}",
        )


# ============================================================
# ADD EXPENSE
# ============================================================

@app.post("/expenses")
def add_expense(
    expense: Optional[ExpenseCreate] = None,
    amount: Optional[float] = None,
    category: Optional[str] = None,
    description: Optional[str] = None,
    user_id: Optional[int] = None,
):
    final_amount = (
        expense.amount
        if expense is not None
        else amount
    )

    final_category = (
        expense.category
        if expense is not None
        else category
    )

    final_description = (
        expense.description
        if expense is not None
        else description
    )

    final_user_id = (
        expense.user_id
        if expense is not None
        and expense.user_id is not None
        else user_id
    )

    if final_amount is None:
        raise HTTPException(
            status_code=400,
            detail="Amount is required",
        )

    if final_amount <= 0:
        raise HTTPException(
            status_code=400,
            detail="Amount must be greater than 0",
        )

    if not final_category:
        raise HTTPException(
            status_code=400,
            detail="Category is required",
        )

    final_category = final_category.strip()

    if not final_category:
        raise HTTPException(
            status_code=400,
            detail="Category cannot be empty",
        )

    try:
        with engine.begin() as connection:
            user = get_user_or_404(
                connection,
                final_user_id,
            )

            result = connection.execute(
                text(
                    """
                    INSERT INTO expenses
                    (
                        user_id,
                        amount,
                        category,
                        description
                    )
                    VALUES
                    (
                        :user_id,
                        :amount,
                        :category,
                        :description
                    )
                    RETURNING
                        id,
                        user_id,
                        amount,
                        category,
                        description,
                        created_at
                    """
                ),
                {
                    "user_id": user.id,
                    "amount": final_amount,
                    "category": final_category,
                    "description": final_description,
                },
            )

            new_expense = result.fetchone()

            if new_expense is None:
                raise HTTPException(
                    status_code=500,
                    detail="Expense was not created",
                )

            return row_to_expense(new_expense)

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not add expense: {exc}",
        )


# ============================================================
# EXPENSE SUMMARY
# ============================================================

@app.get("/expenses/summary/{user_id}")
def get_expense_summary(user_id: int):
    try:
        with engine.connect() as connection:
            total = connection.execute(
                text(
                    """
                    SELECT COALESCE(SUM(amount), 0)
                    FROM expenses
                    WHERE user_id = :user_id
                    """
                ),
                {"user_id": user_id},
            ).scalar() or 0

            count = connection.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM expenses
                    WHERE user_id = :user_id
                    """
                ),
                {"user_id": user_id},
            ).scalar() or 0

            category_rows = connection.execute(
                text(
                    """
                    SELECT
                        category,
                        COALESCE(SUM(amount), 0) AS total
                    FROM expenses
                    WHERE user_id = :user_id
                    GROUP BY category
                    ORDER BY total DESC
                    """
                ),
                {"user_id": user_id},
            ).fetchall()

            categories = []

            for row in category_rows:
                categories.append(
                    {
                        "category": row.category,
                        "amount": float(row.total or 0),
                    }
                )

            return {
                "user_id": user_id,
                "total_expenses": float(total),
                "expense_count": int(count),
                "categories": categories,
            }

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not calculate summary: {exc}",
        )


# ============================================================
# UPDATE EXPENSE
# ============================================================

@app.put("/expenses/{expense_id}")
def update_expense(
    expense_id: int,
    expense: ExpenseUpdate,
):
    updates = []
    values = {
        "expense_id": expense_id,
    }

    if expense.amount is not None:
        updates.append("amount = :amount")
        values["amount"] = expense.amount

    if expense.category is not None:
        category = expense.category.strip()

        if not category:
            raise HTTPException(
                status_code=400,
                detail="Category cannot be empty",
            )

        updates.append("category = :category")
        values["category"] = category

    if expense.description is not None:
        updates.append("description = :description")
        values["description"] = expense.description

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No fields provided for update",
        )

    try:
        with engine.begin() as connection:
            result = connection.execute(
                text(
                    f"""
                    UPDATE expenses
                    SET {", ".join(updates)}
                    WHERE id = :expense_id
                    """
                ),
                values,
            )

            if result.rowcount == 0:
                raise HTTPException(
                    status_code=404,
                    detail="Expense not found",
                )

            updated = connection.execute(
                text(
                    """
                    SELECT
                        id,
                        user_id,
                        amount,
                        category,
                        description,
                        created_at
                    FROM expenses
                    WHERE id = :expense_id
                    """
                ),
                {
                    "expense_id": expense_id,
                },
            ).fetchone()

            return row_to_expense(updated)

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not update expense: {exc}",
        )


# ============================================================
# DELETE EXPENSE
# ============================================================

@app.delete("/expenses/{expense_id}")
def delete_expense(expense_id: int):
    try:
        with engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    DELETE FROM expenses
                    WHERE id = :expense_id
                    """
                ),
                {
                    "expense_id": expense_id,
                },
            )

            if result.rowcount == 0:
                raise HTTPException(
                    status_code=404,
                    detail="Expense not found",
                )

            return {
                "message": "Expense deleted successfully",
                "expense_id": expense_id,
            }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not delete expense: {exc}",
        )


# ============================================================
# DASHBOARD
# ============================================================

@app.get("/dashboard")
def dashboard():
    try:
        with engine.connect() as connection:
            user = get_user_or_404(connection)
            user_id = user.id

            monthly_income = float(
                user.monthly_income or 0
            )

            total_expenses = float(
                connection.execute(
                    text(
                        """
                        SELECT COALESCE(SUM(amount), 0)
                        FROM expenses
                        WHERE user_id = :user_id
                        """
                    ),
                    {
                        "user_id": user_id,
                    },
                ).scalar() or 0
            )

            balance, savings_rate = calculate_savings(
                monthly_income,
                total_expenses,
            )

            recent_rows = connection.execute(
                text(
                    """
                    SELECT
                        id,
                        user_id,
                        amount,
                        category,
                        description,
                        created_at
                    FROM expenses
                    WHERE user_id = :user_id
                    ORDER BY created_at DESC NULLS LAST, id DESC
                    LIMIT 10
                    """
                ),
                {
                    "user_id": user_id,
                },
            ).fetchall()

            category_rows = connection.execute(
                text(
                    """
                    SELECT
                        category,
                        COALESCE(SUM(amount), 0) AS total
                    FROM expenses
                    WHERE user_id = :user_id
                    GROUP BY category
                    ORDER BY total DESC
                    """
                ),
                {
                    "user_id": user_id,
                },
            ).fetchall()

            category_summary = []

            for row in category_rows:
                category_summary.append(
                    {
                        "category": row.category,
                        "amount": float(row.total or 0),
                    }
                )

            return {
                "user": {
                    "id": user.id,
                    "name": user.name,
                    "email": user.email,
                },
                "total_balance": balance,
                "monthly_income": monthly_income,
                "monthly_expenses": total_expenses,
                "savings": balance,
                "savings_rate": savings_rate,
                "recent_expenses": [
                    row_to_expense(row)
                    for row in recent_rows
                ],
                "category_summary": category_summary,
            }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not load dashboard: {exc}",
        )


# ============================================================
# ANALYTICS
# ============================================================

@app.get("/analytics")
def analytics():
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT
                        category,
                        COALESCE(SUM(amount), 0) AS total
                    FROM expenses
                    GROUP BY category
                    ORDER BY total DESC
                    """
                )
            ).fetchall()

            total_spending = sum(
                float(row.total or 0)
                for row in rows
            )

            categories = []

            for row in rows:
                amount = float(row.total or 0)

                percentage = (
                    amount / total_spending * 100
                    if total_spending > 0
                    else 0
                )

                categories.append(
                    {
                        "category": row.category,
                        "amount": amount,
                        "percentage": round(
                            percentage,
                            1,
                        ),
                    }
                )

            return {
                "total_spending": total_spending,
                "categories": categories,
            }

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not load analytics: {exc}",
        )


# ============================================================
# AI INSIGHTS
# ============================================================

@app.get("/ai-insights")
def ai_insights():
    try:
        with engine.connect() as connection:
            user = get_user_or_404(connection)

            monthly_income = float(
                user.monthly_income or 0
            )

            rows = connection.execute(
                text(
                    """
                    SELECT
                        category,
                        COALESCE(SUM(amount), 0) AS total
                    FROM expenses
                    WHERE user_id = :user_id
                    GROUP BY category
                    ORDER BY total DESC
                    """
                ),
                {
                    "user_id": user.id,
                },
            ).fetchall()

            total_spending = sum(
                float(row.total or 0)
                for row in rows
            )

            savings = monthly_income - total_spending

            savings_rate = (
                savings / monthly_income * 100
                if monthly_income > 0
                else 0
            )

            if not rows:
                return {
                    "recommendation": (
                        "Start adding expenses to receive "
                        "personalized SmartSpend insights."
                    ),
                    "highest_category": None,
                    "highest_amount": 0,
                    "total_spending": 0,
                    "savings_rate": round(
                        savings_rate,
                        1,
                    ),
                }

            highest_category = rows[0].category

            highest_amount = float(
                rows[0].total or 0
            )

            recommendation = (
                f"Your highest spending category is "
                f"{highest_category}. "
                f"You have spent "
                f"${highest_amount:,.0f} "
                f"in this category."
            )

            if monthly_income > 0:
                spending_percentage = (
                    total_spending
                    / monthly_income
                    * 100
                )

                if spending_percentage >= 80:
                    recommendation += (
                        " Your spending is high compared "
                        "with your monthly income. "
                        "Consider reducing unnecessary expenses."
                    )

                elif spending_percentage <= 50:
                    recommendation += (
                        " Excellent! You are keeping your "
                        "spending well below your income."
                    )

            return {
                "recommendation": recommendation,
                "highest_category": highest_category,
                "highest_amount": highest_amount,
                "total_spending": total_spending,
                "savings_rate": round(
                    savings_rate,
                    1,
                ),
            }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not generate AI insights: {exc}",
        )


# ============================================================
# SAVINGS GOAL
# ============================================================

@app.get("/savings-goal")
def get_savings_goal():
    try:
        with engine.connect() as connection:
            user = get_user_or_404(connection)

            table_check = connection.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.tables
                        WHERE table_name = 'savings_goals'
                    )
                    """
                )
            ).scalar()

            if not table_check:
                return {
                    "goal": None,
                    "message": "No savings goal configured",
                }

            goal = connection.execute(
                text(
                    """
                    SELECT
                        id,
                        name,
                        target_amount,
                        current_amount
                    FROM savings_goals
                    WHERE user_id = :user_id
                    ORDER BY id DESC
                    LIMIT 1
                    """
                ),
                {
                    "user_id": user.id,
                },
            ).fetchone()

            if goal is None:
                return {
                    "goal": None,
                    "message": "No savings goal configured",
                }

            target = float(
                goal.target_amount or 0
            )

            current = float(
                goal.current_amount or 0
            )

            percentage = (
                current / target * 100
                if target > 0
                else 0
            )

            return {
                "goal": {
                    "id": goal.id,
                    "name": goal.name,
                    "target": target,
                    "saved": current,
                    "remaining": max(
                        target - current,
                        0,
                    ),
                    "percentage": round(
                        min(percentage, 100),
                        1,
                    ),
                }
            }

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not load savings goal: {exc}",
        )


# ============================================================
# RUN MESSAGE / TEST
# ============================================================

@app.get("/test")
def test():
    return {
        "message": "SmartSpend backend is working correctly"
    }