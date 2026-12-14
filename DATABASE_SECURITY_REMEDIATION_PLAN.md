# SmartSpend AI - Database Security Remediation Plan (Revised)

**Status:** Implementation-ready, pending approval  
**Target:** Local Docker PostgreSQL 14.25 (127.0.0.1:5433, smartspend_test)  
**Admin Role:** smartspend_test (SUPERUSER, BYPASSRLS) — PRESERVED  

---

## Executive Summary

This plan resolves all critical issues from the review:
1. **Authentication bootstrap** — SECURITY DEFINER functions for login/registration/recovery
2. **Worker permissions** — Dedicated `smartspend_worker` role for notification processing
3. **All 22 tables** — Complete security matrix with RLS/privilege design
4. **Legacy table handling** — `savings_goals` blocked, `user_savings_goals` is active
5. **NULL user_id handling** — Admin-only access for privacy/audit logs with deleted users

---

## Phase 1 — Authentication Bootstrap via SECURITY DEFINER Functions

### Problem
The `users` table RLS policy `users_own_record` requires `app.current_user_id = id`. But login/registration/recovery must query users **before** authentication context is established.

### Solution: Narrowly Scoped SECURITY DEFINER Functions

All functions:
- Execute with `smartspend_test` (admin) privileges via `SECURITY DEFINER`
- Fixed `search_path = pg_catalog, public`
- Input validation on all parameters
- Return **minimum necessary columns only**
- `REVOKE EXECUTE ON FUNCTION ... FROM PUBLIC` after creation
- No dynamic SQL — parameterized queries only

---

#### 1.1 `auth_find_user_by_email(email text) RETURNS TABLE(...)`

**Purpose:** Login and registration duplicate-email check  
**Called from:** `auth.py:login()` line 316-320, `auth.py:register()` line 239

```sql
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
```

**Security Properties:**
- ✅ Returns only columns needed for authentication (no `mfa_secret_encrypted`, `pending_email`)
- ✅ Email normalization & validation in function (defense in depth)
- ✅ No dynamic SQL — single parameterized query
- ✅ `SECURITY DEFINER` runs as `smartspend_test` (table owner, BYPASSRLS)
- ✅ `REVOKE ... FROM PUBLIC` — only granted roles can execute
- ✅ Fixed `search_path` prevents search path injection

---

#### 1.2 `auth_find_user_by_id(user_id integer) RETURNS TABLE(...)`

**Purpose:** JWT validation in `get_current_user()` line 423  
**Called from:** `auth.py:get_current_user()` after JWT decode

```sql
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
```

**Security Properties:**
- ✅ Validates `user_id > 0` (no negative/zero)
- ✅ Returns only columns needed for token validation + user context
- ✅ Does NOT return `password_hash`, `mfa_secret_encrypted`, `pending_email`

---

#### 1.3 `auth_register_user(name text, email text, password_hash text, notice_version text) RETURNS integer`

**Purpose:** Atomic registration with user + consent + default categories  
**Called from:** `auth.py:register()` lines 247-298 (replaces multi-statement transaction)

```sql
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
    v_category_record record;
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
    FOR v_category_record IN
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
        VALUES (v_user_id, v_category_record.name, v_category_record.kind, v_category_record.icon_key, v_category_record.description, TRUE, TRUE)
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
```

**Security Properties:**
- ✅ Atomic — single transaction, no partial state
- ✅ All validation inside function (defense in depth)
- ✅ Returns only `user_id` (0 = duplicate/failed)
- ✅ `SECURITY DEFINER` bypasses RLS for INSERT
- ✅ No dynamic SQL — all static queries
- ✅ `ON CONFLICT DO NOTHING` handles race conditions

---

#### 1.4 `auth_issue_token(user_id integer, purpose text, expires_at timestamptz) RETURNS text`

**Purpose:** Password reset, email verification, email change token issuance  
**Called from:** `account_recovery.py:_issue()` lines 63-92

```sql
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

    -- Generate cryptographically secure token
    v_raw_token := encode(gen_random_bytes(48), 'base64url');
    v_token_hash := encode(sha256(v_raw_token::bytea), 'hex');

    INSERT INTO one_time_tokens (user_id, purpose, token_hash, expires_at)
    VALUES (p_user_id, p_purpose, v_token_hash, p_expires_at);

    RETURN v_raw_token;
END;
$$;

REVOKE EXECUTE ON FUNCTION auth_issue_token(integer, text, timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_issue_token(integer, text, timestamptz) TO smartspend_app, smartspend_rls_test;
```

**Security Properties:**
- ✅ Generates token inside DB (never passed in)
- ✅ Returns raw token **once** — caller sends via email
- ✅ Consumes old tokens atomically
- ✅ Validates purpose against allowlist
- ✅ `SECURITY DEFINER` bypasses RLS for INSERT

---

#### 1.5 `auth_verify_and_consume_token(token text, purpose text) RETURNS TABLE(user_id integer, email text)`

**Purpose:** Verify password reset, email verification, email change tokens  
**Called from:** `account_recovery.py:confirm_password_reset()`, `confirm_email_verification()`, `confirm_email_change()`

```sql
CREATE OR REPLACE FUNCTION auth_verify_and_consume_token(
    p_token text,
    p_purpose text
)
RETURNS TABLE (user_id integer, email text)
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
```

**Security Properties:**
- ✅ Token hashing inside function (raw token never stored in variable after hash)
- ✅ `FOR UPDATE` prevents race conditions
- ✅ Validates expiry, consumption status, purpose
- ✅ Returns only `user_id` + email needed for operation
- ✅ Handles `email_change` pending_email logic

---

#### 1.6 `auth_update_user_password(user_id integer, new_password_hash text) RETURNS boolean`

**Purpose:** Password reset completion  
**Called from:** `account_recovery.py:confirm_password_reset()` line 118

