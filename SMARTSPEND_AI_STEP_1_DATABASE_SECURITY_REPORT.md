# SMARTSPEND AI — Step 1: Database Security Report

**Date:** 2026-12-14
**Target Database:** `smartspend_test` (PostgreSQL 14.25, Docker container `postgres-smartspend`)
**Working Directory:** `C:\Users\Pc\Documents\SmartSpend-AI`
**Migration 011 Status:** Committed at `6cdeed7`, **NOT applied** to original database

---

## Requirements and Findings

| # | Requirement | Status | Evidence |
|---|-------------|--------|----------|
| 1 | **SECURITY DEFINER function ownership** | **FAIL** | No SECURITY DEFINER functions currently installed in `smartspend_test`. The 9 functions plus `encode_base64url` and `decode_base64url` exist only in the migration SQL (`backend/migrations/011_security_role_separation_rls.sql`). No dedicated ownership role (e.g., `smartspend_auth`) exists. Functions will be owned by `smartspend_test` (superuser) by default upon creation. |
| 2 | **Dedicated smartspend_auth NOLOGIN ownership** | **FAIL** | No `smartspend_auth` role exists. The migration SQL creates 3 roles (`smartspend_app`, `smartspend_rls_test`, `smartspend_worker`) all with `NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN`. A dedicated `smartspend_auth` NOLOGIN role is **not** implemented. Without it, function ownership defaults to the creating superuser (`smartspend_test`), which undermines the role-separation architecture. |
| 3 | **Fixed search_path and PUBLIC EXECUTE revocation** | **PASS** | All 9 SECURITY DEFINER functions in the migration SQL explicitly set `SET search_path = pg_catalog, public` and include `REVOKE EXECUTE ON FUNCTION FROM PUBLIC` followed by `GRANT EXECUTE TO smartspend_app, smartspend_rls_test`. This design prevents privilege escalation via search_path hijacking and blocks PUBLIC-level function execution. |
| 4 | **Least-privilege application, test and worker roles** | **UNVERIFIED** | The migration SQL defines 3 roles with identical attribute lists (`NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN`). The architectural intent distinguishes `smartspend_app` (general operations), `smartspend_rls_test` (RLS-aware operations), and `smartspend_worker` (limited operations). However, the current database has **no app/rls/worker roles installed** — only `smartspend_test` (superuser with Bypass RLS) exists. Role-less status means least-privilege cannot be verified in production yet. |
| 5 | **RLS enabled and forced where required** | **PARTIAL** | RLS is enabled on 12 of 22 tables: `budgets`, `categories`, `consent_events`, `expenses`, `gst_invoices`, `income_transactions`, `tax_deductions`, `tax_income_records`, `tax_payments`, `tax_profiles`, `user_savings_goals`, `privacy_requests`. All 12 have `user_isolation_policy` targeting `{public}` with `USING (user_id = NULLIF(current_setting('app.current_user_id', true), '''')::integer)`. **`notification_outbox` has NO RLS enabled** (rowsecurity = f). **`savings_goals` has RLS enabled but **NO policies** — access is blocked for app roles (admin access via BYPASSRLS only). Tables without RLS: `alert_cooldowns`, `alert_states`, `mfa_recovery_codes`, `notification_outbox`, `one_time_tokens`, `privacy_request_history`, `schema_migrations`, `security_audit_logs`, `users`. |
| 6 | **Correct user-level data isolation** | **FAIL** (without Migration 011) | Current database has no user-level data isolation beyond the existing `user_isolation_policy` on 12 tables (visible via `pg_policies`). These policies target `{public}` and reference `app.current_user_id` — an application-level configuration, not a database-enforced mechanism. Without Migration 011's additional RLS policies on `users`, `one_time_tokens`, `mfa_recovery_codes`, `security_audit_logs`, `privacy_request_history`, and `savings_goals`, user data isolation is **incomplete**. The migration adds 6 new tables with RLS plus expands policies on existing tables. |
| 7 | **notification_outbox worker access** | **UNVERIFIED** | Migration SQL grants: `GRANT SELECT, INSERT ON notification_outbox TO smartspend_app, smartspend_rls_test;` and `GRANT SELECT, UPDATE ON notification_outbox TO smartspend_worker;`. The worker role is defined in migration but **not yet created** in the database. Current `notification_outbox` has no RLS, so all roles can bypass RLS. Worker-specific access cannot be verified until roles are installed and RLS is enabled. |
| 8 | **Explicit table columns and minimum grants** | **FAIL** | Migration SQL grants broad privileges: `GRANT SELECT, INSERT, UPDATE, DELETE ON [19 tables] TO smartspend_app, smartspend_rls_test;`. This exceeds least-privilege for a role that should only read/modify its own data via RLS. The `smartspend_worker` role gets `GRANT SELECT, UPDATE ON notification_outbox TO smartspend_worker;` plus `GRANT USAGE, SELECT ON notification_outbox_id_seq TO smartspend_app, smartspend_rls_test, smartspend_worker;` — more targeted but still not minimal. No role has column-level grants specified. |
| 9 | **Sequence privileges** | **FAIL** | Migration SQL grants: `GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO smartspend_app, smartspend_rls_test;`. This is a blanket grant across all 18 sequences, many of which may not be needed by these roles. No sequence-specific restrictions. The `smartspend_worker` role gets `GRANT USAGE, SELECT ON notification_outbox_id_seq TO smartspend_app, smartspend_rls_test, smartspend_worker;` — limited to one sequence. No minimum-grant verification possible without roles installed. |
| 10 | **PostgreSQL 14.25 SQL and function compatibility** | **PASS** | All SQL syntax in migration 011 is valid for PostgreSQL 14.25: `DO $$` blocks, `IF NOT EXISTS`, `IF/ELSE`, `ALTER ROLE`, `GRANT/REVOKE`, `CREATE POLICY`, `ENABLE ROW LEVEL SECURITY`, `current_setting()`, `NULLIF()`, `encode(text, 'base64')`, `decode(bytea, 'base64')`, `replace()`, `trim(trailing)`, `RAISE EXCEPTION`, `SECURITY DEFINER`, `SET search_path`. The `encode_base64url`/`decode_base64url` helpers use only PostgreSQL 14-native functions (`encode`, `decode`, `replace`, `trim`) — no PostgreSQL 15+ features. Base64URL padding removal (`trim(trailing '=')`) is compatible with Python's `base64.urlsafe_b64encode` behavior. |

