-- Roll back migration 001. This removes only schema/data introduced by up.
-- Any income/category/metadata created after applying up will be removed.
BEGIN;

DROP INDEX IF EXISTS income_transactions_user_category_date_idx;
DROP INDEX IF EXISTS income_transactions_user_date_idx;
DROP TABLE IF EXISTS income_transactions;

DROP INDEX IF EXISTS expenses_user_category_date_idx;
DROP INDEX IF EXISTS expenses_user_date_idx;
ALTER TABLE expenses DROP CONSTRAINT IF EXISTS expenses_category_fk;
ALTER TABLE expenses DROP CONSTRAINT IF EXISTS expenses_amount_positive;
ALTER TABLE expenses
    DROP COLUMN IF EXISTS category_id,
    DROP COLUMN IF EXISTS transaction_date,
    DROP COLUMN IF EXISTS payment_method,
    DROP COLUMN IF EXISTS notes,
    DROP COLUMN IF EXISTS updated_at;
ALTER TABLE expenses
    ALTER COLUMN amount TYPE DOUBLE PRECISION
    USING amount::DOUBLE PRECISION;

DROP INDEX IF EXISTS categories_user_kind_active_idx;
DROP INDEX IF EXISTS categories_user_kind_name_uq;
DROP TABLE IF EXISTS categories;

COMMIT;
