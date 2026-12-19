# SmartSpend AI Disaster Recovery Runbook

## Overview

This runbook documents the complete disaster recovery procedure for restoring SmartSpend AI from an encrypted Cloudflare R2 backup into an isolated PostgreSQL database.

**Target Database**: `localhost:5432/restore_test` (PostgreSQL 18.4)
**Backup Source**: Cloudflare R2 bucket `backups/` prefix
**Encryption**: AES-256-GCM (SSEB v1 format)
**Tool**: `backend/scripts/restore_database.py`

## Prerequisites

### Required Tools
| Tool | Version | Install |
|------|---------|---------|
| PostgreSQL client | 18.x | `sudo apt-get install postgresql-client` (Ubuntu) |
| `pg_restore` | 18.x | Included in postgresql-client |
| Python | 3.12+ | System Python |
| Dependencies | | `pip install -r backend/requirements.txt` |

### Required Environment Variables
```bash
export TARGET_DATABASE_URL="postgresql://postgres@localhost:5432/restore_test?sslmode=disable"
export BACKUP_ENCRYPTION_KEY="<base64-encoded-32-byte-key>"
export CLOUDFLARE_R2_ACCOUNT_ID="<account-id>"
export CLOUDFLARE_R2_BUCKET="<bucket-name>"
export CLOUDFLARE_R2_ACCESS_KEY_ID="<access-key>"
export CLOUDFLARE_R2_SECRET_ACCESS_KEY="<secret-key>"
export PG_RESTORE_PATH="/usr/bin/pg_restore"  # or full path
```

### Pre-Restore Checklist
- [ ] PostgreSQL 18.x running and accepting connections on localhost:5432
- [ ] Target database `restore_test` exists and is **empty** (no tables)
- [ ] Original `BACKUP_ENCRYPTION_KEY` available (not regenerated)
- [ ] R2 credentials have **read-only** access to `backups/` prefix
- [ ] Selected backup verified (SHA-256 known, integrity confirmed)
- [ ] No production database connections configured

## Credential Setup

### Secure Input (Recommended)
```bash
# Use hidden input for sensitive values
read -s -p "BACKUP_ENCRYPTION_KEY: " BACKUP_ENCRYPTION_KEY; export BACKUP_ENCRYPTION_KEY; echo
read -s -p "R2_SECRET_ACCESS_KEY: " CLOUDFLARE_R2_SECRET_ACCESS_KEY; export CLOUDFLARE_R2_SECRET_ACCESS_KEY; echo
```

### Local .env File (Development Only)
```bash
# Create .env.local (add to .gitignore)
cat > .env.local << 'EOF'
TARGET_DATABASE_URL=postgresql://postgres@localhost:5432/restore_test?sslmode=disable
BACKUP_ENCRYPTION_KEY=<key>
CLOUDFLARE_R2_ACCOUNT_ID=<id>
CLOUDFLARE_R2_BUCKET=<bucket>
CLOUDFLARE_R2_ACCESS_KEY_ID=<key>
CLOUDFLARE_R2_SECRET_ACCESS_KEY=<secret>
PG_RESTORE_PATH=/usr/bin/pg_restore
EOF
source .env.local
```

## How to Identify a Backup

### List Available Backups in R2
```bash
cd backend
python -c "
import boto3, os
s3 = boto3.client('s3',
    endpoint_url=f'https://{os.getenv(\"CLOUDFLARE_R2_ACCOUNT_ID\")}.r2.cloudflarestorage.com',
    aws_access_key_id=os.getenv('CLOUDFLARE_R2_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('CLOUDFLARE_R2_SECRET_ACCESS_KEY'))
paginator = s3.get_paginator('list_objects_v2')
for page in paginator.paginate(Bucket=os.getenv('CLOUDFLARE_R2_BUCKET'), Prefix='backups/'):
    for obj in page.get('Contents', []):
        print(f'{obj[\"Key\"]}  {obj[\"Size\"]} bytes  {obj[\"LastModified\"]}')
"
```

### Expected Object Pattern
```
backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc
                   ↑ backup_id ↑              ↑ timestamp ↑  ↑ random ↑
```

### Select the Newest Valid Verified Backup
1. Filter by `.enc` extension
2. Check for companion metadata (if available): `backups/{backup_id}/metadata.json`
3. Prefer backups with:
   - `status: "completed"` in metadata
   - `integrity.verified: true`
   - Recent timestamp (within retention window)

