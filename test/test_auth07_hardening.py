import asyncio
import io
import json
from typing import Any, Dict, List, Optional

from fastapi.testclient import TestClient
import pytest
import redis.exceptions as redis_exc

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableException
from app.core.logging import setup_logging
import app.core.rate_limiter as rl_mod
from app.core.rate_limiter import (
    InMemorySlidingWindowStore,
    RateLimitRule,
    RedisRateLimitStore,
    build_rate_limit_store,
    default_rate_limiter,
    hash_rate_limit_identifier,
)
from app.core.security import validate_security_config
from app.main import create_app
from db_guard import TestDatabaseContext


class FakeAsyncRedisClient:
    """Async mock implementing Redis Lua ZSET sliding-window + SCAN/DEL + fault injection."""

    def __init__(self) -> None:
        self.zsets: Dict[str, List[tuple[str, int]]] = {}
        self.ttls_ms: Dict[str, int] = {}
        self.eval_calls: List[dict] = []
        self.scan_calls: List[str] = []
        self.flush_called: bool = False
        self.closed: bool = False
        self.next_error: Optional[BaseException] = None
        self.fail_times: int = 0
        self.fail_exc_factory = None
        self.clock_offset_ms: int = 0

    def inject_error(self, exc_factory, times: int = 1) -> None:
        self.fail_exc_factory = exc_factory
        self.fail_times = times

    async def _maybe_raise(self) -> None:
        if self.fail_times > 0 and self.fail_exc_factory is not None:
            self.fail_times -= 1
            raise self.fail_exc_factory()

    async def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> List[int]:
        await self._maybe_raise()
        assert numkeys == 1
        assert "ZREMRANGEBYSCORE" in script and "ZCARD" in script and "ZADD" in script
        key = str(keys_and_args[0])
        now_ms = int(keys_and_args[1]) + self.clock_offset_ms
        window_ms = int(keys_and_args[2])
        max_requests = int(keys_and_args[3])
        consume = int(keys_and_args[4])
        member = str(keys_and_args[5])
        ttl_ms = int(keys_and_args[6])

        self.eval_calls.append(
            {
                "key": key,
                "now_ms": now_ms,
                "window_ms": window_ms,
                "max_requests": max_requests,
                "consume": consume,
                "ttl_ms": ttl_ms,
            }
        )

        cutoff = now_ms - window_ms
        entries = [(m, score) for (m, score) in self.zsets.get(key, []) if score > cutoff]

        if len(entries) >= max_requests:
            self.zsets[key] = entries
            oldest = entries[0][1]
            retry_ms = max(1, (oldest + window_ms) - now_ms)
            self.ttls_ms[key] = ttl_ms
            return [0, len(entries), retry_ms, retry_ms]

        if consume == 1:
            entries.append((member, now_ms))
            self.ttls_ms[key] = ttl_ms

        self.zsets[key] = entries
        if entries:
            reset_ms = max(1, (entries[0][1] + window_ms) - now_ms)
        else:
            reset_ms = window_ms
        return [1, len(entries), reset_ms, 0]

    async def delete(self, *keys: str) -> int:
        await self._maybe_raise()
        removed = 0
        for key in keys:
            if key in self.zsets:
                del self.zsets[key]
                removed += 1
            self.ttls_ms.pop(key, None)
        return removed

    async def scan(self, cursor: int = 0, match: Optional[str] = None, count: int = 200):
        await self._maybe_raise()
        self.scan_calls.append(match or "")
        prefix = (match or "").rstrip("*")
        matched = [k for k in sorted(self.zsets.keys()) if k.startswith(prefix)]
        return 0, matched

    async def flushdb(self) -> None:
        self.flush_called = True
        raise AssertionError("FLUSHDB must never be called by RedisRateLimitStore.reset()")

    async def aclose(self) -> None:
        self.closed = True


