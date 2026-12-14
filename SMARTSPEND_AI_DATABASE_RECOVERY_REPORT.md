# SmartSpend AI — Database Backup & Recovery Report

**Assessment Date:** 2026-12-08  
**Scope:** PostgreSQL backup procedures, restoration testing, and disaster recovery readiness

---

## Current Status: **BLOCKED BY EXTERNAL CONFIGURATION**

No staging or production PostgreSQL database has been provisioned. All backup/restore procedures are documented but untested.

---

## Backup Strategy (Documented)

### Provider-Managed Backups (Neon/Render/Managed PostgreSQL)
| Provider | Backup Type | Frequency | Retention | Encryption | Restore Method |
|---|---|---|---|---|---|
| Neon | Branch/Point-in-time | Continuous | 7 days (free) / 30+ (paid) | At rest + TLS | Branch restore / PITR |
| Render | Daily snapshots | Daily 03:00 UTC | 7 days (free) / 30+ (paid) | At rest | Dashboard restore to new DB |
| Supabase | Not used | N/A | N/A | N/A | N/A |

### Application-Managed Backups (pg_dump)
```bash
# Full backup (schema + data)
pg_dump -h <host> -U <user> -d smartspend \
  --no-owner --no-privileges \
  --format=custom --compress=9 \
  --file=smartspend_$(date +%F_%H-%M).dump

# Schema-only (for migration verification)
pg_dump -h <host> -U <user> -d smartspend \
  --schema-only --no-owner --no-privileges \
  --file=smartspend_schema_$(date +%F).sql
```

### Backup Encryption
```bash
# Encrypt backup with age (modern) or gpg
age -r <recipient-public-key> -o backup.dump.age backup.dump
# or
gpg --trust-model always -e -r <key-id> -o backup.dump.gpg backup.dump
```

---

## Recovery Procedure (Documented)

### 1. Point-in-Time Recovery (PITR) — Preferred
```bash
# Neon: Create branch at timestamp
# Render: Restore snapshot to new database

# Verify restored database:
psql -h <restored-host> -U <user> -d <restored-db> -c "
  SELECT count(*) FROM users;
  SELECT count(*) FROM expenses;
  SELECT * FROM schema_migrations ORDER BY version;
"
```

### 2. pg_restore from Custom Format
```bash
# Decrypt if needed
age -d -i <private-key> -o backup.dump backup.dump.age

# Restore to new database
createdb -h <host> -U <user> smartspend_restored
pg_restore -h <host> -U <user> -d smartspend_restored \
  --no-owner --no-privileges \
  --jobs=4 backup.dump
```

### 3. Post-Restore Verification Checklist
| Check | Query | Expected |
|---|---|---|
| Table count | `SELECT count(*) FROM information_schema.tables WHERE table_schema='public';` | ~20 tables |
| Migration ledger | `SELECT * FROM schema_migrations ORDER BY version;` | All 9 migrations |
| User data | `SELECT count(*) FROM users;` | > 0 (or 0 if fresh) |
| Financial data | `SELECT count(*) FROM expenses;` | Matches pre-restore |
| RLS enabled | `SELECT tablename, rowsecurity FROM pg_tables WHERE schemaname='public' AND rowsecurity;` | 12 tables = true |
| Foreign keys | `SELECT count(*) FROM information_schema.table_constraints WHERE constraint_type='FOREIGN KEY';` | All intact |
| Indexes | `SELECT count(*) FROM pg_indexes WHERE schemaname='public';` | All present |

---

## Recovery Time & Point Objectives (Targets)

| Metric | Target | Measurement Method |
|---|---|---|
| **RPO** (Recovery Point Objective) | ≤ 1 hour | Provider PITR granularity / backup frequency |
| **RTO** (Recovery Time Objective) | ≤ 2 hours | Time from incident declaration to restored DB ready |
| **Backup Frequency** | Daily (provider) + On-demand (pre-migration) | Automated + Manual |
| **Backup Retention** | 30 days minimum | Provider tier dependent |
| **Restore Test Frequency** | Monthly | Scheduled drill |

---

## Migration Safety & Baseline Reconciliation

### Migration Runner (`backend/scripts/migrate.py`)
- **Dry-run default:** `python -m backend.scripts.migrate` shows plan without writes
- **Checksum verification:** SHA256 per migration file vs `schema_migrations.checksum`
- **Advisory lock:** `pg_advisory_xact_lock('smartspend:migrations')` prevents concurrent runs
- **Staging-only writes:** Requires `APP_ENV=staging` + `SMARTSPEND_MIGRATION_TARGET=staging` + typed confirmation `STAGING::<db_name>`
- **Empty database bootstrap:** `backend/scripts/bootstrap_empty_database.py` creates baseline marker

