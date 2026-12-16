-- ============================================================
-- Migration 012: Delete Privileges for Application Roles
-- PostgreSQL 14 Compatible
-- ============================================================
-- Grants DELETE on user-owned tables to smartspend_app and smartspend_rls_test,
-- while explicitly restricting DELETE on users and security_audit_logs
-- (account deletion and audit log cleanup use controlled functions, not direct DELETE).
--
-- This migration is intentionally additive — it does not modify migration 011.
-- Usage: python -m scripts.migrate --execute --target staging --yes

GRANT DELETE ON categories, expenses, income_transactions, budgets,
    user_savings_goals, tax_profiles, tax_income_records,
    tax_deductions, tax_payments, gst_invoices,
    consent_events, privacy_requests, privacy_request_history,
    one_time_tokens, mfa_recovery_codes
TO smartspend_app, smartspend_rls_test;

REVOKE DELETE ON users FROM smartspend_app, smartspend_rls_test;
REVOKE DELETE ON security_audit_logs FROM smartspend_app, smartspend_rls_test;