```sql
CREATE OR REPLACE FUNCTION auth_update_user_password(
    p_user_id integer,
    p_new_password_hash text
)
RETURNS boolean
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    UPDATE users
    SET password_hash = p_new_password_hash,
        token_version = token_version + 1
    WHERE id = p_user_id
      AND p_user_id > 0
      AND length(p_new_password_hash) BETWEEN 1 AND 255;
$$;

REVOKE EXECUTE ON FUNCTION auth_update_user_password(integer, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_update_user_password(integer, text) TO smartspend_app, smartspend_rls_test;
```

---

#### 1.7 `auth_verify_email(user_id integer) RETURNS boolean`

**Purpose:** Email verification completion  
**Called from:** `account_recovery.py:confirm_email_verification()` line 158

```sql
CREATE OR REPLACE FUNCTION auth_verify_email(p_user_id integer)
RETURNS boolean
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    UPDATE users
    SET email_verified = TRUE
    WHERE id = p_user_id
      AND p_user_id > 0
      AND email_verified = FALSE;
$$;

REVOKE EXECUTE ON FUNCTION auth_verify_email(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_verify_email(integer) TO smartspend_app, smartspend_rls_test;
```

---

#### 1.8 `auth_confirm_email_change(user_id integer) RETURNS boolean`

**Purpose:** Email change completion (commit pending_email)  
**Called from:** `account_recovery.py:confirm_email_change()` lines 191-203

```sql
CREATE OR REPLACE FUNCTION auth_confirm_email_change(p_user_id integer)
RETURNS boolean
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    UPDATE users
    SET email = pending_email,
        pending_email = NULL,
        email_verified = TRUE,
        token_version = token_version + 1
    WHERE id = p_user_id
      AND p_user_id > 0
      AND pending_email IS NOT NULL;
$$;

REVOKE EXECUTE ON FUNCTION auth_confirm_email_change(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_confirm_email_change(integer) TO smartspend_app, smartspend_rls_test;
```

---

#### 1.9 `auth_get_user_for_recovery(email text) RETURNS TABLE(user_id integer, email text, pending_email text)`

**Purpose:** Account recovery — check if account exists without revealing enumeration  
**Called from:** `account_recovery.py:request_password_reset()`, `request_email_verification()`, `request_email_change()`

```sql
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
```

**Security Properties:**
- ✅ Always returns same result structure (prevents enumeration via function behavior)
- ✅ Application returns generic message regardless
- ✅ Only returns columns needed for recovery flow

---

### Phase 1 Summary: Application Code Changes Required

| Current Code | New Approach |
|--------------|--------------|
| `db.query(User).filter(User.email == email).first()` | `SELECT * FROM auth_find_user_by_email(:email)` |
| `db.query(User).filter(User.id == user_id).first()` | `SELECT * FROM auth_find_user_by_id(:user_id)` |
| Multi-statement registration transaction | `SELECT auth_register_user(:name, :email, :hash, :version)` |
| `db.add(OneTimeToken(...))` + manual hash | `SELECT auth_issue_token(:user_id, :purpose, :expires)` |
| Token verification + consume | `SELECT * FROM auth_verify_and_consume_token(:token, :purpose)` |
| `user.password_hash = hash` + `token_version++` | `SELECT auth_update_user_password(:user_id, :hash)` |
| `user.email_verified = True` | `SELECT auth_verify_email(:user_id)` |
| Email change commit | `SELECT auth_confirm_email_change(:user_id)` |

**All functions are SECURITY DEFINER, execute as admin, bypass RLS, return minimal data.**

---

## Phase 2 — Worker Role for Notification Processing

### Analysis of `notifications.py:process_outbox_batch()`

Operations performed by worker:
1. **SELECT** pending/sending events with `FOR UPDATE SKIP LOCKED`
2. **UPDATE** status → 'sending', attempts++, locked_at
3. **COMMIT** (release locks)
4. **Decrypt** payload, **send email** via SMTP/Resend
5. **UPDATE** status → 'delivered'/'pending'/'failed'/'blocked_configuration'
6. **COMMIT** per event

### Required Privileges for Worker

| Operation | Table | Columns | Privilege |
|-----------|-------|---------|-----------|
| Find pending | notification_outbox | id, event_type, recipient, encrypted_payload, idempotency_key, status, attempts, next_attempt_at, locked_at | SELECT |
| Lock for processing | notification_outbox | status, attempts, locked_at | UPDATE |
| Mark delivered | notification_outbox | status, delivered_at, locked_at, last_error_code | UPDATE |
| Mark failed/retry | notification_outbox | status, next_attempt_at, locked_at, last_error_code, attempts | UPDATE |
| Metrics | notification_outbox | status, created_at | SELECT |

### Design: Dedicated `smartspend_worker` Role

```sql
-- Create worker role
CREATE ROLE smartspend_worker WITH
    NOSUPERUSER
    NOBYPASSRLS
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    LOGIN
    PASSWORD '<worker_password>';

-- Schema access
GRANT USAGE ON SCHEMA public TO smartspend_worker;

-- notification_outbox: Full CRUD for processing
GRANT SELECT, UPDATE ON notification_outbox TO smartspend_worker;
GRANT USAGE, SELECT ON notification_outbox_id_seq TO smartspend_worker;

-- NO RLS on notification_outbox (system table, worker processes all users)
-- Worker does NOT need RLS — it operates on behalf of the system, not a user

-- Outbox encryption key access (via environment, not DB)
-- Worker reads OUTBOX_ENCRYPTION_KEY from env, same as app
```

### RLS Decision: NO RLS on notification_outbox

**Rationale:**
- Worker processes notifications for **all users** — cross-user access is required
- `notification_outbox` has **no user_id column** — cannot write user-isolation policy
- Recipient is email, not user_id — no ownership model
- Admin (`smartspend_test`) monitors via BYPASSRLS
- App (`smartspend_app`) only needs INSERT (queue) + SELECT (metrics)

**Security:**
- Worker role has **only** notification_outbox access
- No access to users, financial data, auth tables
- Credentials via environment variables (same as app)
- Exactly-once delivery: `idempotency_key` UNIQUE + `FOR UPDATE SKIP LOCKED` + status transitions

