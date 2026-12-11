import asyncio
from contextlib import contextmanager
import io
import json
from typing import Iterator

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import UnauthorizedException
from app.core.logging import setup_logging
from app.core.rate_limiter import default_rate_limiter
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from app.main import create_app
from app.models import Pengguna, PeranPengguna, Permission, Role, RolePermission, SesiPengguna
import app.models.session as db_session_mod
from app.modules.auth.service import AuthService
from app.modules.rbac import PermissionCode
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
    nama: str = "Pengguna Uji",
    email: str,
    nomor_induk: str | None,
    password: str,
    peran: PeranPengguna,
    status_aktif: bool = True,
) -> int:
    async def _op(session: AsyncSession) -> int:
        async with session.begin():
            await session.execute(delete(Pengguna).where(Pengguna.email == email))
            user = Pengguna(
                nama=nama,
                email=email,
                kata_sandi=hash_password(password),
                peran=peran,
                nomor_induk=nomor_induk,
                status_aktif=status_aktif,
            )
            session.add(user)
            await session.flush()
            return int(user.id)

    return asyncio.run(_run_isolated_db(_op))


def _delete_users_by_emails(*emails: str) -> None:
    cleaned = [e.strip().lower() for e in emails if e and e.strip()]
    if not cleaned:
        return

    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(Pengguna).where(Pengguna.email.in_(cleaned)))

    asyncio.run(_run_isolated_db(_op))


def _set_role_permission(role_code: str, perm_code: str, *, grant: bool) -> bool:
    async def _op(session: AsyncSession) -> bool:
        async with session.begin():
            role_row = (await session.execute(select(Role).where(Role.kode == role_code))).scalar_one()
            perm_row = (
                await session.execute(select(Permission).where(Permission.kode == perm_code))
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

    return asyncio.run(_run_isolated_db(_op))


@contextmanager
def _temporary_user_manage_grant(role_code: str = "koordinator") -> Iterator[None]:
    """Temporarily grant user.manage inside isolated DB tests and always restore afterward."""
    inserted = _set_role_permission(role_code, PermissionCode.USER_MANAGE.value, grant=True)
    try:
        yield
    finally:
        if inserted:
            _set_role_permission(role_code, PermissionCode.USER_MANAGE.value, grant=False)


def _login_and_get_csrf(client: TestClient, identifier: str, password: str) -> str:
    res = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
    )
    assert res.status_code == 200
    csrf_val = client.cookies.get(settings.CSRF_COOKIE_NAME)
    assert csrf_val
    return csrf_val


def _csrf_headers(csrf_token: str) -> dict[str, str]:
    return {
        settings.CSRF_HEADER_NAME: csrf_token,
        "Origin": "http://localhost:3000",
    }