## How to Verify SHA-256

### If Metadata Available
```bash
# Check metadata.json for recorded SHA-256
python -c "
import boto3, json, os
s3 = boto3.client('s3', ...)
obj = s3.get_object(Bucket='<bucket>', Key='backups/<backup_id>/metadata.json')
meta = json.loads(obj['Body'].read())
print(f'Recorded SHA-256: {meta.get(\"sha256\")}')
print(f'Backup ID: {meta.get(\"backup_id\")}')
print(f'Created: {meta.get(\"created_at_utc\")}')
"
```

### If No Trustworthy Metadata (Calculate Locally)
```bash
# Download encrypted file and compute SHA-256
cd /tmp
aws s3 cp s3://<bucket>/backups/<backup_id>/<file>.enc . --endpoint-url https://<account>.r2.cloudflarestorage.com
sha256sum <file>.enc
# Compare with metadata or previous records
```

### R2 ETag Warning
> **Do not assume ETag equals SHA-256**. R2 ETag for non-multipart uploads is typically MD5 or internal hash. Always compute SHA-256 locally after download.

## How to Decrypt

### Using restore_database.py (Recommended)
The script handles download, verification, and decryption automatically:
```bash
cd backend
python -m scripts.restore_database \
    --backup-source r2 \
    --r2-object-key "backups/<backup_id>/<file>.enc" \
    --expected-backup-id "<backup_id>" \
    --expected-sha256 "<sha256>" \
    --confirm
```

### Manual Decryption (For Inspection Only)
```bash
cd backend
export BACKUP_ENCRYPTION_KEY="<key>"
python -m scripts.encryption --mode decrypt \
    --encrypted "/path/to/downloaded.enc" \
    --plaintext "/tmp/decrypted.dump"
# Verify it's a valid pg_dump custom format:
pg_restore -l /tmp/decrypted.dump | head -20
```

## How to Prepare an Isolated Database

### Create Empty Target Database
```bash
# Using psql
createdb -h localhost -U postgres restore_test

# Or using Python
python -c "
import os, subprocess
os.environ['PGPASSWORD'] = 'postgres'
subprocess.run(['createdb', '-h', '127.0.0.1', '-U', 'postgres', 'restore_test'])
"
```

### Verify Database is Empty
```bash
psql -h localhost -U postgres -d restore_test -c "
SELECT tablename FROM pg_tables WHERE schemaname = 'public';
"
# Should return 0 rows
```

### Verify PostgreSQL Version Compatibility
```bash
psql -h localhost -U postgres -d restore_test -c "SELECT version();"
# Should be PostgreSQL 18.x (matches backup pg_dump version)
```

## How to Execute restore_database.py

### Full Command (R2 Source)
```bash
cd /path/to/SmartSpend-AI/backend
python -m scripts.restore_database \
    --backup-source r2 \
    --r2-object-key "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc" \
    --expected-backup-id "smartspend_db_20240115T120000Z_abcdef12" \
    --expected-sha256 "b73c1873a03434630c9d3c580c9d0ce05d5e47038babc58e2f23ce513db66ce9" \
    --confirm
```

### Full Command (Local Source)
```bash
cd /path/to/SmartSpend-AI/backend
python -m scripts.restore_database \
    --backup-source local \
    --encrypted-backup-path "/path/to/backup.enc" \
    --expected-backup-id "smartspend_db_20240115T120000Z_abcdef12" \
    --expected-sha256 "b73c1873a03434630c9d3c580c9d0ce05d5e47038babc58e2f23ce513db66ce9" \
    --confirm
```

### Optional Flags
| Flag | Purpose |
|------|---------|
| `--pg-restore-path /custom/path/pg_restore` | Override pg_restore location |
| `--skip-connectivity-check` | Skip DB pre-flight (not recommended) |
| `--skip-schema-verification` | Skip post-restore schema check (not recommended) |
| `--target-database-url "..."` | Override TARGET_DATABASE_URL env var |