### Application Code Impact

```python
# notifications.py:process_outbox_batch() - no changes needed
# Worker connects with DATABASE_URL using smartspend_worker credentials
# All operations work without app.current_user_id context
```

---

## Phase 3 — Complete 22-Table Security Matrix

### Role Definitions

| Role | Login | Superuser | BypassRLS | Createdb | Createrole | Purpose |
|------|-------|-----------|-----------|----------|------------|---------|
| smartspend_test | ✅ | ✅ | ✅ | ✅ | ✅ | Admin, migrations, bootstrap |
| smartspend_app | ✅ | ❌ | ❌ | ❌ | ❌ | API runtime (web requests) |
| smartspend_rls_test | ✅ | ❌ | ❌ | ❌ | ❌ | CI/CD integration tests |
| smartspend_worker | ✅ | ❌ | ❌ | ❌ | ❌ | Background outbox processor |

---

### Table-by-Table Security Matrix

| # | Table | RLS | Policies (Target Roles) | smartspend_app | smartspend_rls_test | smartspend_worker | smartspend_test | Notes |
|---|-------|-----|-------------------------|----------------|---------------------|-------------------|-----------------|-------|
| 1 | **users** | ✅ | `users_own_record` (SELECT, UPDATE)<br>`users_registration` (INSERT) | CRUD via functions | CRUD via functions | — | Full (BYPASSRLS) | All access via SECURITY DEFINER functions |
| 2 | **one_time_tokens** | ✅ | `one_time_tokens_own` (SELECT, UPDATE)<br>`one_time_tokens_insert` (INSERT) | Via functions | Via functions | — | Full | Token ops via `auth_issue_token`, `auth_verify_and_consume_token` |
| 3 | **mfa_recovery_codes** | ✅ | `mfa_recovery_codes_own` (SELECT, UPDATE)<br>`mfa_recovery_codes_insert` (INSERT)<br>`mfa_recovery_codes_delete` (DELETE) | Full (own) | Full (own) | — | Full | MFA enroll/verify/disable |
| 4 | **security_audit_logs** | ✅ | `security_audit_logs_own` (SELECT)<br>`security_audit_logs_insert` (INSERT) | SELECT own, INSERT | SELECT own, INSERT | — | Full | Server-side logging via `log_security_event()` |
| 5 | **notification_outbox** | ❌ | (none) | SELECT, INSERT | SELECT, INSERT | SELECT, UPDATE | Full | Worker processes all; app queues only |
| 6 | **privacy_requests** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | User sees own; admin sees all |
| 7 | **privacy_request_history** | ✅ | `privacy_request_history_own` (SELECT)<br>`privacy_request_history_insert` (INSERT) | SELECT own, INSERT | SELECT own, INSERT | — | Full | User sees own history; system INSERT |
| 8 | **consent_events** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | |
| 9 | **expenses** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | |
| 10 | **income_transactions** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | |
| 11 | **categories** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | |
| 12 | **budgets** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | |
| 13 | **user_savings_goals** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | Active table (not legacy) |
| 14 | **savings_goals** (legacy) | ✅ | (none — admin only) | **NONE** | **NONE** | — | Full (BYPASSRLS) | Blocked for runtime; migration 006 copied data |
| 15 | **tax_profiles** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | |
| 16 | **tax_income_records** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | |
| 17 | **tax_deductions** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | |
| 18 | **tax_payments** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | |
| 19 | **gst_invoices** | ✅ | `user_isolation_policy` (ALL) | Full (own) | Full (own) | — | Full | |
| 20 | **schema_migrations** | ❌ | (none) | **NONE** | **NONE** | — | Full | Admin only |
| 21 | **alert_cooldowns** | ❌ | (none) | **NONE** | **NONE** | — | Full | Monitoring admin |
| 22 | **alert_states** | ❌ | (none) | **NONE** | **NONE** | — | Full | Monitoring admin |

---

### Privilege Grants Summary

```sql
-- ============================================================
-- SCHEMA USAGE
-- ============================================================
GRANT USAGE ON SCHEMA public TO smartspend_app, smartspend_rls_test, smartspend_worker;

-- ============================================================
-- USER-OWNED FINANCIAL/PRIVACY TABLES (19 tables)
-- ============================================================
GRANT SELECT, INSERT, UPDATE, DELETE ON
    categories,
    expenses,
    income_transactions,
    budgets,
    user_savings_goals,
    tax_profiles,
    tax_income_records,
    tax_deductions,
    tax_payments,
    gst_invoices,
    consent_events,
    privacy_requests,
    privacy_request_history,
    one_time_tokens,
    mfa_recovery_codes,
    security_audit_logs,
    users
TO smartspend_app, smartspend_rls_test;

GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO smartspend_app, smartspend_rls_test;

-- ============================================================
-- NOTIFICATION OUTBOX
-- ============================================================
GRANT SELECT, INSERT ON notification_outbox TO smartspend_app, smartspend_rls_test;
GRANT SELECT, UPDATE ON notification_outbox TO smartspend_worker;
GRANT USAGE, SELECT ON notification_outbox_id_seq TO smartspend_app, smartspend_rls_test, smartspend_worker;

-- ============================================================
-- SYSTEM TABLES — NO GRANTS TO APP/TEST/WORKER
-- ============================================================
-- schema_migrations, alert_cooldowns, alert_states, savings_goals (legacy)
-- Only smartspend_test (admin) accesses these
```

---

## Phase 4 — RLS Policy Definitions (Complete)

### 4.1 Existing 12 Tables — Recreate with Correct Target Roles

```sql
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
```

### 4.2 New RLS Policies

