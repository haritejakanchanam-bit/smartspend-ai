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

For a free test database, Neon Free is one PostgreSQL option. Its current plan
has usage limits and scales compute to zero after inactivity; do not mistake
it for a 24/7 database or a backup plan. Use its TLS connection URL in Render.
Avoid Render Free Postgres for retained data: it expires after 30 days and has
no backups. Check current limits before creating an account: [Neon plans](https://neon.com/docs/introduction/plans), [Neon scale to zero](https://neon.com/docs/introduction/scale-to-zero), [Render free services](https://render.com/docs/free).

The repo contains incremental migrations `001` through `006`, but no automatic
migration-history runner. Those numbered migrations assume existing `users`
and `expenses` tables and are for upgrading a legacy database.

After creating a new, empty Neon project, the one-time bootstrap refuses to run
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

1. In Neon, create a new PostgreSQL project dedicated to SmartSpend testing.
   The test project created for this setup uses Singapore; the Render API
   blueprint is configured for the same region to reduce database latency.
2. Copy its pooled or direct TLS connection string into the bootstrap prompt
   below. This is a secret: do not paste it into chat, GitHub, or Netlify.
3. Run the bootstrap command above in PowerShell. At the hidden prompt, enter
   the Neon connection string. Confirm the displayed database name before the
   script creates the schema. The script refuses non-empty databases.
4. Keep the Neon connection string available for the Render secret field. The
   bootstrap script does not save it to the repository or print it.

## 3. Deploy the API on Render

1. Push the reviewed deployment files to GitHub. In Render, choose **New → Blueprint**
   and connect the SmartSpend repository on the `main` branch.
2. Render reads `render.yaml` and creates only the `smartspend-api` web service.
   It asks for `DATABASE_URL` and `FRONTEND_ORIGINS`; enter them in Render's
   private environment-variable fields. The generated JWT key stays in Render.
3. Use the same Neon TLS connection URL that you used for the bootstrap. The
   backend requires TLS for production PostgreSQL connections and adds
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
7. Keep `FORWARDED_ALLOW_IPS=*` for this Render web service. Render routes
   public requests through its edge/load balancer, and Uvicorn needs the
   forwarded client address for per-IP authentication limits. Reassess this
   trust setting if you move the API to another host or change its network
   exposure.

## Required environment variables

| Variable | Set on | Purpose |
| --- | --- | --- |
| `APP_ENV=production` | Render | Enables production validation. |
| `DATABASE_URL` | Render, secret | The bootstrapped Neon test database URL with TLS; never use `localhost`. |
| `FRONTEND_ORIGINS` | Render | Comma-separated exact HTTPS origins for the Netlify site and owned custom domain. |
| `JWT_SECRET_KEY` | Render, secret | Signing key; the Blueprint generates one. Never copy it to Netlify. |
| `JWT_ACCESS_TOKEN_MINUTES=60` | Render | Access-token lifetime. |
| `AUTH_RATE_LIMIT_PER_MINUTE=10` | Render | Per-IP signup and login attempt limit. |
| `DB_CONNECT_TIMEOUT_SECONDS=5` | Render | Bounds database connection wait time. |
| `FORWARDED_ALLOW_IPS=*` | Render only | Lets Uvicorn use the client IP forwarded by Render's proxy. Keep the API behind Render's ingress. |
| `PORT` | Render provides | Port the Dockerized API listens on; do not set manually. |
| `VITE_API_BASE_URL` | Netlify, public | HTTPS API origin only (for example `https://api.example.com`), no path or trailing slash. It is compiled into public frontend code. |

Never set `DATABASE_URL`, `JWT_SECRET_KEY`, or any database credential in
Netlify, a `VITE_*` value, source code, or GitHub.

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
