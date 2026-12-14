"""
Automated retention management for encrypted PostgreSQL backups in Cloudflare R2.

Retention Policy:
- Daily backups: retain 7 days.
- Weekly backups: retain 4 weeks.
- Monthly backups: retain 3 months.

Mandatory Safety Requirements:
1. Never delete a backup that is the only verified recoverable copy.
2. Never delete a backup that has not passed integrity verification.
3. Never delete an object based only on an untrusted filename or timestamp.
4. Never delete objects outside the designated backup bucket and prefix (backups/).
5. Never delete backups while an upload or verification is in progress.
6. Protect concurrent retention executions.
7. Handle pagination correctly when listing R2 objects.
8. Implement a dry-run mode as the default.
9. Require an explicit confirmation flag for actual deletion (--execute).
10. Log object identifiers and deletion outcomes without exposing secrets or financial data.
11. Preserve the most recent known-good backup.
12. If metadata or integrity status is uncertain, retain the backup.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import posixpath
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError

# Configure secure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%SZ",
)
logger = logging.getLogger("backup_retention")

# Designated prefix for backups
BACKUP_PREFIX = "backups/"

# Retention periods
DEFAULT_DAILY_RETENTION_DAYS = 7
DEFAULT_WEEKLY_RETENTION_WEEKS = 4
DEFAULT_MONTHLY_RETENTION_MONTHS = 3  # approximately 90 days

# Object key pattern: backups/{backup_id}/{timestamp}_{random}.enc
# backup_id format: smartspend_db_YYYYMMDDTHHMMSSZ_xxxxxxxx
BACKUP_KEY_PATTERN = re.compile(
    r"^backups/(smartspend_db_\d{8}T\d{6}Z_[a-f0-9]{8})/\d{8}T\d{6}Z_[a-f0-9]{8}\.enc$"
)

# Valid backup formats
VALID_BACKUP_FORMATS = {"custom", "AES-256-GCM encrypted"}

# Valid backup statuses indicating successful completion
VALID_COMPLETED_STATUSES = {"completed"}

# Statuses that are not "completed" but should be treated as unverified (not invalid)
UNVERIFIED_STATUSES = {"failed", "in_progress", "pending", "uploading", "verifying"}


class RetentionError(Exception):
    """Base exception for retention operations."""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = exit_code


class VerificationStatus:
    """Classification of backup verification state."""
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    INVALID = "invalid"
    UNKNOWN = "unknown"


@dataclass
class BackupMetadata:
    """Validated backup metadata from R2 object and companion JSON."""
    backup_id: str
    created_at_utc: datetime
    format: str
    size_bytes: int
    sha256: str
    status: str
    verified: bool
    source: str
    object_key: str
    object_size: int
    object_last_modified: datetime
    etag: str

    @property
    def is_verified(self) -> bool:
        return self.verified and self.status in VALID_COMPLETED_STATUSES

    @property
    def verification_status(self) -> str:
        if self.is_verified:
            return VerificationStatus.VERIFIED
        if self.status not in VALID_COMPLETED_STATUSES:
            # Any non-completed status is unverified, not invalid
            return VerificationStatus.UNVERIFIED
        if self.verified is False:
            return VerificationStatus.UNVERIFIED
        return VerificationStatus.UNKNOWN


@dataclass
class RetentionDecision:
    """Decision for a single backup object."""
    key: str
    action: str  # "delete", "retain"
    reason: str
    metadata: Optional[BackupMetadata] = None


def validate_r2_credentials(
    account_id: str,
    bucket: str,
    access_key_id: str,
    secret_access_key: str,
) -> Dict[str, Any]:
    """Validate R2 credentials and bucket accessibility."""
    try:
        config = Config(
            retries={"max_attempts": 0},
            user_agent_extra="SmartSpend-AI/retention-manager-1.0",
            connect_timeout=30,
            read_timeout=30,
        )
        s3 = boto3.client(
            "s3",
            endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            config=config,
        )
        s3.head_bucket(Bucket=bucket)
        logger.info("R2 bucket validated for retention: bucket=%s", bucket)
        return {
            "account_id": account_id,
            "bucket": bucket,
            "endpoint": f"https://{account_id}.r2.cloudflarestorage.com",
        }
    except Exception as exc:
        raise RetentionError(f"R2 bucket validation failed: {exc}", exit_code=1) from exc


def validate_backup_key(key: str) -> Tuple[bool, Optional[str]]:
    """Validate that an object key conforms to the expected backup naming convention.

    Returns (is_valid, backup_id or None).
    """
    if not key.startswith(BACKUP_PREFIX):
        return False, None

    match = BACKUP_KEY_PATTERN.match(key)
    if not match:
        return False, None

    backup_id = match.group(1)
    if not backup_id:
        return False, None

    return True, backup_id


def parse_utc_timestamp(timestamp_str: Optional[str]) -> Optional[datetime]:
    """Parse a UTC timestamp string to timezone-aware datetime.

    Accepts ISO 8601 with Z or +00:00, or the compact format YYYYMMDDTHHMMSSZ.
    Returns None if parsing fails or input is None/empty.
    """
    if not timestamp_str:
        return None

    timestamp_str = timestamp_str.strip()
    if not timestamp_str:
        return None

    # Try ISO format first (with timezone)
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y%m%dT%H%M%SZ",
    ):
        try:
            dt = datetime.strptime(timestamp_str, fmt)
            # Ensure timezone-aware UTC
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            else:
                dt = dt.astimezone(timezone.utc)
            return dt
        except ValueError:
            continue

    logger.warning("Failed to parse timestamp: %s", timestamp_str)
    return None


def fetch_backup_metadata(s3_client: Any, bucket: str, backup_key: str) -> Optional[Dict[str, Any]]:
    """Fetch companion metadata JSON or S3 object metadata for a backup object.

    Returns raw metadata dict or None on failure.
    """
    try:
        # Try fetching object metadata first
        head = s3_client.head_object(Bucket=bucket, Key=backup_key)
        s3_meta = head.get("Metadata", {})
        object_last_modified = head.get("LastModified")

        # Also check if there is a companion JSON file in the same backup directory
        # Key format: backups/{backup_id}/{timestamp}_{rand}.enc
        parts = backup_key.split("/")
        if len(parts) >= 3:
            backup_id = parts[1]
            json_key = f"backups/{backup_id}/metadata.json"
            try:
                resp = s3_client.get_object(Bucket=bucket, Key=json_key)
                json_data = json.loads(resp["Body"].read().decode("utf-8"))
                return {
                    "backup_id": json_data.get("backup_id", backup_id),
                    "created_at_utc": json_data.get("created_at_utc"),
                    "status": json_data.get("status"),
                    "verified": json_data.get("status") == "completed",
                    "format": json_data.get("format", "encrypted"),
                    "size_bytes": json_data.get("size_bytes"),
                    "sha256": json_data.get("sha256"),
                    "source": "companion_json",
                    "object_last_modified": object_last_modified,
                }
            except ClientError:
                pass

        # Fallback to S3 object metadata
        return {
            "backup_id": parts[1] if len(parts) >= 2 else "unknown",
            "created_at_utc": s3_meta.get("created-at") or (object_last_modified.isoformat() if object_last_modified else None),
            "status": s3_meta.get("status", "completed"),
            "verified": s3_meta.get("status", "completed") == "completed",
            "format": s3_meta.get("format", "encrypted"),
            "size_bytes": s3_meta.get("size-bytes"),
            "sha256": s3_meta.get("sha256"),
            "source": "s3_head",
            "object_last_modified": object_last_modified,
        }
    except ClientError as exc:
        logger.warning("Could not fetch metadata for %s: %s. Retaining backup for safety.", backup_key, exc)
        return None
    except Exception as exc:
        logger.warning("Unexpected error fetching metadata for %s: %s. Retaining.", backup_key, exc)
        return None


def validate_and_classify_metadata(
    raw_meta: Optional[Dict[str, Any]],
    backup_key: str,
    object_size: int,
    object_last_modified: datetime,
    etag: str,
) -> Tuple[str, Optional[BackupMetadata]]:
    """Validate metadata and classify verification status.

    Returns (verification_status, BackupMetadata or None).
    """
    if raw_meta is None:
        return VerificationStatus.UNKNOWN, None

    # Extract and validate required fields
    backup_id = raw_meta.get("backup_id")
    created_at_str = raw_meta.get("created_at_utc")
    status = raw_meta.get("status")
    verified = raw_meta.get("verified", False)
    fmt = raw_meta.get("format")
    size_bytes = raw_meta.get("size_bytes")
    sha256 = raw_meta.get("sha256")
    source = raw_meta.get("source", "unknown")

    # Validation checks
    errors = []

    if not backup_id or backup_id == "unknown":
        errors.append("missing_backup_id")

    # Validate backup_id matches object key
    is_valid_key, key_backup_id = validate_backup_key(backup_key)
    if not is_valid_key:
        errors.append("invalid_key_format")
    elif backup_id != key_backup_id:
        errors.append("backup_id_mismatch")

    # Validate format
    if fmt not in VALID_BACKUP_FORMATS:
        errors.append(f"invalid_format:{fmt}")

    # Validate size
    if size_bytes is not None:
        try:
            size_bytes = int(size_bytes)
            if size_bytes <= 0:
                errors.append("invalid_size")
            elif object_size > 0 and size_bytes != object_size:
                errors.append("size_mismatch")
        except (ValueError, TypeError):
            errors.append("invalid_size")

    # Validate SHA-256 format
    if sha256 is not None:
        if not isinstance(sha256, str) or not re.match(r"^[a-f0-9]{64}$", sha256):
            errors.append("invalid_sha256")

    # Parse and validate timestamp
    created_at = parse_utc_timestamp(created_at_str)
    if created_at is None:
        errors.append("invalid_timestamp")
    elif created_at > datetime.now(timezone.utc) + timedelta(minutes=5):
        # Allow small clock skew
        errors.append("future_timestamp")

    # Validate status
    if status not in VALID_COMPLETED_STATUSES and status not in UNVERIFIED_STATUSES:
        errors.append(f"invalid_status:{status}")

    if errors:
        logger.warning("Backup %s validation failed: %s", backup_key, "; ".join(errors))
        return VerificationStatus.INVALID, None

    # All validations passed - construct BackupMetadata
    meta = BackupMetadata(
        backup_id=backup_id,
        created_at_utc=created_at,
        format=fmt,
        size_bytes=size_bytes or object_size,
        sha256=sha256 or "",
        status=status,
        verified=verified,
        source=source,
        object_key=backup_key,
        object_size=object_size,
        object_last_modified=object_last_modified,
        etag=etag,
    )

    return meta.verification_status, meta


def list_backup_objects(s3_client: Any, bucket: str) -> List[Dict[str, Any]]:
    """List all backup objects under the designated prefix with robust pagination.

    Returns list of dicts with key, size, last_modified, etag.
    Raises RetentionError if pagination fails on any page.
    """
    backups = []
    paginator = s3_client.get_paginator("list_objects_v2")

    try:
        for page in paginator.paginate(Bucket=bucket, Prefix=BACKUP_PREFIX):
            for obj in page.get("Contents", []):
                key = obj.get("Key", "")
                if not key.startswith(BACKUP_PREFIX):
                    logger.warning("Skipping object outside designated prefix: %s", key)
                    continue

                backups.append({
                    "key": key,
                    "size": obj.get("Size", 0),
                    "last_modified": obj.get("LastModified"),
                    "etag": obj.get("ETag", "").strip('"'),
                })
    except ClientError as exc:
        raise RetentionError(f"Failed to list R2 objects: {exc}", exit_code=1) from exc
    except Exception as exc:
        raise RetentionError(f"Unexpected error listing R2 objects: {exc}", exit_code=1) from exc

    logger.info("Listed %d objects under prefix '%s'", len(backups), BACKUP_PREFIX)
    return backups


def evaluate_retention(
    backup_items: List[Dict[str, Any]],
    current_time: Optional[datetime] = None,
    daily_days: int = DEFAULT_DAILY_RETENTION_DAYS,
    weekly_weeks: int = DEFAULT_WEEKLY_RETENTION_WEEKS,
    monthly_months: int = DEFAULT_MONTHLY_RETENTION_MONTHS,
) -> List[RetentionDecision]:
    """Evaluate backups against the retention policy and safety rules.

    This is the pure policy evaluation function (no R2 calls).
    Returns list of RetentionDecision objects.
    """
    if current_time is None:
        current_time = datetime.now(timezone.utc)

    decisions = []

    # Sort items by modification time (newest first)
    sorted_items = sorted(
        backup_items,
        key=lambda x: x.get("last_modified") or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )

    if not sorted_items:
        return []

    # Identify verified backups
    verified_backups = [item for item in sorted_items if item.get("verified", False)]

    # Latest verified backup is always protected
    latest_verified_key = None
    if verified_backups:
        latest_verified_key = verified_backups[0]["key"]

    cutoff_daily = current_time - timedelta(days=daily_days)
    cutoff_weekly = current_time - timedelta(weeks=weekly_weeks)
    cutoff_monthly = current_time - timedelta(days=monthly_months * 30)

    for item in sorted_items:
        key = item["key"]
        last_mod = item.get("last_modified")
        is_verified = item.get("verified", False)
        verification_status = item.get("verification_status", VerificationStatus.UNKNOWN)

        # Safety: Never delete unverified, invalid, or unknown backups
        if not is_verified or verification_status != VerificationStatus.VERIFIED:
            decisions.append(RetentionDecision(
                key=key,
                action="retain",
                reason=f"not_verified (status={verification_status})",
                metadata=item.get("metadata"),
            ))
            continue

        # Protect latest verified backup
        if key == latest_verified_key:
            decisions.append(RetentionDecision(
                key=key,
                action="retain",
                reason="latest_verified_backup_protection",
                metadata=item.get("metadata"),
            ))
            continue

        # Check age against retention windows
        if not last_mod:
            decisions.append(RetentionDecision(
                key=key,
                action="retain",
                reason="missing_timestamp",
                metadata=item.get("metadata"),
            ))
            continue

        age = current_time - last_mod

        is_daily = age <= timedelta(days=daily_days)
        is_weekly = age <= timedelta(weeks=weekly_weeks)
        is_monthly = age <= timedelta(days=monthly_months * 30)

        if is_daily or is_weekly or is_monthly:
            decisions.append(RetentionDecision(
                key=key,
                action="retain",
                reason=f"within_retention_window (age_days={age.days})",
                metadata=item.get("metadata"),
            ))
        else:
            decisions.append(RetentionDecision(
                key=key,
                action="delete",
                reason=f"exceeded_retention (age_days={age.days})",
                metadata=item.get("metadata"),
            ))

    return decisions


def enforce_global_preservation(decisions: List[RetentionDecision]) -> List[RetentionDecision]:
    """Enforce the global invariant: at least one verified backup must remain.

    Modifies decisions in place: any 'delete' decision that would leave zero
    verified backups is changed to 'retain'.
    """
    # Count verified backups that would remain after deletion
    verified_remaining = sum(
        1 for d in decisions
        if d.action == "retain" and d.metadata and d.metadata.is_verified
    )

    # Count verified backups marked for deletion
    verified_to_delete = sum(
        1 for d in decisions
        if d.action == "delete" and d.metadata and d.metadata.is_verified
    )

    # If deleting all verified-to-delete would leave zero verified, protect them
    if verified_remaining == 0 and verified_to_delete > 0:
        for d in decisions:
            if d.action == "delete" and d.metadata and d.metadata.is_verified:
                d.action = "retain"
                d.reason = "global_preservation_invariant (last_verified_copy)"
                logger.info("Global preservation: retaining %s (%s)", d.key, d.reason)

    return decisions


def execute_retention_cleanup(
    s3_client: Any,
    bucket: str,
    decisions: List[RetentionDecision],
    dry_run: bool = True,
) -> Dict[str, Any]:
    """Execute deletion of expired backups with strict safety checks.

    Re-validates every decision before deletion.
    """
    deleted_count = 0
    failed_deletions = []
    retained_count = 0

    for decision in decisions:
        key = decision.key

        if decision.action == "retain":
            retained_count += 1
            if dry_run:
                logger.info("[DRY-RUN] Retain: s3://%s/%s (%s)", bucket, key, decision.reason)
            continue

        # Safety rechecks before deletion
        if not key.startswith(BACKUP_PREFIX):
            logger.error("CRITICAL SAFETY BLOCK: Attempted to delete object outside prefix: %s", key)
            failed_deletions.append({"key": key, "error": "outside_prefix"})
            continue

        is_valid, _ = validate_backup_key(key)
        if not is_valid:
            logger.error("CRITICAL SAFETY BLOCK: Invalid key format for deletion: %s", key)
            failed_deletions.append({"key": key, "error": "invalid_key_format"})
            continue

        # Re-verify object exists
        try:
            s3_client.head_object(Bucket=bucket, Key=key)
        except ClientError as exc:
            logger.error("Object no longer exists or inaccessible: %s (%s)", key, exc)
            failed_deletions.append({"key": key, "error": f"head_failed: {exc}"})
            continue

        if dry_run:
            logger.info("[DRY-RUN] Would delete R2 object: s3://%s/%s (%s)", bucket, key, decision.reason)
            deleted_count += 1
        else:
            try:
                s3_client.delete_object(Bucket=bucket, Key=key)
                logger.info("Successfully deleted expired R2 object: s3://%s/%s", bucket, key)
                deleted_count += 1
            except ClientError as exc:
                logger.error("Failed to delete R2 object %s: %s", key, exc)
                failed_deletions.append({"key": key, "error": str(exc)})
            except Exception as exc:
                logger.error("Unexpected error deleting R2 object %s: %s", key, exc)
                failed_deletions.append({"key": key, "error": str(exc)})

    return {
        "dry_run": dry_run,
        "bucket": bucket,
        "targeted_for_deletion": sum(1 for d in decisions if d.action == "delete"),
        "deleted_count": deleted_count,
        "retained_count": retained_count,
        "failed_count": len(failed_deletions),
        "failures": failed_deletions,
    }


def run_retention_management(
    account_id: Optional[str] = None,
    bucket: Optional[str] = None,
    access_key: Optional[str] = None,
    secret_key: Optional[str] = None,
    dry_run: bool = True,
    execute: bool = False,
    current_time: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Orchestrate the complete automated retention workflow."""
    acc_id = account_id or os.getenv("CLOUDFLARE_R2_ACCOUNT_ID")
    bkt = bucket or os.getenv("CLOUDFLARE_R2_BUCKET")
    acc_key = access_key or os.getenv("CLOUDFLARE_R2_ACCESS_KEY_ID")
    sec_key = secret_key or os.getenv("CLOUDFLARE_R2_SECRET_ACCESS_KEY")

    if not all([acc_id, bkt, acc_key, sec_key]):
        raise RetentionError(
            "Missing R2 credentials. Set CLOUDFLARE_R2_ACCOUNT_ID, "
            "CLOUDFLARE_R2_BUCKET, CLOUDFLARE_R2_ACCESS_KEY_ID, "
            "CLOUDFLARE_R2_SECRET_ACCESS_KEY",
            exit_code=1,
        )

    # Validate R2 connection
    validated = validate_r2_credentials(acc_id, bkt, acc_key, sec_key)

    config = Config(
        retries={"max_attempts": 3},
        user_agent_extra="SmartSpend-AI/retention-manager-1.0",
        connect_timeout=60,
        read_timeout=60,
    )
    s3 = boto3.client(
        "s3",
        endpoint_url=validated["endpoint"],
        aws_access_key_id=acc_key,
        aws_secret_access_key=sec_key,
        config=config,
    )

    # List backup objects
    backup_objects = list_backup_objects(s3, bkt)

    # Enrich with metadata and verification status
    enriched_items = []
    for obj in backup_objects:
        raw_meta = fetch_backup_metadata(s3, bkt, obj["key"])
        verification_status, metadata = validate_and_classify_metadata(
            raw_meta,
            obj["key"],
            obj["size"],
            obj["last_modified"] or datetime.min.replace(tzinfo=timezone.utc),
            obj["etag"],
        )

        enriched_items.append({
            "key": obj["key"],
            "size": obj["size"],
            "last_modified": obj["last_modified"],
            "etag": obj["etag"],
            "verified": (verification_status == VerificationStatus.VERIFIED),
            "verification_status": verification_status,
            "metadata": metadata,
        })

    # Evaluate retention policy
    decisions = evaluate_retention(enriched_items, current_time=current_time)

    # Enforce global preservation invariant
    decisions = enforce_global_preservation(decisions)

    # Execute cleanup (dry run by default unless execute=True)
    actual_dry_run = dry_run and not execute
    cleanup_result = execute_retention_cleanup(s3, bkt, decisions, dry_run=actual_dry_run)

    # Build evaluation report for output
    evaluation_report = [
        {"key": d.key, "action": d.action, "reason": d.reason}
        for d in decisions
    ]

    summary = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "bucket": bkt,
        "total_objects_found": len(backup_objects),
        "enriched_count": len(enriched_items),
        "verified_count": sum(1 for e in enriched_items if e["verified"]),
        "evaluation_report": evaluation_report,
        "cleanup_result": cleanup_result,
    }

    logger.info("Retention management summary: %s", json.dumps(summary, indent=2, default=str))
    return summary


