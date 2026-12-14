# SmartSpend AI free-tier deployment guide

This guide prepares a **free public test deployment**, not a dependable
24/7 production service. Render Free web services sleep after 15 minutes
without requests and take time to wake. A Neon Free PostgreSQL compute also
scales to zero after five minutes. Free hosting has no uptime guarantee or
automatic database backups. Render Free Postgres expires after 30 days and
does not include backups, so do not use it for SmartSpend records. Do not invite
real users or store financial data until you have durable database backups,
completed staging checks, and an always-on service plan.

This setup deploys the FastAPI backend to Render and uses a **new, empty test
PostgreSQL database**, as requested. Your local financial data and current local
database stay private and are not copied. `render.yaml` deliberately does
**not** create a database; create a separate Neon project for this test launch.
Do not connect the production service to your local database.

## 1. Confirm the database before deploying

The local API health check has returned `healthy` with `database: connected`.
This confirms local connectivity only. The test database will start empty, so
you must create a new test account after deployment; it will not contain your
local accounts or records. Never use `localhost` in Render's `DATABASE_URL`.
No local financial data will be migrated as part of this deployment.

For a free test database, **Supabase Free** is the recommended PostgreSQL option. Its current plan
has a 500 MB database limit and scales compute to zero after inactivity; do not mistake
it for a 24/7 database or a backup plan. Use the **transaction pooler** TLS connection URL (port 6543).
Avoid Render Free Postgres for retained data: it expires after 30 days and has
no backups. Check current limits before creating an account: [Supabase plans](https://supabase.com/pricing), [Supabase connection pooling](https://supabase.com/docs/guides/database/connecting-to-postgres#connection-pooling), [Render free services](https://render.com/docs/free).

The repo contains incremental migrations `001` through `007` and a dry-run-first,
checksummed staging migration runner. The older numbered migrations assume existing `users`
and `expenses` tables and are for upgrading a legacy database.

After creating a new, empty Supabase project, the one-time bootstrap refuses to run
if it finds any existing table. From the repository root, run:

```powershell
.\.venv\Scripts\python.exe -m backend.scripts.bootstrap_empty_database --confirm-empty-database
```

It prompts for the hosted PostgreSQL URL without echoing it, requires TLS, and
asks you to type the database name before creating the current schema. It does
not copy local records. Do not run migrations `001` through `006` after this
bootstrap. For an existing-data migration, first make and verify a backup,
restore it to the hosted database, inspect migration history, and apply only
unapplied migrations in order on a staging copy. Never run the `*_down.sql`
files. Migration 006 copies compatible legacy goal rows while leaving the
original table intact. See `backend/migrations/README.md`.

## 2. Create the test database

1. In Supabase, create a new PostgreSQL project dedicated to SmartSpend testing.
   Select the Singapore region (ap-southeast-1) to match the Render API
   blueprint region and minimize latency.
2. In Supabase dashboard, go to **Settings → Database → Connection pooling**.
   Enable **Transaction pooler** (port 6543). Copy the pooler connection string.
   Format: `postgresql://postgres.<project_ref>:<password>@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres?sslmode=require`
   This is a secret: do not paste it into chat, GitHub, or Netlify.
3. Run the bootstrap command above in PowerShell. At the hidden prompt, enter
   the Supabase pooler connection string. Confirm the displayed database name
   before the script creates the schema. The script refuses non-empty databases.
4. Keep the Supabase pooler connection string available for the Render secret
   field. The bootstrap script does not save it to the repository or print it.

## 3. Deploy the API on Render

1. Push the reviewed deployment files to GitHub. In Render, choose **New → Blueprint**
   and connect the SmartSpend repository on the `main` branch.
2. Render reads `render.yaml` and creates only the `smartspend-api` web service.
   It asks for `DATABASE_URL` and `FRONTEND_ORIGINS`; enter them in Render's
   private environment-variable fields. The generated JWT key stays in Render.
3. Use the same Supabase pooler TLS connection URL that you used for the bootstrap.
   The backend requires TLS for production PostgreSQL connections and adds
   `sslmode=require` when it is missing. Keep the URL private; never put it in
   GitHub or Netlify.
4. Set `FRONTEND_ORIGINS` to the exact Netlify origin, for example
   `https://smartspend-ai-bz55.netlify.app` for the current site shown in your
   Netlify dashboard. If you use a custom domain, add that origin too,
   separated by a comma. Do not include paths or trailing slashes.
5. Keep `APP_ENV=production`. Render supplies `PORT`; the Dockerfile listens on
   it. The configured `/health` endpoint must return HTTP 200 before the service
   is healthy; it checks that PostgreSQL can answer `SELECT 1`.
6. The Blueprint uses Render's Free web-service plan. It sleeps after
   inactivity and has limited compute, so expect a cold start on the first
   request after sleep. It is suitable only for a test/hobby launch, not a
   24/7 financial service.
7. Do not enable trust for arbitrary forwarded headers. The API uses the
   direct ASGI peer address and per-account limits. Add trusted proxy handling
   only if Render documents a stable, verifiable proxy range for this service.

## Required environment variables

| Variable | Set on | Purpose |
| --- | --- | --- |
| `APP_ENV=production` | Render | Enables production validation. |
| `DATABASE_URL` | Render, secret | The bootstrapped Supabase pooler URL (port 6543) with TLS; never use `localhost`. Format: `postgresql://postgres.<ref>:<pwd>@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres?sslmode=require` |
| `FRONTEND_ORIGINS` | Render | Comma-separated exact HTTPS origins for the Netlify site and owned custom domain. |
| `JWT_SECRET_KEY` | Render, secret | Signing key; generate once and store as static secret (not `generateValue`). Never copy to Netlify. |
| `JWT_ACCESS_TOKEN_MINUTES=60` | Render | Access-token lifetime. |
| `AUTH_COOKIE_SAMESITE=lax` | Render | Same-site topology (`app.smartspend.ai` → `api.smartspend.ai`); Secure + HttpOnly + Lax. |
| `ALLOW_LEGACY_BEARER_AUTH=false` | Render | Keeps production API authentication cookie-only; enable only temporarily for a reviewed non-browser client migration. |
| `AUTH_RATE_LIMIT_PER_MINUTE=10` | Render | Per-IP signup and login attempt limit. |
| `AUTH_ACCOUNT_RATE_LIMIT_PER_MINUTE=5` | Render | Per-account login attempt limit; identity is hashed in Redis keys. |
| `AUTH_SIGNUP_ACCOUNT_RATE_LIMIT_PER_HOUR=5` | Render | Per-account registration attempt limit. |
| `AUTH_RECOVERY_RATE_LIMIT_PER_HOUR=5` | Render | Per-IP and per-identity password recovery and verification throttling. |
| `PRIVACY_RATE_LIMIT_PER_HOUR=10` | Render | Per-IP and per-account limits on sensitive privacy operations. |
| `REDIS_URL` | Render, secret | Upstash `rediss://` TLS URL for shared rate limiting; required in staging/production. |
| `DB_CONNECT_TIMEOUT_SECONDS=5` | Render | Bounds database connection wait time. |
| `DB_POOL_SIZE=2` | Render | SQLAlchemy pool size for Supabase free tier (60 connection limit). |
| `DB_MAX_OVERFLOW=3` | Render | SQLAlchemy max overflow connections. |
| `DB_POOL_TIMEOUT=10` | Render | Seconds to wait for pool connection. |
| `DB_POOL_RECYCLE=1800` | Render | Recycle connections every 30 min (below Supabase idle timeout). |
| `PORT` | Render provides | Port the Dockerized API listens on; do not set manually. |
| `VITE_API_BASE_URL` | Netlify, public | HTTPS API origin only (e.g., `https://api.smartspend.ai`), no path/trailing slash. |
| `FRONTEND_PUBLIC_URL` | Render | Exact HTTPS frontend origin used in recovery/verification links. |
| `EMAIL_PROVIDER=resend` | Render | Use Resend API for transactional email. |
| `EMAIL_API_KEY` | Render, secret | Resend API key. |
| `EMAIL_SENDER` | Render | Verified sender (e.g., `SmartSpend AI <no-reply@smartspend.ai>`). |
| `EMAIL_REPLY_TO` | Render, optional | Support reply-to address. |
| `OUTBOX_ENCRYPTION_KEY` | Render, secret | Fernet key protecting queued message payloads (generate once, store static). |
| `PRIVACY_CONTACT_EMAIL` | Render | Monitored contact for privacy-request alerts. |
| `RETENTION_AUTH_TOKENS_DAYS`, `RETENTION_DELIVERED_OUTBOX_DAYS` | Render | Optional approved periods; leave unset until approved. No automatic cleanup. |
| `MFA_ENCRYPTION_KEY` | Render, secret | Fernet key for encrypting MFA secrets (generate once, store static). |

Never set `DATABASE_URL`, `JWT_SECRET_KEY`, or any database credential in
Netlify, a `VITE_*` value, source code, or GitHub.

Browser authentication uses an HttpOnly session cookie and CSRF token. Configure
`FRONTEND_ORIGINS` with exact HTTPS origins, without a trailing slash or path.
Credentialed CORS is restricted to those origins. For staging, use sibling
custom hosts such as `app-staging.smartspend.ai` and
`api-staging.smartspend.ai`; they are cross-origin but same-site, so
`AUTH_COOKIE_SAMESITE=lax` is compatible with credentialed fetch. The stated
`app.smartspend.ai` / `api.smartspend.ai` layout is also same-site. Secure,
host-only `__Host-` cookies remain on the API host; JavaScript cannot read the
session cookie. Do not use Lax when testing on Netlify/Render default hostnames,
which are cross-site. Set `none` only for that temporary topology; browsers that
block third-party cookies may still prevent sign-in. Browser-test the actual
staging hosts before approval.

The separate staging Render blueprint is `render.staging.yaml`. It sets
`APP_ENV=staging`, enforcing HTTPS origins, secure cookies, PostgreSQL TLS,
and shared Redis rate limiting. Create a
separate staging database and use its connection string only in that service's
private `DATABASE_URL`. Before a migration, take a provider snapshot or
`pg_dump` backup of staging, verify the target host/database identity without
printing credentials, then apply the migration once. Restore that backup into a
separate empty staging database and verify the application and privacy flows
against the restored copy. Existing databases without a migration ledger are
intentionally blocked for history review and a separately reviewed baseline.
The empty
database bootstrap already creates all current model tables, including the
privacy tables, so do not also apply migration 007 to a bootstrapped database.

After the first deployment, copy the Render service URL, such as
`https://smartspend-api.onrender.com`. Verify it in a browser or terminal:

```text
https://YOUR-RENDER-SERVICE.onrender.com/
https://YOUR-RENDER-SERVICE.onrender.com/health
https://YOUR-RENDER-SERVICE.onrender.com/docs
```

The `/health` result must say the database is connected. `/docs` is useful for
manual API checks; do not enter real user credentials in a shared screenshot or
send secrets in chat.

## 4. Connect Netlify to the API

1. In Netlify open the SmartSpend site, then **Project configuration →
   Environment variables → Add a variable**.
2. Add `VITE_API_BASE_URL` with the Render API origin, for example
   `https://smartspend-api.onrender.com` (no trailing slash). Its scope must
   include **Builds** and the production deploy context.
3. Save it, then open **Deploys → Trigger deploy → Deploy project**. Use a clear
   cache deploy if the site still shows the old bundle. Netlify reads build
   variables during the build, and changes require a new build and deploy.
4. In Render, ensure `FRONTEND_ORIGINS` includes the live Netlify URL and any
   custom domain. Save the Render environment changes and redeploy the API if
   required.

`VITE_*` values are compiled into browser JavaScript and are public. Only put
the non-secret API base URL in Netlify. Never set `DATABASE_URL` or
`JWT_SECRET_KEY` in Netlify or in any `VITE_*` variable.

## 5. Verify the staging deployment before making it public

Before announcing the site, test the real deployed URLs over HTTPS:

- `GET /health` is 200 and reports a connected database.
- Create accounts for two test users; register, sign in, sign out, and sign in
  again. Confirm each account can access only its own records.
- Add, edit, list, and delete expense and income entries. Check category totals,
  analytics, budgets, savings goals, and tax records against the same database.
- Confirm the browser's Network panel calls the Render URL and has no CORS or
  mixed-content errors. Test the Netlify production URL on desktop and mobile.
- If OCR is enabled, upload a small test receipt and confirm extracted details
  are reviewed before saving.
- Verify database backups and restore instructions before allowing real users.
- The site currently has Netlify team protection enabled. Keep it private
  during staging. Only remove that protection after the hosted API reports a
  connected database and the account-isolation and feature checks above pass.
  The Netlify URL `https://smartspend-ai-bz55.netlify.app` is currently private;
  a screenshot of the sign-in page alone does not verify API connectivity.

The public deployment is not complete until these live checks pass. This guide
does not run migrations or transfer data automatically.

## Recovery mail, privacy operations, and retention

Migration 008 must be backed up, rehearsed, and applied to a separate staging
database before the new columns/tables are used. It does not silently mark
existing accounts verified or block legacy login. Password reset uses a
30-minute one-time token; verification uses a 24-hour token. Tokens are hashed
in PostgreSQL and placed in URL fragments. Without `OUTBOX_ENCRYPTION_KEY` and
an HTTPS `FRONTEND_PUBLIC_URL`, the application does not issue a usable email
token. With the key configured, payloads are encrypted in the outbox but wait
until a provider is configured and the worker is run.

Generate an outbox key privately and paste it directly into Render's private
secret UI. Do not put it in chat, GitHub, Netlify, or a `VITE_*` variable:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Configure SMTP with the provider's verified sender and TLS submission endpoint.
The bounded worker is not scheduled by these files. Configure and monitor an
approved staging scheduler before expecting delivery. Delivery is not claimed
until a real test email arrives and the outbox row reports `delivered`.

No operator role is pre-created. After migration, assign one only to a verified
staging account with the staging-only command:

```powershell
$env:APP_ENV = "staging"
python -m backend.scripts.bootstrap_privacy_admin --target staging --email OPERATOR_EMAIL
```

The command requires the existing account to be email-verified and asks for a
typed database name and explicit role confirmation. Do not point it at a
production database.

Retention cleanup is dry-run by default and only considers expired auth tokens
and old delivered outbox entries. The retention periods have no defaults; do
not configure or execute cleanup until the service owner and counsel approve
the periods and staging backup/restore is proven. No automatic cleanup schedule
is included.
