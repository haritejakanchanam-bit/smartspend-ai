#!/usr/bin/env python3
"""
Unit tests for SQLAlchemy URL construction in test_migrations_local.py.
Tests that passwords with reserved URL characters are handled correctly.
"""

import unittest
from sqlalchemy.engine import URL


class TestLocalMigrationURL(unittest.TestCase):
    """Test URL construction handles special characters in passwords."""

    def test_password_with_at_sign(self):
        """Password containing @ should not break host parsing."""
        url = URL.create(
            drivername="postgresql+psycopg2",
            username="smartspend_test",
            password="p@ssword",
            host="127.0.0.1",
            port=5433,
            database="smartspend_test",
        )
        # The URL should render with password properly encoded
        # Use render_as_string with hide_password=False to see actual password encoding
        rendered = url.render_as_string(hide_password=False)
        self.assertIn("p%40ssword", rendered)  # @ should be URL-encoded as %40
        self.assertIn("@127.0.0.1:5433", rendered)  # Host should be intact

    def test_password_with_colon(self):
        """Password containing : should not break port parsing."""
        url = URL.create(
            drivername="postgresql+psycopg2",
            username="smartspend_test",
            password="pass:word",
            host="127.0.0.1",
            port=5433,
            database="smartspend_test",
        )
        # Use render_as_string with hide_password=False to see actual password encoding
        rendered = url.render_as_string(hide_password=False)
        self.assertIn("pass%3Aword", rendered)  # : should be URL-encoded as %3A
        self.assertIn("@127.0.0.1:5433", rendered)

    def test_password_with_slash(self):
        """Password containing / should not break database parsing."""
        url = URL.create(
            drivername="postgresql+psycopg2",
            username="smartspend_test",
            password="pass/word",
            host="127.0.0.1",
            port=5433,
            database="smartspend_test",
        )
        # Use render_as_string with hide_password=False to see actual password encoding
        rendered = url.render_as_string(hide_password=False)
        self.assertIn("pass%2Fword", rendered)  # / should be URL-encoded as %2F
        self.assertIn("/smartspend_test", rendered)

    def test_password_with_percent(self):
        """Password containing % should be double-encoded."""
        url = URL.create(
            drivername="postgresql+psycopg2",
            username="smartspend_test",
            password="pass%word",
            host="127.0.0.1",
            port=5433,
            database="smartspend_test",
        )
        # Use render_as_string with hide_password=False to see actual password encoding
        rendered = url.render_as_string(hide_password=False)
        self.assertIn("pass%25word", rendered)  # % should be URL-encoded as %25
        self.assertIn("@127.0.0.1:5433", rendered)

    def test_password_with_multiple_special_chars(self):
        """Password with multiple reserved characters."""
        url = URL.create(
            drivername="postgresql+psycopg2",
            username="smartspend_test",
            password="p@ss:w%rd/test",
            host="127.0.0.1",
            port=5433,
            database="smartspend_test",
        )
        # Use render_as_string with hide_password=False to see actual password encoding
        rendered = url.render_as_string(hide_password=False)
        # All special chars should be encoded
        self.assertIn("p%40ss%3Aw%25rd%2Ftest", rendered)
        self.assertIn("@127.0.0.1:5433", rendered)
        self.assertIn("/smartspend_test", rendered)

    def test_rendered_url_masks_password(self):
        """str(URL) should mask password for security (SQLAlchemy 2.0 behavior)."""
        url = URL.create(
            drivername="postgresql+psycopg2",
            username="smartspend_test",
            password="secret123",
            host="127.0.0.1",
            port=5433,
            database="smartspend_test",
        )
        # str(URL) masks password by default in SQLAlchemy 2.0
        rendered = str(url)
        self.assertIn("***", rendered)
        self.assertNotIn("secret123", rendered)

    def test_url_attributes_correct(self):
        """URL object should have correct component attributes."""
        url = URL.create(
            drivername="postgresql+psycopg2",
            username="smartspend_test",
            password="p@ss:word",
            host="127.0.0.1",
            port=5433,
            database="smartspend_test",
        )
        self.assertEqual(url.drivername, "postgresql+psycopg2")
        self.assertEqual(url.username, "smartspend_test")
        self.assertEqual(url.password, "p@ss:word")  # Original password preserved in object
        self.assertEqual(url.host, "127.0.0.1")
        self.assertEqual(url.port, 5433)
        self.assertEqual(url.database, "smartspend_test")


if __name__ == "__main__":
    unittest.main()