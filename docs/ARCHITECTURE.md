# SmartSpend AI Architecture

## System Overview

SmartSpend AI is a personal finance management application built with a modern, secure architecture targeting zero-cost operation on free-tier cloud services.

```
┌─────────────────┐     HTTPS      ┌─────────────────┐     ┌─────────────────┐
│   Frontend      │ ◄─────────────►│    Backend      │ ◄──►│   Database      │
│   (React/Vite)  │                │   (FastAPI)     │     │  (PostgreSQL)   │
│   Netlify Free  │                │   Render Free   │     │   Supabase      │
└─────────────────┘                └────────┬────────┘     └─────────────────┘
                                            │
                      ┌─────────────────────┼─────────────────────┐
                      │                     │                     │
                      ▼                     ▼                     ▼
              ┌───────────────┐     ┌───────────────┐     ┌───────────────┐
              │  Cloudflare R2│     │  Upstash Redis│     │    Resend     │
              │  (Backups)    │     │  (Rate Limit) │     │    (Email)    │
              └───────────────┘     └───────────────┘     └───────────────┘
```

## Frontend

- **Framework**: React 18 with Vite
- **Language**: JavaScript (ESM)
- **Styling**: CSS Modules + CSS Variables
- **Build**: Vite production build
- **Hosting**: Netlify Free tier
- **Key Features**:
  - Cookie-based authentication with CSRF protection
  - Expense tracking with categories
  - Budget management
  - Tax calculation module
  - Privacy center (GDPR/DPDP compliant)
  - MFA (TOTP) support

## Backend

- **Framework**: FastAPI (Python 3.12+)
- **ASGI Server**: Uvicorn
- **Authentication**: JWT in HttpOnly cookies + CSRF tokens
- **Rate Limiting**: Redis-backed (Upstash) sliding window
- **Database ORM**: SQLAlchemy 2.0 with async support
- **Migrations**: Custom SQL migration runner (staging-only writes)
- **Key Modules**:
  - `auth.py`: Authentication, registration, password reset, email verification
  - `category_api.py`: Category CRUD with user isolation
  - `finance_api.py`: Expenses, income, budgets, savings goals
  - `tax_api.py`: Indian tax calculation (old/new regime, 80C, capital gains)
  - `privacy_api.py`: Data export, erasure, consent management
  - `mfa.py`: TOTP enrollment, verification, recovery codes
  - `monitoring.py`: Health checks, alert deduplication, recovery notifications
  - `notifications.py`: Encrypted transactional outbox, SMTP/Resend delivery
  - `rate_limiting.py`: Distributed rate limiting with Redis

## Database

- **Primary**: PostgreSQL 15+ (Supabase free tier)
- **Connection**: Direct (port 5432) with TLS (sslmode=require)
- **Pool**: SQLAlchemy connection pool (size=2, max_overflow=3)
- **Schema**: 19 tables including:
  - `users`, `categories`, `expenses`, `income_transactions`
  - `budgets`, `user_savings_goals`, `tax_profiles`, `tax_deductions`
  - `mfa_recovery_codes`, `notification_outbox`, `privacy_requests`
  - `schema_migrations` (migration ledger)
- **Security**: Row-level security via user_id foreign keys, no shared tables

## Redis (Upstash)

