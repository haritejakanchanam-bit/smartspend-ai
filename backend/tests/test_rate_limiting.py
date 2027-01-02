import os
import threading
import unittest
from collections import defaultdict

from fastapi import HTTPException

from app.rate_limiting import RateLimiter, build_rate_limiter, limit_registration_account


class SharedCounterBackend:
    """Atomic shared fake used to model independent worker processes."""
    def __init__(self):
        self.counts = defaultdict(int)
        self.lock = threading.Lock()

    def increment(self, key, window_seconds):
        with self.lock:
            count, expires_at = self.counts.get(key, (0, 0))
            now = __import__('time').time()
            if expires_at <= now:
                count, expires_at = 0, now + window_seconds
            count += 1
            self.counts[key] = (count, expires_at)
            return count, max(1, int(expires_at - __import__('time').time()))

    def clear(self):
        with self.lock:
            self.counts.clear()


class UnavailableBackend:
    def increment(self, key, window_seconds):
        raise ConnectionError("offline")


class RateLimitingTests(unittest.TestCase):
    def test_two_worker_limiters_share_atomic_rate_limit_state(self):
        shared = SharedCounterBackend()
        worker_a = RateLimiter(shared)
        worker_b = RateLimiter(shared)
        worker_a.enforce("login", "person@example.test", 2, 60)
        worker_b.enforce("login", "person@example.test", 2, 60)
        with self.assertRaises(HTTPException) as limited:
            worker_a.enforce("login", "person@example.test", 2, 60)
        self.assertEqual(limited.exception.status_code, 429)
        self.assertIn("Retry-After", limited.exception.headers)
        key = next(iter(shared.counts))
        self.assertNotIn("person@example.test", key)

    def test_signup_is_limited_per_normalized_account_without_raw_email_key(self):
        from app import rate_limiting

        previous = rate_limiting.AUTH_SIGNUP_ACCOUNT_RATE_LIMIT_PER_HOUR
        rate_limiting.AUTH_SIGNUP_ACCOUNT_RATE_LIMIT_PER_HOUR = 1
        limiter = rate_limiting.rate_limiter
        try:
            limiter.clear_for_tests()
            limit_registration_account(" PERSON@example.test ")
            with self.assertRaises(HTTPException) as limited:
                limit_registration_account("person@example.test")
            self.assertEqual(limited.exception.status_code, 429)
            self.assertNotIn("person@example.test", next(iter(limiter.store._values)))
        finally:
            limiter.clear_for_tests()
            rate_limiting.AUTH_SIGNUP_ACCOUNT_RATE_LIMIT_PER_HOUR = previous

    def test_shared_backend_outage_fails_closed_without_local_fallback(self):
        limiter = RateLimiter(UnavailableBackend())
        with self.assertRaises(HTTPException) as unavailable:
            limiter.enforce("login", "person@example.test", 5, 60)
        self.assertEqual(unavailable.exception.status_code, 503)

    def test_production_refuses_to_start_without_shared_redis(self):
        previous = {key: os.environ.get(key) for key in ("APP_ENV", "REDIS_URL")}
        try:
            os.environ["APP_ENV"] = "production"
            os.environ.pop("REDIS_URL", None)
            with self.assertRaisesRegex(RuntimeError, "REDIS_URL is required"):
                build_rate_limiter()
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_staging_refuses_to_start_without_shared_redis(self):
        previous = {key: os.environ.get(key) for key in ("APP_ENV", "REDIS_URL")}
        try:
            os.environ["APP_ENV"] = "staging"
            os.environ.pop("REDIS_URL", None)
            with self.assertRaisesRegex(RuntimeError, "REDIS_URL is required"):
                build_rate_limiter()
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_redis_connection_error_is_fail_closed(self):
        """A Redis ConnectionError during enforce() results in 503, not a silent pass."""
        class ConnectionErrorBackend:
            def increment(self, key, window_seconds):
                import redis
                raise redis.exceptions.ConnectionError("Connection refused")

        limiter = RateLimiter(ConnectionErrorBackend())
        with self.assertRaises(HTTPException) as ctx:
            limiter.enforce("login", "person@example.test", 5, 60)
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("Retry-After", ctx.exception.headers)

    def test_verify_available_handles_connection_error(self):
        """verify_available() wraps Redis ping() ConnectionError into a clean RuntimeError."""
        class FailingPingBackend:
            def ping(self):
                import redis
                raise redis.exceptions.ConnectionError("Connection refused")

        limiter = RateLimiter(FailingPingBackend())
        with self.assertRaises(RuntimeError) as ctx:
            limiter.verify_available()
        self.assertIn("health check failed", str(ctx.exception))

    def test_verify_available_handles_false_ping(self):
        """verify_available() raises when ping() returns False."""
        class FalsePingBackend:
            def ping(self):
                return False

        limiter = RateLimiter(FalsePingBackend())
        with self.assertRaises(RuntimeError) as ctx:
            limiter.verify_available()
        self.assertIn("did not respond", str(ctx.exception))

    def test_verify_available_passes_when_redis_responds(self):
        """verify_available() passes when Redis ping() returns True."""
        class HealthyPingBackend:
            def ping(self):
                return True

        limiter = RateLimiter(HealthyPingBackend())
        # Should not raise
        limiter.verify_available()

    def test_redis_outage_then_recovery(self):
        """Rate limiter transitions from unavailable to available after recovery."""
        state = {"available": False}

        class StatefulBackend:
            def increment(self, key, window_seconds):
                if not state["available"]:
                    import redis
                    raise redis.exceptions.ConnectionError("Connection refused")
                state["counts"][key] = state["counts"].get(key, 0) + 1
                return state["counts"][key], window_seconds

        state["counts"] = {}
        limiter = RateLimiter(StatefulBackend())

        # While Redis is down, enforcement fails closed with 503
        with self.assertRaises(HTTPException) as ctx:
            limiter.enforce("login", "person@example.test", 5, 60)
        self.assertEqual(ctx.exception.status_code, 503)

        # After recovery, enforcement works normally
        state["available"] = True
        limiter.enforce("login", "person@example.test", 5, 60)  # should not raise
        limiter.enforce("login", "person@example.test", 5, 60)  # should not raise


if __name__ == "__main__":
    unittest.main()