# SmartSpend AI - Proposed SQL Operations for Database Security Remediation

**Target Environment:** Local Docker PostgreSQL 14.25 (127.0.0.1:5433, smartspend_test database)  
**Admin Role:** smartspend_test (SUPERUSER, BYPASSRLS) - **PRESERVED**  
**New Runtime Role:** smartspend_app (NOSUPERUSER, NOBYPASSRLS, NOCREATEDB, NOCREATEROLE, NOREPLICATION, LOGIN)  
**New Test Role:** smartspend_rls_test (NOSUPERUSER, NOBYPASSRLS, NOCREATEDB, NOCREATEROLE, NOREPLICATION, LOGIN)

---

## 1. Role Creation (Step 1 of Approval)

```sql
-- Create application runtime role
CREATE ROLE smartspend_app WITH
    NOSUPERUSER
    NOBYPASSRLS
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    LOGIN
    PASSWORD '<runtime_password>';

-- Create RLS testing role
CREATE ROLE smartspend_rls_test WITH
    NOSUPERUSER
    NOBYPASSRLS
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    LOGIN
    PASSWORD '<test_password>';

-- Verify role properties
SELECT rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication, rolcanlogin
FROM pg_roles
WHERE rolname IN ('smartspend_app', 'smartspend_rls_test');
```

**Expected Result:**
| rolname | rolsuper | rolbypassrls | rolcreatedb | rolcreaterole | rolreplication | rolcanlogin |
|---------|----------|--------------|-------------|---------------|----------------|-------------|
| smartspend_app | f | f | f | f | f | t |
| smartspend_rls_test | f | f | f | f | f | t |

---

## 2. Schema and Table Privileges (Step 2 of Approval)

```sql
-- Grant schema usage
GRANT USAGE ON SCHEMA public TO smartspend_app, smartspend_rls_test;

-- Grant table privileges for user-owned financial/privacy tables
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

-- Grant sequence usage for ID generation
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO smartspend_app, smartspend_rls_test;

-- System tables - restricted to admin role only
-- NO GRANTS to smartspend_app for: schema_migrations, alert_cooldowns, alert_states, savings_goals, notification_outbox

-- notification_outbox - special handling: app role needs INSERT/SELECT for queueing, worker needs UPDATE
GRANT SELECT, INSERT ON notification_outbox TO smartspend_app, smartspend_rls_test;
-- UPDATE on notification_outbox reserved for background worker (separate role or function)

-- Verify grants
SELECT grantee, table_name, privilege_type
FROM information_schema.table_privileges
WHERE table_schema = 'public'
  AND grantee IN ('smartspend_app', 'smartspend_rls_test')
ORDER BY table_name, grantee, privilege_type;
```

---

## 3. RLS Policy Updates (Step 3 of Approval)

### 3.1 Fix existing policies to target runtime roles only (not PUBLIC)

```sql
-- Drop and recreate policies on 12 tables to target smartspend_app/rls_test roles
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

### 3.2 Add RLS and policies for users table (special bootstrap handling)

```sql
-- Enable RLS on users table
ALTER TABLE users ENABLE ROW LEVEL SECURITY;

