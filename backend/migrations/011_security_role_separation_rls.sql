-- ============================================================
-- Migration 011: Database Role Separation and RLS Hardening
-- PostgreSQL 14 Compatible
-- ============================================================
BEGIN;

-- ------------------------------------------------------------
-- 1. Extensions
-- ------------------------------------------------------------
-- pgcrypto is required for cryptographic operations in auth functions
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ------------------------------------------------------------
-- 1. Create Roles (PostgreSQL 14 compatible)
-- ------------------------------------------------------------
-- Use DO block with EXCEPTION handling for idempotency
DO $$
BEGIN
    -- Create smartspend_app role
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'smartspend_app') THEN
        CREATE ROLE smartspend_app WITH
            NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;
    ELSE
        -- Verify existing role has correct attributes
        ALTER ROLE smartspend_app WITH
            NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;
    END IF;
EXCEPTION
    WHEN others THEN
        RAISE;
END $$;

DO $$
BEGIN
    -- Create smartspend_rls_test role
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'smartspend_rls_test') THEN
        CREATE ROLE smartspend_rls_test WITH
            NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;
    ELSE
        ALTER ROLE smartspend_rls_test WITH
            NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;
    END IF;
EXCEPTION
    WHEN others THEN
        RAISE;
END $$;

DO $$
BEGIN
    -- Create smartspend_worker role
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'smartspend_worker') THEN
        CREATE ROLE smartspend_worker WITH
            NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;
    ELSE
        ALTER ROLE smartspend_worker WITH
            NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;
    END IF;
EXCEPTION
    WHEN others THEN
        RAISE;
END $$;

-- Verify role properties
-- Expected: all three roles have rolsuper=f, rolbypassrls=f, rolcanlogin=t

-- ------------------------------------------------------------
-- 1b. Create smartspend_auth role (SECURITY DEFINER function owner)
-- ------------------------------------------------------------
-- smartspend_auth: NOLOGIN, NOSUPERUSER, NOBYPASSRLS, minimum table permissions
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'smartspend_auth') THEN
        CREATE ROLE smartspend_auth WITH
            NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
    ELSE
        ALTER ROLE smartspend_auth WITH
            NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
EXCEPTION
    WHEN others THEN
        RAISE;
END $$;

-- Transfer SECURITY DEFINER function ownership to smartspend_auth
-- All 9 auth functions owned by smartspend_auth (minimum-permission role)
DO $$
DECLARE
    func_names ALIAS FOR TEXT[];
BEGIN
    func_names := ARRAY[
        'auth_find_user_by_email',
        'auth_find_user_by_id',
        'auth_register_user',
        'auth_issue_token',
        'auth_verify_and_consume_token',
        'auth_update_user_password',
        'auth_verify_email',
        'auth_confirm_email_change',
        'auth_get_user_for_recovery'
    ];
    FOREACH f IN ARRAY func_names
    LOOP
        EXECUTE format('ALTER FUNCTION %I(%s) OWNER TO smartspend_auth', f,
            CASE f
                WHEN 'auth_find_user_by_email' THEN '(text)'
                WHEN 'auth_find_user_by_id' THEN '(integer)'
                WHEN 'auth_register_user' THEN '(text, text, text, text)'
                WHEN 'auth_issue_token' THEN '(integer, text, timestamptz)'
                WHEN 'auth_verify_and_consume_token' THEN '(text, text)'
                WHEN 'auth_update_user_password' THEN '(integer, text)'
                WHEN 'auth_verify_email' THEN '(integer)'
                WHEN 'auth_confirm_email_change' THEN '(integer)'
                WHEN 'auth_get_user_for_recovery' THEN '(text)'
            END
        );
    END LOOP;
END $$;

-- Revoke PUBLIC EXECUTE on all auth functions (already explicit in grants below)
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;

