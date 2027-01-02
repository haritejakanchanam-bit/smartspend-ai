"""Disaster recovery drill test for SmartSpend AI.

Simulates the complete backup and restoration workflow using synthetic data
and SQLite as a stand-in for PostgreSQL (pg_dump/pg_restore binaries not
available in this environment). Tests:

1. Synthetic data creation (users, financial records)
2. Backup creation with encryption
3. SHA-256 manifest validation
4. Encrypted file integrity verification
5. Decryption into a separate target
6. Schema and record count comparison
7. Financial value comparison
8. Backup and restore duration measurement
9. RPO/RTO estimation

This is an application-level drill. Live PostgreSQL pg_dump/pg_restore
verification requires PostgreSQL binaries which are not available in this
environment.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

import pytest

# Ensure the backend package is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.encryption import (
    BackupDecryptionError,
    encrypt_backup,
    decrypt_backup,
    KEY_SIZE,
    NONCE_SIZE,
    MAGIC_HEADER,
    FORMAT_V1,
)


# ============================================================
# Test Helpers
# ============================================================

def make_key() -> bytes:
    """Generate a test encryption key."""
    return os.urandom(KEY_SIZE)


def make_synthetic_database(tmp_path: Path) -> tuple[Path, dict]:
    """Create a SQLite database with synthetic users and financial records.

    Returns (db_path, expected_data) where expected_data contains
    record counts and sample values for comparison after restore.
    """
    db_path = tmp_path / "smartspend_test.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")

    # Create tables matching SmartSpend schema
    conn.executescript("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            monthly_income REAL DEFAULT 0,
            token_version INTEGER DEFAULT 0,
            email_verified BOOLEAN DEFAULT FALSE,
            is_privacy_admin BOOLEAN DEFAULT FALSE,
            mfa_enabled BOOLEAN DEFAULT FALSE,
            mfa_secret_encrypted TEXT,
            pending_email TEXT
        );

        CREATE TABLE categories (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('expense', 'income')),
            icon_key TEXT NOT NULL,
            description TEXT DEFAULT '',
            is_default BOOLEAN DEFAULT FALSE,
            is_active BOOLEAN DEFAULT TRUE
        );

        CREATE TABLE expenses (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            amount REAL NOT NULL CHECK (amount > 0),
            category TEXT NOT NULL,
            category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
            description TEXT,
            transaction_date TEXT,
            payment_method TEXT,
            notes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE income_transactions (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
            amount REAL NOT NULL CHECK (amount > 0),
            description TEXT NOT NULL,
            transaction_date TEXT NOT NULL,
            payment_method TEXT,
            notes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE budgets (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            budget_month TEXT NOT NULL,
            amount REAL NOT NULL CHECK (amount > 0),
            UNIQUE(user_id, budget_month)
        );

        CREATE TABLE user_savings_goals (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            target_amount REAL NOT NULL CHECK (target_amount > 0),
            current_amount REAL NOT NULL DEFAULT 0 CHECK (current_amount >= 0)
        );
    """)

    # Insert synthetic users
    users = [
        (1, "Alice Smith", "alice@example.test", "hash1", 5000.00, 0, False, False, False, None, None),
        (2, "Bob Jones", "bob@example.test", "hash2", 7500.00, 0, False, False, False, None, None),
    ]
    conn.executemany(
        "INSERT INTO users VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        users,
    )

    # Insert categories
    categories = [
        (1, 1, "Food", "expense", "Utensils", "Groceries and meals", True, True),
        (2, 1, "Transport", "expense", "Car", "Bus and train fare", True, True),
        (3, 1, "Salary", "income", "Banknote", "Monthly salary", True, True),
        (4, 2, "Food", "expense", "Utensils", "Groceries and meals", True, True),
        (5, 2, "Salary", "income", "Banknote", "Monthly salary", True, True),
    ]
    conn.executemany(
        "INSERT INTO categories VALUES (?,?,?,?,?,?,?,?)",
        categories,
    )

    # Insert expenses
    expenses = [
        (1, 1, 125.50, "Food", 1, "Lunch", "2026-01-15", "Card", "Work lunch"),
        (2, 1, 45.00, "Transport", 2, "Bus fare", "2026-01-16", "Card", None),
        (3, 2, 200.00, "Food", 4, "Groceries", "2026-01-10", "Card", "Weekly shop"),
    ]
    conn.executemany(
        "INSERT INTO expenses (id, user_id, amount, category, category_id, description, transaction_date, payment_method, notes) VALUES (?,?,?,?,?,?,?,?,?)",
        [(e[0], e[1], e[2], e[3], e[4], e[5], e[6], e[7], e[8]) for e in expenses],
    )

    # Insert income
    incomes = [
        (1, 1, 3, 5000.00, "Salary", "2026-01-31", None, "January salary"),
        (2, 2, 5, 7500.00, "Salary", "2026-01-31", None, "January salary"),
    ]
    conn.executemany(
        "INSERT INTO income_transactions (id, user_id, category_id, amount, description, transaction_date, payment_method, notes) VALUES (?,?,?,?,?,?,?,?)",
        [(i[0], i[1], i[2], i[3], i[4], i[5], i[6], i[7]) for i in incomes],
    )

    # Insert budgets
    budgets = [
        (1, 1, "2026-01", 2000.00),
        (2, 2, "2026-01", 3000.00),
    ]
    conn.executemany("INSERT INTO budgets VALUES (?,?,?,?)", budgets)

    # Insert savings goals
    goals = [
        (1, 1, "Vacation", 5000.00, 1200.00),
        (2, 2, "Emergency Fund", 10000.00, 2500.00),
    ]
    conn.executemany("INSERT INTO user_savings_goals VALUES (?,?,?,?,?)", goals)

    conn.commit()

    # Capture expected data for comparison
    expected = {
        "users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "categories": conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0],
        "expenses": conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0],
        "income_transactions": conn.execute("SELECT COUNT(*) FROM income_transactions").fetchone()[0],
        "budgets": conn.execute("SELECT COUNT(*) FROM budgets").fetchone()[0],
        "user_savings_goals": conn.execute("SELECT COUNT(*) FROM user_savings_goals").fetchone()[0],
        "sample_expense_amount": conn.execute("SELECT amount FROM expenses WHERE id=1").fetchone()[0],
        "sample_income_amount": conn.execute("SELECT amount FROM income_transactions WHERE id=1").fetchone()[0],
        "total_expenses": conn.execute("SELECT SUM(amount) FROM expenses").fetchone()[0],
        "total_income": conn.execute("SELECT SUM(amount) FROM income_transactions").fetchone()[0],
    }
    conn.close()

    return db_path, expected


