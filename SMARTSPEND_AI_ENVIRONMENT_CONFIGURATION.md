# SmartSpend AI — Environment Configuration Reference

**Version:** 1.0  
**Last Updated:** 2026-12-08  
**Scope:** Complete environment variable reference for all deployment targets

---

## Configuration Philosophy

- **No secrets in code** — All secrets via hosting provider secret stores
- **Environment parity** — Staging mirrors production configuration (separate values)
- **Explicit over implicit** — No defaults for security-critical settings in production
- **Fail-closed** — Missing required config = application refuses to start

---

## Backend Environment Variables (Render)

### Required for All Environments
| Variable | Description | Dev Default | Staging | Production | Notes |
|---|---|---|---|---|---|
| `APP_ENV` | Application environment | `development` | `staging` | `production` | Must be one of: development, test, staging, production |
| `DATABASE_URL` | PostgreSQL connection string | `postgresql+psycopg2://postgres:pass@localhost:5432/smartspend` | **REQUIRED** (TLS) | **REQUIRED** (TLS, `sslmode=verify-full`) | See format below |
| `JWT_SECRET_KEY` | JWT signing secret (≥32 chars) | `dev-secret-change-in-production` | **REQUIRED** (auto-gen) | **REQUIRED** (auto-gen) | Never use dev value in staging/prod |
| `FRONTEND_ORIGINS` | Comma-separated exact origins | `http://localhost:5173,http://127.0.0.1:5173` | **REQUIRED** | **REQUIRED** | No wildcards, no trailing slashes, canonical lowercase |
| `REDIS_URL` | Redis/Valkey connection string | `redis://localhost:6379/0` | **REQUIRED** (TLS) | **REQUIRED** (TLS) | `rediss://` for TLS |

### Security Settings
| Variable | Description | Dev Default | Staging | Production | Notes |
|---|---|---|---|---|---|
| `AUTH_COOKIE_SAMESITE` | Cookie SameSite attribute | `lax` | `lax` | `none` | `lax` for sibling subdomains; `none` for cross-site |
| `ALLOW_LEGACY_BEARER_AUTH` | Allow Authorization header JWT | `true` | `false` | `false` | Must be `false` in staging/production |
| `JWT_ACCESS_TOKEN_MINUTES` | Access token lifetime | `60` | `60` | `60` | Minimum 1 |
| `AUTH_RATE_LIMIT_PER_MINUTE` | IP-based auth rate limit | `10` | `10` | `10` | Per minute |
| `AUTH_ACCOUNT_RATE_LIMIT_PER_MINUTE` | Account-based auth rate limit | `5` | `5` | `5` | Per minute |
| `AUTH_SIGNUP_ACCOUNT_RATE_LIMIT_PER_HOUR` | Signup per account per hour | `5` | `5` | `5` | |
| `AUTH_RECOVERY_RATE_LIMIT_PER_HOUR` | Recovery ops per hour | `5` | `5` | `5` | |
| `PRIVACY_RATE_LIMIT_PER_HOUR` | Privacy ops per hour | `10` | `10` | `10` | |
| `OCR_RATE_LIMIT_PER_HOUR` | Receipt scan per hour | `10` | `10` | `10` | |

### Database Settings
| Variable | Description | Dev Default | Staging | Production | Notes |
|---|---|---|---|---|---|
| `DB_CONNECT_TIMEOUT_SECONDS` | PostgreSQL connection timeout | `5` | `5` | `5` | |
| `RETENTION_AUTH_TOKENS_DAYS` | One-time token retention | (unset) | **SET IF NEEDED** | **SET IF NEEDED** | Enables retention cleanup for auth tokens |
| `RETENTION_DELIVERED_OUTBOX_DAYS` | Delivered email retention | (unset) | **SET IF NEEDED** | **SET IF NEEDED** | Enables retention cleanup for outbox |

