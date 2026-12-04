-- SmartSpend migration 001: category metadata and separate income records.
-- Additive: preserves the existing users and expenses rows and category text.
BEGIN;

CREATE TABLE categories (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(80) NOT NULL,
    kind VARCHAR(10) NOT NULL CHECK (kind IN ('expense', 'income')),
    icon_key VARCHAR(40) NOT NULL,
    description VARCHAR(240) NOT NULL DEFAULT '',
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX categories_user_kind_name_uq
    ON categories (user_id, kind, LOWER(name));
CREATE INDEX categories_user_kind_active_idx
    ON categories (user_id, kind, is_active);

INSERT INTO categories (user_id, name, kind, icon_key, description, is_default)
SELECT u.id, d.name, d.kind, d.icon_key, d.description, TRUE
FROM users AS u
CROSS JOIN (VALUES
    ('Food', 'expense', 'Utensils', 'Food, groceries, and meals'),
    ('Travel', 'expense', 'Car', 'Getting around or travelling'),
    ('Shopping', 'expense', 'ShoppingBag', 'Things you buy'),
    ('Home', 'expense', 'House', 'Rent and home costs'),
    ('Bills', 'expense', 'Lightbulb', 'Electricity, phone, internet, and other bills'),
    ('Health', 'expense', 'Pill', 'Medicine and health care'),
    ('Entertainment', 'expense', 'Gamepad2', 'Games, films, and fun activities'),
    ('Education', 'expense', 'BookOpen', 'Classes, books, and learning'),
    ('Personal Care', 'expense', 'SprayCan', 'Haircuts and personal care'),
    ('Other Expenses', 'expense', 'Package', 'Spending that fits no other group'),
    ('Salary', 'income', 'Banknote', 'Pay from a job'),
    ('Business Income', 'income', 'BriefcaseBusiness', 'Money earned from a business'),
    ('Freelance Income', 'income', 'Laptop', 'Money earned from freelance work'),
    ('Investments', 'income', 'ChartNoAxesCombined', 'Money earned from investments'),
    ('Gifts', 'income', 'Gift', 'Money received as a gift'),
    ('Other Income', 'income', 'HandCoins', 'Money received from another source')
) AS d(name, kind, icon_key, description);

-- Keep old category text intact; link existing rows to their matching category.
-- Legacy rows with unknown categories get an active user-owned category.
INSERT INTO categories (user_id, name, kind, icon_key, description, is_default)
SELECT DISTINCT e.user_id, BTRIM(e.category), 'expense', 'Package', 'Existing expense category', FALSE
FROM expenses AS e
WHERE BTRIM(e.category) <> ''
  AND LOWER(BTRIM(e.category)) NOT IN (
      'food', 'food & dining', 'transport', 'travel', 'travel & transport', 'shopping',
      'home', 'home & rent', 'bills', 'utilities', 'bills & utilities',
      'health', 'medical', 'health & medical', 'entertainment', 'education',
      'personal care', 'other expenses', 'other'
  )
ON CONFLICT DO NOTHING;

ALTER TABLE expenses
    ADD COLUMN category_id BIGINT,
    ADD COLUMN transaction_date DATE,
    ADD COLUMN payment_method VARCHAR(80),
    ADD COLUMN notes TEXT,
    ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP;

ALTER TABLE expenses
    ALTER COLUMN amount TYPE NUMERIC(14, 2)
    USING ROUND(amount::NUMERIC, 2);

ALTER TABLE expenses
    ADD CONSTRAINT expenses_amount_positive CHECK (amount > 0),
    ADD CONSTRAINT expenses_category_fk FOREIGN KEY (category_id)
        REFERENCES categories(id) ON DELETE SET NULL;

UPDATE expenses SET transaction_date = created_at::DATE WHERE created_at IS NOT NULL;

UPDATE expenses AS e
SET category_id = c.id
FROM categories AS c
WHERE c.user_id = e.user_id
  AND c.kind = 'expense'
  AND LOWER(c.name) = LOWER(CASE LOWER(BTRIM(e.category))
      WHEN 'food & dining' THEN 'Food'
      WHEN 'transport' THEN 'Travel'
      WHEN 'travel & transport' THEN 'Travel'
      WHEN 'home & rent' THEN 'Home'
      WHEN 'utilities' THEN 'Bills'
      WHEN 'bills & utilities' THEN 'Bills'
      WHEN 'medical' THEN 'Health'
      WHEN 'health & medical' THEN 'Health'
      WHEN 'other' THEN 'Other Expenses'
      ELSE BTRIM(e.category)
  END);

CREATE INDEX expenses_user_date_idx ON expenses (user_id, transaction_date DESC);
CREATE INDEX expenses_user_category_date_idx ON expenses (user_id, category_id, transaction_date DESC);

CREATE TABLE income_transactions (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category_id BIGINT NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
    amount NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
    description VARCHAR(240) NOT NULL,
    transaction_date DATE NOT NULL,
    payment_method VARCHAR(80),
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX income_transactions_user_date_idx
    ON income_transactions (user_id, transaction_date DESC);
CREATE INDEX income_transactions_user_category_date_idx
    ON income_transactions (user_id, category_id, transaction_date DESC);

COMMIT;