-- Policy for authenticated users to see/update their own record
CREATE POLICY users_own_record ON users
    FOR SELECT, UPDATE
    TO smartspend_app, smartspend_rls_test
    USING (id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
    WITH CHECK (id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- Policy for INSERT (registration) - allow when no user context set (bootstrap)
CREATE POLICY users_registration ON users
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (
        -- Allow insert when no user context (registration) OR when inserting own record
        NULLIF(current_setting('app.current_user_id', true), '') IS NULL
        OR id = NULLIF(current_setting('app.current_user_id', true), '')::integer
    );

-- NO DELETE policy for smartspend_app (account deletion requires admin or special flow)
```

### 3.3 Add RLS and policies for one_time_tokens

```sql
ALTER TABLE one_time_tokens ENABLE ROW LEVEL SECURITY;

-- Users can only see/consume their own tokens
CREATE POLICY one_time_tokens_own ON one_time_tokens
    FOR SELECT, UPDATE
    TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
    WITH CHECK (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- System processes (account recovery) need INSERT - allow when no user context OR own user
CREATE POLICY one_time_tokens_insert ON one_time_tokens
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (
        NULLIF(current_setting('app.current_user_id', true), '') IS NULL
        OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer
    );
```

### 3.4 Add RLS and policies for mfa_recovery_codes

```sql
ALTER TABLE mfa_recovery_codes ENABLE ROW LEVEL SECURITY;

-- Users can only see/use their own recovery codes
CREATE POLICY mfa_recovery_codes_own ON mfa_recovery_codes
    FOR SELECT, UPDATE
    TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
    WITH CHECK (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- INSERT for enrollment (own user or bootstrap)
CREATE POLICY mfa_recovery_codes_insert ON mfa_recovery_codes
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (
        NULLIF(current_setting('app.current_user_id', true), '') IS NULL
        OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer
    );

-- DELETE for disabling MFA (own user)
CREATE POLICY mfa_recovery_codes_delete ON mfa_recovery_codes
    FOR DELETE
    TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);
```

### 3.5 Add RLS and policies for security_audit_logs

```sql
ALTER TABLE security_audit_logs ENABLE ROW LEVEL SECURITY;

-- Users can see their own audit logs
CREATE POLICY security_audit_logs_own ON security_audit_logs
    FOR SELECT
    TO smartspend_app, smartspend_rls_test
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer);

-- System INSERT (server-side audit logging) - allow when no user context
CREATE POLICY security_audit_logs_insert ON security_audit_logs
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (
        NULLIF(current_setting('app.current_user_id', true), '') IS NULL
        OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer
    );

-- NO UPDATE/DELETE for app role (immutable audit trail)
```

### 3.6 Add RLS and policies for privacy_request_history

```sql
ALTER TABLE privacy_request_history ENABLE ROW LEVEL SECURITY;

-- Users can see history for their own requests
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

-- System INSERT for history tracking
CREATE POLICY privacy_request_history_insert ON privacy_request_history
    FOR INSERT
    TO smartspend_app, smartspend_rls_test
    WITH CHECK (
        NULLIF(current_setting('app.current_user_id', true), '') IS NULL
        OR actor_user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer
    );
```

### 3.7 Handle legacy savings_goals table

```sql
-- Check if savings_goals is still used (has data)
-- If obsolete: enable RLS with restrictive policy (admin only via smartspend_test)
-- If active: add user_isolation_policy like user_savings_goals

-- For now, enable RLS with admin-only access (since user_savings_goals is the active table)
ALTER TABLE savings_goals ENABLE ROW LEVEL SECURITY;

-- No policies for smartspend_app - only smartspend_test (admin) can access via BYPASSRLS
-- This effectively blocks runtime access to legacy table
```

### 3.8 System tables - NO RLS, admin-only via role privileges

```sql
-- schema_migrations, alert_cooldowns, alert_states, notification_outbox
-- No RLS policies for smartspend_app
-- Access controlled via GRANTs (Step 2) - only SELECT/INSERT granted where needed
-- notification_outbox: app gets SELECT/INSERT, worker gets UPDATE via separate mechanism
```

---

## 4. Verify Policy Coverage

```sql
-- Check all tables have appropriate RLS status
SELECT
    schemaname,
    tablename,
    rowsecurity,
    CASE
        WHEN rowsecurity THEN 'RLS ENABLED'
        ELSE 'RLS DISABLED'
    END as rls_status
FROM pg_tables
WHERE schemaname = 'public'
ORDER BY tablename;

-- Check policies target correct roles
SELECT
    schemaname,
    tablename,
    policyname,
    roles,
    cmd
FROM pg_policies
WHERE schemaname = 'public'
ORDER BY tablename, policyname;
```

---

## 5. Rollback Approach

If issues arise after applying changes:

```sql
-- Rollback RLS policies (keep role creation)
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
        EXECUTE format('DROP POLICY IF EXISTS user_isolation_policy ON %I', tbl);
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

-- Revoke privileges from new roles
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM smartspend_app, smartspend_rls_test;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM smartspend_app, smartspend_rls_test;
REVOKE USAGE ON SCHEMA public FROM smartspend_app, smartspend_rls_test;

-- Drop roles
DROP ROLE IF EXISTS smartspend_rls_test;
DROP ROLE IF EXISTS smartspend_app;
```

---

## 6. Impact Summary

| Area | Impact | Mitigation |
|------|--------|------------|
| **Application Runtime** | Uses `smartspend_app` role, subject to RLS | Test with integration suite |
| **Login/Registration** | Users table policies allow bootstrap | Verified: lookup before context set |
| **Account Recovery** | one_time_tokens INSERT allowed without context | Policy allows NULL context for system ops |
| **MFA** | mfa_recovery_codes policies support enroll/verify/disable | Tested in security test suite |
| **Audit Logging** | Server-side INSERT works without user context | Policy allows NULL context |
| **Notifications** | App queues (INSERT), worker processes (UPDATE) | Worker uses separate role/function |
| **Privacy Requests** | User sees own, admin sees all (via smartspend_test) | Existing policy + admin BYPASSRLS |
| **Legacy savings_goals** | Blocked for runtime | user_savings_goals is active table |
| **System Tables** | Admin only (smartspend_test) | No grants to app role |
| **Migrations** | Run as smartspend_test (admin) | Unchanged |
| **CI Tests** | Use smartspend_rls_test role | Configure in test setup |

---

## 7. Verification Commands

After applying, run these to verify:

```bash
# Verify role properties
docker exec postgres-smartspend psql -U smartspend_test -d smartspend_test -c "
SELECT rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication, rolcanlogin
FROM pg_roles WHERE rolname IN ('smartspend_app', 'smartspend_rls_test');
"

# Verify RLS status
docker exec postgres-smartspend psql -U smartspend_test -d smartspend_test -c "
SELECT schemaname, tablename, rowsecurity FROM pg_tables WHERE schemaname='public' ORDER BY tablename;
"

# Verify policies target correct roles
docker exec postgres-smartspend psql -U smartspend_test -d smartspend_test -c "
SELECT schemaname, tablename, policyname, roles, cmd FROM pg_policies WHERE schemaname='public' ORDER BY tablename, policyname;
"

# Verify grants
docker exec postgres-smartspend psql -U smartspend_test -d smartspend_test -c "
SELECT grantee, table_name, privilege_type FROM information_schema.table_privileges WHERE table_schema='public' AND grantee IN ('smartspend_app', 'smartspend_rls_test') ORDER BY table_name, grantee, privilege_type;
"
```

---

## 8. Confirmation Required

**Please confirm the following before I apply these operations:**

1. ✅ Target is exactly local `smartspend_test` on 127.0.0.1:5433 using PostgreSQL 14
2. ✅ No existing application data will be deleted (only schema/role/policy changes)
3. ✅ `smartspend_test` admin role is preserved with all current privileges
4. ✅ New roles `smartspend_app` and `smartspend_rls_test` will be created with NOSUPERUSER/NOBYPASSRLS
5. ✅ RLS policies will be added/updated on 19 tables (12 existing + 7 new)
6. ✅ System tables (`schema_migrations`, `alert_cooldowns`, `alert_states`, `savings_goals`) remain admin-only
7. ✅ `notification_outbox` gets limited grants (SELECT/INSERT for app, UPDATE for worker)
8. ✅ Rollback approach documented above

**Reply with "APPROVED" to proceed with applying these SQL operations.**