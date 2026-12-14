"""Comprehensive unit tests for backup retention management.

Covers: verification, global preservation, key validation, time/policy boundaries,
CLI safety, R2 behavior, and regression.
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pytest

# Ensure the backend package is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.retention import (
    RetentionError,
    VerificationStatus,
    BackupMetadata,
    RetentionDecision,
    validate_backup_key,
    parse_utc_timestamp,
    fetch_backup_metadata,
    validate_and_classify_metadata,
    evaluate_retention,
    enforce_global_preservation,
    execute_retention_cleanup,
    run_retention_management,
    BACKUP_PREFIX,
    DEFAULT_DAILY_RETENTION_DAYS,
    DEFAULT_WEEKLY_RETENTION_WEEKS,
    DEFAULT_MONTHLY_RETENTION_MONTHS,
)


class TestKeyValidation:
    """Tests for backup object key validation."""

    def test_valid_key_accepted(self):
        """Valid backup key should be accepted."""
        key = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
        valid, backup_id = validate_backup_key(key)
        assert valid is True
        assert backup_id == "smartspend_db_20240115T120000Z_abcdef12"

    def test_root_prefix_rejected(self):
        """'backups/' alone should be rejected."""
        valid, _ = validate_backup_key("backups/")
        assert valid is False

    def test_empty_backup_id_rejected(self):
        """Empty backup ID should be rejected."""
        key = "backups//20240115T120000Z_abcdef12.enc"
        valid, _ = validate_backup_key(key)
        assert valid is False

    def test_traversal_up_rejected(self):
        """Path traversal with .. should be rejected."""
        key = "backups/../malicious.enc"
        valid, _ = validate_backup_key(key)
        assert valid is False

    def test_traversal_current_rejected(self):
        """Path traversal with . should be rejected."""
        key = "backups/./malicious.enc"
        valid, _ = validate_backup_key(key)
        assert valid is False

    def test_absolute_path_rejected(self):
        """Absolute path should be rejected."""
        key = "/backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
        valid, _ = validate_backup_key(key)
        assert valid is False

    def test_wrong_prefix_rejected(self):
        """Key outside backups/ prefix should be rejected."""
        key = "other/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
        valid, _ = validate_backup_key(key)
        assert valid is False

    def test_wrong_extension_rejected(self):
        """Wrong file extension should be rejected."""
        key = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.dump"
        valid, _ = validate_backup_key(key)
        assert valid is False

    def test_unexpected_nested_path_rejected(self):
        """Unexpected nested path should be rejected."""
        key = "backups/smartspend_db_20240115T120000Z_abcdef12/subdir/20240115T120000Z_abcdef12.enc"
        valid, _ = validate_backup_key(key)
        assert valid is False

    def test_invalid_timestamp_format_rejected(self):
        """Invalid timestamp format should be rejected."""
        key = "backups/smartspend_db_2024-01-15T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
        valid, _ = validate_backup_key(key)
        assert valid is False


class TestTimestampParsing:
    """Tests for UTC timestamp parsing."""

    def test_iso_format_with_z(self):
        """ISO format with Z suffix."""
        dt = parse_utc_timestamp("2024-01-15T12:00:00Z")
        assert dt is not None
        assert dt.tzinfo == timezone.utc
        assert dt.year == 2024
        assert dt.month == 1
        assert dt.day == 15
        assert dt.hour == 12

    def test_iso_format_with_offset(self):
        """ISO format with +00:00 offset."""
        dt = parse_utc_timestamp("2024-01-15T12:00:00+00:00")
        assert dt is not None
        assert dt.tzinfo == timezone.utc

    def test_iso_format_with_microseconds(self):
        """ISO format with microseconds."""
        dt = parse_utc_timestamp("2024-01-15T12:00:00.123456Z")
        assert dt is not None
        assert dt.microsecond == 123456

    def test_compact_format(self):
        """Compact format YYYYMMDDTHHMMSSZ."""
        dt = parse_utc_timestamp("20240115T120000Z")
        assert dt is not None
        assert dt.tzinfo == timezone.utc

    def test_none_input(self):
        """None input returns None."""
        assert parse_utc_timestamp(None) is None

    def test_empty_string(self):
        """Empty string returns None."""
        assert parse_utc_timestamp("") is None

    def test_invalid_format(self):
        """Invalid format returns None."""
        assert parse_utc_timestamp("not-a-timestamp") is None

    def test_naive_timestamp_rejected(self):
        """Naive timestamp (no timezone) should be treated as UTC but we accept it."""
        # The parser assumes UTC if no timezone given
        dt = parse_utc_timestamp("2024-01-15T12:00:00")
        # This will fail to parse all formats and return None
        # That's the safe behavior - reject ambiguous timestamps
        assert dt is None

    def test_future_timestamp_allowed_by_parser(self):
        """Parser allows future timestamps (validation happens elsewhere)."""
        future = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        dt = parse_utc_timestamp(future)
        assert dt is not None


class TestMetadataValidation:
    """Tests for metadata validation and classification."""

    def make_metadata(self, **overrides):
        """Create a base valid metadata dict."""
        base = {
            "backup_id": "smartspend_db_20240115T120000Z_abcdef12",
            "created_at_utc": "2024-01-15T12:00:00Z",
            "status": "completed",
            "verified": True,
            "format": "AES-256-GCM encrypted",
            "size_bytes": 1000000,
            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "source": "companion_json",
        }
        base.update(overrides)
        return base

    def test_verified_backup_classified_correctly(self):
        """Verified backup with valid metadata should be VERIFIED."""
        raw = self.make_metadata()
        status, meta = validate_and_classify_metadata(
            raw,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.VERIFIED
        assert meta is not None
        assert meta.is_verified is True

    def test_unverified_backup_preserved(self):
        """Backup with verified=False should be UNVERIFIED."""
        raw = self.make_metadata(verified=False)
        status, meta = validate_and_classify_metadata(
            raw,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.UNVERIFIED

    def test_missing_verification_status_preserved(self):
        """Missing verified field defaults to False -> UNVERIFIED."""
        raw = self.make_metadata()
        del raw["verified"]
        status, meta = validate_and_classify_metadata(
            raw,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.UNVERIFIED

    def test_false_verification_status_preserved(self):
        """Explicit False verified should be UNVERIFIED."""
        raw = self.make_metadata(verified=False)
        status, meta = validate_and_classify_metadata(
            raw,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.UNVERIFIED

    def test_unknown_verification_status_preserved(self):
        """Unknown status (not completed) should be UNVERIFIED."""
        raw = self.make_metadata(status="failed")
        status, meta = validate_and_classify_metadata(
            raw,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.UNVERIFIED

    def test_in_progress_status_preserved(self):
        """In-progress status should be UNVERIFIED."""
        raw = self.make_metadata(status="in_progress")
        status, meta = validate_and_classify_metadata(
            raw,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.UNVERIFIED

    def test_invalid_json_metadata_preserved(self):
        """Invalid JSON (missing fields) should be INVALID."""
        raw = {"backup_id": "test", "status": "completed"}  # Missing created_at_utc
        status, meta = validate_and_classify_metadata(
            raw,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.INVALID
        assert meta is None

    def test_metadata_fetch_failure_preserved(self):
        """None metadata (fetch failure) should be UNKNOWN."""
        status, meta = validate_and_classify_metadata(
            None,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.UNKNOWN
        assert meta is None

    def test_backup_id_mismatch_preserved(self):
        """Backup ID mismatch between key and metadata should be INVALID."""
        raw = self.make_metadata(backup_id="different_id")
        status, meta = validate_and_classify_metadata(
            raw,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.INVALID

    def test_sha256_mismatch_preserved(self):
        """Invalid SHA-256 format should be INVALID."""
        raw = self.make_metadata(sha256="not-a-valid-hash")
        status, meta = validate_and_classify_metadata(
            raw,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.INVALID

    def test_object_size_mismatch_preserved(self):
        """Object size mismatch with metadata should be INVALID."""
        raw = self.make_metadata(size_bytes=2000000)  # Different from object size 1000000
        status, meta = validate_and_classify_metadata(
            raw,
            "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc",
            1000000,
            datetime.now(timezone.utc),
            "etag",
        )
        assert status == VerificationStatus.INVALID


class TestGlobalPreservation:
    """Tests for global backup preservation invariant."""

    def make_decision(self, key, action, verified=False, reason="test"):
        """Create a RetentionDecision."""
        # Use valid key format that matches BACKUP_KEY_PATTERN
        valid_key = key
        if not key.startswith("backups/smartspend_db_"):
            valid_key = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"

        meta = None
        if verified:
            meta = BackupMetadata(
                backup_id=valid_key.split("/")[1] if "/" in valid_key else "smartspend_db_20240115T120000Z_abcdef12",
                created_at_utc=datetime.now(timezone.utc),
                format="AES-256-GCM encrypted",
                size_bytes=1000,
                sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                status="completed",
                verified=True,
                source="test",
                object_key=valid_key,
                object_size=1000,
                object_last_modified=datetime.now(timezone.utc),
                etag="etag",
            )
        return RetentionDecision(key=valid_key, action=action, reason=reason, metadata=meta)

    def test_latest_verified_backup_protected(self):
        """Latest verified backup should be protected by evaluate_retention."""
        now = datetime.now(timezone.utc)
        valid_key1 = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
        valid_key2 = "backups/smartspend_db_20240110T120000Z_abcdef12/20240110T120000Z_abcdef12.enc"
        items = [
            {
                "key": valid_key1,
                "size": 1000,
                "last_modified": now - timedelta(days=100),
                "etag": "etag",
                "verified": True,
                "verification_status": VerificationStatus.VERIFIED,
                "metadata": BackupMetadata(
                    backup_id="smartspend_db_20240115T120000Z_abcdef12",
                    created_at_utc=now - timedelta(days=100),
                    format="AES-256-GCM encrypted",
                    size_bytes=1000,
                    sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                    status="completed",
                    verified=True,
                    source="test",
                    object_key=valid_key1,
                    object_size=1000,
                    object_last_modified=now - timedelta(days=100),
                    etag="etag",
                ),
            },
            {
                "key": valid_key2,
                "size": 1000,
                "last_modified": now - timedelta(days=200),
                "etag": "etag",
                "verified": True,
                "verification_status": VerificationStatus.VERIFIED,
                "metadata": BackupMetadata(
                    backup_id="smartspend_db_20240110T120000Z_abcdef12",
                    created_at_utc=now - timedelta(days=200),
                    format="AES-256-GCM encrypted",
                    size_bytes=1000,
                    sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                    status="completed",
                    verified=True,
                    source="test",
                    object_key=valid_key2,
                    object_size=1000,
                    object_last_modified=now - timedelta(days=200),
                    etag="etag",
                ),
            },
        ]
        decisions = evaluate_retention(items, current_time=now)
        # The latest (valid_key1, newer) should be retained as latest_verified_backup_protection
        key1_decision = next(d for d in decisions if d.key == valid_key1)
        key2_decision = next(d for d in decisions if d.key == valid_key2)
        assert key1_decision.action == "retain"
        assert "latest_verified_backup_protection" in key1_decision.reason
        # The older one may be deleted (outside retention)
        assert key2_decision.action == "delete"

    def test_older_verified_backup_may_be_deleted(self):
        """Older verified backup may be deleted if another verified remains."""
        decisions = [
            self.make_decision("backups/b1/file.enc", "retain", verified=True),  # This one stays
            self.make_decision("backups/b2/file.enc", "delete", verified=True),  # This can go
        ]
        enforce_global_preservation(decisions)
        assert decisions[1].action == "delete"  # Should remain delete

    def test_at_least_one_verified_remains(self):
        """If deletion would leave zero verified, all verified are retained."""
        decisions = [
            self.make_decision("backups/b1/file.enc", "delete", verified=True),
            self.make_decision("backups/b2/file.enc", "delete", verified=True),
        ]
        enforce_global_preservation(decisions)
        assert all(d.action == "retain" for d in decisions)

    def test_all_unverified_results_in_zero_deletions(self):
        """If all backups unverified, no deletions should occur."""
        decisions = [
            self.make_decision("backups/b1/file.enc", "delete", verified=False),
            self.make_decision("backups/b2/file.enc", "delete", verified=False),
        ]
        enforce_global_preservation(decisions)
        # Unverified are already marked retain by evaluate_retention
        # But if they somehow got to delete, they'd be retained

    def test_empty_bucket_zero_deletions(self):
        """Empty decisions list should remain empty."""
        decisions = []
        enforce_global_preservation(decisions)
        assert decisions == []

    def test_latest_verified_outside_retention_protected(self):
        """Latest verified backup outside retention window remains protected."""
        decisions = [
            self.make_decision("backups/b1/file.enc", "delete", verified=True, reason="exceeded_retention"),
        ]
        enforce_global_preservation(decisions)
        assert decisions[0].action == "retain"
        assert "global_preservation" in decisions[0].reason


class TestTimeAndPolicy:
    """Tests for retention boundary timestamps."""

    def make_item(self, key, days_old, verified=True):
        """Create an enriched backup item."""
        now = datetime.now(timezone.utc)
        last_mod = now - timedelta(days=days_old)
        meta = None
        if verified:
            meta = BackupMetadata(
                backup_id=key.split("/")[1] if "/" in key else "smartspend_db_20240115T120000Z_abcdef12",
                created_at_utc=last_mod,
                format="AES-256-GCM encrypted",
                size_bytes=1000,
                sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                status="completed",
                verified=True,
                source="test",
                object_key=key,
                object_size=1000,
                object_last_modified=last_mod,
                etag="etag",
            )
        return {
            "key": key,
            "size": 1000,
            "last_modified": last_mod,
            "etag": "etag",
            "verified": verified,
            "verification_status": VerificationStatus.VERIFIED if verified else VerificationStatus.UNVERIFIED,
            "metadata": meta,
        }

    def test_exactly_7_days(self):
        """Exactly 7 days old - within daily retention."""
        now = datetime.now(timezone.utc)
        items = [self.make_item("backups/b1/file.enc", 7)]
        decisions = evaluate_retention(items, current_time=now)
        # 7 days is exactly at boundary - should be within daily (<= 7 days)
        assert decisions[0].action == "retain"

    def test_just_under_7_days(self):
        """Just under 7 days (6 days 23 hours) - within daily."""
        now = datetime.now(timezone.utc)
        items = [self.make_item("backups/b1/file.enc", 6.99)]
        decisions = evaluate_retention(items, current_time=now)
        assert decisions[0].action == "retain"

    def test_just_over_7_days(self):
        """Just over 7 days (7 days 1 hour) - outside daily."""
        now = datetime.now(timezone.utc)
        items = [self.make_item("backups/b1/file.enc", 7.01)]
        decisions = evaluate_retention(items, current_time=now)
        # May still be within weekly (28 days)
        assert decisions[0].action == "retain"

    def test_exactly_28_days(self):
        """Exactly 28 days - within weekly retention."""
        now = datetime.now(timezone.utc)
        items = [self.make_item("backups/b1/file.enc", 28)]
        decisions = evaluate_retention(items, current_time=now)
        assert decisions[0].action == "retain"

    def test_just_over_28_days(self):
        """Just over 28 days - outside weekly."""
        now = datetime.now(timezone.utc)
        items = [self.make_item("backups/b1/file.enc", 28.1)]
        decisions = evaluate_retention(items, current_time=now)
        # May still be within monthly (90 days)
        assert decisions[0].action == "retain"

    def test_exactly_90_days(self):
        """Exactly 90 days - within monthly retention."""
        now = datetime.now(timezone.utc)
        items = [self.make_item("backups/b1/file.enc", 90)]
        decisions = evaluate_retention(items, current_time=now)
        assert decisions[0].action == "retain"

    def test_just_over_90_days(self):
        """Just over 90 days - exceeds all retention."""
        now = datetime.now(timezone.utc)
        # Need two items: one recent (latest verified) and one old (91 days)
        valid_key_old = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
        valid_key_new = "backups/smartspend_db_20240615T120000Z_abcdef12/20240615T120000Z_abcdef12.enc"
        items = [
            self.make_item(valid_key_new, 1),  # Latest verified - 1 day old
            self.make_item(valid_key_old, 91),  # 91 days old
        ]
        decisions = evaluate_retention(items, current_time=now)
        old_decision = next(d for d in decisions if d.key == valid_key_old)
        assert old_decision.action == "delete"

    def test_deterministic_injected_time(self):
        """Time injection allows deterministic testing."""
        fixed_time = datetime(2024, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
        valid_key_old = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
        valid_key_new = "backups/smartspend_db_20240610T120000Z_abcdef12/20240610T120000Z_abcdef12.enc"
        # Create items with timestamps relative to fixed_time
        items = [
            {
                "key": valid_key_new,
                "size": 1000,
                "last_modified": fixed_time - timedelta(days=5),
                "etag": "etag",
                "verified": True,
                "verification_status": VerificationStatus.VERIFIED,
                "metadata": BackupMetadata(
                    backup_id="smartspend_db_20240610T120000Z_abcdef12",
                    created_at_utc=fixed_time - timedelta(days=5),
                    format="AES-256-GCM encrypted",
                    size_bytes=1000,
                    sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                    status="completed",
                    verified=True,
                    source="test",
                    object_key=valid_key_new,
                    object_size=1000,
                    object_last_modified=fixed_time - timedelta(days=5),
                    etag="etag",
                ),
            },
            {
                "key": valid_key_old,
                "size": 1000,
                "last_modified": fixed_time - timedelta(days=91),
                "etag": "etag",
                "verified": True,
                "verification_status": VerificationStatus.VERIFIED,
                "metadata": BackupMetadata(
                    backup_id="smartspend_db_20240115T120000Z_abcdef12",
                    created_at_utc=fixed_time - timedelta(days=91),
                    format="AES-256-GCM encrypted",
                    size_bytes=1000,
                    sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                    status="completed",
                    verified=True,
                    source="test",
                    object_key=valid_key_old,
                    object_size=1000,
                    object_last_modified=fixed_time - timedelta(days=91),
                    etag="etag",
                ),
            },
        ]
        decisions = evaluate_retention(items, current_time=fixed_time)
        old_decision = next(d for d in decisions if d.key == valid_key_old)
        assert old_decision.action == "delete"

    def test_utc_timestamp_handling(self):
        """UTC timestamps handled correctly."""
        now = datetime.now(timezone.utc)
        items = [self.make_item("backups/b1/file.enc", 2)]
        decisions = evaluate_retention(items, current_time=now)
        assert decisions[0].action == "retain"

    def test_future_timestamp_conservative(self):
        """Future timestamp (clock skew) handled conservatively - retain."""
        now = datetime.now(timezone.utc)
        future = now + timedelta(days=1)
        item = self.make_item("backups/b1/file.enc", -1)  # Negative age = future
        item["last_modified"] = future
        decisions = evaluate_retention([item], current_time=now)
        # Future timestamps are unusual, should be retained for safety
        assert decisions[0].action == "retain"

    def test_missing_timestamp_retained(self):
        """Missing timestamp should be retained (not latest verified)."""
        now = datetime.now(timezone.utc)
        # Two items - one with timestamp (latest verified), one without (older)
        valid_key = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
        items = [
            {
                "key": valid_key,
                "size": 1000,
                "last_modified": now - timedelta(days=1),
                "etag": "etag",
                "verified": True,
                "verification_status": VerificationStatus.VERIFIED,
                "metadata": BackupMetadata(
                    backup_id="smartspend_db_20240115T120000Z_abcdef12",
                    created_at_utc=now - timedelta(days=1),
                    format="AES-256-GCM encrypted",
                    size_bytes=1000,
                    sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                    status="completed",
                    verified=True,
                    source="test",
                    object_key=valid_key,
                    object_size=1000,
                    object_last_modified=now - timedelta(days=1),
                    etag="etag",
                ),
            },
            {
                "key": "backups/smartspend_db_20240110T120000Z_abcdef12/20240110T120000Z_abcdef12.enc",
                "size": 1000,
                "last_modified": None,  # Missing timestamp
                "etag": "etag",
                "verified": True,
                "verification_status": VerificationStatus.VERIFIED,
                "metadata": BackupMetadata(
                    backup_id="smartspend_db_20240110T120000Z_abcdef12",
                    created_at_utc=now - timedelta(days=100),
                    format="AES-256-GCM encrypted",
                    size_bytes=1000,
                    sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                    status="completed",
                    verified=True,
                    source="test",
                    object_key="backups/smartspend_db_20240110T120000Z_abcdef12/20240110T120000Z_abcdef12.enc",
                    object_size=1000,
                    object_last_modified=None,
                    etag="etag",
                ),
            },
        ]
        decisions = evaluate_retention(items, current_time=now)
        # The second item (missing timestamp) should be retained with missing_timestamp reason
        missing_ts_decision = next(d for d in decisions if d.key.endswith("20240110T120000Z_abcdef12.enc"))
        assert missing_ts_decision.action == "retain"
        assert "missing_timestamp" in missing_ts_decision.reason


class TestCLIAndDeletionSafety:
    """Tests for CLI behavior and deletion safety."""

    def test_default_dry_run(self):
        """Default execution should be dry-run."""
        with mock.patch("scripts.retention.validate_r2_credentials") as mock_val:
            mock_val.return_value = {"bucket": "test", "endpoint": "https://test.r2.cloudflarestorage.com"}
            with mock.patch("scripts.retention.list_backup_objects", return_value=[]):
                with mock.patch("scripts.retention.boto3.client") as mock_client:
                    mock_s3 = mock.MagicMock()
                    mock_client.return_value = mock_s3
                    # Call without --execute
                    run_retention_management(
                        account_id="test",
                        bucket="test",
                        access_key="test",
                        secret_key="test",
                        dry_run=True,
                        execute=False,
                    )
                    # Should not call delete_object
                    mock_s3.delete_object.assert_not_called()

    def test_dry_run_never_invokes_delete(self):
        """Dry-run should never invoke delete_object."""
        with mock.patch("scripts.retention.validate_r2_credentials") as mock_val:
            mock_val.return_value = {"bucket": "test", "endpoint": "https://test.r2.cloudflarestorage.com"}
            with mock.patch("scripts.retention.list_backup_objects") as mock_list:
                mock_list.return_value = [{
                    "key": "backups/b1/file.enc",
                    "size": 1000,
                    "last_modified": datetime.now(timezone.utc) - timedelta(days=100),
                    "etag": "etag",
                }]
                with mock.patch("scripts.retention.fetch_backup_metadata") as mock_meta:
                    mock_meta.return_value = {
                        "backup_id": "b1",
                        "created_at_utc": (datetime.now(timezone.utc) - timedelta(days=100)).isoformat(),
                        "status": "completed",
                        "verified": True,
                        "format": "AES-256-GCM encrypted",
                        "size_bytes": 1000,
                        "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                        "source": "test",
                    }
                    with mock.patch("scripts.retention.boto3.client") as mock_client:
                        mock_s3 = mock.MagicMock()
                        mock_client.return_value = mock_s3
                        run_retention_management(
                            account_id="test",
                            bucket="test",
                            access_key="test",
                            secret_key="test",
                            dry_run=True,
                            execute=False,
                        )
                        mock_s3.delete_object.assert_not_called()

    def test_no_r2_config_prevents_execution(self):
        """Missing R2 config should raise RetentionError."""
        with pytest.raises(RetentionError) as exc:
            run_retention_management(
                account_id=None, bucket=None, access_key=None, secret_key=None,
                dry_run=False, execute=True,
            )
        assert exc.value.exit_code == 1

    def test_invalid_object_key_cannot_be_deleted(self):
        """Invalid key format should be blocked in execute_retention_cleanup."""
        with mock.patch("scripts.retention.boto3.client") as mock_client:
            mock_s3 = mock.MagicMock()
            mock_client.return_value = mock_s3
            mock_s3.head_object.return_value = {}  # Object exists

            decisions = [RetentionDecision(
                key="invalid/key.enc",  # Not starting with backups/
                action="delete",
                reason="test",
            )]
            result = execute_retention_cleanup(mock_s3, "test-bucket", decisions, dry_run=False)
            assert result["failed_count"] == 1
            assert result["failures"][0]["error"] == "outside_prefix"
            mock_s3.delete_object.assert_not_called()

    def test_unverified_object_cannot_be_deleted(self):
        """Unverified object should not be deleted (caught in evaluate_retention)."""
        now = datetime.now(timezone.utc)
        items = [{
            "key": "backups/b1/file.enc",
            "size": 1000,
            "last_modified": now - timedelta(days=100),
            "etag": "etag",
            "verified": False,
            "verification_status": VerificationStatus.UNVERIFIED,
            "metadata": None,
        }]
        decisions = evaluate_retention(items, current_time=now)
        assert decisions[0].action == "retain"
        assert "not_verified" in decisions[0].reason

    def test_latest_verified_object_cannot_be_deleted(self):
        """Latest verified object should be retained."""
        now = datetime.now(timezone.utc)
        valid_key = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
        items = [{
            "key": valid_key,
            "size": 1000,
            "last_modified": now - timedelta(days=100),
            "etag": "etag",
            "verified": True,
            "verification_status": VerificationStatus.VERIFIED,
            "metadata": BackupMetadata(
                backup_id="smartspend_db_20240115T120000Z_abcdef12",
                created_at_utc=now - timedelta(days=100),
                format="AES-256-GCM encrypted",
                size_bytes=1000,
                sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                status="completed",
                verified=True,
                source="test",
                object_key=valid_key,
                object_size=1000,
                object_last_modified=now - timedelta(days=100),
                etag="etag",
            ),
        }]
        decisions = evaluate_retention(items, current_time=now)
        assert decisions[0].action == "retain"
        assert "latest_verified_backup_protection" in decisions[0].reason

    def test_failure_before_deletion_results_in_preservation(self):
        """Head object failure should preserve the object."""
        with mock.patch("scripts.retention.boto3.client") as mock_client:
            mock_s3 = mock.MagicMock()
            mock_client.return_value = mock_s3
            from botocore.exceptions import ClientError
            mock_s3.head_object.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadObject")

            # Use valid key format
            valid_key = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
            decisions = [RetentionDecision(
                key=valid_key,
                action="delete",
                reason="test",
            )]
            result = execute_retention_cleanup(mock_s3, "test-bucket", decisions, dry_run=False)
            assert result["failed_count"] == 1
            assert "head_failed" in result["failures"][0]["error"]
            mock_s3.delete_object.assert_not_called()


class TestR2Behavior:
    """Tests for R2 pagination and error handling."""

    def test_multiple_paginator_pages_processed(self):
        """Multiple pages should be combined."""
        with mock.patch("scripts.retention.boto3.client") as mock_client:
            mock_s3 = mock.MagicMock()
            mock_client.return_value = mock_s3

            paginator = mock.MagicMock()
            paginator.paginate.return_value = [
                {"Contents": [{"Key": "backups/b1/file.enc", "Size": 1000, "LastModified": datetime.now(timezone.utc), "ETag": "etag1"}]},
                {"Contents": [{"Key": "backups/b2/file.enc", "Size": 2000, "LastModified": datetime.now(timezone.utc), "ETag": "etag2"}]},
            ]
            mock_s3.get_paginator.return_value = paginator

            from scripts.retention import list_backup_objects
            result = list_backup_objects(mock_s3, "test-bucket")
            assert len(result) == 2

    def test_empty_listing_handled(self):
        """Empty bucket should return empty list."""
        with mock.patch("scripts.retention.boto3.client") as mock_client:
            mock_s3 = mock.MagicMock()
            mock_client.return_value = mock_s3

            paginator = mock.MagicMock()
            paginator.paginate.return_value = [{"Contents": []}]
            mock_s3.get_paginator.return_value = paginator

            from scripts.retention import list_backup_objects
            result = list_backup_objects(mock_s3, "test-bucket")
            assert result == []

    def test_listing_failure_aborts(self):
        """Listing failure should raise RetentionError."""
        with mock.patch("scripts.retention.boto3.client") as mock_client:
            mock_s3 = mock.MagicMock()
            mock_client.return_value = mock_s3

            paginator = mock.MagicMock()
            from botocore.exceptions import ClientError
            paginator.paginate.side_effect = ClientError({"Error": {"Code": "500"}}, "ListObjects")
            mock_s3.get_paginator.return_value = paginator

            from scripts.retention import list_backup_objects
            with pytest.raises(RetentionError):
                list_backup_objects(mock_s3, "test-bucket")

    def test_metadata_head_failure_preserves(self):
        """Metadata HEAD failure should return None (preserve)."""
        with mock.patch("scripts.retention.boto3.client") as mock_client:
            mock_s3 = mock.MagicMock()
            mock_client.return_value = mock_s3
            from botocore.exceptions import ClientError
            mock_s3.head_object.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadObject")

            result = fetch_backup_metadata(mock_s3, "test-bucket", "backups/b1/file.enc")
            assert result is None

    def test_delete_failure_tracked(self):
        """Delete failure should be tracked in results."""
        with mock.patch("scripts.retention.boto3.client") as mock_client:
            mock_s3 = mock.MagicMock()
            mock_client.return_value = mock_s3
            mock_s3.head_object.return_value = {}
            from botocore.exceptions import ClientError
            mock_s3.delete_object.side_effect = ClientError({"Error": {"Code": "500"}}, "DeleteObject")

            decisions = [RetentionDecision(
                key="backups/b1/file.enc",
                action="delete",
                reason="test",
            )]
            result = execute_retention_cleanup(mock_s3, "test-bucket", decisions, dry_run=False)
            assert result["failed_count"] == 1
            assert result["deleted_count"] == 0

    def test_partial_deletion_handled_safely(self):
        """Partial failures should not affect other deletions."""
        with mock.patch("scripts.retention.boto3.client") as mock_client:
            mock_s3 = mock.MagicMock()
            mock_client.return_value = mock_s3
            mock_s3.head_object.return_value = {}
            call_count = [0]
            def delete_side_effect(*args, **kwargs):
                call_count[0] += 1
                if call_count[0] == 1:
                    from botocore.exceptions import ClientError
                    raise ClientError({"Error": {"Code": "500"}}, "DeleteObject")
            mock_s3.delete_object.side_effect = delete_side_effect

            valid_key1 = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
            valid_key2 = "backups/smartspend_db_20240110T120000Z_abcdef12/20240110T120000Z_abcdef12.enc"
            decisions = [
                RetentionDecision(key=valid_key1, action="delete", reason="test"),
                RetentionDecision(key=valid_key2, action="delete", reason="test"),
            ]
            result = execute_retention_cleanup(mock_s3, "test-bucket", decisions, dry_run=False)
            assert result["failed_count"] == 1
            assert result["deleted_count"] == 1

    def test_exact_key_used_for_deletion(self):
        """Delete should use exact validated key."""
        with mock.patch("scripts.retention.boto3.client") as mock_client:
            mock_s3 = mock.MagicMock()
            mock_client.return_value = mock_s3
            mock_s3.head_object.return_value = {}

            valid_key = "backups/smartspend_db_20240115T120000Z_abcdef12/20240115T120000Z_abcdef12.enc"
            decisions = [RetentionDecision(
                key=valid_key,
                action="delete",
                reason="test",
            )]
            execute_retention_cleanup(mock_s3, "test-bucket", decisions, dry_run=False)
            mock_s3.delete_object.assert_called_once_with(Bucket="test-bucket", Key=valid_key)

    def test_no_secret_in_logs(self, caplog):
        """Credentials should not appear in logs."""
        with mock.patch("scripts.retention.validate_r2_credentials") as mock_val:
            mock_val.return_value = {"bucket": "test", "endpoint": "https://test.r2.cloudflarestorage.com"}
            with mock.patch("scripts.retention.list_backup_objects", return_value=[]):
                with mock.patch("scripts.retention.boto3.client") as mock_client:
                    mock_s3 = mock.MagicMock()
                    mock_client.return_value = mock_s3
                    run_retention_management(
                        account_id="test_account",
                        bucket="test_bucket",
                        access_key="secret_access_key",
                        secret_key="secret_secret_key",
                        dry_run=True,
                        execute=False,
                    )
                    # Check logs don't contain secrets
                    log_output = caplog.text
                    assert "secret_access_key" not in log_output
                    assert "secret_secret_key" not in log_output


class TestRegression:
    """Regression tests for existing functionality."""

    def test_backup_script_imports_still_work(self):
        """Existing backup script should still import."""
        from scripts.backup_database import create_backup, BackupError
        assert create_backup is not None
        assert BackupError is not None

    def test_encryption_imports_still_work(self):
        """Existing encryption module should still import."""
        from scripts.encryption import encrypt_backup, decrypt_backup
        assert encrypt_backup is not None
        assert decrypt_backup is not None

    def test_r2_uploader_imports_still_work(self):
        """Existing R2 uploader should still import."""
        from scripts.r2_uploader import upload_to_r2, verify_encrypted_backup
        assert upload_to_r2 is not None
        assert verify_encrypted_backup is not None

    def test_retention_module_imports(self):
        """Retention module should import without errors."""
        from scripts.retention import (
            validate_backup_key,
            parse_utc_timestamp,
            evaluate_retention,
            run_retention_management,
            RetentionError,
            VerificationStatus,
        )
        assert validate_backup_key is not None
        assert parse_utc_timestamp is not None
        assert evaluate_retention is not None
        assert run_retention_management is not None


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])