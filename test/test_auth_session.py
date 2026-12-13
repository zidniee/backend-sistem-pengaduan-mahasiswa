import asyncio
from datetime import datetime, timedelta, timezone
import json

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import UnauthorizedException
from app.core.rate_limiter import default_rate_limiter
from app.core.security import create_access_token, decode_access_token, hash_password
from app.main import create_app
from app.models import Pengguna, PeranPengguna, SesiPengguna
import app.models.session as db_session_mod
from app.modules.auth.service import AuthService
from app.modules.users.repository import UserRepository

pytestmark = pytest.mark.usefixtures("seeded_test_db")


def _reset_limiter_sync() -> None:
    asyncio.run(default_rate_limiter.reset())


async def _run_isolated_db(coro_fn):
    """Execute DB test operations against the centralized isolated test DB."""
    async with db_session_mod.AsyncSessionLocal() as session:
        return await coro_fn(session)


def _extract_cookie_value(set_cookie_headers: list[str], cookie_name: str) -> str:
    prefix = f"{cookie_name}="
    for header in set_cookie_headers:
        if header.startswith(prefix):
            return header.split(";", 1)[0].split("=", 1)[1]
    raise AssertionError(f"Cookie {cookie_name} not found in Set-Cookie headers")


def _create_temp_user(*, email: str, nomor_induk: str, password: str, status_aktif: bool = True) -> int:
    async def _op(session: AsyncSession) -> int:
        async with session.begin():
            await session.execute(delete(Pengguna).where(Pengguna.email == email))
            user = Pengguna(
                nama="Pengguna Sesi Uji",
                email=email,
                kata_sandi=hash_password(password),
                peran=PeranPengguna.ANGGOTA,
                nomor_induk=nomor_induk,
                status_aktif=status_aktif,
            )
            session.add(user)
            await session.flush()
            return int(user.id)

    return asyncio.run(_run_isolated_db(_op))


def _delete_temp_user(email: str) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(Pengguna).where(Pengguna.email == email))

    asyncio.run(_run_isolated_db(_op))


def test_me_valid_cookie_reflects_live_db_role_and_rejects_bearer_only() -> None:
    """GET /auth/me reads HttpOnly cookie, fetches fresh DB role/status, and ignores Bearer."""
    _reset_limiter_sync()
    temp_email = "me.role.update@ums.ac.id"
    temp_pw = "SessionTest!2026"
    user_id = _create_temp_user(email=temp_email, nomor_induk="DPM-ME-001", password=temp_pw)

    try:
        application = create_app()
        with TestClient(application) as client:
            login_res = client.post(
                "/api/v1/auth/login",
                json={"identifier": temp_email, "password": temp_pw},
            )
            assert login_res.status_code == 200
            access_cookie = _extract_cookie_value(
                login_res.headers.get_list("set-cookie"),
                settings.ACCESS_COOKIE_NAME,
            )

            # 1. Valid cookie returns fresh DB user without password or token fields
            me_res = client.get("/api/v1/auth/me")
            assert me_res.status_code == 200
            me_body = me_res.json()
            assert set(me_body.keys()) == {"user"}
            assert me_body["user"]["id"] == user_id
            assert me_body["user"]["role"] == "anggota"
            assert me_body["user"]["permissions"] == [
                "aspiration.create",
                "aspiration.update",
                "case.view_own",
            ]
            assert "kata_sandi" not in json.dumps(me_body)
            assert "access_token" not in json.dumps(me_body)

            # 2. Mutating DB role must reflect immediately on /me (not stale JWT role)
            async def _promote_role_in_db(session: AsyncSession) -> None:
                async with session.begin():
                    db_user = (
                        await session.execute(select(Pengguna).where(Pengguna.id == user_id))
                    ).scalar_one()
                    db_user.peran = PeranPengguna.KOORDINATOR

            asyncio.run(_run_isolated_db(_promote_role_in_db))

            me_updated = client.get("/api/v1/auth/me")
            assert me_updated.status_code == 200
            assert me_updated.json()["user"]["role"] == "koordinator"
            assert "dashboard.view" in me_updated.json()["user"]["permissions"]
            assert "aspiration.assign" in me_updated.json()["user"]["permissions"]
            assert "user.manage" not in me_updated.json()["user"]["permissions"]

            # 3. Single auth method: Bearer header without cookie must be rejected
            client.cookies.clear()
            bearer_only = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {access_cookie}"},
            )
            assert bearer_only.status_code == 401
            assert bearer_only.json()["code"] == "UNAUTHENTICATED"
    finally:
        _delete_temp_user(temp_email)


