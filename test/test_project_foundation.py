import asyncio
from datetime import timedelta
import io
import json
import logging

from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field
import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.config import settings
from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    UnauthorizedException,
)
import app.core.health as health_module
from app.core.logging import get_logger, request_id_ctx, setup_logging
from app.core.rate_limiter import (
    RateLimiter,
    default_rate_limiter,
    parse_rate_limit,
    rate_limit,
)
from app.core.security import (
    constant_time_compare,
    create_access_token,
    decode_access_token,
    hash_password,
    validate_security_config,
    verify_and_update_password,
    verify_password,
)
from app.main import create_app


class _SamplePayload(BaseModel):
    title: str = Field(..., min_length=8)
    count: int = Field(..., ge=1)


def _reset_limiter_sync(limiter: RateLimiter = default_rate_limiter) -> None:
    asyncio.run(limiter.reset())


def test_app_startup_routers_middlewares_and_no_auth_routes() -> None:
    """Verify app boots cleanly, mounts health routes & middlewares, and keeps auth out of scope."""
    _reset_limiter_sync()
    application = create_app()

    registered_paths = set(application.openapi()["paths"].keys())
    assert "/health" in registered_paths
    assert "/api/v1/health" in registered_paths
    assert "/api/v1/auth/login" in registered_paths
    assert "/api/v1/auth/logout" in registered_paths
    assert "/api/v1/auth/me" in registered_paths

    with TestClient(application) as client:
        preflight = client.options(
            "/api/v1/health",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == "http://localhost:3000"
        assert preflight.headers.get("access-control-allow-credentials") == "true"
        res = client.get(
            "/api/v1/health",
            headers={
                "Origin": "http://localhost:3000",
                "X-Request-ID": "req-foundation-001",
            },
        )
        assert res.status_code == 200
        assert res.headers.get("X-Request-ID") == "req-foundation-001"
        assert res.headers.get("X-Content-Type-Options") == "nosniff"
        assert res.headers.get("X-Frame-Options") == "DENY"
        assert res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        assert res.headers.get("access-control-allow-origin") == "http://localhost:3000"
        assert res.headers.get("access-control-allow-credentials") == "true"
        assert "X-RateLimit-Limit" in res.headers
        assert "X-RateLimit-Remaining" in res.headers

        # Malformed request ID header must be replaced with safe generated UUID
        unsafe_res = client.get("/health", headers={"X-Request-ID": "bad\nid<script>"})
        assert unsafe_res.status_code == 200
        assert unsafe_res.headers.get("X-Request-ID") != "bad\nid<script>"
        assert len(unsafe_res.headers.get("X-Request-ID", "")) == 32


def test_health_check_live_db_and_failure_degradation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Health check must probe real MySQL and return 503 when DB connectivity fails."""
    _reset_limiter_sync()
    application = create_app()

    with TestClient(application) as client:
        live_res = client.get("/api/v1/health")
        assert live_res.status_code == 200
        body = live_res.json()
        assert body["status"] == "healthy"
        assert body["checks"]["database"]["status"] == "up"
        assert body["checks"]["database"]["timezone"] == "+00:00"
        assert isinstance(body["checks"]["database"]["latency_ms"], (int, float))

        async def _broken_db_ping() -> str:
            raise OperationalError("SELECT 1", {}, Exception("mysql://root:secret@localhost/db down"))

        monkeypatch.setattr(health_module, "_ping_database", _broken_db_ping)

        down_res = client.get("/api/v1/health")
        assert down_res.status_code == 503
        down_body = down_res.json()
        assert down_body["status"] == "unhealthy"
        assert down_body["checks"]["database"]["status"] == "down"
        assert "mysql://" not in json.dumps(down_body)
        assert "secret" not in json.dumps(down_body)


def test_structured_json_logging_and_sensitive_redaction() -> None:
    """Logging must output valid JSON with request_id and mask secrets/credentials."""
    stream = io.StringIO()
    setup_logging(log_level="INFO", stream=stream)
    test_logger = get_logger("test.foundation.logging")

    token = request_id_ctx.set("req-trace-999")
    try:
        test_logger.info(
            "Attempt with password=MySecretPassword! Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIn0.signature123 dsn=mysql+asyncmy://root:topsecret@localhost:3306/db %s",
            {"kata_sandi": "Rahasia123", "email": "alif@ums.ac.id"},
            extra={
                "method": "POST",
                "path": "/api/v1/sample",
                "status_code": 200,
                "latency_ms": 12.34,
                "client_ip": "127.0.0.1",
            },
        )
    finally:
        request_id_ctx.reset(token)
        # Restore default stdout logging for other tests
        setup_logging()

    raw_line = stream.getvalue().strip().splitlines()[-1]
    parsed = json.loads(raw_line)
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "test.foundation.logging"
    assert parsed["request_id"] == "req-trace-999"
    assert parsed["method"] == "POST"
    assert parsed["status_code"] == 200
    assert "MySecretPassword!" not in raw_line
    assert "Rahasia123" not in raw_line
    assert "topsecret" not in raw_line
    assert "signature123" not in raw_line
    assert "alif@ums.ac.id" in raw_line
    assert "[REDACTED]" in raw_line


def test_security_hashing_jwt_and_production_secret_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Argon2id password hashing, verification, JWT primitives, and fail-fast secret check."""
    hash_1 = hash_password("DpmUms2026!")
    hash_2 = hash_password("DpmUms2026!")
    assert hash_1.startswith("$argon2id$")
    assert hash_1 != hash_2  # unique random salt per invocation
    assert verify_password("DpmUms2026!", hash_1) is True
    assert verify_password("WrongPass!", hash_1) is False
    assert verify_password("", hash_1) is False
    assert verify_password("DpmUms2026!", "corrupted-hash") is False

    verified, updated_hash = verify_and_update_password("DpmUms2026!", hash_1)
    assert verified is True
    assert updated_hash is None

    with pytest.raises(ValueError):
        hash_password("")

    assert constant_time_compare("abc", "abc") is True
    assert constant_time_compare("abc", "abd") is False

    jwt_token = create_access_token(subject="42", claims={"role": "koordinator"})
    decoded = decode_access_token(jwt_token)
    assert decoded["sub"] == "42"
    assert decoded["role"] == "koordinator"

    expired_token = create_access_token(
        subject="42",
        expires_delta=timedelta(seconds=-5),
    )
    with pytest.raises(UnauthorizedException) as exp_err:
        decode_access_token(expired_token)
    assert exp_err.value.code == "TOKEN_EXPIRED"

    with pytest.raises(UnauthorizedException) as inv_err:
        decode_access_token("not.a.valid.jwt")
    assert inv_err.value.code == "INVALID_TOKEN"

    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "SECRET_KEY", "short-weak-key")
    monkeypatch.setattr(settings, "ACCESS_CODE_HASH_SECRET", "ProdAccessHmacSecretAtLeast32CharsLong!!")
    monkeypatch.setattr(settings, "IP_HASH_SECRET", "ProdIpHmacSecretAtLeast32CharsLong!!!!!!!")
    monkeypatch.setattr(settings, "CAPTCHA_ENABLED", True)
    monkeypatch.setattr(settings, "CAPTCHA_SECRET_KEY", "turnstile-live-secret-0xABCDEF1234567890")
    monkeypatch.setattr(settings, "DATABASE_URL", "mysql+asyncmy://app:strongpass@db.dpm.ums.ac.id:3306/db_pengaduan_prod?charset=utf8mb4")
    monkeypatch.setattr(settings, "REDIS_URL", "rediss://:redispass@redis.dpm.ums.ac.id:6380/0")
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "COOKIE_SECURE", True)
    monkeypatch.setattr(settings, "CORS_ORIGINS", ["https://dpm.ums.ac.id"])
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_FAIL_OPEN", False)
    with pytest.raises(RuntimeError):
        validate_security_config()

    monkeypatch.setattr(settings, "SECRET_KEY", "ProdJwtSecretKeyAtLeast32CharsLong!!!!!!!")
    validate_security_config()


