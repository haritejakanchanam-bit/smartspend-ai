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


if __name__ == "__main__":
    unittest.main()
