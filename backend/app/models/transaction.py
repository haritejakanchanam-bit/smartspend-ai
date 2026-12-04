from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import relationship

from ..database import Base

ID_TYPE = BigInteger().with_variant(Integer, "sqlite")


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        CheckConstraint("kind IN ('expense', 'income')", name="categories_kind_check"),
        Index("categories_user_kind_name_uq", "user_id", "kind", text("lower(name)"), unique=True),
        Index("categories_user_kind_active_idx", "user_id", "kind", "is_active"),
    )

    id = Column(ID_TYPE, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(80), nullable=False)
    kind = Column(String(10), nullable=False)
    icon_key = Column(String(40), nullable=False)
    description = Column(String(240), nullable=False, default="")
    is_default = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("TRUE"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint("amount > 0", name="expenses_amount_positive"),
        Index("expenses_user_date_idx", "user_id", "transaction_date"),
        Index("expenses_user_category_date_idx", "user_id", "category_id", "transaction_date"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    category = Column(String, nullable=False)
    category_id = Column(BigInteger, ForeignKey("categories.id", ondelete="SET NULL"))
    description = Column(String)
    created_at = Column(DateTime(timezone=False))
    transaction_date = Column(Date)
    payment_method = Column(String(80))
    notes = Column(Text)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    category_record = relationship(Category, foreign_keys=[category_id])


class IncomeTransaction(Base):
    __tablename__ = "income_transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="income_transactions_amount_check"),
        Index("income_transactions_user_date_idx", "user_id", "transaction_date"),
        Index("income_transactions_user_category_date_idx", "user_id", "category_id", "transaction_date"),
    )

    id = Column(ID_TYPE, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    category_id = Column(BigInteger, ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    description = Column(String(240), nullable=False)
    transaction_date = Column(Date, nullable=False)
    payment_method = Column(String(80))
    notes = Column(Text)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    category_record = relationship(Category)