def _reset_limiter_sync() -> None:
    asyncio.run(default_rate_limiter.reset())


@pytest.fixture(scope="module")
def isolated_auth07_p2_db(seeded_test_db: TestDatabaseContext) -> TestDatabaseContext:
    """Reuse centralized isolated & seeded test DB for AUTH07-02 multi-dimensional login rate limiter."""
    return seeded_test_db


def test_redis_store_lua_contract_empty_url_selection_and_prefix_scan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify store factory (empty REDIS_URL -> InMemory, configured -> Redis) and Lua ZSET contract."""
    monkeypatch.setattr(settings, "REDIS_URL", None)
    assert isinstance(build_rate_limit_store(), InMemorySlidingWindowStore)
    monkeypatch.setattr(settings, "REDIS_URL", "   ")
    assert isinstance(build_rate_limit_store(), InMemorySlidingWindowStore)

    monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:6379/0")
    selected = build_rate_limit_store()
    assert isinstance(selected, RedisRateLimitStore)
    asyncio.run(selected.aclose())

    fake_client = FakeAsyncRedisClient()
    store = RedisRateLimitStore(
        redis_url="redis://:SecretRedisPw!@localhost:6379/0",
        key_prefix="test_rl:",
        client_factory=lambda _url: fake_client,
    )
    rule = RateLimitRule(max_requests=2, window_seconds=60)

    async def _run_contract() -> None:
        try:
            p0 = await store.peek("auth_login:user1", rule)
            assert p0.allowed is True and p0.remaining == 2
            assert fake_client.eval_calls[-1]["consume"] == 0

            d1 = await store.hit("auth_login:user1", rule)
            assert d1.allowed is True and d1.remaining == 1 and d1.limit == 2

            d2 = await store.hit("auth_login:user1", rule)
            assert d2.allowed is True and d2.remaining == 0

            d3 = await store.hit("auth_login:user1", rule)
            assert d3.allowed is False and d3.remaining == 0 and d3.retry_after_seconds >= 1

            p1 = await store.peek("auth_login:user1", rule)
            assert p1.allowed is False and p1.retry_after_seconds >= 1

            await store.clear("auth_login:user1")
            p2 = await store.peek("auth_login:user1", rule)
            assert p2.allowed is True and p2.remaining == 2

            await store.hit("auth_login:user2", rule)
            assert "test_rl:auth_login:user2" in fake_client.zsets
            await store.reset()
            assert fake_client.flush_called is False
            assert fake_client.scan_calls == ["test_rl:*"]
            assert fake_client.zsets == {}
        finally:
            await store.aclose()

    asyncio.run(_run_contract())


def test_redis_disconnect_timeout_lua_error_reconnect_and_fail_open_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Strict fail-closed HTTP 503 on Redis faults (never 429, no memory fallback), reconnect recovery, and safe logging."""
    fake_client = FakeAsyncRedisClient()
    created_clients: List[FakeAsyncRedisClient] = []

    def _client_factory(_url: str) -> FakeAsyncRedisClient:
        created_clients.append(fake_client)
        return fake_client

    secret_redis_url = "redis://default:SuperSecretRedisPass!2026@redis.internal:6379/0"
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "REDIS_URL", secret_redis_url)
    monkeypatch.setattr(settings, "RATE_LIMIT_FAIL_OPEN", False)

    redis_store = RedisRateLimitStore(
        redis_url=secret_redis_url,
        key_prefix="auth07_rl:",
        client_factory=_client_factory,
    )
    default_rate_limiter.configure_store(redis_store)

    log_stream = io.StringIO()
    try:
        app = create_app()
        # Keep app lifespan from overwriting injected mock factory while keeping real middleware/routes
        monkeypatch.setattr(default_rate_limiter, "configure_from_settings", lambda: None)

        with TestClient(app) as client:
            setup_logging(log_level="INFO", stream=log_stream)

            # 1. Disconnect -> 503 SERVICE_UNAVAILABLE (not 429!)
            fake_client.inject_error(
                lambda: redis_exc.ConnectionError("Connection refused at redis.internal:6379"),
                times=1,
            )
            r_disc = client.get("/api/v1/health")
            assert r_disc.status_code == 503
            assert r_disc.json()["code"] == "SERVICE_UNAVAILABLE"

            # 2. Timeout -> 503 SERVICE_UNAVAILABLE
            fake_client.inject_error(lambda: redis_exc.TimeoutError("Read timed out"), times=1)
            r_to = client.post(
                "/api/v1/auth/login",
                json={"identifier": "anyone@ums.ac.id", "password": "SomePassword!1"},
            )
            assert r_to.status_code == 503
            assert r_to.json()["code"] == "SERVICE_UNAVAILABLE"

            # 3. Lua Script Execution Error -> 503 SERVICE_UNAVAILABLE
            fake_client.inject_error(
                lambda: redis_exc.ResponseError("ERR Error compiling script (new function)"),
                times=1,
            )
            r_lua = client.get("/api/v1/health")
            assert r_lua.status_code == 503
            assert r_lua.json()["code"] == "SERVICE_UNAVAILABLE"

            # 4. Reconnect: Redis recovers -> client reconnects cleanly & serves normal responses + rate headers
            r_rec = client.get("/api/v1/health")
            assert r_rec.status_code == 200
            assert "X-RateLimit-Limit" in r_rec.headers
            assert len(created_clients) >= 3

            # 5. Explicit fail-open ONLY in non-production
            monkeypatch.setattr(settings, "RATE_LIMIT_FAIL_OPEN", True)
            fake_client.inject_error(lambda: redis_exc.ConnectionError("Transient out"), times=1)
            r_open = client.get("/api/v1/health")
            assert r_open.status_code == 200

            # 6. Production ignores fail-open & always enforces strict 503 fail-closed
            monkeypatch.setattr(settings, "APP_ENV", "production")
            fake_client.inject_error(lambda: redis_exc.ConnectionError("Prod Redis down"), times=1)
            r_prod_503 = client.get("/api/v1/health")
            assert r_prod_503.status_code == 503
            assert r_prod_503.json()["code"] == "SERVICE_UNAVAILABLE"
    finally:
        setup_logging()
        monkeypatch.undo()
        default_rate_limiter.configure_store(build_rate_limit_store())
        asyncio.run(redis_store.aclose())

    logs_text = log_stream.getvalue()
    assert "SuperSecretRedisPass!2026" not in logs_text
    assert "ServiceUnavailableException" in logs_text or "RATE_LIMIT_REDIS_ERROR" in logs_text


