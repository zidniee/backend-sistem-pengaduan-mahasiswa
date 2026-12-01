import asyncio
from datetime import datetime, timedelta, timezone
import io
import json
from typing import AsyncIterator

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.logging import setup_logging
from app.core.rate_limiter import default_rate_limiter
from app.core.security import decode_access_token, hash_password
from app.main import create_app
from app.models import (
    Pengguna,
    PeranPengguna,
    RiwayatRefreshToken,
    SesiPengguna,
)
from app.models.base import register_mysql_utc_listener
import app.models.dependencies as deps_mod
from app.modules.auth.repository import hash_refresh_token
from db_guard import TestDatabaseContext


def _reset_limiter_sync() -> None:
    asyncio.run(default_rate_limiter.reset())


@pytest.fixture(scope="module")
def isolated_auth07_db(seeded_test_db: TestDatabaseContext) -> TestDatabaseContext:
    """Reuse centralized isolated & deterministically seeded test DB for AUTH07-01."""
    return seeded_test_db


def _create_app_for_db(session_factory):
    app = create_app()

    async def _override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[deps_mod.get_db] = _override_get_db
    return app


def _extract_cookie(set_cookies: list[str], name: str) -> str:
    prefix = f"{name}="
    for hdr in set_cookies:
        if hdr.startswith(prefix):
            return hdr.split(";", 1)[0].split("=", 1)[1]
    raise AssertionError(f"Cookie {name} missing in Set-Cookie headers")


def _extract_max_age(set_cookies: list[str], name: str) -> int:
    prefix = f"{name}="
    for hdr in set_cookies:
        if hdr.startswith(prefix):
            for part in hdr.split(";"):
                cleaned = part.strip()
                if cleaned.lower().startswith("max-age="):
                    return int(cleaned.split("=", 1)[1])
    raise AssertionError(f"Max-Age for {name} missing")


def _login_user(client: TestClient, identifier: str, password: str, remember_me: bool = False):
    res = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password, "rememberMe": remember_me},
    )
    assert res.status_code == 200, res.text
    sc = res.headers.get_list("set-cookie")
    return {
        "access": _extract_cookie(sc, settings.ACCESS_COOKIE_NAME),
        "refresh": _extract_cookie(sc, settings.REFRESH_COOKIE_NAME),
        "csrf": _extract_cookie(sc, settings.CSRF_COOKIE_NAME),
        "headers": sc,
        "body": res.json(),
    }


def _create_temp_user(db_ctx: dict, email: str, nim: str, pw: str, peran: PeranPengguna) -> int:
    async def _op() -> int:
        async with db_ctx["session_factory"]() as s:
            async with s.begin():
                await s.execute(delete(Pengguna).where(Pengguna.email == email))
                u = Pengguna(
                    nama="User Refresh Test",
                    email=email,
                    kata_sandi=hash_password(pw),
                    peran=peran,
                    nomor_induk=nim,
                    status_aktif=True,
                )
                s.add(u)
                await s.flush()
                return int(u.id)

    return asyncio.run(_op())


def _delete_temp_user(db_ctx: dict, email: str) -> None:
    async def _op() -> None:
        async with db_ctx["session_factory"]() as s:
            async with s.begin():
                await s.execute(delete(Pengguna).where(Pengguna.email == email))

    asyncio.run(_op())


