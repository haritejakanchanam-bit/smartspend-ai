"""AI Insights API router.

Provides endpoints for generating financial insights using Gemini AI.
Includes rate limiting and authentication.
"""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request, status

from .auth import get_current_user
from .ai_insights import (
    get_gemini_insights,
    InsightsRequest,
    InsightsResponse,
)
from .rate_limiting import rate_limiter, request_ip

logger = logging.getLogger("ai_api")

router = APIRouter(
    prefix="/ai",
    tags=["AI Insights"],
)

# AI insights are relatively expensive (LLM call).
# Limit to 5 per hour per user/IP.
AI_INSIGHTS_LIMIT_PER_HOUR = int(os.getenv("AI_INSIGHTS_LIMIT_PER_HOUR", "5"))


def limit_ai_insights(request: Request, current_user):
    """Enforce rate limits for AI insight generation."""
    rate_limiter.enforce(
        "ai-insights-ip",
        request_ip(request),
        AI_INSIGHTS_LIMIT_PER_HOUR,
        3600
    )
    rate_limiter.enforce(
        "ai-insights-user",
        str(current_user.id),
        AI_INSIGHTS_LIMIT_PER_HOUR,
        3600
    )


@router.post(
    "/insights",
    response_model=InsightsResponse,
    dependencies=[Depends(limit_ai_insights)]
)
def get_insights(
    data: InsightsRequest,
    current_user = Depends(get_current_user),
):
    """
    Generate personalized financial insights/tips.

    Uses current month's spending and budget data provided by the caller.
    Falls back to deterministic rule-based suggestions if Gemini AI is unavailable.
    """
    try:
        return get_gemini_insights(data)
    except Exception as exc:
        # Exception strings and tracebacks can contain request payloads or
        # provider URLs with credentials. Keep telemetry to a fixed message.
        logger.error("Unexpected error in AI insights API")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while generating insights"
        ) from exc