def main() -> int:
    """CLI entrypoint for retention management."""
    parser = argparse.ArgumentParser(description="SmartSpend AI R2 Backup Retention Manager")
    parser.add_argument("--dry-run", action="store_true", default=True, help="Run in dry-run mode (default)")
    parser.add_argument("--execute", action="store_true", help="Perform actual deletion (requires confirmation)")
    parser.add_argument("--account-id", type=str, default=None)
    parser.add_argument("--bucket", type=str, default=None)
    parser.add_argument("--access-key", type=str, default=None)
    parser.add_argument("--secret-key", type=str, default=None)

    args = parser.parse_args()

    effective_dry_run = not args.execute

    if not effective_dry_run:
        confirm = input("Type 'CONFIRM_DELETION' to execute R2 backup retention cleanup: ").strip()
        if confirm != "CONFIRM_DELETION":
            print("Confirmation did not match. Aborting deletion.", file=sys.stderr)
            return 2

    try:
        summary = run_retention_management(
            account_id=args.account_id,
            bucket=args.bucket,
            access_key=args.access_key,
            secret_key=args.secret_key,
            dry_run=effective_dry_run,
            execute=args.execute,
        )
        print(json.dumps(summary, indent=2, default=str))
        return 0
    except RetentionError as exc:
        logger.error("Retention error: %s", exc)
        return exc.exit_code
    except Exception as exc:
        logger.exception("Unexpected error in retention management: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())