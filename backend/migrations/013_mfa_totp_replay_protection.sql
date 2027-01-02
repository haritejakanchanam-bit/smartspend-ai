-- ============================================================
-- Migration 013: MFA TOTP Replay Protection
-- PostgreSQL 14 Compatible
-- ============================================================
-- Records the last accepted TOTP counter per user so a captured
-- code cannot be replayed within (or across) its validity window.
-- Additive and idempotent; does not modify earlier migrations.

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS mfa_last_totp_step BIGINT;