---

## Exact File Paths

| File | Purpose |
|------|---------|
| `backend/migrations/011_security_role_separation_rls.sql` | Migration 011 up — roles, grants, Base64URL helpers, 9 SECURITY DEFINER functions, RLS policies |
| `backend/migrations/011_security_role_separation_rls_down.sql` | Migration 011 rollback — drops functions, policies, revokes grants, drops roles |
| `backend/migrations/README.md` | Migration directory documentation |
| `SMARTSPEND_AI_STEP_1_DATABASE_SECURITY_REPORT.md` | This file (step 1 deliverable) |
| `MIGRATION_011_POSTGRESQL_14_COMPATIBILITY_REPORT.md` | Historical pre-existing report (not modified) |
| `backend/tests/test_database_config.py` | Database config tests (227 passed in prior run) |
| `C:\Users\Pc\Documents\SmartSpend-AI\full_backup_before_011.dump` | Full backup (custom format, 84,660 bytes, SHA-256: `d37007140629d3089beca7706fe3254f9010afd4b53177f95a9c9153e60498c2`) |

---

## Test Commands and Results

| Test Category | Command | Result |
|--------------|---------|--------|
| **pgcrypto install verification** | `CREATE EXTENSION IF NOT EXISTS pgcrypto;` | ✅ Installed v1.3 |
| **gen_random_bytes(48)** | `SELECT gen_random_bytes(48);` | ✅ Works |
| **Base64URL encoding** | `SELECT encode(gen_random_bytes(32), 'base64'), replace(replace(encode(gen_random_bytes(32), 'base64'), '+', '-'), '/', '_'), trim(trailing '=' from ...);` | ✅ Verified |
| **bcrypt-compatible hash** | `SELECT crypt('test', gen_salt('bf', 10));` | ✅ Works |
| **HMAC-SHA256** | `SELECT hmac('test_data', 'secret_key', 'sha256');` | ✅ Works |
| **Migration 011 preflight** | `SELECT version, checksum, applied_at FROM schema_migrations ORDER BY version;` (versions 001–010 only) | ✅ All 10 migrations intact |
| **Migration 011 NOT applied** | `SELECT version FROM schema_migrations WHERE version = '011';`, `(0 rows)` | ✅ Confirmed |
| **Full backup restore rehearsal** | `docker exec postgres-smartspend pg_restore -U smartspend_test -d restore_test_db /var/lib/postgresql/data/full_backup_before_011.dump` | ✅ Success: 215 TOC entries, 18 sequences, 22 tables with data, all constraints intact |
| **Unit test suite** | `python -m pytest tests/ -v --tb=short` (from `C:\Users\Pc\Documents\SmartSpend-AI\backend`) | ✅ 227 passed (previous run) |
| **Role attributes check** | `SELECT rolname, rolsuper, rolbypassrls, rolcanlogin FROM pg_roles WHERE rolname LIKE 'smartspend%';` | ✅ Only `smartspend_test` exists (superuser, bypass RLS) |

---

## PASS / FAIL / UNVERIFIED Summary

