# SmartSpend AI Security Operations

## Secrets Management

### Secret Inventory
| Secret | Purpose | Rotation | Storage |
|--------|---------|----------|---------|
| `JWT_SECRET_KEY` | JWT signing (HS256) | 90 days | GitHub Secrets |
| `BACKUP_ENCRYPTION_KEY` | AES-256-GCM backups | 180 days | GitHub Secrets |
| `OUTBOX_ENCRYPTION_KEY` | Fernet notification payloads | 180 days | GitHub Secrets |
| `MFA_ENCRYPTION_KEY` | TOTP secrets at rest | 180 days | GitHub Secrets |
| `CLOUDFLARE_R2_*` | R2 backup storage | 90 days | GitHub Secrets |
| `DATABASE_URL` | PostgreSQL connection | 90 days | GitHub Secrets |
| `REDIS_URL` | Upstash Redis | 90 days | GitHub Secrets |
| `EMAIL_API_KEY` | Resend/SMTP | 90 days | GitHub Secrets |
| `SMTP_PASSWORD` | SMTP authentication | 90 days | GitHub Secrets |

### Secret Handling Rules
1. **Never** commit secrets to repository (`.gitignore` covers `.env*`, `*.key`, `*.pem`)
2. **Never** log secrets (all logging redacts passwords/tokens)
3. **Never** pass secrets via command line (use environment variables)
4. **Always** use GitHub Secrets for CI/CD
5. **Rotate** on schedule or after suspected compromise
6. **Backup** encryption key separately (password manager, Vault)

### Rotation Procedure
```bash
# 1. Generate new secret
python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"

# 2. Add to GitHub Secrets with _NEW suffix
# 3. Deploy/test with new secret
# 4. Switch in GitHub Secrets (atomic rename)
# 5. Verify all workflows use new secret
# 6. Remove old secret after grace period
```

## Encryption

### Backup Encryption (AES-256-GCM)
- **Algorithm**: AES-256-GCM (authenticated encryption)
- **Format**: SSEB v1 (SmartSpend Encrypted Backup)
- **Key**: `BACKUP_ENCRYPTION_KEY` (32 bytes Base64)
- **Nonce**: 12 random bytes per backup
- **AAD**: Backup ID (first 16 bytes UTF-8)
- **Tag**: 16-byte GCM authentication tag

### Notification Encryption (Fernet)
- **Algorithm**: Fernet (AES-128-GCM + HMAC)
- **Key**: `OUTBOX_ENCRYPTION_KEY` (32 bytes Base64)
- **Payload**: JSON with subject, body, html_body
- **Storage**: Encrypted in `notification_outbox.encrypted_payload`

### MFA Secret Encryption
- **Algorithm**: AES-256-GCM (via `cryptography.fernet`)
- **Key**: `MFA_ENCRYPTION_KEY`
- **Purpose**: TOTP secrets at rest

### Key Derivation (If Needed)
```python
# PBKDF2-HMAC-SHA256 (100,000 iterations)
kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=100000)
key = kdf.derive(password.encode())

# Scrypt (alternative)
kdf = Scrypt(algorithm=hashes.SHA256(), length=32, salt=salt, n=16384, r=8, p=1)
```

## Access Permissions

### GitHub Actions
| Workflow | Permissions | Scope |
|----------|-------------|-------|
| `ci.yml` | `contents: read` | Source only |
| `database-backup.yml` | `contents: read` | Source + secrets |
| `monitoring.yml` | `contents: read` | Source + secrets |
| `outbox-processor.yml` | `contents: read` | Source + secrets |

### Cloudflare R2
- **Bucket Policy**: Private (no public access)
- **Credentials**: Write-only for backup workflow
  - `ListBucket` on `backups/`
  - `PutObject` on `backups/*`
  - `GetObject` on `backups/*` (for verification)
  - **NO** `DeleteObject`, `PutObject` outside `backups/`
- **Retention Credentials**: Read + Delete on `backups/*` only

### Supabase PostgreSQL
- **Connection**: Direct (port 5432) with TLS
- **User**: Application user (not postgres superuser)
- **Privileges**: SELECT, INSERT, UPDATE, DELETE on application tables
- **No**: DDL, SUPERUSER, REPLICATION

### Upstash Redis
- **TLS**: Required (`rediss://`)
- **Database**: Single database (0)
- **Eviction**: `allkeys-lru` (default)
- **Max Memory**: 256 MB (free tier)

## Database Security

### Connection Security
- **TLS**: Required (`sslmode=require` or stronger)
- **Pooler Rejection**: Supabase transaction pooler (port 6543) blocked
- **Pool Size**: 2 connections, max overflow 3
- **Recycle**: 30 minutes (below Supabase idle timeout)

