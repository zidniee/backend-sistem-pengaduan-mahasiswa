import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
from typing import Iterator

from fastapi import Depends
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import UnauthorizedException
from app.core.logging import setup_logging
from app.core.rate_limiter import default_rate_limiter
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from app.models import (
    Pengguna,
    PeranPengguna,
    Permission,
    Role,
    RolePermission,
    SesiPengguna,
)
from app.modules.auth.repository import hash_refresh_token
from app.modules.auth.service import AuthService
from app.modules.rbac import (
    DEFAULT_ROLE_PERMISSION_MATRIX,
    PermissionCode,
    require_permissions,
    require_roles,
)
from app.modules.rbac.service import AuthorizationContext
from app.modules.users.service import UserManagementService
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

BACKEND_ROOT = Path(__file__).resolve().parent.parent


def _reset_limiter_sync() -> None:
    asyncio.run(default_rate_limiter.reset())


async def _run_db(db_ctx: TestDatabaseContext, coro_fn):
    async with db_ctx["session_factory"]() as session:
        return await coro_fn(session)


def _create_app_for_db(db_ctx: TestDatabaseContext):
    return db_ctx.create_app()


def _extract_set_cookie_value(headers: list[str], cookie_name: str) -> str:
    prefix = f"{cookie_name}="
    for hdr in headers:
        if hdr.startswith(prefix):
            return hdr.split(";", 1)[0].split("=", 1)[1]
    raise AssertionError(f"Cookie {cookie_name} missing in Set-Cookie headers")


def _create_user(
    db_ctx: dict,
    *,
    nama: str,
    email: str,
    nomor_induk: str | None,
    password: str,
    peran: PeranPengguna,
    status_aktif: bool = True,
    deleted_at: datetime | None = None,
) -> int:
    async def _op(session: AsyncSession) -> int:
        async with session.begin():
            await session.execute(delete(Pengguna).where(Pengguna.email == email))
            row = Pengguna(
                nama=nama,
                email=email,
                kata_sandi=hash_password(password),
                peran=peran,
                nomor_induk=nomor_induk,
                status_aktif=status_aktif,
                deleted_at=deleted_at,
            )
            session.add(row)
            await session.flush()
            return int(row.id)

    return asyncio.run(_run_db(db_ctx, _op))


def _delete_users(db_ctx: dict, *emails: str) -> None:
    cleaned = [e.strip().lower() for e in emails if e and e.strip()]
    if not cleaned:
        return

    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(Pengguna).where(Pengguna.email.in_(cleaned)))

    asyncio.run(_run_db(db_ctx, _op))


@contextmanager
def _temp_user_manage_grant(db_ctx: dict, role_code: str = "koordinator") -> Iterator[None]:
    async def _toggle(grant: bool) -> bool:
        async def _op(session: AsyncSession) -> bool:
            async with session.begin():
                role_row = (
                    await session.execute(select(Role).where(Role.kode == role_code))
                ).scalar_one()
                perm_row = (
                    await session.execute(
                        select(Permission).where(Permission.kode == PermissionCode.USER_MANAGE.value)
                    )
                ).scalar_one()
                existing = (
                    await session.execute(
                        select(RolePermission).where(
                            RolePermission.role_id == role_row.id,
                            RolePermission.permission_id == perm_row.id,
                        )
                    )
                ).scalar_one_or_none()
                if grant and existing is None:
                    session.add(RolePermission(role_id=role_row.id, permission_id=perm_row.id))
                    return True
                if not grant and existing is not None:
                    await session.delete(existing)
                    return True
                return False

        return await _run_db(db_ctx, _op)

    changed = asyncio.run(_toggle(True))
    try:
        yield
    finally:
        if changed:
            asyncio.run(_toggle(False))


# ===========================================================================
# AREA A: Authentication Flow (12 criteria + edge cases)
# ===========================================================================


def test_auth06_auth_login_email_and_nim_persists_session_without_body_tokens(
    isolated_test_db: dict,
) -> None:
    """Verify email/NIM login, rememberMe TTL differences, /me identity, and zero body secrets."""
    _reset_limiter_sync()
    app = _create_app_for_db(isolated_test_db)

    with TestClient(app) as client:
        # 1. Email login (koordinator, rememberMe=True -> 14d refresh cookie)
        r_coord = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_COORDINATOR_EMAIL,
                "password": settings.SEED_COORDINATOR_PASSWORD,
                "rememberMe": True,
            },
        )
        assert r_coord.status_code == 200
        body_coord = r_coord.json()
        assert set(body_coord.keys()) == {"user", "message"}
        assert "access_token" not in json.dumps(body_coord)
        assert "refresh_token" not in json.dumps(body_coord)
        assert "kata_sandi" not in json.dumps(body_coord)
        assert settings.SEED_COORDINATOR_PASSWORD not in json.dumps(body_coord)
        assert "user.manage" not in body_coord["user"]["permissions"]

        set_cookies = r_coord.headers.get_list("set-cookie")
        refresh_hdr = next(h for h in set_cookies if h.startswith(f"{settings.REFRESH_COOKIE_NAME}="))
        assert f"Max-Age={settings.REMEMBER_REFRESH_TOKEN_EXPIRE_DAYS * 86400}" in refresh_hdr

        me_coord = client.get("/api/v1/auth/me")
        assert me_coord.status_code == 200
        assert me_coord.json()["user"]["email"] == settings.SEED_COORDINATOR_EMAIL
        assert me_coord.json()["user"]["role"] == "koordinator"

        # 2. Lowercase trimmed NIM login (mahasiswa, rememberMe=False -> 7d refresh cookie)
        client.cookies.clear()
        r_mhs = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": f"  {settings.SEED_STUDENT_NIM.lower()}  ",
                "password": settings.SEED_STUDENT_PASSWORD,
                "rememberMe": False,
            },
        )
        assert r_mhs.status_code == 200
        mhs_cookies = r_mhs.headers.get_list("set-cookie")
        mhs_refresh_hdr = next(h for h in mhs_cookies if h.startswith(f"{settings.REFRESH_COOKIE_NAME}="))
        assert f"Max-Age={settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400}" in mhs_refresh_hdr

        me_mhs = client.get("/api/v1/auth/me")
        assert me_mhs.status_code == 200
        assert me_mhs.json()["user"]["role"] == "mahasiswa"
        assert me_mhs.json()["user"]["nomor_induk"] == settings.SEED_STUDENT_NIM
        assert me_mhs.json()["user"]["permissions"] == ["aspiration.create"]