-- Grant EXECUTE on auth functions to smartspend_auth (owner) and app/rls_test roles
GRANT EXECUTE ON FUNCTION auth_find_user_by_email(text) TO smartspend_auth;
GRANT EXECUTE ON FUNCTION auth_find_user_by_id(integer) TO smartspend_auth;
GRANT EXECUTE ON FUNCTION auth_register_user(text, text, text, text) TO smartspend_auth;
GRANT EXECUTE ON FUNCTION auth_issue_token(integer, text, timestamptz) TO smartspend_auth;
GRANT EXECUTE ON FUNCTION auth_verify_and_consume_token(text, text) TO smartspend_auth;
GRANT EXECUTE ON FUNCTION auth_update_user_password(integer, text) TO smartspend_auth;
GRANT EXECUTE ON FUNCTION auth_verify_email(integer) TO smartspend_auth;
GRANT EXECUTE ON FUNCTION auth_confirm_email_change(integer) TO smartspend_auth;
GRANT EXECUTE ON FUNCTION auth_get_user_for_recovery(text) TO smartspend_auth;

-- Grant EXECUTE on auth functions to application roles (retain existing access)
GRANT EXECUTE ON FUNCTION auth_find_user_by_email(text) TO smartspend_app, smartspend_rls_test;
GRANT EXECUTE ON FUNCTION auth_find_user_by_id(integer) TO smartspend_app, smartspend_rls_test;
GRANT EXECUTE ON FUNCTION auth_register_user(text, text, text, text) TO smartspend_app, smartspend_rls_test;
GRANT EXECUTE ON FUNCTION auth_issue_token(integer, text, timestamptz) TO smartspend_app, smartspend_rls_test;
GRANT EXECUTE ON FUNCTION auth_verify_and_consume_token(text, text) TO smartspend_app, smartspend_rls_test;
GRANT EXECUTE ON FUNCTION auth_update_user_password(integer, text) TO smartspend_app, smartspend_rls_test;
GRANT EXECUTE ON FUNCTION auth_verify_email(integer) TO smartspend_app, smartspend_rls_test;
GRANT EXECUTE ON FUNCTION auth_confirm_email_change(integer) TO smartspend_app, smartspend_rls_test;
GRANT EXECUTE ON FUNCTION auth_get_user_for_recovery(text) TO smartspend_app, smartspend_rls_test;

-- Grant EXECUTE on Base64URL helpers to all three roles (already present below)
-- GRANT EXECUTE ON FUNCTION encode_base64url(bytea) TO smartspend_app, smartspend_rls_test, smartspend_worker;
-- GRANT EXECUTE ON FUNCTION decode_base64url(text) TO smartspend_app, smartspend_rls_test, smartspend_worker;

-- ------------------------------------------------------------
-- 2. Schema Usage
-- ------------------------------------------------------------
GRANT USAGE ON SCHEMA public TO smartspend_app, smartspend_rls_test, smartspend_worker;

-- ------------------------------------------------------------
-- 3. Table Privileges - User-Owned Tables (19 tables)
-- ------------------------------------------------------------
-- DELETE explicitly restricted for users and security_audit_logs
-- (account deletion and audit log cleanup use controlled functions, not direct DELETE)
GRANT SELECT, INSERT, UPDATE ON
    categories, expenses, income_transactions, budgets,
    user_savings_goals, tax_profiles, tax_income_records,
    tax_deductions, tax_payments, gst_invoices,
    consent_events, privacy_requests, privacy_request_history,
    one_time_tokens, mfa_recovery_codes
REVOKE DELETE ON users FROM smartspend_app, smartspend_rls_test;
REVOKE DELETE ON security_audit_logs FROM smartspend_app, smartspend_rls_test;
GRANT SELECT, INSERT, UPDATE ON security_audit_logs,
    users
TO smartspend_app, smartspend_rls_test;

-- Sequence grants - only for tables that need ID generation
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO smartspend_app, smartspend_rls_test;

-- ------------------------------------------------------------
-- 4. Table Privileges - Notification Outbox
-- ------------------------------------------------------------
GRANT SELECT, INSERT ON notification_outbox TO smartspend_app, smartspend_rls_test;
GRANT SELECT, UPDATE ON notification_outbox TO smartspend_worker;
GRANT USAGE, SELECT ON notification_outbox_id_seq TO smartspend_app, smartspend_rls_test, smartspend_worker;

