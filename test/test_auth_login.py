import asyncio
from datetime import datetime, timezone
import json

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rate_limiter import default_rate_limiter
from app.core.security import decode_access_token, hash_password
from app.main import create_app
from app.models import Pengguna, PeranPengguna, SesiPengguna
import app.models.session as db_session_mod
from app.modules.auth.repository import hash_refresh_token
from app.modules.users.repository import UserRepository

pytestmark = pytest.mark.usefixtures("seeded_test_db")


def _reset_limiter_sync() -> None:
    asyncio.run(default_rate_limiter.reset())


async def _run_isolated_db(coro_fn):
    """Execute DB test operations against the centralized isolated test DB."""
    async with db_session_mod.AsyncSessionLocal() as session:
        return await coro_fn(session)


def _create_temp_user(
    *,
    email: str,
    nomor_induk: str,
    password: str,
    status_aktif: bool = True,
    deleted_at: datetime | None = None,
) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(Pengguna).where(Pengguna.email == email))
            session.add(
                Pengguna(
                    nama="Akun Uji Sementara",
                    email=email,
                    kata_sandi=hash_password(password),
                    peran=PeranPengguna.MAHASISWA,
                    nomor_induk=nomor_induk,
                    status_aktif=status_aktif,
                    deleted_at=deleted_at,
                )
            )

    asyncio.run(_run_isolated_db(_op))


def _delete_temp_user(email: str) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(Pengguna).where(Pengguna.email == email))

    asyncio.run(_run_isolated_db(_op))


def _get_set_cookie_headers(response) -> list[str]:
    return response.headers.get_list("set-cookie")


def test_login_success_uses_httponly_cookies_without_body_tokens() -> None:
    """Verify email/NIM logins issue HttpOnly access/refresh cookies and return no tokens in JSON."""
    _reset_limiter_sync()
    application = create_app()

    with TestClient(application) as client:
        # 1. Coordinator login via email with rememberMe=True
        res_coord = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_COORDINATOR_EMAIL,
                "password": settings.SEED_COORDINATOR_PASSWORD,
                "rememberMe": True,
            },
        )
        assert res_coord.status_code == 200
        body_coord = res_coord.json()
        assert set(body_coord.keys()) == {"user", "message"}
        assert body_coord["message"] == "Login berhasil."
        assert "access_token" not in body_coord
        assert "refresh_token" not in body_coord

        user_coord = body_coord["user"]
        assert user_coord["email"] == settings.SEED_COORDINATOR_EMAIL
        assert user_coord["role"] == "koordinator"
        assert user_coord["nomor_induk"] == settings.SEED_COORDINATOR_NIM
        assert user_coord["status_aktif"] is True
        assert user_coord["komisi"] == "Komisi I (Advokasi & Pengawasan)"
        assert user_coord["jabatan"] is not None
        assert "dashboard.view" in user_coord["permissions"]
        assert "aspiration.view" in user_coord["permissions"]
        assert "user.manage" not in user_coord["permissions"]

        serialized_coord = json.dumps(body_coord)
        assert "kata_sandi" not in serialized_coord
        assert "$argon2id$" not in serialized_coord
        assert settings.SECRET_KEY not in serialized_coord
        assert settings.SEED_COORDINATOR_PASSWORD not in serialized_coord

        set_cookies = _get_set_cookie_headers(res_coord)
        access_hdr = next(c for c in set_cookies if c.startswith(f"{settings.ACCESS_COOKIE_NAME}="))
        refresh_hdr = next(c for c in set_cookies if c.startswith(f"{settings.REFRESH_COOKIE_NAME}="))
        csrf_hdr = next(c for c in set_cookies if c.startswith(f"{settings.CSRF_COOKIE_NAME}="))

        assert "HttpOnly" in access_hdr
        assert f"Path={settings.ACCESS_COOKIE_PATH}" in access_hdr
        assert f"Max-Age={settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60}" in access_hdr

        assert "HttpOnly" in refresh_hdr
        assert f"Path={settings.REFRESH_COOKIE_PATH}" in refresh_hdr
        assert f"Max-Age={settings.REMEMBER_REFRESH_TOKEN_EXPIRE_DAYS * 86400}" in refresh_hdr

        assert "HttpOnly" not in csrf_hdr
        assert f"Path={settings.CSRF_COOKIE_PATH}" in csrf_hdr

        raw_access = res_coord.cookies.get(settings.ACCESS_COOKIE_NAME)
        raw_refresh = refresh_hdr.split(";", 1)[0].split("=", 1)[1]
        assert raw_access is not None
        assert raw_refresh

        decoded = decode_access_token(raw_access)
        assert decoded["sub"] == str(user_coord["id"])
        assert decoded["role"] == "koordinator"
        assert isinstance(decoded.get("sid"), str)
        assert decoded["exp"] > decoded["iat"]
        assert "jti" in decoded
        assert "password" not in decoded
        assert "kata_sandi" not in decoded

        # Verify refresh token is persisted strictly as SHA-256 hash in sesi_pengguna
        async def _check_db_session(session: AsyncSession) -> None:
            sesi = (
                await session.execute(
                    select(SesiPengguna).where(SesiPengguna.session_id == decoded["sid"])
                )
            ).scalar_one()
            assert sesi.pengguna_id == user_coord["id"]
            assert sesi.remember_me is True
            assert sesi.revoked_at is None
            assert sesi.refresh_token_hash == hash_refresh_token(raw_refresh)
            assert sesi.refresh_token_hash != raw_refresh

        asyncio.run(_run_isolated_db(_check_db_session))

        # 2. Commission Member login via lowercase NIM (rememberMe=False)
        res_member = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": f"  {settings.SEED_MEMBER_NIM.lower()}  ",
                "password": settings.SEED_MEMBER_PASSWORD,
                "rememberMe": False,
            },
        )
        assert res_member.status_code == 200
        body_member = res_member.json()
        assert set(body_member.keys()) == {"user", "message"}
        assert body_member["user"]["role"] == "anggota"
        assert body_member["user"]["email"] == settings.SEED_MEMBER_EMAIL
        assert body_member["user"]["permissions"] == [
            "aspiration.create",
            "aspiration.update",
            "case.view_own",
        ]

        member_cookies = _get_set_cookie_headers(res_member)
        member_refresh_hdr = next(
            c for c in member_cookies if c.startswith(f"{settings.REFRESH_COOKIE_NAME}=")
        )
        assert f"Max-Age={settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400}" in member_refresh_hdr

        # 3. Student login via NIM
        res_student = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_STUDENT_NIM,
                "password": settings.SEED_STUDENT_PASSWORD,
            },
        )
        assert res_student.status_code == 200
        body_student = res_student.json()
        assert body_student["user"]["role"] == "mahasiswa"
        assert body_student["user"]["jabatan"] is None
        assert body_student["user"]["permissions"] == ["aspiration.create"]