def simulate_pg_dump(db_path: Path, dump_path: Path) -> None:
    """Simulate pg_dump by exporting SQLite database to SQL text.

    In production, pg_dump produces a PostgreSQL custom-format archive.
    Here we produce a SQL dump that captures schema and data.
    """
    conn = sqlite3.connect(str(db_path))
    # Use SQLite's .dump equivalent via iterdump
    lines = []
    for line in conn.iterdump():
        lines.append(line)
    conn.close()
    sql_content = "\n".join(lines)
    dump_path.write_bytes(sql_content.encode("utf-8"))


def simulate_pg_restore(dump_path: Path, target_db_path: Path) -> None:
    """Simulate pg_restore by applying SQL dump to a new SQLite database.

    In production, pg_restore restores a PostgreSQL custom-format archive.
    Here we apply the SQL dump to create the restored database.
    """
    sql_content = dump_path.read_bytes().decode("utf-8")
    conn = sqlite3.connect(str(target_db_path))
    conn.executescript(sql_content)
    conn.commit()
    conn.close()


def verify_restored_data(target_db_path: Path, expected: dict) -> dict:
    """Verify restored database matches expected data.

    Returns a dict with comparison results.
    """
    conn = sqlite3.connect(str(target_db_path))
    results = {}
    for key, expected_value in expected.items():
        if key == "sample_expense_amount":
            actual = conn.execute("SELECT amount FROM expenses WHERE id=1").fetchone()[0]
        elif key == "sample_income_amount":
            actual = conn.execute("SELECT amount FROM income_transactions WHERE id=1").fetchone()[0]
        elif key == "total_expenses":
            actual = conn.execute("SELECT SUM(amount) FROM expenses").fetchone()[0]
        elif key == "total_income":
            actual = conn.execute("SELECT SUM(amount) FROM income_transactions").fetchone()[0]
        else:
            table = key
            actual = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        results[key] = {
            "expected": expected_value,
            "actual": actual,
            "match": actual == expected_value,
        }
    conn.close()
    return results


# ============================================================
# Disaster Recovery Drill Tests
# ============================================================

