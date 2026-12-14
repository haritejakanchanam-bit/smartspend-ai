-- Add privacy workflow history, email outbox, one-time auth tokens and roles.
-- This migration is additive except for constraint replacement and status normalization.
BEGIN;

ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_privacy_admin BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE privacy_requests DROP CONSTRAINT IF EXISTS privacy_requests_request_type_check;
ALTER TABLE privacy_requests DROP CONSTRAINT IF EXISTS privacy_requests_type_check;
ALTER TABLE privacy_requests DROP CONSTRAINT IF EXISTS privacy_requests_status_check;
ALTER TABLE privacy_requests ALTER COLUMN status TYPE VARCHAR(40);
UPDATE privacy_requests SET status = CASE status
    WHEN 'open' THEN 'submitted'
    WHEN 'in_progress' THEN 'under_review'
    WHEN 'closed' THEN 'cancelled'
    ELSE status END;
ALTER TABLE privacy_requests ADD CONSTRAINT privacy_requests_type_check
    CHECK (request_type IN ('access', 'correction', 'erasure', 'consent_withdrawal', 'grievance', 'other'));
ALTER TABLE privacy_requests ADD CONSTRAINT privacy_requests_status_check
    CHECK (status IN ('submitted', 'acknowledged', 'under_review', 'additional_information_required', 'approved', 'rejected', 'completed', 'cancelled'));

CREATE TABLE privacy_request_history (
    id SERIAL PRIMARY KEY,
    request_id VARCHAR(36) NOT NULL REFERENCES privacy_requests(id) ON DELETE CASCADE,
    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    actor_type VARCHAR(16) NOT NULL CONSTRAINT privacy_request_history_actor_check CHECK (actor_type IN ('user', 'staff', 'system')),
    old_status VARCHAR(40),
    new_status VARCHAR(40) NOT NULL,
    public_message TEXT,
    staff_note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX privacy_request_history_request_time_idx ON privacy_request_history(request_id, created_at);

CREATE TABLE one_time_tokens (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose VARCHAR(32) NOT NULL CONSTRAINT one_time_tokens_purpose_check CHECK (purpose IN ('password_reset', 'email_verification')),
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    consumed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX one_time_tokens_user_purpose_expiry_idx ON one_time_tokens(user_id, purpose, expires_at);

CREATE TABLE notification_outbox (
    id SERIAL PRIMARY KEY,
    event_type VARCHAR(48) NOT NULL,
    recipient VARCHAR(254) NOT NULL,
    encrypted_payload TEXT,
    idempotency_key VARCHAR(180) NOT NULL UNIQUE,
    status VARCHAR(32) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'sending', 'delivered', 'failed', 'blocked_configuration')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    locked_at TIMESTAMPTZ,
    delivered_at TIMESTAMPTZ,
    last_error_code VARCHAR(80),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX notification_outbox_status_due_idx ON notification_outbox(status, next_attempt_at);

COMMIT;
