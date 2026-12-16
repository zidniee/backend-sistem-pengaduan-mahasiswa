"""Stage D unit tests for staging security validation, ENV_FILE resolution, and Redis/DB health checks."""

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.core.config import ROOT_DIR, resolve_env_file_path, settings
import app.core.health as health_mod
from app.core.rate_limiter import (
    InMemorySlidingWindowStore,
    RedisRateLimitStore,
    build_rate_limit_store,
    default_rate_limiter,
)
from app.core.security import validate_security_config
from app.main import create_app


class _PingFakeRedis:
    def __init__(self, *, ping_ok: bool = True) -> None:
        self.ping_ok = ping_ok
        self.closed = False

    async def eval(self, *_args, **_kwargs):
        return [1, 1, 60000, 0]

    async def ping(self) -> bool:
        if not self.ping_ok:
            raise ConnectionError("Redis staging down")
        return True

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.unit
def test_resolve_env_file_path_supports_explicit_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENV_FILE", raising=False)
    assert resolve_env_file_path() == ROOT_DIR / ".env"

    monkeypatch.setenv("ENV_FILE", ".env.staging.local")
    assert resolve_env_file_path() == ROOT_DIR / ".env.staging.local"

    abs_sample = str(Path(ROOT_DIR) / "custom.env")
    monkeypatch.setenv("ENV_FILE", abs_sample)
    assert resolve_env_file_path() == Path(abs_sample)


@pytest.mark.unit
def test_staging_security_validation_enforces_secrets_redis_and_debug_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = {
        "APP_ENV": "staging",
        "SECRET_KEY": "StagingJwtSecretKeyAtLeast32CharsLong!!!!",
        "ACCESS_CODE_HASH_SECRET": "StagingAccessCodeHmacAtLeast32CharsLong!!",
        "IP_HASH_SECRET": "StagingClientIpHmacAtLeast32CharsLong!!!!",
        "CAPTCHA_ENABLED": True,
        "CAPTCHA_SECRET_KEY": "1x0000000000000000000000000000000AA",
        "DATABASE_URL": "mysql+asyncmy://dpm_staging:pass@127.0.0.1:3307/db_pengaduan_aspirasi_staging?charset=utf8mb4",
        "DEBUG": False,
        "COOKIE_SECURE": False,
        "CORS_ORIGINS": ["http://localhost:3001"],
        "RATE_LIMIT_ENABLED": True,
        "RATE_LIMIT_FAIL_OPEN": False,
        "REDIS_URL": "redis://:StagingRedisPass!@127.0.0.1:6380/0",
    }

    def _apply() -> None:
        for k, v in baseline.items():
            monkeypatch.setattr(settings, k, v)

    _apply()
    validate_security_config()

    for bad_key, bad_val in (
        ("SECRET_KEY", "short"),
        ("ACCESS_CODE_HASH_SECRET", None),
        ("IP_HASH_SECRET", baseline["SECRET_KEY"]),
        ("DEBUG", True),
        ("RATE_LIMIT_FAIL_OPEN", True),
        ("REDIS_URL", None),
        ("CORS_ORIGINS", ["*"]),
        ("DATABASE_URL", "mysql+asyncmy://root@localhost:3307/db_staging_test?charset=utf8mb4"),
    ):
        _apply()
        monkeypatch.setattr(settings, bad_key, bad_val)
        with pytest.raises(RuntimeError):
            validate_security_config()


@pytest.mark.unit
def test_health_endpoint_reports_redis_ping_and_fail_closed_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _ok_db() -> tuple[bool, dict]:
        return True, {"status": "up", "latency_ms": 1.2, "timezone": "+00:00"}

    monkeypatch.setattr(health_mod, "check_database_health", _ok_db)
    monkeypatch.setattr(settings, "APP_ENV", "staging")
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "SECRET_KEY", "StagingJwtSecretKeyAtLeast32CharsLong!!!!")
    monkeypatch.setattr(settings, "ACCESS_CODE_HASH_SECRET", "StagingAccessCodeHmacAtLeast32CharsLong!!")
    monkeypatch.setattr(settings, "IP_HASH_SECRET", "StagingClientIpHmacAtLeast32CharsLong!!!!")
    monkeypatch.setattr(settings, "CAPTCHA_ENABLED", True)
    monkeypatch.setattr(settings, "CAPTCHA_SECRET_KEY", "1x0000000000000000000000000000000AA")
    monkeypatch.setattr(settings, "DATABASE_URL", "mysql+asyncmy://dpm_staging:pass@127.0.0.1:3307/db_pengaduan_aspirasi_staging?charset=utf8mb4")
    monkeypatch.setattr(settings, "CORS_ORIGINS", ["http://localhost:3001"])
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:6380/0")
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_FAIL_OPEN", False)
    monkeypatch.setattr(default_rate_limiter, "configure_from_settings", lambda: None)

    app = create_app()
    fake_up = _PingFakeRedis(ping_ok=True)
    store_up = RedisRateLimitStore(
        redis_url="redis://127.0.0.1:6380/0",
        client_factory=lambda _u: fake_up,
    )
    default_rate_limiter.configure_store(store_up)
    try:
        with TestClient(app) as client:
            r_ok = client.get("/health")
            assert r_ok.status_code == 200
            body_ok = r_ok.json()
            assert body_ok["status"] == "healthy"
            assert body_ok["checks"]["database"]["status"] == "up"
            assert body_ok["checks"]["redis"]["status"] == "up"
            assert body_ok["checks"]["ml_model"]["status"] in {"ready", "degraded"}

            fake_up.ping_ok = False
            r_down = client.get("/health")
            assert r_down.status_code == 503
            body_down = r_down.json()
            assert body_down["status"] == "unhealthy"
            assert body_down["checks"]["redis"]["status"] == "down"
    finally:
        default_rate_limiter.configure_store(InMemorySlidingWindowStore())
        default_rate_limiter.configure_store(build_rate_limit_store())