def test_me_failure_cases_missing_invalid_expired_deleted_inactive_db_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test all /me failure paths: missing, invalid, expired, missing user, inactive, DB down."""
    _reset_limiter_sync()
    temp_email = "me.failures@ums.ac.id"
    temp_pw = "SessionFail!2026"
    user_id = _create_temp_user(email=temp_email, nomor_induk="DPM-ME-002", password=temp_pw)

    try:
        application = create_app()
        with TestClient(application, raise_server_exceptions=False) as client:
            # 1. Missing cookie
            r_missing = client.get("/api/v1/auth/me")
            assert r_missing.status_code == 401
            assert r_missing.json()["code"] == "UNAUTHENTICATED"

            # 2. Invalid / tampered token cookie
            client.cookies.set(settings.ACCESS_COOKIE_NAME, "tampered.jwt.value")
            r_invalid = client.get("/api/v1/auth/me")
            assert r_invalid.status_code == 401
            assert r_invalid.json()["code"] == "INVALID_TOKEN"

            # 3. Expired token cookie
            expired_jwt = create_access_token(
                subject=str(user_id),
                claims={"sid": "dummy-sid", "role": "anggota"},
                expires_delta=timedelta(seconds=-10),
            )
            client.cookies.set(settings.ACCESS_COOKIE_NAME, expired_jwt)
            r_expired = client.get("/api/v1/auth/me")
            assert r_expired.status_code == 401
            assert r_expired.json()["code"] == "TOKEN_EXPIRED"

            # Login cleanly to establish real DB session for remaining checks
            client.cookies.clear()
            login_res = client.post(
                "/api/v1/auth/login",
                json={"identifier": temp_email, "password": temp_pw},
            )
            assert login_res.status_code == 200

            # 4. Deactivate user after login -> /me must reject with 403 ACCOUNT_INACTIVE
            async def _deactivate(session: AsyncSession) -> None:
                async with session.begin():
                    db_user = (
                        await session.execute(select(Pengguna).where(Pengguna.id == user_id))
                    ).scalar_one()
                    db_user.status_aktif = False

            asyncio.run(_run_isolated_db(_deactivate))
            r_inactive = client.get("/api/v1/auth/me")
            assert r_inactive.status_code == 403
            assert r_inactive.json()["code"] == "ACCOUNT_INACTIVE"

            # 5. Soft-delete user after login -> /me must reject with 401 UNAUTHENTICATED
            async def _reactivate_and_soft_delete(session: AsyncSession) -> None:
                async with session.begin():
                    db_user = (
                        await session.execute(select(Pengguna).where(Pengguna.id == user_id))
                    ).scalar_one()
                    db_user.status_aktif = True
                    db_user.deleted_at = datetime.now(timezone.utc)

            asyncio.run(_run_isolated_db(_reactivate_and_soft_delete))
            r_deleted = client.get("/api/v1/auth/me")
            assert r_deleted.status_code == 401
            assert r_deleted.json()["code"] == "UNAUTHENTICATED"

            # 6. Simulate DB unavailable during /me -> 500 DATABASE_ERROR safely
            async def _db_down(*_args, **_kwargs):
                raise OperationalError("SELECT ...", {}, Exception("mysql://root:pw@localhost down"))

            monkeypatch.setattr(UserRepository, "get_by_id_with_profile", _db_down)

            # Restore deleted_at skipped because UserRepository is patched, session check still runs;
            # patch SessionRepository to trigger DB failure deterministically
            from app.modules.auth.repository import SessionRepository

            monkeypatch.setattr(SessionRepository, "get_by_session_id", _db_down)
            r_db_down = client.get("/api/v1/auth/me")
            assert r_db_down.status_code == 500
            assert r_db_down.json() == {
                "error": "Terjadi kesalahan pada transaksi basis data.",
                "code": "DATABASE_ERROR",
                "details": None,
            }
    finally:
        _delete_temp_user(temp_email)


def test_logout_revokes_session_and_refresh_token_clears_cookies_and_is_idempotent() -> None:
    """Logout revokes DB session & refresh token, clears cookies, and handles replay/unauth safely."""
    _reset_limiter_sync()
    temp_email = "logout.flow@ums.ac.id"
    temp_pw = "LogoutFlow!2026"
    _create_temp_user(email=temp_email, nomor_induk="DPM-LOG-001", password=temp_pw)

    try:
        application = create_app()
        with TestClient(application) as client:
            # 1. Unauthenticated logout (no cookies) is idempotent and clears cookies
            r_unauth = client.post("/api/v1/auth/logout")
            assert r_unauth.status_code == 200
            assert r_unauth.json()["ok"] is True

            # 2. Login to acquire valid session cookies
            login_res = client.post(
                "/api/v1/auth/login",
                json={"identifier": temp_email, "password": temp_pw},
            )
            assert login_res.status_code == 200
            set_cookies = login_res.headers.get_list("set-cookie")
            stolen_access = _extract_cookie_value(set_cookies, settings.ACCESS_COOKIE_NAME)
            captured_refresh = _extract_cookie_value(set_cookies, settings.REFRESH_COOKIE_NAME)
            csrf_token = _extract_cookie_value(set_cookies, settings.CSRF_COOKIE_NAME)
            sid = decode_access_token(stolen_access)["sid"]

            # Confirm refresh token is valid before logout
            async def _check_refresh_valid(session: AsyncSession) -> None:
                sesi = await AuthService.verify_refresh_token(session, captured_refresh)
                assert sesi.session_id == sid

            asyncio.run(_run_isolated_db(_check_refresh_valid))

            # 3. Valid logout with CSRF header & trusted Origin
            logout_res = client.post(
                "/api/v1/auth/logout",
                headers={
                    settings.CSRF_HEADER_NAME: csrf_token,
                    "Origin": "http://localhost:3000",
                },
            )
            assert logout_res.status_code == 200
            assert logout_res.json() == {"ok": True, "message": "Sesi berhasil diakhiri."}

            # Verify Set-Cookie deletes all 3 cookies with Max-Age=0 and matching Paths
            cleared_headers = logout_res.headers.get_list("set-cookie")
            cleared_access = next(h for h in cleared_headers if h.startswith(f"{settings.ACCESS_COOKIE_NAME}="))
            cleared_refresh = next(h for h in cleared_headers if h.startswith(f"{settings.REFRESH_COOKIE_NAME}="))
            cleared_csrf = next(h for h in cleared_headers if h.startswith(f"{settings.CSRF_COOKIE_NAME}="))

            assert "Max-Age=0" in cleared_access
            assert f"Path={settings.ACCESS_COOKIE_PATH}" in cleared_access
            assert "HttpOnly" in cleared_access

            assert "Max-Age=0" in cleared_refresh
            assert f"Path={settings.REFRESH_COOKIE_PATH}" in cleared_refresh
            assert "HttpOnly" in cleared_refresh

            assert "Max-Age=0" in cleared_csrf
            assert f"Path={settings.CSRF_COOKIE_PATH}" in cleared_csrf

            # 4. Repeated logout with cleared cookie jar succeeds idempotently
            repeat_res = client.post(
                "/api/v1/auth/logout",
                headers={"Origin": "http://localhost:3000"},
            )
            assert repeat_res.status_code == 200
            assert repeat_res.json()["ok"] is True

            # 5. Replaying stolen access cookie on /me MUST fail (SESSION_REVOKED)
            client.cookies.clear()
            client.cookies.set(settings.ACCESS_COOKIE_NAME, stolen_access)
            r_replay_me = client.get("/api/v1/auth/me")
            assert r_replay_me.status_code == 401
            assert r_replay_me.json()["code"] == "SESSION_REVOKED"

            # Repeated logout with replayed cookies + valid CSRF token still returns 200
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)
            r_replay_logout = client.post(
                "/api/v1/auth/logout",
                headers={settings.CSRF_HEADER_NAME: csrf_token},
            )
            assert r_replay_logout.status_code == 200

            # 6. Revoked refresh token cannot be used again
            async def _check_refresh_revoked(session: AsyncSession) -> None:
                with pytest.raises(UnauthorizedException) as exc_info:
                    await AuthService.verify_refresh_token(session, captured_refresh)
                assert exc_info.value.code == "REFRESH_TOKEN_REVOKED"

                row = (
                    await session.execute(
                        select(SesiPengguna).where(SesiPengguna.session_id == sid)
                    )
                ).scalar_one()
                assert row.revoked_at is not None

            asyncio.run(_run_isolated_db(_check_refresh_revoked))
    finally:
        _delete_temp_user(temp_email)


def test_logout_csrf_protection_blocks_missing_mismatched_and_foreign_origin() -> None:
    """Logout must return 403 CSRF_VALIDATION_FAILED on invalid/missing CSRF or foreign Origin."""
    _reset_limiter_sync()
    temp_email = "csrf.guard@ums.ac.id"
    temp_pw = "CsrfGuard!2026"
    _create_temp_user(email=temp_email, nomor_induk="DPM-CSRF-01", password=temp_pw)

    try:
        application = create_app()
        with TestClient(application) as client:
            login_res = client.post(
                "/api/v1/auth/login",
                json={"identifier": temp_email, "password": temp_pw},
            )
            assert login_res.status_code == 200
            csrf_token = _extract_cookie_value(
                login_res.headers.get_list("set-cookie"),
                settings.CSRF_COOKIE_NAME,
            )

            # 1. Missing X-CSRF-Token header when cookies exist
            r_no_hdr = client.post("/api/v1/auth/logout")
            assert r_no_hdr.status_code == 403
            assert r_no_hdr.json()["code"] == "CSRF_VALIDATION_FAILED"

            # 2. Mismatched X-CSRF-Token header
            r_bad_hdr = client.post(
                "/api/v1/auth/logout",
                headers={settings.CSRF_HEADER_NAME: "wrong-csrf-token"},
            )
            assert r_bad_hdr.status_code == 403
            assert r_bad_hdr.json()["code"] == "CSRF_VALIDATION_FAILED"

            # 3. Untrusted Origin even with matching CSRF token
            r_evil_origin = client.post(
                "/api/v1/auth/logout",
                headers={
                    settings.CSRF_HEADER_NAME: csrf_token,
                    "Origin": "https://evil.attacker.example",
                },
            )
            assert r_evil_origin.status_code == 403
            assert r_evil_origin.json()["code"] == "CSRF_VALIDATION_FAILED"

            # 4. Untrusted Referer when Origin is omitted
            r_evil_ref = client.post(
                "/api/v1/auth/logout",
                headers={
                    settings.CSRF_HEADER_NAME: csrf_token,
                    "Referer": "https://evil.attacker.example/form",
                },
            )
            assert r_evil_ref.status_code == 403
            assert r_evil_ref.json()["code"] == "CSRF_VALIDATION_FAILED"

            # Session must still be active because CSRF rejected all 4 attempts
            assert client.get("/api/v1/auth/me").status_code == 200
    finally:
        _delete_temp_user(temp_email)


def test_cookie_security_flags_domain_samesite_and_cors_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Secure, SameSite, Domain consistency and CORS credentials configuration."""
    _reset_limiter_sync()
    temp_email = "cookie.flags@ums.ac.id"
    temp_pw = "CookieFlags!2026"
    _create_temp_user(email=temp_email, nomor_induk="DPM-CK-001", password=temp_pw)

    try:
        monkeypatch.setattr(settings, "APP_ENV", "production")
        monkeypatch.setattr(settings, "SECRET_KEY", "ProductionTestSecretKeyWithAtLeast32Chars!")
        monkeypatch.setattr(settings, "ACCESS_CODE_HASH_SECRET", "ProdAccessCodeHmacWithAtLeast32CharsLong!!")
        monkeypatch.setattr(settings, "IP_HASH_SECRET", "ProdClientIpHmacWithAtLeast32CharsLong!!!!")
        monkeypatch.setattr(settings, "CAPTCHA_ENABLED", True)
        monkeypatch.setattr(settings, "CAPTCHA_SECRET_KEY", "0x4AAAAAAA_ProdTestTurnstileSecretKey")
        if not settings.REDIS_URL:
            monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:6379/1")
        monkeypatch.setattr("app.core.security._validate_production_database_config", lambda: None)
        monkeypatch.setattr(settings, "DEBUG", False)
        monkeypatch.setattr(settings, "COOKIE_SECURE", True)
        monkeypatch.setattr(settings, "COOKIE_SAMESITE", "none")
        monkeypatch.setattr(settings, "COOKIE_DOMAIN", "dpm.ums.ac.id")
        monkeypatch.setattr(settings, "CORS_ORIGINS", ["https://dpm.ums.ac.id"])

        application = create_app()
        with TestClient(application) as client:
            # 1. CORS preflight with explicit frontend origin & X-CSRF-Token header
            preflight = client.options(
                "/api/v1/auth/logout",
                headers={
                    "Origin": "https://dpm.ums.ac.id",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
                },
            )
            assert preflight.status_code == 200
            assert preflight.headers.get("access-control-allow-origin") == "https://dpm.ums.ac.id"
            assert preflight.headers.get("access-control-allow-credentials") == "true"

            # 2. Login issues Secure, SameSite=none, Domain=dpm.ums.ac.id
            login_res = client.post(
                "/api/v1/auth/login",
                json={"identifier": temp_email, "password": temp_pw},
            )
            assert login_res.status_code == 200
            set_cookies = login_res.headers.get_list("set-cookie")
            for header in set_cookies:
                lowered = header.lower()
                assert "secure" in lowered
                assert "samesite=none" in lowered
                assert "domain=dpm.ums.ac.id" in lowered

            csrf_token = _extract_cookie_value(set_cookies, settings.CSRF_COOKIE_NAME)

            # 3. Logout clears with identical Domain, Secure, SameSite=none, Max-Age=0
            # Note: clear & set cookies on jar directly so TestClient sends them to testserver
            access_val = _extract_cookie_value(set_cookies, settings.ACCESS_COOKIE_NAME)
            refresh_val = _extract_cookie_value(set_cookies, settings.REFRESH_COOKIE_NAME)
            client.cookies.clear()
            client.cookies.set(settings.ACCESS_COOKIE_NAME, access_val)
            client.cookies.set(settings.REFRESH_COOKIE_NAME, refresh_val)
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)
            logout_res = client.post(
                "/api/v1/auth/logout",
                headers={
                    settings.CSRF_HEADER_NAME: csrf_token,
                    "Origin": "https://dpm.ums.ac.id",
                },
            )
            assert logout_res.status_code == 200
            cleared = logout_res.headers.get_list("set-cookie")
            for header in cleared:
                lowered = header.lower()
                assert "max-age=0" in lowered
                assert "domain=dpm.ums.ac.id" in lowered
                assert "secure" in lowered
                assert "samesite=none" in lowered
    finally:
        _delete_temp_user(temp_email)
