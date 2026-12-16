"""Unit tests for Gemini AI insights service and API endpoint."""

from __future__ import annotations

import json
import os
import unittest
from unittest import mock

# CRITICAL: Set environment variables BEFORE importing backend.app modules.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///:memory:ai_insights.db"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
os.environ["REDIS_URL"] = ""

from app.ai_insights import (
    get_gemini_insights,
    generate_rule_based_suggestions,
    InsightsRequest,
    InsightsResponse,
)


class AIInsightsTests(unittest.TestCase):
    def setUp(self):
        self.req = InsightsRequest(
            total_spent=5000.0,
            monthly_income=25000.0,
            monthly_budget=15000.0,
            budget_remaining=10000.0,
            highest_category="Food",
            highest_category_amount=2500.0,
            savings_rate=80.0,
        )

    def test_rule_based_suggestions(self):
        tips = generate_rule_based_suggestions(self.req)
        self.assertIsInstance(tips, list)
        self.assertGreater(len(tips), 0)
        self.assertTrue(any("Food" in tip for tip in tips))

    def test_unconfigured_api_key_falls_back_to_rules(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            res = get_gemini_insights(self.req)
            self.assertEqual(res.source, "rules_fallback")
            self.assertEqual(res.error, "GEMINI_API_KEY not set")
            self.assertGreater(len(res.suggestions), 0)

    @mock.patch("urllib.request.urlopen")
    def test_gemini_api_success(self, mock_urlopen):
        mock_response_data = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": '["Great job keeping Food spending under control!", "You are saving 80.0% of your income this month.", "Consider allocating extra savings towards your goal."]'
                            }
                        ]
                    }
                }
            ]
        }
        mock_resp = mock.MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps(mock_response_data).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp

        mock_urlopen.return_value = mock_resp

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-gemini-key-12345678901234567890"}):
            res = get_gemini_insights(self.req)
            self.assertEqual(res.source, "gemini")
            self.assertIsNone(res.error)
            self.assertEqual(len(res.suggestions), 3)
            self.assertIn("Food", res.suggestions[0])

    @mock.patch("urllib.request.urlopen")
    def test_gemini_api_invalid_key_error_fallback(self, mock_urlopen):
        import urllib.error
        error = urllib.error.HTTPError(
            url="http://test", code=403, msg="Forbidden", hdrs={}, fp=None
        )
        mock_urlopen.side_effect = error

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "invalid-key"}):
            res = get_gemini_insights(self.req)
            self.assertEqual(res.source, "rules_fallback")
            self.assertEqual(res.error, "Invalid Gemini API key or access denied")
            self.assertGreater(len(res.suggestions), 0)

    @mock.patch("urllib.request.urlopen")
    def test_gemini_api_rate_limit_fallback(self, mock_urlopen):
        import urllib.error
        error = urllib.error.HTTPError(
            url="http://test", code=429, msg="Too Many Requests", hdrs={}, fp=None
        )
        mock_urlopen.side_effect = error

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            res = get_gemini_insights(self.req)
            self.assertEqual(res.source, "rules_fallback")
            self.assertEqual(res.error, "Gemini API rate limit exceeded")

    @mock.patch("urllib.request.urlopen")
    def test_gemini_api_timeout_fallback(self, mock_urlopen):
        import urllib.error
        error = urllib.error.URLError("timed out")
        mock_urlopen.side_effect = error

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            res = get_gemini_insights(self.req)
            self.assertEqual(res.source, "rules_fallback")
            self.assertEqual(res.error, "Gemini API request timed out or network error")

    @mock.patch("urllib.request.urlopen")
    def test_gemini_api_malformed_json_fallback(self, mock_urlopen):
        mock_response_data = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": "This is not valid JSON"
                            }
                        ]
                    }
                }
            ]
        }
        mock_resp = mock.MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps(mock_response_data).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp

        mock_urlopen.return_value = mock_resp

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            res = get_gemini_insights(self.req)
            self.assertEqual(res.source, "rules_fallback")
            self.assertEqual(res.error, "Malformed Gemini response")


if __name__ == "__main__":
    unittest.main()
