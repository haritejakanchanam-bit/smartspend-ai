from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)

from ..database import Base


ID_TYPE = BigInteger().with_variant(Integer, "sqlite")


class Budget(Base):
    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint("user_id", "budget_month", name="budgets_user_month_uq"),
        CheckConstraint("amount > 0", name="budgets_amount_positive"),
    )

    id = Column(ID_TYPE, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    budget_month = Column(Date, nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class SavingsGoal(Base):
    __tablename__ = "user_savings_goals"
    __table_args__ = (
        UniqueConstraint("user_id", name="savings_goals_user_uq"),
        CheckConstraint("target_amount > 0", name="savings_goal_target_positive"),
        CheckConstraint("current_amount >= 0", name="savings_goal_current_nonnegative"),
    )

    id = Column(ID_TYPE, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    name = Column(String(120), nullable=False)
    target_amount = Column(Numeric(14, 2), nullable=False)
    current_amount = Column(Numeric(14, 2), nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
