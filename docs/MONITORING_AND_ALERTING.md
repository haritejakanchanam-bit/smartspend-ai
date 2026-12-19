# SmartSpend AI Monitoring and Alerting

## Overview

This document describes the monitoring system, health endpoints, alert conditions, deduplication mechanism, recovery notifications, and email retry behavior for SmartSpend AI.

## Health Endpoints

### `/health/live` - Liveness Probe
```http
GET /health/live
```
**Response**: `{"status": "alive"}`
- Always returns 200 OK
- Does NOT check external dependencies
- Used by orchestration to detect process crashes
- **Never fails** unless process is dead

### `/health/ready` - Readiness Probe
```http
GET /health/ready
```
**Response (Healthy)**:
```json
{
  "status": "ready",
  "database": "connected",
  "redis": "connected",
  "rate_limiter": "ready",
  "outbox_encryption": "configured"
}
```
**Response (Unhealthy)**:
```http
HTTP 503
{
  "status": "not_ready",
  "checks": {
    "database": {"status": "unavailable", "latency_ms": 50.2, "error": "connection timeout"},
    "redis": {"status": "connected", "latency_ms": 12.1},
    ...
  }
}
```
- Checks ALL required dependencies for serving requests
- Returns 503 if any critical dependency unavailable
- Used by load balancers to route traffic

### `/health/detail` - Detailed Health
```http
GET /health/detail
```
**Response**:
```json
{
  "status": "ready",
  "checks": {
    "database": {"status": "connected", "latency_ms": 15.3, "error": null},
    "redis": {"status": "connected", "latency_ms": 8.7, "error": null},
    "rate_limiter": {"status": "ready", "error": null},
    "outbox_encryption": {"status": "configured", "error": null}
  },
  "timestamp": "2024-01-20T10:00:00Z"
}
```
- Includes latency measurements
- No sensitive data exposed
- For debugging and dashboards

## Monitoring Schedule

### GitHub Actions Workflow
- **File**: `.github/workflows/monitoring.yml`
- **Schedule**: Hourly at minute 0 (`0 * * * *`)
- **Concurrency**: Single run, queue if busy (`cancel-in-progress: false`)
- **Timeout**: 5 minutes
- **Permissions**: `contents: read` only

### Workflow Steps
1. Checkout repository (shallow)
2. Setup Python 3.12, install dependencies
3. Validate required secrets
4. Run comprehensive health check
5. Evaluate alert conditions
6. Dispatch alerts (with deduplication)
7. Check for recovery notifications
8. Exit with error if critical/high alerts or dispatch failures

### Required Secrets for Monitoring
| Secret | Purpose |
|--------|---------|
| `DATABASE_URL` | PostgreSQL connection |
| `REDIS_URL` | Redis connection (Upstash) |
| `JWT_SECRET_KEY` | JWT signing |
| `OUTBOX_ENCRYPTION_KEY` | Notification encryption |
| `EMAIL_PROVIDER` | smtp or resend |
| `EMAIL_API_KEY` | Resend API key or SMTP password |
| `EMAIL_SENDER` | From address |
| `PRIVACY_CONTACT_EMAIL` | Fallback alert recipient |
| `ALERT_EMAIL` | Primary alert recipient |
| `FRONTEND_ORIGINS` | CORS validation |

## Alert Conditions

### Alert Severities
| Severity | Use Case | Escalation |
|----------|----------|-----------|
| CRITICAL | Service unavailable, data loss risk | Immediate |
| HIGH | Degraded performance, backup stale | Within 1 hour |
| MEDIUM | Queue backlog, delayed processing | Within 4 hours |
| INFO | Informational, recovery notices | No escalation |

### Health Check Alerts
| Component | Unavailable | Error | Not Configured (Prod) |
|-----------|-------------|-------|----------------------|
| database | CRITICAL | CRITICAL | - |
| redis | CRITICAL | CRITICAL | HIGH |
| rate_limiter | HIGH | HIGH | - |
| outbox_encryption | HIGH | HIGH | - |