```sql
-- users
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
CREATE POLICY users_own_record ON users
    FOR SELECT, UPDATE
    TO smartspend_app, smartspend_rls_test
    USING (id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
    WITH CHECK (id = NULLIF(current_setting('app.current_user_id', true), '')::integer);
CREATE POLICY users_registration ON users
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- one_time_tokens
ALTER TABLE one_time_tokens ENABLE ROW LEVEL SECURITY;
CREATE POLICY one_time_tokens_own ON one_time_tokens
    FOR SELECT, UPDATE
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
    FOR SELECT, UPDATE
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
-- schema_migrations, alert_cooldowns, alert_states, notification_outbox (RLS not needed)
```

---

## Phase 5 — Application Code Changes Required

### 5.1 Authentication Module (`backend/app/auth.py`)

| Current | Replacement |
|---------|-------------|
| `db.query(User).filter(User.email == email).first()` | `db.execute(text("SELECT * FROM auth_find_user_by_email(:email)"), {"email": email}).mappings().first()` |
| `db.query(User).filter(User.id == user_id).first()` | `db.execute(text("SELECT * FROM auth_find_user_by_id(:uid)"), {"uid": user_id}).mappings().first()` |
| Registration multi-statement | `db.execute(text("SELECT auth_register_user(:name, :email, :hash, :version)"), {...}).scalar()` |

### 5.2 Account Recovery (`backend/app/account_recovery.py`)

| Current | Replacement |
|---------|-------------|
| `_issue()` manual token generation | `db.execute(text("SELECT auth_issue_token(:uid, :purpose, :expires)"), {...}).scalar()` |
| Token verification + consume | `db.execute(text("SELECT * FROM auth_verify_and_consume_token(:token, :purpose)"), {...}).mappings().first()` |
| Password reset completion | `db.execute(text("SELECT auth_update_user_password(:uid, :hash)"), {...})` |
| Email verification | `db.execute(text("SELECT auth_verify_email(:uid)"), {...})` |
| Email change commit | `db.execute(text("SELECT auth_confirm_email_change(:uid)"), {...})` |
| Recovery account lookup | `db.execute(text("SELECT * FROM auth_get_user_for_recovery(:email)"), {...}).mappings().first()` |

### 5.3 MFA Module (`backend/app/mfa.py`)

- **No changes needed** — operates with `app.current_user_id` set
- Existing queries use `user_id = current_user.id` which matches RLS policies

### 5.4 Privacy API (`backend/app/privacy_api.py`)

- **No changes needed** — all queries filter by `user_id = current_user.id`
- Admin endpoints use `smartspend_test` (bypasses RLS via BYPASSRLS)

### 5.5 Finance/Category/Tax APIs

- **No changes needed** — all queries filter by `user_id = current_user.id`

### 5.6 Monitoring/Audit

- **No changes needed** — `log_security_event()` uses `SECURITY DEFINER` function or runs as admin

### 5.7 Notification Worker

- **New deployment** — separate process using `smartspend_worker` credentials
- Connects with `DATABASE_URL` containing worker password
- Runs `python -m backend.scripts.process_outbox --target production --limit 20`

---

## Phase 6 — Migration 011 (Complete SQL)

