# SmartSpend AI Backup Operations Runbook

## Overview

This runbook covers all backup operations for SmartSpend AI, including automated backups, manual triggers, encryption behavior, R2 verification, troubleshooting, and key rotation.

## How Automatic Backups Run

### Schedule
- **Frequency**: Weekly on Sundays at 02:00 UTC
- **Workflow**: `.github/workflows/database-backup.yml`
- **Runner**: GitHub Actions ubuntu-latest (2,000 min/month free tier)

### Pipeline Steps
1. **Checkout** repository (full history)
2. **Setup** Python 3.12, install PostgreSQL client
3. **Validate** all required secrets present
4. **Execute** `pg_dump` (custom format, TLS required)
5. **Verify** archive integrity (`pg_restore -l` + SHA-256)
6. **Encrypt** with AES-256-GCM (mandatory, fails closed)
7. **Cleanup** plaintext dump immediately
8. **Upload** encrypted `.enc` file to Cloudflare R2
9. **Verify** remote object (size + download + SHA-256 match)
10. **Evaluate** monitoring alerts (backup status, encryption, R2 upload, integrity, staleness)
11. **Publish** success/failure summary

### Environment Variables Required
| Variable | Source | Purpose |
|----------|--------|---------|
| `DATABASE_URL` | GitHub Secret | PostgreSQL connection (TLS required) |
| `BACKUP_ENCRYPTION_KEY` | GitHub Secret | 32-byte Base64 key for AES-256-GCM |
| `CLOUDFLARE_R2_ACCOUNT_ID` | GitHub Secret | R2 account identifier |
| `CLOUDFLARE_R2_BUCKET` | GitHub Secret | R2 bucket name |
| `CLOUDFLARE_R2_ACCESS_KEY_ID` | GitHub Secret | R2 write access key |
| `CLOUDFLARE_R2_SECRET_ACCESS_KEY` | GitHub Secret | R2 write secret key |

## How to Trigger a Manual Backup

### Via GitHub Actions UI
1. Navigate to **Actions** → **SmartSpend AI Database Backup**
2. Click **Run workflow**
3. Optional: Provide custom `backup_id` (auto-generated if omitted)
4. Click **Run workflow**

### Via GitHub CLI
```bash
gh workflow run database-backup.yml -f backup_id=smartspend_manual_20240115
```

### Locally (Development Only)
```bash
cd backend
export DATABASE_URL="postgresql://user:pass@host:5432/db?sslmode=require"
export BACKUP_ENCRYPTION_KEY="<base64-32-byte-key>"
python -m scripts.backup_database --output-dir backups
```

## Encryption Behavior

### Mandatory Encryption
- **Algorithm**: AES-256-GCM
- **Format**: SSEB v1 (SmartSpend Encrypted Backup)
- **Key Management**: `BACKUP_ENCRYPTION_KEY` environment variable (Base64-encoded 32 bytes)
- **Failure Mode**: Any encryption failure terminates the backup (no plaintext fallback)

### Encryption Format (SSEB v1)
```
Bytes 0-3:     Magic header "SSEB"
Bytes 4-5:     Version (uint16 BE) = 1
Bytes 6-21:    Backup ID (UTF-8, padded/truncated to 16 bytes)
Bytes 22-33:   Nonce (12 random bytes)
Bytes 34-:     Ciphertext + 16-byte GCM authentication tag
```

### Key Derivation
- **Source**: `BACKUP_ENCRYPTION_KEY` (Base64) → decoded to 32 raw bytes
- **Validation**: Must be exactly 32 bytes, valid Base64
- **Rotation**: See "How to Rotate Keys Safely" below

### What Happens If Key Is Missing
```
ERROR: Encryption key environment variable 'BACKUP_ENCRYPTION_KEY' is not set.
Generate a key using: os.urandom(32) and store it securely.
Backup FAILED - encryption is mandatory.
```

## R2 Upload Verification

