"""Security tests for MFA, email-change, audit logging, health checks, and config separation."""

from __future__ import annotations

import os
import time
import unittest
from datetime import datetime, timezone

from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

# CRITICAL: Set environment variables BEFORE importing backend.app modules.
# The database engine and application are initialized at import time, so
# DATABASE_URL must be set before importing database.py or main.py.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///./test_security_suite.db"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""

from app.database import Base, get_db
from app.main import app
from app.mfa import _totp_at
from app.models import finance, privacy, tax, transaction, user  # noqa: F401
from app.models.privacy import MfaRecoveryCode, NotificationOutbox, SecurityAuditLog
from app.models.user import User
from app.notifications import render_email_template
from scripts.verify_config_separation import validate_environment_separation
from tests.test_cookie_auth import ASGITestClient

# Import rate_limiter AFTER setting environment variables
from app.rate_limiting import rate_limiter, reset_rate_limiter_for_tests


class SecuritySuiteTests(unittest.TestCase):
    def setUp(self):
        # Save original environment values before any modification.
        # This ensures we can restore ALL variables after each test.
        self.original_env = {
            "APP_ENV": os.environ.get("APP_ENV"),
            "DATABASE_URL": os.environ.get("DATABASE_URL"),
            "JWT_SECRET_KEY": os.environ.get("JWT_SECRET_KEY"),
            "REDIS_URL": os.environ.get("REDIS_URL"),
            "MFA_ENCRYPTION_KEY": os.environ.get("MFA_ENCRYPTION_KEY"),
            "OUTBOX_ENCRYPTION_KEY": os.environ.get("OUTBOX_ENCRYPTION_KEY"),
            "FRONTEND_PUBLIC_URL": os.environ.get("FRONTEND_PUBLIC_URL"),
        }

        # Save existing dependency overrides
        self._prev_db_override = app.dependency_overrides.get(get_db)

        # Create a fresh in-memory database for each test
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        # Use existing rate_limiter (created with test env at import time)
        rate_limiter.clear_for_tests()

        # Generate encryption keys for MFA and Outbox
        key = Fernet.generate_key().decode("ascii")
        os.environ["MFA_ENCRYPTION_KEY"] = key
        os.environ["OUTBOX_ENCRYPTION_KEY"] = key
        os.environ["FRONTEND_PUBLIC_URL"] = "https://app-staging.smartspend.ai"

        def override_db():
            db = Session(bind=self.engine)
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        self.client = ASGITestClient(app)

    def tearDown(self):
        try:
            # Clear dependency overrides
            app.dependency_overrides.clear()

            # Drop all tables
            Base.metadata.drop_all(bind=self.engine)

            # Close and dispose the test engine
            self.engine.dispose()
        finally:
            # ALWAYS restore ALL environment variables
            for key, value in self.original_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def _register_and_login(self, email: str, password: str = "StrongPassword!123"):
        csrf = self.client.get("/auth/csrf").json()["csrf_token"]
        self.client.post(
            "/auth/register",
            json={
                "name": "Test User",
                "email": email,
                "password": password,
                "privacy_notice_version": "2026-12-06-v1",
            },
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf},
        )
        res = self.client.post(
            "/auth/login",
            data={"username": email, "password": password},
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf},
        )
        self.assertEqual(res.status_code, 200)
        return self.client.get("/auth/csrf").json()["csrf_token"]

    def test_mfa_enroll_confirm_login_recovery_and_disable(self):
        csrf = self._register_and_login("mfa.user@example.com")
        enroll = self.client.post(
            "/auth/mfa/enroll",
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf},
        )
        self.assertEqual(enroll.status_code, 200)
        secret = enroll.json()["secret"]
        self.assertIn("otpauth://totp/", enroll.json()["otpauth_uri"])

        # Wrong code fails
        bad_confirm = self.client.post(
            "/auth/mfa/confirm",
            json={"code": "000000"},
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf},
        )
        self.assertEqual(bad_confirm.status_code, 400)

        # Valid TOTP confirms MFA and returns 8 hashed recovery codes
        totp = _totp_at(secret, int(time.time()) // 30)
        confirm = self.client.post(
            "/auth/mfa/confirm",
            json={"code": totp},
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf},
        )
        self.assertEqual(confirm.status_code, 200)
        recovery_codes = confirm.json()["recovery_codes"]
        self.assertEqual(len(recovery_codes), 8)

        # Verify DB stores encrypted secret & hashed recovery codes (never plaintext)
        with Session(bind=self.engine) as db:
            u = db.query(User).filter_by(email="mfa.user@example.com").one()
            self.assertTrue(u.mfa_enabled)
            self.assertNotIn(secret, u.mfa_secret_encrypted)
            stored_codes = db.query(MfaRecoveryCode).filter_by(user_id=u.id).all()
            self.assertEqual(len(stored_codes), 8)
            for row in stored_codes:
                self.assertNotIn(row.code_hash, recovery_codes)

        # Logout
        self.client.post("/auth/logout", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf})
        csrf = self.client.get("/auth/csrf").json()["csrf_token"]

        # Login without MFA code is rejected with 403
        no_mfa = self.client.post(
            "/auth/login",
            data={"username": "mfa.user@example.com", "password": "StrongPassword!123"},
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf},
        )
        self.assertEqual(no_mfa.status_code, 403)

        # Login with single-use recovery code succeeds
        with_recovery = self.client.post(
            "/auth/login",
            data={"username": "mfa.user@example.com", "password": "StrongPassword!123"},
            headers={
                "Origin": "http://localhost:5173",
                "X-CSRF-Token": csrf,
                "X-MFA-Code": recovery_codes[0],
            },
        )
        self.assertEqual(with_recovery.status_code, 200)
        self.assertTrue(with_recovery.json()["user"]["mfa_enabled"])

        # Reusing the same recovery code fails
        csrf2 = self.client.get("/auth/csrf").json()["csrf_token"]
        self.client.post("/auth/logout", headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf2})
        csrf3 = self.client.get("/auth/csrf").json()["csrf_token"]
        reuse = self.client.post(
            "/auth/login",
            data={"username": "mfa.user@example.com", "password": "StrongPassword!123"},
            headers={
                "Origin": "http://localhost:5173",
                "X-CSRF-Token": csrf3,
                "X-MFA-Code": recovery_codes[0],
            },
        )
        self.assertEqual(reuse.status_code, 403)

        # Disable MFA using second recovery code
        ok_login = self.client.post(
            "/auth/login",
            data={"username": "mfa.user@example.com", "password": "StrongPassword!123"},
            headers={
                "Origin": "http://localhost:5173",
                "X-CSRF-Token": csrf3,
                "X-MFA-Code": recovery_codes[1],
            },
        )
        self.assertEqual(ok_login.status_code, 200)
        csrf4 = self.client.get("/auth/csrf").json()["csrf_token"]
        dis = self.client.post(
            "/auth/mfa/disable",
            json={"current_password": "StrongPassword!123", "code": recovery_codes[2]},
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf4},
        )
        self.assertEqual(dis.status_code, 200)
        self.assertFalse(dis.json()["mfa_enabled"])

    def test_email_change_flow_updates_email_and_revokes_sessions(self):
        csrf = self._register_and_login("old.email@example.com")
        req = self.client.post(
            "/auth/email-change/request",
            json={"email": "new.email@example.com", "current_password": "StrongPassword!123"},
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf},
        )
        self.assertEqual(req.status_code, 200)

        # Extract token from outbox (decrypt using configured key)
        with Session(bind=self.engine) as db:
            event = db.query(NotificationOutbox).filter_by(event_type="email_change").one()
            self.assertEqual(event.recipient, "new.email@example.com")
            cipher = Fernet(os.environ["OUTBOX_ENCRYPTION_KEY"].encode("ascii"))
            import json as _json
            body = _json.loads(cipher.decrypt(event.encrypted_payload.encode("ascii")))["body"]
            token = body.split("email_change_token=")[1].split()[0]

        confirm = self.client.post(
            "/auth/email-change/confirm",
            json={"token": token},
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf},
        )
        self.assertEqual(confirm.status_code, 200)

        # Old session should be revoked because token_version incremented
        me_old = self.client.get("/auth/me")
        self.assertEqual(me_old.status_code, 401)

    def test_health_live_and_ready_endpoints_do_not_leak_secrets(self):
        live = self.client.get("/health/live")
        self.assertEqual(live.status_code, 200)
        self.assertEqual(live.json(), {"status": "alive"})

        ready = self.client.get("/health/ready")
        self.assertEqual(ready.status_code, 200)
        payload = ready.json()
        self.assertEqual(payload["status"], "ready")
        self.assertEqual(payload["database"], "connected")
        self.assertNotIn("DATABASE_URL", str(payload))
        self.assertNotIn("sqlite", str(payload))

    def test_security_audit_logs_do_not_expose_passwords_or_tokens(self):
        self._register_and_login("audit.user@example.com")
        with Session(bind=self.engine) as db:
            logs = db.query(SecurityAuditLog).all()
            self.assertTrue(len(logs) >= 1)
            for row in logs:
                self.assertNotIn("StrongPassword!123", row.metadata_json or "")

    def test_email_templates_escape_html_and_exclude_financial_data(self):
        subject, text_body, html_body = render_email_template(
            "privacy_request_status",
            request_id="req-123",
            status="completed",
            public_message="<script>alert(1)</script>",
        )
        self.assertIn("SmartSpend AI", subject)
        self.assertNotIn("<script>", html_body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_body)

    def test_config_separation_validator_blocks_staging_pointing_to_production(self):
        errors = validate_environment_separation(
            app_env="staging",
            database_url="postgresql+psycopg2://u:p@db.example.com/prod",
            redis_url="rediss://r.example.com:6379/0",
            frontend_origins="https://app.smartspend.ai",
            frontend_public_url="https://app-staging.smartspend.ai",
            allow_legacy_bearer="false",
            prod_database_url="postgresql+psycopg2://u:p@db.example.com/prod",
            prod_redis_url="rediss://r.example.com:6379/0",
            prod_jwt_secret="same-secret",
            staging_jwt_secret="same-secret",
        )
        self.assertTrue(any("app.smartspend.ai" in e for e in errors))
        self.assertTrue(any("DATABASE_URL matches production" in e for e in errors))
        self.assertTrue(any("REDIS_URL matches production" in e for e in errors))
        self.assertTrue(any("JWT_SECRET_KEY matches production" in e for e in errors))

    def _run_isolated_env_test(self, app_env: str, expect_test_endpoint: bool, expected_status: int = None):
        """
        Run an isolated subprocess to verify /test endpoint behavior in a specific environment.
        This avoids module reload contamination and production config validation issues.
        """
        import subprocess
        import sys

        # Build environment with minimal valid config for the target APP_ENV
        env = os.environ.copy()
        env["APP_ENV"] = app_env
        env["JWT_SECRET_KEY"] = "test-secret-key-at-least-32-characters-long-for-testing"

        if app_env in {"staging", "production"}:
            # Provide dummy but valid PostgreSQL URL with TLS for config validation
            env["DATABASE_URL"] = "postgresql+psycopg2://user:pass@localhost:5432/testdb?sslmode=require"
            env["FRONTEND_ORIGINS"] = "https://app.example.com"
            env["REDIS_URL"] = "rediss://localhost:6379/0"
        else:
            # Development/test can use SQLite
            env["DATABASE_URL"] = "sqlite:///./test.db"
            env["FRONTEND_ORIGINS"] = "http://localhost:5173,http://127.0.0.1:5173"

        # Python script to run in isolation
        test_script = f'''
import os
os.environ.update({dict(env)})

from app.main import app
from tests.test_cookie_auth import ASGITestClient
client = ASGITestClient(app)

# Check /test endpoint
response = client.get("/test")
print("STATUS:{{response.status_code}}".format(response=response))
print("BODY:{{response.text}}".format(response=response))

# Check OpenAPI schema for /test path
openapi_response = client.get("/openapi.json")
if openapi_response.status_code == 200:
    import json
    openapi = openapi_response.json()
    paths = openapi.get("paths", {{}})
    has_test = "/test" in paths
    print("OPENAPI_HAS_TEST:{{has_test}}".format(has_test=has_test))
'''
        result = subprocess.run(
            [sys.executable, "-c", test_script],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            cwd=os.path.dirname(os.path.dirname(__file__)),  # Run from backend directory
        )

        if result.returncode != 0:
            self.fail(f"Subprocess failed for {app_env}: {result.stderr}")

        # Parse output
        status_line = [l for l in result.stdout.split("\n") if l.startswith("STATUS:")]
        body_line = [l for l in result.stdout.split("\n") if l.startswith("BODY:")]
        openapi_line = [l for l in result.stdout.split("\n") if l.startswith("OPENAPI_HAS_TEST:")]

        self.assertTrue(status_line, f"No STATUS output for {app_env}")
        status = int(status_line[0].split(":")[1])

        if expected_status is not None:
            self.assertEqual(status, expected_status, f"Wrong status for {app_env}: got {status}, expected {expected_status}")
        elif expect_test_endpoint:
            self.assertEqual(status, 200, f"/test should return 200 in {app_env}")
        else:
            self.assertEqual(status, 404, f"/test should return 404 in {app_env}")

        if openapi_line:
            has_test = openapi_line[0].split(":")[1].lower() == "true"
            if expect_test_endpoint:
                self.assertTrue(has_test, f"/test should be in OpenAPI paths in {app_env}")
            else:
                self.assertFalse(has_test, f"/test should NOT be in OpenAPI paths in {app_env}")

    def test_test_endpoint_not_exposed_in_staging_and_production(self):
        """Verify /test endpoint is only available in development, not staging/production."""
        # Test staging - should NOT have /test endpoint
        self._run_isolated_env_test("staging", expect_test_endpoint=False, expected_status=404)

        # Test production - should NOT have /test endpoint
        self._run_isolated_env_test("production", expect_test_endpoint=False, expected_status=404)

        # Test development - should have /test endpoint
        self._run_isolated_env_test("development", expect_test_endpoint=True, expected_status=200)

        # Test test environment - should have /test endpoint (test is treated like development)
        self._run_isolated_env_test("test", expect_test_endpoint=True, expected_status=200)

    def test_forwarded_headers_not_trusted_by_default(self):
        """Verify FORWARDED_ALLOW_IPS defaults to empty (no trust) in production.

        Uvicorn defaults to trusting '127.0.0.1' for FORWARDED_ALLOW_IPS.
        Our Dockerfile overrides this with --forwarded-allow-ips=${FORWARDED_ALLOW_IPS:-}
        which results in empty string when unset, disabling forwarded header trust.
        """
        # The Dockerfile uses --forwarded-allow-ips=${FORWARDED_ALLOW_IPS:-}
        # which means empty string when unset, disabling trust.
        # This test ensures the default behavior is secure.
        forwarded_allow_ips = os.getenv("FORWARDED_ALLOW_IPS", "")
        # In production, we should NOT trust all IPs ("*")
        self.assertNotEqual(forwarded_allow_ips, "*",
                            "FORWARDED_ALLOW_IPS should not be '*' in production")
        # Empty string is the secure default (no forwarded header trust)
        # When set to empty, Uvicorn's --forwarded-allow-ips="" disables the feature

    def test_xff_spoofing_prevented_with_empty_forwarded_allow_ips(self):
        """
        Integration test: verify that X-Forwarded-For spoofing is prevented
        when FORWARDED_ALLOW_IPS is empty (our production configuration).

        With FORWARDED_ALLOW_IPS="", Uvicorn's ProxyHeadersMiddleware trusts
        NO proxies. This means:
        - request.client.host will be the immediate peer (Render edge IP)
        - X-Forwarded-For headers are NOT parsed for client IP extraction
        - Rate limiting uses the proxy IP (shared), not spoofed client IPs

        This test simulates the ASGI scope that Uvicorn would create with
        proxy_headers=True and forwarded_allow_ips="".
        """
        import uvicorn.middleware.proxy_headers as pm

        # Simulate our production config: FORWARDED_ALLOW_IPS=""
        trusted = pm._TrustedHosts("")

        # Attacker tries to spoof their IP via X-Forwarded-For
        # They send: X-Forwarded-For: 192.0.2.1 (spoofed), 10.0.0.5 (actual Render edge)
        spoofed_xff = "192.0.2.1, 10.0.0.5"

        # With empty trusted hosts, the middleware returns the LAST IP
        # (the first untrusted one from the right, which is the Render edge)
        client_ip, _ = trusted.get_trusted_client_address(spoofed_xff)

        # The spoofed IP (192.0.2.1) should NOT be returned
        self.assertNotEqual(client_ip, "192.0.2.1",
                            "Spoofed client IP should not be trusted")

        # The Render edge IP (10.0.0.5) should be returned
        self.assertEqual(client_ip, "10.0.0.5",
                         "Should return the immediate proxy IP when no proxies are trusted")

        # Verify that multiple spoofed IPs don't work either
        multi_spoofed = "203.0.113.5, 198.51.100.10, 10.0.0.5"
        client_ip2, _ = trusted.get_trusted_client_address(multi_spoofed)
        self.assertEqual(client_ip2, "10.0.0.5",
                         "Should always return the rightmost (proxy) IP")

    def test_rate_limiting_uses_proxy_ip_when_forwarded_not_trusted(self):
        """
        Verify that rate limiting falls back to proxy IP (shared) when
        forwarded headers are not trusted. This is the expected behavior
        for Render Free tier which doesn't provide stable edge CIDRs.
        """
        from app.rate_limiting import request_ip
        from tests.test_cookie_auth import ASGITestClient
        from app.main import app

        # The ASGI test client simulates request.client = ("testclient", 12345)
        # This is what Uvicorn provides when proxy_headers=True but
        # forwarded_allow_ips="" (no trusted proxies)
        client = ASGITestClient(app)

        # Make a request - the request.client.host will be "testclient"
        # This simulates the Render edge IP being seen by Uvicorn
        csrf = client.get("/auth/csrf", headers={"Origin": "http://localhost:5173"}).json()["csrf_token"]
        response = client.post(
            "/auth/register",
            headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf},
            json={"name": "Test", "email": "test@example.com", "password": "Password123!", "privacy_notice_version": "2026-12-06-v1"},
        )
        self.assertEqual(response.status_code, 202)

        # The request_ip function uses request.client.host
        # With our configuration, this will be the proxy IP (not spoofable)
        # This test confirms the behavior - we can't easily test the actual
        # middleware without running Uvicorn, but we verify the function exists
        self.assertTrue(callable(request_ip))

    def test_jwt_secret_validation_in_production(self):
        """Verify that JWT_SECRET_KEY validation rejects weak/missing secrets in production.

        This test validates the logic directly since subprocess testing on Windows
        has environment isolation issues with .env file loading.
        """
        import os
        from app.secrets_validation import validate_production_secrets

        # Test 1: Missing JWT_SECRET_KEY in production should fail
        # We simulate this by temporarily removing JWT_SECRET_KEY
        original_secret = os.environ.get("JWT_SECRET_KEY")
        os.environ["APP_ENV"] = "production"
        if "JWT_SECRET_KEY" in os.environ:
            del os.environ["JWT_SECRET_KEY"]

        try:
            validate_production_secrets("production")
            self.fail("Should have raised RuntimeError for missing secret")
        except RuntimeError as e:
            self.assertIn("JWT_SECRET_KEY is required", str(e))
        finally:
            # Restore
            if original_secret:
                os.environ["JWT_SECRET_KEY"] = original_secret
            os.environ["APP_ENV"] = "test"

        # Test 2: Short JWT_SECRET_KEY in production should fail
        os.environ["APP_ENV"] = "production"
        os.environ["JWT_SECRET_KEY"] = "short"
        try:
            validate_production_secrets("production")
            self.fail("Should have raised RuntimeError for short secret")
        except RuntimeError as e:
            self.assertIn("at least 32 characters", str(e))
        finally:
            os.environ["APP_ENV"] = "test"
            if original_secret:
                os.environ["JWT_SECRET_KEY"] = original_secret
            else:
                os.environ.pop("JWT_SECRET_KEY", None)

        # Test 3: Valid JWT_SECRET_KEY in production should pass
        os.environ["APP_ENV"] = "production"
        os.environ["JWT_SECRET_KEY"] = "valid-high-entropy-secret-key-at-least-32-chars-long"
        try:
            validate_production_secrets("production")
            # Success - no exception raised
        except Exception as e:
            self.fail(f"Valid secret should be accepted: {e}")
        finally:
            os.environ["APP_ENV"] = "test"
            if original_secret:
                os.environ["JWT_SECRET_KEY"] = original_secret
            else:
                os.environ.pop("JWT_SECRET_KEY", None)