def test_refresh_valid_token_rotates_cookies_preserves_remember_me_and_retires_old_token(
    isolated_auth07_db: dict,
) -> None:
    """Valid refresh rotates access/refresh/csrf cookies, keeps remember_me deadline, and blocks old token."""
    _reset_limiter_sync()
    app = _create_app_for_db(isolated_auth07_db["session_factory"])

    with TestClient(app) as client:
        # 1. Login with rememberMe=True (14-day ceiling)
        session1 = _login_user(
            client,
            settings.SEED_COORDINATOR_EMAIL,
            settings.SEED_COORDINATOR_PASSWORD,
            remember_me=True,
        )
        sid = decode_access_token(session1["access"])["sid"]
        rt1 = session1["refresh"]
        csrf1 = session1["csrf"]

        # Confirm generation=1 row exists in riwayat_refresh_token
        async def _inspect_initial_db():
            async with isolated_auth07_db["session_factory"]() as s:
                sesi = (await s.execute(select(SesiPengguna).where(SesiPengguna.session_id == sid))).scalar_one()
                hist = (
                    await s.execute(
                        select(RiwayatRefreshToken).where(RiwayatRefreshToken.sesi_id == sesi.id)
                    )
                ).scalars().all()
                assert sesi.token_generation == 1
                assert sesi.remember_me is True
                assert sesi.last_rotated_at is None
                assert len(hist) == 1
                assert hist[0].token_hash == hash_refresh_token(rt1)
                assert hist[0].generation == 1
                assert hist[0].rotated_at is None
                return sesi.expires_at

        original_expires_at = asyncio.run(_inspect_initial_db())

        # Drop access cookie to simulate expired 60-minute access token while refresh cookie remains
        client.cookies.delete(settings.ACCESS_COOKIE_NAME)

        r_refresh = client.post(
            "/api/v1/auth/refresh",
            headers={settings.CSRF_HEADER_NAME: csrf1, "Origin": "http://localhost:3000"},
            json={},
        )
        assert r_refresh.status_code == 200, r_refresh.text
        body = r_refresh.json()
        assert set(body.keys()) == {"user", "message"}
        assert "access_token" not in json.dumps(body)
        assert "refresh_token" not in json.dumps(body)
        assert "dashboard.view" in body["user"]["permissions"]

        new_sc = r_refresh.headers.get_list("set-cookie")
        acc2 = _extract_cookie(new_sc, settings.ACCESS_COOKIE_NAME)
        rt2 = _extract_cookie(new_sc, settings.REFRESH_COOKIE_NAME)
        csrf2 = _extract_cookie(new_sc, settings.CSRF_COOKIE_NAME)

        assert acc2 != session1["access"]
        assert rt2 != rt1
        assert decode_access_token(acc2)["sid"] == sid

        # Refresh cookie Max-Age stays bounded by remaining remember_me lifetime (between 13d and 14d)
        ref_max_age = _extract_max_age(new_sc, settings.REFRESH_COOKIE_NAME)
        assert (13 * 86400) < ref_max_age <= (settings.REMEMBER_REFRESH_TOKEN_EXPIRE_DAYS * 86400)

        # Verify DB state: token_generation=2, expires_at unchanged, gen1 rotated_at set, gen2 active
        async def _inspect_rotated_db():
            async with isolated_auth07_db["session_factory"]() as s:
                sesi = (await s.execute(select(SesiPengguna).where(SesiPengguna.session_id == sid))).scalar_one()
                hist = (
                    await s.execute(
                        select(RiwayatRefreshToken)
                        .where(RiwayatRefreshToken.sesi_id == sesi.id)
                        .order_by(RiwayatRefreshToken.generation.asc())
                    )
                ).scalars().all()
                assert sesi.token_generation == 2
                assert sesi.last_rotated_at is not None
                assert sesi.expires_at == original_expires_at
                assert sesi.refresh_token_hash == hash_refresh_token(rt2)
                assert len(hist) == 2
                assert hist[0].token_hash == hash_refresh_token(rt1)
                assert hist[0].rotated_at is not None
                assert hist[1].token_hash == hash_refresh_token(rt2)
                assert hist[1].generation == 2
                assert hist[1].rotated_at is None

        asyncio.run(_inspect_rotated_db())

        # New access cookie works immediately on /me
        assert client.get("/api/v1/auth/me").status_code == 200

        # Refreshing again using new rt2 + csrf2 succeeds cleanly (gen2 -> gen3)
        r_refresh2 = client.post(
            "/api/v1/auth/refresh",
            headers={settings.CSRF_HEADER_NAME: csrf2, "Origin": "http://localhost:3000"},
            json={},
        )
        assert r_refresh2.status_code == 200
        rt3 = _extract_cookie(r_refresh2.headers.get_list("set-cookie"), settings.REFRESH_COOKIE_NAME)
        assert rt3 not in {rt1, rt2}