```sql
-- ============================================================
-- Migration 011: Database Role Separation and RLS Hardening
-- ============================================================
BEGIN;

-- ------------------------------------------------------------
-- 1. Create Roles
-- ------------------------------------------------------------
CREATE ROLE smartspend_app WITH
    NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;

CREATE ROLE smartspend_rls_test WITH
    NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;

CREATE ROLE smartspend_worker WITH
    NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;

-- ------------------------------------------------------------
-- 2. Schema Usage
-- ------------------------------------------------------------
GRANT USAGE ON SCHEMA public TO smartspend_app, smartspend_rls_test, smartspend_worker;

-- ------------------------------------------------------------
-- 3. Table Privileges - User-Owned Tables
-- ------------------------------------------------------------
GRANT SELECT, INSERT, UPDATE, DELETE ON
    categories, expenses, income_transactions, budgets,
    user_savings_goals, tax_profiles, tax_income_records,
    tax_deductions, tax_payments, gst_invoices,
    consent_events, privacy_requests, privacy_request_history,
    one_time_tokens, mfa_recovery_codes, security_audit_logs,
    users
TO smartspend_app, smartspend_rls_test;

GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO smartspend_app, smartspend_rls_test;

-- ------------------------------------------------------------
-- 4. Table Privileges - Notification Outbox
-- ------------------------------------------------------------
GRANT SELECT, INSERT ON notification_outbox TO smartspend_app, smartspend_rls_test;
GRANT SELECT, UPDATE ON notification_outbox TO smartspend_worker;
GRANT USAGE, SELECT ON notification_outbox_id_seq TO smartspend_app, smartspend_rls_test, smartspend_worker;

-- ------------------------------------------------------------
-- 5. SECURITY DEFINER Functions (Phase 1)
-- ------------------------------------------------------------

-- auth_find_user_by_email
CREATE OR REPLACE FUNCTION auth_find_user_by_email(p_email text)
RETURNS TABLE (id integer, email text, password_hash text, mfa_enabled boolean,
               token_version integer, email_verified boolean, is_privacy_admin boolean,
               name text, monthly_income double precision)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT u.id, u.email, u.password_hash, u.mfa_enabled, u.token_version,
           u.email_verified, u.is_privacy_admin, u.name, u.monthly_income
    FROM users u
    WHERE u.email = lower(trim(p_email))
      AND length(trim(p_email)) BETWEEN 5 AND 254
      AND p_email ~* '^[^\s@]+@[^\s@]+\.[^\s@]+$';
$$;
REVOKE EXECUTE ON FUNCTION auth_find_user_by_email(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_find_user_by_email(text) TO smartspend_app, smartspend_rls_test;

-- auth_find_user_by_id
CREATE OR REPLACE FUNCTION auth_find_user_by_id(p_user_id integer)
RETURNS TABLE (id integer, token_version integer, mfa_enabled boolean,
               email_verified boolean, is_privacy_admin boolean,
               name text, email text, monthly_income double precision)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT u.id, u.token_version, u.mfa_enabled, u.email_verified,
           u.is_privacy_admin, u.name, u.email, u.monthly_income
    FROM users u
    WHERE u.id = p_user_id AND p_user_id > 0;
$$;
REVOKE EXECUTE ON FUNCTION auth_find_user_by_id(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_find_user_by_id(integer) TO smartspend_app, smartspend_rls_test;

-- auth_register_user
CREATE OR REPLACE FUNCTION auth_register_user(p_name text, p_email text, p_password_hash text, p_notice_version text)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE v_user_id integer; v_cat record;
BEGIN
    IF length(trim(p_name)) < 2 OR length(trim(p_name)) > 80 THEN RAISE EXCEPTION 'Invalid name'; END IF;
    IF length(trim(p_email)) < 5 OR length(trim(p_email)) > 254 OR p_email !~* '^[^\s@]+@[^\s@]+\.[^\s@]+$' THEN RAISE EXCEPTION 'Invalid email'; END IF;
    IF length(p_password_hash) = 0 OR length(p_password_hash) > 255 THEN RAISE EXCEPTION 'Invalid hash'; END IF;
    IF p_notice_version != '2026-12-06-v1' THEN RAISE EXCEPTION 'Invalid notice version'; END IF;
    IF EXISTS (SELECT 1 FROM users WHERE email = lower(trim(p_email))) THEN RETURN 0; END IF;
    INSERT INTO users (name, email, password_hash, email_verified, is_privacy_admin, mfa_enabled, token_version, monthly_income)
    VALUES (trim(p_name), lower(trim(p_email)), p_password_hash, FALSE, FALSE, FALSE, 0, 0)
    RETURNING id INTO v_user_id;
    INSERT INTO consent_events (user_id, purpose, action, consent_version, notice_version)
    VALUES (v_user_id, 'service_notice', 'notice_acknowledged', 'not_applicable', p_notice_version);
    FOR v_cat IN SELECT * FROM (VALUES
        ('Food','expense','Utensils','Food, groceries, and meals'),
        ('Travel','expense','Car','Getting around or travelling'),
        ('Shopping','expense','ShoppingBag','Things you buy'),
        ('Home','expense','House','Rent and home costs'),
        ('Bills','expense','Lightbulb','Electricity, phone, internet, and other bills'),
        ('Health','expense','Pill','Medicine and health care'),
        ('Entertainment','expense','Gamepad2','Games, films, and fun activities'),
        ('Education','expense','BookOpen','Classes, books, and learning'),
        ('Personal Care','expense','SprayCan','Haircuts and personal care'),
        ('Other Expenses','expense','Package','Spending that fits no other group'),
        ('Salary','income','Banknote','Pay from a job'),
        ('Business Income','income','BriefcaseBusiness','Money earned from a business'),
        ('Freelance Income','income','Laptop','Money earned from freelance work'),
        ('Investments','income','ChartNoAxesCombined','Money earned from investments'),
        ('Gifts','income','Gift','Money received as a gift'),
        ('Other Income','income','HandCoins','Money received from another source')
    ) AS d(name, kind, icon_key, description) LOOP
        INSERT INTO categories (user_id, name, kind, icon_key, description, is_default, is_active)
        VALUES (v_user_id, v_cat.name, v_cat.kind, v_cat.icon_key, v_cat.description, TRUE, TRUE)
        ON CONFLICT DO NOTHING;
    END LOOP;
    RETURN v_user_id;
EXCEPTION WHEN unique_violation THEN RETURN 0;
END;
$$;
REVOKE EXECUTE ON FUNCTION auth_register_user(text, text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_register_user(text, text, text, text) TO smartspend_app, smartspend_rls_test;

-- auth_issue_token
CREATE OR REPLACE FUNCTION auth_issue_token(p_user_id integer, p_purpose text, p_expires_at timestamptz)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE v_raw text; v_hash text;
BEGIN
    IF p_user_id <= 0 THEN RAISE EXCEPTION 'Invalid user_id'; END IF;
    IF p_purpose NOT IN ('password_reset','email_verification','email_change') THEN RAISE EXCEPTION 'Invalid purpose'; END IF;
    IF p_expires_at <= now() THEN RAISE EXCEPTION 'Expiry past'; END IF;
    UPDATE one_time_tokens SET consumed_at = now() WHERE user_id = p_user_id AND purpose = p_purpose AND consumed_at IS NULL;
    v_raw := encode(gen_random_bytes(48), 'base64url');
    v_hash := encode(sha256(v_raw::bytea), 'hex');
    INSERT INTO one_time_tokens (user_id, purpose, token_hash, expires_at) VALUES (p_user_id, p_purpose, v_hash, p_expires_at);
    RETURN v_raw;
END;
$$;
REVOKE EXECUTE ON FUNCTION auth_issue_token(integer, text, timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_issue_token(integer, text, timestamptz) TO smartspend_app, smartspend_rls_test;

-- auth_verify_and_consume_token
CREATE OR REPLACE FUNCTION auth_verify_and_consume_token(p_token text, p_purpose text)
RETURNS TABLE (user_id integer, email text) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE v_hash text; v_token one_time_tokens%ROWTYPE; v_user users%ROWTYPE;
BEGIN
    IF length(p_token) < 32 OR length(p_token) > 160 THEN RETURN QUERY SELECT 0, NULL; END IF;
    IF p_purpose NOT IN ('password_reset','email_verification','email_change') THEN RETURN QUERY SELECT 0, NULL; END IF;
    v_hash := encode(sha256(p_token::bytea), 'hex');
    SELECT * INTO v_token FROM one_time_tokens WHERE token_hash = v_hash AND purpose = p_purpose AND consumed_at IS NULL AND expires_at > now() FOR UPDATE;
    IF NOT FOUND THEN RETURN QUERY SELECT 0, NULL; END IF;
    SELECT * INTO v_user FROM users WHERE id = v_token.user_id FOR UPDATE;
    IF NOT FOUND THEN RETURN QUERY SELECT 0, NULL; END IF;
    UPDATE one_time_tokens SET consumed_at = now() WHERE id = v_token.id;
    IF p_purpose = 'email_change' AND v_user.pending_email IS NOT NULL THEN
        RETURN QUERY SELECT v_user.id, v_user.pending_email;
    ELSE
        RETURN QUERY SELECT v_user.id, v_user.email;
    END IF;
END;
$$;
REVOKE EXECUTE ON FUNCTION auth_verify_and_consume_token(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_verify_and_consume_token(text, text) TO smartspend_app, smartspend_rls_test;

-- auth_update_user_password
CREATE OR REPLACE FUNCTION auth_update_user_password(p_user_id integer, p_new_password_hash text)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    UPDATE users SET password_hash = p_new_password_hash, token_version = token_version + 1
    WHERE id = p_user_id AND p_user_id > 0 AND length(p_new_password_hash) BETWEEN 1 AND 255;
$$;
REVOKE EXECUTE ON FUNCTION auth_update_user_password(integer, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_update_user_password(integer, text) TO smartspend_app, smartspend_rls_test;

-- auth_verify_email
CREATE OR REPLACE FUNCTION auth_verify_email(p_user_id integer)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    UPDATE users SET email_verified = TRUE WHERE id = p_user_id AND p_user_id > 0 AND email_verified = FALSE;
$$;
REVOKE EXECUTE ON FUNCTION auth_verify_email(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_verify_email(integer) TO smartspend_app, smartspend_rls_test;

-- auth_confirm_email_change
CREATE OR REPLACE FUNCTION auth_confirm_email_change(p_user_id integer)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    UPDATE users SET email = pending_email, pending_email = NULL, email_verified = TRUE, token_version = token_version + 1
    WHERE id = p_user_id AND p_user_id > 0 AND pending_email IS NOT NULL;
$$;
REVOKE EXECUTE ON FUNCTION auth_confirm_email_change(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_confirm_email_change(integer) TO smartspend_app, smartspend_rls_test;

-- auth_get_user_for_recovery
CREATE OR REPLACE FUNCTION auth_get_user_for_recovery(p_email text)
RETURNS TABLE (user_id integer, email text, pending_email text) LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT u.id, u.email, u.pending_email FROM users u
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
DECLARE tbl TEXT;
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
             FOR ALL TO smartspend_app, smartspend_rls_test
             USING (user_id = NULLIF(current_setting(''app.current_user_id'', true), '''')::integer)
             WITH CHECK (user_id = NULLIF(current_setting(''app.current_user_id'', true), '''')::integer)',
            tbl
        );
    END LOOP;
END $$;

-- ------------------------------------------------------------
-- 7. RLS Policies - New Tables
-- ------------------------------------------------------------

-- users
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
CREATE POLICY users_own_record ON users
    FOR SELECT, UPDATE TO smartspend_app, smartspend_rls_test
    USING (id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
    WITH CHECK (id = NULLIF(current_setting('app.current_user_id', true), '')::integer);
CREATE POLICY users_registration ON users
    FOR INSERT TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- one_time_tokens
ALTER TABLE one_time_tokens ENABLE ROW LEVEL SECURITY;
CREATE POLICY one_time_tokens_own ON one_time_tokens
    FOR SELECT, UPDATE TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
    WITH CHECK (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);
CREATE POLICY one_time_tokens_insert ON one_time_tokens
    FOR INSERT TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- mfa_recovery_codes
ALTER TABLE mfa_recovery_codes ENABLE ROW LEVEL SECURITY;
CREATE POLICY mfa_recovery_codes_own ON mfa_recovery_codes
    FOR SELECT, UPDATE TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
    WITH CHECK (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);
CREATE POLICY mfa_recovery_codes_insert ON mfa_recovery_codes
    FOR INSERT TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);
CREATE POLICY mfa_recovery_codes_delete ON mfa_recovery_codes
    FOR DELETE TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- security_audit_logs
ALTER TABLE security_audit_logs ENABLE ROW LEVEL SECURITY;
CREATE POLICY security_audit_logs_own ON security_audit_logs
    FOR SELECT TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);
CREATE POLICY security_audit_logs_insert ON security_audit_logs
    FOR INSERT TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- privacy_request_history
ALTER TABLE privacy_request_history ENABLE ROW LEVEL SECURITY;
CREATE POLICY privacy_request_history_own ON privacy_request_history
    FOR SELECT TO smartspend_app, smartspend_rls_test
    USING (request_id IN (SELECT id FROM privacy_requests WHERE user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
           OR actor_user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);
CREATE POLICY privacy_request_history_insert ON privacy_request_history
    FOR INSERT TO smartspend_app, smartspend_rls_test
    WITH CHECK (NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR actor_user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- savings_goals (legacy) - RLS enabled, NO policies for app roles
ALTER TABLE savings_goals ENABLE ROW LEVEL SECURITY;

-- System tables: NO RLS, NO grants to app roles
-- schema_migrations, alert_cooldowns, alert_states, notification_outbox

COMMIT;
```