def test_rate_limiter_global_and_route_dependency(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify rate limit parsing, global middleware 429 JSON format, and per-route dependency."""
    rule = parse_rate_limit("5/15minute")
    assert rule.max_requests == 5
    assert rule.window_seconds == 900

    with pytest.raises(ValueError):
        parse_rate_limit("invalid-format")

    _reset_limiter_sync()
    monkeypatch.setattr(settings, "RATE_LIMIT", "2/minute")

    scoped_limiter = RateLimiter()
    application = create_app()

    @application.get("/api/v1/_test-strict-limit")
    async def _strict_route(_: None = Depends(rate_limit("1/minute", "strict_test", limiter=scoped_limiter))):
        return {"ok": True}

    with TestClient(application) as client:
        # Root /health stays exempt from global API rate limit
        for _ in range(4):
            assert client.get("/health").status_code == 200

        # Per-route strict limit: 1 allowed, 2nd triggers 429 before global 2/minute exhausts
        r1 = client.get("/api/v1/_test-strict-limit")
        assert r1.status_code == 200
        r2 = client.get("/api/v1/_test-strict-limit")
        assert r2.status_code == 429
        assert "Retry-After" in r2.headers
        r2_json = r2.json()
        assert r2_json["code"] == "RATE_LIMIT_EXCEEDED"
        assert isinstance(r2_json["error"], str)
        assert r2_json["details"]["scope"] == "strict_test"
        assert r2_json["details"]["limit"] == 1

        # 3rd global /api/v1/* request triggers global RateLimitMiddleware 429
        r3 = client.get("/api/v1/health")
        assert r3.status_code == 429
        assert "Retry-After" in r3.headers
        r3_json = r3.json()
        assert set(r3_json.keys()) == {"error", "code", "details"}
        assert r3_json["code"] == "RATE_LIMIT_EXCEEDED"
        assert r3_json["details"]["limit"] == 2


def test_centralized_error_responses_match_contract_and_hide_internals() -> None:
    """Ensure all exception handlers match {error, code, details} and never leak internals."""
    _reset_limiter_sync()
    application = create_app()

    @application.post("/api/v1/_test-validate")
    async def _validate_endpoint(payload: _SamplePayload):
        return payload.model_dump()

    @application.get("/api/v1/_test-auth")
    async def _auth_endpoint():
        raise UnauthorizedException()

    @application.get("/api/v1/_test-forbidden")
    async def _forbidden_endpoint():
        raise ForbiddenException(
            message="Bukan PIC kasus ini.",
            code="FORBIDDEN_CASE_OWNER",
        )

    @application.get("/api/v1/_test-not-found")
    async def _not_found_endpoint():
        raise NotFoundException("Tiket tidak ditemukan.")

    @application.get("/api/v1/_test-conflict")
    async def _conflict_endpoint():
        raise ConflictException("Email sudah terdaftar.")

    @application.get("/api/v1/_test-sql-conflict")
    async def _sql_conflict_endpoint():
        raise IntegrityError("INSERT INTO pengguna...", {}, Exception("Duplicate entry 'x' for key 'uq_pengguna_email'"))

    @application.get("/api/v1/_test-crash")
    async def _crash_endpoint():
        raise RuntimeError("SECRET_INTERNAL_STACK_LEAK_CHECK")

    with TestClient(application, raise_server_exceptions=False) as client:
        # 404 route not found
        res_404 = client.get("/api/v1/does-not-exist")
        assert res_404.status_code == 404
        assert res_404.json() == {
            "error": "Endpoint atau sumber daya tidak ditemukan.",
            "code": "ROUTE_NOT_FOUND",
            "details": None,
        }

        # 405 method not allowed
        res_405 = client.post("/api/v1/health")
        assert res_405.status_code == 405
        assert res_405.json() == {
            "error": "Metode HTTP tidak diizinkan.",
            "code": "METHOD_NOT_ALLOWED",
            "details": None,
        }

        # 422 Pydantic validation error (details must list offending fields)
        res_422 = client.post("/api/v1/_test-validate", json={"title": "abc", "count": 0})
        assert res_422.status_code == 422
        body_422 = res_422.json()
        assert body_422["code"] == "VALIDATION_ERROR"
        assert isinstance(body_422["details"], list)
        assert {item["field"] for item in body_422["details"]} == {"title", "count"}

        # 401 Unauthorized
        res_401 = client.get("/api/v1/_test-auth")
        assert res_401.status_code == 401
        assert res_401.json()["code"] == "UNAUTHENTICATED"

        # 403 Forbidden with custom owner code
        res_403 = client.get("/api/v1/_test-forbidden")
        assert res_403.status_code == 403
        assert res_403.json()["code"] == "FORBIDDEN_CASE_OWNER"

        # 404 Domain NotFound
        res_domain_404 = client.get("/api/v1/_test-not-found")
        assert res_domain_404.status_code == 404
        assert res_domain_404.json()["code"] == "NOT_FOUND"

        # 409 Domain Conflict
        res_409 = client.get("/api/v1/_test-conflict")
        assert res_409.status_code == 409
        assert res_409.json()["code"] == "CONFLICT"

        # 409 SQLAlchemy IntegrityError (must NOT leak SQL table/constraint names)
        res_sql = client.get("/api/v1/_test-sql-conflict")
        assert res_sql.status_code == 409
        body_sql = res_sql.json()
        assert body_sql["code"] == "DATABASE_CONFLICT"
        assert body_sql["details"] is None
        assert "uq_pengguna_email" not in json.dumps(body_sql)

        # 500 Unhandled Exception (must NOT leak exception message or traceback)
        res_500 = client.get("/api/v1/_test-crash")
        assert res_500.status_code == 500
        body_500 = res_500.json()
        assert body_500 == {
            "error": "Terjadi kesalahan internal pada server.",
            "code": "INTERNAL_SERVER_ERROR",
            "details": None,
        }
        assert "SECRET_INTERNAL_STACK_LEAK_CHECK" not in json.dumps(body_500)
        assert "Traceback" not in json.dumps(body_500)
