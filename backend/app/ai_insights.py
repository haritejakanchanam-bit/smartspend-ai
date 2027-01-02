"""Gemini AI client and insights generation service.

Calls Google Gemini API to generate personalized financial tips.
Supports configurable model via GEMINI_MODEL env var; falls back gracefully
to deterministic rule-based tips if unconfigured or on failure.
"""

from __future__ import annotations

import json
import logging
import os
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

from pydantic import BaseModel, Field

logger = logging.getLogger("ai_insights")

# Default Gemini model; can be overridden with GEMINI_MODEL env var.
# Supported values per Google documentation:
#   gemini-1.5-flash (fast, efficient)
#   gemini-1.5-flash-8b (compact, lower latency)
#   gemini-1.5-pro (highest performance)
# See: https://ai.google.dev/gemini-api/docs/models
GEMINI_DEFAULT_MODEL = "gemini-1.5-flash"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", GEMINI_DEFAULT_MODEL).strip()
GEMINI_API_ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
REQUEST_TIMEOUT_SECONDS = 10.0
MAX_GEMINI_RETRIES = 2
GEMINI_RETRY_DELAY_SECONDS = 2
# HTTP status codes that indicate a transient failure worth retrying.
GEMINI_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class InsightsRequest(BaseModel):
    total_spent: float = Field(ge=0)
    monthly_income: float = Field(ge=0)
    monthly_budget: float = Field(ge=0)
    budget_remaining: float = Field(default=0)
    highest_category: str = Field(default="Food", max_length=100)
    highest_category_amount: float = Field(default=0, ge=0)
    savings_rate: float = Field(default=0)


class InsightsResponse(BaseModel):
    suggestions: list[str]
    source: str  # "gemini" or "rules_fallback"
    error: str | None = None


def generate_rule_based_suggestions(req: InsightsRequest) -> list[str]:
    """Generate deterministic rule-based tips (mirroring frontend logic)."""
    suggestions = []

    budget_percentage = (req.total_spent / req.monthly_budget * 100) if req.monthly_budget > 0 else 0

    if req.total_spent == 0:
        suggestions.append("Add the money you spend to get tips based on your own numbers.")
    elif req.monthly_budget <= 0:
        suggestions.append("You have spent money this month. Set a spending limit to see how much you have left.")
    elif budget_percentage >= 80:
        suggestions.append("You are close to your spending limit. You can slow down to stay within it.")
    else:
        suggestions.append("You are still within your spending limit. Keep it up.")

    if req.highest_category_amount > 0:
        suggestions.append(f"You spent the most on {req.highest_category}: ₹{req.highest_category_amount:,.2f}.")

    if req.monthly_income <= 0:
        suggestions.append("Add money you received on My Spending to see how much is left after spending.")
    elif req.savings_rate >= 20:
        suggestions.append(f"You have about {req.savings_rate:.1f}% of your income left after spending. Nice work.")
    else:
        suggestions.append("You have less than 20% of your income left. Look for one small way to spend less.")

    return suggestions