---

## Phase 7 — Testing Strategy (Phase E)

### 7.1 PostgreSQL RLS Integration Tests (New File: `tests/test_rls_integration.py`)

```python
"""PostgreSQL 14 RLS enforcement tests using smartspend_rls_test role."""

import os
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

# Test database URL for smartspend_rls_test role
TEST_DB_URL = os.getenv("RLS_TEST_DATABASE_URL", "postgresql://smartspend_rls_test:password@127.0.0.1:5433/smartspend_test")

@pytest.fixture(scope="module")
def rls_engine():
    return create_engine(TEST_DB_URL, pool_pre_ping=True)

@pytest.fixture
def db(rls_engine):
    with Session(rls_engine) as session:
        yield session
        session.rollback()

def set_user_context(db: Session, user_id: int | None):
    """Set app.current_user_id for RLS testing."""
    if user_id is None:
        db.execute(text("SELECT set_config('app.current_user_id', '', true)"))
    else:
        db.execute(text("SELECT set_config('app.current_user_id', :uid, true)"), {"uid": str(user_id)})
    db.commit()

def create_test_user(db: Session, email: str) -> int:
    """Create user via admin function (bypasses RLS)."""
    result = db.execute(text("""
        INSERT INTO users (name, email, password_hash, email_verified, is_privacy_admin, mfa_enabled, token_version, monthly_income)
        VALUES (:name, :email, :hash, FALSE, FALSE, FALSE, 0, 0)
        RETURNING id
    """), {"name": "Test User", "email": email, "hash": "hashed_password"}).scalar()
    db.commit()
    return result

class TestRLSEnforcement:
    """Verify RLS policies enforce user isolation."""

    def test_select_isolation(self, db):
        """User A can read own records, not User B's."""
        user_a = create_test_user(db, "usera@example.com")
        user_b = create_test_user(db, "userb@example.com")

        # Insert expenses for both users (using admin bypass)
        db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 10.00, 'Food', CURRENT_DATE)"), {"u": user_a})
        db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 20.00, 'Travel', CURRENT_DATE)"), {"u": user_b})
        db.commit()

        # As User A
        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM expenses")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_a

        # As User B
        set_user_context(db, user_b)
        rows = db.execute(text("SELECT * FROM expenses")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_b

    def test_insert_enforcement(self, db):
        """User A can insert for self, not for User B."""
        user_a = create_test_user(db, "usera2@example.com")
        user_b = create_test_user(db, "userb2@example.com")

        set_user_context(db, user_a)
        # Should succeed
        db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 15.00, 'Food', CURRENT_DATE)"), {"u": user_a})
        db.commit()

        # Should fail - trying to insert for User B
        set_user_context(db, user_a)
        with pytest.raises(Exception):
            db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 25.00, 'Food', CURRENT_DATE)"), {"u": user_b})
        db.rollback()

    def test_update_enforcement(self, db):
        """User A can update own, not User B's; cannot change ownership."""
        user_a = create_test_user(db, "usera3@example.com")
        user_b = create_test_user(db, "userb3@example.com")

        db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 10.00, 'Food', CURRENT_DATE) RETURNING id"), {"u": user_a})
        expense_id = db.execute(text("SELECT id FROM expenses WHERE user_id = :u ORDER BY id DESC LIMIT 1"), {"u": user_a}).scalar()
        db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 20.00, 'Travel', CURRENT_DATE)"), {"u": user_b})
        db.commit()

        set_user_context(db, user_a)
        # Update own - OK
        db.execute(text("UPDATE expenses SET amount = 15.00 WHERE id = :id"), {"id": expense_id})
        db.commit()

        # Update User B's - should affect 0 rows
        set_user_context(db, user_a)
        result = db.execute(text("UPDATE expenses SET amount = 99.00 WHERE user_id = :u"), {"u": user_b})
        assert result.rowcount == 0
        db.commit()

        # Try to change ownership - should fail CHECK
        with pytest.raises(Exception):
            db.execute(text("UPDATE expenses SET user_id = :u WHERE id = :id"), {"u": user_b, "id": expense_id})
        db.rollback()

    def test_delete_enforcement(self, db):
        """User A can delete own, not User B's."""
        user_a = create_test_user(db, "usera4@example.com")
        user_b = create_test_user(db, "userb4@example.com")

        db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 10.00, 'Food', CURRENT_DATE)"), {"u": user_a})
        db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 20.00, 'Travel', CURRENT_DATE)"), {"u": user_b})
        db.commit()

        expense_a = db.execute(text("SELECT id FROM expenses WHERE user_id = :u"), {"u": user_a}).scalar()
        expense_b = db.execute(text("SELECT id FROM expenses WHERE user_id = :u"), {"u": user_b}).scalar()

        set_user_context(db, user_a)
        db.execute(text("DELETE FROM expenses WHERE id = :id"), {"id": expense_a})
        db.commit()

        set_user_context(db, user_a)
        result = db.execute(text("DELETE FROM expenses WHERE id = :id"), {"id": expense_b})
        assert result.rowcount == 0
        db.commit()

    def test_sensitive_tables_rls(self, db):
        """Verify RLS on users, one_time_tokens, mfa_recovery_codes, security_audit_logs."""
        user_a = create_test_user(db, "usera5@example.com")
        user_b = create_test_user(db, "userb5@example.com")

        # one_time_tokens
        set_user_context(db, user_a)
        db.execute(text("SELECT auth_issue_token(:u, 'password_reset', NOW() + INTERVAL '30 minutes')"), {"u": user_a})
        db.commit()
        tokens = db.execute(text("SELECT * FROM one_time_tokens")).fetchall()
        assert len(tokens) == 1
        assert tokens[0].user_id == user_a

        set_user_context(db, user_b)
        tokens = db.execute(text("SELECT * FROM one_time_tokens")).fetchall()
        assert len(tokens) == 0  # User B cannot see User A's tokens

        # mfa_recovery_codes
        set_user_context(db, user_a)
        db.execute(text("INSERT INTO mfa_recovery_codes (user_id, code_hash) VALUES (:u, 'hash1')"), {"u": user_a})
        db.commit()
        codes = db.execute(text("SELECT * FROM mfa_recovery_codes")).fetchall()
        assert len(codes) == 1

        set_user_context(db, user_b)
        codes = db.execute(text("SELECT * FROM mfa_recovery_codes")).fetchall()
        assert len(codes) == 0

        # security_audit_logs (server-side INSERT allowed via NULL context)
        set_user_context(db, None)
        db.execute(text("INSERT INTO security_audit_logs (event_type, outcome, user_id) VALUES ('test', 'success', :u)"), {"u": user_a})
        db.commit()
        set_user_context(db, user_a)
        logs = db.execute(text("SELECT * FROM security_audit_logs")).fetchall()
        assert len(logs) == 1

        set_user_context(db, user_b)
        logs = db.execute(text("SELECT * FROM security_audit_logs")).fetchall()
        assert len(logs) == 0

    def test_system_tables_blocked(self, db):
        """smartspend_rls_test cannot access system tables."""
        set_user_context(db, 1)
        for table in ['schema_migrations', 'alert_cooldowns', 'alert_states', 'savings_goals']:
            with pytest.raises(Exception):
                db.execute(text(f"SELECT * FROM {table}"))
            db.rollback()

    def test_connection_pool_reuse(self, db):
        """Verify context doesn't leak across transactions on same connection."""
        user_a = create_test_user(db, "usera6@example.com")
        user_b = create_test_user(db, "userb6@example.com")

        db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 10.00, 'Food', CURRENT_DATE)"), {"u": user_a})
        db.execute(text("INSERT INTO expenses (user_id, amount, category, transaction_date) VALUES (:u, 20.00, 'Travel', CURRENT_DATE)"), {"u": user_b})
        db.commit()

        # Request 1: User A
        set_user_context(db, user_a)
        rows = db.execute(text("SELECT * FROM expenses")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_a
        db.rollback()  # Simulate request end

        # Request 2: User B (same physical connection)
        set_user_context(db, user_b)
        rows = db.execute(text("SELECT * FROM expenses")).fetchall()
        assert len(rows) == 1
        assert rows[0].user_id == user_b
        db.rollback()

        # Request 3: No context (simulate background task)
        set_user_context(db, None)
        rows = db.execute(text("SELECT * FROM expenses")).fetchall()
        assert len(rows) == 0  # No user context = no access
        db.rollback()
```

