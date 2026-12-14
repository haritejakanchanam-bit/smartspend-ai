-- Additive: alert deduplication tables for monitoring (Redis/PostgreSQL durable state).
-- Creates tables for alert cooldown tracking and alert state persistence.
-- Safe to apply to existing databases; uses IF NOT EXISTS.
BEGIN;

CREATE TABLE IF NOT EXISTS alert_cooldowns (
    fingerprint VARCHAR(64) PRIMARY KEY,
    state JSONB NOT NULL DEFAULT '{}',
    cooldown_expires TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS alert_states (
    fingerprint VARCHAR(64) PRIMARY KEY,
    state JSONB NOT NULL DEFAULT '{}',
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_alert_cooldowns_expires ON alert_cooldowns (cooldown_expires);
CREATE INDEX IF NOT EXISTS idx_alert_states_expires ON alert_states (expires_at);

COMMIT;