### Upload Process
1. Generate unique object key: `backups/{backup_id}/{timestamp}_{random_hex}.enc`
2. Upload via HTTPS (TLS enforced, `verify=True`)
3. Post-upload `HEAD` request to verify:
   - Object exists
   - Size matches local file
   - Object key matches expected

### Integrity Verification
1. **Download** uploaded object to temporary location
2. **Verify** encrypted format (magic, version, backup_id)
3. **Compare** SHA-256 of downloaded file with local SHA-256
4. **Compare** file sizes
5. **Log** verification result (success/warning)

### Failure Handling
- Download/verify failure doesn't mark upload as failed
- Warning logged for investigation
- Upload metadata still recorded with `status: "completed"`

## How to Inspect Backup Status

### GitHub Actions Logs
- Each run shows: backup ID, timestamps, file sizes, SHA-256, R2 object key
- Success: `✅ SmartSpend AI Database Backup — SUCCESS`
- Failure: `❌ SmartSpend AI Database Backup — FAILED` with troubleshooting hints

### Local Verification (if backup file available)
```bash
# Verify encrypted backup format
cd backend
python -m scripts.r2_uploader --mode verify --encrypted backups/backup.enc --backup-id <id>

# Decrypt and verify (requires BACKUP_ENCRYPTION_KEY)
python -m scripts.encryption --mode decrypt --encrypted backups/backup.enc --plaintext backup.dump
```

### R2 Console
1. Log into Cloudflare Dashboard
2. Navigate to **R2** → **Buckets** → your bucket
3. Browse `backups/` prefix
4. Check object metadata: `uploaded-at`, size, etag

### Monitoring Alerts
Alerts are evaluated after each backup and dispatched via email:
- **CRITICAL**: Backup failed, encryption failed, R2 upload failed, integrity failed
- **HIGH**: Backup stale (>8 days since last success)

## How to Troubleshoot Failures

### Common Failure Points

| Step | Error | Resolution |
|------|-------|------------|
| pg_dump | `connection failed` | Check DATABASE_URL, TLS, network, Supabase status |
| pg_dump | `Supabase Transaction Pooler` | Use direct connection (port 5432), not pooler (6543) |
| Encryption | `key not valid Base64` | Regenerate key: `base64.b64encode(os.urandom(32)).decode()` |
| Encryption | `key wrong length` | Must be 32 bytes (44 chars Base64 with padding) |
| R2 Upload | `Access Denied` | Check credentials, bucket policy, write scope |
| R2 Upload | `Bucket not found` | Verify bucket name and account ID |
| Verification | `SHA-256 mismatch` | Re-download, compare, check for corruption |
| Verification | `size mismatch` | Upload may be incomplete, retry |

### Debugging Commands
```bash
# Test pg_dump connectivity
pg_dump "postgresql://user:pass@host:5432/db?sslmode=require" --version

# Test R2 credentials
python -c "
import boto3, os
s3 = boto3.client('s3',
    endpoint_url=f'https://{os.getenv(CLOUDFLARE_R2_ACCOUNT_ID)}.r2.cloudflarestorage.com',
    aws_access_key_id=os.getenv('CLOUDFLARE_R2_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('CLOUDFLARE_R2_SECRET_ACCESS_KEY'))
s3.head_bucket(Bucket=os.getenv('CLOUDFLARE_R2_BUCKET'))
print('R2 connection OK')
"

# Test encryption key
python -c "
import base64, os
key = base64.b64decode(os.getenv('BACKUP_ENCRYPTION_KEY'))
print(f'Key length: {len(key)} bytes (expected 32)')
"
```

## How to Rotate Keys Safely

### Prerequisites
- **Original key must be recoverable** — never rotate if original key is lost
- Plan rotation during low-activity period
- Test restore with old key before destroying it

### Rotation Procedure

1. **Generate new key**:
   ```bash
   python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"
   ```