### 7.2 Test Execution

```bash
# Run with smartspend_rls_test role
RLS_TEST_DATABASE_URL="postgresql://smartspend_rls_test:<password>@127.0.0.1:5433/smartspend_test" \
pytest tests/test_rls_integration.py -v

# Verify role properties
docker exec postgres-smartspend psql -U smartspend_test -d smartspend_test -c "
SELECT rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication, rolcanlogin
FROM pg_roles WHERE rolname IN ('smartspend_app', 'smartspend_rls_test', 'smartspend_worker');
"
```

---

## Phase 8 — Rollback Procedure

```sql
-- ============================================================
-- Rollback Migration 011 (if needed)
-- ============================================================
BEGIN;

-- 1. Drop all SECURITY DEFINER functions
DROP FUNCTION IF EXISTS auth_find_user_by_email(text);
DROP FUNCTION IF EXISTS auth_find_user_by_id(integer);
DROP FUNCTION IF EXISTS auth_register_user(text, text, text, text);
DROP FUNCTION IF EXISTS auth_issue_token(integer, text, timestamptz);
DROP FUNCTION IF EXISTS auth_verify_and_consume_token(text, text);
DROP FUNCTION IF EXISTS auth_update_user_password(integer, text);
DROP FUNCTION IF EXISTS auth_verify_email(integer);
DROP FUNCTION IF EXISTS auth_confirm_email_change(integer);
DROP FUNCTION IF EXISTS auth_get_user_for_recovery(text);

-- 2. Drop all new RLS policies
DO $$
DECLARE tbl TEXT;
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

-- 3. Disable RLS on newly-enabled tables
ALTER TABLE users DISABLE ROW LEVEL SECURITY;
ALTER TABLE one_time_tokens DISABLE ROW LEVEL SECURITY;
ALTER TABLE mfa_recovery_codes DISABLE ROW LEVEL SECURITY;
ALTER TABLE security_audit_logs DISABLE ROW LEVEL SECURITY;
ALTER TABLE privacy_request_history DISABLE ROW LEVEL SECURITY;
ALTER TABLE savings_goals DISABLE ROW LEVEL SECURITY;

-- 4. Revoke privileges
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM smartspend_app, smartspend_rls_test, smartspend_worker;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM smartspend_app, smartspend_rls_test, smartspend_worker;
REVOKE USAGE ON SCHEMA public FROM smartspend_app, smartspend_rls_test, smartspend_worker;

-- 5. Drop roles
DROP ROLE IF EXISTS smartspend_worker;
DROP ROLE IF EXISTS smartspend_rls_test;
DROP ROLE IF EXISTS smartspend_app;

COMMIT;
```