### Email & Notifications
| Variable | Description | Dev Default | Staging | Production | Notes |
|---|---|---|---|---|---|
| `EMAIL_PROVIDER` | Email provider: `smtp` or `resend` | (unset) | **REQUIRED** | **REQUIRED** | |
| `EMAIL_API_KEY` | Resend API key (if provider=resend) | (unset) | **REQUIRED** | **REQUIRED** | |
| `EMAIL_SENDER` | Verified sender email address | (unset) | **REQUIRED** | **REQUIRED** | Must be verified in provider |
| `EMAIL_REPLY_TO` | Reply-To address | (unset) | Optional | Optional | |
| `SMTP_HOST` | SMTP server hostname | (unset) | If SMTP | If SMTP | |
| `SMTP_PORT` | SMTP port | `587` | `587` | `587` | |
| `SMTP_USERNAME` | SMTP username | (unset) | If SMTP | If SMTP | |
| `SMTP_PASSWORD` | SMTP password | (unset) | If SMTP | If SMTP | |
| `OUTBOX_ENCRYPTION_KEY` | Fernet key for outbox encryption | (unset) | **REQUIRED** | **REQUIRED** | Generate: `Fernet.generate_key()` |
| `MFA_ENCRYPTION_KEY` | Fernet key for MFA secrets | (unset) | **REQUIRED** | **REQUIRED** | Can reuse outbox key or separate |
| `PRIVACY_CONTACT_EMAIL` | Privacy request contact inbox | (unset) | **REQUIRED** | **REQUIRED** | Monitored address |
| `FRONTEND_PUBLIC_URL` | Public frontend URL (HTTPS) | `http://localhost:5173` | **REQUIRED** | **REQUIRED** | Used in email links |

---

## Database URL Format

### Development (Local)
```
postgresql+psycopg2://postgres:password@localhost:5432/smartspend
```

### Staging (TLS Required)
```
postgresql+psycopg2://user:password@host:5432/smartspend_staging?sslmode=require
```

### Production (TLS Verified)
```
postgresql+psycopg2://user:password@host:5432/smartspend_prod?sslmode=verify-full
```

**Notes:**
- Driver: `postgresql+psycopg2` (SQLAlchemy normalizes `postgres://` and `postgresql://`)
- `sslmode=require` — Encrypts connection, doesn't verify cert (staging acceptable)
- `sslmode=verify-full` — Verifies certificate against CA (production required)
- Never use `sslmode=disable` in staging/production (enforced by `database.py`)

---

## Redis URL Format

### Development (Local, No TLS)
```
redis://localhost:6379/0
```

### Staging/Production (TLS Required)
```
rediss://username:password@host:6379/0
```

**Notes:**
- `rediss://` scheme = TLS (required for staging/production)
- Render Valkey/Redis provides `rediss://` URLs
- Database index `/0` (default)

---

## Frontend Environment Variables (Netlify)

### Build-Time Variables (Injected at Build)
| Variable | Description | Dev Default | Staging | Production | Notes |
|---|---|---|---|---|---|
| `VITE_API_BASE_URL` | Backend API base URL | `http://127.0.0.1:18000` | `https://api-staging.smartspend.ai` | `https://api.smartspend.ai` | **Only public config** — no secrets! |

### Runtime Variables (Not Used)
- Frontend uses **only** `VITE_API_BASE_URL`
- No other `VITE_*` variables in codebase
- **Never** put backend secrets in `VITE_*` variables

---

## Environment-Specific Configurations

### Development (Local)
```bash
# .env (gitignored)
APP_ENV=development
DATABASE_URL=postgresql+psycopg2://postgres:SmartSpend2026@localhost:5432/smartspend
JWT_SECRET_KEY=wc56V69HNeZ8nN9vC8kJGKBWtp0oanOFwH98XY46k4c_Do9BtG2DaZty-qRtT8jz0EvMjhhVs_fpxGJ_sUqAvQ
FRONTEND_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
REDIS_URL=redis://localhost:6379/0
AUTH_COOKIE_SAMESITE=lax
ALLOW_LEGACY_BEARER_AUTH=true
FRONTEND_PUBLIC_URL=http://localhost:5173
# Email/outbox/MFA not configured (optional for dev)
```

### Staging (Render/Netlify Dashboard)
```yaml
# render.staging.yaml values (sync: false = set in dashboard)
APP_ENV=staging
DATABASE_URL=<staging-postgresql-with-sslmode=require>
FRONTEND_ORIGINS=https://app-staging.smartspend.ai
REDIS_URL=<staging-rediss-url>
PRIVACY_CONTACT_EMAIL=privacy-staging@smartspend.ai
FRONTEND_PUBLIC_URL=https://app-staging.smartspend.ai
EMAIL_PROVIDER=smtp  # or resend
EMAIL_SENDER=noreply@staging.smartspend.ai
SMTP_HOST=<smtp-host>
SMTP_PORT=587
SMTP_USERNAME=<smtp-user>
SMTP_PASSWORD=<smtp-pass>
OUTBOX_ENCRYPTION_KEY=<fernet-key-1>
MFA_ENCRYPTION_KEY=<fernet-key-2>  # or same as outbox
JWT_SECRET_KEY=<auto-generated-by-render>
JWT_ACCESS_TOKEN_MINUTES=60
AUTH_COOKIE_SAMESITE=lax
ALLOW_LEGACY_BEARER_AUTH=false
# Rate limits per render.staging.yaml
```

