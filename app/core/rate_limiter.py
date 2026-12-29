import asyncio
from collections import deque
from contextlib import suppress
from dataclasses import dataclass
import hashlib
import hmac
import json
import math
import re
import time
from typing import Any, Callable, Deque, Dict, Iterable, Optional, Protocol, Tuple
from urllib.parse import urlparse
import uuid
import weakref

from fastapi import Request, status
import redis.asyncio as redis_asyncio
import redis.exceptions as redis_exc
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings
from app.core.exceptions import RateLimitExceededException, ServiceUnavailableException
from app.core.logging import get_logger
from app.core.response import error_response

logger = get_logger(__name__)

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

# Atomic Redis ZSET sliding window:
# KEYS[1] = bucket key
# ARGV = [now_ms, window_ms, max_requests, consume (1/0), member, ttl_ms]
# Returns {allowed (1/0), current_count, reset_after_ms, retry_after_ms}
_LUA_SLIDING_WINDOW = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local max_requests = tonumber(ARGV[3])
local consume = tonumber(ARGV[4])
local member = ARGV[5]
local ttl_ms = tonumber(ARGV[6])
local cutoff = now_ms - window_ms

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)

if count >= max_requests then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = window_ms
    if oldest and #oldest >= 2 then
        retry_ms = math.max(1, (tonumber(oldest[2]) + window_ms) - now_ms)
    end
    redis.call('PEXPIRE', key, ttl_ms)
    return {0, count, retry_ms, retry_ms}
end

if consume == 1 then
    redis.call('ZADD', key, now_ms, member)
    count = count + 1
    redis.call('PEXPIRE', key, ttl_ms)
end

local reset_ms = window_ms
local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
if oldest and #oldest >= 2 then
    reset_ms = math.max(1, (tonumber(oldest[2]) + window_ms) - now_ms)