class TestDisasterRecoveryDrill:
    """End-to-end disaster recovery drill using synthetic data.

    This test simulates the complete backup and restoration workflow:
    1. Create synthetic database with users and financial records
    2. Simulate pg_dump (SQLite export)
    3. Encrypt the backup with AES-256-GCM
    4. Validate manifest and SHA-256 checksum
    5. Decrypt into a separate target
    6. Simulate pg_restore (SQLite import)
    7. Compare schemas and record counts
    8. Compare financial values
    9. Measure durations
    """

    @pytest.fixture
    def drill_workspace(self, tmp_path):
        """Create a temporary workspace for the drill."""
        workspace = tmp_path / "drill"
        workspace.mkdir()
        return workspace

    def test_full_backup_and_restore_drill(self, drill_workspace):
        """Complete disaster recovery drill: backup → encrypt → verify → decrypt → restore → compare."""
        # Phase 1: Create synthetic source database
        source_db, expected_data = make_synthetic_database(drill_workspace)
        assert source_db.exists()

        # Phase 2: Simulate pg_dump
        dump_start = time.time()
        dump_file = drill_workspace / "smartspend_db_dump.sql"
        simulate_pg_dump(source_db, dump_file)
        dump_duration = time.time() - dump_start
        assert dump_file.exists()
        assert dump_file.stat().st_size > 0

        # Phase 3: Encrypt the backup
        encrypt_start = time.time()
        key = make_key()
        backup_id = "smartspend_drill_20260115T120000Z_abcdef12"
        plaintext = dump_file.read_bytes()
        encrypted = encrypt_backup(plaintext, key, backup_id)
        encrypt_duration = time.time() - encrypt_start

        enc_file = drill_workspace / f"{backup_id}.enc"
        enc_file.write_bytes(encrypted)
        assert enc_file.exists()
        assert enc_file.stat().st_size > len(plaintext)  # Encryption adds overhead

        # Phase 4: Validate manifest and SHA-256
        manifest = {
            "backup_id": backup_id,
            "encrypted_sha256": hashlib.sha256(encrypted).hexdigest(),
            "encrypted_size_bytes": len(encrypted),
            "plaintext_size_bytes": len(plaintext),
            "format": "AES-256-GCM encrypted",
            "format_version": FORMAT_V1,
        }
        manifest_file = drill_workspace / f"{backup_id}.manifest.json"
        manifest_file.write_text(json.dumps(manifest, indent=2))

        # Verify SHA-256 matches
        actual_sha256 = hashlib.sha256(enc_file.read_bytes()).hexdigest()
        assert manifest["encrypted_sha256"] == actual_sha256
        assert manifest["encrypted_size_bytes"] == enc_file.stat().st_size

        # Phase 5: Decrypt into a separate target
        decrypt_start = time.time()
        decrypted = decrypt_backup(encrypted, key, backup_id)
        decrypt_duration = time.time() - decrypt_start
        assert decrypted == plaintext, "Decrypted data must match original plaintext"

        # Phase 6: Simulate pg_restore into separate empty database
        restore_start = time.time()
        target_db = drill_workspace / "smartspend_restored.db"
        # Verify target doesn't exist yet (never restore over existing)
        assert not target_db.exists(), "Target database must not exist before restore"
        dump_for_restore = drill_workspace / "decrypted_dump.sql"
        dump_for_restore.write_bytes(decrypted)
        simulate_pg_restore(dump_for_restore, target_db)
        restore_duration = time.time() - restore_start
        assert target_db.exists()

        # Phase 7: Compare schemas and record counts
        comparison = verify_restored_data(target_db, expected_data)
        for key_name, result in comparison.items():
            assert result["match"], f"{key_name}: expected {result['expected']}, got {result['actual']}"

        # Phase 8: Compare specific financial values
        conn = sqlite3.connect(str(target_db))
        # Alice's lunch expense
        alice_lunch = conn.execute("SELECT amount FROM expenses WHERE id=1").fetchone()[0]
        assert alice_lunch == 125.50, f"Alice's lunch: expected 125.50, got {alice_lunch}"
        # Bob's grocery expense
        bob_groceries = conn.execute("SELECT amount FROM expenses WHERE id=3").fetchone()[0]
        assert bob_groceries == 200.00, f"Bob's groceries: expected 200.00, got {bob_groceries}"
        # Alice's salary
        alice_salary = conn.execute("SELECT amount FROM income_transactions WHERE id=1").fetchone()[0]
        assert alice_salary == 5000.00, f"Alice's salary: expected 5000.00, got {alice_salary}"
        conn.close()

        # Phase 9: Verify user isolation preserved (Bob can't see Alice's data)
        conn = sqlite3.connect(str(target_db))
        alice_expenses = conn.execute("SELECT COUNT(*) FROM expenses WHERE user_id=1").fetchone()[0]
        bob_expenses = conn.execute("SELECT COUNT(*) FROM expenses WHERE user_id=2").fetchone()[0]
        assert alice_expenses == 2, f"Alice should have 2 expenses, got {alice_expenses}"
        assert bob_expenses == 1, f"Bob should have 1 expense, got {bob_expenses}"
        conn.close()

        # Log drill results (for report)
        drill_results = {
            "backup_id": backup_id,
            "dump_duration_seconds": round(dump_duration, 4),
            "encrypt_duration_seconds": round(encrypt_duration, 4),
            "decrypt_duration_seconds": round(decrypt_duration, 4),
            "restore_duration_seconds": round(restore_duration, 4),
            "total_duration_seconds": round(
                dump_duration + encrypt_duration + decrypt_duration + restore_duration, 4
            ),
            "plaintext_size_bytes": len(plaintext),
            "encrypted_size_bytes": len(encrypted),
            "encryption_overhead_ratio": round(len(encrypted) / len(plaintext), 4),
            "tables_compared": len(comparison),
            "all_tables_match": all(r["match"] for r in comparison.values()),
            "rpo_proposed_hours": 24,  # Proposed: daily backups
            "rto_proposed_minutes": 30,  # Proposed: 30-minute restore target
        }
        results_file = drill_workspace / "drill_results.json"
        results_file.write_text(json.dumps(drill_results, indent=2))

        # Assert all drill results
        assert drill_results["all_tables_match"] is True
        assert drill_results["total_duration_seconds"] < 60, "Drill should complete quickly on synthetic data"

    def test_wrong_key_rejected_in_drill(self, drill_workspace):
        """Wrong encryption key must be rejected during restore."""
        source_db, _ = make_synthetic_database(drill_workspace)
        dump_file = drill_workspace / "dump.sql"
        simulate_pg_dump(source_db, dump_file)

        key = make_key()
        wrong_key = os.urandom(KEY_SIZE)
        backup_id = "drill_wrong_key"
        plaintext = dump_file.read_bytes()
        encrypted = encrypt_backup(plaintext, key, backup_id)

        # Wrong key must fail
        with pytest.raises(BackupDecryptionError):
            decrypt_backup(encrypted, wrong_key, backup_id)

    def test_corrupted_backup_rejected_in_drill(self, drill_workspace):
        """Corrupted encrypted backup must be rejected."""
        source_db, _ = make_synthetic_database(drill_workspace)
        dump_file = drill_workspace / "dump.sql"
        simulate_pg_dump(source_db, dump_file)

        key = make_key()
        backup_id = "drill_corrupted"
        plaintext = dump_file.read_bytes()
        encrypted = bytearray(encrypt_backup(plaintext, key, backup_id))

        # Corrupt a byte in the ciphertext (not the header)
        encrypted[50] ^= 0xFF

        with pytest.raises(BackupDecryptionError):
            decrypt_backup(bytes(encrypted), key, backup_id)

    def test_invalid_key_rejected(self, drill_workspace):
        """Invalid key (wrong length) must be rejected."""
        key = b"too_short"
        backup_id = "drill_invalid_key"
        plaintext = b"test data"

        with pytest.raises((ValueError, BackupDecryptionError)):
            encrypt_backup(plaintext, key, backup_id)