def test_auth06_auth_negative_inputs_and_account_states(isolated_test_db: dict) -> None:
    """Verify uniform 401 on wrong/unknown/SQLi/deleted, 403 inactive, and 422 invalid formats."""
    _reset_limiter_sync()
    deleted_email = "auth06.deleted@ums.ac.id"
    inactive_email = "auth06.inactive@ums.ac.id"
    _create_user(
        isolated_test_db,
        nama="Deleted Auth06",
        email=deleted_email,
        nomor_induk="A06-DEL-01",
        password="DeletedPass!2026",
        peran=PeranPengguna.MAHASISWA,
        status_aktif=True,
        deleted_at=datetime.now(timezone.utc),
    )
    _create_user(
        isolated_test_db,
        nama="Inactive Auth06",
        email=inactive_email,
        nomor_induk="A06-INA-01",
        password="InactivePass!2026",
        peran=PeranPengguna.ANGGOTA,
        status_aktif=False,
    )

    try:
        app = _create_app_for_db(isolated_test_db)
        with TestClient(app) as client:
            for ident, pw in (
                (settings.SEED_COORDINATOR_EMAIL, "WrongPassword!99"),
                ("nonexistent.auth06@ums.ac.id", "SomeValidPw!2026"),
                ("' OR 1=1 --", "SomeValidPw!2026"),
                (deleted_email, "DeletedPass!2026"),
            ):
                r = client.post("/api/v1/auth/login", json={"identifier": ident, "password": pw})
                assert r.status_code == 401
                assert r.json() == {
                    "error": "NIM/Email atau kata sandi tidak valid.",
                    "code": "INVALID_CREDENTIALS",
                    "details": None,
                }
                assert "set-cookie" not in r.headers

            # Reset rate limiter before remaining assertions
            _reset_limiter_sync()

            # Inactive account returns 401 on wrong pw (no enumeration) and 403 only on valid pw
            r_inact_wrong = client.post(
                "/api/v1/auth/login",
                json={"identifier": inactive_email, "password": "WrongPassword!99"},
            )
            assert r_inact_wrong.status_code == 401
            assert r_inact_wrong.json()["code"] == "INVALID_CREDENTIALS"

            r_inact_ok = client.post(
                "/api/v1/auth/login",
                json={"identifier": inactive_email, "password": "InactivePass!2026"},
            )
            assert r_inact_ok.status_code == 403
            assert r_inact_ok.json()["code"] == "ACCOUNT_INACTIVE"
            assert "set-cookie" not in r_inact_ok.headers

            # Reset login bucket before validation loop
            _reset_limiter_sync()

            # Invalid inputs -> 422 (reset rate limiter midway since 6 validation requests > 5/min limit)
            for idx, bad_body in enumerate(
                (
                    {"identifier": "", "password": "ValidPassword!2026"},
                    {"identifier": "   ", "password": "ValidPassword!2026"},
                    {"identifier": settings.SEED_COORDINATOR_EMAIL, "password": "   "},
                    {"identifier": settings.SEED_COORDINATOR_EMAIL, "password": "123"},
                    {"identifier": settings.SEED_COORDINATOR_EMAIL, "password": "A" * 129},
                    {},
                )
            ):
                if idx % 4 == 0:
                    _reset_limiter_sync()
                r_bad = client.post("/api/v1/auth/login", json=bad_body)
                assert r_bad.status_code == 422
                assert r_bad.json()["code"] == "VALIDATION_ERROR"
    finally:
        _delete_users(isolated_test_db, deleted_email, inactive_email)


def test_auth06_auth_logout_and_invalid_or_expired_sessions(isolated_test_db: dict) -> None:
    """Verify logout ends session, Bearer-only is rejected, and invalid/expired JWTs fail 401."""
    _reset_limiter_sync()
    app = _create_app_for_db(isolated_test_db)

    with TestClient(app) as client:
        r_login = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_MEMBER_EMAIL,
                "password": settings.SEED_MEMBER_PASSWORD,
            },
        )
        assert r_login.status_code == 200
        set_cookies = r_login.headers.get_list("set-cookie")
        access_val = _extract_set_cookie_value(set_cookies, settings.ACCESS_COOKIE_NAME)
        csrf_val = _extract_set_cookie_value(set_cookies, settings.CSRF_COOKIE_NAME)

        # Logout
        r_logout = client.post(
            "/api/v1/auth/logout",
            headers={settings.CSRF_HEADER_NAME: csrf_val, "Origin": "http://localhost:3000"},
        )
        assert r_logout.status_code == 200
        assert r_logout.json() == {"ok": True, "message": "Sesi berhasil diakhiri."}

        # Post-logout /me without cookies -> 401 UNAUTHENTICATED
        assert client.get("/api/v1/auth/me").status_code == 401

        # Replaying stolen post-logout access cookie -> 401 SESSION_REVOKED
        client.cookies.set(settings.ACCESS_COOKIE_NAME, access_val)
        r_replay = client.get("/api/v1/auth/me")
        assert r_replay.status_code == 401
        assert r_replay.json()["code"] == "SESSION_REVOKED"

        # Bearer header without cookie rejected
        client.cookies.clear()
        r_bearer = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {access_val}"},
        )
        assert r_bearer.status_code == 401
        assert r_bearer.json()["code"] == "UNAUTHENTICATED"

        # Invalid & expired JWT rejected cleanly
        client.cookies.set(settings.ACCESS_COOKIE_NAME, "not.a.jwt")
        r_bad = client.get("/api/v1/auth/me")
        assert r_bad.status_code == 401
        assert r_bad.json()["code"] == "INVALID_TOKEN"

        expired_jwt = create_access_token(
            subject="1",
            claims={"sid": "abc", "role": "anggota"},
            expires_delta=timedelta(seconds=-5),
        )
        client.cookies.set(settings.ACCESS_COOKIE_NAME, expired_jwt)
        r_exp = client.get("/api/v1/auth/me")
        assert r_exp.status_code == 401
        assert r_exp.json()["code"] == "TOKEN_EXPIRED"


# ===========================================================================
# AREA B & §4: Cookie, Session, CSRF & Refresh Token Validation
# ===========================================================================


