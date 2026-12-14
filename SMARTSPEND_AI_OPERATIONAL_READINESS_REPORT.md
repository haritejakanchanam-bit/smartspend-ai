# SmartSpend AI operational readiness report

Assessment date: 2026-12-06  
Scope: local repository changes and isolated local tests only. No staging or production service, database, SMTP provider, backup, DNS record, or public deployment was contacted or changed.

## Executive status

The local implementation now includes privacy-request lifecycle APIs and operator UI, account recovery and email-verification flows, an encrypted transactional email outbox, a staging-only privacy-operator bootstrap, dry-run-first retention for explicitly configured disposable rows, and a read-only schema/migration inspection tool. The backend test suite, frontend lint/build, Python compilation, and Git whitespace check passed in this checkout.

This is **not a staging approval or production launch signoff**. External infrastructure and operational evidence are missing. Keep staging protected until the checks below have been completed by an authorized operator.

## Privacy request management

**IMPLEMENTED AND VERIFIED** — Users can create, list, and cancel eligible privacy requests; each receives a UUID reference and append-only status history. The supported request types and statuses are enforced by Pydantic and PostgreSQL constraints. A privacy-operator UI is present in the Privacy Centre. The operator APIs require an explicit `is_privacy_admin` role, record actor/status/public message/private note history, and validate transitions. Tests cover ordinary-user denial and audited operator transitions.

**IMPLEMENTED BUT NOT EXTERNALLY VERIFIED** — The staging bootstrap only grants the role to an existing verified account after typed staging-database confirmation and a second explicit role confirmation. No default operator exists and the bootstrap was not run.

## Notifications and account recovery

**IMPLEMENTED AND VERIFIED** — Password-reset tokens are cryptographically random, stored as SHA-256 hashes, expire after 30 minutes, are single-use, and increment the user's token version to revoke prior sessions. The reset-request response is neutral for known and unknown emails. Password reset and verification links put their token in the URL fragment. Tests cover neutral responses, expiry, single use, revocation, encrypted payload handling, and retry error redaction.

**IMPLEMENTED BUT NOT EXTERNALLY VERIFIED** — Email verification uses a 24-hour single-use token, and verification is explicit. Existing accounts are not silently marked verified. Email-change functionality is not implemented; changing a user's address must remain an operator/support procedure until a separately reviewed re-verification flow exists.

**BLOCKED BY EXTERNAL CONFIGURATION** — Actual email sending requires a private `OUTBOX_ENCRYPTION_KEY`, HTTPS `FRONTEND_PUBLIC_URL`, `EMAIL_PROVIDER=smtp`, verified `EMAIL_SENDER`, `SMTP_HOST`/`SMTP_PORT`, and provider credentials. `PRIVACY_CONTACT_EMAIL` must be an address the owner controls and monitors. No values were invented or entered. No SMTP delivery was attempted. The worker is bounded and retryable but no scheduler/monitor is configured. SMTP delivery is at-least-once: a worker crash after the provider accepts a message but before the database records success can cause a duplicate; SMTP has no universal exactly-once guarantee. Current outbox idempotency prevents duplicate event creation for stable keys but is not provider-level deduplication.

Notification payloads are encrypted at rest in the outbox when the Fernet key is configured; recipient and event metadata remain visible to database administrators. Without the key, recovery tokens are not issued. A privacy request is still retained in the application database, but its notification is not queued when no encryption key/contact configuration exists. Configure and test the key/provider before telling users email notifications are operational.

## MFA assessment

**NOT IMPLEMENTED** — MFA is intentionally not bolted onto the existing login flow. A complete TOTP implementation needs encrypted secret storage, enrollment confirmation, challenge enforcement, recovery-code hashing/single use, session and reset interactions, and account recovery procedures. Implement only as a separate, fully tested feature; do not claim MFA protection in staging or production.

## Retention, deletion, backup and restoration

**PARTIALLY IMPLEMENTED** — `backend.scripts.retention` is staging-only, dry-run by default, bounded, idempotent for selected rows, and requires typed database confirmation to execute. It only considers expired one-time-token rows and old delivered outbox records, and only when explicit positive retention periods are set. It excludes finance, tax, account, consent and privacy-request records. No cleanup period is assigned by default and no scheduler exists.