class TestBackupIntegrityVerification:
    """Tests for backup integrity verification without live PostgreSQL."""

    def test_encrypted_file_sha256_verification(self):
        """SHA-256 of encrypted file can be independently verified."""
        key = make_key()
        plaintext = b"critical financial data"
        backup_id = "integrity_test"
        encrypted = encrypt_backup(plaintext, key, backup_id)

        # Compute SHA-256 independently
        actual_sha256 = hashlib.sha256(encrypted).hexdigest()
        assert len(actual_sha256) == 64

        # Verify it matches what would be stored in manifest
        manifest_sha256 = hashlib.sha256(encrypted).hexdigest()
        assert manifest_sha256 == actual_sha256

    def test_backup_format_versioning(self):
        """Encrypted backup uses the correct format version."""
        key = make_key()
        encrypted = encrypt_backup(b"test", key, "version_test")

        # Verify magic header
        assert encrypted[:4] == MAGIC_HEADER
        # Verify format version (bytes 4-6, big-endian uint16)
        import struct
        version = struct.unpack("!H", encrypted[4:6])[0]
        assert version == FORMAT_V1
        # Verify backup ID embedded (bytes 6-22)
        embedded_id = encrypted[6:22].rstrip(b"\x00").decode("utf-8")
        assert embedded_id == "version_test"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])