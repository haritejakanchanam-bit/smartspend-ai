"""Shared fixed-window abuse controls. Production is fail-closed without Redis."""

from __future__ import annotations

import hashlib
import os
import threading
import time

from fastapi import HTTPException, Request, status


class MemoryCounterStore:
    """Development/test store; never selected for production."""

    def __init__(self):
        self._values = {}
        self._lock = threading.Lock()

    def increment(self, key: str, window_seconds: int) -> tuple[int, int]:
        now = time.monotonic()
        with self._lock:
            count, expires_at = self._values.get(key, (0, now + window_seconds))
            if expires_at <= now:
                count, expires_at = 0, now + window_seconds
            count += 1
            self._values[key] = (count, expires_at)
            return count, max(1, int(expires_at - now))

    def clear(self):
        with self._lock:
            self._values.clear()


class RedisCounterStore:
    _SCRIPT = """
    local count = redis.call('INCR', KEYS[1])
    if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
    local ttl = redis.call('TTL', KEYS[1])
    return {count, ttl}
    """

    def __init__(self, url: str):
        try:
            import redis
        except ImportError as exc:
            raise RuntimeError("Install the redis package to enable shared production rate limits") from exc
        self.client = redis.Redis.from_url(
            url, socket_connect_timeout=1.5, socket_timeout=1.5,
            health_check_interval=30, decode_responses=True,
        )

    def increment(self, key: str, window_seconds: int) -> tuple[int, int]:
        count, ttl = self.client.eval(self._SCRIPT, 1, key, window_seconds)
        return int(count), max(1, int(ttl))

    def ping(self):
        return self.client.ping()

    def clear(self):
        # Only test doubles expose clear; production Redis is never flushed.
        raise RuntimeError("Production rate-limit state cannot be cleared by the application")


class RateLimiter:
    def __init__(self, store, prefix: str = "smartspend:ratelimit"):
        self.store = store
        self.prefix = prefix

    def clear_for_tests(self):
        clear = getattr(self.store, "clear", None)
        if clear is None or isinstance(self.store, RedisCounterStore):
            raise RuntimeError("Rate-limit store is not a disposable test store")
        clear()

    def enforce(self, action: str, identity: str, limit: int, window_seconds: int) -> None:
        if limit < 1 or window_seconds < 1:
            raise RuntimeError("Rate-limit bounds must be positive")
        digest = hashlib.sha256(identity.encode("utf-8", errors="replace")).hexdigest()
        key = f"{self.prefix}:{action}:{digest}"
        try:
            count, ttl = self.store.increment(key, window_seconds)
        except Exception as exc:
            # Never fall back to a per-worker counter after a shared-store failure.
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication protection is temporarily unavailable. Please try again shortly.",
                headers={"Retry-After": "5"},
            ) from exc
        if count > limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many attempts. Wait and try again.",
                headers={"Retry-After": str(ttl)},
            )

    def verify_available(self):
        ping = getattr(self.store, "ping", None)
        if ping is None:
            return
        try:
            if not ping():
                raise RuntimeError("Shared rate-limit service did not respond to its health check")
        except Exception as exc:
            # RedisConnectionError and other transport failures mean the shared
            # store is unreachable — fail closed rather than crashing with a
            # raw transport exception.
            raise RuntimeError(
                "Shared rate-limit service health check failed: {exc}".format(exc=exc)
            ) from exc


def build_rate_limiter():
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    redis_url = os.getenv("REDIS_URL", "").strip()
    if app_env in {"staging", "production"}:
        if not redis_url:
            raise RuntimeError("REDIS_URL is required in staging/production; in-memory rate limiting is not permitted")
        # NOTE: do not ping Redis at import time. redis-py connects lazily;
        # availability is enforced fail-closed at request time by enforce()
        # (HTTP 503) and at real startup by the app lifespan's
        # verify_available() check. Pinging at import makes the whole app
        # unimportable whenever Redis is briefly unreachable and breaks
        # OpenAPI/test imports that never serve traffic.
        return RateLimiter(RedisCounterStore(redis_url))
    if redis_url:
        return RateLimiter(RedisCounterStore(redis_url))
    return RateLimiter(MemoryCounterStore())