def test_login_rate_limit_multi_dimensional_shared_nat_and_distributed_protection(
    isolated_auth07_p2_db: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify (ip, id_hash) campus NAT isolation, (ip) spray limit, distributed (id_hash) limit, and success clear."""
    mem_store = InMemorySlidingWindowStore()
    default_rate_limiter.configure_store(mem_store)
    monkeypatch.setattr(settings, "REDIS_URL", None)
    monkeypatch.setattr(settings, "RATE_LIMIT", "200/minute")
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN", "5/minute")
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_IP", "30/minute")
    monkeypatch.setattr(settings, "LOGIN_ATTEMPT_LIMIT", 5)
    monkeypatch.setattr(settings, "LOGIN_LOCKOUT_TIME", 15)

    try:
        app = create_app()
        with TestClient(app) as client:
            # 1. Shared campus NAT: exhaust 5 failed logins on victim@ums.ac.id from 127.0.0.1
            for _ in range(5):
                r_fail = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "victim@ums.ac.id", "password": "WrongPassword!1"},
                )
                assert r_fail.status_code == 401

            r_blocked = client.post(
                "/api/v1/auth/login",
                json={"identifier": "victim@ums.ac.id", "password": "WrongPassword!1"},
            )
            assert r_blocked.status_code == 429
            assert r_blocked.json()["code"] == "RATE_LIMIT_EXCEEDED"
            assert r_blocked.json()["details"]["scope"] == "auth_login"

            # Verify no raw email leaked into bucket keys
            bucket_keys = list(mem_store._buckets.keys())
            assert all("victim@ums.ac.id" not in k for k in bucket_keys)
            assert any(hash_rate_limit_identifier("victim@ums.ac.id") in k for k in bucket_keys)

            # Another legitimate student/coordinator behind SAME IP still logs in cleanly!
            for _ in range(2):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        json={"identifier": settings.SEED_COORDINATOR_EMAIL, "password": "WrongPassword!2"},
                    ).status_code
                    == 401
                )
            r_ok = client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": f"  {settings.SEED_COORDINATOR_EMAIL.upper()}  ",
                    "password": settings.SEED_COORDINATOR_PASSWORD,
                },
            )
            assert r_ok.status_code == 200

            # Successful login cleared prior failures for coordinator so 5 more failures would be needed later
            r_again = client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_COORDINATOR_EMAIL,
                    "password": settings.SEED_COORDINATOR_PASSWORD,
                },
            )
            assert r_again.status_code == 200

            # 2. (ip) IP spray ceiling across distinct accounts
            _reset_limiter_sync()
            monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_IP", "6/minute")
            for idx in range(6):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        json={"identifier": f"spray{idx}@ums.ac.id", "password": "WrongPassword!3"},
                    ).status_code
                    == 401
                )
            r_ip_block = client.post(
                "/api/v1/auth/login",
                json={"identifier": "spray99@ums.ac.id", "password": "WrongPassword!3"},
            )
            assert r_ip_block.status_code == 429
            assert r_ip_block.json()["details"]["scope"] == "auth_login_ip"

            # 3. Distributed brute-force across distinct IPs against single account (registered & unknown uniform!)
            _reset_limiter_sync()
            monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_IP", "30/minute")
            monkeypatch.setattr(settings, "TRUSTED_PROXY_HEADERS", True)
            for target in (settings.SEED_MEMBER_EMAIL, "unknown.dist@ums.ac.id"):
                _reset_limiter_sync()
                for ip_idx in range(5):
                    r_d = client.post(
                        "/api/v1/auth/login",
                        headers={"X-Forwarded-For": f"198.51.100.{ip_idx + 1}"},
                        json={"identifier": target, "password": "WrongPassword!4"},
                    )
                    assert r_d.status_code == 401

                r_d_block = client.post(
                    "/api/v1/auth/login",
                    headers={"X-Forwarded-For": "198.51.100.99"},
                    json={"identifier": target, "password": "WrongPassword!4"},
                )
                assert r_d_block.status_code == 429
                assert r_d_block.json()["details"]["scope"] == "auth_login_account"
                retry_sec = int(r_d_block.headers["Retry-After"])
                assert 1 <= retry_sec <= (settings.LOGIN_LOCKOUT_TIME * 60)
    finally:
        monkeypatch.undo()
        default_rate_limiter.configure_store(build_rate_limit_store())


def test_redis_store_live_instance_lua_zset_and_unreachable_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify real Lua sliding-window on live 127.0.0.1:6379/1, prefix SCAN isolation, 503 on bad port, and reconnect."""
    import redis.asyncio as aioredis

    live_url = "redis://127.0.0.1:6379/1"
    prefix = "dpm_ums_live_test_rl:"
    sentinel_key = "sentinel:keep_outside_prefix"

    async def _probe_and_verify() -> None:
        raw_client = aioredis.from_url(live_url, socket_connect_timeout=1.0, encoding="utf-8", decode_responses=True)
        assert await raw_client.ping() is True
        await raw_client.set(sentinel_key, "preserved", ex=60)

        live_store = RedisRateLimitStore(redis_url=live_url, key_prefix=prefix, timeout_seconds=1.5)
        rule = RateLimitRule(max_requests=2, window_seconds=30)
        try:
            await live_store.reset()
            assert (await live_store.peek("live:case", rule)).remaining == 2
            d1 = await live_store.hit("live:case", rule)
            assert d1.allowed is True and d1.remaining == 1
            d2 = await live_store.hit("live:case", rule)
            assert d2.allowed is True and d2.remaining == 0
            d3 = await live_store.hit("live:case", rule)
            assert d3.allowed is False and d3.retry_after_seconds >= 1

            await live_store.clear("live:case")
            assert (await live_store.peek("live:case", rule)).remaining == 2

            await live_store.hit("live:other", rule)
            await live_store.reset()
            assert await raw_client.get(sentinel_key) == "preserved"
            assert await raw_client.keys(f"{prefix}*") == []
        finally:
            await raw_client.delete(sentinel_key)
            await live_store.aclose()
            await raw_client.aclose()

    asyncio.run(_probe_and_verify())

    # HTTP integration against live Redis vs unreachable TCP port (real socket failure -> 503, then reconnect)
    bad_store = RedisRateLimitStore(
        redis_url="redis://127.0.0.1:16379/1",
        key_prefix=prefix,
        timeout_seconds=0.4,
    )
    good_store = RedisRateLimitStore(
        redis_url=live_url,
        key_prefix=prefix,
        timeout_seconds=1.5,
    )
    try:
        monkeypatch.setattr(settings, "APP_ENV", "development")
        monkeypatch.setattr(settings, "RATE_LIMIT_FAIL_OPEN", False)
        monkeypatch.setattr(default_rate_limiter, "configure_from_settings", lambda: None)

        app = create_app()
        with TestClient(app) as client:
            default_rate_limiter.configure_store(bad_store)
            r_unreach = client.post(
                "/api/v1/auth/login",
                json={"identifier": "unreachable@ums.ac.id", "password": "SomePassword!1"},
            )
            assert r_unreach.status_code == 503
            assert r_unreach.json()["code"] == "SERVICE_UNAVAILABLE"

            default_rate_limiter.configure_store(good_store)
            asyncio.run(good_store.reset())
            r_ok = client.get("/api/v1/health")
            assert r_ok.status_code == 200
            assert "X-RateLimit-Limit" in r_ok.headers
    finally:
        asyncio.run(bad_store.aclose())
        asyncio.run(good_store.reset())
        asyncio.run(good_store.aclose())
        monkeypatch.undo()
        default_rate_limiter.configure_store(build_rate_limit_store())


def test_production_startup_security_validation_fail_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production startup rejects weak secrets, missing HMAC/CAPTCHA/Redis/DB settings, DEBUG=True, and insecure cookies/CORS."""
    baseline = {
        "APP_ENV": "production",
        "SECRET_KEY": "ProdSecureRandomSecretKeyAtLeast32CharsLong!",
        "ACCESS_CODE_HASH_SECRET": "ProdAccessCodeHmacSecretAtLeast32CharsLong!!",
        "IP_HASH_SECRET": "ProdClientIpHmacSecretAtLeast32CharsLong!!!!",
        "CAPTCHA_ENABLED": True,
        "CAPTCHA_SECRET_KEY": "0x4AAAAAAA_LiveProductionTurnstileSecretKey",
        "DATABASE_URL": "mysql+asyncmy://dpm_app:ProdDbPassword!@db.dpm.ums.ac.id:3306/db_pengaduan_aspirasi?charset=utf8mb4",
        "DEBUG": False,
        "COOKIE_SECURE": True,
        "COOKIE_DOMAIN": "dpm.ums.ac.id",
        "CORS_ORIGINS": ["https://dpm.ums.ac.id"],
        "RATE_LIMIT_ENABLED": True,
        "RATE_LIMIT_FAIL_OPEN": False,
        "REDIS_URL": "rediss://:SuperSecretRedisAuth!@redis.dpm.ums.ac.id:6380/0",
    }

    def _apply_baseline() -> None:
        for attr, val in baseline.items():
            monkeypatch.setattr(settings, attr, val)

    _apply_baseline()
    validate_security_config()

    bad_cases = [
        ("SECRET_KEY", "short-key"),
        ("SECRET_KEY", "super-secret-key-change-in-production"),
        ("SECRET_KEY", "<CHANGE_ME_MIN_32_RANDOM_CHARS_JWT>"),
        ("ACCESS_CODE_HASH_SECRET", None),
        ("ACCESS_CODE_HASH_SECRET", "short-hmac"),
        ("ACCESS_CODE_HASH_SECRET", "<CHANGE_ME_MIN_32_RANDOM_CHARS_ACCESS_HMAC>"),
        ("ACCESS_CODE_HASH_SECRET", baseline["SECRET_KEY"]),
        ("IP_HASH_SECRET", None),
        ("IP_HASH_SECRET", "changeme"),
        ("IP_HASH_SECRET", "<CHANGE_ME_MIN_32_RANDOM_CHARS_IP_HMAC>"),
        ("IP_HASH_SECRET", baseline["SECRET_KEY"]),
        ("CAPTCHA_ENABLED", False),
        ("CAPTCHA_SECRET_KEY", None),
        ("CAPTCHA_SECRET_KEY", ""),
        ("CAPTCHA_SECRET_KEY", "<CHANGE_ME_TURNSTILE_SECRET_KEY>"),
        ("CAPTCHA_SECRET_KEY", "1x0000000000000000000000000000000AA"),
        ("DATABASE_URL", "mysql+asyncmy://root@localhost:3306/db_pengaduan_aspirasi_test?charset=utf8mb4"),
        ("DATABASE_URL", "mysql+asyncmy://user:pass@<EXTERNAL_DB_HOST>:3306/db_prod?charset=utf8mb4"),
        ("DEBUG", True),
        ("COOKIE_SECURE", False),
        ("COOKIE_DOMAIN", "https://dpm.ums.ac.id"),
        ("COOKIE_DOMAIN", "*.dpm.ums.ac.id"),
        ("COOKIE_DOMAIN", "localhost"),
        ("COOKIE_DOMAIN", "127.0.0.1"),
        ("CORS_ORIGINS", []),
        ("CORS_ORIGINS", ["*"]),
        ("CORS_ORIGINS", ["http://dpm.ums.ac.id"]),
        ("CORS_ORIGINS", ["https://localhost:3000"]),
        ("RATE_LIMIT_ENABLED", False),
        ("RATE_LIMIT_FAIL_OPEN", True),
        ("REDIS_URL", None),
        ("REDIS_URL", "http://bad-scheme:6379"),
        ("REDIS_URL", "redis://:<CHANGE_ME_REDIS_PASSWORD>@<EXTERNAL_REDIS_HOST>:6379/0"),
    ]
    for field_name, bad_val in bad_cases:
        _apply_baseline()
        monkeypatch.setattr(settings, field_name, bad_val)
        with pytest.raises(RuntimeError) as exc_info:
            validate_security_config()
        msg = str(exc_info.value)
        assert "SuperSecretRedisAuth!" not in msg
        assert "ProdSecureRandomSecretKeyAtLeast32CharsLong!" not in msg
        assert "ProdAccessCodeHmacSecretAtLeast32CharsLong!!" not in msg
        assert "0x4AAAAAAA_LiveProductionTurnstileSecretKey" not in msg
        assert "ProdDbPassword!" not in msg

    # Development environment runs without raising even with dev defaults
    monkeypatch.undo()
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(settings, "CORS_ORIGINS", ["http://localhost:3000"])
    validate_security_config()
