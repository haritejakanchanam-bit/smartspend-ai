# Data retention and deletion policy (provisional)

## Operational retention controls

Migration 008 adds hashed, expiring password-reset/email-verification tokens and an encrypted notification outbox. Tokens have 30-minute password-reset and 24-hour email-verification lifetimes. Privacy-request history remains an audit trail. Account erasure anonymizes linked request text. Finance, tax, consent and privacy-request records are excluded from automated cleanup.

`backend.scripts.retention` is staging-only and dry-run by default. It can remove only expired one-time-token rows and delivered outbox rows older than explicitly configured `RETENTION_AUTH_TOKENS_DAYS` and `RETENTION_DELIVERED_OUTBOX_DAYS`. These variables have no defaults; unset means skip. Each run is bounded and execution requires a typed staging database confirmation. Do not set periods until the operator and counsel approve them. No scheduler is configured.

Outbox payloads are encrypted with `OUTBOX_ENCRYPTION_KEY`; reset and verification tokens are stored only as hashes in `one_time_tokens`. Recipient addresses and event metadata remain visible to database operators. Choose approved retention for pending/failed outbox rows and handle provider logs separately. Key loss makes queued content unreadable; key rotation requires a planned re-encryption procedure.

No arbitrary fixed statutory period is assigned here. The operator and counsel must approve purposes, statutory exceptions, exact periods, and provider propagation before launch. Until then this document is a decision register, not a completed retention schedule.

| Category | Purpose | Current deletion behavior | Required decision / control |
|---|---|---|---|
| Account/profile and finance/tax tables | Deliver requested features | Account API deletes related application rows | Decide legal/tax record exceptions and verify transaction rollback/dependencies; no migration to production yet |
| Consent events | Evidence of notice/choice | Account deletion removes user's consent events | Decide evidence retention and lawful basis; current behavior does not preserve consent history after erasure |
| Privacy requests | Handle rights/grievance | Deletion anonymizes request text/user link and marks status | Define minimum receipt retention and who monitors requests |
| Receipt uploads/OCR | Extract receipt fields | Code does not intentionally write uploaded images to disk/database | Verify multipart buffers, proxy/temp files and runtime cleanup; set size/time limits |
| API/provider logs and IP data | Security/operations | Provider-controlled; no app retention schedule | Inspect Netlify/Render/Neon retention, minimize fields, configure expiry and avoid financial payloads |
| Backups | Disaster recovery | Provider-controlled | Document expiry, restore restrictions and deletion propagation; test restore and eventual purge |
| Browser session/CSRF cookies and cache | Session lifetime (JWT default is 60 minutes) | HttpOnly session cookie; short-lived session-bound CSRF token held in frontend memory; API responses marked no-store | Logout clears cookies and revokes tokens; verify browser cache/service-worker behavior and cross-site cookie support |
| Analytics/AI provider records | Not active in current code | No external analytics/AI integration found | Reassess before enabling; document data minimization, contracts and retention |

No production cleanup job or automated provider deletion workflow is configured. Do not run destructive cleanup until approved schedules, exceptions, backup, and recovery process exist.
