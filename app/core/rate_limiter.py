import asyncio
from collections import deque
from dataclasses import dataclass
import math
import re
import time
from typing import Any, Callable, Deque, Dict, Iterable, Optional, Protocol

from fastapi import Request, status
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.config import settings
from app.core.exceptions import RateLimitExceededException
from app.core.response import error_response

_RATE_SPEC_PATTERN = re.compile(
    r"^\s*(\d+)\s*/\s*(\d*)\s*(second|seconds|sec|s|minute|minutes|min|m|hour|hours|hr|h|day|days|d)\s*$",
    re.IGNORECASE,
)

_UNIT_TO_SECONDS: Dict[str, int] = {
    "s": 1,
    "sec": 1,
    "second": 1,
    "seconds": 1,
    "m": 60,
    "min": 60,
    "minute": 60,
    "minutes": 60,
    "h": 3600,
    "hr": 3600,
    "hour": 3600,
    "hours": 3600,
    "d": 86400,
    "day": 86400,
    "days": 86400,
}


@dataclass(frozen=True)
class RateLimitRule:
    """Parsed rate limit threshold: max_requests allowed within window_seconds."""

    max_requests: int
    window_seconds: int


@dataclass(frozen=True)
class RateLimitDecision:
    """Evaluation result from hitting a rate limiter bucket."""

    allowed: bool
    limit: int
    remaining: int
    reset_after_seconds: int
    retry_after_seconds: int


def parse_rate_limit(spec: str) -> RateLimitRule:
    """Parse specs like '60/minute', '5/15minute', or '10/second' into RateLimitRule."""
    match = _RATE_SPEC_PATTERN.match(spec or "")
    if not match:
        raise ValueError(f"Format rate limit tidak valid: {spec!r}")

    count = int(match.group(1))
    multiplier = int(match.group(2)) if match.group(2) else 1
    unit_seconds = _UNIT_TO_SECONDS[match.group(3).lower()]
    window_seconds = multiplier * unit_seconds

    if count <= 0 or window_seconds <= 0:
        raise ValueError(f"Nilai batas dan jendela waktu harus lebih dari 0: {spec!r}")

    return RateLimitRule(max_requests=count, window_seconds=window_seconds)


