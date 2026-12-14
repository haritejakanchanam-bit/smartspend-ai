# Database migration notes

## Current privacy operations migration

Migration 008 adds explicit email-verification and operator-role flags, privacy
request history, hashed one-time auth tokens, and an encrypted email outbox. It
maps legacy request states to supported states. Existing accounts remain
usable and are not silently marked verified. Migration 008 has not been run.

`python -m backend.scripts.inspect_schema inspect` and `dry-run` are read-only.
They report tables, columns, checks, foreign keys, indexes, ledger/checksums,
model drift, and migration plans without printing the database URL.
`validate-baseline` does not write. `adopt-baseline` is staging-only, requires
external migration evidence and explicit attestation of all contiguous versions
through the selected version, then records an operator-claimed baseline without
executing migration SQL.

Application startup does not run `create_all()` or alter the schema. The
`backend.scripts.migrate` command inspects a migration ledger and checksums;
it defaults to dry-run. Writes require `APP_ENV=staging`,
`SMARTSPEND_MIGRATION_TARGET=staging`, `--execute --target staging`, and a
typed target database name. Never point it at production.

For a brand-new, empty test database only, use
`backend.scripts.bootstrap_empty_database`. It prompts for the hosted URL
without echoing it, requires explicit confirmation, and refuses to proceed if
the target schema already contains tables. It creates the current SQLAlchemy
model schema without copying local records. Do not run migrations 001 through
006 on a database initialized by that helper; those files upgrade the legacy
schema and are not a fresh-database migration chain. Future schema changes
still require reviewed, numbered migrations; application startup never runs
`create_all()`. The bootstrap records a baseline entry covering the included
migration history.

`007_privacy_controls.sql` is additive and transactional. It creates consent-
event and privacy-request tables without changing user or financial rows.
Apply it to a dedicated staging database only after a backup, then verify
registration, exports, requests, and account erasure. Test a restore into a
separate empty staging database before treating backups as usable. It is also
included in the empty-database bootstrap model set, so do not run it after that
bootstrap. The migration runner verifies SHA-256 checksums for migrations it
has recorded. Existing databases without a ledger are deliberately blocked;
inspect their schema and external migration history, back up staging, and use
a separately reviewed baseline/adoption procedure before the runner can manage
them. The runner does not infer history from table names alone.

Before applying a migration, inspect the current schema and any external
migration history.
The numbered files assume the original `users` and `expenses` tables exist, and
that earlier numbered migrations have not already been applied. Do not rerun an
`*_up.sql` file. `001_category_income_down.sql` and
`002_simple_category_names_down.sql` remove schema or data and must not be used
for routine deployment.

`006_user_budgets_and_savings_goals.sql` is additive. It adds missing profile
columns and per-user budget/goal tables. If the legacy `savings_goals` table has
the expected columns, it copies each user's latest goal into
`user_savings_goals` and leaves the legacy table and its rows intact.

The local PostgreSQL API health check has now returned `healthy` with
`database: connected`. That confirms the local connection only. A prior review
reported migration 006 applied locally, but the current migration history,
schema and records have not been rechecked in this session. This does not
establish the schema or migration state of any production database. Inspect and
back up each target database independently before applying migrations there.
