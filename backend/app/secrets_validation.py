"""Production secrets validation - isolated from other app modules."""

import os
import logging


def validate_production_secrets(app_env: str) -> None:
    """Validate critical secrets in staging/production environments.
    Never logs secret values - only validates presence and strength.
    """
    if app_env in {"staging", "production"}:
        secret = os.getenv("JWT_SECRET_KEY", "")
        if not secret:
            raise RuntimeError("JWT_SECRET_KEY is required in staging/production")
        if len(secret) < 32:
            raise RuntimeError("JWT_SECRET_KEY must be at least 32 characters")
        # Warn if using a default/generateValue-like pattern (entropy check)
        # This is a heuristic - cannot definitively detect generated secrets
        if secret.count(" ") == 0 and len(set(secret)) < 16:
            logging.getLogger(__name__).warning(
                "JWT_SECRET_KEY appears to have low entropy. "
                "Ensure a high-entropy secret is configured in production."
            )