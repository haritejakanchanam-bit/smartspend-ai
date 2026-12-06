# Database migration notes

Production startup does not run `create_all()` or alter the schema. Apply SQL
migrations manually to a backed-up staging database first, then production.

For a brand-new, empty test database only, use
`backend.scripts.bootstrap_empty_database`. It prompts for the hosted URL
without echoing it, requires explicit confirmation, and refuses to proceed if
the target schema already contains tables. It creates the current SQLAlchemy
model schema without copying local records. Do not run migrations 001 through
006 on a database initialized by that helper; those files upgrade the legacy
schema and are not a fresh-database migration chain. Future schema changes
still require reviewed, numbered migrations; application startup never runs
`create_all()`.

Before applying a migration, inspect the current schema and migration history.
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
