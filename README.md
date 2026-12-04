# SmartSpend AI

SmartSpend AI is a React/Vite finance app backed by a FastAPI API and PostgreSQL.
The existing navy-and-white interface is retained. Transactions, categories,
tax records, budgets, and the savings goal are saved against the signed-in account.

## Run locally on Windows

1. Start PostgreSQL and create the `smartspend` database.
2. Copy `backend/.env.example` to the repository root as `.env`. Set a real
   `DATABASE_URL` and a random `JWT_SECRET_KEY` of at least 32 characters.
3. Apply the existing database migrations only after confirming which numbered
   migrations have already run and backing up the database. See
   `backend/migrations/README.md`.
4. In one PowerShell terminal, install the backend requirements and run the API:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   npm run dev:backend
   ```

5. In a second terminal, install and run the frontend:

   ```powershell
   npm install --prefix frontend
   npm run dev
   ```

The frontend runs at `http://localhost:5173`; the API runs at
`http://127.0.0.1:18000`. Its `/health` response checks the real database
connection. A running `/` response alone does not prove that PostgreSQL is ready.

## Netlify frontend

`netlify.toml` configures the repository's `frontend` folder, `npm run build`,
and the `dist` publish folder. In Netlify, set the non-secret environment
variable `VITE_API_BASE_URL` to the deployed API's HTTPS URL. Never place
`DATABASE_URL` or `JWT_SECRET_KEY` in a `VITE_*` variable.

The backend is container-ready with `backend/Dockerfile`. Configure these values
in the backend host's secret/environment settings:

- `APP_ENV=production`
- `DATABASE_URL` for PostgreSQL with `sslmode=require` or stronger
- `JWT_SECRET_KEY` with at least 32 random characters
- `FRONTEND_ORIGINS` with the exact Netlify/custom-domain HTTPS origin(s)
- `JWT_ACCESS_TOKEN_MINUTES` and `AUTH_RATE_LIMIT_PER_MINUTE` as desired

Back up and test database migrations on staging before production. The API does
not run schema migrations at startup. Do not commit, push, merge, or deploy this
work until the local changes, database compatibility, and staging flow have
been approved and verified.

## Current limitations to resolve before public launch

- The PostgreSQL service in the current local environment was unavailable during
  the latest read-only schema check. Production migration compatibility still
  needs verification against the real database.
- The authentication rate limit is held in process memory. Apply a shared
  gateway/WAF rate limit at the hosting edge before scaling to multiple backend
  workers or instances.
- The tax estimator is scoped to the tax year and cases documented in its
  source; it is an estimate, not a filing service.
- Receipt OCR requires the Tesseract executable; the backend container includes
  it, while other deployment environments must install it separately.