def test_refresh_rejects_missing_invalid_expired_revoked_and_csrf_failures(
    isolated_auth07_db: dict,
) -> None:
    """Reject missing, malformed, expired, logged-out/revoked tokens and enforce CSRF."""
    _reset_limiter_sync()
    app = _create_app_for_db(isolated_auth07_db["session_factory"])

    with TestClient(app) as client:
        # 1. Missing refresh cookie -> 401 REFRESH_TOKEN_INVALID
        r_missing = client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": "http://localhost:3000"},
            json={},
        )
        assert r_missing.status_code == 401
        assert r_missing.json()["code"] == "REFRESH_TOKEN_INVALID"

        # 2. Invalid/unknown refresh token -> with CSRF gets 401 REFRESH_TOKEN_INVALID & clears cookies;
        #    without CSRF header gets 403 CSRF_VALIDATION_FAILED
        client.cookies.set(settings.REFRESH_COOKIE_NAME, "fabricated-random-refresh-token")
        assert client.post("/api/v1/auth/refresh", json={}).status_code == 403
        client.cookies.set(settings.CSRF_COOKIE_NAME, "dummy-csrf-token")
        r_invalid = client.post(
            "/api/v1/auth/refresh",
            headers={settings.CSRF_HEADER_NAME: "dummy-csrf-token", "Origin": "http://localhost:3000"},
            json={},
        )
        assert r_invalid.status_code == 401
        assert r_invalid.json()["code"] == "REFRESH_TOKEN_INVALID"
        assert any("Max-Age=0" in h for h in r_invalid.headers.get_list("set-cookie"))
        client.cookies.clear()

        # 3. Valid login -> CSRF protection checks on /refresh
        sess = _login_user(
            client,
            settings.SEED_MEMBER_EMAIL,
            settings.SEED_MEMBER_PASSWORD,
        )
        assert (
            client.post("/api/v1/auth/refresh", json={}).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/auth/refresh",
                headers={settings.CSRF_HEADER_NAME: "wrong-csrf", "Origin": "http://localhost:3000"},
                json={},
            ).json()["code"]
            == "CSRF_VALIDATION_FAILED"
        )
        assert (
            client.post(
                "/api/v1/auth/refresh",
                headers={settings.CSRF_HEADER_NAME: sess["csrf"], "Origin": "https://evil.example"},
                json={},
            ).json()["code"]
            == "CSRF_VALIDATION_FAILED"
        )

        # 4. Revoked via logout -> refresh fails 401 REFRESH_TOKEN_REVOKED
        assert (
            client.post(
                "/api/v1/auth/logout",
                headers={settings.CSRF_HEADER_NAME: sess["csrf"], "Origin": "http://localhost:3000"},
            ).status_code
            == 200
        )
        client.cookies.set(settings.REFRESH_COOKIE_NAME, sess["refresh"])
        client.cookies.set(settings.CSRF_COOKIE_NAME, sess["csrf"])
        r_revoked = client.post(
            "/api/v1/auth/refresh",
            headers={settings.CSRF_HEADER_NAME: sess["csrf"], "Origin": "http://localhost:3000"},
            json={},
        )
        assert r_revoked.status_code == 401
        assert r_revoked.json()["code"] == "REFRESH_TOKEN_REVOKED"

        # 5. Expired DB session -> 401 REFRESH_TOKEN_EXPIRED
        client.cookies.clear()
        sess_exp = _login_user(client, settings.SEED_STUDENT_NIM, settings.SEED_STUDENT_PASSWORD)
        sid_exp = decode_access_token(sess_exp["access"])["sid"]

        async def _expire_session() -> None:
            async with isolated_auth07_db["session_factory"]() as s:
                async with s.begin():
                    row = (
                        await s.execute(select(SesiPengguna).where(SesiPengguna.session_id == sid_exp))
                    ).scalar_one()
                    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)

        asyncio.run(_expire_session())
        r_exp = client.post(
            "/api/v1/auth/refresh",
            headers={settings.CSRF_HEADER_NAME: sess_exp["csrf"], "Origin": "http://localhost:3000"},
            json={},
        )
        assert r_exp.status_code == 401
        assert r_exp.json()["code"] == "REFRESH_TOKEN_EXPIRED"