### Row-Level Security
- All tables have `user_id` foreign key to `users(id)`
- Application enforces `WHERE user_id = current_user_id`
- No shared tables between users
- Migrations add `user_id` with `ON DELETE CASCADE`

### SQL Injection Prevention
- **ORM**: SQLAlchemy 2.0 with parameterized queries
- **Raw SQL**: Only in migrations (reviewed, static)
- **No**: Dynamic query construction from user input

### Audit Logging
- **Table**: `security_audit_logs`
- **Events**: Auth, authz, privacy, config changes
- **Fields**: event_type, outcome, ip_address, resource, user_id (nullable), timestamp
- **No**: Passwords, tokens, PII in logs

## R2 Security

### Bucket Configuration
- **Public Access**: Blocked
- **Versioning**: Disabled (cost optimization)
- **Lifecycle**: None (managed by retention script)
- **CORS**: Not configured (no browser direct access)

### Credential Scope
```json
{
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:ListBucket",
        "s3:GetObject",
        "s3:PutObject"
      ],
      "Resource": [
        "arn:aws:s3:::bucket",
        "arn:aws:s3:::bucket/backups/*"
      ],
      "Condition": {
        "StringEquals": {
          "s3:prefix": "backups/"
        }
      }
    }
  ]
}
```

### Encryption at Rest
- **R2 Default**: SSE (AES-256) managed by Cloudflare
- **Application Layer**: AES-256-GCM before upload (defense in depth)
- **Key Management**: Application-controlled, not R2-managed

## Authentication

### JWT Tokens
- **Algorithm**: HS256 (configurable to RS256)
- **Access Token**: 60 minutes
- **Claims**: `sub` (user_id), `exp`, `iat`, `type: "access"`
- **Storage**: HttpOnly cookie (not localStorage)

### Cookie Configuration
| Environment | Secure | SameSite | Host-Only | Path |
|-------------|--------|----------|-----------|------|
| Development | false | Lax | false | / |
| Staging | true | None | true | / |
| Production | true | None | true | / |

### CSRF Protection
- **Pattern**: Double-submit cookie
- **Cookie**: `csrf_token` (HttpOnly, Secure, SameSite=Lax/None)
- **Header**: `X-CSRF-Token` required on unsafe methods
- **Validation**: HMAC-SHA256 of session ID + timestamp
- **Scope**: All unsafe methods + auth endpoints

### Password Security
- **Hash**: bcrypt (cost=12)
- **Min Length**: 8 characters
- **Breach Check**: Not implemented (future: HaveIBeenPwned API)
- **Reset**: Time-limited (30 min), single-use tokens

### MFA (TOTP)
- **Standard**: RFC 6238 (SHA-1, 30-second window)
- **Enrollment**: QR code + manual entry
- **Recovery Codes**: 8 codes, bcrypt-hashed, single-use
- **Backup**: Encrypted at rest with `MFA_ENCRYPTION_KEY`

## Rate Limiting

### Architecture
- **Backend**: Redis (Upstash) atomic operations
- **Algorithm**: Sliding window with `INCR` + `EXPIRE`
- **Fail-Closed**: Service refuses to start without Redis in staging/prod
- **No Local Fallback**: Prevents bypass under Redis outage

### Limits
| Endpoint | Limit | Window | Key |
|----------|-------|--------|-----|
| Auth (login/register) | 10 | 1 min | IP |
| Auth (per account) | 5 | 1 min | normalized_email |
| Signup (per account) | 5 | 1 hour | normalized_email |
| Password reset | 5 | 1 hour | normalized_email |
| Account recovery | 5 | 1 hour | normalized_email |
| Privacy requests | 10 | 1 hour | user_id |

### Key Derivation
- **Email**: Lowercase, trim, no subaddressing (`+` suffix removed)
- **IP**: `X-Forwarded-For` (if trusted proxy) else direct
- **Prefix**: `ratelimit:{identifier}:{window_seconds}`

## CORS

### Configuration
- **Source**: `FRONTEND_ORIGINS` environment variable
- **Format**: Comma-separated exact origins
- **Validation**: No wildcards, no trailing slashes, HTTPS in prod
- **Methods**: GET, POST, PUT, PATCH, DELETE, OPTIONS
- **Headers**: Authorization, Content-Type, X-CSRF-Token, X-MFA-Code
- **Credentials**: true

### Example
```bash
# Development
FRONTEND_ORIGINS=http://localhost:5173,http://127.0.0.1:5173

# Staging/Production
FRONTEND_ORIGINS=https://app-staging.smartspend.ai,https://app.smartspend.ai
```

## Content Security Policy

### Headers (Applied via Middleware)
```
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'
```

### Per-Route Cache-Control
- Auth/Privacy/Transactions: `no-store`
- Static assets: Browser default (Vite handles hashing)

