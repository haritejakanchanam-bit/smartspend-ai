from sqlalchemy import (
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
    UniqueConstraint,
    func,
)

from ..database import Base


class TaxProfile(Base):
    __tablename__ = "tax_profiles"
    __table_args__ = (
        UniqueConstraint("user_id", "tax_year", name="tax_profiles_user_year_uq"),
        CheckConstraint("taxpayer_type = 'individual'", name="tax_profiles_type_check"),
        CheckConstraint("residential_status IN ('resident', 'resident_not_ordinary', 'non_resident')", name="tax_profiles_residency_check"),
        CheckConstraint("age_band IN ('under_60', '60_to_79', '80_plus')", name="tax_profiles_age_check"),
        CheckConstraint("selected_regime IN ('new', 'old')", name="tax_profiles_regime_check"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    tax_year = Column(String(9), nullable=False)
    taxpayer_type = Column(String(20), nullable=False, default="individual")
    residential_status = Column(String(20), nullable=False)
    age_band = Column(String(20), nullable=False)
    selected_regime = Column(String(10), nullable=False, default="new")
    income_data_complete = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class TaxIncomeRecord(Base):
    __tablename__ = "tax_income_records"
    __table_args__ = (
        CheckConstraint("source IN ('salary', 'business', 'freelance', 'rental', 'interest', 'other', 'capital_gains')", name="tax_income_source_check"),
        CheckConstraint("amount_basis IN ('salary_before_standard_deduction', 'taxable_amount', 'taxable_gain')", name="tax_income_basis_check"),
        CheckConstraint("amount > 0", name="tax_income_amount_positive"),
        CheckConstraint("gain_type IS NULL OR gain_type IN ('stcg_196', 'ltcg_197', 'ltcg_198')", name="tax_income_gain_type_check"),
        Index("tax_income_user_year_date_idx", "user_id", "tax_year", "income_date"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    tax_year = Column(String(9), nullable=False)
    source = Column(String(20), nullable=False)
    label = Column(String(120), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    amount_basis = Column(String(40), nullable=False)
    gain_type = Column(String(20))
    income_date = Column(Date, nullable=False)
    description = Column(Text)
    confirmed_taxable = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class TaxDeduction(Base):
    __tablename__ = "tax_deductions"
    __table_args__ = (
        CheckConstraint("regime IN ('old', 'new')", name="tax_deduction_regime_check"),
        CheckConstraint("eligible_amount > 0", name="tax_deduction_amount_positive"),
        Index("tax_deduction_user_year_regime_idx", "user_id", "tax_year", "regime"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    tax_year = Column(String(9), nullable=False)
    regime = Column(String(10), nullable=False)
    category = Column(String(80), nullable=False)
    eligible_amount = Column(Numeric(14, 2), nullable=False)
    description = Column(Text)
    eligibility_confirmed = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class TaxPayment(Base):
    __tablename__ = "tax_payments"
    __table_args__ = (
        CheckConstraint("payment_type IN ('tds', 'tcs', 'advance_tax', 'self_assessment', 'other')", name="tax_payment_type_check"),
        CheckConstraint("amount > 0", name="tax_payment_amount_positive"),
        Index("tax_payment_user_year_date_idx", "user_id", "tax_year", "payment_date"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    tax_year = Column(String(9), nullable=False)
    payment_type = Column(String(24), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    payment_date = Column(Date, nullable=False)
    reference = Column(String(120))
    source_note = Column(Text)
    user_marked_supported = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class GSTInvoice(Base):
    __tablename__ = "gst_invoices"
    __table_args__ = (
        CheckConstraint("invoice_value >= 0", name="gst_invoice_value_nonnegative"),
        CheckConstraint("cgst >= 0 AND sgst >= 0 AND igst >= 0 AND cess >= 0", name="gst_invoice_tax_nonnegative"),
        CheckConstraint("NOT (igst > 0 AND (cgst > 0 OR sgst > 0))", name="gst_invoice_inter_or_intra_state_check"),
        Index("gst_invoice_user_date_idx", "user_id", "invoice_date"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    invoice_date = Column(Date, nullable=False)
    supplier_name = Column(String(160), nullable=False)
    invoice_number = Column(String(100))
    supplier_gstin = Column(String(15))
    invoice_value = Column(Numeric(14, 2), nullable=False, default=0)
    cgst = Column(Numeric(14, 2), nullable=False, default=0)
    sgst = Column(Numeric(14, 2), nullable=False, default=0)
    igst = Column(Numeric(14, 2), nullable=False, default=0)
    cess = Column(Numeric(14, 2), nullable=False, default=0)
    notes = Column(Text)
    source = Column(String(20), nullable=False, default="manual")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