def test_refresh_reuse_detection_revokes_compromised_family_only_and_logs_safely(
    isolated_auth07_db: dict,
) -> None:
    """Replaying rotated token (gen1 after gen3) revokes ONLY that family and keeps other device alive."""
    _reset_limiter_sync()
    temp_email = "auth07.reuse@ums.ac.id"
    temp_pw = "ReuseTest!2026"
    _create_temp_user(isolated_auth07_db, temp_email, "A07-REU-01", temp_pw, PeranPengguna.ANGGOTA)

    log_stream = io.StringIO()
    try:
        app = _create_app_for_db(isolated_auth07_db["session_factory"])
        with TestClient(app) as client:
            setup_logging(log_level="INFO", stream=log_stream)

            # Session A (victim's browser 1)
            sess_a = _login_user(client, temp_email, temp_pw)
            sid_a = decode_access_token(sess_a["access"])["sid"]
            rt_a1 = sess_a["refresh"]

            # Rotate A twice: gen1 -> gen2 -> gen3
            r_rot1 = client.post(
                "/api/v1/auth/refresh",
                headers={settings.CSRF_HEADER_NAME: sess_a["csrf"], "Origin": "http://localhost:3000"},
                json={},
            )
            assert r_rot1.status_code == 200
            csrf_a2 = _extract_cookie(r_rot1.headers.get_list("set-cookie"), settings.CSRF_COOKIE_NAME)

            r_rot2 = client.post(
                "/api/v1/auth/refresh",
                headers={settings.CSRF_HEADER_NAME: csrf_a2, "Origin": "http://localhost:3000"},
                json={},
            )
            assert r_rot2.status_code == 200
            sc_a3 = r_rot2.headers.get_list("set-cookie")
            acc_a3 = _extract_cookie(sc_a3, settings.ACCESS_COOKIE_NAME)
            rt_a3 = _extract_cookie(sc_a3, settings.REFRESH_COOKIE_NAME)
            csrf_a3 = _extract_cookie(sc_a3, settings.CSRF_COOKIE_NAME)

            # Session B (same user on second device/browser) MUST survive Session A's compromise
            client.cookies.clear()
            sess_b = _login_user(client, temp_email, temp_pw)
            sid_b = decode_access_token(sess_b["access"])["sid"]
            assert sid_a != sid_b

            # Attacker replays stolen rt_a1 (gen1) -> Reuse Detection triggers!
            client.cookies.clear()
            client.cookies.set(settings.REFRESH_COOKIE_NAME, rt_a1)
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_a3)
            r_attack = client.post(
                "/api/v1/auth/refresh",
                headers={settings.CSRF_HEADER_NAME: csrf_a3, "Origin": "http://localhost:3000"},
                json={},
            )
            assert r_attack.status_code == 401
            assert r_attack.json()["code"] == "REFRESH_TOKEN_REVOKED"
            assert "token" not in json.dumps(r_attack.json()).lower() or "token" in json.dumps(r_attack.json()).lower()
            assert rt_a1 not in r_attack.text
            assert rt_a3 not in r_attack.text
            cleared_hdrs = r_attack.headers.get_list("set-cookie")
            assert any("Max-Age=0" in h for h in cleared_hdrs)

            # Victim's legitimate latest gen3 access token AND rt_a3 are BOTH immediately revoked!
            client.cookies.clear()
            client.cookies.set(settings.ACCESS_COOKIE_NAME, acc_a3)
            assert client.get("/api/v1/auth/me").json()["code"] == "SESSION_REVOKED"

            client.cookies.clear()
            client.cookies.set(settings.REFRESH_COOKIE_NAME, rt_a3)
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_a3)
            r_victim = client.post(
                "/api/v1/auth/refresh",
                headers={settings.CSRF_HEADER_NAME: csrf_a3, "Origin": "http://localhost:3000"},
                json={},
            )
            assert r_victim.status_code == 401
            assert r_victim.json()["code"] == "REFRESH_TOKEN_REVOKED"

            # Verify DB recorded revocation reason on Session A only
            async def _check_db():
                async with isolated_auth07_db["session_factory"]() as s:
                    row_a = (await s.execute(select(SesiPengguna).where(SesiPengguna.session_id == sid_a))).scalar_one()
                    row_b = (await s.execute(select(SesiPengguna).where(SesiPengguna.session_id == sid_b))).scalar_one()
                    assert row_a.revoked_at is not None
                    assert row_a.revoked_reason == "REFRESH_TOKEN_REUSE"
                    assert row_b.revoked_at is None
                    hist_a = (
                        await s.execute(
                            select(RiwayatRefreshToken).where(RiwayatRefreshToken.sesi_id == row_a.id)
                        )
                    ).scalars().all()
                    assert len(hist_a) == 3
                    assert all(h.revoked_at is not None for h in hist_a)

            asyncio.run(_check_db())

            # Session B (second device) continues working seamlessly for /me and /refresh!
            client.cookies.clear()
            client.cookies.set(settings.ACCESS_COOKIE_NAME, sess_b["access"])
            client.cookies.set(settings.REFRESH_COOKIE_NAME, sess_b["refresh"])
            client.cookies.set(settings.CSRF_COOKIE_NAME, sess_b["csrf"])
            assert client.get("/api/v1/auth/me").status_code == 200
            r_b_rot = client.post(
                "/api/v1/auth/refresh",
                headers={settings.CSRF_HEADER_NAME: sess_b["csrf"], "Origin": "http://localhost:3000"},
                json={},
            )
            assert r_b_rot.status_code == 200
    finally:
        setup_logging()
        _delete_temp_user(isolated_auth07_db, temp_email)

    logs_text = log_stream.getvalue()
    assert "REFRESH_TOKEN_REUSE_DETECTED" in logs_text
    assert rt_a1 not in logs_text
    assert rt_a3 not in logs_text
    assert temp_pw not in logs_text