## Incident Response

### Severity Levels
| Level | Response Time | Examples |
|-------|---------------|----------|
| P0 (Critical) | 15 min | Data breach, service down, backup failure |
| P1 (High) | 1 hour | Auth broken, rate limiter down, backup stale |
| P2 (Medium) | 4 hours | Email delays, non-critical alert |
| P3 (Low) | 24 hours | Cosmetic, documentation |

### Response Procedures

#### P0: Data Breach Suspected
1. **Immediate**: Rotate all secrets (JWT, encryption keys, DB password)
2. **Assess**: Check audit logs for unauthorized access
3. **Contain**: Revoke all sessions, force re-auth
4. **Notify**: Privacy contact, users if required (GDPR/DPDP 72h)
5. **Investigate**: Root cause, scope, timeline
6. **Remediate**: Patch vulnerability, verify fix
7. **Document**: Incident report, timeline, lessons learned

#### P1: Service Unavailable
1. **Check**: GitHub Actions, Render, Supabase status pages
2. **Diagnose**: Health endpoint, logs, metrics
3. **Mitigate**: Restart service, scale, failover
4. **Communicate**: Status page, alert recipients
5. **Resolve**: Fix root cause, deploy
6. **Postmortem**: Within 48 hours

#### Backup Failure (P1)
1. **Alert**: Monitoring workflow dispatches CRITICAL
2. **Check**: GitHub Actions run logs
3. **Common**: pg_dump connection, encryption key, R2 credentials
4. **Retry**: Manual workflow dispatch
5. **Escalate**: If >24h without backup

### Communication Channels
- **Internal**: GitHub Issues (private repo)
- **Alerts**: Email to `ALERT_EMAIL` / `PRIVACY_CONTACT_EMAIL`
- **Status**: GitHub Actions workflow run pages
- **Users**: In-app notification (if implemented), email

## Credential Rotation

### Schedule
| Credential | Frequency | Trigger |
|------------|-----------|---------|
| JWT_SECRET_KEY | 90 days | Calendar |
| BACKUP_ENCRYPTION_KEY | 180 days | Calendar |
| OUTBOX_ENCRYPTION_KEY | 180 days | Calendar |
| MFA_ENCRYPTION_KEY | 180 days | Calendar |
| R2 Credentials | 90 days | Calendar |
| Database Password | 90 days | Calendar |
| Redis Password | 90 days | Calendar |
| Email API Key | 90 days | Calendar |
| Any Compromise | Immediate | Incident |

### Rotation Checklist
- [ ] Generate new credential
- [ ] Add to GitHub Secrets (with `_NEW` suffix)
- [ ] Test in staging
- [ ] Switch in GitHub Secrets (atomic)
- [ ] Verify all workflows pass
- [ ] Update documentation/runbooks
- [ ] Remove old credential after grace period
- [ ] Record rotation in security log

## Vulnerability Management

### Scanning
- **Python**: `pip-audit` in CI (weekly)
- **Node.js**: `npm audit --audit-level=high` in CI
- **Container**: Not applicable (Render managed)
- **Secrets**: `gitleaks` in CI (every push)

### Dependency Policy
- **Pin**: Exact versions in `requirements.txt` / `package-lock.json`
- **Update**: Monthly review, security patches prioritized
- **Audit**: Fail CI on HIGH/CRITICAL vulnerabilities
- **Exceptions**: Documented with expiry date

### Current Known Issues
- **Pillow 12.3.0**: Multiple CVEs (fix: upgrade to 13.0.0 when compatible)
- **Monitor**: `pip-audit` output for new findings

## Compliance

### GDPR / DPDP (India)
- **Data Export**: `/privacy/export` (CSV, JSON)
- **Data Erasure**: `/privacy/erase` (cascading delete)
- **Consent**: Granular, withdrawable, logged
- **Retention**: Configurable, default 7 years financial
- **DPO**: Privacy contact email configured

### Security Standards
- **OWASP Top 10**: Addressed via design
- **Encryption**: AES-256-GCM (data at rest), TLS 1.2+ (in transit)
- **Authentication**: MFA optional, strong password policy
- **Authorization**: User-scoped, no horizontal privilege escalation
- **Logging**: No PII, structured, tamper-evident (append-only)

## Security Contacts

| Role | Contact | Responsibility |
|------|---------|----------------|
| Security Lead | `security@smartspend.ai` | Incident coordination |
| Privacy Officer | `privacy@smartspend.ai` | GDPR/DPDP, data requests |
| Infrastructure | `infra@smartspend.ai` | Credentials, rotation, access |
| On-Call | `oncall@smartspend.ai` | P0/P1 response |

---

*Last Updated: 2024-12-14*
*Review Quarterly or After Incidents*