### Backup Alerts
| Condition | Severity | Title |
|-----------|----------|-------|
| Backup job failed | CRITICAL | Database Backup Failed |
| Encryption not applied | CRITICAL | Backup Encryption Failed |
| R2 upload failed | CRITICAL | Backup R2 Upload Failed |
| Integrity verification failed | CRITICAL | Backup Integrity Verification Failed |
| Backup > 8 days old | HIGH | Backup Stale |

### Outbox Alerts
| Condition | Severity | Title |
|-----------|----------|-------|
| Failed messages > 0 | HIGH | Email Outbox Has Permanently Failed Messages |
| Blocked messages > 0 | MEDIUM | Email Outbox Has Blocked Messages |
| Oldest pending > 1 hour | MEDIUM | Email Outbox Processing Delayed |
| Queue backlog > 100 | MEDIUM | Email Outbox Queue Backlog |

## Alert Deduplication

### Mechanism
Three-tier fallback for durability:

1. **Redis (Primary)**: `SETNX` with 30-min TTL
   - Key: `smartspend:alerts:cooldown:{fingerprint}`
   - Atomic, fast, survives process restarts

2. **PostgreSQL (Fallback)**: Advisory lock + upsert
   - Tables: `alert_cooldowns`, `alert_states`
   - Lock: `pg_advisory_xact_lock(hashtext(fingerprint))`
   - Durable, survives Redis outage

3. **In-Memory (Last Resort)**: Process-local dict
   - Not durable across restarts
   - Warning logged when used

### Fingerprint Generation
```python
def _alert_fingerprint(alert):
    # Stable, non-sensitive identity
    parts = [component, severity, title]
    # Only safe structural keys from details
    safe_keys = {"check_name", "status", "error_type"}
    for key in sorted(safe_keys):
        if key in details:
            parts.append(f"{key}={details[key]}")
    return sha256("|".join(parts)).hexdigest()[:32]
```

### Cooldown Behavior
- **Duration**: 30 minutes (2x monitoring interval)
- **Suppression**: Duplicate alerts within cooldown return `False` (not dispatched)
- **Recovery detection**: Existing state checked before suppression

### Concurrent Dispatch Safety
- **Redis**: `SET NX` (set if not exists) - atomic
- **PostgreSQL**: `pg_advisory_xact_lock` - serializes concurrent checks
- **Race condition**: Only one dispatch per fingerprint per cooldown window

## Recovery Notifications

### When Dispatched
- Health check transitions from unhealthy → healthy
- Only if alert was previously active (state exists)
- Exactly once per alert condition resolution

### Mechanism
Same three-tier as deduplication:
1. Redis: `SETNX` on `smartspend:alerts:recovery:{fingerprint}`
2. PostgreSQL: `recovery_sent` flag in `alert_states`
3. In-memory: Not supported (requires durable state)

### Recovery Email Format
```
Subject: [SmartSpend AI Recovery] CRITICAL: Database Unhealthy
Body:
SmartSpend AI Recovery — CRITICAL
Component: database
Time: 2024-01-20T10:15:00Z
Previously: Database health check failed: connection timeout
Status: Condition resolved - alert cleared

This is an automated monitoring recovery notification.
Check application logs and GitHub Actions for more context.
```

### Exactly-Once Guarantee
- Recovery key set atomically with check
- If key exists → already sent → suppress
- Survives process restarts (Redis/PostgreSQL)

## Email Crash/Retry Testing

### Delivery Guarantees
**At-least-once delivery** (no provider idempotency assumed):

```
Provider accepts → App crashes → Message not marked delivered → Retry → Possible duplicate
```

### Outbox Retry Behavior
| Attempt | Delay | Max |
|---------|-------|-----|
| 1 | Immediate | - |
| 2 | 2 min | - |
| 3 | 4 min | - |
| 4 | 8 min | - |
| 5 | 16 min | 60 min cap |

