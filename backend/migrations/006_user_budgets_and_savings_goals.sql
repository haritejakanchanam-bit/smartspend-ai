-- Additive migration. Existing users and financial records remain unchanged.
BEGIN;

-- Additive changes for existing accounts; no stored values are replaced.
ALTER TABLE users ADD COLUMN IF NOT EXISTS monthly_income DOUBLE PRECISION NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0;

CREATE TABLE budgets (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    budget_month DATE NOT NULL,
    amount NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT budgets_user_month_uq UNIQUE (user_id, budget_month)
);
CREATE INDEX budgets_user_month_idx ON budgets(user_id, budget_month DESC);

CREATE TABLE user_savings_goals (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(120) NOT NULL,
    target_amount NUMERIC(14, 2) NOT NULL CHECK (target_amount > 0),
    current_amount NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (current_amount >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Copy an existing single-goal-per-user setup if it has the columns expected
-- by the old API. Keep the old table intact, and never overwrite new records.
DO $$
BEGIN
    IF to_regclass('public.savings_goals') IS NOT NULL
       AND EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='savings_goals' AND column_name='id')
       AND EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='savings_goals' AND column_name='user_id')
       AND EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='savings_goals' AND column_name='name')
       AND EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='savings_goals' AND column_name='target_amount')
       AND EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='savings_goals' AND column_name='current_amount') THEN
        EXECUTE 'INSERT INTO user_savings_goals(user_id,name,target_amount,current_amount)
                 SELECT DISTINCT ON (user_id) user_id,name,target_amount,current_amount
                 FROM public.savings_goals
                 WHERE target_amount > 0 AND current_amount >= 0
                 ORDER BY user_id,id DESC
                 ON CONFLICT (user_id) DO NOTHING';
    END IF;
END $$;

COMMIT;
