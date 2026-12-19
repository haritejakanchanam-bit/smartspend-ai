# SmartSpend AI Initial Repository Audit Report
**Date:** 2026-12-13  
**Branch:** staging  
**Phase:** 4 Stage H — Monitoring and Alerting  

---

## 1. Existing Implementation Summary

### Backend (FastAPI + SQLAlchemy)
- **Authentication**: JWT via HttpOnly cookies with CSRF protection
- **Database**: PostgreSQL (Supabase) with connection pooling
- **Redis**: Upstash for rate limiting
- **Email**: Resend/SMTP via encrypted outbox with `SELECT FOR UPDATE SKIP LOCKED`
- **Backup**: pg_dump custom format → AES-256-GCM encryption → Cloudflare R2
- **Retention**: Daily 7d / Weekly 4w / Monthly 3m with strict safety invariants
- **Health Endpoints**:
  - `/health` — basic DB connectivity
  - `/health/live` — liveness (no dependencies)
  - `/health/ready` — readiness (DB, rate limiter, outbox encryption)

### Frontend (React + Vite)
- SPA deployed to Netlify
- API client with CSRF token management
- Security headers via `netlify.toml`

### Infrastructure
- **Backend Hosting**: Render (Free tier, Docker)
- **Frontend Hosting**: Netlify (Free tier)
- **Database**: Supabase PostgreSQL (Free tier)
- **Redis**: Upstash (Free tier)
- **Email**: Resend
- **Backup Storage**: Cloudflare R2
- **CI/CD**: GitHub Actions (private repo)

### Existing Workflows
| Workflow | Schedule | Duration | Purpose |
|----------|----------|----------|---------|
| `ci.yml` | Push/PR to main | ~3 min | Tests, lint, build, security audit |
| `database-backup.yml` | Weekly Sun 02:00 UTC | ~6 min | pg_dump → encrypt → R2 upload |
| `outbox-processor.yml` | Every 30 min | ~4 min | Process email outbox batch |

---

## 2. Missing Implementation for Phase 4 Stage H

### H1. Monitoring Inventory — Not Implemented
No centralized monitoring inventory exists. Need to document all monitorable signals.

### H2. Health Checks — Partially Implemented
- ✅ Liveness endpoint (`/health/live`)
- ✅ Readiness endpoint (`/health/ready`) with DB, rate limiter, outbox
- ❌ No Redis health check in readiness
- ❌ No dependency health detail in responses
- ❌ No health check response time metrics

### H3. Backup Monitoring — Not Implemented
- No metrics emitted during backup workflow
- No alerting on backup failure
- No staleness detection for scheduled backups

### H4. Outbox Monitoring — Not Implemented
- No metrics on pending/failed notifications
- No alerting on outbox processing failures
- No oldest-pending-age tracking

### H5. Alert Delivery — Not Implemented
- No alert mechanism exists
- Existing email infrastructure (Resend/SMTP) available but unused for alerts

### H6. Monitoring Tests — Not Implemented
- Only basic health endpoint tests exist
- No tests for unhealthy conditions, alert deduplication, etc.

---

## 3. Existing Risks

| Risk | Severity | Description |
|------|----------|-------------|
| No backup failure alerting | High | Weekly backup could fail silently |
| No outbox processing alerting | High | Email delivery failures go undetected |
| No Redis health in readiness | Medium | Rate limiting could fail without detection |
| No staleness detection | Medium | Missing scheduled runs not detected |
| Single alert path dependency | Medium | Alerts sent via same email provider as app |
| No metrics collection | Low | No historical data for trend analysis |

---

## 4. Test Commands

```bash
# Backend tests
cd backend && pytest -v

# Specific health tests
cd backend && pytest backend/tests/test_security_hardening.py::SecuritySuiteTests::test_health_live_and_ready_endpoints_do_not_leak_secrets -v

# Frontend tests
cd frontend && npm run lint && npm run build

# Full CI simulation
# (Requires GitHub Actions runner)
```

---

## 5. Current Test Baseline
- **Backend**: 199 passed, 1 skipped (35.59s)
- **Frontend**: Lint + build passes
- **Security audit**: pip-audit + gitleaks + npm audit passes

---

## 6. Existing Workflows

| File | Purpose |
|------|---------|
| `.github/workflows/ci.yml` | CI quality gates |
| `.github/workflows/database-backup.yml` | Weekly encrypted backup to R2 |
| `.github/workflows/outbox-processor.yml` | 30-min email outbox processing |

---

## 7. Repository Status

- **Branch**: staging (modified from main)
- **Modified files**: 25 tracked files
- **Untracked files**: 50+ documentation/report files
- **Test DBs**: test.db, test_security_suite.db (local SQLite)

---

## 8. External Dependencies