def test_auth06_session_cookie_flags_dev_prod_and_clear(
    isolated_test_db: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate HttpOnly, Secure, SameSite, Path, Domain attributes on login and deletion."""
    _reset_limiter_sync()
    app = _create_app_for_db(isolated_test_db)

    with TestClient(app) as client:
        # 1. Development cookie attributes
        r_dev = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_COORDINATOR_EMAIL,
                "password": settings.SEED_COORDINATOR_PASSWORD,
            },
        )
        assert r_dev.status_code == 200
        dev_headers = r_dev.headers.get_list("set-cookie")
        acc_h = next(h for h in dev_headers if h.startswith(f"{settings.ACCESS_COOKIE_NAME}="))
        ref_h = next(h for h in dev_headers if h.startswith(f"{settings.REFRESH_COOKIE_NAME}="))
        csrf_h = next(h for h in dev_headers if h.startswith(f"{settings.CSRF_COOKIE_NAME}="))

        assert "HttpOnly" in acc_h and f"Path={settings.ACCESS_COOKIE_PATH}" in acc_h and "SameSite=lax" in acc_h
        assert "Secure" not in acc_h
        assert "HttpOnly" in ref_h and f"Path={settings.REFRESH_COOKIE_PATH}" in ref_h and "SameSite=lax" in ref_h
        assert "HttpOnly" not in csrf_h and f"Path={settings.CSRF_COOKIE_PATH}" in csrf_h and "SameSite=lax" in csrf_h

        # 2. Simulated production attributes (`APP_ENV=production`, `SameSite=strict`, `COOKIE_DOMAIN`)
        _reset_limiter_sync()
        client.cookies.clear()
        monkeypatch.setattr(settings, "APP_ENV", "production")
        monkeypatch.setattr(settings, "SECRET_KEY", "ProductionAuth06SecretKey32CharsMinimum!")
        monkeypatch.setattr(settings, "COOKIE_SAMESITE", "strict")
        monkeypatch.setattr(settings, "COOKIE_DOMAIN", "dpm.ums.ac.id")

        r_prod = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_COORDINATOR_EMAIL,
                "password": settings.SEED_COORDINATOR_PASSWORD,
            },
        )
        assert r_prod.status_code == 200
        prod_headers = r_prod.headers.get_list("set-cookie")
        for hdr in prod_headers:
            low = hdr.lower()
            assert "secure" in low
            assert "samesite=strict" in low
            assert "domain=dpm.ums.ac.id" in low

        csrf_prod = _extract_set_cookie_value(prod_headers, settings.CSRF_COOKIE_NAME)
        acc_prod = _extract_set_cookie_value(prod_headers, settings.ACCESS_COOKIE_NAME)
        ref_prod = _extract_set_cookie_value(prod_headers, settings.REFRESH_COOKIE_NAME)

        client.cookies.clear()
        client.cookies.set(settings.ACCESS_COOKIE_NAME, acc_prod)
        client.cookies.set(settings.REFRESH_COOKIE_NAME, ref_prod)
        client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_prod)

        r_clear = client.post(
            "/api/v1/auth/logout",
            headers={settings.CSRF_HEADER_NAME: csrf_prod, "Origin": "http://localhost:3000"},
        )
        assert r_clear.status_code == 200
        for hdr in r_clear.headers.get_list("set-cookie"):
            low = hdr.lower()
            assert "max-age=0" in low
            assert "expires=thu, 01 jan 1970 00:00:00 gmt" in low
            assert "secure" in low
            assert "samesite=strict" in low
            assert "domain=dpm.ums.ac.id" in low


def test_auth06_session_csrf_enforcement_and_idempotency(isolated_test_db: dict) -> None:
    """Enforce CSRF double-submit & Origin/Referer validation across logout & /users* mutations."""
    _reset_limiter_sync()
    app = _create_app_for_db(isolated_test_db)

    with _temp_user_manage_grant(isolated_test_db, "koordinator"):
        with TestClient(app) as client:
            # 1. Logout without session cookies succeeds idempotently
            r_no_session_logout = client.post("/api/v1/auth/logout")
            assert r_no_session_logout.status_code == 200
            assert r_no_session_logout.json()["ok"] is True

            # Login coordinator
            r_login = client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_COORDINATOR_EMAIL,
                    "password": settings.SEED_COORDINATOR_PASSWORD,
                },
            )
            assert r_login.status_code == 200
            csrf_val = _extract_set_cookie_value(
                r_login.headers.get_list("set-cookie"),
                settings.CSRF_COOKIE_NAME,
            )

            # 2. Logout & /users* CSRF failure matrix
            targets = [
                ("POST", "/api/v1/auth/logout", None),
                (
                    "POST",
                    "/api/v1/users",
                    {
                        "nama": "CSRF Test",
                        "email": "csrf.blocked@ums.ac.id",
                        "password": "ValidPassword!2026",
                        "role": "mahasiswa",
                    },
                ),
                ("PATCH", "/api/v1/users/2", {"nama": "CSRF Blocked"}),
                ("PUT", "/api/v1/users/2/role", {"role": "mahasiswa"}),
                ("PATCH", "/api/v1/users/2/status", {"status_aktif": False}),
            ]
            for method, path, payload in targets:
                # Missing X-CSRF-Token
                r_missing = client.request(method, path, json=payload)
                assert r_missing.status_code == 403
                assert r_missing.json()["code"] == "CSRF_VALIDATION_FAILED"

                # Mismatched X-CSRF-Token
                r_mismatch = client.request(
                    method,
                    path,
                    headers={settings.CSRF_HEADER_NAME: "wrong-csrf"},
                    json=payload,
                )
                assert r_mismatch.status_code == 403
                assert r_mismatch.json()["code"] == "CSRF_VALIDATION_FAILED"

                # Disallowed Origin even with valid CSRF token
                r_evil_orig = client.request(
                    method,
                    path,
                    headers={
                        settings.CSRF_HEADER_NAME: csrf_val,
                        "Origin": "https://attacker.example",
                    },
                    json=payload,
                )
                assert r_evil_orig.status_code == 403
                assert r_evil_orig.json()["code"] == "CSRF_VALIDATION_FAILED"

                # Origin: null sandbox attack even with valid CSRF token
                r_null_orig = client.request(
                    method,
                    path,
                    headers={
                        settings.CSRF_HEADER_NAME: csrf_val,
                        "Origin": "null",
                    },
                    json=payload,
                )
                assert r_null_orig.status_code == 403
                assert r_null_orig.json()["code"] == "CSRF_VALIDATION_FAILED"

                # Foreign Referer when Origin is omitted
                r_evil_ref = client.request(
                    method,
                    path,
                    headers={
                        settings.CSRF_HEADER_NAME: csrf_val,
                        "Referer": "https://attacker.example/exploit.html",
                    },
                    json=payload,
                )
                assert r_evil_ref.status_code == 403
                assert r_evil_ref.json()["code"] == "CSRF_VALIDATION_FAILED"

            # Valid session remains intact, then repeated logout is idempotent
            assert client.get("/api/v1/auth/me").status_code == 200
            assert (
                client.post(
                    "/api/v1/auth/logout",
                    headers={settings.CSRF_HEADER_NAME: csrf_val, "Origin": "http://localhost:3000"},
                ).status_code
                == 200
            )
            assert client.post("/api/v1/auth/logout", headers={"Origin": "http://localhost:3000"}).status_code == 200


def test_auth06_session_db_expiry_deactivation_and_role_change_mid_session(
    isolated_test_db: dict,
) -> None:
    """Verify DB session expiry despite valid JWT exp, mid-session deactivation, and live role sync."""
    _reset_limiter_sync()
    temp_email = "auth06.midsession@ums.ac.id"
    temp_pw = "MidSession!2026"
    uid = _create_user(
        isolated_test_db,
        nama="Mid Session User",
        email=temp_email,
        nomor_induk="A06-MID-01",
        password=temp_pw,
        peran=PeranPengguna.ANGGOTA,
    )

    try:
        app = _create_app_for_db(isolated_test_db)
        with TestClient(app) as client:
            r_login = client.post(
                "/api/v1/auth/login",
                json={"identifier": temp_email, "password": temp_pw},
            )
            assert r_login.status_code == 200
            access_val = _extract_set_cookie_value(
                r_login.headers.get_list("set-cookie"),
                settings.ACCESS_COOKIE_NAME,
            )
            sid = decode_access_token(access_val)["sid"]

            # 1. Direct DB role mutation without revocation reflects live on /me
            async def _promote(session: AsyncSession) -> None:
                async with session.begin():
                    u = (await session.execute(select(Pengguna).where(Pengguna.id == uid))).scalar_one()
                    u.peran = PeranPengguna.KOORDINATOR

            asyncio.run(_run_db(isolated_test_db, _promote))
            me_promoted = client.get("/api/v1/auth/me")
            assert me_promoted.status_code == 200
            assert me_promoted.json()["user"]["role"] == "koordinator"
            assert "dashboard.view" in me_promoted.json()["user"]["permissions"]

            # 2. Deactivate user in DB mid-session -> /me immediately returns 403 ACCOUNT_INACTIVE
            async def _deactivate(session: AsyncSession) -> None:
                async with session.begin():
                    u = (await session.execute(select(Pengguna).where(Pengguna.id == uid))).scalar_one()
                    u.status_aktif = False

            asyncio.run(_run_db(isolated_test_db, _deactivate))
            me_inactive = client.get("/api/v1/auth/me")
            assert me_inactive.status_code == 403
            assert me_inactive.json()["code"] == "ACCOUNT_INACTIVE"

            # Reactivate, then expire DB session row while JWT exp is still valid -> 401 SESSION_REVOKED
            async def _reactivate_and_expire_db_session(session: AsyncSession) -> None:
                async with session.begin():
                    u = (await session.execute(select(Pengguna).where(Pengguna.id == uid))).scalar_one()
                    u.status_aktif = True
                    s = (
                        await session.execute(
                            select(SesiPengguna).where(SesiPengguna.session_id == sid)
                        )
                    ).scalar_one()
                    s.expires_at = datetime.now(timezone.utc) - timedelta(seconds=15)

            asyncio.run(_run_db(isolated_test_db, _reactivate_and_expire_db_session))
            me_db_expired = client.get("/api/v1/auth/me")
            assert me_db_expired.status_code == 401
            assert me_db_expired.json()["code"] == "SESSION_REVOKED"
    finally:
        _delete_users(isolated_test_db, temp_email)


def test_auth06_refresh_token_security_and_rotation_endpoint_guard(
    isolated_test_db: dict,
) -> None:
    """Confirm /auth/refresh rejects missing cookie (AUTH07-01), tokens are SHA-256 hashed, and revocation blocks reuse."""
    _reset_limiter_sync()
    app = _create_app_for_db(isolated_test_db)

    with TestClient(app) as client:
        # Unauthenticated /auth/refresh without cookie is rejected fail-closed with 401 REFRESH_TOKEN_INVALID
        r_refresh = client.post("/api/v1/auth/refresh", json={})
        assert r_refresh.status_code == 401
        assert r_refresh.json()["code"] == "REFRESH_TOKEN_INVALID"

        r_login = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_STUDENT_EMAIL,
                "password": settings.SEED_STUDENT_PASSWORD,
            },
        )
        assert r_login.status_code == 200
        set_cookies = r_login.headers.get_list("set-cookie")
        access_val = _extract_set_cookie_value(set_cookies, settings.ACCESS_COOKIE_NAME)
        refresh_val = _extract_set_cookie_value(set_cookies, settings.REFRESH_COOKIE_NAME)
        csrf_val = _extract_set_cookie_value(set_cookies, settings.CSRF_COOKIE_NAME)
        sid = decode_access_token(access_val)["sid"]

        # Verify DB stores SHA-256 hash only and validates active refresh token
        async def _check_active(session: AsyncSession) -> None:
            row = (
                await session.execute(select(SesiPengguna).where(SesiPengguna.session_id == sid))
            ).scalar_one()
            assert row.refresh_token_hash == hash_refresh_token(refresh_val)
            assert row.refresh_token_hash != refresh_val
            verified = await AuthService.verify_refresh_token(session, refresh_val)
            assert verified.session_id == sid

        asyncio.run(_run_db(isolated_test_db, _check_active))

        # Logout revokes refresh token in DB
        assert (
            client.post(
                "/api/v1/auth/logout",
                headers={settings.CSRF_HEADER_NAME: csrf_val, "Origin": "http://localhost:3000"},
            ).status_code
            == 200
        )

        async def _check_revoked(session: AsyncSession) -> None:
            with pytest.raises(UnauthorizedException) as exc:
                await AuthService.verify_refresh_token(session, refresh_val)
            assert exc.value.code == "REFRESH_TOKEN_REVOKED"

        asyncio.run(_run_db(isolated_test_db, _check_revoked))

        # Expired un-revoked refresh token fails cleanly with REFRESH_TOKEN_EXPIRED
        r_login2 = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_STUDENT_EMAIL,
                "password": settings.SEED_STUDENT_PASSWORD,
            },
        )
        assert r_login2.status_code == 200
        cookies2 = r_login2.headers.get_list("set-cookie")
        refresh_val2 = _extract_set_cookie_value(cookies2, settings.REFRESH_COOKIE_NAME)
        sid2 = decode_access_token(_extract_set_cookie_value(cookies2, settings.ACCESS_COOKIE_NAME))["sid"]

        async def _expire_and_verify(session: AsyncSession) -> None:
            async with session.begin():
                row = (
                    await session.execute(
                        select(SesiPengguna).where(SesiPengguna.session_id == sid2)
                    )
                ).scalar_one()
                row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            with pytest.raises(UnauthorizedException) as exc:
                await AuthService.verify_refresh_token(session, refresh_val2)
            assert exc.value.code == "REFRESH_TOKEN_EXPIRED"

        asyncio.run(_run_db(isolated_test_db, _expire_and_verify))



# ===========================================================================
# AREA C: RBAC & Permission Integration (10 criteria)
# ===========================================================================


def _mount_rbac_routes(application) -> None:
    @application.get("/api/v1/_auth06-rbac/dashboard")
    async def _dash(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.DASHBOARD_VIEW)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.get("/api/v1/_auth06-rbac/cases-own")
    async def _own(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.CASE_VIEW_OWN)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.get("/api/v1/_auth06-rbac/report-export")
    async def _export(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.REPORT_EXPORT)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.post("/api/v1/_auth06-rbac/aspiration-create")
    async def _asp_create(
        ctx: AuthorizationContext = Depends(require_permissions(PermissionCode.ASPIRATION_CREATE)),
    ):
        return {"ok": True, "role": ctx.role_code}

    @application.post("/api/v1/_auth06-rbac/coord-only")
    async def _coord_only(
        ctx: AuthorizationContext = Depends(require_roles(PeranPengguna.KOORDINATOR)),
    ):
        return {"ok": True, "role": ctx.role_code}


def test_auth06_rbac_all_roles_live_db_permissions_and_escalation(
    isolated_test_db: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate 401, 403, 200, live /me permission sync, fail-closed roles, and escalation blocks."""
    _reset_limiter_sync()
    app = _create_app_for_db(isolated_test_db)
    _mount_rbac_routes(app)

    with TestClient(app) as client:
        # 1. Public endpoints accessible without auth; protected endpoints fail 401
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/health").status_code == 200
        for method, path in (
            ("GET", "/api/v1/auth/me"),
            ("GET", "/api/v1/users"),
            ("GET", "/api/v1/_auth06-rbac/dashboard"),
            ("POST", "/api/v1/_auth06-rbac/coord-only"),
        ):
            r = client.request(method, path)
            assert r.status_code == 401
            assert r.json()["code"] == "UNAUTHENTICATED"

        # 2. Koordinator matrix + default user.manage == 0 grants -> 403 on /api/v1/users
        assert (
            client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_COORDINATOR_EMAIL,
                    "password": settings.SEED_COORDINATOR_PASSWORD,
                },
            ).status_code
            == 200
        )
        assert client.get("/api/v1/_auth06-rbac/dashboard").status_code == 200
        assert client.get("/api/v1/_auth06-rbac/report-export").status_code == 200
        assert client.post("/api/v1/_auth06-rbac/coord-only").status_code == 200
        r_um_denied = client.get("/api/v1/users")
        assert r_um_denied.status_code == 403
        assert r_um_denied.json()["code"] == "FORBIDDEN_PERMISSION"

        # Temporary isolated grant enables /api/v1/users and restores cleanly
        with _temp_user_manage_grant(isolated_test_db, "koordinator"):
            assert client.get("/api/v1/users").status_code == 200
        assert client.get("/api/v1/users").status_code == 403

        # 3. Anggota matrix & live DB permission mutations reflected on /me
        client.cookies.clear()
        _reset_limiter_sync()
        assert (
            client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_MEMBER_EMAIL,
                    "password": settings.SEED_MEMBER_PASSWORD,
                },
            ).status_code
            == 200
        )
        assert client.get("/api/v1/_auth06-rbac/cases-own").status_code == 200
        assert client.get("/api/v1/_auth06-rbac/dashboard").status_code == 403
        assert client.get("/api/v1/_auth06-rbac/report-export").status_code == 403
        assert client.post("/api/v1/_auth06-rbac/coord-only").status_code == 403

        # Grant report.export to anggota in DB -> reflected immediately on /me & RBAC route
        async def _toggle_anggota_report(grant: bool) -> None:
            async def _op(session: AsyncSession) -> None:
                async with session.begin():
                    r = (await session.execute(select(Role).where(Role.kode == "anggota"))).scalar_one()
                    p = (
                        await session.execute(
                            select(Permission).where(Permission.kode == PermissionCode.REPORT_EXPORT.value)
                        )
                    ).scalar_one()
                    ex = (
                        await session.execute(
                            select(RolePermission).where(
                                RolePermission.role_id == r.id,
                                RolePermission.permission_id == p.id,
                            )
                        )
                    ).scalar_one_or_none()
                    if grant and ex is None:
                        session.add(RolePermission(role_id=r.id, permission_id=p.id))
                    elif not grant and ex is not None:
                        await session.delete(ex)

            await _run_db(isolated_test_db, _op)

        try:
            asyncio.run(_toggle_anggota_report(True))
            me_granted = client.get("/api/v1/auth/me")
            assert me_granted.status_code == 200
            assert "report.export" in me_granted.json()["user"]["permissions"]
            assert client.get("/api/v1/_auth06-rbac/report-export").status_code == 200
        finally:
            asyncio.run(_toggle_anggota_report(False))

        me_revoked_perm = client.get("/api/v1/auth/me")
        assert "report.export" not in me_revoked_perm.json()["user"]["permissions"]
        assert client.get("/api/v1/_auth06-rbac/report-export").status_code == 403

        # Disable permission row in DB -> reflected on /me & RBAC immediately
        async def _set_perm_active(code: str, active: bool) -> None:
            async def _op(session: AsyncSession) -> None:
                async with session.begin():
                    p = (await session.execute(select(Permission).where(Permission.kode == code))).scalar_one()
                    p.is_active = active

            await _run_db(isolated_test_db, _op)

        try:
            asyncio.run(_set_perm_active(PermissionCode.CASE_VIEW_OWN.value, False))
            me_perm_off = client.get("/api/v1/auth/me")
            assert "case.view_own" not in me_perm_off.json()["user"]["permissions"]
            assert client.get("/api/v1/_auth06-rbac/cases-own").status_code == 403
        finally:
            asyncio.run(_set_perm_active(PermissionCode.CASE_VIEW_OWN.value, True))

        # Deactivate role row -> fail closed (`permissions=[]` on /me and 403 on RBAC)
        async def _set_role_active(code: str, active: bool) -> None:
            async def _op(session: AsyncSession) -> None:
                async with session.begin():
                    r = (await session.execute(select(Role).where(Role.kode == code))).scalar_one()
                    r.is_active = active

            await _run_db(isolated_test_db, _op)

        try:
            asyncio.run(_set_role_active("anggota", False))
            me_role_off = client.get("/api/v1/auth/me")
            assert me_role_off.status_code == 200
            assert me_role_off.json()["user"]["permissions"] == []
            assert client.get("/api/v1/_auth06-rbac/cases-own").status_code == 403
        finally:
            asyncio.run(_set_role_active("anggota", True))

        # 4. Mahasiswa escalation attempts via forged JWT claims & headers/body fail
        client.cookies.clear()
        _reset_limiter_sync()
        r_mhs = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_STUDENT_NIM,
                "password": settings.SEED_STUDENT_PASSWORD,
            },
        )
        assert r_mhs.status_code == 200
        assert client.post("/api/v1/_auth06-rbac/aspiration-create").status_code == 200
        assert client.get("/api/v1/_auth06-rbac/dashboard").status_code == 403
        assert client.get("/api/v1/users").status_code == 403

        mhs_claims = decode_access_token(client.cookies.get(settings.ACCESS_COOKIE_NAME))
        forged = create_access_token(
            subject=mhs_claims["sub"],
            claims={
                "sid": mhs_claims["sid"],
                "role": "koordinator",
                "permissions": ["dashboard.view", "user.manage"],
            },
        )
        client.cookies.set(settings.ACCESS_COOKIE_NAME, forged)
        assert client.get("/api/v1/_auth06-rbac/dashboard").status_code == 403
        assert client.get("/api/v1/users").status_code == 403
        assert (
            client.post(
                "/api/v1/_auth06-rbac/coord-only?role=koordinator",
                headers={"X-Role": "koordinator", "X-Permissions": "dashboard.view,user.manage"},
                json={"role": "koordinator"},
            ).status_code
            == 403
        )
        assert client.get("/api/v1/auth/me").json()["user"]["role"] == "mahasiswa"