### Expected Success Output
```json
{
  "restore_id": "restore_83a700c9",
  "target_database": "postgresql://postgres@localhost:5432/restore_test?sslmode=disable",
  "backup_source": "r2",
  "encrypted_backup_sha256": "b73c1873a03434630c9d3c580c9d0ce05d5e47038babc58e2f23ce513db66ce9",
  "encrypted_backup_size": 67122,
  "backup_id": "smartspend_db_20240115T120000Z_abcdef12",
  "toc_entries_count": 170,
  "server_version": "PostgreSQL 18.4 on x86_64-windows...",
  "pg_restore_version": "pg_restore (PostgreSQL) 18.4",
  "schema_verification": {
    "tables_count": 19,
    "tables": ["budgets", "categories", "consent_events", ...],
    "indexes_count": 45,
    "indexes": [...],
    "foreign_keys_count": 19,
    "foreign_keys": [...],
    "has_migration_table": true,
    "migration_version": "010"
  },
  "status": "completed"
}
```

## How to Verify the Restored Database

### Structural Verification (Automatic)
The script verifies:
- ✅ All 19 tables exist
- ✅ 45 indexes present
- ✅ 19 foreign keys enforced
- ✅ Migration table (`schema_migrations`) exists
- ✅ Migration version matches expected (e.g., "010")

### Manual Verification Commands
```bash
# Connect to restored database
psql -h localhost -U postgres -d restore_test

# Check tables
\dt

# Check row counts (aggregate only - no PII)
SELECT 'users' as table, count(*) FROM users
UNION ALL SELECT 'categories', count(*) FROM categories
UNION ALL SELECT 'expenses', count(*) FROM expenses
UNION ALL SELECT 'income_transactions', count(*) FROM income_transactions
UNION ALL SELECT 'schema_migrations', count(*) FROM schema_migrations;

# Check constraints
\d users
\d expenses

# Check indexes
\di

# Check foreign keys
SELECT conname, conrelid::regclass, confrelid::regclass
FROM pg_constraint WHERE contype = 'f' AND connamespace = 'public'::regnamespace;

# Verify migration history
SELECT * FROM schema_migrations ORDER BY version;
```

### Database Integrity Checks
```bash
# Check for corruption
psql -h localhost -U postgres -d restore_test -c "SELECT pg_verify_checksums();"

# Analyze statistics
ANALYZE;
```

### Do Not Display Actual Financial Records
> **Never query or display actual expense/income data** in verification.
> Use aggregate counts only: `count(*)`, not `SELECT * FROM expenses`.

## How to Measure RTO/RPO

### Record These Timestamps
| Metric | When to Record | How |
|--------|----------------|-----|
| Backup creation time | From backup metadata | `created_at_utc` in metadata.json |
| Restore start time | Before running restore | `date -u +%Y-%m-%dT%H:%M:%SZ` |
| Restore completion time | After restore finishes | `date -u +%Y-%m-%dT%H:%M:%SZ` |

### Calculate Metrics
```bash
# Example calculation
BACKUP_TIME="2024-01-15T12:00:00Z"
RESTORE_START="2024-01-20T10:00:00Z"
RESTORE_END="2024-01-20T10:03:24Z"

# RTO = Restore duration
RTO=$(( $(date -d "$RESTORE_END" +%s) - $(date -d "$RESTORE_START" +%s) ))
# RTO = 204 seconds (3m 24s)

# Backup age at restore
AGE=$(( $(date -d "$RESTORE_START" +%s) - $(date -d "$BACKUP_TIME" +%s) ))
# AGE = 432000 seconds (5 days)

# Observed RPO = Backup age (data loss window)
RPO=$AGE
# RPO = 5 days
```

### Record in Recovery Report
```markdown
## Recovery Test - YYYY-MM-DD

**Backup**: smartspend_db_20240115T120000Z_abcdef12
**Backup Created**: 2024-01-15T12:00:00Z
**Restore Started**: 2024-01-20T10:00:00Z
**Restore Completed**: 2024-01-20T10:03:24Z
**RTO**: 204 seconds (3m 24s)
**Backup Age at Restore**: 5 days
**Observed RPO**: 5 days
**Schema Verification**: PASSED (19 tables, 45 indexes, 19 FKs, migration v010)
**Data Verification**: PASSED (0 users, 14 default categories, 0 expenses)
**Status**: SUCCESS
```

## Failure Scenarios

