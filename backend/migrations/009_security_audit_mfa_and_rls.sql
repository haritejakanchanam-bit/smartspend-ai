-- Additive security hardening: MFA, email change, security audit logs, and PostgreSQL RLS.
-- Preserves all existing user and financial records.
BEGIN;

ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_secret_encrypted TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS pending_email VARCHAR(254);

ALTER TABLE one_time_tokens DROP CONSTRAINT IF EXISTS one_time_tokens_purpose_check;
ALTER TABLE one_time_tokens ADD CONSTRAINT one_time_tokens_purpose_check
    CHECK (purpose IN ('password_reset', 'email_verification', 'email_change'));

CREATE TABLE IF NOT EXISTS mfa_recovery_codes (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash VARCHAR(64) NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS mfa_recovery_codes_user_idx ON mfa_recovery_codes(user_id);

CREATE TABLE IF NOT EXISTS security_audit_logs (
    id SERIAL PRIMARY KEY,
    event_type VARCHAR(64) NOT NULL,
    outcome VARCHAR(24) NOT NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    ip_hash VARCHAR(16),
    resource VARCHAR(120),
    metadata_json TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS security_audit_logs_event_time_idx ON security_audit_logs(event_type, created_at);
CREATE INDEX IF NOT EXISTS security_audit_logs_user_time_idx ON security_audit_logs(user_id, created_at);

-- PostgreSQL Row-Level Security for user-owned financial and privacy tables.
-- Enforced for non-superuser/non-BYPASSRLS runtime roles (e.g. smartspend_app)
-- using transaction-local `set_config('app.current_user_id', '<id>', true)` set by get_current_user().
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'categories',
        'expenses',
        'income_transactions',
        'budgets',
        'user_savings_goals',
        'tax_profiles',
        'tax_income_records',
        'tax_deductions',
        'tax_payments',
        'gst_invoices',
        'consent_events',
        'privacy_requests'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', tbl);
        EXECUTE format('DROP POLICY IF EXISTS user_isolation_policy ON %I', tbl);
        EXECUTE format(
            'CREATE POLICY user_isolation_policy ON %I USING (user_id = NULLIF(current_setting(''app.current_user_id'', true), '''')::integer) WITH CHECK (user_id = NULLIF(current_setting(''app.current_user_id'', true), '''')::integer)',
            tbl
        );
    END LOOP;
END $$;

COMMIT;