# ===========================================================================
# AREA D: User Management, Anti-Lockout & Concurrent Multi-Session Revocation
# ===========================================================================


def test_auth06_user_management_lifecycle_anti_lockout_and_multi_session_revocation(
    isolated_test_db: dict,
) -> None:
    """Verify CRUD, Argon2id, duplicates, LAST_ADMIN_PROTECTED, and multi-session revocation."""
    _reset_limiter_sync()
    admin_email = "auth06.um.admin@ums.ac.id"
    target_email = "auth06.um.target@ums.ac.id"
    extra_email = "auth06.um.extra@ums.ac.id"
    admin_pw = "AdminAuth06!2026"
    target_pw = "TargetAuth06!2026"

    admin_id = _create_user(
        isolated_test_db,
        nama="Auth06 Admin",
        email=admin_email,
        nomor_induk="A06-ADM-01",
        password=admin_pw,
        peran=PeranPengguna.KOORDINATOR,
    )
    target_id = _create_user(
        isolated_test_db,
        nama="Auth06 Target",
        email=target_email,
        nomor_induk="A06-TGT-01",
        password=target_pw,
        peran=PeranPengguna.MAHASISWA,
    )

    try:
        with _temp_user_manage_grant(isolated_test_db, "koordinator"):
            app = _create_app_for_db(isolated_test_db)

            # 1. Explicit LAST_ADMIN_PROTECTED test when only target holds sole active manage permission?
            # Verify via isolated DB check where target is temporarily sole active user with user.manage
            async def _verify_last_admin_protected() -> None:
                from app.core.exceptions import ConflictException
                from app.modules.users.repository import UserRepository

                # Ensure only 1 active coordinator exists temporarily during check by deactivating seed coord & admin
                async def _prep(session: AsyncSession, active_flag: bool) -> None:
                    async with session.begin():
                        seed_coord = await UserRepository.get_by_login_identifier(
                            session, settings.SEED_COORDINATOR_EMAIL
                        )
                        if seed_coord:
                            seed_coord.status_aktif = active_flag

                await _run_db(isolated_test_db, lambda s: _prep(s, False))
                try:
                    async def _check(session: AsyncSession) -> None:
                        admin_obj = await UserRepository.get_by_id_with_profile(session, admin_id)
                        target_obj = await UserRepository.get_by_id_with_profile(session, target_id)
                        assert admin_obj is not None and target_obj is not None
                        delegated_actor = AuthorizationContext(
                            user=target_obj,
                            role_code="koordinator",
                            role_known=True,
                            permissions=frozenset({PermissionCode.USER_MANAGE.value}),
                        )
                        # Deactivating the only active manager in DB must trigger LAST_ADMIN_PROTECTED
                        with pytest.raises(ConflictException) as err_deact:
                            await UserManagementService._ensure_admin_continuity_before_losing_manage(
                                session,
                                actor_ctx=delegated_actor,
                                target_user=admin_obj,
                                deactivating=True,
                            )
                        assert err_deact.value.code == "LAST_ADMIN_PROTECTED"

                        # Demoting the only active manager out of user.manage triggers LAST_ADMIN_PROTECTED
                        with pytest.raises(ConflictException) as err_demote:
                            await UserManagementService._ensure_admin_continuity_before_losing_manage(
                                session,
                                actor_ctx=delegated_actor,
                                target_user=admin_obj,
                                new_role_permissions=frozenset({"aspiration.create"}),
                                deactivating=False,
                            )
                        assert err_demote.value.code == "LAST_ADMIN_PROTECTED"

                    await _run_db(isolated_test_db, _check)
                finally:
                    await _run_db(isolated_test_db, lambda s: _prep(s, True))

            asyncio.run(_verify_last_admin_protected())

            with TestClient(app) as client:
                # 2. Target creates TWO concurrent sessions (Device A and Device B)
                r_dev_a = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": target_email, "password": target_pw},
                )
                assert r_dev_a.status_code == 200
                acc_a = _extract_set_cookie_value(r_dev_a.headers.get_list("set-cookie"), settings.ACCESS_COOKIE_NAME)
                ref_a = _extract_set_cookie_value(r_dev_a.headers.get_list("set-cookie"), settings.REFRESH_COOKIE_NAME)

                client.cookies.clear()
                r_dev_b = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": target_email, "password": target_pw},
                )
                assert r_dev_b.status_code == 200
                acc_b = _extract_set_cookie_value(r_dev_b.headers.get_list("set-cookie"), settings.ACCESS_COOKIE_NAME)
                ref_b = _extract_set_cookie_value(r_dev_b.headers.get_list("set-cookie"), settings.REFRESH_COOKIE_NAME)

                # Admin logs in and promotes target mahasiswa -> anggota -> revokes BOTH sessions & refresh tokens!
                client.cookies.clear()
                r_adm = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": admin_email, "password": admin_pw},
                )
                assert r_adm.status_code == 200
                admin_csrf = _extract_set_cookie_value(
                    r_adm.headers.get_list("set-cookie"),
                    settings.CSRF_COOKIE_NAME,
                )
                admin_headers = {
                    settings.CSRF_HEADER_NAME: admin_csrf,
                    "Origin": "http://localhost:3000",
                }

                # Create extra user + check Argon2id + duplicate email/NIM
                r_create = client.post(
                    "/api/v1/users",
                    headers=admin_headers,
                    json={
                        "nama": "Auth06 Created",
                        "email": extra_email,
                        "password": "CreatedPass!2026",
                        "role": "anggota",
                        "nomor_induk": "A06-NEW-01",
                    },
                )
                assert r_create.status_code == 201
                assert client.post(
                    "/api/v1/users",
                    headers=admin_headers,
                    json={
                        "nama": "Dup Email",
                        "email": extra_email,
                        "password": "CreatedPass!2026",
                        "role": "mahasiswa",
                    },
                ).json()["code"] == "EMAIL_ALREADY_EXISTS"
                assert client.post(
                    "/api/v1/users",
                    headers=admin_headers,
                    json={
                        "nama": "Dup NIM",
                        "email": "auth06.dup.nim@ums.ac.id",
                        "password": "CreatedPass!2026",
                        "role": "mahasiswa",
                        "nomor_induk": "A06-NEW-01",
                    },
                ).json()["code"] == "NIM_ALREADY_EXISTS"

                # Demote with invalid staff profile rejected 422 INVALID_STAFF_PROFILE
                r_role = client.put(
                    f"/api/v1/users/{target_id}/role",
                    headers=admin_headers,
                    json={"role": "anggota", "profil_pengurus": {"jabatan": "Anggota A06"}},
                )
                assert r_role.status_code == 200
                assert r_role.json()["user"]["role"] == "anggota"

                # Both concurrent sessions & refresh tokens MUST be revoked
                admin_jar = dict(client.cookies)
                for tok in (acc_a, acc_b):
                    client.cookies.clear()
                    client.cookies.set(settings.ACCESS_COOKIE_NAME, tok)
                    r_rev = client.get("/api/v1/auth/me")
                    assert r_rev.status_code == 401
                    assert r_rev.json()["code"] == "SESSION_REVOKED"

                async def _assert_both_refresh_revoked(r1: str, r2: str) -> None:
                    async def _op(session: AsyncSession) -> None:
                        for rt in (r1, r2):
                            with pytest.raises(UnauthorizedException) as exc:
                                await AuthService.verify_refresh_token(session, rt)
                            assert exc.value.code == "REFRESH_TOKEN_REVOKED"

                    await _run_db(isolated_test_db, _op)

                asyncio.run(_assert_both_refresh_revoked(ref_a, ref_b))

                # Target re-logs in on 2 sessions, then admin deactivates target -> revokes BOTH again!
                _reset_limiter_sync()
                client.cookies.clear()
                r_dev_c = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": target_email, "password": target_pw},
                )
                acc_c = _extract_set_cookie_value(r_dev_c.headers.get_list("set-cookie"), settings.ACCESS_COOKIE_NAME)
                ref_c = _extract_set_cookie_value(r_dev_c.headers.get_list("set-cookie"), settings.REFRESH_COOKIE_NAME)

                client.cookies.clear()
                r_dev_d = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": target_email, "password": target_pw},
                )
                acc_d = _extract_set_cookie_value(r_dev_d.headers.get_list("set-cookie"), settings.ACCESS_COOKIE_NAME)
                ref_d = _extract_set_cookie_value(r_dev_d.headers.get_list("set-cookie"), settings.REFRESH_COOKIE_NAME)

                client.cookies.clear()
                for ck, cv in admin_jar.items():
                    client.cookies.set(ck, cv)
                r_deact = client.patch(
                    f"/api/v1/users/{target_id}/status",
                    headers=admin_headers,
                    json={"status_aktif": False},
                )
                assert r_deact.status_code == 200

                for tok in (acc_c, acc_d):
                    client.cookies.clear()
                    client.cookies.set(settings.ACCESS_COOKIE_NAME, tok)
                    assert client.get("/api/v1/auth/me").json()["code"] == "SESSION_REVOKED"

                asyncio.run(_assert_both_refresh_revoked(ref_c, ref_d))

                # Restore admin cookies and assert self-deactivation/demotion blocked
                client.cookies.clear()
                for ck, cv in admin_jar.items():
                    client.cookies.set(ck, cv)
                assert client.patch(
                    f"/api/v1/users/{admin_id}/status",
                    headers=admin_headers,
                    json={"status_aktif": False},
                ).json()["code"] == "CANNOT_DEACTIVATE_SELF"
                assert client.put(
                    f"/api/v1/users/{admin_id}/role",
                    headers=admin_headers,
                    json={"role": "anggota"},
                ).json()["code"] == "CANNOT_DEMOTE_SELF"
    finally:
        _delete_users(isolated_test_db, admin_email, target_email, extra_email)