- **Purpose**: Rate limiting state, alert deduplication
- **Plan**: Free tier (10k requests/day, 256MB)
- **Protocol**: Redis TLS (rediss://)
- **Key Patterns**:
  - `ratelimit:{identifier}:{window}` - Rate limit counters
  - `smartspend:alerts:cooldown:{fingerprint}` - Alert cooldowns
  - `smartspend:alerts:state:{fingerprint}` - Alert state for recovery

## Cloudflare R2

- **Purpose**: Encrypted backup storage
- **Plan**: Free tier (10GB storage, 1M Class A, 10M Class B ops/month)
- **Bucket**: Private (no public access)
- **Credentials**: Write-only scope (ListBucket + PutObject on backups/*)
- **Object Format**: `backups/{backup_id}/{timestamp}_{random}.enc`
- **Encryption**: AES-256-GCM (mandatory before upload)

## Email (Resend)

- **Purpose**: Transactional emails (verification, password reset, alerts)
- **Plan**: Free tier (3,000 emails/month)
- **Delivery**: HTTPS API with idempotency keys
- **Templates**: HTML + text, no financial data, XSS-safe

## Backup Architecture

```
PostgreSQL ──► pg_dump (custom) ──► SHA-256 ──► AES-256-GCM ──► R2 Upload ──► Verify
     │              │                    │              │            │
     │              │                    │              │            └──► HEAD object + download verify
     │              │                    │              └──► TLS only, encrypted only
     │              │                    └──► Format: SSEB v1 + backup_id + nonce + ciphertext+tag
     │              └──► Minimum 512 bytes, TOC validation via pg_restore -l
     └──► TLS required, Supabase pooler port (6543) rejected
```

### Backup Format (SSEB v1)
```
[4] Magic: "SSEB"
[2] Version: 1 (uint16 BE)
[16] Backup ID (UTF-8, padded)
[12] Nonce (random)
[N] Ciphertext + 16-byte GCM tag
```

### Retention Policy
- **Daily**: 7 days (all verified backups)
- **Weekly**: 4 weeks (Sundays)
- **Monthly**: 3 months (1st of month)
- **Safety**: Never delete unverified, incomplete, or latest verified backup

## Monitoring & Alerting

### Health Endpoints
- `GET /health/live` - Liveness (always returns `{"status": "alive"}`)
- `GET /health/ready` - Readiness (checks DB, Redis, rate limiter, outbox encryption)
- `GET /health/detail` - Detailed with latency timings

### Alert System
- **Components**: database, redis, rate_limiter, outbox_encryption, backup, outbox
- **Severities**: CRITICAL, HIGH, MEDIUM, INFO
- **Deduplication**: 30-minute cooldown via Redis SETNX → PostgreSQL advisory lock → in-memory fallback
- **Recovery**: Exactly-once notification when condition clears
- **Delivery**: Email via existing notification infrastructure

### Monitoring Workflow
- **Schedule**: Hourly (0 * * * *)
- **Checks**: DB connectivity + latency, Redis connectivity + latency, rate limiter, outbox encryption
- **Alert Evaluation**: Backup status, outbox backlog, health check failures
- **Failure Handling**: Graceful degradation (fail-open for alerting, fail-closed for rate limiting)

## Security Architecture

### Authentication
- **JWT**: RS256 or HS256 (configurable), 60-min access tokens
- **Cookies**: HttpOnly, Secure, SameSite=Lax/None, Host-only prefix
- **CSRF**: Double-submit cookie pattern, per-request validation
- **MFA**: TOTP (RFC 6238), 8 recovery codes (bcrypt hashed)

### Rate Limiting
- **Auth endpoints**: 10/min global, 5/min per account, 5/hour signup/recovery
- **Privacy endpoints**: 10/hour
- **Backend**: Redis atomic INCR with sliding window
- **Fail-closed**: Service refuses to start without Redis in staging/production

### Data Protection
- **Outbox Encryption**: Fernet (AES-128-GCM) for notification payloads
- **Backup Encryption**: AES-256-GCM with unique nonce per backup
- **MFA Secrets**: Encrypted at rest with dedicated key
- **Passwords**: bcrypt (cost=12)
- **PII**: Never logged, redacted from all outputs

### Network Security
- **CORS**: Exact origin matching, no wildcards, HTTPS required in staging/production
- **CSP**: Frame-ancestors 'none', strict referrer policy
- **HSTS**: 1 year with subdomains in secure environments
- **TLS**: Required for all external connections (DB, Redis, R2, Resend)

## Deployment

### GitHub Actions Workflows
| Workflow | Schedule | Purpose |
|----------|----------|---------|
| `ci.yml` | Push/PR | Lint, test, security audit |
| `database-backup.yml` | Weekly (Sun 02:00) | pg_dump → encrypt → R2 |
| `monitoring.yml` | Hourly | Health checks + alert dispatch |
| `outbox-processor.yml` | Every 2 hours | Process notification queue |

### Environments
- **Development**: Local SQLite, no TLS, relaxed CORS
- **Test**: In-memory SQLite, isolated per test
- **Staging**: PostgreSQL (Supabase), TLS, strict CORS, Render Web Service
- **Production**: Same as staging with production secrets

### Cost Optimization (₹0/month target)
- GitHub Actions: 2,000 Linux min/month free tier
- Render: Free Web Service (spins down after inactivity)
- Netlify: Free tier (100GB bandwidth)
- Supabase: Free tier (500MB DB, 1GB file storage)
- Upstash: Free tier (10k Redis commands/day)
- Cloudflare R2: Free tier (10GB, generous ops)
- Resend: Free tier (3,000 emails/month)

## Data Flows

### User Request
```
Browser → Netlify CDN → Render (FastAPI) → PostgreSQL (Supabase)
                ↑                              ↑
                └──────────── Redis (Upstash) ┘
```

### Backup Pipeline (Weekly)
```
GitHub Actions → pg_dump → Encrypt (AES-256-GCM) → R2 Upload → Verify Download → Alert on Failure
```

### Notification Pipeline
```
App Event → Encrypt Payload → notification_outbox (DB) → GitHub Actions (2hr) → Decrypt → Resend/SMTP
```

### Disaster Recovery
```
R2 Backup → Download → SHA-256 Verify → Decrypt (AES-256-GCM) → pg_restore → Verify Schema → Measure RTO/RPO
Target: localhost:5432/restore_test (isolated, empty database only)
```

## External Dependencies

| Service | Purpose | Free Tier Limits | Failure Impact |
|---------|---------|------------------|----------------|
| GitHub Actions | CI/CD, scheduled jobs | 2,000 min/mo | Delayed backups/alerts |
| Render | Backend hosting | 750 hrs/mo, spins down | Cold starts, potential downtime |
| Netlify | Frontend hosting | 100GB bandwidth | None (static files cached) |
| Supabase | PostgreSQL | 500MB DB | Data unavailable |
| Upstash | Redis | 10k cmds/day, 256MB | Rate limiting fails closed |
| Cloudflare R2 | Backup storage | 10GB, 1M Class A ops | Cannot create/restore backups |
| Resend | Email delivery | 3,000 emails/mo | No notifications |