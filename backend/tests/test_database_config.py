import unittest

from backend.app.database import build_database_url


class DatabaseConfigurationTests(unittest.TestCase):
    def test_normalizes_provider_postgres_scheme_and_enforces_tls_in_production(self):
        url = build_database_url(
            "postgres://user:password@example.test:5432/smartspend",
            "production",
        )

        self.assertEqual(url.drivername, "postgresql+psycopg2")
        self.assertEqual(url.query.get("sslmode"), "require")

    def test_preserves_a_stronger_tls_mode(self):
        url = build_database_url(
            "postgresql://user:password@example.test:5432/smartspend?sslmode=verify-full",
            "production",
        )

        self.assertEqual(url.drivername, "postgresql+psycopg2")
        self.assertEqual(url.query.get("sslmode"), "verify-full")

    def test_rejects_disabled_tls_in_production(self):
        with self.assertRaisesRegex(RuntimeError, "must use TLS"):
            build_database_url(
                "postgresql://user:password@example.test:5432/smartspend?sslmode=disable",
                "production",
            )


if __name__ == "__main__":
    unittest.main()