def get_gemini_insights(req: InsightsRequest) -> InsightsResponse:
    """Generate AI insights using Gemini API, with fallback to rule-based tips."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()

    if not api_key:
        logger.info("GEMINI_API_KEY not configured; using rule-based suggestions fallback")
        return InsightsResponse(
            suggestions=generate_rule_based_suggestions(req),
            source="rules_fallback",
            error="GEMINI_API_KEY not set",
        )

    prompt = (
        "You are a friendly personal finance assistant for SmartSpend AI. "
        "Analyze the following monthly financial summary and provide exactly 3 or 4 short, "
        "encouraging, actionable tips formatted as a valid JSON array of strings.\n\n"
        f"Financial Summary:\n"
        f"- Monthly Income: ₹{req.monthly_income:,.2f}\n"
        f"- Total Spent: ₹{req.total_spent:,.2f}\n"
        f"- Monthly Budget: ₹{req.monthly_budget:,.2f}\n"
        f"- Remaining Budget: ₹{req.budget_remaining:,.2f}\n"
        f"- Top Spending Category: {req.highest_category} (₹{req.highest_category_amount:,.2f})\n"
        f"- Savings Rate: {req.savings_rate:.1f}%\n\n"
        "Rules:\n"
        "1. Return ONLY a valid JSON array of 3-4 strings (e.g. [\"Tip 1\", \"Tip 2\", \"Tip 3\"]).\n"
        "2. Do not include markdown code blocks, explanation, or extra text.\n"
        "3. Use Indian Rupees (₹) where relevant.\n"
        "4. Keep tips simple, friendly, and non-judgmental."
    )

    request_payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt}
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.3,
            "maxOutputTokens": 300,
        }
    }

    url = GEMINI_API_ENDPOINT
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "SmartSpend-AI/2.0",
        "x-goog-api-key": api_key,
    }

    req_data = json.dumps(request_payload).encode("utf-8")
    context = ssl.create_default_context()
    last_error: str | None = None

    for attempt in range(1, MAX_GEMINI_RETRIES + 1):
        try:
            http_req = urllib.request.Request(url, data=req_data, headers=headers, method="POST")
            with urllib.request.urlopen(http_req, timeout=REQUEST_TIMEOUT_SECONDS, context=context) as resp:
                if resp.status != 200:
                    logger.warning("Gemini API HTTP %s response (attempt %d/%d)", resp.status, attempt, MAX_GEMINI_RETRIES)
                    last_error = f"Gemini API returned status {resp.status}"
                    if resp.status in GEMINI_RETRYABLE_STATUS_CODES and attempt < MAX_GEMINI_RETRIES:
                        time.sleep(GEMINI_RETRY_DELAY_SECONDS)
                        continue
                    return InsightsResponse(
                        suggestions=generate_rule_based_suggestions(req),
                        source="rules_fallback",
                        error=last_error,
                    )

                body = resp.read().decode("utf-8")
                data = json.loads(body)

                # Parse response text
                candidates = data.get("candidates", [])
                if not candidates:
                    logger.warning("Gemini API returned no candidates (attempt %d/%d)", attempt, MAX_GEMINI_RETRIES)
                    last_error = "No candidates in Gemini response"
                    if attempt < MAX_GEMINI_RETRIES:
                        time.sleep(GEMINI_RETRY_DELAY_SECONDS)
                        continue
                    return InsightsResponse(
                        suggestions=generate_rule_based_suggestions(req),
                        source="rules_fallback",
                        error=last_error,
                    )

                text_content = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "").strip()

                # Clean potential markdown wrapping (e.g. ```json ... ```)
                if text_content.startswith("```"):
                    lines = text_content.splitlines()
                    if lines[0].startswith("```"):
                        lines = lines[1:]
                    if lines and lines[-1].startswith("```"):
                        lines = lines[:-1]
                    text_content = "\n".join(lines).strip()

                suggestions = json.loads(text_content)
                if isinstance(suggestions, list) and all(isinstance(s, str) for s in suggestions) and len(suggestions) > 0:
                    return InsightsResponse(
                        suggestions=suggestions,
                        source="gemini",
                    )
                else:
                    # Model output can contain personalized financial details.
                    logger.warning("Gemini returned a malformed insight payload")
                    last_error = "Malformed Gemini response"
                    # Don't retry malformed responses — they will fail again identically
                    return InsightsResponse(
                        suggestions=generate_rule_based_suggestions(req),
                        source="rules_fallback",
                        error=last_error,
                    )

        except urllib.error.HTTPError as exc:
            # Never log exception text: provider errors can include request URLs
            # (and the API key) or portions of the submitted financial payload.
            logger.warning("Gemini API HTTP failure %d (attempt %d/%d)", exc.code, attempt, MAX_GEMINI_RETRIES)
            last_error = f"Gemini API HTTP {exc.code}"
            if exc.code == 429:
                last_error = "Gemini API rate limit exceeded"
            elif exc.code in (400, 403):
                last_error = "Invalid Gemini API key or access denied"
                # Don't retry auth/config errors — they will fail again identically
                return InsightsResponse(
                    suggestions=generate_rule_based_suggestions(req),
                    source="rules_fallback",
                    error=last_error,
                )
            # Retryable HTTP errors (429, 5xx) — fall through to retry logic below
            if exc.code not in GEMINI_RETRYABLE_STATUS_CODES or attempt == MAX_GEMINI_RETRIES:
                return InsightsResponse(
                    suggestions=generate_rule_based_suggestions(req),
                    source="rules_fallback",
                    error=last_error,
                )
        except urllib.error.URLError as exc:
            logger.warning("Gemini API URL failure (attempt %d/%d)", attempt, MAX_GEMINI_RETRIES)
            last_error = "Gemini API request timed out or network error"
            if attempt == MAX_GEMINI_RETRIES:
                return InsightsResponse(
                    suggestions=generate_rule_based_suggestions(req),
                    source="rules_fallback",
                    error=last_error,
                )
        except (json.JSONDecodeError, KeyError) as exc:
            logger.warning("Failed to parse Gemini API response (attempt %d/%d)", attempt, MAX_GEMINI_RETRIES)
            last_error = "Malformed Gemini response"
            # Don't retry parse errors — they will fail again identically
            return InsightsResponse(
                suggestions=generate_rule_based_suggestions(req),
                source="rules_fallback",
                error=last_error,
            )
        except Exception as exc:
            logger.warning("Unexpected Gemini API error (attempt %d/%d)", attempt, MAX_GEMINI_RETRIES)
            last_error = "Unexpected Gemini API error"
            if attempt == MAX_GEMINI_RETRIES:
                return InsightsResponse(
                    suggestions=generate_rule_based_suggestions(req),
                    source="rules_fallback",
                    error=last_error,
                )

        # Delay before retrying
        if attempt < MAX_GEMINI_RETRIES:
            time.sleep(GEMINI_RETRY_DELAY_SECONDS)

    return InsightsResponse(
        suggestions=generate_rule_based_suggestions(req),
        source="rules_fallback",
        error=last_error or "Unknown failure contacting Gemini API",
    )