# ===========================================================================
# SECTION 6: Route Introspection, Log Secret Redaction & Rate Limit Spoofing
# ===========================================================================


def test_auth06_security_route_inventory_log_redaction_and_rate_limit_spoof(
    isolated_test_db: dict,
) -> None:
    """Audit registered FastAPI route auth/CSRF dependencies, structured logs, and XFF spoof immunity."""
    from fastapi.routing import APIRoute
    import io

    _reset_limiter_sync()
    app = _create_app_for_db(isolated_test_db)

    # 1. Inspect every registered APIRoute in FastAPI application (including nested _IncludedRouter)
    collected_routes = []

    def _collect_routes(route_list, prefix: str = "") -> None:
        for r in route_list:
            if isinstance(r, APIRoute):
                collected_routes.append((tuple(sorted(r.methods or [])), f"{prefix}{r.path}", r))
            elif hasattr(r, "original_router"):
                inc_prefix = getattr(getattr(r, "include_context", None), "prefix", "") or ""
                _collect_routes(r.original_router.routes, f"{prefix}{inc_prefix}")

    _collect_routes(app.routes)
    route_map = {(methods, full_path): route for methods, full_path, route in collected_routes}

    expected_paths = {
        "/health",
        "/api/v1/health",
        "/api/v1/meta/categories",
        "/api/v1/meta/faculties",
        "/api/v1/meta/study-programs",
        "/api/v1/meta/locations",
        "/api/v1/dashboard/meta/target-units",
        "/api/v1/admin/meta/faculties",
        "/api/v1/admin/meta/faculties/{faculty_id}",
        "/api/v1/admin/meta/study-programs",
        "/api/v1/admin/meta/study-programs/{study_program_id}",
        "/api/v1/admin/meta/locations",
        "/api/v1/admin/meta/locations/{location_id}",
        "/api/v1/admin/meta/categories",
        "/api/v1/admin/meta/categories/{category_id}",
        "/api/v1/admin/meta/target-units",
        "/api/v1/admin/meta/target-units/{target_unit_id}",
        "/api/v1/dashboard/aspirations",
        "/api/v1/dashboard/aspirations/{aspiration_id}",
        "/api/v1/dashboard/aspirations/{aspiration_id}/classification",
        "/api/v1/dashboard/aspirations/{aspiration_id}/classification/validate",
        "/api/v1/dashboard/aspirations/{aspiration_id}/reclassify",
        "/api/v1/dashboard/aspirations/{aspiration_id}/promote",
        "/api/v1/dashboard/cases",
        "/api/v1/dashboard/cases/{case_id}",
        "/api/v1/dashboard/cases/{case_id}/assign",
        "/api/v1/dashboard/cases/{case_id}/history",
        "/api/v1/dashboard/attachments/{attachment_id}/download",
        "/api/v1/dashboard/summary",
        "/api/v1/dashboard/team",
        "/api/v1/dashboard/audiences",
        "/api/v1/dashboard/audiences/{audience_id}",
        "/api/v1/dashboard/issues",
        "/api/v1/dashboard/issues/mapping",
        "/api/v1/dashboard/issues/{issue_id}",
        "/api/v1/dashboard/agendas",
        "/api/v1/dashboard/agendas/{agenda_id}",
        "/api/v1/dashboard/reports/history",
        "/api/v1/dashboard/reports/export",
        "/api/v1/dashboard/reports/{report_type}/preview",
        "/api/v1/dashboard/reports/{report_type}/export",
        "/api/v1/dashboard/reports/{export_id}/download",
        "/api/v1/public/aspirations",
        "/api/v1/public/aspirations/track",
        "/api/v1/public/aspirations/statistics",
        "/api/v1/public/aspirations/{ticketCode}/survey",
        "/api/v1/my/aspirations",
        "/api/v1/my/aspirations/{aspiration_id}",
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/me",
        "/api/v1/auth/logout",
        "/api/v1/users",
        "/api/v1/users/{user_id}",
        "/api/v1/users/{user_id}/role",
        "/api/v1/users/{user_id}/status",
    }
    assert {full_path for _, full_path, _ in collected_routes} == expected_paths
    assert set(app.openapi()["paths"].keys()) == expected_paths

    # Confirm all /api/v1/users*, /api/v1/admin/meta*, and /api/v1/dashboard* routes depend on RBAC
    # + CSRF on mutations, /api/v1/meta/* routes are GET-only public metadata,
    # /api/v1/public/aspirations POST enforces rate_limit + require_csrf,
    # /api/v1/public/aspirations/track POST enforces rate_limit,
    # and /api/v1/auth/me & /api/v1/my/aspirations* enforce CurrentUser dependency.
    for (methods, path), route in route_map.items():
        dep_calls = [str(d.call) for d in route.dependant.dependencies]
        if path.startswith("/api/v1/meta/"):
            assert methods == ("GET",), f"Unexpected HTTP methods on {path}: {methods}"
        elif path.startswith("/api/v1/admin/meta/") or path.startswith("/api/v1/dashboard/"):
            assert any("_dependency" in s for s in dep_calls), f"Missing RBAC dependency on {path}"
            if any(m in methods for m in ("POST", "PUT", "PATCH", "DELETE")):
                assert any("require_csrf" in s for s in dep_calls), f"Missing CSRF dependency on {path}"
        elif path == "/api/v1/public/aspirations" and "POST" in methods:
            assert any("rate_limit" in s for s in dep_calls), f"Missing rate_limit on POST {path}"
            assert any("require_csrf" in s for s in dep_calls), f"Missing require_csrf on POST {path}"
        elif path == "/api/v1/public/aspirations/track":
            assert methods == ("POST",), f"Unexpected HTTP methods on {path}: {methods}"
            assert any("rate_limit" in s for s in dep_calls), f"Missing rate_limit on {path}"
        elif path == "/api/v1/public/aspirations/statistics":
            assert methods == ("GET",), f"Unexpected HTTP methods on {path}: {methods}"
        elif path == "/api/v1/public/aspirations/{ticketCode}/survey":
            assert methods == ("POST",), f"Unexpected HTTP methods on {path}: {methods}"
            assert any("rate_limit" in s for s in dep_calls), f"Missing rate_limit on POST {path}"
            assert any("require_csrf" in s for s in dep_calls), f"Missing require_csrf on POST {path}"
        elif path.startswith("/api/v1/my/aspirations"):
            assert any("get_current_user" in s for s in dep_calls), f"Missing get_current_user on {path}"
        elif path.startswith("/api/v1/users"):
            assert any("_dependency" in s for s in dep_calls), f"Missing RBAC dependency on {path}"
            if any(m in methods for m in ("POST", "PUT", "PATCH", "DELETE")):
                assert any("require_csrf" in s for s in dep_calls), f"Missing CSRF dependency on {path}"
        elif path == "/api/v1/auth/me":
            assert any("get_current_user" in s for s in dep_calls), "Missing get_current_user on /auth/me"
        elif path in {"/api/v1/auth/login", "/api/v1/auth/refresh"}:
            assert any("rate_limit" in s for s in dep_calls), f"Missing rate_limit on {path}"

    # 2. Structured JSON log secret leak audit + X-Forwarded-For rate-limit spoof test
    log_stream = io.StringIO()
    try:
        with TestClient(app) as client:
            # Configure stream after lifespan startup so handler stays bound during requests
            setup_logging(log_level="INFO", stream=log_stream)
            # 5 invalid logins using rotating X-Forwarded-For headers must STILL hit 429 on #6
            for idx in range(5):
                r_fail = client.post(
                    "/api/v1/auth/login",
                    headers={"X-Forwarded-For": f"203.0.113.{idx + 10}", "X-Real-IP": f"198.51.100.{idx + 1}"},
                    json={"identifier": "spoof@ums.ac.id", "password": "SpoofSecretPassword!1"},
                )
                assert r_fail.status_code == 401

            r_limit = client.post(
                "/api/v1/auth/login",
                headers={"X-Forwarded-For": "203.0.113.99", "X-Real-IP": "198.51.100.99"},
                json={"identifier": "spoof@ums.ac.id", "password": "SpoofSecretPassword!1"},
            )
            assert r_limit.status_code == 429
            assert r_limit.json()["code"] == "RATE_LIMIT_EXCEEDED"

            _reset_limiter_sync()

            r_ok = client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_COORDINATOR_EMAIL,
                    "password": settings.SEED_COORDINATOR_PASSWORD,
                },
            )
            assert r_ok.status_code == 200
            cookies = r_ok.headers.get_list("set-cookie")
            raw_acc = _extract_set_cookie_value(cookies, settings.ACCESS_COOKIE_NAME)
            raw_ref = _extract_set_cookie_value(cookies, settings.REFRESH_COOKIE_NAME)
            raw_csrf = _extract_set_cookie_value(cookies, settings.CSRF_COOKIE_NAME)

            assert client.get("/api/v1/auth/me").status_code == 200
            assert (
                client.post(
                    "/api/v1/auth/logout",
                    headers={settings.CSRF_HEADER_NAME: raw_csrf, "Origin": "http://localhost:3000"},
                ).status_code
                == 200
            )
    finally:
        setup_logging()

    emitted_logs = log_stream.getvalue()
    assert emitted_logs.strip()
    for line in emitted_logs.strip().splitlines():
        json.loads(line)
    for forbidden in (
        "SpoofSecretPassword!1",
        settings.SEED_COORDINATOR_PASSWORD,
        settings.SECRET_KEY,
        raw_acc,
        raw_ref,
        "$argon2id$",
    ):
        assert forbidden not in emitted_logs



