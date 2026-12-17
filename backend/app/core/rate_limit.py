"""Multi-tenant sliding-window API rate limiter backed by Redis with safe in-memory fallback.

Uses pure ASGI middleware (never ``BaseHTTPMiddleware``) so SSE streams pass
through unbuffered. Excludes ``/health`` and ``/metrics`` (plus OpenAPI docs)
from throttling, keys tenant endpoints by verified JWT ``org_id`` (falling back
to client IP when unauthenticated) and public auth/SSO handshake endpoints by
client IP, and returns HTTP ``429`` with ``Retry-After`` and
``X-RateLimit-Remaining`` headers when the limit is exceeded.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import threading
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings
from app.core.security import TOKEN_TYPE_ACCESS, decode_token

logger = logging.getLogger(__name__)

EXCLUDED_PATHS: frozenset[str] = frozenset(
    {"/health", "/metrics", "/docs", "/redoc", "/openapi.json"}
)

AUTH_RATE_LIMITED_PATHS: frozenset[str] = frozenset(
    {
        "/api/v1/auth/login",
        "/api/v1/auth/register",
        "/api/v1/auth/refresh",
    }
)

_MEMORY_PRUNE_THRESHOLD = 1024

_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local ttl_sec = tonumber(ARGV[5])

redis.call('ZREMRANGEBYSCORE', key, 0, now_ms - window_ms)
local count = redis.call('ZCARD', key)
if count < limit then
    redis.call('ZADD', key, now_ms, member)
    redis.call('EXPIRE', key, ttl_sec)
    return {1, limit - count - 1, 0}
end

local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
local retry_ms = window_ms
if oldest and oldest[2] then
    retry_ms = (tonumber(oldest[2]) + window_ms) - now_ms
end
if retry_ms < 1000 then
    retry_ms = 1000
end
redis.call('EXPIRE', key, ttl_sec)
return {0, 0, math.ceil(retry_ms / 1000)}
"""