@pytest.mark.unit
def test_maintenance_mode_blocks_operational_endpoints_and_keeps_health_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _ok_db() -> tuple[bool, dict]:
        return True, {"status": "up", "latency_ms": 1.0, "timezone": "+00:00"}

    monkeypatch.setattr(health_mod, "check_database_health", _ok_db)
    monkeypatch.setattr(default_rate_limiter, "configure_from_settings", lambda: None)
    monkeypatch.setattr(settings, "MAINTENANCE_MODE", True)
    monkeypatch.setattr(
        settings,
        "MAINTENANCE_MESSAGE",
        "Portal sedang pemeliharaan terjadwal hingga pukul 23.00 WIB.",
    )
    monkeypatch.setattr(settings, "MAINTENANCE_RETRY_AFTER_SECONDS", 180)

    app = create_app()
    fake_up = _PingFakeRedis(ping_ok=True)
    default_rate_limiter.configure_store(
        RedisRateLimitStore(
            redis_url="redis://127.0.0.1:6380/0",
            client_factory=lambda _u: fake_up,
        )
    )
    try:
        with TestClient(app) as client:
            for health_path in ("/health", "/api/v1/health"):
                r_health = client.get(health_path)
                assert r_health.status_code == 200
                body_h = r_health.json()
                assert body_h["status"] == "healthy"
                assert body_h["maintenance_mode"] is True

            for blocked_call in (
                lambda: client.get("/api/v1/meta/categories"),
                lambda: client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "ketua@dpm.ums.ac.id", "password": "Password123!"},
                ),
            ):
                resp = blocked_call()
                assert resp.status_code == 503
                assert resp.headers.get("Retry-After") == "180"
                assert resp.headers.get("Cache-Control") == "no-store"
                assert resp.headers.get("X-Content-Type-Options") == "nosniff"
                payload = resp.json()
                assert payload == {
                    "error": "Portal sedang pemeliharaan terjadwal hingga pukul 23.00 WIB.",
                    "code": "MAINTENANCE_MODE",
                    "details": None,
                }
    finally:
        default_rate_limiter.configure_store(InMemorySlidingWindowStore())
        default_rate_limiter.configure_store(build_rate_limit_store())


def test_prepare_async_mysql_engine_target_handles_tls_and_tidb_serverless() -> None:
    """Verify asyncmy SSL context building for TiDB Cloud, explicit DB_SSL_MODE, and query-param stripping."""
    import ssl
    from app.core.config import prepare_async_mysql_engine_target

    plain_url, plain_args = prepare_async_mysql_engine_target(
        "mysql+asyncmy://root:pw@localhost:3306/db_test?charset=utf8mb4"
    )
    assert plain_url == "mysql+asyncmy://root:pw@localhost:3306/db_test?charset=utf8mb4"
    assert plain_args == {}

    tidb_url, tidb_args = prepare_async_mysql_engine_target(
        "mysql+asyncmy://user:pw@gateway01.ap-southeast-1.prod.aws.tidbcloud.com:4000/dpm?charset=utf8mb4"
    )
    assert "tidbcloud.com:4000/dpm" in tidb_url
    assert isinstance(tidb_args.get("ssl"), ssl.SSLContext)
    assert tidb_args["ssl"].verify_mode == ssl.CERT_REQUIRED
    assert tidb_args["ssl"].check_hostname is True

    stripped_url, query_args = prepare_async_mysql_engine_target(
        "mysql+asyncmy://user:pw@db.example.com:3306/dpm?charset=utf8mb4&ssl=true"
    )
    assert "ssl=" not in stripped_url
    assert "charset=utf8mb4" in stripped_url
    assert isinstance(query_args.get("ssl"), ssl.SSLContext)

    req_url, req_args = prepare_async_mysql_engine_target(
        "mysql+asyncmy://user:pw@db.example.com:3306/dpm?charset=utf8mb4",
        ssl_mode="required",
    )
    assert req_url.endswith("/dpm?charset=utf8mb4")
    assert isinstance(req_args.get("ssl"), ssl.SSLContext)
    assert req_args["ssl"].verify_mode == ssl.CERT_NONE
    assert req_args["ssl"].check_hostname is False

    _, disabled_args = prepare_async_mysql_engine_target(
        "mysql+asyncmy://user:pw@gateway01.ap-southeast-1.prod.aws.tidbcloud.com:4000/dpm?charset=utf8mb4",
        ssl_mode="disabled",
    )
    assert disabled_args == {}

    pymysql_url, pymysql_args = prepare_async_mysql_engine_target(
        " mysql+pymysql://user:pw@gateway01.ap-southeast-1.prod.aws.tidbcloud.com:4000/dpm?ssl_ca=/etc/ssl/cert.pem "
    )
    assert pymysql_url == "mysql+asyncmy://user:pw@gateway01.ap-southeast-1.prod.aws.tidbcloud.com:4000/dpm?charset=utf8mb4"
    assert isinstance(pymysql_args.get("ssl"), ssl.SSLContext)

    _, missing_ca_args = prepare_async_mysql_engine_target(
        "mysql+asyncmy://user:pw@gateway01.ap-southeast-1.prod.aws.tidbcloud.com:4000/dpm?charset=utf8mb4",
        ssl_mode="verify_identity",
        ssl_ca="/host/path/does_not_exist.pem",
    )
    assert isinstance(missing_ca_args.get("ssl"), ssl.SSLContext)
