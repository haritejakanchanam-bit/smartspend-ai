# SmartSpend AI Backup Retention Policy

## Policy Summary

| Tier | Retention | Criteria |
|------|-----------|----------|
| Daily | 7 days | All verified backups within last 7 days |
| Weekly | 4 weeks | Sunday backups within last 28 days |
| Monthly | 3 months | 1st-of-month backups within last 90 days |
| Global | Always | Latest verified backup (never deleted) |

## Detailed Rules

### Daily Retention (7 days)
- **Applies to**: Every verified backup created in the last 7 days
- **Boundary**: `<= 7 days old` (inclusive)
- **Example**: Backup from 2024-01-10 retained on 2024-01-17 (exactly 7 days)

### Weekly Retention (4 weeks)
- **Applies to**: Verified backups from Sundays, within last 28 days
- **Boundary**: `<= 28 days old` (inclusive)
- **Example**: Sunday backup from 2024-01-07 retained on 2024-02-04 (exactly 28 days)

### Monthly Retention (3 months / 90 days)
- **Applies to**: Verified backups from 1st of month, within last 90 days
- **Boundary**: `<= 90 days old` (inclusive)
- **Example**: Monthly backup from 2024-01-01 retained on 2024-04-01 (exactly 90 days)

## Safety Invariants (Never Violated)

1. **Never delete unverified backups**
   - Status ≠ "completed" OR `verified: false` → RETAIN
   - Includes: failed, in_progress, pending, uploading, verifying

2. **Never delete incomplete/corrupted backups**
   - Metadata fetch fails → RETAIN
   - Metadata validation fails (size mismatch, invalid SHA-256, etc.) → RETAIN
   - Object key format invalid → RETAIN

3. **Never delete uploading backups**
   - Status = "in_progress" or "uploading" → RETAIN

4. **Never delete outside designated prefix**
   - Only objects under `backups/` prefix considered
   - Any key not matching pattern → RETAIN

5. **Global latest-known-good preservation**
   - The newest verified backup is ALWAYS retained
   - Even if it exceeds all retention windows
   - If deletion would leave 0 verified backups → ALL verified retained

6. **Pagination safety**
   - Full pagination with error handling
   - Partial listing failure → abort entire operation

7. **Dry-run by default**
   - `--execute` flag required for actual deletion
   - Interactive confirmation: type `CONFIRM_DELETION`

## Object Key Pattern

```
backups/{backup_id}/{timestamp}_{random_hex}.enc

backup_id format: smartspend_db_YYYYMMDDTHHMMSSZ_xxxxxxxx
timestamp format: YYYYMMDDTHHMMSSZ
random_hex: 8 hex characters
```

### Valid Examples
```
backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc
backups/smartspend_db_20240101T000000Z_12345678/20240101T000000Z_12345678.enc
```

### Invalid (Will Be Retained)
```
backups/                                    # prefix only
backups//file.enc                          # empty backup_id
backups/../malicious.enc                   # path traversal
/backups/smartspend_db_.../file.enc        # absolute path
backups/smartspend_db_.../file.dump        # wrong extension
backups/smartspend_db_.../subdir/file.enc  # nested path
backups/smartspend_db_2024-01-15.../file.enc  # invalid timestamp format
```

## Metadata Requirements

For a backup to be "verified" it must have valid metadata (from companion JSON or S3 object metadata):

| Field | Required | Validation |
|-------|----------|------------|
| `backup_id` | Yes | Matches object key, format validated |
| `created_at_utc` | Yes | ISO 8601 or compact format, parsable, not future |
| `status` | Yes | Must be "completed" |
| `verified` | Yes | Must be `true` |
| `format` | Yes | Must be "AES-256-GCM encrypted" or "custom" |
| `size_bytes` | Yes | Positive integer, matches object size |
| `sha256` | Yes | 64-char hex string |

## Retention Evaluation Algorithm

```python
# Pseudocode
for each backup_object sorted by last_modified DESC:
    if not verified:
        action = "retain", reason = "not_verified"
        continue

    if key == latest_verified_key:
        action = "retain", reason = "latest_verified_backup_protection"
        continue

    age = now - last_modified
    
    if age <= 7 days:
        action = "retain", reason = "within_daily_retention"
    elif age <= 28 days:
        action = "retain", reason = "within_weekly_retention"
    elif age <= 90 days:
        action = "retain", reason = "within_monthly_retention"
    else:
        action = "delete", reason = "exceeded_retention"
    
    # Global preservation enforced after evaluation
```

## Dry-Run Instructions

### Run Dry-Run (Safe, Default)
```bash
cd backend
python -m scripts.retention --dry-run \
    --account-id <id> --bucket <bucket> \
    --access-key <key> --secret-key <secret>
```