```toml
# Netlify staging build environment
VITE_API_BASE_URL=https://api-staging.smartspend.ai
```

### Production (Render/Netlify Dashboard)
```yaml
# render.yaml values (sync: false = set in dashboard)
APP_ENV=production
DATABASE_URL=<production-postgresql-with-sslmode=verify-full>
FRONTEND_ORIGINS=https://app.smartspend.ai
REDIS_URL=<production-rediss-url>
PRIVACY_CONTACT_EMAIL=privacy@smartspend.ai
FRONTEND_PUBLIC_URL=https://app.smartspend.ai
EMAIL_PROVIDER=smtp  # or resend
EMAIL_SENDER=noreply@smartspend.ai
SMTP_HOST=<smtp-host>
SMTP_PORT=587
SMTP_USERNAME=<smtp-user>
SMTP_PASSWORD=<smtp-pass>
OUTBOX_ENCRYPTION_KEY=<fernet-key-3>  # separate from staging
MFA_ENCRYPTION_KEY=<fernet-key-4>     # separate from staging
JWT_SECRET_KEY=<auto-generated-by-render>
JWT_ACCESS_TOKEN_MINUTES=60
AUTH_COOKIE_SAMESITE=none
ALLOW_LEGACY_BEARER_AUTH=false
# Rate limits per render.yaml
```

```toml
# Netlify production build environment
VITE_API_BASE_URL=https://api.smartspend.ai
```

---

## Configuration Validation

### Automated Checks (Startup)
The application validates configuration on startup (`main.py`, `database.py`, `auth.py`):

```python
# APP_ENV must be valid
assert APP_ENV in {"development", "test", "staging", "production"}

# Staging/production require PostgreSQL
if APP_ENV in {"staging", "production"}:
    assert engine.url.get_backend_name() == "postgresql"
    assert engine.url.query.get("sslmode") in {"require", "verify-ca", "verify-full"}

# Staging/production require Redis
if APP_ENV in {"staging", "production"}:
    assert REDIS_URL  # fail-closed rate limiting

# JWT secret minimum length
assert JWT_SECRET_KEY and len(JWT_SECRET_KEY) >= 32

# FRONTEND_ORIGINS format validation
# - No wildcards, no trailing slashes
# - Canonical lowercase host
# - Explicit port (no default 80/443)
# - HTTPS required in staging/production

# AUTH_COOKIE_SAMESITE validation
assert COOKIE_SAMESITE in {"lax", "strict", "none"}

# ALLOW_LEGACY_BEARER_AUTH explicit
assert legacy_bearer_raw in {"true", "false"}
```

### Configuration Separation Verification
Run before any deployment:
```bash
python -m backend.scripts.verify_config_separation \
  --app-env staging \
  --database-url $STAGING_DATABASE_URL \
  --redis-url $STAGING_REDIS_URL \
  --frontend-origins https://app-staging.smartspend.ai \
  --frontend-public-url https://app-staging.smartspend.ai \
  --allow-legacy-bearer false \
  --prod-database-url $PROD_DATABASE_URL \
  --prod-redis-url $PROD_REDIS_URL \
  --prod-jwt-secret $PROD_JWT_SECRET \
  --staging-jwt-secret $STAGING_JWT_SECRET
```

**Must pass with zero errors before deploying.**

---

## Secret Generation Commands

### Fernet Key (Outbox/MFA Encryption)
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Output: base64-encoded 32-byte key, e.g., "AbCdEfGhIjKlMnOpQrStUvWxYz1234567890AbCdEfGh="
```

### JWT Secret Key
```bash
# Option 1: OpenSSL
openssl rand -base64 48

# Option 2: Python
python -c "import secrets; print(secrets.token_urlsafe(48))"

