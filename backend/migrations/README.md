# Database migration notes

Production startup does not run `create_all()` or alter the schema. Apply SQL
migrations manually to a backed-up staging database first, then production.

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

The local database could not be inspected from the current environment because
PostgreSQL at `localhost:5432` was unavailable. Confirm the real schema and
backup before applying any migration.