### Expected Output
```json
{
  "timestamp_utc": "2024-01-20T10:00:00Z",
  "bucket": "smartspend-backups",
  "total_objects_found": 15,
  "enriched_count": 15,
  "verified_count": 12,
  "evaluation_report": [
    {"key": "backups/.../file.enc", "action": "retain", "reason": "within_daily_retention"},
    {"key": "backups/.../file.enc", "action": "retain", "reason": "latest_verified_backup_protection"},
    {"key": "backups/.../file.enc", "action": "delete", "reason": "exceeded_retention"}
  ],
  "cleanup_result": {
    "dry_run": true,
    "bucket": "smartspend-backups",
    "targeted_for_deletion": 1,
    "deleted_count": 1,
    "retained_count": 14,
    "failed_count": 0,
    "failures": []
  }
}
```

## Deletion Authorization

### Prerequisites for Actual Deletion
1. ✅ Dry-run reviewed and approved
2. ✅ No unverified backups marked for deletion
3. ✅ Latest verified backup NOT marked for deletion
4. ✅ Global preservation invariant verified
5. ✅ Explicit `--execute` flag passed
6. ✅ Interactive confirmation: `CONFIRM_DELETION`

### Execute Deletion
```bash
cd backend
python -m scripts.retention --execute \
    --account-id <id> --bucket <bucket> \
    --access-key <key> --secret-key <secret>
# Type CONFIRM_DELETION when prompted
```

### Post-Deletion Verification
```bash
# Verify objects deleted
aws s3 ls s3://<bucket>/backups/ --endpoint-url https://<account>.r2.cloudflarestorage.com \
    | grep -v "PRE" | wc -l

# Verify latest verified backup still exists
# Check R2 console or list-objects
```

## R2 Storage Implications

### Storage Growth Estimate
| Backup Size | Weekly | Monthly | 3-Month Total |
|-------------|--------|---------|---------------|
| 50 MB | 200 MB | 600 MB | ~2 GB |
| 100 MB | 400 MB | 1.2 GB | ~4 GB |
| 200 MB | 800 MB | 2.4 GB | ~7 GB |

### Free Tier Limits
- **Storage**: 10 GB (Cloudflare R2 free tier)
- **Class A ops**: 1 million/month (uploads, lists)
- **Class B ops**: 10 million/month (downloads, head)
- **Egress**: Free (Cloudflare R2)

### Retention Impact on Storage
With 3-month retention and weekly backups:
- Max ~13 backups (12 weekly + 1 monthly)
- At 100 MB each: ~1.3 GB (well within 10 GB free tier)
- Class A ops: ~13 uploads + 4 list operations/month = ~17/month (well within 1M)

## Edge Cases Handled

| Scenario | Behavior |
|----------|----------|
| Duplicate backup IDs (re-upload) | Both retained, evaluated independently |
| Missing metadata file | Falls back to S3 object metadata |
| Metadata fetch fails (network) | Retained (UNKNOWN status) |
| Future timestamp (clock skew) | Retained (conservative) |
| R2 pagination error | Aborts with error |
| Partial deletion failure | Other deletions continue, failures reported |
| Concurrent retention runs | Advisory locks prevent conflicts (if implemented) |
| Empty bucket | No action, success |
| All backups unverified | Zero deletions, all retained |

## Monitoring Retention

### Alert on Retention Issues
The monitoring system evaluates backup staleness but not retention directly. To monitor:

1. **Check backup age** via monitoring workflow (alerts if >8 days)
2. **Review dry-run logs** weekly
3. **Verify R2 storage usage** monthly via Cloudflare dashboard

### Manual Verification Commands
```bash
# Count total backups
aws s3 ls s3://<bucket>/backups/ --recursive --endpoint-url ... | grep "\.enc$" | wc -l

# Count by age (approximate)
aws s3api list-objects-v2 --bucket <bucket> --prefix backups/ --endpoint-url ... \
    --query "Contents[?LastModified<='2024-01-13'].Key" --output text | wc -l

# Verify latest backup date
aws s3api list-objects-v2 --bucket <bucket> --prefix backups/ --endpoint-url ... \
    --query "reverse(sort_by(Contents, &LastModified))[0].{Key:Key,Date:LastModified}" --output table
```

## Rollback Procedure

If retention incorrectly deletes a backup:
1. **Immediate**: Stop further retention runs
2. **Recover**: If object versioning enabled on R2 bucket, restore previous version
3. **Otherwise**: Backup is permanently lost (document incident)
4. **Investigate**: Root cause analysis, fix retention logic
5. **Re-test**: Full dry-run before re-enabling

> **Note**: R2 object versioning is NOT enabled by default. Deletions are permanent without versioning.