def test_login_rejects_wrong_password_unknown_and_deleted_user_identically() -> None:
    """Wrong password, unknown user, and soft-deleted user must return identical 401 errors."""
    _reset_limiter_sync()
    deleted_email = "deleted.test.auth@ums.ac.id"
    _create_temp_user(
        email=deleted_email,
        nomor_induk="L200238881",
        password="DeletedUser!2026",
        status_aktif=True,
        deleted_at=datetime.now(timezone.utc),
    )

    try:
        application = create_app()
        with TestClient(application) as client:
            res_wrong_pw = client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_COORDINATOR_EMAIL,
                    "password": "WrongPassword123!",
                },
            )
            res_unknown = client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": "tidak.terdaftar@ums.ac.id",
                    "password": "WrongPassword123!",
                },
            )
            res_deleted = client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": deleted_email,
                    "password": "DeletedUser!2026",
                },
            )

        assert res_wrong_pw.status_code == 401
        assert res_unknown.status_code == 401
        assert res_deleted.status_code == 401

        expected_error = {
            "error": "NIM/Email atau kata sandi tidak valid.",
            "code": "INVALID_CREDENTIALS",
            "details": None,
        }
        assert res_wrong_pw.json() == expected_error
        assert res_unknown.json() == expected_error
        assert res_deleted.json() == expected_error
    finally:
        _delete_temp_user(deleted_email)


