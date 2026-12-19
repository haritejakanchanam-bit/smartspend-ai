import re
import unittest
from pathlib import Path


class PrivacyMigrationValidationTests(unittest.TestCase):
    def test_privacy_migration_is_atomic_additive_and_matches_model_ids(self):
        path = Path(__file__).resolve().parents[1] / "migrations" / "007_privacy_controls.sql"
        sql = path.read_text(encoding="utf-8")
        normalized = re.sub(r"--[^\n]*", "", sql).strip().lower()

        self.assertTrue(normalized.startswith("begin;"))
        self.assertTrue(normalized.endswith("commit;"))
        self.assertEqual(normalized.count("create table"), 2)
        self.assertEqual(normalized.count("create index"), 2)
        self.assertNotRegex(normalized, r"\b(drop|truncate)\s+|\bdelete\s+from\b|\bupdate\s+[a-z_]")
        self.assertIn("id serial primary key", normalized)
        self.assertIn("references users(id) on delete cascade", normalized)
        self.assertIn("references users(id) on delete set null", normalized)


if __name__ == "__main__":
    unittest.main()