def test_user_management_list_search_filter_pagination_and_detail() -> None:
    """Authorized user can list, paginate, search, filter, and inspect user details safely."""
    _reset_limiter_sync()
    admin_email = "um.admin.list@ums.ac.id"
    e1 = "um.list.one@ums.ac.id"
    e2 = "um.list.two@ums.ac.id"
    e3 = "um.list.three@ums.ac.id"
    admin_pw = "AdminList!2026"

    _create_temp_user(
        nama="Admin Listing",
        email=admin_email,
        nomor_induk="UM-ADM-001",
        password=admin_pw,
        peran=PeranPengguna.KOORDINATOR,
    )
    uid1 = _create_temp_user(
        nama="Budi Filter Aktif",
        email=e1,
        nomor_induk="UM-LST-001",
        password="UserPass!2026",
        peran=PeranPengguna.ANGGOTA,
        status_aktif=True,
    )
    uid2 = _create_temp_user(
        nama="Citra Filter Nonaktif",
        email=e2,
        nomor_induk="UM-LST-002",
        password="UserPass!2026",
        peran=PeranPengguna.MAHASISWA,
        status_aktif=False,
    )
    uid3 = _create_temp_user(
        nama="Dina Filter Kedua",
        email=e3,
        nomor_induk=None,
        password="UserPass!2026",
        peran=PeranPengguna.MAHASISWA,
        status_aktif=True,
    )

    try:
        with _temporary_user_manage_grant("koordinator"):
            application = create_app()
            with TestClient(application) as client:
                _login_and_get_csrf(client, admin_email, admin_pw)

                # 1. Deterministic pagination across pages
                p1 = client.get("/api/v1/users?page=1&limit=2")
                assert p1.status_code == 200
                b1 = p1.json()
                assert set(b1.keys()) == {"data", "meta"}
                assert len(b1["data"]) == 2
                assert b1["meta"]["page"] == 1
                assert b1["meta"]["limit"] == 2
                assert b1["meta"]["total_items"] >= 7
                assert b1["meta"]["has_next"] is True
                assert b1["meta"]["has_prev"] is False

                p2 = client.get("/api/v1/users?page=2&limit=2")
                assert p2.status_code == 200
                b2 = p2.json()
                ids_p1 = [u["id"] for u in b1["data"]]
                ids_p2 = [u["id"] for u in b2["data"]]
                assert ids_p1 == sorted(ids_p1)
                assert ids_p2 == sorted(ids_p2)
                assert set(ids_p1).isdisjoint(set(ids_p2))

                # 2. Search by nama, email, and NIM
                by_name = client.get("/api/v1/users?search=Citra%20Filter")
                assert by_name.status_code == 200
                assert [u["id"] for u in by_name.json()["data"]] == [uid2]

                by_nim = client.get("/api/v1/users?search=UM-LST-001")
                assert by_nim.status_code == 200
                assert [u["id"] for u in by_nim.json()["data"]] == [uid1]

                # 3. Filter by role and status
                by_role_status = client.get(
                    "/api/v1/users?role=mahasiswa&status=inactive&search=um.list."
                )
                assert by_role_status.status_code == 200
                assert [u["id"] for u in by_role_status.json()["data"]] == [uid2]

                by_active = client.get("/api/v1/users?status=active&search=Dina%20Filter")
                assert by_active.status_code == 200
                assert [u["id"] for u in by_active.json()["data"]] == [uid3]

                # Invalid filter rejects cleanly with 400
                assert client.get("/api/v1/users?role=hacker").status_code == 400
                assert client.get("/api/v1/users?status=weird").status_code == 400

                # 4. Detail endpoint for seeded staff (with profil_pengurus), student, and 404
                list_coord = client.get("/api/v1/users?search=ketua.komisi1%40dpm.ums.ac.id")
                assert list_coord.status_code == 200
                coord_id = list_coord.json()["data"][0]["id"]

                detail_ok = client.get(f"/api/v1/users/{coord_id}")
                assert detail_ok.status_code == 200
                detail_user = detail_ok.json()["user"]
                assert detail_user["role"] == "koordinator"
                assert detail_user["profil_pengurus"] is not None
                assert detail_user["profil_pengurus"]["komisi"] == "Komisi I (Advokasi & Pengawasan)"

                dumped = json.dumps([b1, detail_ok.json()])
                for sensitive in ("kata_sandi", "$argon2id$", "password", "refresh_token"):
                    assert sensitive not in dumped

                detail_404 = client.get("/api/v1/users/999999")
                assert detail_404.status_code == 404
                assert detail_404.json()["code"] == "USER_NOT_FOUND"
    finally:
        _delete_users_by_emails(admin_email, e1, e2, e3)