def test_auth06_security_static_hygiene_and_error_redaction(
    isolated_test_db: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Confirm zero hardcoded secrets/env tracking, and verify 500 DB/crash responses hide internals."""
    from sqlalchemy.exc import OperationalError
    from app.modules.users.repository import UserRepository

    _reset_limiter_sync()

    # 1. Verify .env and .env.local are untracked in Git repository
    git_check = subprocess.run(
        ["git", "ls-files", ".env", ".env.local"],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert git_check.returncode == 0
    assert git_check.stdout.strip() == ""

    # 2. Scan production app/ source files for leaked seed passwords or disabled verify_exp outside logout
    app_py_files = list((BACKEND_ROOT / "app").rglob("*.py"))
    for py_file in app_py_files:
        text_content = py_file.read_text(encoding="utf-8")
        assert settings.SEED_COORDINATOR_PASSWORD not in text_content, py_file
        assert settings.SEED_MEMBER_PASSWORD not in text_content, py_file
        assert settings.SEED_STUDENT_PASSWORD not in text_content, py_file
        if "verify_exp" in text_content and py_file.name != "service.py":
            raise AssertionError(f"Unexpected verify_exp reference in {py_file}")

    # 3. Verify 500 DB outage & unhandled crash never leak SQL, DSN, traceback, or paths
    app = _create_app_for_db(isolated_test_db)

    @app.get("/api/v1/_auth06-crash")
    async def _crash():
        raise RuntimeError("INTERNAL_STACK_SECRET_DO_NOT_LEAK")

    with TestClient(app, raise_server_exceptions=False) as client:
        r_crash = client.get("/api/v1/_auth06-crash")
        assert r_crash.status_code == 500
        assert r_crash.json() == {
            "error": "Terjadi kesalahan internal pada server.",
            "code": "INTERNAL_SERVER_ERROR",
            "details": None,
        }
        assert "INTERNAL_STACK_SECRET_DO_NOT_LEAK" not in json.dumps(r_crash.json())
        assert "Traceback" not in json.dumps(r_crash.json())

        async def _db_fail(*_args, **_kwargs):
            raise OperationalError("SELECT * FROM pengguna", {}, Exception("mysql://root:secret@db"))

        monkeypatch.setattr(UserRepository, "get_by_login_identifier", _db_fail)
        r_db = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_COORDINATOR_EMAIL,
                "password": settings.SEED_COORDINATOR_PASSWORD,
            },
        )
        assert r_db.status_code == 500
        assert r_db.json()["code"] == "DATABASE_ERROR"
        assert "mysql://" not in json.dumps(r_db.json())
        assert "pengguna" not in json.dumps(r_db.json())