- **Max attempts**: 5 (then `status: "failed"`)
- **Stuck recovery**: `status: "sending"` + `locked_at > 15 min` → reset to pending
- **Idempotency**: `idempotency_key` prevents duplicate queueing

### Crash Scenarios Tested
1. **Provider unavailable**: Retries with backoff, marks failed after 5 attempts
2. **Invalid credentials**: Marks `blocked_configuration` immediately (no retry)
3. **Timeout**: Retries
4. **App crash after provider accept**: Message remains `sending`, recovered by stuck recovery on next run
5. **Duplicate processing**: `SELECT FOR UPDATE SKIP LOCKED` prevents

### Known Limitations
- **No provider idempotency**: Resend/SMTP may accept duplicate
- **At-least-once**: Duplicates possible if crash between provider accept and DB commit
- **Mitigation**: Idempotency keys in outbox, short retry window

## Troubleshooting

### Alert Not Received
1. Check GitHub Actions workflow run logs
2. Verify `ALERT_EMAIL` / `PRIVACY_CONTACT_EMAIL` secrets
3. Check email provider (Resend/SMTP) dashboard
4. Check spam folder
5. Verify deduplication not suppressing (wait 30 min or clear state)

### Clear Alert State (Manual)
```bash
cd backend
python -c "
import os
os.environ['DATABASE_URL'] = '...'
os.environ['APP_ENV'] = 'test'
from app.monitoring import Alert, AlertSeverity, clear_alert_state
alert = Alert(severity=AlertSeverity.CRITICAL, title='Database Unhealthy', message='...', component='database')
cleared = clear_alert_state(alert)
print(f'Cleared: {cleared}')
"
```

### Health Check Debugging
```bash
# Run health check manually
cd backend
python -c "
import os
os.environ['DATABASE_URL'] = '...'
os.environ['REDIS_URL'] = '...'
from app.monitoring import get_comprehensive_health
import json
print(json.dumps(get_comprehensive_health(), indent=2, default=str))
"
```

### Alert Evaluation Debugging
```bash
# Test alert evaluation
cd backend
python -c "
from app.monitoring import evaluate_health_alerts, evaluate_backup_alerts, evaluate_outbox_alerts
health = {'checks': {'database': {'status': 'unavailable', 'error': 'timeout'}, ...}}
alerts = evaluate_health_alerts(health)
for a in alerts: print(f'{a.severity.value.upper()}: {a.title}')
"
```

## Monitoring Workflow Configuration

### YAML Validation
```bash
# Check syntax
yamllint .github/workflows/monitoring.yml

# Dry-run with act (local GitHub Actions runner)
act -j health-monitoring -W .github/workflows/monitoring.yml
```

### Customization Points
| Change | File | Note |
|--------|------|------|
| Schedule | `.github/workflows/monitoring.yml` | Keep hourly for free tier |
| Cooldown | `backend/app/monitoring.py` | `_ALERT_COOLDOWN_SECONDS = 1800` |
| Recovery TTL | `backend/app/monitoring.py` | `_ALERT_RECOVERY_TTL_SECONDS = 3600` |
| Alert email | GitHub Secret `ALERT_EMAIL` | Or `PRIVACY_CONTACT_EMAIL` |
| Health checks | `backend/app/monitoring.py` | Add to `get_comprehensive_health()` |

## SLOs and Thresholds

| Metric | Target | Alert Threshold |
|--------|--------|-----------------|
| DB latency | < 50ms | > 500ms |
| Redis latency | < 20ms | > 200ms |
| API latency (p95) | < 200ms | > 1s |
| Backup age | < 8 days | > 8 days (HIGH) |
| Outbox queue | < 100 | > 100 (MEDIUM) |
| Failed emails | 0 | > 0 (HIGH) |