@dataclass(slots=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int
    backend: str = "memory"


def _is_excluded_path(path: str) -> bool:
    if path in EXCLUDED_PATHS:
        return True
    return path.startswith("/docs/") or path.startswith("/redoc/")


def _is_auth_rate_limited_path(path: str) -> bool:
    if path in AUTH_RATE_LIMITED_PATHS:
        return True
    if path.startswith("/api/v1/sso/") and (
        path.endswith("/authorize") or path.endswith("/callback")
    ):
        return True
    return False


def _extract_header(scope: Scope, name: bytes) -> str | None:
    target = name.lower()
    for key, value in scope.get("headers", []):
        if key.lower() == target:
            return value.decode("latin-1", errors="ignore").strip()
    return None


def _extract_client_ip(scope: Scope) -> str:
    client = scope.get("client")
    if isinstance(client, (tuple, list)) and client and client[0]:
        return str(client[0])
    real_ip = _extract_header(scope, b"x-real-ip")
    if real_ip:
        return real_ip
    return "unknown"


def _extract_tenant_identifier(scope: Scope) -> tuple[str, str, int]:
    """Return ``(bucket, identifier, limit)`` for the incoming HTTP request."""
    path = str(scope.get("path") or "/")
    client_ip = _extract_client_ip(scope)

    if _is_auth_rate_limited_path(path):
        limit = max(1, int(settings.rate_limit_auth_per_minute))
        return "auth", f"ip:{client_ip}", limit

    limit = max(1, int(settings.rate_limit_requests_per_minute))
    org_id: str | None = None

    auth_header = _extract_header(scope, b"authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            try:
                claims = decode_token(token, expected_type=TOKEN_TYPE_ACCESS)
                raw_org = claims.get("org_id")
                if raw_org:
                    org_id = str(uuid.UUID(str(raw_org)))
            except Exception:  # noqa: BLE001 - invalid JWT falls back to IP bucket
                org_id = None

    identifier = f"org:{org_id}" if org_id else f"ip:{client_ip}"
    return "api", identifier, limit


class SlidingWindowRateLimiter:
    """Sliding-window rate limiter using Redis ZSET with thread-safe memory fallback."""

    def __init__(
        self,
        *,
        redis_url: str | None = None,
        window_seconds: int = 60,
        redis_client: Any = None,
        time_fn: Callable[[], float] | None = None,
    ) -> None:
        self._redis_url = redis_url
        self.window_seconds = max(1, int(window_seconds))
        self._injected_redis = redis_client
        self._time_fn = time_fn or time.time
        self._lock = threading.Lock()
        self._memory_windows: dict[str, deque[int]] = defaultdict(deque)
        self._loop_clients: dict[int, Any] = {}

    def _effective_redis_url(self) -> str:
        if self._redis_url is not None:
            return self._redis_url
        return settings.redis_url

    async def _get_redis(self) -> Any | None:
        if self._injected_redis is not None:
            return self._injected_redis
        url = self._effective_redis_url().strip()
        if not url:
            return None
        loop_id = id(asyncio.get_running_loop())
        client = self._loop_clients.get(loop_id)
        if client is None:
            from redis.asyncio import Redis

            client = Redis.from_url(url, decode_responses=True, socket_connect_timeout=1.0)
            self._loop_clients[loop_id] = client
        return client

    def _drop_loop_redis(self) -> None:
        try:
            loop_id = id(asyncio.get_running_loop())
            self._loop_clients.pop(loop_id, None)
        except RuntimeError:
            pass

    async def check(self, key: str, *, limit: int) -> RateLimitDecision:
        """Evaluate whether ``key`` may proceed under ``limit`` requests per window."""
        safe_limit = max(1, int(limit))
        now_ms = int(self._time_fn() * 1000)
        window_ms = self.window_seconds * 1000
        redis_key = f"rate_limit:{key}"

        redis_client = await self._get_redis()
        if redis_client is not None:
            try:
                return await self._check_redis(
                    redis_client,
                    redis_key=redis_key,
                    now_ms=now_ms,
                    window_ms=window_ms,
                    limit=safe_limit,
                )
            except Exception:
                logger.warning(
                    "Redis unavailable for rate limiting (%s); using in-memory fallback",
                    redis_key,
                )
                self._drop_loop_redis()

        return self._check_memory(
            redis_key=redis_key,
            now_ms=now_ms,
            window_ms=window_ms,
            limit=safe_limit,
        )

    async def _check_redis(
        self,
        redis_client: Any,
        *,
        redis_key: str,
        now_ms: int,
        window_ms: int,
        limit: int,
    ) -> RateLimitDecision:
        member = f"{now_ms}:{uuid.uuid4().hex[:8]}"
        ttl_sec = self.window_seconds + 5

        if hasattr(redis_client, "eval"):
            try:
                raw = await redis_client.eval(
                    _SLIDING_WINDOW_LUA,
                    1,
                    redis_key,
                    now_ms,
                    window_ms,
                    limit,
                    member,
                    ttl_sec,
                )
                allowed_flag, remaining, retry_after = int(raw[0]), int(raw[1]), int(raw[2])
                return RateLimitDecision(
                    allowed=bool(allowed_flag),
                    limit=limit,
                    remaining=max(0, remaining),
                    retry_after=max(0, retry_after),
                    backend="redis",
                )
            except (AttributeError, NotImplementedError):
                pass

        await redis_client.zremrangebyscore(redis_key, 0, now_ms - window_ms)
        count = int(await redis_client.zcard(redis_key))
        if count < limit:
            await redis_client.zadd(redis_key, {member: now_ms})
            await redis_client.expire(redis_key, ttl_sec)
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=max(0, limit - count - 1),
                retry_after=0,
                backend="redis",
            )

        oldest = await redis_client.zrange(redis_key, 0, 0, withscores=True)
        retry_ms = window_ms
        if oldest:
            retry_ms = int(float(oldest[0][1]) + window_ms - now_ms)
        retry_after = max(1, math.ceil(max(1000, retry_ms) / 1000.0))
        await redis_client.expire(redis_key, ttl_sec)
        return RateLimitDecision(
            allowed=False,
            limit=limit,
            remaining=0,
            retry_after=retry_after,
            backend="redis",
        )

    def _check_memory(
        self,
        *,
        redis_key: str,
        now_ms: int,
        window_ms: int,
        limit: int,
    ) -> RateLimitDecision:
        cutoff_ms = now_ms - window_ms
        with self._lock:
            if len(self._memory_windows) > _MEMORY_PRUNE_THRESHOLD:
                stale_keys = [
                    key
                    for key, timestamps in self._memory_windows.items()
                    if not timestamps or timestamps[-1] <= cutoff_ms
                ]
                for stale_key in stale_keys:
                    self._memory_windows.pop(stale_key, None)

            bucket = self._memory_windows[redis_key]
            while bucket and bucket[0] <= cutoff_ms:
                bucket.popleft()
            if len(bucket) < limit:
                bucket.append(now_ms)
                return RateLimitDecision(
                    allowed=True,
                    limit=limit,
                    remaining=max(0, limit - len(bucket)),
                    retry_after=0,
                    backend="memory",
                )
            oldest_ms = bucket[0] if bucket else now_ms
            retry_after = max(1, math.ceil(max(1000, oldest_ms + window_ms - now_ms) / 1000.0))
            return RateLimitDecision(
                allowed=False,
                limit=limit,
                remaining=0,
                retry_after=retry_after,
                backend="memory",
            )

    async def reset(self) -> None:
        """Clear in-memory windows and best-effort ``rate_limit:*`` keys in Redis."""
        with self._lock:
            self._memory_windows.clear()
        redis_client = await self._get_redis()
        if redis_client is None:
            return
        try:
            if hasattr(redis_client, "scan_iter"):
                keys = [key async for key in redis_client.scan_iter(match="rate_limit:*")]
                if keys:
                    await redis_client.delete(*keys)
        except Exception:  # noqa: BLE001 - best-effort test reset
            self._drop_loop_redis()


default_rate_limiter = SlidingWindowRateLimiter()


class RateLimitMiddleware:
    """Pure ASGI middleware enforcing per-tenant and auth sliding-window rate limits."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        limiter: SlidingWindowRateLimiter | None = None,
    ) -> None:
        self.app = app
        self.limiter = limiter or default_rate_limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not settings.rate_limit_enabled:
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        path = str(scope.get("path") or "/")
        if method == "OPTIONS" or _is_excluded_path(path):
            await self.app(scope, receive, send)
            return

        bucket, identifier, limit = _extract_tenant_identifier(scope)
        decision = await self.limiter.check(f"{bucket}:{identifier}", limit=limit)

        if not decision.allowed:
            payload = json.dumps({"detail": "Too Many Requests. Rate limit exceeded."}).encode(
                "utf-8"
            )
            headers = [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode("ascii")),
                (b"retry-after", str(decision.retry_after).encode("ascii")),
                (b"x-ratelimit-limit", str(decision.limit).encode("ascii")),
                (b"x-ratelimit-remaining", b"0"),
            ]
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": headers,
                }
            )
            await send({"type": "http.response.body", "body": payload, "more_body": False})
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {key.lower() for key, _ in headers}
                if b"x-ratelimit-limit" not in existing:
                    headers.append((b"x-ratelimit-limit", str(decision.limit).encode("ascii")))
                if b"x-ratelimit-remaining" not in existing:
                    headers.append(
                        (b"x-ratelimit-remaining", str(decision.remaining).encode("ascii"))
                    )
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)


def register_rate_limit_middleware(
    app: FastAPI,
    *,
    limiter: SlidingWindowRateLimiter | None = None,
) -> None:
    """Attach ``RateLimitMiddleware`` idempotently before middleware_stack freezes."""
    if (
        not getattr(app.state, "_rate_limit_middleware_added", False)
        and app.middleware_stack is None
    ):
        app.add_middleware(RateLimitMiddleware, limiter=limiter or default_rate_limiter)
        app.state._rate_limit_middleware_added = True


__all__ = [
    "EXCLUDED_PATHS",
    "RateLimitDecision",
    "RateLimitMiddleware",
    "SlidingWindowRateLimiter",
    "default_rate_limiter",
    "register_rate_limit_middleware",
]
