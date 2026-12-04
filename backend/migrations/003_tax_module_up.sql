-- SmartSpend migration 003: individual tax records, payments, and GST invoices.
-- Additive only: existing user, income, expense, and category rows are untouched.
BEGIN;

CREATE TABLE tax_profiles (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tax_year VARCHAR(9) NOT NULL,
    taxpayer_type VARCHAR(20) NOT NULL DEFAULT 'individual' CHECK (taxpayer_type = 'individual'),
    residential_status VARCHAR(20) NOT NULL CHECK (residential_status IN ('resident', 'resident_not_ordinary', 'non_resident')),
    age_band VARCHAR(20) NOT NULL CHECK (age_band IN ('under_60', '60_to_79', '80_plus')),
    selected_regime VARCHAR(10) NOT NULL DEFAULT 'new' CHECK (selected_regime IN ('new', 'old')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT tax_profiles_user_year_uq UNIQUE (user_id, tax_year)
);

CREATE TABLE tax_income_records (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tax_year VARCHAR(9) NOT NULL,
    source VARCHAR(20) NOT NULL CHECK (source IN ('salary', 'business', 'freelance', 'rental', 'interest', 'other', 'capital_gains')),
    label VARCHAR(120) NOT NULL,
    amount NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
    amount_basis VARCHAR(40) NOT NULL CHECK (amount_basis IN ('salary_before_standard_deduction', 'taxable_amount', 'taxable_gain')),
    gain_type VARCHAR(20) CHECK (gain_type IS NULL OR gain_type IN ('stcg_196', 'ltcg_197', 'ltcg_198')),
    income_date DATE NOT NULL,
    description TEXT,
    confirmed_taxable BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX tax_income_user_year_date_idx ON tax_income_records (user_id, tax_year, income_date);

CREATE TABLE tax_deductions (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tax_year VARCHAR(9) NOT NULL,
    regime VARCHAR(10) NOT NULL CHECK (regime IN ('old', 'new')),
    category VARCHAR(80) NOT NULL,
    eligible_amount NUMERIC(14, 2) NOT NULL CHECK (eligible_amount > 0),
    description TEXT,
    eligibility_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX tax_deduction_user_year_regime_idx ON tax_deductions (user_id, tax_year, regime);

CREATE TABLE tax_payments (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tax_year VARCHAR(9) NOT NULL,
    payment_type VARCHAR(24) NOT NULL CHECK (payment_type IN ('tds', 'tcs', 'advance_tax', 'self_assessment', 'other')),
    amount NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
    payment_date DATE NOT NULL,
    reference VARCHAR(120),
    source_note TEXT,
    user_marked_supported BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX tax_payment_user_year_date_idx ON tax_payments (user_id, tax_year, payment_date);

CREATE TABLE gst_invoices (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    invoice_date DATE NOT NULL,
    supplier_name VARCHAR(160) NOT NULL,
    invoice_number VARCHAR(100),
    supplier_gstin VARCHAR(15),
    invoice_value NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (invoice_value >= 0),
    cgst NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (cgst >= 0),
    sgst NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (sgst >= 0),
    igst NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (igst >= 0),
    cess NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (cess >= 0),
    notes TEXT,
    source VARCHAR(20) NOT NULL DEFAULT 'manual',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT gst_invoice_inter_or_intra_state_check CHECK (NOT (igst > 0 AND (cgst > 0 OR sgst > 0)))
);
CREATE INDEX gst_invoice_user_date_idx ON gst_invoices (user_id, invoice_date);

COMMIT;