end
return {1, count, reset_ms, 0}
"""


@dataclass(frozen=True)
class RateLimitRule:
    """Parsed rate limit threshold: max_requests allowed within window_seconds."""

    max_requests: int
    window_seconds: int


@dataclass(frozen=True)
class RateLimitDecision:
    """Evaluation result from checking or hitting a rate limiter bucket."""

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
    """Storage abstraction supporting in-memory single-process or Redis distributed rate limits."""

    async def hit(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        """Record a hit for `key` under `rule` and return allow/block decision."""

    async def peek(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        """Evaluate whether `key` currently exceeds `rule` without recording a hit."""

    async def clear(self, key: str) -> None:
        """Clear recorded events for one bucket key (e.g. after successful authentication)."""

    async def reset(self) -> None:
        """Clear all recorded rate limit buckets managed by this store."""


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

    def _active_timestamps(self, key: str, now: float, window_seconds: int) -> Deque[float]:
        cutoff = now - window_seconds
        entry = self._buckets.get(key)
        timestamps = entry[0] if entry is not None else deque()
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()
        return timestamps

    async def _evaluate(
        self,
        key: str,
        rule: RateLimitRule,
        *,
        consume: bool,
    ) -> RateLimitDecision:
        now = time.monotonic()

        async with self._lock:
            self._hit_counter += 1
            if self._hit_counter % self._cleanup_interval_hits == 0:
                self._prune_stale_buckets(now)

            timestamps = self._active_timestamps(key, now, rule.window_seconds)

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

            if consume:
                timestamps.append(now)
            if timestamps:
                self._buckets[key] = (timestamps, now + rule.window_seconds)
                reset_after = max(1, math.ceil((timestamps[0] + rule.window_seconds) - now))
            else:
                self._buckets.pop(key, None)
                reset_after = rule.window_seconds

            remaining = max(0, rule.max_requests - len(timestamps))
            return RateLimitDecision(
                allowed=True,
                limit=rule.max_requests,
                remaining=remaining,
                reset_after_seconds=reset_after,
                retry_after_seconds=0,
            )

    async def hit(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        return await self._evaluate(key, rule, consume=True)

    async def peek(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        return await self._evaluate(key, rule, consume=False)

    async def clear(self, key: str) -> None:
        async with self._lock:
            self._buckets.pop(key, None)

    async def reset(self) -> None:
        async with self._lock:
            self._buckets.clear()
            self._hit_counter = 0


def _safe_redis_target(redis_url: str) -> str:
    """Format Redis endpoint without username/password/query credentials for safe logging."""
    try:
        parsed = urlparse(redis_url)
        scheme = (parsed.scheme or "redis").lower()
        host = parsed.hostname or "unknown"
        port = parsed.port or (6380 if scheme == "rediss" else 6379)
        path = parsed.path or ""
        return f"{scheme}://{host}:{port}{path}"
    except Exception:
        return "redis://unparsed"


class RedisRateLimitStore:
    """Distributed sliding-window rate limit store using atomic Redis Lua ZSET scripts."""

    def __init__(
        self,
        redis_url: str,
        *,
        key_prefix: str = "dpm_ums:rl:",
        timeout_seconds: Optional[float] = None,
        client_factory: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self.redis_url = redis_url
        self.key_prefix = key_prefix or "dpm_ums:rl:"
        self.timeout_seconds = (
            float(timeout_seconds)
            if timeout_seconds is not None and timeout_seconds > 0
            else max(0.1, float(settings.RATE_LIMIT_REDIS_TIMEOUT_SECONDS))
        )
        self._client_factory = client_factory or self._default_client_factory
        self._safe_target = _safe_redis_target(redis_url)
        self._clients_by_loop: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Any]" = (
            weakref.WeakKeyDictionary()
        )

    def _default_client_factory(self, url: str) -> Any:
        return redis_asyncio.from_url(
            url,
            socket_connect_timeout=self.timeout_seconds,
            socket_timeout=self.timeout_seconds,
            encoding="utf-8",
            decode_responses=True,
        )

    def _full_key(self, key: str) -> str:
        return f"{self.key_prefix}{key}"

    @staticmethod
    def _is_fail_open_active() -> bool:
        """Fail-open is allowed ONLY when explicitly enabled outside production."""
        is_prod = (settings.APP_ENV or "").strip().lower() == "production"
        return bool(settings.RATE_LIMIT_FAIL_OPEN) and not is_prod

    def _get_client(self) -> Tuple[asyncio.AbstractEventLoop, Any]:
        loop = asyncio.get_running_loop()
        client = self._clients_by_loop.get(loop)
        if client is None:
            client = self._client_factory(self.redis_url)
            self._clients_by_loop[loop] = client
        return loop, client

    async def _drop_loop_client(self, loop: Optional[asyncio.AbstractEventLoop] = None) -> None:
        target_loop = loop or asyncio.get_running_loop()
        client = self._clients_by_loop.pop(target_loop, None)
        if client is not None and hasattr(client, "aclose"):
            with suppress(Exception):
                await client.aclose()

    async def _handle_redis_error(
        self,
        op_name: str,
        exc: BaseException,
        rule: RateLimitRule,
        loop: Optional[asyncio.AbstractEventLoop],
    ) -> RateLimitDecision:
        await self._drop_loop_client(loop)
        logger.error(
            "RATE_LIMIT_REDIS_ERROR op=%s target=%s exc_type=%s",
            op_name,
            self._safe_target,
            type(exc).__name__,
        )
        if self._is_fail_open_active():
            logger.warning(
                "RATE_LIMIT_FAIL_OPEN_ACTIVE op=%s target=%s",
                op_name,
                self._safe_target,
            )
            return RateLimitDecision(
                allowed=True,
                limit=rule.max_requests,
                remaining=rule.max_requests,
                reset_after_seconds=rule.window_seconds,
                retry_after_seconds=0,
            )
        raise ServiceUnavailableException(
            message="Layanan pembatasan permintaan sementara tidak tersedia.",
            code="SERVICE_UNAVAILABLE",
        )

    async def _eval_window(
        self,
        key: str,
        rule: RateLimitRule,
        *,
        consume: int,
    ) -> RateLimitDecision:
        op_name = "hit" if consume == 1 else "peek"
        loop: Optional[asyncio.AbstractEventLoop] = None
        try:
            loop, client = self._get_client()
            now_ms = int(time.time() * 1000)
            window_ms = rule.window_seconds * 1000
            ttl_ms = (rule.window_seconds + 5) * 1000
            member = f"{now_ms}:{uuid.uuid4().hex}"
            raw = await asyncio.wait_for(
                client.eval(
                    _LUA_SLIDING_WINDOW,
                    1,
                    self._full_key(key),
                    now_ms,
                    window_ms,
                    rule.max_requests,
                    consume,
                    member,
                    ttl_ms,
                ),
                timeout=self.timeout_seconds,
            )
            if not isinstance(raw, (list, tuple)) or len(raw) < 4:
                raise redis_exc.ResponseError("Unexpected Lua sliding window result")

            allowed = int(raw[0]) == 1
            count = int(raw[1])
            reset_ms = max(1, int(raw[2]))
            retry_ms = max(0, int(raw[3]))
            remaining = max(0, rule.max_requests - count)
            reset_after = max(1, math.ceil(reset_ms / 1000))
            retry_after = max(1, math.ceil(retry_ms / 1000)) if not allowed else 0
            return RateLimitDecision(
                allowed=allowed,
                limit=rule.max_requests,
                remaining=remaining,
                reset_after_seconds=reset_after,
                retry_after_seconds=retry_after,
            )
        except (
            redis_exc.RedisError,
            TimeoutError,
            ConnectionError,
            OSError,
            ValueError,
            TypeError,
        ) as exc:
            return await self._handle_redis_error(op_name, exc, rule, loop)

    async def hit(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        return await self._eval_window(key, rule, consume=1)

    async def peek(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        return await self._eval_window(key, rule, consume=0)

    async def clear(self, key: str) -> None:
        loop: Optional[asyncio.AbstractEventLoop] = None
        try:
            loop, client = self._get_client()
            await asyncio.wait_for(
                client.delete(self._full_key(key)),
                timeout=self.timeout_seconds,
            )
        except (
            redis_exc.RedisError,
            TimeoutError,
            ConnectionError,
            OSError,
        ) as exc:
            await self._drop_loop_client(loop)
            logger.error(
                "RATE_LIMIT_REDIS_ERROR op=clear target=%s exc_type=%s",
                self._safe_target,
                type(exc).__name__,
            )

    async def reset(self) -> None:
        loop: Optional[asyncio.AbstractEventLoop] = None
        try:
            loop, client = self._get_client()
            cursor: int | str = 0
            pattern = f"{self.key_prefix}*"
            while True:
                cursor, batch = await asyncio.wait_for(
                    client.scan(cursor=cursor, match=pattern, count=200),
                    timeout=self.timeout_seconds,
                )
                if batch:
                    await asyncio.wait_for(
                        client.delete(*batch),
                        timeout=self.timeout_seconds,
                    )
                if int(cursor) == 0:
                    break
        except (
            redis_exc.RedisError,
            TimeoutError,
            ConnectionError,
            OSError,
        ) as exc:
            logger.error(
                "RATE_LIMIT_REDIS_ERROR op=reset target=%s exc_type=%s",
                self._safe_target,
                type(exc).__name__,
            )
        finally:
            if loop is not None:
                await self._drop_loop_client(loop)

    async def aclose(self) -> None:
        clients = list(self._clients_by_loop.values())
        self._clients_by_loop.clear()
        for client in clients:
            if hasattr(client, "aclose"):
                with suppress(Exception):
                    await client.aclose()

    async def ping(self) -> Tuple[bool, Dict[str, Any]]:
        """Verify live Redis connectivity for readiness checks without exposing credentials."""
        loop: Optional[asyncio.AbstractEventLoop] = None
        started = time.perf_counter()
        try:
            loop, client = self._get_client()
            if not hasattr(client, "ping"):
                return True, {"status": "up", "backend": "redis"}
            ok = await asyncio.wait_for(client.ping(), timeout=self.timeout_seconds)
            if not ok:
                raise redis_exc.ConnectionError("Unexpected PING response")
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            return True, {
                "status": "up",
                "backend": "redis",
                "latency_ms": latency_ms,
            }
        except (
            redis_exc.RedisError,
            TimeoutError,
            ConnectionError,
            OSError,
            ValueError,
            TypeError,
        ) as exc:
            await self._drop_loop_client(loop)
            logger.warning(
                "REDIS_HEALTH_PING_FAILED target=%s exc_type=%s",
                self._safe_target,
                type(exc).__name__,
            )
            return False, {
                "status": "down",
                "backend": "redis",
                "error": "Koneksi Redis gagal atau tidak merespons.",
            }


def build_rate_limit_store() -> RateLimitStore:
    """Select RedisRateLimitStore when REDIS_URL is configured; InMemorySlidingWindowStore otherwise."""
    redis_url = (settings.REDIS_URL or "").strip()
    if redis_url:
        return RedisRateLimitStore(
            redis_url=redis_url,
            key_prefix=settings.RATE_LIMIT_KEY_PREFIX,
            timeout_seconds=settings.RATE_LIMIT_REDIS_TIMEOUT_SECONDS,
        )
    return InMemorySlidingWindowStore()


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


def hash_rate_limit_identifier(raw_identifier: str) -> str:
    """Compute keyed HMAC-SHA256 digest of a normalized login identifier without storing PII."""
    normalized = (raw_identifier or "").strip().lower()
    secret = (settings.SECRET_KEY or "dev-fallback-key").encode("utf-8")
    return hmac.new(secret, normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def _extract_login_identifier_from_body(raw_body: bytes) -> str:
    if not raw_body:
        return "_empty"
    try:
        parsed = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return "_malformed"
    if isinstance(parsed, dict):
        ident = parsed.get("identifier")
        if isinstance(ident, str) and ident.strip():
            return ident.strip().lower()
    return "_missing"


class RateLimiter:
    """Configurable rate limiter coordinator for global middleware and route dependencies."""

    def __init__(self, store: Optional[RateLimitStore] = None) -> None:
        self.store: RateLimitStore = store or build_rate_limit_store()

    def configure_store(self, store: RateLimitStore) -> None:
        self.store = store

    def configure_from_settings(self) -> None:
        """Align active rate limit store with current settings.REDIS_URL cleanly."""
        redis_url = (settings.REDIS_URL or "").strip()
        if redis_url:
            if (
                isinstance(self.store, RedisRateLimitStore)
                and self.store.redis_url == redis_url
                and self.store.key_prefix == settings.RATE_LIMIT_KEY_PREFIX
            ):
                return
            self.store = build_rate_limit_store()
        elif not isinstance(self.store, InMemorySlidingWindowStore):
            self.store = InMemorySlidingWindowStore()

    async def check(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        return await self.store.hit(key, rule)

    async def peek(self, key: str, rule: RateLimitRule) -> RateLimitDecision:
        return await self.store.peek(key, rule)

    async def clear(self, key: str) -> None:
        await self.store.clear(key)

    async def reset(self) -> None:
        await self.store.reset()

    async def aclose(self) -> None:
        if hasattr(self.store, "aclose"):
            await self.store.aclose()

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


def _raise_if_blocked(
    limiter: RateLimiter,
    scope: str,
    rule: RateLimitRule,
    decision: RateLimitDecision,
) -> None:
    if decision.allowed:
        return
    raise RateLimitExceededException(
        message="Terlalu banyak permintaan. Silakan coba lagi beberapa saat.",
        details={
            "scope": scope,
            "limit": decision.limit,
            "window_seconds": rule.window_seconds,
            "retry_after_seconds": decision.retry_after_seconds,
        },
        headers=limiter.build_headers(decision),
    )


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
        _raise_if_blocked(active_limiter, scope, rule, decision)

    return _dependency


def login_rate_limit(
    limiter: Optional[RateLimiter] = None,
) -> Callable[[Request], Any]:
    """Enforce multi-dimensional login rate limiting across (ip, id_hash), (ip), and (id_hash)."""
    active_limiter = limiter or default_rate_limiter

    async def _login_rate_limit_dependency(request: Request) -> None:
        if not settings.RATE_LIMIT_ENABLED:
            return

        client_ip = extract_client_ip(request)
        raw_body = await request.body()
        normalized_identifier = _extract_login_identifier_from_body(raw_body)
        id_hash = hash_rate_limit_identifier(normalized_identifier)

        ip_id_key = f"auth_login:{client_ip}:{id_hash}"
        ip_key = f"auth_login_ip:{client_ip}"
        acct_key = f"auth_login_account:{id_hash}"

        acct_rule = RateLimitRule(
            max_requests=max(1, int(settings.LOGIN_ATTEMPT_LIMIT)),
            window_seconds=max(1, int(settings.LOGIN_LOCKOUT_TIME)) * 60,
        )
        request.state._login_rl_context = (active_limiter, ip_id_key, acct_key, acct_rule)

        # 1. Targeted host+account throttle protects shared campus NAT peers from blocking each other
        ip_id_rule = parse_rate_limit(settings.RATE_LIMIT_LOGIN)
        _raise_if_blocked(
            active_limiter,
            "auth_login",
            ip_id_rule,
            await active_limiter.check(ip_id_key, ip_id_rule),
        )

        # 2. Shared NAT ceiling stops single-host spray across many accounts
        ip_rule = parse_rate_limit(settings.RATE_LIMIT_LOGIN_IP)
        _raise_if_blocked(
            active_limiter,
            "auth_login_ip",
            ip_rule,
            await active_limiter.check(ip_key, ip_rule),
        )

        # 3. Distributed multi-IP cooldown per identifier (non-consuming check; recorded on auth failure)
        _raise_if_blocked(
            active_limiter,
            "auth_login_account",
            acct_rule,
            await active_limiter.peek(acct_key, acct_rule),
        )

    return _login_rate_limit_dependency


async def record_login_failure(request: Request) -> None:
    """Increment per-identifier distributed failure counter after unsuccessful login."""
    ctx = getattr(request.state, "_login_rl_context", None)
    if not ctx:
        return
    active_limiter, _ip_id_key, acct_key, acct_rule = ctx
    await active_limiter.check(acct_key, acct_rule)


async def clear_login_rate_limits(request: Request) -> None:
    """Clear per-identifier rate limit buckets upon successful authentication."""
    ctx = getattr(request.state, "_login_rl_context", None)
    if not ctx:
        return
    active_limiter, ip_id_key, acct_key, _acct_rule = ctx
    await active_limiter.clear(ip_id_key)
    await active_limiter.clear(acct_key)


class RateLimitMiddleware:
    """Global API rate-limiting pure ASGI middleware configured via settings."""

    def __init__(
        self,
        app: ASGIApp,
        limiter: Optional[RateLimiter] = None,
        rule_spec: Optional[str] = None,
        exempt_paths: Iterable[str] = ("/health", "/docs", "/redoc", "/openapi.json"),
    ) -> None:
        self.app = app
        self.limiter = limiter or default_rate_limiter
        self.rule_spec = rule_spec
        self.exempt_paths = set(exempt_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not settings.RATE_LIMIT_ENABLED:
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET")
        path = scope.get("path", "")
        if method == "OPTIONS" or path in self.exempt_paths:
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        rule = parse_rate_limit(self.rule_spec or settings.RATE_LIMIT)
        client_ip = extract_client_ip(request)
        try:
            decision = await self.limiter.check(f"global:{client_ip}", rule)
        except ServiceUnavailableException as exc:
            resp = error_response(
                message=exc.message,
                code=exc.code,
                status_code=exc.status_code,
                details=exc.details,
                headers=exc.headers,
            )
            await resp(scope, receive, send)
            return

        headers = self.limiter.build_headers(decision)

        if not decision.allowed:
            resp = error_response(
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
            await resp(scope, receive, send)
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                resp_headers = MutableHeaders(scope=message)
                for header_name, header_val in headers.items():
                    resp_headers[header_name] = header_val
            await send(message)

        await self.app(scope, receive, send_wrapper)
