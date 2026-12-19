-- ============================================================
-- Migration 011 Rollback: Database Role Separation and RLS Hardening
-- PostgreSQL 14 Compatible
-- ============================================================
BEGIN;

-- ------------------------------------------------------------
-- 1. Drop all SECURITY DEFINER functions
-- ------------------------------------------------------------
DROP FUNCTION IF EXISTS auth_find_user_by_email(text);
DROP FUNCTION IF EXISTS auth_find_user_by_id(integer);
DROP FUNCTION IF EXISTS auth_register_user(text, text, text, text);
DROP FUNCTION IF EXISTS auth_issue_token(integer, text, timestamptz);
DROP FUNCTION IF EXISTS auth_verify_and_consume_token(text, text);
DROP FUNCTION IF EXISTS auth_update_user_password(integer, text);
DROP FUNCTION IF EXISTS auth_verify_email(integer);
DROP FUNCTION IF EXISTS auth_confirm_email_change(integer);
DROP FUNCTION IF EXISTS auth_get_user_for_recovery(text);

-- ------------------------------------------------------------
-- 1b. Drop Base64URL compatibility helpers
-- ------------------------------------------------------------
DROP FUNCTION IF EXISTS encode_base64url(bytea);
DROP FUNCTION IF EXISTS decode_base64url(text);

-- ------------------------------------------------------------
-- 2. Drop all new RLS policies
-- ------------------------------------------------------------
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'users', 'one_time_tokens', 'mfa_recovery_codes',
        'security_audit_logs', 'privacy_request_history', 'savings_goals',
        'categories', 'expenses', 'income_transactions', 'budgets',
        'user_savings_goals', 'tax_profiles', 'tax_income_records',
        'tax_deductions', 'tax_payments', 'gst_invoices',
        'consent_events', 'privacy_requests'
    ]
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS users_own_record ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS users_registration ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS one_time_tokens_own ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS one_time_tokens_insert ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS mfa_recovery_codes_own ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS mfa_recovery_codes_insert ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS mfa_recovery_codes_delete ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS security_audit_logs_own ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS security_audit_logs_insert ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS privacy_request_history_own ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS privacy_request_history_insert ON %I', tbl);
        EXECUTE format('DROP POLICY IF EXISTS user_isolation_policy ON %I', tbl);

        -- Restore original policy for the 12 tables that had it
        IF tbl IN ('categories','expenses','income_transactions','budgets','user_savings_goals',
                   'tax_profiles','tax_income_records','tax_deductions','tax_payments','gst_invoices',
                   'consent_events','privacy_requests') THEN
            EXECUTE format('ALTER TABLE %I DISABLE ROW LEVEL SECURITY', tbl);
            EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', tbl);
            EXECUTE format(
                'CREATE POLICY user_isolation_policy ON %I
                 FOR ALL TO PUBLIC
                 USING (user_id = NULLIF(current_setting(''app.current_user_id'', true), '''')::integer)
                 WITH CHECK (user_id = NULLIF(current_setting(''app.current_user_id'', true), '''')::integer)',
                tbl
            );
        END IF;
    END LOOP;
END $$;

-- ------------------------------------------------------------
-- 3. Disable RLS on newly-enabled tables
-- ------------------------------------------------------------
ALTER TABLE users DISABLE ROW LEVEL SECURITY;
ALTER TABLE one_time_tokens DISABLE ROW LEVEL SECURITY;
ALTER TABLE mfa_recovery_codes DISABLE ROW LEVEL SECURITY;
ALTER TABLE security_audit_logs DISABLE ROW LEVEL SECURITY;
ALTER TABLE privacy_request_history DISABLE ROW LEVEL SECURITY;
ALTER TABLE savings_goals DISABLE ROW LEVEL SECURITY;

-- ------------------------------------------------------------
-- 4. Revoke privileges
-- ------------------------------------------------------------
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM smartspend_app, smartspend_rls_test, smartspend_worker;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM smartspend_app, smartspend_rls_test, smartspend_worker;
REVOKE USAGE ON SCHEMA public FROM smartspend_app, smartspend_rls_test, smartspend_worker;

-- ------------------------------------------------------------
-- 5. Drop roles
-- ------------------------------------------------------------
DROP ROLE IF EXISTS smartspend_worker;
DROP ROLE IF EXISTS smartspend_rls_test;
DROP ROLE IF EXISTS smartspend_app;

COMMIT;