# Must be ≥32 characters
```

### Database Password
```bash
# Use provider's password generator or:
openssl rand -base64 32
```

---

## Configuration Checklist by Environment

### Development ✅
- [ ] `.env` file exists with local values
- [ ] `DATABASE_URL` points to local PostgreSQL
- [ ] `JWT_SECRET_KEY` set (any ≥32 chars)
- [ ] `FRONTEND_ORIGINS` includes localhost origins
- [ ] `REDIS_URL` points to local Redis (optional)
- [ ] `ALLOW_LEGACY_BEARER_AUTH=true`

### Staging ❌ NOT CONFIGURED
- [ ] Render service `smartspend-api-staging` created
- [ ] All `sync: false` variables set in Render dashboard
- [ ] `DATABASE_URL` = staging PostgreSQL with `sslmode=require`
- [ ] `REDIS_URL` = staging Valkey with `rediss://`
- [ ] `FRONTEND_ORIGINS` = `https://app-staging.smartspend.ai`
- [ ] `FRONTEND_PUBLIC_URL` = `https://app-staging.smartspend.ai`
- [ ] `PRIVACY_CONTACT_EMAIL` = monitored inbox
- [ ] `EMAIL_PROVIDER` + credentials configured
- [ ] `OUTBOX_ENCRYPTION_KEY` generated and set
- [ ] `MFA_ENCRYPTION_KEY` generated and set
- [ ] `JWT_SECRET_KEY` auto-generated by Render (verify ≥32)
- [ ] `AUTH_COOKIE_SAMESITE=lax`
- [ ] `ALLOW_LEGACY_BEARER_AUTH=false`
- [ ] Netlify site `app-staging.smartspend.ai` created
- [ ] Netlify `VITE_API_BASE_URL=https://api-staging.smartspend.ai`
- [ ] DNS: `api-staging.smartspend.ai` → Render, `app-staging.smartspend.ai` → Netlify
- [ ] `verify_config_separation.py` passes

### Production ❌ NOT CONFIGURED
- [ ] Render service `smartspend-api` created
- [ ] All `sync: false` variables set in Render dashboard
- [ ] `DATABASE_URL` = production PostgreSQL with `sslmode=verify-full`
- [ ] `REDIS_URL` = production Valkey with `rediss://`
- [ ] `FRONTEND_ORIGINS` = `https://app.smartspend.ai`
- [ ] `FRONTEND_PUBLIC_URL` = `https://app.smartspend.ai`
- [ ] `PRIVACY_CONTACT_EMAIL` = monitored inbox
- [ ] `EMAIL_PROVIDER` + credentials configured
- [ ] `OUTBOX_ENCRYPTION_KEY` generated (separate from staging)
- [ ] `MFA_ENCRYPTION_KEY` generated (separate from staging)
- [ ] `JWT_SECRET_KEY` auto-generated by Render (verify ≥32)
- [ ] `AUTH_COOKIE_SAMESITE=none`
- [ ] `ALLOW_LEGACY_BEARER_AUTH=false`
- [ ] Netlify site `app.smartspend.ai` created
- [ ] Netlify `VITE_API_BASE_URL=https://api.smartspend.ai`
- [ ] DNS: `api.smartspend.ai` → Render, `app.smartspend.ai` → Netlify
- [ ] `verify_config_separation.py` passes (staging vs production)

---

## Common Configuration Errors

| Error | Cause | Fix |
|---|---|---|
| `RuntimeError: APP_ENV must be development, test, staging, or production` | Invalid `APP_ENV` value | Set to one of the four valid values |
| `RuntimeError: Production DATABASE_URL must use PostgreSQL` | Non-PostgreSQL URL in staging/prod | Use `postgresql+psycopg2://` |
| `RuntimeError: Production DATABASE_URL must require PostgreSQL TLS` | Missing `sslmode` or `sslmode=disable` | Add `sslmode=require` (staging) or `sslmode=verify-full` (prod) |
| `RuntimeError: REDIS_URL is required in staging/production` | Missing Redis URL | Provision Redis and set `REDIS_URL` |
| `RuntimeError: FRONTEND_ORIGINS must contain exact origins` | Wildcard, trailing slash, or default port | Use canonical format: `https://host:port` |
| `RuntimeError: Staging/production FRONTEND_ORIGINS must use HTTPS` | HTTP origin in staging/prod | Use HTTPS |
| `RuntimeError: Set JWT_SECRET_KEY to a random secret of at least 32 characters` | Short or missing JWT secret | Generate ≥32 char secret |
| `RuntimeError: AUTH_COOKIE_SAMESITE must be lax, strict, or none` | Invalid SameSite value | Use `lax`, `strict`, or `none` |
| `RuntimeError: ALLOW_LEGACY_BEARER_AUTH must be true or false` | Invalid boolean string | Use `true` or `false` (lowercase) |

---

**Document Control:** Update this reference whenever environment variables are added, removed, or changed.  
**Classification:** CONFIDENTIAL — Internal Configuration Reference