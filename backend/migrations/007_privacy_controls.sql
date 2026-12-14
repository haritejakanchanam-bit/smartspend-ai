-- Additive privacy control tables. Existing user and financial rows are untouched.
-- Back up the target and check the migration ledger before applying this file.
BEGIN;

CREATE TABLE consent_events (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose VARCHAR(40) NOT NULL CHECK (purpose IN ('service_notice', 'optional_analytics')),
    action VARCHAR(32) NOT NULL CHECK (action IN ('notice_acknowledged', 'granted', 'withdrawn')),
    consent_version VARCHAR(40) NOT NULL,
    notice_version VARCHAR(40) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX consent_events_user_purpose_time_idx
    ON consent_events(user_id, purpose, created_at DESC);

CREATE TABLE privacy_requests (
    id VARCHAR(36) PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    request_type VARCHAR(24) NOT NULL CHECK (request_type IN ('correction', 'grievance', 'erasure')),
    status VARCHAR(24) NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'in_progress', 'completed', 'closed')),
    message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMPTZ
);
CREATE INDEX privacy_requests_user_created_idx
    ON privacy_requests(user_id, created_at DESC);

COMMIT;