def test_user_management_create_and_profile_update_with_security_checks() -> None:
    """Create user with Argon2id, enforce DB unique NIM/email, and protect profile updates."""
    _reset_limiter_sync()
    admin_email = "um.admin.crud@ums.ac.id"
    created_email = "um.created.staff@ums.ac.id"
    updated_email = "um.created.staff.v2@ums.ac.id"
    other_email = "um.existing.other@ums.ac.id"
    admin_pw = "AdminCrud!2026"
    created_pw = "StaffCreated!2026"

    _create_temp_user(
        nama="Admin CRUD",
        email=admin_email,
        nomor_induk="UM-ADM-002",
        password=admin_pw,
        peran=PeranPengguna.KOORDINATOR,
    )
    _create_temp_user(
        nama="Akun Pembanding",
        email=other_email,
        nomor_induk="UM-DUP-999",
        password="OtherUser!2026",
        peran=PeranPengguna.MAHASISWA,
    )

    log_stream = io.StringIO()

    try:
        with _temporary_user_manage_grant("koordinator"):
            application = create_app()
            with TestClient(application) as client:
                setup_logging(log_level="INFO", stream=log_stream)
                csrf = _login_and_get_csrf(client, admin_email, admin_pw)

                # 1. Create new staff user -> 201, Argon2id hash in DB, zero secret in response/logs
                create_res = client.post(
                    "/api/v1/users",
                    headers=_csrf_headers(csrf),
                    json={
                        "nama": "Anggota Baru Uji",
                        "email": created_email.upper(),
                        "password": created_pw,
                        "role": "anggota",
                        "nomor_induk": "UM-NEW-001",
                        "profil_pengurus": {
                            "jabatan": "Anggota Komisi I — Uji",
                            "fakultas": "Teknik",
                            "prodi": "Informatika",
                            "spesialisasi": ["Akademik & KRS"],
                            "kapasitas_maksimal": 6,
                        },
                    },
                )
                assert create_res.status_code == 201
                body = create_res.json()
                assert body["user"]["email"] == created_email
                assert body["user"]["role"] == "anggota"
                assert body["user"]["profil_pengurus"]["jabatan"] == "Anggota Komisi I — Uji"
                assert created_pw not in json.dumps(body)
                assert "kata_sandi" not in json.dumps(body)
                new_user_id = body["user"]["id"]

                # Verify Argon2id hash stored in DB and usable for real login
                async def _check_created_hash(session: AsyncSession) -> str:
                    row = (
                        await session.execute(select(Pengguna).where(Pengguna.id == new_user_id))
                    ).scalar_one()
                    assert row.kata_sandi.startswith("$argon2id$")
                    assert row.kata_sandi != created_pw
                    assert verify_password(created_pw, row.kata_sandi)
                    return row.kata_sandi

                original_hash = asyncio.run(_run_isolated_db(_check_created_hash))

                # 2. Reject duplicate email and duplicate NIM (both service 409 and DB UniqueConstraint)
                dup_email = client.post(
                    "/api/v1/users",
                    headers=_csrf_headers(csrf),
                    json={
                        "nama": "Duplikat Email",
                        "email": created_email.upper(),
                        "password": "ValidPass!2026",
                        "role": "mahasiswa",
                        "nomor_induk": "UM-UNIQUE-777",
                    },
                )
                assert dup_email.status_code == 409
                assert dup_email.json()["code"] == "EMAIL_ALREADY_EXISTS"

                dup_nim = client.post(
                    "/api/v1/users",
                    headers=_csrf_headers(csrf),
                    json={
                        "nama": "Duplikat NIM",
                        "email": "um.unique.mail@ums.ac.id",
                        "password": "ValidPass!2026",
                        "role": "mahasiswa",
                        "nomor_induk": "um-new-001",
                    },
                )
                assert dup_nim.status_code == 409
                assert dup_nim.json()["code"] == "NIM_ALREADY_EXISTS"

                async def _verify_db_unique_nim_constraint(session: AsyncSession) -> None:
                    session.add(
                        Pengguna(
                            nama="Raw SQL Dup NIM",
                            email="um.raw.dup@ums.ac.id",
                            kata_sandi=hash_password("RawDupPass!2026"),
                            peran=PeranPengguna.MAHASISWA,
                            nomor_induk="UM-NEW-001",
                        )
                    )
                    with pytest.raises(IntegrityError):
                        await session.flush()
                    await session.rollback()

                asyncio.run(_run_isolated_db(_verify_db_unique_nim_constraint))

                # 3. Reject weak passwords, invalid email, staff profile on mahasiswa, extra permission fields
                for bad_payload in (
                    {
                        "nama": "Weak",
                        "email": "weak1@ums.ac.id",
                        "password": "password",
                        "role": "mahasiswa",
                    },
                    {
                        "nama": "Invalid Mail",
                        "email": "not-an-email",
                        "password": "ValidPass!2026",
                        "role": "mahasiswa",
                    },
                    {
                        "nama": "Extra Perms",
                        "email": "extra.perms@ums.ac.id",
                        "password": "ValidPass!2026",
                        "role": "mahasiswa",
                        "permissions": ["user.manage"],
                    },
                    {
                        "nama": "Student With Staff Profile",
                        "email": "stud.staff@ums.ac.id",
                        "password": "ValidPass!2026",
                        "role": "mahasiswa",
                        "profil_pengurus": {"jabatan": "Ketua"},
                    },
                ):
                    r_bad = client.post(
                        "/api/v1/users",
                        headers=_csrf_headers(csrf),
                        json=bad_payload,
                    )
                    assert r_bad.status_code == 422
                    assert r_bad.json()["code"] in {"VALIDATION_ERROR", "INVALID_STAFF_PROFILE"}

                # 4. Update user profile cleanly (password & role remain untouched)
                patch_ok = client.patch(
                    f"/api/v1/users/{new_user_id}",
                    headers=_csrf_headers(csrf),
                    json={
                        "nama": "Anggota Diperbarui",
                        "email": updated_email,
                        "profil_pengurus": {"kapasitas_maksimal": 12},
                    },
                )
                assert patch_ok.status_code == 200
                assert patch_ok.json()["user"]["nama"] == "Anggota Diperbarui"
                assert patch_ok.json()["user"]["email"] == updated_email
                assert patch_ok.json()["user"]["profil_pengurus"]["kapasitas_maksimal"] == 12

                async def _check_hash_preserved(session: AsyncSession) -> None:
                    row = (
                        await session.execute(select(Pengguna).where(Pengguna.id == new_user_id))
                    ).scalar_one()
                    assert row.kata_sandi == original_hash

                asyncio.run(_run_isolated_db(_check_hash_preserved))

                # 5. Reject conflict email/NIM & forbidden fields (password, role, status, permissions) on PATCH
                conflict_patch = client.patch(
                    f"/api/v1/users/{new_user_id}",
                    headers=_csrf_headers(csrf),
                    json={"email": other_email},
                )
                assert conflict_patch.status_code == 409
                assert conflict_patch.json()["code"] == "EMAIL_ALREADY_EXISTS"

                for forbidden_patch in (
                    {"password": "NewPassword!2026"},
                    {"role": "koordinator"},
                    {"status_aktif": False},
                    {"permissions": ["user.manage"]},
                    {},
                ):
                    r_forb = client.patch(
                        f"/api/v1/users/{new_user_id}",
                        headers=_csrf_headers(csrf),
                        json=forbidden_patch,
                    )
                    assert r_forb.status_code == 422

                # 6. Verify newly created user can log in with its credentials
                client.cookies.clear()
                login_new = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": updated_email, "password": created_pw},
                )
                assert login_new.status_code == 200

            # Confirm security audit logs recorded operations without password leaks
            logs_text = log_stream.getvalue()
            assert "USER_CREATED" in logs_text
            assert "USER_PROFILE_UPDATED" in logs_text
            assert created_pw not in logs_text
            assert admin_pw not in logs_text
    finally:
        setup_logging()
        _delete_users_by_emails(admin_email, created_email, updated_email, other_email)


