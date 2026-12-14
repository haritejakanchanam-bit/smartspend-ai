# SmartSpend AI — Operational Runbook

**Version:** 1.0  
**Last Updated:** 2026-12-08  
**Scope:** Day-to-day operations, incident response, and maintenance procedures

---

## Table of Contents
1. [Service Overview](#1-service-overview)
2. [Access & Credentials](#2-access--credentials)
3. [Monitoring & Alerting](#3-monitoring--alerting)
4. [Common Operations](#4-common-operations)
5. [Incident Response](#5-incident-response)
6. [Backup & Recovery](#6-backup--recovery)
7. [Deployment Procedures](#7-deployment-procedures)
8. [Security Operations](#8-security-operations)
9. [Maintenance Windows](#9-maintenance-windows)
10. [Contacts & Escalation](#10-contacts--escalation)

---

## 1. Service Overview

### Architecture
```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│   Netlify CDN   │────▶│  Render API     │────▶│  PostgreSQL     │
│  (Frontend)     │     │  (Backend)      │     │  (Primary DB)   │
└─────────────────┘     └────────┬────────┘     └─────────────────┘
                                 │
                    ┌────────────┴────────────┐
                    ▼                         ▼
           ┌─────────────────┐       ┌─────────────────┐
           │  Redis/Valkey   │       │  Email Provider │
           │  (Rate Limit)   │       │  (SMTP/Resend)  │
           └─────────────────┘       └─────────────────┘
```

### Key URLs
| Environment | Frontend | Backend API | Health |
|---|---|---|---|
| Staging | `https://app-staging.smartspend.ai` | `https://api-staging.smartspend.ai` | `/health/ready` |
| Production | `https://app.smartspend.ai` | `https://api.smartspend.ai` | `/health/ready` |

### Critical Dependencies
1. **PostgreSQL** — Primary data store (financial, user, privacy data)
2. **Redis/Valkey** — Shared rate limiting (fail-closed if unavailable)
3. **Email Provider** — Transactional emails (password reset, verification, privacy notices)
4. **Netlify** — Frontend hosting, CDN, DNS
5. **Render** — Backend hosting, managed services

---

## 2. Access & Credentials

### Where Secrets Live
| Secret | Location | Rotation |
|---|---|---|
| `DATABASE_URL` | Render Dashboard → Service → Environment | Annual or on exposure |
| `REDIS_URL` | Render Dashboard → Service → Environment | Annual or on exposure |
| `JWT_SECRET_KEY` | Render Dashboard (auto-generated) | Annual or on exposure |
| `OUTBOX_ENCRYPTION_KEY` | Render Dashboard → Service → Environment | Annual + re-encrypt outbox |
| `MFA_ENCRYPTION_KEY` | Render Dashboard → Service → Environment | Annual + re-encrypt MFA secrets |
| `EMAIL_API_KEY` / `SMTP_PASSWORD` | Render Dashboard → Service → Environment | Per provider policy |
| `PRIVACY_CONTACT_EMAIL` | Render Dashboard → Service → Environment | As needed |
| `FRONTEND_ORIGINS` | Render Dashboard → Service → Environment | On domain change |
| `VITE_API_BASE_URL` | Netlify Dashboard → Site → Build & Deploy → Environment | On API domain change |

### Access Control
- **Render:** Owner + designated engineers (least privilege)
- **Netlify:** Owner + designated engineers
- **Database:** `smartspend_app` role (application), admin role (migrations only)
- **Email Provider:** Dedicated API key per environment

---

## 3. Monitoring & Alerting

### Health Endpoints
| Endpoint | Purpose | Expected Response |
|---|---|---|
| `GET /health/live` | Liveness (K8s/Render) | `{"status": "alive"}` — 200 |
| `GET /health/ready` | Readiness (traffic routing) | `{"status": "ready", "database": "connected", "rate_limiter": "ready", "outbox_encryption": "configured"}` — 200 |
| `GET /health` | Basic health | `{"status": "healthy", "database": "connected"}` — 200 |

### Key Metrics to Monitor
| Metric | Warning Threshold | Critical Threshold | Alert Channel |
|---|---|---|---|
| API Error Rate (5xx) | > 1% | > 5% | PagerDuty/Slack |
| API Latency (p95) | > 1s | > 3s | Slack |
| Database Connections | > 80% pool | > 95% pool | PagerDuty |
| Redis Memory | > 80% | > 95% | Slack |
| Email Bounce Rate | > 2% | > 5% | Slack |
| Failed Login Rate | > 10/min | > 50/min | PagerDuty |
| Rate Limit 429 Rate | > 5/min | > 20/min | Slack |
| Disk Usage (DB) | > 70% | > 85% | PagerDuty |

### Log Aggregation
- **Backend:** Structured JSON to stdout → Log drain (BetterStack/Datadog/CloudWatch)
- **Security Audit:** `smartspend.audit` logger → SIEM
- **Frontend:** Netlify function logs + client error tracking (Sentry)

---

## 4. Common Operations

### View Application Logs
```bash
# Render CLI (if configured)
render logs --service smartspend-api --tail 100

# Or via Render Dashboard → Logs
```

### Check Rate Limiter Status
```bash
# Redis CLI (if direct access)
redis-cli -u $REDIS_URL INFO memory
redis-cli -u $REDIS_URL KEYS "smartspend:ratelimit:*" | wc -l

# Or check health endpoint
curl https://api.smartspend.ai/health/ready
```

### Process Email Outbox Manually
```bash
# Staging only (requires APP_ENV=staging)
python -m backend.scripts.process_outbox --target staging --limit 50

# Check outbox status
psql $DATABASE_URL -c "
  SELECT status, count(*) FROM notification_outbox GROUP BY status;
"
```

### Run Database Migrations (Staging Only)
```bash
# Dry run first
python -m backend.scripts.migrate

# Execute (requires confirmations)
APP_ENV=staging SMARTSPEND_MIGRATION_TARGET=staging python -m backend.scripts.migrate --execute --target staging
```

### Inspect Schema / Validate Baseline
```bash
# Read-only inspection
python -m backend.scripts.inspect_schema inspect --database-url $DATABASE_URL

# Validate baseline before migration
python -m backend.scripts.inspect_schema validate-baseline --database-url $DATABASE_URL --versions 001,002,003,004,005,006,007,008,009
```

### Run Retention Cleanup (Staging Only, Dry-Run First)
```bash
# Dry run (default)
python -m backend.scripts.retention --database-url $DATABASE_URL

# Execute (requires typed confirmation)
python -m backend.scripts.retention --database-url $DATABASE_URL --execute
```

### Bootstrap Privacy Admin (Staging Only)
```bash
python -m backend.scripts.bootstrap_privacy_admin --database-url $DATABASE_URL --email admin@staging.smartspend.ai
```

---

## 5. Incident Response

### Severity Levels
| Level | Definition | Response Time | Examples |
|---|---|---|---|
| **SEV-1** | Service down, data breach, security compromise | Immediate (15 min) | DB unavailable, auth broken, confirmed data leak |
| **SEV-2** | Major feature broken, performance severe | 1 hour | Rate limiter failing, email not sending, RLS bypass |
| **SEV-3** | Minor feature degraded, non-urgent | 4 hours | Single endpoint slow, cosmetic bug |
| **SEV-4** | Maintenance, improvement | Next business day | Dependency update, documentation |

### Incident Response Flow
```
1. DETECT → Alert fires (monitoring/on-call/user report)
2. TRIAGE → Assess severity, assign incident commander
3. CONTAIN → Mitigate impact (scale, rollback, disable feature)
4. INVESTIGATE → Root cause analysis
5. RESOLVE → Fix deployed, verified
6. COMMUNICATE → Status page, user notification if needed
7. POST-INCIDENT → Blameless postmortem within 48 hours
```

### Runbooks by Scenario

#### Scenario: Database Unavailable (`/health/ready` fails database check)
```bash
1. Check Render PostgreSQL status page
2. Verify DATABASE_URL still valid in Render dashboard
3. Check connection pool exhaustion (pg_stat_activity)
4. If transient: wait for auto-recovery
5. If persistent: 
   - Check for long-running queries: pg_cancel_backend / pg_terminate_backend
   - Scale backend to 0 to reduce connections
   - Consider PITR restore if corruption suspected
6. Update status page
```

#### Scenario: Redis Unavailable (Rate Limiter Failing)
```bash
1. Check Render Redis status page
2. Verify REDIS_URL in Render dashboard
3. Impact: All auth/privacy endpoints return 503 (fail-closed)
4. If transient: wait for recovery
5. If persistent:
   - Provision new Redis instance
   - Update REDIS_URL in Render (requires redeploy)
6. Consider temporary rate limit increase if under attack
```

#### Scenario: Email Provider Down
```bash
1. Check provider status (Resend/SMTP host)
2. Verify credentials in Render dashboard
3. Check outbox queue: 
   psql $DATABASE_URL -c "SELECT status, count(*) FROM notification_outbox GROUP BY status;"
4. If provider issue: wait, outbox retries with exponential backoff
5. If credential issue: rotate API key/password, update Render
6. Manual retry: python -m backend.scripts.process_outbox --target staging --limit 100
```

#### Scenario: Suspected Data Breach / Auth Compromise
```bash
1. IMMEDIATE: Rotate JWT_SECRET_KEY in Render (invalidates all sessions)
2. IMMEDIATE: Rotate DATABASE_URL password in provider
3. Check security_audit_logs for anomalous patterns:
   psql $DATABASE_URL -c "SELECT * FROM security_audit_logs WHERE outcome='failure' AND created_at > NOW() - INTERVAL '24 hours' ORDER BY created_at DESC;"
4. Check for unauthorized admin access:
   psql $DATABASE_URL -c "SELECT * FROM privacy_request_history WHERE actor_type='staff' AND created_at > NOW() - INTERVAL '24 hours';"
5. Notify users if PII/financial data exposed (DPDP: 72 hours)
6. Engage legal counsel
7. File incident report
```

#### Scenario: RLS Policy Bypass Suspected
```bash
1. Connect as smartspend_app role (non-superuser)
2. Test: SELECT * FROM expenses WHERE user_id != current_user_id; (should return 0)
3. If rows returned: RLS not enforced — check role has BYPASSRLS
4. Fix: ALTER ROLE smartspend_app NOBYPASSRLS;
5. Audit all recent cross-user access attempts
```

---

## 6. Backup & Recovery

### Backup Schedule
| Backup Type | Frequency | Retention | Location |
|---|---|---|---|
| Provider Daily Snapshot | Daily 03:00 UTC | 7-30 days | Provider (Neon/Render) |
| Provider PITR | Continuous | 7-30 days | Provider |
| Pre-Migration Manual | Before each migration | Until verified | Local encrypted |

### Restore Procedures

#### Option A: Provider PITR (Fastest, Preferred)
```bash
# Neon: Dashboard → Branches → Create branch at timestamp
# Render: Dashboard → Database → Restore → Point in time
# Result: New database with data at chosen timestamp
```

#### Option B: Provider Snapshot Restore
```bash
# Render: Dashboard → Database → Restore → Snapshot → New database
# Neon: Dashboard → Branches → Create branch from snapshot
```

#### Option C: pg_restore from Manual Backup
```bash
# 1. Decrypt backup
age -d -i private.key -o backup.dump backup.dump.age

# 2. Create target database
createdb -h <host> -U <admin> smartspend_restored

# 3. Restore
pg_restore -h <host> -U <admin> -d smartspend_restored --jobs=4 backup.dump

# 4. Verify (see SMARTSPEND_AI_DATABASE_RECOVERY_REPORT.md checklist)
```

### Post-Restore Actions
1. Update `DATABASE_URL` in Render to point to restored database
2. Redeploy backend service
3. Run `/health/ready` verification
4. Run smoke tests (login, create expense, privacy export)
5. Monitor error rates for 30 minutes

---

## 7. Deployment Procedures

### Staging Deployment
```bash
# 1. Backend (Render Dashboard → Manual Deploy)
# 2. Verify /health/ready
# 3. Run migrations if needed (staging only)
# 4. Frontend (Netlify Dashboard → Trigger Deploy)
# 5. Verify frontend loads, no console errors
# 6. Run Playwright tests: cd frontend && npx playwright test
```

### Production Deployment
**PRE-REQUISITES:** All staging gates passed + explicit owner approval

```bash
# 1. Take pre-deployment backup (provider snapshot)
# 2. Backend Deploy (Render Dashboard → Manual Deploy)
# 3. Verify /health/ready
# 4. Run migrations (PRODUCTION — requires separate confirmation)
#    APP_ENV=production python -m backend.scripts.migrate --execute --target production
# 5. Frontend Deploy (Netlify Dashboard → Trigger Deploy)
# 6. Verify frontend loads
# 7. Smoke tests
# 8. Monitor for 30 minutes
```

### Rollback
```bash
# Backend: Render Dashboard → Deploys → Rollback to previous
# Frontend: Netlify Dashboard → Deploys → Rollback to previous
# Database: If migration issue → PITR to pre-migration timestamp
```

---

## 8. Security Operations

### Secret Rotation Schedule
| Secret | Frequency | Procedure |
|---|---|---|
| `JWT_SECRET_KEY` | Annual | Generate new → Update Render → All sessions auto-revoked |
| `DATABASE_URL` password | Annual | Provider dashboard → Update Render |
| `REDIS_URL` password | Annual | Provider dashboard → Update Render |
| `OUTBOX_ENCRYPTION_KEY` | Annual | Generate new → Re-encrypt pending outbox → Update Render |
| `MFA_ENCRYPTION_KEY` | Annual | Generate new → Re-encrypt mfa_secret_encrypted for all users → Update Render |
| Email credentials | Per provider | Provider dashboard → Update Render |

### Security Audit Log Review
```bash
# Daily review (automate via cron/scheduled task)
psql $DATABASE_URL -c "
  SELECT event_type, outcome, count(*) 
  FROM security_audit_logs 
  WHERE created_at > NOW() - INTERVAL '24 hours' 
  GROUP BY event_type, outcome 
  ORDER BY count(*) DESC;
"

# Alert on: auth.login.failed > 100/day, authz.csrf_failed > 10/day, authz.privacy_admin_denied > 0
```

### Vulnerability Scanning
```bash
# Monthly (CI runs on every PR, but schedule full scan)
# Frontend
cd frontend && npm audit --audit-level=high

# Backend (in container)
docker run --rm -v $(pwd)/backend:/app python:3.12-slim bash -c "cd /app && pip-audit"

# Secret scan
gitleaks detect --source . --verbose
```

---

## 9. Maintenance Windows

### Scheduled Maintenance
| Task | Frequency | Window | Downtime |
|---|---|---|---|
| Dependency Updates | Monthly | Sunday 02:00-04:00 IST | Rolling deploy |
| Database Vacuum/Analyze | Weekly | Sunday 03:00 IST | None (autovacuum) |
| Backup Verification | Monthly | First Sunday | None |
| Secret Rotation | Annual | Planned | Rolling deploy |
| Security Scan | Monthly | Automated CI | None |

### Emergency Maintenance
- **Criteria:** SEV-1/SEV-2 incident requiring immediate fix
- **Approval:** Incident commander + owner
- **Communication:** Status page update within 15 minutes

---

## 10. Contacts & Escalation

### Internal
| Role | Name | Contact | Backup |
|---|---|---|---|
| Owner / Primary On-Call | [REDACTED] | [REDACTED] | [REDACTED] |
| Security Lead | [REDACTED] | [REDACTED] | [REDACTED] |
| Database Admin | [REDACTED] | [REDACTED] | [REDACTED] |

### External Providers
| Provider | Support Channel | Account |
|---|---|---|
| Render | Dashboard → Support / status.render.com | smartspend-org |
| Netlify | Dashboard → Support / status.netlify.com | smartspend-org |
| Neon/PostgreSQL | Dashboard → Support / status.neon.tech | smartspend-prod |
| Redis/Valkey | Render Dashboard / Provider status | smartspend-prod |
| Email (Resend/SMTP) | Provider dashboard / API | smartspend-prod |

### Regulatory
| Authority | Contact | Trigger |
|---|---|---|
| DPDP (India) | MeitY / Data Protection Board | Confirmed data breach (72 hours) |
| CERT-In | cert-in.org.in | Cybersecurity incident |

---

## Appendix: Useful Queries

### Active Sessions (via token_version)
```sql
SELECT id, email, token_version, last_login 
FROM users 
WHERE token_version > 0 
ORDER BY id;
```

### Recent Failed Logins
```sql
SELECT * FROM security_audit_logs 
WHERE event_type = 'auth.login.failed' 
AND created_at > NOW() - INTERVAL '24 hours'
ORDER BY created_at DESC;
```

### Privacy Request Queue
```sql
SELECT pr.id, u.email, pr.request_type, pr.status, pr.created_at
FROM privacy_requests pr
JOIN users u ON u.id = pr.user_id
WHERE pr.status IN ('submitted', 'acknowledged', 'under_review')
ORDER BY pr.created_at;
```

### Outbox Status
```sql
SELECT status, count(*), max(attempts) as max_attempts
FROM notification_outbox
GROUP BY status;
```

### Rate Limit Keys (Redis)
```bash
redis-cli -u $REDIS_URL KEYS "smartspend:ratelimit:*" | head -20
redis-cli -u $REDIS_URL GET "smartspend:ratelimit:login-ip:<hash>"
```

---

**Document Control:** This runbook should be reviewed quarterly and updated after every incident postmortem.  
**Classification:** CONFIDENTIAL — Internal Operations