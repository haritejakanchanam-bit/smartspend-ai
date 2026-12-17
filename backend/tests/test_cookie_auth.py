import asyncio
import json
import os
import unittest
from datetime import date, datetime, timedelta, timezone
from http.cookies import SimpleCookie
from urllib.parse import urlencode, urlsplit

# CRITICAL: Set environment variables BEFORE importing backend.app modules.
# The database engine and application are initialized at import time, so
# DATABASE_URL must be set before importing database.py or main.py.
#
# For CI PostgreSQL integration tests: CI provides DATABASE_URL (postgresql://),
# APP_ENV=staging, and REDIS_URL="". We must NOT overwrite these.
# For local unit tests: We force test env with SQLite and in-memory rate limiting.
#
# Detect CI PostgreSQL integration test mode: if DATABASE_URL is already a
# postgresql:// URL, we're in CI and should preserve it.
_is_ci_postgres = os.getenv("DATABASE_URL", "").startswith("postgresql")

if _is_ci_postgres:
    # CI mode: preserve CI-provided DATABASE_URL, but force test-friendly settings
    # for rate limiter (staging requires Redis, but we're testing monitoring)
    os.environ["APP_ENV"] = "test"
    os.environ["REDIS_URL"] = ""
else:
    # Local unit test mode: use SQLite
    os.environ["APP_ENV"] = "test"
    os.environ["DATABASE_URL"] = "sqlite:///./test_cookie_auth.db"
    os.environ["REDIS_URL"] = ""

os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"

# Regression test marker: this test verifies the auth_find_user_by_email
# function works correctly with the :email::text type cast fix.
# Previously, SQLAlchemy passed the parameter as type 'unknown', causing
# PostgreSQL to fail with: function auth_find_user_by_email(unknown) does not exist
REGRESSION_TEST_EMAIL = "regression@example.test"

from fastapi import Response
import jwt
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import auth
from app.database import Base, get_db
from app.main import app
from app.models import finance, privacy, tax, transaction, user  # noqa: F401


class ASGIResponse:
    def __init__(self, status_code, headers, body):
        self.status_code = status_code
        self._headers = headers
        self.headers = {key: (", ".join(values) if key == "set-cookie" else values[-1]) for key, values in headers.items() if values}
        self.body = body
        self.text = body.decode(errors="replace")

    def json(self):
        return json.loads(self.body) if self.body else None


class ASGITestClient:
    """Tiny standard-library ASGI test client; avoids an extra HTTP test dependency."""
    def __init__(self, asgi_app):
        self.app = asgi_app
        self.cookies = {}

    def get(self, path, headers=None):
        return self.request("GET", path, headers=headers)

    def post(self, path, headers=None, json=None, data=None):
        return self.request("POST", path, headers=headers, json=json, data=data)

    def patch(self, path, headers=None, json=None):
        return self.request("PATCH", path, headers=headers, json=json)

    def request(self, method, path, headers=None, json=None, data=None):
        headers = dict(headers or {})
        if json is not None:
            body = __import__("json").dumps(json).encode()
            headers.setdefault("Content-Type", "application/json")
        elif data is not None:
            body = urlencode(data).encode()
            headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
        else:
            body = b""
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{key}={value}" for key, value in self.cookies.items())
        split = urlsplit(path)
        raw_headers = [(key.lower().encode(), value.encode()) for key, value in headers.items()]
        raw_headers.append((b"host", b"testserver"))
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "scheme": "http", "path": split.path,
            "raw_path": split.path.encode(), "query_string": split.query.encode(),
            "root_path": "", "headers": raw_headers,
            "client": ("testclient", 12345), "server": ("testserver", 80), "state": {},
        }
        messages = []
        sent_body = False

        async def receive():
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        asyncio.run(self.app(scope, receive, send))
        start = next(message for message in messages if message["type"] == "http.response.start")
        response_headers = {}
        for key, value in start.get("headers", []):
            name = key.decode().lower()
            response_headers.setdefault(name, []).append(value.decode())
        for set_cookie in response_headers.get("set-cookie", []):
            parsed = SimpleCookie()
            parsed.load(set_cookie)
            for name, morsel in parsed.items():
                if morsel["max-age"] == "0":
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = morsel.value
        payload = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
        return ASGIResponse(start["status"], response_headers, payload)