def test_user_management_role_change_escalation_and_session_revocation() -> None:
    """Role changes enforce escalation/self-lockout guards and revoke active sessions & refresh tokens."""
    _reset_limiter_sync()
    admin_email = "um.admin.role@ums.ac.id"
    target_email = "um.target.role@ums.ac.id"
    delegated_member_email = "um.delegated.member@ums.ac.id"
    admin_pw = "AdminRole!2026"
    target_pw = "TargetRole!2026"
    delegated_pw = "Delegated!2026"

    admin_id = _create_temp_user(
        nama="Admin Role",
        email=admin_email,
        nomor_induk="UM-ADM-003",
        password=admin_pw,
        peran=PeranPengguna.KOORDINATOR,
    )
    target_id = _create_temp_user(
        nama="Target Mahasiswa",
        email=target_email,
        nomor_induk="UM-TGT-003",
        password=target_pw,
        peran=PeranPengguna.MAHASISWA,
    )
    _create_temp_user(
        nama="Anggota Delegasi",
        email=delegated_member_email,
        nomor_induk="UM-DEL-003",
        password=delegated_pw,
        peran=PeranPengguna.ANGGOTA,
    )

    try:
        with _temporary_user_manage_grant("koordinator"):
            application = create_app()
            with TestClient(application) as client:
                # 1. Target logs in and obtains active access cookie + refresh token
                _login_and_get_csrf(client, target_email, target_pw)
                target_access = client.cookies.get(settings.ACCESS_COOKIE_NAME)
                target_refresh = client.cookies.get(settings.REFRESH_COOKIE_NAME)
                assert target_access and target_refresh
                target_sid = decode_access_token(target_access)["sid"]

                # 2. Admin changes target's role from mahasiswa -> anggota
                client.cookies.clear()
                admin_csrf = _login_and_get_csrf(client, admin_email, admin_pw)

                bad_role = client.put(
                    f"/api/v1/users/{target_id}/role",
                    headers=_csrf_headers(admin_csrf),
                    json={"role": "superadmin"},
                )
                assert bad_role.status_code == 404
                assert bad_role.json()["code"] == "ROLE_NOT_FOUND"

                role_ok = client.put(
                    f"/api/v1/users/{target_id}/role",
                    headers=_csrf_headers(admin_csrf),
                    json={
                        "role": "anggota",
                        "profil_pengurus": {"jabatan": "Anggota Komisi I Baru"},
                    },
                )
                assert role_ok.status_code == 200
                assert role_ok.json()["user"]["role"] == "anggota"
                assert role_ok.json()["user"]["profil_pengurus"]["jabatan"] == "Anggota Komisi I Baru"

                # Verify target's old sessions & refresh tokens are revoked in MySQL
                async def _verify_revoked(session: AsyncSession) -> None:
                    sesi = (
                        await session.execute(
                            select(SesiPengguna).where(SesiPengguna.session_id == target_sid)
                        )
                    ).scalar_one()
                    assert sesi.revoked_at is not None
                    with pytest.raises(UnauthorizedException) as exc:
                        await AuthService.verify_refresh_token(session, target_refresh)
                    assert exc.value.code == "REFRESH_TOKEN_REVOKED"

                asyncio.run(_run_isolated_db(_verify_revoked))

                # Replaying target's old access cookie fails immediately
                saved_admin_cookies = {k: v for k, v in client.cookies.items()}
                client.cookies.clear()
                client.cookies.set(settings.ACCESS_COOKIE_NAME, target_access)
                r_me = client.get("/api/v1/auth/me")
                assert r_me.status_code == 401
                assert r_me.json()["code"] == "SESSION_REVOKED"
                client.cookies.clear()
                for ck, cv in saved_admin_cookies.items():
                    client.cookies.set(ck, cv)

                # 3. Admin cannot demote self out of user.manage (409 CANNOT_DEMOTE_SELF)
                self_demote = client.put(
                    f"/api/v1/users/{admin_id}/role",
                    headers=_csrf_headers(admin_csrf),
                    json={"role": "anggota"},
                )
                assert self_demote.status_code == 409
                assert self_demote.json()["code"] == "CANNOT_DEMOTE_SELF"

                # 4. Anti-privilege-escalation: delegated anggota with user.manage cannot grant koordinator
                with _temporary_user_manage_grant("anggota"):
                    client.cookies.clear()
                    del_csrf = _login_and_get_csrf(client, delegated_member_email, delegated_pw)

                    esc_create = client.post(
                        "/api/v1/users",
                        headers=_csrf_headers(del_csrf),
                        json={
                            "nama": "Eskalasi Koordinator",
                            "email": "um.esc@ums.ac.id",
                            "password": "ValidEsc!2026",
                            "role": "koordinator",
                        },
                    )
                    assert esc_create.status_code == 403
                    assert esc_create.json()["code"] == "FORBIDDEN_ROLE_ESCALATION"

                    esc_promote = client.put(
                        f"/api/v1/users/{target_id}/role",
                        headers=_csrf_headers(del_csrf),
                        json={"role": "koordinator"},
                    )
                    assert esc_promote.status_code == 403
                    assert esc_promote.json()["code"] == "FORBIDDEN_ROLE_ESCALATION"
    finally:
        _delete_users_by_emails(admin_email, target_email, delegated_member_email)