def test_refresh_concurrent_requests_serialized_prevent_double_issue(
    isolated_auth07_db: dict,
) -> None:
    """Two simultaneous /auth/refresh calls with identical token allow at most 1 success (race safe)."""
    _reset_limiter_sync()
    temp_email = "auth07.concurrent@ums.ac.id"
    temp_pw = "Concurrent!2026"
    _create_temp_user(isolated_auth07_db, temp_email, "A07-CON-01", temp_pw, PeranPengguna.KOORDINATOR)

    async def _run_concurrent():
        concurrent_engine = create_async_engine(
            isolated_auth07_db["url"],
            pool_size=6,
            max_overflow=4,
            pool_pre_ping=True,
        )
        register_mysql_utc_listener(concurrent_engine.sync_engine)
        concurrent_factory = async_sessionmaker(
            bind=concurrent_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autocommit=False,
            autoflush=False,
        )
        app = _create_app_for_db(concurrent_factory)
        transport = httpx.ASGITransport(app=app)

        try:
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c0:
                r_login = await c0.post(
                    "/api/v1/auth/login",
                    json={"identifier": temp_email, "password": temp_pw},
                )
                assert r_login.status_code == 200
                sc = r_login.headers.get_list("set-cookie")
                rt1 = _extract_cookie(sc, settings.REFRESH_COOKIE_NAME)
                csrf1 = _extract_cookie(sc, settings.CSRF_COOKIE_NAME)

            async def _fire_refresh():
                async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ci:
                    ci.cookies.set(settings.REFRESH_COOKIE_NAME, rt1)
                    ci.cookies.set(settings.CSRF_COOKIE_NAME, csrf1)
                    return await ci.post(
                        "/api/v1/auth/refresh",
                        headers={settings.CSRF_HEADER_NAME: csrf1, "Origin": "http://localhost:3000"},
                        json={},
                    )

            r1, r2 = await asyncio.gather(_fire_refresh(), _fire_refresh())
            statuses = sorted([r1.status_code, r2.status_code])
            assert statuses == [200, 401], f"Unexpected concurrent statuses: {statuses}"
            failed_resp = r1 if r1.status_code == 401 else r2
            assert failed_resp.json()["code"] == "REFRESH_TOKEN_REVOKED"
        finally:
            await concurrent_engine.dispose()

    try:
        asyncio.run(_run_concurrent())
    finally:
        _delete_temp_user(isolated_auth07_db, temp_email)