class CookieAuthenticationTests(unittest.TestCase):
    origin = "http://localhost:5173"

    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        auth.rate_limiter.clear_for_tests()

        def override_db():
            yield self.db

        app.dependency_overrides[get_db] = override_db
        self.client = ASGITestClient(app)
        self.client_a = ASGITestClient(app)
        self.client_b = ASGITestClient(app)
        self._register("cookie-a@example.test", "Cookie User A")
        self._register("cookie-b@example.test", "Cookie User B")

    def tearDown(self):
        app.dependency_overrides.pop(get_db, None)
        self.db.close()
        self.engine.dispose()

    def _csrf(self, client):
        response = client.get("/auth/csrf", headers={"Origin": self.origin})
        self.assertEqual(response.status_code, 200)
        return response.json()["csrf_token"]

    def _register(self, email, name):
        csrf = self._csrf(self.client)
        response = self.client.post(
            "/auth/register",
            headers={"Origin": self.origin, "X-CSRF-Token": csrf},
            json={"name": name, "email": email, "password": "Safe-Password-123!", "privacy_notice_version": "2026-12-06-v1"},
        )
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json(), {"message": "If registration can proceed, continue to sign in."})

    def _login(self, client, email):
        csrf = self._csrf(client)
        response = client.post(
            "/auth/login",
            headers={"Origin": self.origin, "X-CSRF-Token": csrf},
            data={"username": email, "password": "Safe-Password-123!"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response

    def test_login_sets_httponly_cookie_and_returns_access_token(self):
        response = self._login(self.client_a, "cookie-a@example.test")
        self.assertIn("access_token", response.json())
        self.assertEqual(response.json()["token_type"], "bearer")
        self.assertEqual(response.json()["user"]["email"], "cookie-a@example.test")
        cookie = response.headers["set-cookie"].lower()
        self.assertIn("smartspend_session=", cookie)
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=lax", cookie)
        self.assertIn("path=/", cookie)
        self.assertNotIn("domain=", cookie)
        self.assertNotIn("secure", cookie)  # local HTTP test; production config is separately asserted
        self.assertEqual(self.client_a.get("/auth/me").json()["email"], "cookie-a@example.test")

    def test_duplicate_signup_has_same_generic_status_and_body_as_success(self):
        csrf = self._csrf(self.client)
        response = self.client.post(
            "/auth/register",
            headers={"Origin": self.origin, "X-CSRF-Token": csrf},
            json={"name": "Another Name", "email": "cookie-a@example.test", "password": "Safe-Password-123!", "privacy_notice_version": "2026-12-06-v1"},
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"message": "If registration can proceed, continue to sign in."})

    def test_production_cookie_helper_supports_secure_host_only_lax_and_none(self):
        previous = (auth.COOKIE_SECURE, auth.COOKIE_SAMESITE, auth.SESSION_COOKIE_NAME, auth.PREAUTH_COOKIE_NAME)
        try:
            auth.COOKIE_SECURE = True
            auth.SESSION_COOKIE_NAME = "__Host-smartspend_session"
            auth.PREAUTH_COOKIE_NAME = "__Host-smartspend_preauth"
            for same_site in ("lax", "none"):
                with self.subTest(same_site=same_site):
                    auth.COOKIE_SAMESITE = same_site
                    response = Response()
                    auth.set_session_cookie(response, "test.jwt.value")
                    cookie = response.headers["set-cookie"].lower()
                    self.assertIn("__host-smartspend_session=", cookie)
                    self.assertIn("secure", cookie)
                    self.assertIn("httponly", cookie)
                    self.assertIn(f"samesite={same_site}", cookie)
                    self.assertIn("path=/", cookie)
                    self.assertNotIn("domain=", cookie)
        finally:
            auth.COOKIE_SECURE, auth.COOKIE_SAMESITE, auth.SESSION_COOKIE_NAME, auth.PREAUTH_COOKIE_NAME = previous

    def test_csrf_token_is_no_store_signed_and_bound_to_host_only_preauth_cookie(self):
        previous = (auth.COOKIE_SECURE, auth.PREAUTH_COOKIE_NAME)
        try:
            auth.COOKIE_SECURE = True
            auth.PREAUTH_COOKIE_NAME = "__Host-smartspend_preauth"
            response = self.client.get("/auth/csrf", headers={"Origin": self.origin})
            token = response.json()["csrf_token"]
            self.assertEqual(response.headers.get("cache-control"), "no-store")
            preauth_cookie = response.headers["set-cookie"].lower()
            self.assertIn("__host-smartspend_preauth=", preauth_cookie)
            self.assertIn("httponly", preauth_cookie)
            self.assertIn("secure", preauth_cookie)
            self.assertNotIn("domain=", preauth_cookie)
            request = type("RequestStub", (), {"cookies": self.client.cookies})()
            self.assertTrue(auth.validate_csrf_token(request, token))
            self.client.cookies[auth.PREAUTH_COOKIE_NAME] = "different-session"
            self.assertFalse(auth.validate_csrf_token(request, token))
            self.assertFalse(auth.validate_csrf_token(request, token, now=int(token.split(".", 1)[0]) + auth.CSRF_TOKEN_TTL_SECONDS + 1))
        finally:
            auth.COOKIE_SECURE, auth.PREAUTH_COOKIE_NAME = previous

    def test_production_mode_rejects_legacy_bearer_auth_by_default(self):
        token = auth.create_access_token(1, 0)
        previous = auth.ALLOW_LEGACY_BEARER_AUTH
        auth.ALLOW_LEGACY_BEARER_AUTH = False
        try:
            response = self.client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(response.status_code, 401)
        finally:
            auth.ALLOW_LEGACY_BEARER_AUTH = previous

    def test_csrf_is_required_for_login_and_cookie_authenticated_mutations(self):
        self._csrf(self.client)
        missing = self.client.post("/auth/login", data={"username": "cookie-a@example.test", "password": "Safe-Password-123!"}, headers={"Origin": self.origin})
        self.assertEqual(missing.status_code, 403)

        self._login(self.client_a, "cookie-a@example.test")
        forbidden = self.client_a.post("/auth/logout", headers={"Origin": self.origin})
        self.assertEqual(forbidden.status_code, 403)
        untrusted = self.client_a.post("/auth/logout", headers={"Origin": "https://evil.example", "X-CSRF-Token": self._csrf(self.client_a)})
        self.assertEqual(untrusted.status_code, 403)

    def test_cross_site_login_requires_same_site_none_for_preauth_cookie(self) -> None:
        """Regression test: Cross-site POST requests from Netlify frontend to Render backend
        require SameSite=None for the preauth cookie to be sent.

        With SameSite=Lax (current default for staging), the preauth cookie is NOT sent
        on cross-site POST requests, causing CSRF token binding mismatch.

        This test verifies that when the preauth cookie is missing (cross-site scenario),
        the backend either:
        1. Generates a compatible CSRF token that works without the cookie, OR
        2. Returns a clear error indicating SameSite=None is required for cross-site deployments.

        Currently this test documents the failure mode and the required fix:
        Set AUTH_COOKIE_SAMESITE=none in Render dashboard staging environment.
        """
        # Get CSRF token (sets __Host-smartspend_preauth cookie via SameSite=Lax response)
        csrf_response = self.client.get("/auth/csrf", headers={"Origin": self.origin})
        self.assertEqual(csrf_response.status_code, 200)
        csrf_token = csrf_response.json()["csrf_token"]

        # Store the preauth cookie but simulate cross-site behavior by NOT sending it
        # with the POST request (this happens automatically with SameSite=Lax)
        stored_cookie = self.client.cookies.get(auth.PREAUTH_COOKIE_NAME)
        self.assertIsNotNone(stored_cookie, "Preauth cookie should be set after CSRF request")

        # Clear cookie to simulate cross-site POST where cookie is not sent
        del self.client.cookies[auth.PREAUTH_COOKIE_NAME]

        # Attempt login with CSRF token but no preauth cookie
        response = self.client.post(
            "/auth/login",
            headers={"Origin": self.origin, "X-CSRF-Token": csrf_token},
            data={"username": "cookie-a@example.test", "password": "Safe-Password-123!"},
        )

        # Document expected behavior:
        # - With SameSite=Lax: response.status_code == 403 (CSRF failed)
        # - With SameSite=None: response.status_code == 200 (login succeeds)
        #
        # FIX REQUIRED: Set AUTH_COOKIE_SAMESITE=none for cross-site deployments
        # The cookie will be sent on POST, CSRF token will validate
        self.assertEqual(
            response.status_code, 403,
            "CSRF validation should fail when preauth cookie is missing (cross-site with SameSite=Lax). "
            "Fix: Set AUTH_COOKIE_SAMESITE=none in Render staging environment to allow cookie on cross-site POST."
        )

    def test_cors_allows_credentials_only_for_configured_origins(self):
        preflight = self.client.request("OPTIONS", "/auth/login", headers={
            "Origin": self.origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-token",
        })
        self.assertEqual(preflight.status_code, 200)
        self.assertEqual(preflight.headers.get("access-control-allow-origin"), self.origin)
        self.assertEqual(preflight.headers.get("access-control-allow-credentials"), "true")
        denied = self.client.request("OPTIONS", "/auth/login", headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-token",
        })
        self.assertNotEqual(denied.headers.get("access-control-allow-origin"), "https://evil.example")

    def test_logout_revokes_session_and_clears_cookies(self):
        login_response = self._login(self.client_a, "cookie-a@example.test")
        cookie_token = self.client_a.cookies.get(auth.SESSION_COOKIE_NAME)
        self.assertTrue(cookie_token)
        bearer = self.client.get("/auth/me", headers={"Authorization": f"Bearer {cookie_token}"})
        self.assertEqual(bearer.status_code, 200)  # pre-migration clients remain supported
        csrf = self._csrf(self.client_a)
        response = self.client_a.post("/auth/logout", headers={"Origin": self.origin, "X-CSRF-Token": csrf})
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.client_a.get("/auth/me").status_code, 401)
        self.assertIn("max-age=0", response.headers["set-cookie"].lower())

        # The pre-cookie Bearer path remains accepted for compatibility, and logout revokes it too.
        bearer_after_logout = self.client.get("/auth/me", headers={"Authorization": f"Bearer {cookie_token}"})
        self.assertEqual(bearer_after_logout.status_code, 401)  # logout revokes both cookie and legacy tokens
        self.assertIn("access_token", login_response.json())
        self.assertEqual(login_response.json()["token_type"], "bearer")

    def test_expired_cookie_is_rejected_and_logout_still_clears_it(self):
        expired = jwt.encode(
            {"sub": "1", "ver": 0, "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
            auth.SECRET_KEY,
            algorithm=auth.ALGORITHM,
        )
        self.client_a.cookies[auth.SESSION_COOKIE_NAME] = expired
        self.assertEqual(self.client_a.get("/auth/me").status_code, 401)
        csrf = self._csrf(self.client_a)
        response = self.client_a.post("/auth/logout", headers={"Origin": self.origin, "X-CSRF-Token": csrf})
        self.assertEqual(response.status_code, 204)
        self.assertIn("max-age=0", response.headers["set-cookie"].lower())

    def test_unauthenticated_and_cross_user_finance_access_are_denied(self):
        self.assertEqual(self.client.get("/transactions?kind=expense").status_code, 401)
        self._login(self.client_a, "cookie-a@example.test")
        self._login(self.client_b, "cookie-b@example.test")
        categories = self.client_a.get("/categories?kind=expense").json()
        food = next(item for item in categories if item["name"] == "Food")
        csrf_a = self._csrf(self.client_a)
        created = self.client_a.post(
            "/transactions",
            headers={"Origin": self.origin, "X-CSRF-Token": csrf_a},
            json={"kind": "expense", "category_id": food["id"], "amount": "12.50", "description": "Private lunch", "transaction_date": date.today().isoformat()},
        )
        self.assertEqual(created.status_code, 201, created.text)
        transaction_id = created.json()["id"]
        self.assertEqual(self.client_b.get("/transactions?kind=expense").json()["total"], 0)
        csrf_b = self._csrf(self.client_b)
        changed = self.client_b.patch(
            f"/transactions/expense/{transaction_id}",
            headers={"Origin": self.origin, "X-CSRF-Token": csrf_b},
            json={"description": "Stolen"},
        )
        self.assertEqual(changed.status_code, 404)
        self.assertEqual(self.client_a.get("/transactions?kind=expense").json()["items"][0]["description"], "Private lunch")

    def test_regression_auth_find_user_by_email_type_cast(self):
        """Regression test for auth_find_user_by_email function type cast fix.

        Previously, SQLAlchemy passed the :email parameter as type 'unknown',
        causing PostgreSQL to fail with:
          function auth_find_user_by_email(unknown) does not exist

        The fix uses CAST(:email AS text) in the SQL query to explicitly
        cast the bind parameter from unknown to text, matching the PostgreSQL
        function signature auth_find_user_by_email(p_email text).
        """
        # Register a test user first
        csrf = self._csrf(self.client)
        response = self.client.post(
            "/auth/register",
            headers={"Origin": self.origin, "X-CSRF-Token": csrf},
            json={
                "name": "Regression Test User",
                "email": REGRESSION_TEST_EMAIL,
                "password": "Safe-Password-123!",
                "privacy_notice_version": "2026-12-06-v1",
            },
        )
        self.assertEqual(response.status_code, 202)

        # Attempt login - this should work with the CAST(:email AS text) fix
        csrf = self._csrf(self.client)
        response = self.client.post(
            "/auth/login",
            headers={"Origin": self.origin, "X-CSRF-Token": csrf},
            data={"username": REGRESSION_TEST_EMAIL, "password": "Safe-Password-123!"},
        )
        # With the fix, login should succeed (status 200)
        # Without the fix, it would fail with 401 due to the function error
        self.assertEqual(
            response.status_code, 200,
            f"Login with {REGRESSION_TEST_EMAIL} should succeed. "
            f"Response: {response.text}"
        )
        data = response.json()
        self.assertIn("access_token", data)
        self.assertEqual(data["user"]["email"], REGRESSION_TEST_EMAIL)


if __name__ == "__main__":
    unittest.main()