def test_user_management_status_toggle_revokes_sessions_and_blocks_login() -> None:
    """Deactivating user revokes active sessions/refresh tokens, blocks login, and enforces anti-lockout."""
    _reset_limiter_sync()
    admin_email = "um.admin.status@ums.ac.id"
    target_email = "um.target.status@ums.ac.id"
    admin_pw = "AdminStatus!2026"
    target_pw = "TargetStatus!2026"

    admin_id = _create_temp_user(
        nama="Admin Status",
        email=admin_email,
        nomor_induk="UM-ADM-004",
        password=admin_pw,
        peran=PeranPengguna.KOORDINATOR,
    )
    target_id = _create_temp_user(
        nama="Target Status",
        email=target_email,
        nomor_induk="UM-TGT-004",
        password=target_pw,
        peran=PeranPengguna.MAHASISWA,
    )

    try:
        with _temporary_user_manage_grant("koordinator"):
            application = create_app()
            with TestClient(application) as client:
                # 1. Target logs in to establish active session & refresh token
                _login_and_get_csrf(client, target_email, target_pw)
                target_access = client.cookies.get(settings.ACCESS_COOKIE_NAME)
                target_refresh = client.cookies.get(settings.REFRESH_COOKIE_NAME)
                assert target_access and target_refresh

                # 2. Admin deactivates target
                client.cookies.clear()
                admin_csrf = _login_and_get_csrf(client, admin_email, admin_pw)

                deact_res = client.patch(
                    f"/api/v1/users/{target_id}/status",
                    headers=_csrf_headers(admin_csrf),
                    json={"status_aktif": False},
                )
                assert deact_res.status_code == 200
                assert deact_res.json()["user"]["status_aktif"] is False

                # Old session/refresh token revoked in DB & rejected on /me
                async def _check_revoked(session: AsyncSession) -> None:
                    with pytest.raises(UnauthorizedException) as exc:
                        await AuthService.verify_refresh_token(session, target_refresh)
                    assert exc.value.code == "REFRESH_TOKEN_REVOKED"

                asyncio.run(_run_isolated_db(_check_revoked))

                saved_admin_cookies = {k: v for k, v in client.cookies.items()}
                client.cookies.clear()
                client.cookies.set(settings.ACCESS_COOKIE_NAME, target_access)
                assert client.get("/api/v1/auth/me").json()["code"] == "SESSION_REVOKED"

                # Inactive target cannot log in
                client.cookies.clear()
                login_blocked = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": target_email, "password": target_pw},
                )
                assert login_blocked.status_code == 403
                assert login_blocked.json()["code"] == "ACCOUNT_INACTIVE"

                # 3. Admin reactivates target -> target can log in again
                client.cookies.clear()
                for ck, cv in saved_admin_cookies.items():
                    client.cookies.set(ck, cv)
                react_res = client.patch(
                    f"/api/v1/users/{target_id}/status",
                    headers=_csrf_headers(admin_csrf),
                    json={"status_aktif": True},
                )
                assert react_res.status_code == 200
                assert react_res.json()["user"]["status_aktif"] is True

                client.cookies.clear()
                login_ok = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": target_email, "password": target_pw},
                )
                assert login_ok.status_code == 200

                # 4. Self-deactivation blocked (409 CANNOT_DEACTIVATE_SELF)
                client.cookies.clear()
                for ck, cv in saved_admin_cookies.items():
                    client.cookies.set(ck, cv)
                self_off = client.patch(
                    f"/api/v1/users/{admin_id}/status",
                    headers=_csrf_headers(admin_csrf),
                    json={"status_aktif": False},
                )
                assert self_off.status_code == 409
                assert self_off.json()["code"] == "CANNOT_DEACTIVATE_SELF"
    finally:
        _delete_users_by_emails(admin_email, target_email)