class RateLimitStore(Protocol):
    """Storage abstraction allowing future swap (e.g. Redis) without changing callers."""

    async def hit(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        """Record a hit for `key` under `rule` and return allow/block decision."""

    async def reset(self) -> None:
        """Clear all recorded rate limit buckets."""


class InMemorySlidingWindowStore:
    """Async-safe sliding window log store backed by monotonic timestamps."""

    def __init__(self, cleanup_interval_hits: int = 256) -> None:
        self._buckets: Dict[str, tuple[Deque[float], float]] = {}
        self._lock = asyncio.Lock()
        self._cleanup_interval_hits = max(1, cleanup_interval_hits)
        self._hit_counter = 0

    def _prune_stale_buckets(self, now: float) -> None:
        stale_keys = [
            bucket_key
            for bucket_key, (timestamps, expires_at) in self._buckets.items()
            if not timestamps or expires_at <= now
        ]
        for bucket_key in stale_keys:
            del self._buckets[bucket_key]

    async def hit(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        now = time.monotonic()
        cutoff = now - rule.window_seconds

        async with self._lock:
            self._hit_counter += 1
            if self._hit_counter % self._cleanup_interval_hits == 0:
                self._prune_stale_buckets(now)

            entry = self._buckets.get(key)
            timestamps = entry[0] if entry is not None else deque()

            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= rule.max_requests:
                oldest = timestamps[0]
                retry_after = max(1, math.ceil((oldest + rule.window_seconds) - now))
                self._buckets[key] = (timestamps, oldest + rule.window_seconds)
                return RateLimitDecision(
                    allowed=False,
                    limit=rule.max_requests,
                    remaining=0,
                    reset_after_seconds=retry_after,
                    retry_after_seconds=retry_after,
                )

            timestamps.append(now)
            self._buckets[key] = (timestamps, now + rule.window_seconds)
            remaining = max(0, rule.max_requests - len(timestamps))
            reset_after = max(1, math.ceil((timestamps[0] + rule.window_seconds) - now))
            return RateLimitDecision(
                allowed=True,
                limit=rule.max_requests,
                remaining=remaining,
                reset_after_seconds=reset_after,
                retry_after_seconds=0,
            )

    async def reset(self) -> None:
        async with self._lock:
            self._buckets.clear()
            self._hit_counter = 0


def extract_client_ip(request: Request) -> str:
    """Resolve client IP safely, honoring proxy headers only when explicitly trusted."""
    if settings.TRUSTED_PROXY_HEADERS:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            first_hop = forwarded_for.split(",")[0].strip()
            if first_hop:
                return first_hop
        real_ip = request.headers.get("x-real-ip")
        if real_ip and real_ip.strip():
            return real_ip.strip()

    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class RateLimiter:
    """Configurable rate limiter coordinator for global middleware and route dependencies."""

    def __init__(self, store: Optional[RateLimitStore] = None) -> None:
        self.store: RateLimitStore = store or InMemorySlidingWindowStore()

    async def check(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        return await self.store.hit(key, rule)

    async def reset(self) -> None:
        await self.store.reset()

    @staticmethod
    def build_headers(decision: RateLimitDecision) -> Dict[str, str]:
        headers = {
            "X-RateLimit-Limit": str(decision.limit),
            "X-RateLimit-Remaining": str(decision.remaining),
            "X-RateLimit-Reset": str(decision.reset_after_seconds),
        }
        if not decision.allowed:
            headers["Retry-After"] = str(decision.retry_after_seconds)
        return headers


default_rate_limiter = RateLimiter()


def rate_limit(
    rule_spec: str | Callable[[], str],
    scope: str,
    key_builder: Optional[Callable[[Request], str]] = None,
    limiter: Optional[RateLimiter] = None,
) -> Callable[[Request], Any]:
    """Build a FastAPI dependency enforcing per-route rate limits."""
    active_limiter = limiter or default_rate_limiter

    async def _dependency(request: Request) -> None:
        if not settings.RATE_LIMIT_ENABLED:
            return
        spec = rule_spec() if callable(rule_spec) else rule_spec
        rule = parse_rate_limit(spec)
        identifier = key_builder(request) if key_builder else extract_client_ip(request)
        decision = await active_limiter.check(f"{scope}:{identifier}", rule)
        if not decision.allowed:
            raise RateLimitExceededException(
                message="Terlalu banyak permintaan. Silakan coba lagi beberapa saat.",
                details={
                    "scope": scope,
                    "limit": decision.limit,
                    "window_seconds": rule.window_seconds,
                    "retry_after_seconds": decision.retry_after_seconds,
                },
                headers=active_limiter.build_headers(decision),
            )

    return _dependency


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Global API rate-limiting middleware configured via settings."""

    def __init__(
        self,
        app: Any,
        limiter: Optional[RateLimiter] = None,
        rule_spec: Optional[str] = None,
        exempt_paths: Iterable[str] = ("/health", "/docs", "/redoc", "/openapi.json"),
    ) -> None:
        super().__init__(app)
        self.limiter = limiter or default_rate_limiter
        self.rule_spec = rule_spec
        self.exempt_paths = set(exempt_paths)

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        if not settings.RATE_LIMIT_ENABLED or request.method == "OPTIONS":
            return await call_next(request)

        if request.url.path in self.exempt_paths:
            return await call_next(request)

        rule = parse_rate_limit(self.rule_spec or settings.RATE_LIMIT)
        client_ip = extract_client_ip(request)
        decision = await self.limiter.check(f"global:{client_ip}", rule)
        headers = self.limiter.build_headers(decision)

        if not decision.allowed:
            return error_response(
                message="Terlalu banyak permintaan. Silakan coba lagi beberapa saat.",
                code="RATE_LIMIT_EXCEEDED",
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                details={
                    "limit": decision.limit,
                    "window_seconds": rule.window_seconds,
                    "retry_after_seconds": decision.retry_after_seconds,
                },
                headers=headers,
            )

        response = await call_next(request)
        for header_name, header_val in headers.items():
            response.headers[header_name] = header_val
        return response