def test_login_validation_failures_empty_and_malformed_requests() -> None:
    """Empty identifier, empty password, short password, and malformed JSON fail with 422."""
    _reset_limiter_sync()
    application = create_app()

    with TestClient(application) as client:
        r_empty_id = client.post(
            "/api/v1/auth/login",
            json={"identifier": "   ", "password": "ValidPassword1!"},
        )
        assert r_empty_id.status_code == 422
        assert r_empty_id.json()["code"] == "VALIDATION_ERROR"
        assert any(d["field"] == "identifier" for d in r_empty_id.json()["details"])

        r_empty_pw = client.post(
            "/api/v1/auth/login",
            json={"identifier": settings.SEED_COORDINATOR_EMAIL, "password": "      "},
        )
        assert r_empty_pw.status_code == 422
        assert r_empty_pw.json()["code"] == "VALIDATION_ERROR"
        assert any(d["field"] == "password" for d in r_empty_pw.json()["details"])

        r_short_pw = client.post(
            "/api/v1/auth/login",
            json={"identifier": settings.SEED_COORDINATOR_EMAIL, "password": "123"},
        )
        assert r_short_pw.status_code == 422
        assert r_short_pw.json()["code"] == "VALIDATION_ERROR"

        r_missing = client.post("/api/v1/auth/login", json={})
        assert r_missing.status_code == 422
        assert r_missing.json()["code"] == "VALIDATION_ERROR"

        r_malformed = client.post(
            "/api/v1/auth/login",
            content="{not-valid-json",
            headers={"Content-Type": "application/json"},
        )
        assert r_malformed.status_code == 422
        assert r_malformed.json()["code"] == "VALIDATION_ERROR"


def test_login_inactive_account_blocked_only_after_password_check() -> None:
    """Inactive account rejects valid password with 403 and wrong password with 401."""
    _reset_limiter_sync()
    inactive_email = "inactive.test.auth@ums.ac.id"
    inactive_pw = "InactivePass!2026"
    _create_temp_user(
        email=inactive_email,
        nomor_induk="L200238882",
        password=inactive_pw,
        status_aktif=False,
    )

    try:
        application = create_app()
        with TestClient(application) as client:
            r_wrong = client.post(
                "/api/v1/auth/login",
                json={"identifier": inactive_email, "password": "WrongPassword!99"},
            )
            assert r_wrong.status_code == 401
            assert r_wrong.json()["code"] == "INVALID_CREDENTIALS"

            r_inactive = client.post(
                "/api/v1/auth/login",
                json={"identifier": inactive_email, "password": inactive_pw},
            )
            assert r_inactive.status_code == 403
            assert r_inactive.json() == {
                "error": "Akun Anda berstatus non-aktif. Hubungi Sekretariat DPM UMS.",
                "code": "ACCOUNT_INACTIVE",
                "details": None,
            }
            assert "set-cookie" not in r_inactive.headers
    finally:
        _delete_temp_user(inactive_email)


def test_login_database_unavailable_handled_safely(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Database failures during login return 500 DATABASE_ERROR without leaking internals."""
    _reset_limiter_sync()

    async def _db_down(*_args, **_kwargs):
        raise OperationalError(
            "SELECT * FROM pengguna",
            {},
            Exception("mysql://root:hidden_secret@localhost:3306/db_pengaduan_aspirasi down"),
        )

    monkeypatch.setattr(UserRepository, "get_by_login_identifier", _db_down)

    application = create_app()
    with TestClient(application, raise_server_exceptions=False) as client:
        res = client.post(
            "/api/v1/auth/login",
            json={
                "identifier": settings.SEED_COORDINATOR_EMAIL,
                "password": settings.SEED_COORDINATOR_PASSWORD,
            },
        )

    assert res.status_code == 500
    body = res.json()
    assert body == {
        "error": "Terjadi kesalahan pada transaksi basis data.",
        "code": "DATABASE_ERROR",
        "details": None,
    }
    raw = json.dumps(body)
    assert "hidden_secret" not in raw
    assert "mysql://" not in raw
    assert "pengguna" not in raw


def test_login_rate_limit_and_registered_auth_routes() -> None:
    """Enforce strict login rate limit (5/minute) and verify /me & /logout routes are mounted."""
    _reset_limiter_sync()
    application = create_app()

    with TestClient(application) as client:
        for _ in range(5):
            r = client.post(
                "/api/v1/auth/login",
                json={"identifier": "rate.limit@ums.ac.id", "password": "WrongPassword1!"},
            )
            assert r.status_code == 401

        r_blocked = client.post(
            "/api/v1/auth/login",
            json={"identifier": "rate.limit@ums.ac.id", "password": "WrongPassword1!"},
        )
        assert r_blocked.status_code == 429
        assert "Retry-After" in r_blocked.headers
        assert r_blocked.json()["code"] == "RATE_LIMIT_EXCEEDED"
        assert r_blocked.json()["details"]["scope"] == "auth_login"

        _reset_limiter_sync()

        assert client.get("/api/v1/auth/me").status_code == 401
        assert client.post("/api/v1/auth/logout").status_code == 200