The broader categories in `DATA_RETENTION_POLICY.md` still require owner/legal decisions: financial and tax records, consent evidence, request history, temporary OCR buffers, provider logs, AI/analytics data if later enabled, and provider-managed backups. The current account deletion endpoint removes application records and anonymizes request receipts; this does not prove deletion from provider backups, logs, replicas or snapshots. No statutory retention exception or provider deletion propagation has been verified.

**REQUIRES HUMAN APPROVAL** — Before any staging deletion job is scheduled, approve purposes, periods, exceptions, backup state and recovery procedure. Never execute this tool against production.

**BLOCKED BY EXTERNAL CONFIGURATION** — No staging PostgreSQL provider, backup policy, encryption/access-control setting, RPO/RTO, snapshot, or backup credentials were supplied. No backup or restore test was run. Configure provider-managed automated backups and retention in the staging database dashboard; restrict restore access; take a staging snapshot before migration; restore it into a separate disposable staging database; run migrations and application smoke tests on the restored copy. Record the measured recovery point and elapsed restore time. Do not treat application account deletion as backup deletion.

## Migration inspection and baseline reconciliation

**IMPLEMENTED BUT NOT EXTERNALLY VERIFIED** — `backend.scripts.inspect_schema` has read-only `inspect`, `dry-run`, and `validate-baseline` paths, plus explicitly confirmed staging-only `adopt-baseline`. It reports actual tables, column names/types/nullability, primary keys, foreign keys, unique constraints, check expressions, index names, migration ledger rows, repository migration checksums, and a migration plan. It checks table/column and modeled constraint/index drift. Expression-index reflection may be limited by the selected SQLAlchemy dialect, so inspect those definitions directly during PostgreSQL staging review.

Baseline adoption requires a contiguous, explicitly attested migration version list and typed staging database confirmation; it does not infer that versions such as 001, 005, or 007 ran from table presence. It refuses an existing ledger or detected model drift and records a baseline marker without running migration SQL. The tool was tested read-only against isolated SQLite metadata; it was not run against an actual staging PostgreSQL database. No baseline was adopted and no migration was executed.

## Dependency and secret review

**PARTIALLY IMPLEMENTED** — `npm audit --offline --prefix frontend --audit-level=high` returned `found 0 vulnerabilities` using the local npm advisory cache. This is not a fresh online advisory audit. `pip-audit` and `gitleaks` are not installed, and no network-backed Python advisory scan or dedicated secret scanner was completed. No package versions were mass-updated.

The repository's Python requirements include direct runtime dependencies; `frontend/package-lock.json` exists. Run a current `npm audit` and `pip-audit`/OSV scan from a network-enabled trusted environment before staging release. Review high/critical advisories and lockfile-resolved transitive versions before updating.

No dedicated secret scanner was available. A full machine-verified secrets audit is therefore outstanding. Keep `.env` files out of Git, rotate any credential ever committed or pasted into chat, and use only hosting-provider secret fields. Never include database/JWT/SMTP/outbox keys in `VITE_*` variables.

## Browser and functional validation

**IMPLEMENTED AND VERIFIED** — Backend API/unit/integration suite: **67 tests passed** in the current local run. Coverage includes cookies, CSRF, Origin/CORS rules, rate limiting, account isolation, privacy APIs, operator authorization, recovery, outbox behavior, migration safety, and tax calculations.

**IMPLEMENTED AND VERIFIED** — Frontend `npm run lint` passed; `npm run build` passed. Python `compileall` passed. `git diff --check` passed (Git emitted only line-ending conversion warnings).

**NOT IMPLEMENTED** — Playwright/browser end-to-end tests are not in the project and the Playwright package is not installed. No real browser flow was run for signup/login, cookie attributes, refresh, CSRF rejection, account isolation, dashboard, financial mutations, exports, Privacy Centre, or mobile layout. API tests are not browser tests. Add E2E automation and run it against isolated staging hosts before release.

## Staging configuration

