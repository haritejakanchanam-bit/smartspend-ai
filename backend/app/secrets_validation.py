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

        # Validate OUTBOX_ENCRYPTION_KEY for email delivery
        # Email can be disabled by leaving OUTBOX_ENCRYPTION_KEY empty when no EMAIL_PROVIDER is set
        email_provider = os.getenv("EMAIL_PROVIDER", "").strip()
        outbox_key = os.getenv("OUTBOX_ENCRYPTION_KEY", "").strip()

        if email_provider and not outbox_key:
            raise RuntimeError("OUTBOX_ENCRYPTION_KEY is required when EMAIL_PROVIDER is configured")

        if outbox_key:
            # Validate that the key is properly formatted for Fernet (base64 URL-safe)
            try:
                from cryptography.fernet import Fernet
                Fernet(outbox_key.encode("ascii"))
            except Exception as exc:
                raise RuntimeError("OUTBOX_ENCRYPTION_KEY must be a valid Fernet key (32-byte base64)") from exc

        # Validate MFA_ENCRYPTION_KEY
        # MFA is enabled per-user via the database. The key should be configured
        # whenever MFA might be used for any user.
        mfa_key = os.getenv("MFA_ENCRYPTION_KEY", "").strip()

        if mfa_key:
            try:
                from cryptography.fernet import Fernet
                Fernet(mfa_key.encode("ascii"))
            except Exception as exc:
                raise RuntimeError("MFA_ENCRYPTION_KEY must be a valid Fernet key (32-byte base64)") from exc
            # CRITICAL: Fail if MFA keys are identical (security requirement)
            if outbox_key and mfa_key == outbox_key:
                raise RuntimeError(
                    "SECURITY VIOLATION: MFA_ENCRYPTION_KEY and OUTBOX_ENCRYPTION_KEY are identical. "
                    "MFA encryption MUST use a separate key. Rotate keys immediately."
                )
            logging.getLogger(__name__).info("MFA encryption key validated successfully")
        else:
            # MFA encryption key not configured - users with MFA enabled will get 503 errors
            # This is acceptable for development, but production should have the key
            if app_env == "production":
                logging.getLogger(__name__).warning(
                    "MFA_ENCRYPTION_KEY not set; users with MFA enabled will be unable to authenticate. "
                    "Configure MFA_ENCRYPTION_KEY for production."
                )
            else:
                logging.getLogger(__name__).info(
                    "MFA encryption key not set; MFA unavailable for users"
                )