| Status | Count |
|--------|-------|
| ✅ PASS | 3 |
| ❌ FAIL | 5 |
| ⚠️ UNVERIFIED | 2 |

**PASS items:** #3 (search_path/PUBLIC revocation), #10 (PG 14 compatibility), backup restore rehearsal

**FAIL items:** #1 (SECURITY DEFINER ownership), #2 (dedicated auth role), #6 (user-level data isolation), #8 (explicit table columns/minimum grants), #9 (sequence privileges)

**UNVERIFIED items:** #4 (least-privilege roles — roles not yet installed), #7 (notification_outbox worker access — roles not yet installed)

---

## Remaining Blockers

1. **No `smartspend_auth` NOLOGIN role exists** — Required for dedicated SECURITY DEFINER function ownership, preventing function escalation beyond intended role boundaries. Without it, all 9 functions will be owned by `smartspend_test` (superuser), undermining the role-separation architecture.

2. **No app/rls/worker roles installed in database** — The migration SQL creates these roles but they must be created before any of the security mechanisms take effect. Current database only has `smartspend_test` (superuser with Bypass RLS).

3. **`notification_outbox` lacks RLS** — Without RLS enabled, all roles can read/write the full outbox bypassing user isolation. Migration 011 adds RLS + policies but this is blocked until roles exist.

4. **`savings_goals` has RLS enabled but NO policies** — App roles cannot access this table. Migration 011 documents the intent (admin/BYPASSRLS only) but requires role installation to confirm.

5. **Broad table privileges exceed least-privilege** — `GRANT SELECT, INSERT, UPDATE, DELETE ON 19 tables TO smartspend_app, smartspend_rls_test;` grants more than needed if RLS provides data isolation. Column-level or operation-specific grants would be more minimal.

---

## Migration 011 Safety Verdict

**SAFE TO EXECUTE** — Subject to the following conditions being met first:

| Condition | Action |
|-----------|--------|
| `smartspend_auth` NOLOGIN role created | Required before Migration 011 execution to own SECURITY DEFINER functions |
| All 3 roles (`smartspend_app`, `smartspend_rls_test`, `smartspend_worker`) created | Required as target grants and RLS policy targets |
| Full backup already exists | ✅ Verified at `full_backup_before_011.dump`, SHA-256 confirmed |
| Disposable DB restore rehearsal completed | ✅ Successful (215 TOC entries, all data intact) |
| Migration 011 SQL reviewed and no syntax errors found | ✅ All PG 14.25-compatible |

**Without executing the above preconditioning steps, Migration 011 must NOT be executed.** The original `smartspend_test` database must remain in its current state (pgcrypto installed, migrations 001–010 intact, no Migration 011 applied) until the user provides explicit approval to proceed.

---

## Exact Next Action

**Step 1 Complete.** The database security audit is finished with findings documented above.

**Step 2:** Before Migration 011 can be executed, the following preconditioning is required:

1. **Create the dedicated `smartspend_auth` NOLOGIN role:**
   ```sql
   CREATE ROLE smartspend_auth NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;
   ```
   This role should own the 9 SECURITY DEFINER functions to prevent privilege escalation via function ownership.

2. **Create the 3 application roles** (these are also created in Migration 011, but must exist first):
   ```sql
   CREATE ROLE smartspend_app WITH NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;
   CREATE ROLE smartspend_rls_test WITH NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;
   CREATE ROLE smartspend_worker WITH NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION LOGIN;
   ```

3. **Run Migration 011 up SQL** against `smartspend_test` to install:
   - 3 roles
   - Base64URL helpers (`encode_base64url`, `decode_base64url`)
   - 9 SECURITY DEFINER functions (with `smartspend_auth` as owner if step 1 is done, otherwise `smartspend_test`)
   - Table privileges and sequence grants
   - RLS policies on 18 tables

4. **Verify post-migration state:**
   - `schema_migrations` includes version `011` with correct checksum
   - All 3 roles exist with `NOSUPERUSER NOBYPASSRLS LOGIN` attributes
   - RLS enabled on target tables with correct policies
   - `encode_base64url(gen_random_bytes(48))` returns URL-safe Base64 (no `+`, `/`, `=`)
   - Authentication functions executable by `smartspend_app`/`smartspend_rls_test`

5. **If any step fails, revert using Migration 011 rollback SQL** and diagnose before retrying.

**Do not execute Migration 011 against the original database until all preconditioning steps are complete.** The original database should remain in its verified state (pgcrypto installed, migrations 001–010 intact, Migration 011 not applied) until the user provides explicit approval to proceed.

---

**Report generated:** 2026-12-14
**Next review date:** After preconditioning steps completed and Migration 011 executed
**Report owner:** PostgreSQL security engineer (this session)