### Baseline Adoption (`backend/scripts/inspect_schema.py`)
```bash
# Read-only inspection
python -m backend.scripts.inspect_schema inspect --database-url $DATABASE_URL

# Dry-run migration plan
python -m backend.scripts.inspect_schema dry-run --database-url $DATABASE_URL

# Validate baseline (requires human-attested version list)
python -m backend.scripts.inspect_schema validate-baseline --database-url $DATABASE_URL --versions 001,002,003,004,005,006,007,008,009

# Adopt baseline (STAGING ONLY, explicit confirmation)
APP_ENV=staging python -m backend.scripts.inspect_schema adopt-baseline --database-url $DATABASE_URL --versions 001,002,003,004,005,006,007,008,009
```

---

## Required Actions for Verification

### 1. Provision Staging PostgreSQL
- [ ] Create dedicated Neon/Render PostgreSQL instance
- [ ] Enable `sslmode=require` (enforced by `database.py` in staging/prod)
- [ ] Create non-superuser role `smartspend_app` WITHOUT `BYPASSRLS`
- [ ] Grant minimal privileges: `SELECT, INSERT, UPDATE, DELETE` on user tables; `USAGE` on sequences
- [ ] Record connection string in Render secret `DATABASE_URL`

### 2. Configure Provider Backups
- [ ] Enable automated daily backups (Render/Neon default)
- [ ] Verify backup encryption at rest
- [ ] Set retention to maximum available on tier
- [ ] Document restore procedure for provider

### 3. Perform Backup/Restore Drill
```bash
# 1. Take baseline backup
pg_dump ... > baseline.dump

# 2. Restore to disposable database
createdb smartspend_restore_test
pg_restore -d smartspend_restore_test baseline.dump

# 3. Run verification queries (see checklist above)

# 4. Run migration rehearsal
APP_ENV=staging python -m backend.scripts.migrate --execute --target staging

# 5. Run integration tests against restored DB
python -m unittest discover -s backend/tests

# 6. Measure and record:
#    - Backup size
#    - Backup duration
#    - Restore duration
#    - Data integrity: PASS/FAIL
```

### 4. Document Results
| Metric | Value | Notes |
|---|---|---|
| Backup size (compressed) | TBD | |
| Backup duration | TBD | |
| Restore duration | TBD | |
| RPO achieved | TBD | |
| RTO achieved | TBD | |
| Data integrity | TBD | PASS/FAIL |
| Migration rehearsal | TBD | PASS/FAIL |

---

## Disaster Recovery Runbook (Draft)

### Scenario: Primary Database Unavailable
1. **Detect:** Health check `/health/ready` fails (database check)
2. **Alert:** PagerDuty/Slack/Email to on-call
3. **Assess:** Check provider status page; determine if transient or permanent
4. **Failover:** 
   - If PITR available: Restore to new DB at latest healthy timestamp
   - If snapshot only: Restore latest daily snapshot
5. **Update Config:** Point Render `DATABASE_URL` to restored database
6. **Verify:** Run `/health/ready` and smoke tests
7. **Communicate:** Status page update to users
8. **Post-Incident:** Root cause analysis; update runbook

### Scenario: Data Corruption / Bad Migration
1. **Detect:** Application errors, data inconsistency reports
2. **Stop:** Scale backend to 0 (Render: suspend service)
3. **Restore:** PITR to pre-migration timestamp OR restore snapshot
4. **Verify:** Migration ledger matches expected state
5. **Replay:** If migration was partial, re-apply correctly
6. **Resume:** Scale backend up
7. **Post-Incident:** Review migration runner logs; improve safeguards

---

## Legal & Compliance Notes

- **Financial Records:** Indian tax law requires 6-8 year retention for tax records
- **Privacy Requests:** DPDP requires erasure within reasonable time; backups may retain deleted data per provider terms
- **Provider Backups:** Neon/Render backups are **not deleted** by application account deletion — document this in privacy policy
- **Cross-Border:** If using Singapore region (Render default), verify data residency requirements

---

**Status:** 📋 **DOCUMENTED BUT UNTESTED** — Requires staging PostgreSQL provisioning to execute verification.

**Next Action:** Provision staging database → Run backup/restore drill → Document results