**IMPLEMENTED BUT NOT EXTERNALLY VERIFIED** — `render.staging.yaml` defines a separately named staging API service and separate private variables. Configure Netlify staging build variable `VITE_API_BASE_URL=https://api-staging.smartspend.ai`; configure Render `FRONTEND_ORIGINS=https://app-staging.smartspend.ai`, `FRONTEND_PUBLIC_URL=https://app-staging.smartspend.ai`, and a dedicated staging `DATABASE_URL`, `REDIS_URL`, and JWT/outbox secrets. The current blueprint uses `AUTH_COOKIE_SAMESITE=lax`, appropriate only after verifying these sibling HTTPS hosts are same-site and the actual login/CSRF flow works. Do not use wildcard credentialed CORS.

No Render/Netlify account operation, service creation, DNS change, migration, deployment, or public access change was performed. Staging and production identifiers/secrets/databases must be compared inside the provider dashboards by an authorized operator. The actual staging database must be backed up before applying migration 008 and its migration history reconciled first.

## Human operational responsibilities

- Assign a real, monitored privacy contact and verify delivery to it.
- Name and authorize a privacy operator; review privacy-request queue and deadlines.
- Maintain SMTP/outbox key, rotate it through a documented re-encryption procedure, monitor failures, and handle retries.
- Approve recovery escalation and verify email sender/domain authentication.
- Approve retention schedules and legal holds; review dry-run output before each deletion.
- Configure database/Redis provider access, TLS, backups, monitoring, alerts, and restore drills.
- Review third-party processor terms, incident obligations, data-subject request timelines, privacy notice and financial/tax disclaimers with qualified counsel. This report is not legal certification.
- Approve staging deployment only after browser E2E, migration rehearsal, backup restoration, and two-account isolation checks pass.

## Modified files in this task worktree

All existing edits are uncommitted and preserved. This report adds no deployment or database operation. Current changed/untracked implementation and documentation files:

```text
DEPLOYMENT.md
DATA_INVENTORY.md
DATA_RETENTION_POLICY.md
DPDP_COMPLIANCE_STATUS.md
INCIDENT_RESPONSE_PLAN.md
PRIVACY_POLICY.md
SECURITY_POLICY.md
SMARTSPEND_AI_OPERATIONAL_READINESS_REPORT.md
backend/.env.example
backend/app/account_recovery.py
backend/app/auth.py
backend/app/database.py
backend/app/main.py
backend/app/models/privacy.py
backend/app/models/schema_migration.py
backend/app/models/user.py
backend/app/notifications.py
backend/app/privacy_api.py
backend/app/rate_limiting.py
backend/migrations/007_privacy_controls.sql
backend/migrations/008_privacy_operations.sql
backend/migrations/README.md
backend/requirements.txt
backend/scripts/bootstrap_empty_database.py
backend/scripts/bootstrap_privacy_admin.py
backend/scripts/inspect_schema.py
backend/scripts/migrate.py
backend/scripts/process_outbox.py
backend/scripts/retention.py
backend/tests/test_account_recovery.py
backend/tests/test_cookie_auth.py
backend/tests/test_financial_api_integration.py
backend/tests/test_migration_runner.py
backend/tests/test_migration_validation.py
backend/tests/test_origin_configuration.py
backend/tests/test_privacy_api.py
backend/tests/test_privacy_operations_migration.py
backend/tests/test_rate_limiting.py
backend/tests/test_schema_inspection.py
frontend/public/_headers
frontend/public/privacy.html
frontend/public/terms.html
frontend/src/App.css
frontend/src/App.jsx
frontend/src/PrivacyCentre.jsx
frontend/src/TaxPage.jsx
frontend/src/api.js
render.staging.yaml
render.yaml
```

## Release gates

1. Create isolated staging PostgreSQL and Redis/Valkey; privately verify the target identity.
2. Take and verify a staging backup; inspect existing schema/ledger/checksums and reconcile history with a human operator.
3. Review and apply migration 008 only to staging after backup and explicit approval; then verify schema and current application flows.
4. Configure exact HTTPS origins, cookies, CSRF, CSP and private service secrets; perform actual browser E2E on staging.
5. Configure/test email provider, privacy contact, outbox worker scheduling and failure alerts; prove a test message arrives.
6. Run a restore drill and document measured recovery point/time; configure approved provider backup retention.
7. Complete fresh dependency and secret scans, resolve critical/high findings, and review legal/privacy operations.
8. Keep production and public launch gated until all checks pass and a human owner approves release.
