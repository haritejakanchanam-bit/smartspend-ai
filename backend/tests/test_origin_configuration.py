import unittest

from app.main import parse_frontend_origins


class OriginConfigurationTests(unittest.TestCase):
    def test_accepts_exact_https_origin_with_explicit_nondefault_port(self):
        self.assertEqual(
            parse_frontend_origins("https://app.smartspend.ai:8443", "production"),
            ["https://app.smartspend.ai:8443"],
        )

    def test_rejects_wildcard_origins_and_suffix_patterns(self):
        for value in ("*", "https://*.smartspend.ai"):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                parse_frontend_origins(value, "production")

    def test_rejects_userinfo_paths_default_ports_and_non_https_production(self):
        for value in (
            "https://user@app.smartspend.ai",
            "https://app.smartspend.ai/path",
            "https://app.smartspend.ai:443",
            "http://app.smartspend.ai",
        ):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                parse_frontend_origins(value, "production")

    def test_rejects_duplicate_entries_and_trailing_slash(self):
        for value in (
            "https://app.smartspend.ai,https://app.smartspend.ai",
            "https://app.smartspend.ai/",
        ):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                parse_frontend_origins(value, "production")

    def test_accepts_explicit_netlify_staging_origin_in_staging(self):
        self.assertEqual(
            parse_frontend_origins(
                "https://smartspend-ai-staging.netlify.app", "staging"
            ),
            ["https://smartspend-ai-staging.netlify.app"],
        )

    def test_empty_frontend_origins_in_staging_fails_safely(self):
        with self.assertRaises(RuntimeError) as cm:
            parse_frontend_origins("", "staging")
        self.assertIn(
            "FRONTEND_ORIGINS must be explicitly configured",
            str(cm.exception),
        )

    def test_empty_frontend_origins_in_production_fails_safely(self):
        with self.assertRaises(RuntimeError) as cm:
            parse_frontend_origins("", "production")
        self.assertIn(
            "FRONTEND_ORIGINS must be explicitly configured",
            str(cm.exception),
        )

    def test_accepts_valid_https_origin_format_in_production(self):
        # parse_frontend_origins validates format only, not domain allowlist.
        # CORS middleware enforces allowlist via ALLOWED_ORIGINS.
        for value in (
            "https://evil.com",
            "https://smartspend-ai-staging.netlify.app.evil.com",
            "https://app.smartspend.ai",
        ):
            with self.subTest(value=value):
                result = parse_frontend_origins(value, "production")
                self.assertEqual(result, [value])

    def test_rejects_non_https_in_production(self):
        # Non-HTTPS origins rejected in secure environments
        with self.assertRaises(RuntimeError) as cm:
            parse_frontend_origins("http://app.smartspend.ai", "production")
        self.assertIn("must use HTTPS", str(cm.exception))

    def test_production_accepts_valid_https_format_even_for_staging_origin(self):
        # parse_frontend_origins validates format only, not domain allowlist.
        # The staging origin is a valid HTTPS format, so it passes format validation.
        # CORS middleware enforces allowlist via ALLOWED_ORIGINS.
        result = parse_frontend_origins(
            "https://smartspend-ai-staging.netlify.app", "production"
        )
        self.assertEqual(result, ["https://smartspend-ai-staging.netlify.app"])


if __name__ == "__main__":
    unittest.main()