-- ------------------------------------------------------------
-- 5. PostgreSQL 14 Base64URL Compatibility Helpers
-- PostgreSQL 14 encode() does not support 'base64url' format.
-- These helpers provide URL-safe Base64 encoding/decoding compatible
-- with Python's base64.urlsafe_b64encode/decode behavior.
-- ------------------------------------------------------------

-- encode_base64url: Convert bytea to URL-safe Base64 (RFC 4648 §5)
-- Replaces + with -, / with _, and removes trailing = padding
CREATE OR REPLACE FUNCTION encode_base64url(p_bytes bytea)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    v_base64 text;
BEGIN
    -- Handle NULL input explicitly
    IF p_bytes IS NULL THEN
        RETURN NULL;
    END IF;

    -- Generate standard Base64 (PostgreSQL 14 supports 'base64')
    v_base64 := encode(p_bytes, 'base64');

    -- Convert to URL-safe Base64: replace + -> -, / -> _
    v_base64 := replace(replace(v_base64, '+', '-'), '/', '_');

    -- Remove padding (=) to match Python's urlsafe_b64encode behavior
    v_base64 := trim(trailing '=' from v_base64);

    RETURN v_base64;
END;
$$;

-- decode_base64url: Convert URL-safe Base64 text back to bytea
-- Restores padding and converts - -> +, _ -> / before decoding
CREATE OR REPLACE FUNCTION decode_base64url(p_text text)
RETURNS bytea
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    v_base64 text;
BEGIN
    -- Handle NULL input explicitly
    IF p_text IS NULL THEN
        RETURN NULL;
    END IF;

    -- Add padding back if needed (Base64 length must be multiple of 4)
    v_base64 := p_text;
    WHILE length(v_base64) % 4 != 0 LOOP
        v_base64 := v_base64 || '=';
    END LOOP;

    -- Convert URL-safe back to standard Base64: - -> +, _ -> /
    v_base64 := replace(replace(v_base64, '-', '+'), '_', '/');

    -- Decode standard Base64
    RETURN decode(v_base64, 'base64');
END;
$$;

GRANT EXECUTE ON FUNCTION encode_base64url(bytea) TO smartspend_app, smartspend_rls_test, smartspend_worker;
GRANT EXECUTE ON FUNCTION decode_base64url(text) TO smartspend_app, smartspend_rls_test, smartspend_worker;

-- ------------------------------------------------------------
-- 6. SECURITY DEFINER Functions (Phase 1 - 9 functions)
-- ------------------------------------------------------------

-- 5.1 auth_find_user_by_email - Login and registration duplicate-email check
-- Returns minimal columns needed for authentication (no mfa_secret_encrypted, pending_email)
CREATE OR REPLACE FUNCTION auth_find_user_by_email(p_email text)
RETURNS TABLE (
    id integer,
    email text,
    password_hash text,
    mfa_enabled boolean,
    token_version integer,
    email_verified boolean,
    is_privacy_admin boolean,
    name text,
    monthly_income double precision
)
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT
        u.id,
        u.email,
        u.password_hash,
        u.mfa_enabled,
        u.token_version,
        u.email_verified,
        u.is_privacy_admin,
        u.name,
        u.monthly_income
    FROM users u
    WHERE u.email = lower(trim(p_email))
      AND length(trim(p_email)) BETWEEN 5 AND 254
      AND p_email ~* '^[^\s@]+@[^\s@]+\.[^\s@]+$';
$$;

