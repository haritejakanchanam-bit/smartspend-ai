# SmartSpend AI - Database Security Inventory (Phase A Audit Results)

**Audit Date:** 2026-12-14  
**Environment:** PostgreSQL 14.25 on Docker (127.0.0.1:5433)  
**Database:** smartspend_test  
**Admin Role:** smartspend_test (SUPERUSER, BYPASSRLS, CREATEDB, CREATEROLE, REPLICATION, LOGIN)

---

## 1. Table-by-Table Security Inventory

| Table | RLS Enabled | Existing Policies | Contains User Data? | Contains Auth/Sensitive Data? | App Modules Accessing | Required Operations | Recommended Protection |
|-------|-------------|-------------------|---------------------|------------------------------|----------------------|---------------------|------------------------|
| **users** | No | None | YES (all) | YES (password_hash, mfa_secret, email) | auth, mfa, account_recovery, privacy | SELECT (login/lookup), INSERT (register), UPDATE (profile/password/mfa), DELETE (account deletion) | **RLS + Role Privileges** - Special handling for login bootstrap |
| **one_time_tokens** | No | None | YES (user_id) | YES (token_hash) | account_recovery | SELECT (verify), INSERT (issue), UPDATE (consume) | **RLS** - Restrict to owning user + system processes |
| **mfa_recovery_codes** | No | None | YES (user_id) | YES (code_hash) | mfa, auth | SELECT (verify), INSERT (enroll), UPDATE (use), DELETE (disable) | **RLS** - Restrict to owning user |
| **security_audit_logs** | No | None | PARTIAL (user_id nullable) | YES (event_type, ip_hash, metadata) | audit, auth, mfa, account_recovery, monitoring | INSERT (server-side), SELECT (admin/privacy) | **RLS + Role Separation** - User sees own, admin sees all |
| **notification_outbox** | No | None | NO (recipient email only) | YES (encrypted_payload) | notifications, account_recovery, mfa, privacy | INSERT (queue), UPDATE (process), SELECT (metrics) | **Role-Based** - System worker needs cross-user access |
| **privacy_requests** | Yes | user_isolation_policy | YES (user_id nullable) | YES (message, request_type) | privacy_api | SELECT, INSERT, UPDATE | **RLS** (existing) - User sees own, admin sees all |
| **privacy_request_history** | No | None | PARTIAL (actor_user_id) | YES (staff_note, public_message) | privacy_api | SELECT (user/admin), INSERT (system) | **RLS** - User sees own requests' history |
| **consent_events** | Yes | user_isolation_policy | YES (user_id) | YES (purpose, action) | auth, privacy_api | SELECT, INSERT | **RLS** (existing) - User sees own |
| **expenses** | Yes | user_isolation_policy | YES (user_id) | NO | finance_api, expense_api | SELECT, INSERT, UPDATE, DELETE | **RLS** (existing) - User owns records |
| **income_transactions** | Yes | user_isolation_policy | YES (user_id) | NO | finance_api | SELECT, INSERT, UPDATE, DELETE | **RLS** (existing) - User owns records |
| **categories** | Yes | user_isolation_policy | YES (user_id) | NO | category_api, finance_api | SELECT, INSERT, UPDATE, DELETE | **RLS** (existing) - User owns records |
| **budgets** | Yes | user_isolation_policy | YES (user_id) | NO | finance_api | SELECT, INSERT, UPDATE, DELETE | **RLS** (existing) - User owns records |
| **user_savings_goals** | Yes | user_isolation_policy | YES (user_id) | NO | finance_api | SELECT, INSERT, UPDATE, DELETE | **RLS** (existing) - User owns records |
| **savings_goals** | No | None | YES (user_id) | NO | (legacy) | SELECT, INSERT, UPDATE, DELETE | **RLS** - Legacy table, restrict if obsolete |
| **tax_profiles** | Yes | user_isolation_policy | YES (user_id) | NO | tax_api | SELECT, INSERT, UPDATE, DELETE | **RLS** (existing) - User owns records |
| **tax_income_records** | Yes | user_isolation_policy | YES (user_id) | NO | tax_api | SELECT, INSERT, UPDATE, DELETE | **RLS** (existing) - User owns records |
| **tax_deductions** | Yes | user_isolation_policy | YES (user_id) | NO | tax_api | SELECT, INSERT, UPDATE, DELETE | **RLS** (existing) - User owns records |
| **tax_payments** | Yes | user_isolation_policy | YES (user_id) | NO | tax_api | SELECT, INSERT, UPDATE, DELETE | **RLS** (existing) - User owns records |
| **gst_invoices** | Yes | user_isolation_policy | YES (user_id) | NO | tax_api | SELECT, INSERT, UPDATE, DELETE | **RLS** (existing) - User owns records |
| **schema_migrations** | No | None | NO | NO (migration metadata) | migrations, bootstrap | SELECT, INSERT (admin only) | **Role-Based** - Admin/migration role only |
| **alert_cooldowns** | No | None | NO | NO (monitoring state) | monitoring | SELECT, INSERT, UPDATE | **Role-Based** - Monitoring/admin role |
| **alert_states** | No | None | NO | NO (monitoring state) | monitoring | SELECT, INSERT, UPDATE | **Role-Based** - Monitoring/admin role |