| Service | Purpose | Free Tier Limits |
|---------|---------|------------------|
| Supabase | PostgreSQL | 500 MB, scales to zero |
| Upstash | Redis | 10k requests/day |
| Render | Backend hosting | Sleeps after 15 min idle |
| Netlify | Frontend hosting | 100 GB bandwidth |
| Resend | Email | 3k emails/month |
| Cloudflare R2 | Backup storage | 10 GB/month |
| GitHub Actions | CI/CD | 2,000 min/month (private) |

---

## 9. Required Credentials (Variable Names Only)

| Variable | Purpose |
|----------|---------|
| `DATABASE_URL` | PostgreSQL connection |
| `JWT_SECRET_KEY` | JWT signing |
| `REDIS_URL` | Redis connection |
| `OUTBOX_ENCRYPTION_KEY` | Email payload encryption |
| `BACKUP_ENCRYPTION_KEY` | Backup AES-256-GCM key |
| `CLOUDFLARE_R2_ACCOUNT_ID` | R2 account |
| `CLOUDFLARE_R2_BUCKET` | R2 bucket name |
| `CLOUDFLARE_R2_ACCESS_KEY_ID` | R2 access key |
| `CLOUDFLARE_R2_SECRET_ACCESS_KEY` | R2 secret key |
| `EMAIL_PROVIDER` | smtp or resend |
| `EMAIL_API_KEY` | Resend API key |
| `EMAIL_SENDER` | Sender email |
| `SMTP_HOST` | SMTP host |
| `SMTP_PORT` | SMTP port |
| `SMTP_USERNAME` | SMTP username |
| `SMTP_PASSWORD` | SMTP password |
| `FRONTEND_ORIGINS` | CORS origins |
| `FRONTEND_PUBLIC_URL` | Frontend URL for links |
| `PRIVACY_CONTACT_EMAIL` | Privacy contact |
| `MFA_ENCRYPTION_KEY` | MFA secret encryption |

---

## 10. Implementation That Must Not Be Replaced

- ✅ Health endpoints (`/health`, `/health/live`, `/health/ready`)
- ✅ Backup scripts (`backup_database.py`, `encryption.py`, `r2_uploader.py`)
- ✅ Retention script (`retention.py`)
- ✅ Outbox processor (`notifications.py`, `process_outbox.py`)
- ✅ GitHub Actions workflows
- ✅ Existing tests
- ✅ Security middleware (CSRF, CORS, rate limiting)
- ✅ Database configuration and pooling

---

## 11. Monitoring Inventory (H1) — Identified Signals

| Component | Source | Failure Condition | Detection | Alert Destination | Recovery |
|-----------|--------|-------------------|-----------|-------------------|----------|
| Backend API | `/health` | HTTP ≠ 200 | HTTP probe | Email | Restart service |
| Backend Liveness | `/health/live` | HTTP ≠ 200 | HTTP probe | Email | Container restart |
| Backend Readiness | `/health/ready` | Any check fails | HTTP probe | Email | Fix dependency |
| Database | `/health/ready` DB check | Connection/query fails | HTTP probe | Email | Check Supabase |
| Redis | `/health/ready` (missing) | Connection fails | N/A | N/A | Check Upstash |
| Email Delivery | Outbox status | `failed` status count > 0 | DB query | Email | Check Resend/SMTP |
| Outbox Processing | GitHub Actions | Workflow failure | GH Actions UI | Email | Re-run workflow |
| Backup Job | GitHub Actions | Workflow failure | GH Actions UI | Email | Manual backup |
| Backup Age | R2 metadata | Last backup > 8 days | Scheduled check | Email | Trigger backup |
| R2 Integrity | Upload verification | Size/hash mismatch | Workflow step | Email | Re-upload |
| Retention Job | GitHub Actions | Workflow failure | GH Actions UI | Email | Manual cleanup |
| CI/CD | GitHub Actions | Workflow failure | GH Actions UI | Email | Fix code |
| Frontend | Netlify | Deploy failure / 404 | HTTP probe | Email | Re-deploy |
| Error Rate | App logs | 5xx rate spike | Log monitoring | Email | Debug + rollback |

---

## 12. Stage H Implementation Plan

### Files Expected to Change:
1. `backend/app/main.py` — Enhance health endpoints with Redis check, metrics
2. `backend/app/monitoring.py` (new) — Monitoring utilities, alert dispatch
3. `backend/app/notifications.py` — Add outbox metrics endpoint
4. `backend/scripts/backup_database.py` — Emit backup metrics/metadata
5. `backend/scripts/retention.py` — Emit retention metrics
6. `.github/workflows/database-backup.yml` — Add monitoring steps
6. `.github/workflows/outbox-processor.yml` — Add monitoring steps
7. `backend/tests/test_monitoring.py` (new) — Monitoring tests
8. `backend/tests/test_security_hardening.py` — Extend health tests
9. `STAGE_H_COMPLETION_REPORT.md` — Completion report

### Risks:
- Alert loops if email provider is down
- No external monitoring service (using self-hosted checks)
- GitHub Actions as alert source has inherent delays

### Approval Required:
- None for implementation (read-only monitoring)
- Explicit approval needed before Stage I