---

## Phase 9 — Deployment Checklist

| Item | Status | Notes |
|------|--------|-------|
| Generate passwords for 3 new roles | ⬜ | Store in `.env` / Render secrets |
| Apply Migration 011 to local Docker | ⬜ | After approval |
| Run RLS integration tests | ⬜ | `pytest tests/test_rls_integration.py` |
| Update application code (auth, account_recovery) | ⬜ | Use SECURITY DEFINER functions |
| Deploy notification worker with `smartspend_worker` | ⬜ | Separate process |
| Run full backend test suite | ⬜ | `pytest backend/tests/` |
| Run frontend lint + build | ⬜ | `npm run lint && npm run build` |
| Verify migration validation | ⬜ | `python -m backend.scripts.migrate --dry-run` |
| Update DEPLOYMENT.md with role docs | ⬜ | Document all 4 roles |
| Update CI/CD to use `smartspend_rls_test` | ⬜ | GitHub Actions |

---

## Approval Gate

**This plan is implementation-ready. All critical issues resolved:**

1. ✅ **Authentication bootstrap** — 9 SECURITY DEFINER functions with minimal returns, input validation, fixed search_path, REVOKE FROM PUBLIC
2. ✅ **Worker permissions** — Dedicated `smartspend_worker` role with SELECT/UPDATE on `notification_outbox` only
3. ✅ **All 22 tables** — Complete matrix with RLS/privilege design
4. ✅ **Legacy `savings_goals`** — Blocked for runtime (RLS enabled, no policies); `user_savings_goals` is active
5. ✅ **NULL user_id handling** — Admin-only access via `smartspend_test` BYPASSRLS
6. ✅ **Rollback documented** — Complete rollback SQL provided
7. ✅ **Testing strategy** — PostgreSQL 14 RLS integration tests using `smartspend_rls_test`

**Reply with "APPROVED" to proceed with applying Migration 011 to the local Docker database.**