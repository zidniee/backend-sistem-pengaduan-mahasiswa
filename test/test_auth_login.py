import asyncio
from datetime import datetime, timezone
import json

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.core.rate_limiter import default_rate_limiter
from app.core.security import decode_access_token, hash_password
from app.main import create_app
from app.models import AsyncSessionLocal, Pengguna, PeranPengguna, engine
from app.modules.users.repository import UserRepository


def _reset_limiter_sync() -> None:
    asyncio.run(default_rate_limiter.reset())


def _create_temp_user(
    *,
    email: str,
    nomor_induk: str,
    password: str,
    status_aktif: bool = True,
    deleted_at: datetime | None = None,
) -> None:
    async def _run() -> None:
        try:
            async with AsyncSessionLocal() as session:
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
        finally:
            await engine.dispose()

    asyncio.run(_run())


def _delete_temp_user(email: str) -> None:
    async def _run() -> None:
        try:
            async with AsyncSessionLocal() as session:
                async with session.begin():
                    await session.execute(delete(Pengguna).where(Pengguna.email == email))
        finally:
            await engine.dispose()

    asyncio.run(_run())


def test_login_success_email_and_nim_and_jwt_verification() -> None:
    """Verify valid email and NIM logins return sanitized user + verifiable JWT + HttpOnly cookie."""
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
        assert body_coord["token_type"] == "bearer"
        assert body_coord["expires_in"] == settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        assert body_coord["message"] == "Login berhasil."

        user_coord = body_coord["user"]
        assert user_coord["email"] == settings.SEED_COORDINATOR_EMAIL
        assert user_coord["role"] == "koordinator"
        assert user_coord["nomor_induk"] == settings.SEED_COORDINATOR_NIM
        assert user_coord["status_aktif"] is True
        assert user_coord["komisi"] == "Komisi I (Advokasi & Pengawasan)"
        assert user_coord["jabatan"] is not None

        # Never leak secrets or password hashes
        serialized_coord = json.dumps(body_coord)
        assert "kata_sandi" not in serialized_coord
        assert "$argon2id$" not in serialized_coord
        assert settings.SECRET_KEY not in serialized_coord
        assert settings.SEED_COORDINATOR_PASSWORD not in serialized_coord

        # HttpOnly cookie set
        set_cookie_hdr = res_coord.headers.get("set-cookie", "")
        assert "dpm_ums_session=" in set_cookie_hdr
        assert "HttpOnly" in set_cookie_hdr
        assert "SameSite=lax" in set_cookie_hdr.lower() or "samesite=lax" in set_cookie_hdr.lower()
        assert f"Max-Age={body_coord['expires_in']}" in set_cookie_hdr

        # Decode and validate issued JWT using security.py primitive
        decoded = decode_access_token(body_coord["access_token"])
        assert decoded["sub"] == str(user_coord["id"])
        assert decoded["role"] == "koordinator"
        assert decoded["exp"] > decoded["iat"]
        assert "jti" in decoded
        assert "password" not in decoded
        assert "kata_sandi" not in decoded

        # 2. Commission Member login via lowercase NIM (case-insensitive)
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
        assert body_member["user"]["role"] == "anggota"
        assert body_member["user"]["email"] == settings.SEED_MEMBER_EMAIL
        decoded_member = decode_access_token(body_member["access_token"])
        assert decoded_member["role"] == "anggota"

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
        decoded_student = decode_access_token(body_student["access_token"])
        assert decoded_student["role"] == "mahasiswa"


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
        # Empty identifier
        r_empty_id = client.post(
            "/api/v1/auth/login",
            json={"identifier": "   ", "password": "ValidPassword1!"},
        )
        assert r_empty_id.status_code == 422
        assert r_empty_id.json()["code"] == "VALIDATION_ERROR"
        assert any(d["field"] == "identifier" for d in r_empty_id.json()["details"])

        # Empty / whitespace password
        r_empty_pw = client.post(
            "/api/v1/auth/login",
            json={"identifier": settings.SEED_COORDINATOR_EMAIL, "password": "      "},
        )
        assert r_empty_pw.status_code == 422
        assert r_empty_pw.json()["code"] == "VALIDATION_ERROR"
        assert any(d["field"] == "password" for d in r_empty_pw.json()["details"])

        # Password shorter than 6 characters
        r_short_pw = client.post(
            "/api/v1/auth/login",
            json={"identifier": settings.SEED_COORDINATOR_EMAIL, "password": "123"},
        )
        assert r_short_pw.status_code == 422
        assert r_short_pw.json()["code"] == "VALIDATION_ERROR"

        # Invalid body types / missing keys
        r_missing = client.post("/api/v1/auth/login", json={})
        assert r_missing.status_code == 422
        assert r_missing.json()["code"] == "VALIDATION_ERROR"

        # Malformed raw JSON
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
            # Wrong password on inactive user must still return 401 (no status enumeration)
            r_wrong = client.post(
                "/api/v1/auth/login",
                json={"identifier": inactive_email, "password": "WrongPassword!99"},
            )
            assert r_wrong.status_code == 401
            assert r_wrong.json()["code"] == "INVALID_CREDENTIALS"

            # Correct password on inactive user returns 403 ACCOUNT_INACTIVE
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


def test_login_rate_limit_and_out_of_scope_routes() -> None:
    """Enforce strict login rate limit (5/minute) and verify /me and /logout remain unimplemented."""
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

        # Reset limiter so subsequent checks are unaffected
        _reset_limiter_sync()

        assert client.get("/api/v1/auth/me").status_code == 404
        assert client.post("/api/v1/auth/logout").status_code == 404
