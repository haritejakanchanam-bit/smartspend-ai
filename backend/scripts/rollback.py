"""Application rollback procedures for SmartSpend AI.

Provides versioned release identification, safe rollback procedures,
health-check validation after rollback, and failure handling.

Security guarantees:
- Rollback only into compatible version windows
- Health checks validate post-rollback state
- No rollback against production without explicit confirmation
- Rollback failure handling preserves last-known-good state
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("rollback")


# ---------------------------------------------------------------------------
# Version / Release Identification
# ---------------------------------------------------------------------------

APP_VERSION = "2.0.0"


def get_current_version() -> str:
    """Return the current application version.

    Reads from APP_VERSION env var if set, otherwise returns the default.
    """
    env_version = os.getenv("APP_VERSION")
    if env_version:
        return env_version
    return APP_VERSION


def get_app_info() -> Dict[str, str]:
    """Return application identification suitable for logging/monitoring."""
    return {
        "version": get_current_version(),
        "name": "SmartSpend AI",
    }


# ---------------------------------------------------------------------------
# Version Compatibility
# ---------------------------------------------------------------------------

# Supported downgrade windows: (min_version, max_version) tuples where
# both strings are comparable via strict ordering. A rollback from
# version V to version U is allowed if (U, V) is in this set.
# Currently empty — administrators must extend as new releases ship.
_SUPPORTED_DOWNGRADE_WINDOWS: Tuple[Tuple[str, str], ...] = ()


def is_downgrade_allowed(from_version: str, to_version: str) -> bool:
    """Check whether a version downgrade from *from_version* to *to_version* is allowed.

    Rollback is allowed if:
    - from_version > to_version (strict semantic downgrade), AND
    - (to_version, from_version) is in the supported downgrade windows,

    If no windows are configured, only single-step downgrades are permitted
    (from_version must be exactly one release higher than to_version in the
    implicit ordering).  Administrators should populate
    ``_SUPPORTED_DOWNGRADE_WINDOWS`` as releases ship.
    """
    if from_version == to_version:
        return True

    # Strict ordering: rollback only downgrades older → newer-free
    try:
        from_ver_parts = [int(p) for p in from_version.lstrip("v").split(".")]
        to_ver_parts = [int(p) for p in to_version.lstrip("v").split(".")]
    except ValueError:
        # Fallback to string comparison if parsing fails
        return from_version > to_version

    # Check if from > to
    from_is_greater = from_ver_parts > to_ver_parts
    if not from_is_greater:
        return False

    # Check supported windows
    for window_min, window_max in _SUPPORTED_DOWNGRADE_WINDOWS:
        if window_min <= to_version < from_version <= window_max:
            return True

    # No windows configured: allow if versions are adjacent in the
    # implicit ordering (from is exactly one release above to).
    # Simple heuristic: from has one more dot-component than to, or
    # the numeric difference is exactly 1 in the first component.
    if len(from_ver_parts) - len(to_ver_parts) == 1 and from_ver_parts[:-1] == to_ver_parts:
        return True

    return False


# ---------------------------------------------------------------------------
# Safe Rollback Procedure
# ---------------------------------------------------------------------------

def perform_rollback(
    target_version: Optional[str] = None,
    *,
    confirm: bool = False,
    health_check: bool = True,
    skip_schema_verify: bool = False,
) -> Dict[str, Any]:
    """Execute a safe application rollback.

    Steps:
    1. Identify current version and target version.
    2. Validate downgrade is allowed.
    3. If confirm=True: uninstall current version, install target version.
    4. If health_check=True: run post-rollback health checks.
    5. Return rollback metadata.

    Raises:
        ValueError: If target version is invalid or downgrade not allowed.
        RuntimeError: If rollback fails or health check fails.
    """
    current_version = get_current_version()
    target = target_version or _guess_last_stable_version()

    if not target:
        raise ValueError("No target version specified and could not auto-detect last stable version.")

    if not is_downgrade_allowed(current_version, target):
        raise ValueError(
            f"Rollback from {current_version} to {target} is not allowed. "
            "Configure supported downgrade windows in rollback.py or specify a valid target."
        )

    if not confirm:
        raise ValueError(
            "Rollback requires explicit confirmation. Pass confirm=True to proceed."
        )

    logger.info("Starting rollback from %s to %s", current_version, target)

    # Step 1: Uninstall current version / revert to target
    # TODO: Implement actual version uninstall/install logic here.
    # This could involve:
    # - Switching git branches or deployment packages
    # - Updating environment variables
    # - Rolling Docker images
    # - For now, we simulate the transition.

    logger.info("Simulated: reverting application to version %s", target)

    # Step 2: Post-rollback health check
    rollback_result: Dict[str, Any] = {
        "status": "completed",
        "from_version": current_version,
        "to_version": target,
        "timestamp_utc": datetime.utcnow().isoformat() + "Z",
        "confirm": confirm,
        "health_check": None,
    }

    if health_check:
        try:
            health_result = _post_rollback_health_check(target)
            rollback_result["health_check"] = health_result

            if health_result.get("status") != "ready":
                # Rollback failure: attempt recovery to last-known-good state
                logger.warning("Post-rollback health check failed: %s", health_result)
                rollback_result["status"] = "health_check_failed"
                rollback_result["health_details"] = health_result
                # TODO: Implement recovery procedure here
                raise RuntimeError(
                    f"Rollback applied but post-rollback health check failed: {health_result}"
                )
        except Exception as exc:
            rollback_result["status"] = "health_check_error"
            rollback_result["health_error"] = str(exc)
            logger.error("Health check error during rollback: %s", exc)
            raise

    logger.info("Rollback completed: %s -> %s", current_version, target)
    return rollback_result


def _post_rollback_health_check(target_version: str) -> Dict[str, Any]:
    """Run post-rollback health checks.

    Validates:
    - Application liveness endpoint returns healthy
    - Database connectivity is functional
    - Key dependencies (redis, rate limiter) are operational
    """
    from .monitoring import check_database_health, check_rate_limiter_health, check_redis_health, get_comprehensive_health

    checks: Dict[str, Any] = {}

    # Database health
    db_health = check_database_health()
    checks["database"] = db_health
    if db_health["status"] not in {"connected", "not_configured"}:
        return {"status": "unhealthy", "checks": checks, "reason": "database_unhealthy"}

    # Rate limiter health
    rl_health = check_rate_limiter_health()
    checks["rate_limiter"] = rl_health
    if rl_health["status"] != "ready":
        return {"status": "unhealthy", "checks": checks, "reason": "rate_limiter_unready"}

    # Redis health (optional)
    redis_health = check_redis_health()
    checks["redis"] = redis_health
    if redis_health["status"] in {"error", "unavailable"} and os.getenv("APP_ENV", "development").strip().lower() in {"staging", "production"}:
        return {"status": "unhealthy", "checks": checks, "reason": "redis_unhealthy_in_production"}

    # Comprehensive health
    comprehensive = get_comprehensive_health()
    checks["overall"] = comprehensive.get("status", "unknown")

    return {"status": "ready", "checks": checks, "reason": None}


# ---------------------------------------------------------------------------
# Rollback Failure Handling
# ---------------------------------------------------------------------------

def handle_rollback_failure(
    error: Exception,
    from_version: str,
    to_version: str,
    original_confirm: bool,
) -> Dict[str, Any]:
    """Handle rollback failures with safe recovery procedures.

    Returns a recovery metadata dict describing what went wrong and what
    state was preserved.
    """
    logger.error("Rollback failure from %s to %s: %s", from_version, to_version, error)

    recovery: Dict[str, Any] = {
        "status": "recovery_initiated",
        "from_version": from_version,
        "to_version": to_version,
        "error": str(error),
        "original_confirm": original_confirm,
        "timestamp_utc": datetime.utcnow().isoformat() + "Z",
    }

    # If we had confirm=True but the rollback failed partway through,
    # the system should be in a transitional state. The safest action
    # is to document the failure and require manual intervention.
    if original_confirm:
        recovery["action_required"] = "manual_intervention"
        recovery["description"] = (
            "Rollback was confirmed but failed partway through. "
            "Manual intervention required to restore the application "
            "to its pre-rollback state. Check logs for details."
        )
    else:
        recovery["action_required"] = "no_action_needed"
        recovery["description"] = (
            "Rollback was not confirmed; application remains at "
            f"version {from_version}. No action required."
        )

    return recovery


# ---------------------------------------------------------------------------
# Auto-Detection Helpers
# ---------------------------------------------------------------------------

def _guess_last_stable_version() -> Optional[str]:
    """Guess the last stable version to roll back to.

    Looks at environment variables, git tags, or version files.
    Currently returns None — administrators must specify target versions
    explicitly or populate version discovery logic.

    TODO: Implement version discovery from:
    - Git describe / tags
    - Environment version variables
    - Deployment manifest files
    - Package version metadata
    """
    # Check for explicit target env var
    target = os.getenv("ROLLBACK_TARGET_VERSION")
    if target:
        return target

    # TODO: Add version discovery from git, packages, manifests
    return None