---

## 2. Current RLS Policy Analysis

### Existing Policies (12 tables with `user_isolation_policy`):
```sql
USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
WITH CHECK (user_id = NULLIF(current_setting('app.current_user_id', true), '')::integer)
```

**Issues identified:**
1. **Applies to `PUBLIC` role** - affects all roles including superusers (though they have BYPASSRLS)
2. **No special handling for `users` table** - would break login bootstrap
3. **No policies on sensitive auth tables** - `one_time_tokens`, `mfa_recovery_codes`, `security_audit_logs`
4. **`notification_outbox` has no RLS** - needs system worker access pattern
5. **`privacy_request_history` has no RLS** - needs user + admin access
6. **Legacy `savings_goals` table** - no RLS, unclear if still used
7. **System tables** (`schema_migrations`, `alert_cooldowns`, `alert_states`) - no RLS, should be admin-only

---

## 3. Authentication Context Implementation

**Current implementation in `auth.py:get_current_user()` (line 428-429):**
```python
if db.bind and db.bind.dialect.name == "postgresql":
    db.execute(text("SELECT set_config('app.current_user_id', :uid, true)"), {"uid": str(user.id)})
```

**Properties:**
- Transaction-local (`is_local = true`)
- Set after JWT validation
- User lookup happens BEFORE context is set (bootstrap works)
- Connection pool recycling (`pool_recycle=1800`) - must verify cleanup

---

## 4. Required Database Role Separation

### Role 1: `smartspend_test` (Admin) - **PRESERVE EXISTING**
- SUPERUSER, BYPASSRLS, CREATEDB, CREATEROLE, REPLICATION, LOGIN
- Purpose: Local admin, migrations, test setup, verification
- Owns all tables

### Role 2: `smartspend_app` (Runtime) - **CREATE NEW**
- NOSUPERUSER, NOBYPASSRLS, NOCREATEDB, NOCREATEROLE, NOREPLICATION, LOGIN
- Purpose: Application runtime, normal operations subject to RLS
- Does NOT own tables
- Granted: USAGE on schema, SELECT/INSERT/UPDATE/DELETE on app tables, USAGE on sequences

### Role 3: `smartspend_rls_test` (Testing) - **CREATE NEW**
- NOSUPERUSER, NOBYPASSRLS, NOCREATEDB, NOCREATEROLE, NOREPLICATION, LOGIN
- Purpose: Integration testing with RLS enforcement
- Same privileges as `smartspend_app` but separate for test isolation

---

## 5. Migration and Deployment Dependencies

- Migration 009 already applied (created RLS on 12 tables)
- Need new migration (011) for:
  - Role creation
  - Additional RLS policies on 10 tables
  - Policy fixes (users table bootstrap, system tables)
  - Privilege grants to `smartspend_app`
- Bootstrap scripts use `smartspend_test` (admin)
- CI tests should use `smartspend_rls_test`
- Production Render uses `smartspend_app` equivalent

---

## 6. Approval Gate - Proposed SQL Operations

See `PROPOSED_SQL_OPERATIONS.md` for exact SQL to be executed after approval.