def test_user_management_authorization_csrf_and_db_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enforce 401 unauthenticated, 403 without user.manage/CSRF, forged JWT, DB 500, and public routes."""
    _reset_limiter_sync()
    application = create_app()

    with TestClient(application, raise_server_exceptions=False) as client:
        # 1. Public routes stay open
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/health").status_code == 200

        # 2. Unauthenticated requests -> 401 UNAUTHENTICATED
        for method, path, body in (
            ("GET", "/api/v1/users", None),
            ("GET", "/api/v1/users/1", None),
            (
                "POST",
                "/api/v1/users",
                {
                    "nama": "No Auth",
                    "email": "noauth@ums.ac.id",
                    "password": "ValidPass!2026",
                    "role": "mahasiswa",
                },
            ),
            ("PATCH", "/api/v1/users/1", {"nama": "No Auth"}),
            ("PUT", "/api/v1/users/1/role", {"role": "anggota"}),
            ("PATCH", "/api/v1/users/1/status", {"status_aktif": False}),
        ):
            r = client.request(method, path, json=body)
            assert r.status_code == 401
            assert r.json()["code"] == "UNAUTHENTICATED"

        # 3. Default DB state (Option 2): user.manage has 0 grants -> koordinator/anggota/mahasiswa ALL get 403
        for email, pw in (
            (settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD),
            (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
            (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
        ):
            _reset_limiter_sync()
            client.cookies.clear()
            csrf = _login_and_get_csrf(client, email, pw)
            for method, path, body in (
                ("GET", "/api/v1/users", None),
                ("GET", "/api/v1/users/1", None),
                (
                    "POST",
                    "/api/v1/users",
                    {
                        "nama": "Denied",
                        "email": "denied@ums.ac.id",
                        "password": "ValidPass!2026",
                        "role": "mahasiswa",
                    },
                ),
                ("PATCH", "/api/v1/users/1", {"nama": "Denied"}),
                ("PUT", "/api/v1/users/1/role", {"role": "anggota"}),
                ("PATCH", "/api/v1/users/1/status", {"status_aktif": False}),
            ):
                res = client.request(method, path, headers=_csrf_headers(csrf), json=body)
                assert res.status_code == 403
                assert res.json()["code"] == "FORBIDDEN_PERMISSION"

        # 4. With temporary user.manage grant on koordinator: verify CSRF enforcement & DB error handling
        with _temporary_user_manage_grant("koordinator"):
            _reset_limiter_sync()
            client.cookies.clear()
            csrf = _login_and_get_csrf(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )

            # Missing X-CSRF-Token or foreign Origin -> 403 CSRF_VALIDATION_FAILED
            r_no_csrf = client.patch(
                "/api/v1/users/2",
                json={"nama": "Should Fail CSRF"},
            )
            assert r_no_csrf.status_code == 403
            assert r_no_csrf.json()["code"] == "CSRF_VALIDATION_FAILED"

            r_bad_origin = client.put(
                "/api/v1/users/2/role",
                headers={settings.CSRF_HEADER_NAME: csrf, "Origin": "https://evil.example"},
                json={"role": "mahasiswa"},
            )
            assert r_bad_origin.status_code == 403
            assert r_bad_origin.json()["code"] == "CSRF_VALIDATION_FAILED"

            # Forged JWT with student DB user claiming koordinator -> still 403 FORBIDDEN_PERMISSION
            client.cookies.clear()
            _login_and_get_csrf(
                client,
                settings.SEED_STUDENT_EMAIL,
                settings.SEED_STUDENT_PASSWORD,
            )
            student_sid = decode_access_token(client.cookies.get(settings.ACCESS_COOKIE_NAME))["sid"]
            student_uid = int(
                decode_access_token(client.cookies.get(settings.ACCESS_COOKIE_NAME))["sub"]
            )
            client.cookies.set(
                settings.ACCESS_COOKIE_NAME,
                create_access_token(
                    subject=str(student_uid),
                    claims={
                        "sid": student_sid,
                        "role": "koordinator",
                        "permissions": ["user.manage"],
                    },
                ),
            )
            assert client.get("/api/v1/users").status_code == 403

            # Simulated DB unavailable -> safe 500 DATABASE_ERROR
            _reset_limiter_sync()
            client.cookies.clear()
            _login_and_get_csrf(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )

            async def _db_down(*_args, **_kwargs):
                raise OperationalError("SELECT ...", {}, Exception("mysql://root:pw@localhost down"))

            monkeypatch.setattr(UserRepository, "list_users", _db_down)
            r_db_down = client.get("/api/v1/users")
            assert r_db_down.status_code == 500
            assert r_db_down.json() == {
                "error": "Terjadi kesalahan pada transaksi basis data.",
                "code": "DATABASE_ERROR",
                "details": None,
            }


def test_user_management_super_admin_actor_and_isolation() -> None:
    """Verify real super_admin actor manages all user roles while non-super_admin cannot escalate."""
    _reset_limiter_sync()
    app = create_app()
    sa_email = "sec01.superadmin@dpm.ums.ac.id"
    sa_pw = "Sec01SuperAdmin!2026"
    created_emails = [
        sa_email,
        "sec01.mhs@student.ums.ac.id",
        "sec01.anggota@dpm.ums.ac.id",
        "sec01.koor@dpm.ums.ac.id",
    ]
    _delete_users_by_emails(*created_emails)
    _create_temp_user(
        nama="Super Admin SEC01",
        email=sa_email,
        nomor_induk="SASEC01",
        password=sa_pw,
        peran=PeranPengguna.SUPER_ADMIN,
        status_aktif=True,
    )

    try:
        with TestClient(app) as client:
            csrf = _login_and_get_csrf(client, sa_email, sa_pw)
            headers = {settings.CSRF_HEADER_NAME: csrf}

            # 1. super_admin creates mahasiswa, anggota, and koordinator without FORBIDDEN_ROLE_ESCALATION
            r_mhs = client.post(
                "/api/v1/users",
                headers=headers,
                json={
                    "nama": "Mahasiswa SEC01",
                    "email": "sec01.mhs@student.ums.ac.id",
                    "nomor_induk": "L200990101",
                    "password": "StudentSec01!2026",
                    "role": "mahasiswa",
                },
            )
            assert r_mhs.status_code == 201, r_mhs.text
            mhs_id = r_mhs.json()["user"]["id"]

            r_ang = client.post(
                "/api/v1/users",
                headers=headers,
                json={
                    "nama": "Anggota SEC01",
                    "email": "sec01.anggota@dpm.ums.ac.id",
                    "nomor_induk": "A510990102",
                    "password": "AnggotaSec01!2026",
                    "role": "anggota",
                    "profil_pengurus": {
                        "komisi": "Komisi I",
                        "jabatan": "Staf Advokasi",
                        "kapasitas_maksimal": 6,
                    },
                },
            )
            assert r_ang.status_code == 201, r_ang.text

            r_koor = client.post(
                "/api/v1/users",
                headers=headers,
                json={
                    "nama": "Koordinator SEC01",
                    "email": "sec01.koor@dpm.ums.ac.id",
                    "nomor_induk": "C100990103",
                    "password": "KoorSec01!2026",
                    "role": "koordinator",
                    "profil_pengurus": {
                        "komisi": "Komisi I",
                        "jabatan": "Ketua Komisi I",
                    },
                },
            )
            assert r_koor.status_code == 201, r_koor.text

            # 2. super_admin promotes mahasiswa -> anggota -> koordinator via PUT /users/{id}/role
            r_prom = client.put(
                f"/api/v1/users/{mhs_id}/role",
                headers=headers,
                json={
                    "role": "koordinator",
                    "profil_pengurus": {"komisi": "Komisi I", "jabatan": "Wakil Ketua Komisi I"},
                },
            )
            assert r_prom.status_code == 200, r_prom.text
            assert r_prom.json()["user"]["role"] == "koordinator"

            # 3. super_admin remains isolated from Komisi I operational and master endpoints
            for forbidden_path in ("/api/v1/dashboard/summary", "/api/v1/admin/meta/categories"):
                r_iso = client.get(forbidden_path)
                assert r_iso.status_code == 403
                assert r_iso.json()["code"] == "FORBIDDEN_PERMISSION"

        # 4. Non-super_admin (koordinator even with temporary user.manage) still blocked from assigning super_admin
        with _temporary_user_manage_grant("koordinator"):
            _reset_limiter_sync()
            with TestClient(app) as koor_client:
                koor_csrf = _login_and_get_csrf(
                    koor_client,
                    settings.SEED_COORDINATOR_EMAIL,
                    settings.SEED_COORDINATOR_PASSWORD,
                )
                r_esc = koor_client.post(
                    "/api/v1/users",
                    headers={settings.CSRF_HEADER_NAME: koor_csrf},
                    json={
                        "nama": "Illegal Escalation",
                        "email": "sec01.illegal@dpm.ums.ac.id",
                        "nomor_induk": "SA999",
                        "password": "IllegalEsc!2026",
                        "role": "super_admin",
                    },
                )
                assert r_esc.status_code == 403
                assert r_esc.json()["code"] == "FORBIDDEN_ROLE_ESCALATION"
    finally:
        _delete_users_by_emails(*created_emails)