rate_limiter = build_rate_limiter()
AUTH_RATE_LIMIT_PER_MINUTE = int(os.getenv("AUTH_RATE_LIMIT_PER_MINUTE", "10"))


def reset_rate_limiter_for_tests() -> None:
    """Rebuild the rate_limiter with current environment variables.
    Useful for tests that change APP_ENV or REDIS_URL after module import."""
    global rate_limiter
    rate_limiter = build_rate_limiter()
AUTH_ACCOUNT_RATE_LIMIT_PER_MINUTE = int(os.getenv("AUTH_ACCOUNT_RATE_LIMIT_PER_MINUTE", "5"))
AUTH_SIGNUP_ACCOUNT_RATE_LIMIT_PER_HOUR = int(os.getenv("AUTH_SIGNUP_ACCOUNT_RATE_LIMIT_PER_HOUR", "5"))
PRIVACY_RATE_LIMIT_PER_HOUR = int(os.getenv("PRIVACY_RATE_LIMIT_PER_HOUR", "10"))
AUTH_RECOVERY_RATE_LIMIT_PER_HOUR = int(os.getenv("AUTH_RECOVERY_RATE_LIMIT_PER_HOUR", "5"))
OCR_RATE_LIMIT_PER_HOUR = int(os.getenv("OCR_RATE_LIMIT_PER_HOUR", "10"))


def request_ip(request: Request) -> str:
    # Use ASGI's client address. Only Uvicorn's explicitly configured trusted
    # proxy middleware may replace it from forwarded headers.
    client = request.client
    return client.host if client and client.host else "unknown"


def limit_registration_attempts(request: Request):
    rate_limiter.enforce("register-ip", request_ip(request), AUTH_RATE_LIMIT_PER_MINUTE, 60)


def limit_registration_account(email: str):
    rate_limiter.enforce("register-account", email.strip().lower(), AUTH_SIGNUP_ACCOUNT_RATE_LIMIT_PER_HOUR, 3600)


def limit_login_attempts(request: Request):
    rate_limiter.enforce("login-ip", request_ip(request), AUTH_RATE_LIMIT_PER_MINUTE, 60)


def limit_login_account(email: str):
    rate_limiter.enforce("login-account", email.strip().lower(), AUTH_ACCOUNT_RATE_LIMIT_PER_MINUTE, 60)


def limit_recovery_operation(action: str, request: Request, email: str):
    rate_limiter.enforce(f"{action}-ip", request_ip(request), AUTH_RECOVERY_RATE_LIMIT_PER_HOUR, 3600)
    rate_limiter.enforce(f"{action}-account", email.strip().lower(), AUTH_RECOVERY_RATE_LIMIT_PER_HOUR, 3600)


def limit_privacy_request(request: Request, user_id: int):
    limit_sensitive_privacy_operation("privacy-request", request, user_id)


def limit_sensitive_privacy_operation(action: str, request: Request, user_id: int):
    rate_limiter.enforce(f"{action}-ip", request_ip(request), PRIVACY_RATE_LIMIT_PER_HOUR, 3600)
    rate_limiter.enforce(f"{action}-user", str(user_id), PRIVACY_RATE_LIMIT_PER_HOUR, 3600)


def limit_receipt_scan(request: Request, user_id: int):
    """Bound CPU-heavy OCR by caller and account using the shared limiter."""
    rate_limiter.enforce("receipt-scan-ip", request_ip(request), OCR_RATE_LIMIT_PER_HOUR, 3600)
    rate_limiter.enforce("receipt-scan-user", str(user_id), OCR_RATE_LIMIT_PER_HOUR, 3600)