2. **Add new key as `BACKUP_ENCRYPTION_KEY_NEW`** in GitHub Secrets (don't replace yet)

3. **Create test backup with new key** (manual workflow dispatch)

4. **Verify test restore** with new key:
   ```bash
   # Restore using new key
   export BACKUP_ENCRYPTION_KEY=<new_key>
   python -m scripts.restore_database --backup-source local --encrypted-backup-path test.enc --confirm
   ```

5. **Switch keys in GitHub Secrets**:
   - Rename `BACKUP_ENCRYPTION_KEY` → `BACKUP_ENCRYPTION_KEY_OLD`
   - Rename `BACKUP_ENCRYPTION_KEY_NEW` → `BACKUP_ENCRYPTION_KEY`

6. **Verify next scheduled backup** uses new key (check logs)

7. **Retire old key** after confirming:
   - At least one successful backup with new key
   - At least one successful restore test with new key
   - All existing backups are still restorable (test a sample)

### Emergency Key Recovery
If `BACKUP_ENCRYPTION_KEY` is lost:
- **All existing backups become unrecoverable**
- **STOP** — do not generate replacement key
- Contact infrastructure owner to recover from secure storage (password manager, Vault, etc.)
- If truly lost: document as data loss incident, rotate to new key for future backups only

## How to Preserve Old Backups

### Automatic Retention
The retention system (`.github/workflows/retention.yml` or manual) preserves:
- Daily: 7 days
- Weekly: 4 weeks
- Monthly: 3 months
- **Always**: Latest verified backup (global preservation invariant)

### Manual Preservation
To preserve specific backups beyond retention:
1. **Copy to different prefix** in R2:
   ```bash
   # Using AWS CLI with R2 endpoint
   aws s3 cp s3://bucket/backups/old_id/file.enc s3://bucket/archives/old_id/file.enc \
       --endpoint-url https://<account>.r2.cloudflarestorage.com
   ```

2. **Or download and store locally**:
   ```bash
   python -m scripts.r2_uploader --mode download --encrypted backups/old_id/file.enc
   ```

3. **Document** preserved backups in a maintenance log with:
   - Backup ID
   - Preservation reason
   - Expiration date (if any)
   - Responsible person

## Quick Reference

### Key Commands
```bash
# Create backup (local)
python -m scripts.backup_database --output-dir backups

# Encrypt backup
python -m scripts.encryption --mode encrypt --plaintext backup.dump --encrypted backup.enc --backup-id <id>

# Upload to R2
python -m scripts.r2_uploader --mode full --encrypted backup.enc

# Full workflow
python -m scripts.r2_uploader --mode full --encrypted backup.enc --backup-id <id> --output-meta meta.json

# Restore (local, requires empty target DB)
python -m scripts.restore_database --backup-source local --encrypted-backup-path backup.enc \
    --target-database-url postgresql://user:pass@localhost:5432/restore_test \
    --expected-backup-id <id> --expected-sha256 <sha256> --confirm
```

### Critical Files
- `backend/scripts/backup_database.py` — pg_dump + encryption
- `backend/scripts/encryption.py` — AES-256-GCM encrypt/decrypt
- `backend/scripts/r2_uploader.py` — R2 upload + verification
- `backend/scripts/restore_database.py` — Decrypt + pg_restore + verify
- `backend/scripts/retention.py` — Retention policy enforcement
- `.github/workflows/database-backup.yml` — Automated backup schedule
- `.github/workflows/monitoring.yml` — Post-backup alert evaluation

### Secrets Checklist
- [ ] `DATABASE_URL` (PostgreSQL + TLS)
- [ ] `BACKUP_ENCRYPTION_KEY` (32 bytes Base64)
- [ ] `CLOUDFLARE_R2_ACCOUNT_ID`
- [ ] `CLOUDFLARE_R2_BUCKET`
- [ ] `CLOUDFLARE_R2_ACCESS_KEY_ID` (write scope only)
- [ ] `CLOUDFLARE_R2_SECRET_ACCESS_KEY`
- [ ] `ALERT_EMAIL` or `PRIVACY_CONTACT_EMAIL` (for failure notifications)