| Scenario | Symptom | Resolution |
|----------|---------|------------|
| Wrong encryption key | `Authentication tag invalid` | Use original `BACKUP_ENCRYPTION_KEY`, do not regenerate |
| Corrupted backup | `Decryption failed` / `SHA-256 mismatch` | Try older backup, verify download integrity |
| Invalid pg_dump | `pg_restore: invalid archive` | Backup may be incomplete, try different backup |
| Target not empty | `Target database is not empty` | Drop and recreate `restore_test` database |
| Production URL detected | `TARGET_DATABASE_URL appears to be a production database` | Use `localhost:5432/restore_test` only |
| R2 download fails | `Failed to download from R2` | Check credentials, network, object key |
| Missing migration table | `has_migration_table: false` | Schema may be from pre-migration backup, manual migration needed |
| pg_restore version mismatch | Warnings about version | Ensure pg_restore 18.x matches pg_dump version |

## Cleanup

### Automatic (Script Handles)
- Temporary encrypted download → deleted after decrypt
- Temporary decrypted dump → deleted after pg_restore
- Temp directory (`/tmp/restore_*`) → cleaned up on exit

### Manual Verification
```bash
# Check no leftover temp files
ls -la /tmp/restore_* 2>/dev/null || echo "No temp directories found"

# Verify R2 backup untouched
aws s3 ls s3://<bucket>/backups/ --endpoint-url https://<account>.r2.cloudflarestorage.com

# Preserve restore_test database for further testing
# Drop when done: dropdb -h localhost -U postgres restore_test
```

### What NOT to Clean Up
- ❌ R2 backup objects (preserve for future recovery)
- ❌ Original encryption key
- ❌ Backup metadata in R2

## Production Safety Restrictions

### NEVER Do These
- ❌ Restore into production database (blocked by script)
- ❌ Use `pg_restore --clean` or `--if-exists`
- ❌ Delete R2 backups during restore
- ❌ Connect to Supabase/production for restore testing
- ❌ Use regenerated encryption key
- ❌ Skip `--confirm` flag (required)
- ❌ Skip schema verification

### Script Enforces
- ✅ Target database must be `localhost` or `127.0.0.1`
- ✅ Target database name must not match production patterns
- ✅ Target database must be empty
- ✅ TLS required for remote (not localhost)
- ✅ SHA-256 verification mandatory if provided
- ✅ Backup ID verification mandatory if provided
- ✅ AES-GCM authentication mandatory
- ✅ Explicit `--confirm` required

## Quick Reference Card

```bash
# 1. Set up credentials (secure input)
export TARGET_DATABASE_URL="postgresql://postgres@localhost:5432/restore_test?sslmode=disable"
export BACKUP_ENCRYPTION_KEY="<key>"
export CLOUDFLARE_R2_ACCOUNT_ID="<id>"
export CLOUDFLARE_R2_BUCKET="<bucket>"
export CLOUDFLARE_R2_ACCESS_KEY_ID="<key>"
export CLOUDFLARE_R2_SECRET_ACCESS_KEY="<secret>"
export PG_RESTORE_PATH="/usr/bin/pg_restore"

# 2. Create empty target database
createdb -h localhost -U postgres restore_test

# 3. List and select backup
# (run the list command from "How to Identify a Backup")

# 4. Run restore
cd backend
python -m scripts.restore_database \
    --backup-source r2 \
    --r2-object-key "backups/<backup_id>/<file>.enc" \
    --expected-backup-id "<backup_id>" \
    --expected-sha256 "<sha256>" \
    --confirm

# 5. Verify
psql -h localhost -U postgres -d restore_test -c "SELECT count(*) FROM schema_migrations;"

# 6. Record RTO/RPO in recovery log
```

## Tested vs Untested Steps

| Step | Status | Notes |
|------|--------|-------|
| Local encrypted restore | ✅ TESTED | Verified with schema backup, 19 tables restored |
| R2 encrypted restore | ⚠️ PARTIAL | Code implemented, not tested against real R2 |
| SHA-256 verification | ✅ TESTED | Mismatch correctly fails restore |
| Wrong key rejection | ✅ TESTED | Authentication tag validation works |
| Corrupted backup detection | ✅ TESTED | Bit-flip corruption detected |
| Production URL rejection | ✅ TESTED | Blocks prod-like hosts/DB names |
| Empty DB enforcement | ✅ TESTED | Fails if tables exist |
| Schema verification | ✅ TESTED | Checks tables, indexes, FKs, migrations |
| Temporary file cleanup | ✅ TESTED | Temp dirs cleaned on success/failure |
| pg_restore TOC validation | ✅ TESTED | Runs `pg_restore -l` before restore |

> **Note**: R2 restore requires valid R2 credentials and network access. Marked PARTIAL until tested against real Cloudflare R2 bucket.