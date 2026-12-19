import re
import unittest
from pathlib import Path


class PrivacyOperationsMigrationTests(unittest.TestCase):
    def test_migration_is_atomic_and_changes_only_privacy_control_schema_and_state_labels(self):
        path = Path(__file__).resolve().parents[1] / "migrations" / "008_privacy_operations.sql"
        sql = path.read_text(encoding="utf-8").lower()
        normalized = re.sub(r"--[^\n]*", "", sql).strip()
        self.assertTrue(normalized.startswith("begin;"))
        self.assertTrue(normalized.endswith("commit;"))
        self.assertIn("alter column status type varchar(40)", normalized)
        self.assertIn("email_verified boolean not null default false", normalized)
        self.assertIn("is_privacy_admin boolean not null default false", normalized)
        self.assertIn("token_hash varchar(64) not null unique", normalized)
        self.assertIn("encrypted_payload text", normalized)
        self.assertIn("on delete cascade", normalized)
        self.assertNotRegex(normalized, r"\b(drop|truncate)\s+table\b|\bdelete\s+from\s+(expenses|income_transactions|users)\b")
        self.assertIn("when 'open' then 'submitted'", normalized)
        self.assertIn("when 'in_progress' then 'under_review'", normalized)


if __name__ == "__main__":
    unittest.main()