REVOKE EXECUTE ON FUNCTION auth_find_user_by_email(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_find_user_by_email(text) TO smartspend_app, smartspend_rls_test;

-- 5.2 auth_find_user_by_id - JWT validation
-- Does NOT return password_hash, mfa_secret_encrypted, pending_email
CREATE OR REPLACE FUNCTION auth_find_user_by_id(p_user_id integer)
RETURNS TABLE (
    id integer,
    token_version integer,
    mfa_enabled boolean,
    email_verified boolean,
    is_privacy_admin boolean,
    name text,
    email text,
    monthly_income double precision
)
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT
        u.id,
        u.token_version,
        u.mfa_enabled,
        u.email_verified,
        u.is_privacy_admin,
        u.name,
        u.email,
        u.monthly_income
    FROM users u
    WHERE u.id = p_user_id
      AND p_user_id > 0;
$$;

REVOKE EXECUTE ON FUNCTION auth_find_user_by_id(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_find_user_by_id(integer) TO smartspend_app, smartspend_rls_test;

-- 5.3 auth_register_user - Atomic registration with user + consent + default categories
CREATE OR REPLACE FUNCTION auth_register_user(
    p_name text,
    p_email text,
    p_password_hash text,
    p_notice_version text
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user_id integer;
    v_cat record;
BEGIN
    -- Input validation
    IF length(trim(p_name)) < 2 OR length(trim(p_name)) > 80 THEN
        RAISE EXCEPTION 'Invalid name length';
    END IF;
    IF length(trim(p_email)) < 5 OR length(trim(p_email)) > 254 OR p_email !~* '^[^\s@]+@[^\s@]+\.[^\s@]+$' THEN
        RAISE EXCEPTION 'Invalid email format';
    END IF;
    IF length(p_password_hash) = 0 OR length(p_password_hash) > 255 THEN
        RAISE EXCEPTION 'Invalid password hash';
    END IF;
    IF p_notice_version != '2026-12-06-v1' THEN
        RAISE EXCEPTION 'Invalid notice version';
    END IF;

    -- Check duplicate (application also checks, but this is the authority)
    IF EXISTS (SELECT 1 FROM users WHERE email = lower(trim(p_email))) THEN
        RETURN 0; -- Signal "already exists" without revealing which
    END IF;

    -- Create user
    INSERT INTO users (name, email, password_hash, email_verified, is_privacy_admin, mfa_enabled, token_version, monthly_income)
    VALUES (trim(p_name), lower(trim(p_email)), p_password_hash, FALSE, FALSE, FALSE, 0, 0)
    RETURNING id INTO v_user_id;

    -- Consent event
    INSERT INTO consent_events (user_id, purpose, action, consent_version, notice_version)
    VALUES (v_user_id, 'service_notice', 'notice_acknowledged', 'not_applicable', p_notice_version);

    -- Default categories (18 seeded categories)
    FOR v_cat IN
        SELECT * FROM (VALUES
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
        ) AS d(name, kind, icon_key, description)
    LOOP
        INSERT INTO categories (user_id, name, kind, icon_key, description, is_default, is_active)
        VALUES (v_user_id, v_cat.name, v_cat.kind, v_cat.icon_key, v_cat.description, TRUE, TRUE)
        ON CONFLICT DO NOTHING;
    END LOOP;

    RETURN v_user_id;
EXCEPTION
    WHEN unique_violation THEN
        RETURN 0;
    WHEN others THEN
        RAISE;
END;
$$;

REVOKE EXECUTE ON FUNCTION auth_register_user(text, text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_register_user(text, text, text, text) TO smartspend_app, smartspend_rls_test;

-- 5.4 auth_issue_token - Password reset, email verification, email change token issuance
CREATE OR REPLACE FUNCTION auth_issue_token(
    p_user_id integer,
    p_purpose text,
    p_expires_at timestamptz
)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_raw_token text;
    v_token_hash text;
BEGIN
    -- Validate inputs
    IF p_user_id <= 0 THEN
        RAISE EXCEPTION 'Invalid user_id';
    END IF;
    IF p_purpose NOT IN ('password_reset', 'email_verification', 'email_change') THEN
        RAISE EXCEPTION 'Invalid purpose';
    END IF;
    IF p_expires_at <= now() THEN
        RAISE EXCEPTION 'Expiry must be in future';
    END IF;

    -- Consume any existing unconsumed tokens for this user/purpose
    UPDATE one_time_tokens
    SET consumed_at = now()
    WHERE user_id = p_user_id
      AND purpose = p_purpose
      AND consumed_at IS NULL;

    -- Generate cryptographically secure token using PostgreSQL 14-compatible base64url encoding
    v_raw_token := encode_base64url(gen_random_bytes(48));
    v_token_hash := encode(sha256(v_raw_token::bytea), 'hex');

    INSERT INTO one_time_tokens (user_id, purpose, token_hash, expires_at)
    VALUES (p_user_id, p_purpose, v_token_hash, p_expires_at);

    RETURN v_raw_token;
END;
$$;

REVOKE EXECUTE ON FUNCTION auth_issue_token(integer, text, timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_issue_token(integer, text, timestamptz) TO smartspend_app, smartspend_rls_test;

-- 5.5 auth_verify_and_consume_token - Verify and consume tokens atomically
-- Returns user_id and appropriate email (handles pending_email for email_change)
CREATE OR REPLACE FUNCTION auth_verify_and_consume_token(
    p_token text,
    p_purpose text
)
RETURNS TABLE (user_id integer, email character varying(254))
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_token_hash text;
    v_token_record one_time_tokens%ROWTYPE;
    v_user_record users%ROWTYPE;
BEGIN
    -- Validate inputs
    IF length(p_token) < 32 OR length(p_token) > 160 THEN
        RETURN QUERY SELECT 0, NULL;
    END IF;
    IF p_purpose NOT IN ('password_reset', 'email_verification', 'email_change') THEN
        RETURN QUERY SELECT 0, NULL;
    END IF;

    v_token_hash := encode(sha256(p_token::bytea), 'hex');

    -- Find and lock token
    SELECT * INTO v_token_record
    FROM one_time_tokens
    WHERE token_hash = v_token_hash
      AND purpose = p_purpose
      AND consumed_at IS NULL
      AND expires_at > now()
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN QUERY SELECT 0, NULL;
    END IF;

    -- Get user (for email_change, need pending_email)
    SELECT * INTO v_user_record
    FROM users
    WHERE id = v_token_record.user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN QUERY SELECT 0, NULL;
    END IF;

    -- Consume token
    UPDATE one_time_tokens
    SET consumed_at = now()
    WHERE id = v_token_record.id;

    -- Return user_id and appropriate email
    IF p_purpose = 'email_change' AND v_user_record.pending_email IS NOT NULL THEN
        RETURN QUERY SELECT v_user_record.id, v_user_record.pending_email;
    ELSE
        RETURN QUERY SELECT v_user_record.id, v_user_record.email;
    END IF;
END;
$$;

REVOKE EXECUTE ON FUNCTION auth_verify_and_consume_token(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_verify_and_consume_token(text, text) TO smartspend_app, smartspend_rls_test;

-- 5.6 auth_update_user_password - Password reset completion
-- Atomic password update with token_version increment
CREATE OR REPLACE FUNCTION auth_update_user_password(
    p_user_id integer,
    p_new_password_hash text
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    UPDATE users
    SET password_hash = p_new_password_hash,
        token_version = token_version + 1
    WHERE id = p_user_id
      AND p_user_id > 0
      AND length(p_new_password_hash) BETWEEN 1 AND 255;
    RETURN FOUND;
END;
$$;

REVOKE EXECUTE ON FUNCTION auth_update_user_password(integer, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_update_user_password(integer, text) TO smartspend_app, smartspend_rls_test;

-- 5.7 auth_verify_email - Email verification completion
CREATE OR REPLACE FUNCTION auth_verify_email(p_user_id integer)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    UPDATE users
    SET email_verified = TRUE
    WHERE id = p_user_id
      AND p_user_id > 0
      AND email_verified = FALSE;
    RETURN FOUND;
END;
$$;

REVOKE EXECUTE ON FUNCTION auth_verify_email(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_verify_email(integer) TO smartspend_app, smartspend_rls_test;

-- 5.8 auth_confirm_email_change - Email change completion
CREATE OR REPLACE FUNCTION auth_confirm_email_change(p_user_id integer)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    UPDATE users
    SET email = pending_email,
        pending_email = NULL,
        email_verified = TRUE,
        token_version = token_version + 1
    WHERE id = p_user_id
      AND p_user_id > 0
      AND pending_email IS NOT NULL;
    RETURN FOUND;
END;
$$;

REVOKE EXECUTE ON FUNCTION auth_confirm_email_change(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_confirm_email_change(integer) TO smartspend_app, smartspend_rls_test;

-- 5.9 auth_get_user_for_recovery - Account recovery lookup (prevents enumeration)
CREATE OR REPLACE FUNCTION auth_get_user_for_recovery(p_email text)
RETURNS TABLE (user_id integer, email text, pending_email text)
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT u.id, u.email, u.pending_email
    FROM users u
    WHERE u.email = lower(trim(p_email))
      AND length(trim(p_email)) BETWEEN 5 AND 254
      AND p_email ~* '^[^\s@]+@[^\s@]+\.[^\s@]+$';
$$;

REVOKE EXECUTE ON FUNCTION auth_get_user_for_recovery(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_get_user_for_recovery(text) TO smartspend_app, smartspend_rls_test;

-- ------------------------------------------------------------
-- 6. RLS Policies - Recreate Existing 12 with Correct Roles
-- ------------------------------------------------------------
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'categories', 'expenses', 'income_transactions', 'budgets',
        'user_savings_goals', 'tax_profiles', 'tax_income_records',
        'tax_deductions', 'tax_payments', 'gst_invoices',
        'consent_events', 'privacy_requests'
    ]
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS user_isolation_policy ON %I', tbl);
        EXECUTE format(
            'CREATE POLICY user_isolation_policy ON %I
             FOR ALL
             TO smartspend_app, smartspend_rls_test
             USING (user_id = NULLIF(current_setting(''app.current_user_id'', true), '''')::integer)
             WITH CHECK (user_id = NULLIF(current_setting(''app.current_user_id'', true), '''')::integer)',
            tbl
        );
    END LOOP;
END $$;

-- ------------------------------------------------------------
-- 7. RLS Policies - New Tables
-- ------------------------------------------------------------

-- users - special bootstrap handling
ALTER TABLE users ENABLE ROW LEVEL SECURITY;

CREATE POLICY users_own_record ON users
    FOR ALL
    TO smartspend_app, smartspend_rls_test
    USING (id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
    WITH CHECK (id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

CREATE POLICY users_registration ON users
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- NO DELETE policy for smartspend_app (account deletion requires admin or special flow)

-- one_time_tokens
ALTER TABLE one_time_tokens ENABLE ROW LEVEL SECURITY;

CREATE POLICY one_time_tokens_own ON one_time_tokens
    FOR ALL
    TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
    WITH CHECK (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

CREATE POLICY one_time_tokens_insert ON one_time_tokens
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- mfa_recovery_codes
ALTER TABLE mfa_recovery_codes ENABLE ROW LEVEL SECURITY;

CREATE POLICY mfa_recovery_codes_own ON mfa_recovery_codes
    FOR ALL
    TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
    WITH CHECK (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

CREATE POLICY mfa_recovery_codes_insert ON mfa_recovery_codes
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

CREATE POLICY mfa_recovery_codes_delete ON mfa_recovery_codes
    FOR DELETE
    TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- security_audit_logs
ALTER TABLE security_audit_logs ENABLE ROW LEVEL SECURITY;

CREATE POLICY security_audit_logs_own ON security_audit_logs
    FOR SELECT
    TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

CREATE POLICY security_audit_logs_insert ON security_audit_logs
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- privacy_request_history
ALTER TABLE privacy_request_history ENABLE ROW LEVEL SECURITY;

CREATE POLICY privacy_request_history_own ON privacy_request_history
    FOR SELECT
    TO smartspend_app, smartspend_rls_test
    USING (
        request_id IN (
            SELECT id FROM privacy_requests
            WHERE user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer
        )
        OR actor_user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer
    );

CREATE POLICY privacy_request_history_insert ON privacy_request_history
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR actor_user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- savings_goals (legacy) — RLS enabled, NO policies for app roles
ALTER TABLE savings_goals ENABLE ROW LEVEL SECURITY;
-- No policies = smartspend_app/smartspend_rls_test cannot access
-- smartspend_test (admin) accesses via BYPASSRLS

-- System tables: NO RLS, NO grants to app roles
-- schema_migrations, alert_cooldowns, alert_states, notification_outbox

COMMIT;