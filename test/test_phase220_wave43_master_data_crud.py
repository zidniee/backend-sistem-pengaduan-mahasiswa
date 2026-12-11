"""Phase 2.2.0 Wave 4.3 tests: Master Data CRUD (Ketua Komisi I / permission-based) & public metadata.

Runs strictly against the isolated MySQL test DB (`db_pengaduan_aspirasi_pytest`).
"""

import asyncio
from contextlib import contextmanager
from typing import Iterator

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rate_limiter import default_rate_limiter
from app.core.security import hash_password
from app.models import (
    Aspirasi,
    Fakultas,
    Kategori,
    LokasiKejadian,
    ModeIdentitas,
    Pengguna,
    PeranPengguna,
    Permission,
    PrediksiML,
    ProfilMahasiswa,
    ProgramStudi,
    RekomendasiIsu,
    Role,
    RolePermission,
    StatusAspirasi,
    StatusVerifikasi,
)
from app.modules.classification.models import StatusInferensiML, StatusValidasiML
from app.modules.rbac.constants import PermissionCode
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_SUPER_ADMIN_EMAIL = "wave43.superadmin@dpm.ums.ac.id"
_SUPER_ADMIN_PASSWORD = "SuperAdminWave43!99"
_TEST_CATEGORY_PREFIX = "W43_CAT_"


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


def _ensure_super_admin(isolated_test_db: TestDatabaseContext) -> int:
    async def _op(session: AsyncSession) -> int:
        async with session.begin():
            existing = (
                await session.execute(
                    select(Pengguna).where(Pengguna.email == _SUPER_ADMIN_EMAIL)
                )
            ).scalar_one_or_none()
            if existing is not None:
                existing.peran = PeranPengguna.SUPER_ADMIN
                existing.status_aktif = True
                existing.deleted_at = None
                return int(existing.id)
            row = Pengguna(
                nama="Super Admin Uji Wave 4.3",
                email=_SUPER_ADMIN_EMAIL,
                kata_sandi=hash_password(_SUPER_ADMIN_PASSWORD),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SA430001",
                status_aktif=True,
            )
            session.add(row)
            await session.flush()
            return int(row.id)

    return isolated_test_db.run_sync(_op)


def _cleanup_wave43_data(isolated_test_db: TestDatabaseContext) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(PrediksiML))
            await session.execute(delete(RekomendasiIsu))
            await session.execute(delete(Aspirasi))
            await session.execute(delete(ProfilMahasiswa))
            await session.execute(delete(ProgramStudi))
            await session.execute(delete(Fakultas))
            await session.execute(delete(LokasiKejadian))
            await session.execute(
                delete(Kategori).where(Kategori.nama.like(f"{_TEST_CATEGORY_PREFIX}%"))
            )
            await session.execute(
                delete(Pengguna).where(Pengguna.email == _SUPER_ADMIN_EMAIL)
            )

    isolated_test_db.run_sync(_op)


def _login_and_csrf(client: TestClient, identifier: str, password: str) -> str:
    res = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
    )
    assert res.status_code == 200, res.text
    csrf_val = client.cookies.get(settings.CSRF_COOKIE_NAME)
    assert csrf_val
    return csrf_val


def _login_koordinator(client: TestClient) -> str:
    return _login_and_csrf(
        client,
        settings.SEED_COORDINATOR_EMAIL,
        settings.SEED_COORDINATOR_PASSWORD,
    )


def _csrf_headers(csrf_token: str) -> dict[str, str]:
    return {
        settings.CSRF_HEADER_NAME: csrf_token,
        "Origin": "http://localhost:3000",
    }


async def _toggle_role_permission(
    session: AsyncSession,
    *,
    role_code: str,
    perm_code: str,
    do_grant: bool,
) -> bool:
    async with session.begin():
        role_row = (
            await session.execute(select(Role).where(Role.kode == role_code))
        ).scalar_one()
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
        if do_grant and existing is None:
            session.add(RolePermission(role_id=role_row.id, permission_id=perm_row.id))
            return True
        if not do_grant and existing is not None:
            await session.delete(existing)
            return True
        return False


@contextmanager
def _temp_role_permission(
    isolated_test_db: TestDatabaseContext,
    *,
    role_code: str,
    perm_code: str,
    grant: bool,
) -> Iterator[None]:
    changed = isolated_test_db.run_sync(
        lambda s: _toggle_role_permission(s, role_code=role_code, perm_code=perm_code, do_grant=grant)
    )
    try:
        yield
    finally:
        if changed:
            isolated_test_db.run_sync(
                lambda s: _toggle_role_permission(
                    s, role_code=role_code, perm_code=perm_code, do_grant=not grant
                )
            )


# ===========================================================================
# 1. Authorization Matrix: Ketua Komisi I CRUD, Permission-Based Granular RBAC
# ===========================================================================


def test_wave43_authorization_matrix_and_granular_permissions(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify Ketua Komisi I CRUD access, permission-based RBAC (not role-name), CSRF, and denied roles."""
    _reset_limiter()
    _cleanup_wave43_data(isolated_test_db)
    _ensure_super_admin(isolated_test_db)
    app = isolated_test_db.create_app()

    admin_collections = (
        "/api/v1/admin/meta/faculties",
        "/api/v1/admin/meta/study-programs",
        "/api/v1/admin/meta/locations",
        "/api/v1/admin/meta/categories",
    )
    public_meta_paths = (
        "/api/v1/meta/faculties",
        "/api/v1/meta/study-programs",
        "/api/v1/meta/locations",
        "/api/v1/meta/categories",
    )

    try:
        with TestClient(app) as client:
            # 1. Public metadata is readable without auth; mutations return 405
            for path in public_meta_paths:
                assert client.get(path).status_code == 200, path
                assert client.post(path, json={}).status_code == 405, path

            # 2. /meta/target-units returns canonical 13 units while admin CRUD remains disabled (404)
            r_units = client.get("/api/v1/meta/target-units")
            assert r_units.status_code == 200
            assert len(r_units.json()["target_units"]) == 13
            assert client.get("/api/v1/admin/meta/target-units").status_code == 404

            # 3. Unauthenticated access to all master CRUD endpoints -> 401
            for path in admin_collections:
                r = client.get(path)
                assert r.status_code == 401
                assert r.json()["code"] == "UNAUTHENTICATED"

        # 4. Unauthorized roles without master.*.manage (anggota, mahasiswa, super_admin) -> 403
        unauthorized_creds = (
            (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
            (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
            (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PASSWORD),
        )
        for email, password in unauthorized_creds:
            _reset_limiter()
            with TestClient(app) as role_client:
                csrf = _login_and_csrf(role_client, email, password)
                for path in admin_collections:
                    r_get = role_client.get(path)
                    assert r_get.status_code == 403, (email, path, r_get.text)
                    assert r_get.json()["code"] == "FORBIDDEN_PERMISSION"

                    r_post = role_client.post(path, headers=_csrf_headers(csrf), json={})
                    assert r_post.status_code == 403, (email, path, r_post.text)
                    assert r_post.json()["code"] == "FORBIDDEN_PERMISSION"

                # All roles CAN still read public /meta/*
                for path in public_meta_paths:
                    assert role_client.get(path).status_code == 200

        # 5. Ketua Komisi I (koordinator) has full access via granular master.*.manage + CSRF guard
        _reset_limiter()
        with TestClient(app) as koor_client:
            _login_koordinator(koor_client)
            for path in admin_collections:
                r_ok = koor_client.get(path)
                assert r_ok.status_code == 200, (path, r_ok.text)

            # Missing CSRF header on mutation -> 403 CSRF_VALIDATION_FAILED
            r_no_csrf = koor_client.post(
                "/api/v1/admin/meta/faculties",
                json={"kode": "FKI", "nama": "Fakultas Komunikasi dan Informatika"},
            )
            assert r_no_csrf.status_code == 403
            assert r_no_csrf.json()["code"] == "CSRF_VALIDATION_FAILED"

            # Revoking a single granular permission blocks ONLY that domain for koordinator
            with _temp_role_permission(
                isolated_test_db,
                role_code=PeranPengguna.KOORDINATOR.value,
                perm_code=PermissionCode.MASTER_LOKASI_MANAGE.value,
                grant=False,
            ):
                r_loc_blocked = koor_client.get("/api/v1/admin/meta/locations")
                assert r_loc_blocked.status_code == 403
                assert r_loc_blocked.json()["code"] == "FORBIDDEN_PERMISSION"

                # Other domains remain accessible
                assert koor_client.get("/api/v1/admin/meta/faculties").status_code == 200
                assert koor_client.get("/api/v1/admin/meta/study-programs").status_code == 200
                assert koor_client.get("/api/v1/admin/meta/categories").status_code == 200

        # 6. Pure permission-based enforcement proof (not hardcoded role-name check):
        # Explicitly granting 1 granular permission in DB allows ONLY that domain.
        _reset_limiter()
        with _temp_role_permission(
            isolated_test_db,
            role_code=PeranPengguna.ANGGOTA.value,
            perm_code=PermissionCode.MASTER_FAKULTAS_MANAGE.value,
            grant=True,
        ):
            with TestClient(app) as anggota_client:
                _login_and_csrf(
                    anggota_client,
                    settings.SEED_MEMBER_EMAIL,
                    settings.SEED_MEMBER_PASSWORD,
                )
                assert anggota_client.get("/api/v1/admin/meta/faculties").status_code == 200
                assert anggota_client.get("/api/v1/admin/meta/study-programs").status_code == 403
                assert anggota_client.get("/api/v1/admin/meta/locations").status_code == 403
                assert anggota_client.get("/api/v1/admin/meta/categories").status_code == 403
    finally:
        _cleanup_wave43_data(isolated_test_db)


# ===========================================================================
# 2. Fakultas CRUD, Validation, Duplicates, Search/Filter/Sort & Soft Delete
# ===========================================================================


def test_wave43_faculty_crud_pagination_search_filter_sort_and_duplicates(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify full Fakultas CRUD lifecycle by Ketua Komisi I, duplicates, filtering, sorting, soft delete."""
    _reset_limiter()
    _cleanup_wave43_data(isolated_test_db)
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as client:
            csrf = _login_koordinator(client)
            headers = _csrf_headers(csrf)

            # Create 3 faculties
            r1 = client.post(
                "/api/v1/admin/meta/faculties",
                headers=headers,
                json={"kode": "fki", "nama": "Fakultas Komunikasi dan Informatika"},
            )
            assert r1.status_code == 201, r1.text
            f1 = r1.json()["item"]
            assert f1["kode"] == "FKI"
            assert f1["is_active"] is True
            assert f1["deleted_at"] is None

            r2 = client.post(
                "/api/v1/admin/meta/faculties",
                headers=headers,
                json={"kode": "FH", "nama": "Fakultas Hukum"},
            )
            assert r2.status_code == 201
            f2 = r2.json()["item"]

            r3 = client.post(
                "/api/v1/admin/meta/faculties",
                headers=headers,
                json={"kode": "FEB", "nama": "Fakultas Ekonomi dan Bisnis", "is_active": False},
            )
            assert r3.status_code == 201
            f3 = r3.json()["item"]
            assert f3["is_active"] is False

            # Duplicate nama (case-insensitive) -> 409
            r_dup_name = client.post(
                "/api/v1/admin/meta/faculties",
                headers=headers,
                json={"kode": "FKI2", "nama": "fakultas komunikasi dan informatika"},
            )
            assert r_dup_name.status_code == 409
            assert r_dup_name.json()["code"] == "FACULTY_NAME_ALREADY_EXISTS"

            # Duplicate kode (case-insensitive) -> 409
            r_dup_code = client.post(
                "/api/v1/admin/meta/faculties",
                headers=headers,
                json={"kode": "fh", "nama": "Fakultas Lain"},
            )
            assert r_dup_code.status_code == 409
            assert r_dup_code.json()["code"] == "FACULTY_CODE_ALREADY_EXISTS"

            # Validation errors: extra field, invalid code, empty PATCH, null required
            assert (
                client.post(
                    "/api/v1/admin/meta/faculties",
                    headers=headers,
                    json={"nama": "Valid Name", "unknown_field": 1},
                ).status_code
                == 422
            )
            assert (
                client.post(
                    "/api/v1/admin/meta/faculties",
                    headers=headers,
                    json={"kode": "BAD CODE!", "nama": "Valid Name"},
                ).status_code
                == 422
            )
            assert (
                client.patch(
                    f"/api/v1/admin/meta/faculties/{f1['id']}",
                    headers=headers,
                    json={},
                ).status_code
                == 422
            )
            assert (
                client.patch(
                    f"/api/v1/admin/meta/faculties/{f1['id']}",
                    headers=headers,
                    json={"nama": None},
                ).status_code
                == 422
            )

            # Public /meta/faculties exposes ONLY active non-deleted items without audit fields
            r_pub = client.get("/api/v1/meta/faculties")
            assert r_pub.status_code == 200
            pub_items = r_pub.json()["faculties"]
            assert [x["id"] for x in pub_items] == [f1["id"], f2["id"]]
            assert set(pub_items[0].keys()) == {"id", "kode", "nama"}

            # Admin list: pagination, search, status filter, sort
            r_page1 = client.get(
                "/api/v1/admin/meta/faculties",
                params={"page": 1, "limit": 2, "sort_by": "nama", "sort_order": "asc"},
            )
            assert r_page1.status_code == 200
            body_p1 = r_page1.json()
            assert body_p1["meta"]["total_items"] == 3
            assert body_p1["meta"]["total_pages"] == 2
            assert body_p1["meta"]["has_next"] is True
            assert [x["kode"] for x in body_p1["items"]] == ["FEB", "FH"]

            r_search = client.get("/api/v1/admin/meta/faculties", params={"search": "informatika"})
            assert r_search.status_code == 200
            assert [x["id"] for x in r_search.json()["items"]] == [f1["id"]]

            r_inactive = client.get("/api/v1/admin/meta/faculties", params={"status": "inactive"})
            assert r_inactive.status_code == 200
            assert [x["id"] for x in r_inactive.json()["items"]] == [f3["id"]]

            # Invalid filter/sort parameters -> 400
            assert (
                client.get("/api/v1/admin/meta/faculties", params={"status": "unknown"}).json()["code"]
                == "INVALID_STATUS_FILTER"
            )
            assert (
                client.get("/api/v1/admin/meta/faculties", params={"sort_by": "hacked"}).json()["code"]
                == "INVALID_SORT_FIELD"
            )
            assert (
                client.get("/api/v1/admin/meta/faculties", params={"sort_order": "sideways"}).json()["code"]
                == "INVALID_SORT_ORDER"
            )

            # Detail + Update + Deactivate
            r_det = client.get(f"/api/v1/admin/meta/faculties/{f2['id']}")
            assert r_det.status_code == 200
            assert r_det.json()["is_referenced"] is False
            assert r_det.json()["references"] == {
                "program_studi": 0,
                "aspirasi": 0,
                "profil_mahasiswa": 0,
            }

            r_upd = client.patch(
                f"/api/v1/admin/meta/faculties/{f2['id']}",
                headers=headers,
                json={"nama": "Fakultas Hukum UMS", "is_active": False},
            )
            assert r_upd.status_code == 200
            assert r_upd.json()["item"]["nama"] == "Fakultas Hukum UMS"
            assert r_upd.json()["item"]["is_active"] is False

            # Soft delete unreferenced faculty -> 200, row persists in DB with deleted_at set
            r_del = client.delete(f"/api/v1/admin/meta/faculties/{f3['id']}", headers=headers)
            assert r_del.status_code == 200
            assert r_del.json()["item"]["is_active"] is False
            assert r_del.json()["item"]["deleted_at"] is not None

            # Soft-deleted record hidden from default detail & list, visible with include_deleted=true
            assert client.get(f"/api/v1/admin/meta/faculties/{f3['id']}").status_code == 404
            r_det_deleted = client.get(
                f"/api/v1/admin/meta/faculties/{f3['id']}",
                params={"include_deleted": "true"},
            )
            assert r_det_deleted.status_code == 200
            assert r_det_deleted.json()["item"]["deleted_at"] is not None

            # Confirm row physically remains in DB (zero hard delete)
            async def _check_row(session: AsyncSession) -> bool:
                row = (
                    await session.execute(select(Fakultas).where(Fakultas.id == f3["id"]))
                ).scalar_one_or_none()
                return row is not None and row.deleted_at is not None

            assert isolated_test_db.run_sync(_check_row) is True
    finally:
        _cleanup_wave43_data(isolated_test_db)


# ===========================================================================
# 3. Program Studi CRUD, Parent Fakultas Relation & Cascading Public Meta
# ===========================================================================


def test_wave43_study_program_crud_faculty_relation_and_cascading_meta(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify ProgramStudi CRUD by Ketua Komisi I, faculty relation checks, and cascading /meta."""
    _reset_limiter()
    _cleanup_wave43_data(isolated_test_db)
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as client:
            csrf = _login_koordinator(client)
            headers = _csrf_headers(csrf)

            f_fki = client.post(
                "/api/v1/admin/meta/faculties",
                headers=headers,
                json={"kode": "FKI", "nama": "Fakultas Komunikasi dan Informatika"},
            ).json()["item"]
            f_fh = client.post(
                "/api/v1/admin/meta/faculties",
                headers=headers,
                json={"kode": "FH", "nama": "Fakultas Hukum"},
            ).json()["item"]
            f_inactive = client.post(
                "/api/v1/admin/meta/faculties",
                headers=headers,
                json={"kode": "NONAKTIF", "nama": "Fakultas Nonaktif", "is_active": False},
            ).json()["item"]

            # Non-existent faculty -> 404 FACULTY_NOT_FOUND
            r_nf = client.post(
                "/api/v1/admin/meta/study-programs",
                headers=headers,
                json={"fakultas_id": 999999, "nama": "Teknik Informatika", "jenjang": "S1"},
            )
            assert r_nf.status_code == 404
            assert r_nf.json()["code"] == "FACULTY_NOT_FOUND"

            # Active study program under inactive faculty -> 422 FACULTY_INACTIVE
            r_inact = client.post(
                "/api/v1/admin/meta/study-programs",
                headers=headers,
                json={"fakultas_id": f_inactive["id"], "nama": "Prodi X", "jenjang": "S1"},
            )
            assert r_inact.status_code == 422
            assert r_inact.json()["code"] == "FACULTY_INACTIVE"

            # Valid creations: same nama allowed with different jenjang
            p_inf = client.post(
                "/api/v1/admin/meta/study-programs",
                headers=headers,
                json={
                    "fakultas_id": f_fki["id"],
                    "kode": "L200",
                    "nama": "Teknik Informatika",
                    "jenjang": "S1",
                },
            )
            assert p_inf.status_code == 201, p_inf.text
            p1 = p_inf.json()["item"]
            assert p1["fakultas_kode"] == "FKI"
            assert p1["fakultas_nama"] == "Fakultas Komunikasi dan Informatika"

            p_ih_s1 = client.post(
                "/api/v1/admin/meta/study-programs",
                headers=headers,
                json={
                    "fakultas_id": f_fh["id"],
                    "kode": "C100",
                    "nama": "Ilmu Hukum",
                    "jenjang": "S1",
                },
            ).json()["item"]

            p_ih_s2 = client.post(
                "/api/v1/admin/meta/study-programs",
                headers=headers,
                json={
                    "fakultas_id": f_fh["id"],
                    "kode": "C200",
                    "nama": "Ilmu Hukum",
                    "jenjang": "S2",
                },
            )
            assert p_ih_s2.status_code == 201
            p3 = p_ih_s2.json()["item"]

            # Duplicate (fakultas_id, nama, jenjang) -> 409 STUDY_PROGRAM_ALREADY_EXISTS
            r_dup_id = client.post(
                "/api/v1/admin/meta/study-programs",
                headers=headers,
                json={"fakultas_id": f_fh["id"], "nama": "ilmu hukum", "jenjang": "s1"},
            )
            assert r_dup_id.status_code == 409
            assert r_dup_id.json()["code"] == "STUDY_PROGRAM_ALREADY_EXISTS"

            # Duplicate kode -> 409 STUDY_PROGRAM_CODE_ALREADY_EXISTS
            r_dup_kode = client.post(
                "/api/v1/admin/meta/study-programs",
                headers=headers,
                json={"fakultas_id": f_fki["id"], "kode": "l200", "nama": "Sistem Informasi", "jenjang": "S1"},
            )
            assert r_dup_kode.status_code == 409
            assert r_dup_kode.json()["code"] == "STUDY_PROGRAM_CODE_ALREADY_EXISTS"

            # Admin list filtered by fakultas_id & jenjang
            r_list = client.get(
                "/api/v1/admin/meta/study-programs",
                params={"fakultas_id": f_fh["id"], "jenjang": "S2"},
            )
            assert r_list.status_code == 200
            assert [x["id"] for x in r_list.json()["items"]] == [p3["id"]]

            # Public cascading dropdown ?fakultas_id=...
            r_pub_fki = client.get(
                "/api/v1/meta/study-programs",
                params={"fakultas_id": f_fki["id"]},
            )
            assert r_pub_fki.status_code == 200
            assert [x["id"] for x in r_pub_fki.json()["study_programs"]] == [p1["id"]]
            assert set(r_pub_fki.json()["study_programs"][0].keys()) == {
                "id",
                "fakultas_id",
                "kode",
                "nama",
                "jenjang",
            }

            # Deactivating parent faculty hides its study programs from public /meta/study-programs
            assert (
                client.patch(
                    f"/api/v1/admin/meta/faculties/{f_fh['id']}",
                    headers=headers,
                    json={"is_active": False},
                ).status_code
                == 200
            )
            r_pub_after = client.get("/api/v1/meta/study-programs")
            assert [x["id"] for x in r_pub_after.json()["study_programs"]] == [p1["id"]]

            # Cannot activate study program while parent faculty is inactive -> 422
            assert (
                client.patch(
                    f"/api/v1/admin/meta/study-programs/{p_ih_s1['id']}",
                    headers=headers,
                    json={"is_active": False},
                ).status_code
                == 200
            )
            r_react = client.patch(
                f"/api/v1/admin/meta/study-programs/{p_ih_s1['id']}",
                headers=headers,
                json={"is_active": True},
            )
            assert r_react.status_code == 422
            assert r_react.json()["code"] == "FACULTY_INACTIVE"

            # Soft-delete unreferenced study program
            r_del = client.delete(f"/api/v1/admin/meta/study-programs/{p3['id']}", headers=headers)
            assert r_del.status_code == 200
            assert r_del.json()["item"]["deleted_at"] is not None
    finally:
        _cleanup_wave43_data(isolated_test_db)


# ===========================================================================
# 4. Lokasi Kejadian CRUD, Normalization & Public Meta
# ===========================================================================


def test_wave43_location_crud_normalization_duplicates_and_public_meta(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify LokasiKejadian CRUD by Ketua Komisi I, lantai normalization, duplicates, and /meta."""
    _reset_limiter()
    _cleanup_wave43_data(isolated_test_db)
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as client:
            csrf = _login_koordinator(client)
            headers = _csrf_headers(csrf)

            # Create location with empty/None lantai -> normalized to ""
            r1 = client.post(
                "/api/v1/admin/meta/locations",
                headers=headers,
                json={"nama_gedung": "Gedung J", "lantai": None, "keterangan": "Area utama Gedung J"},
            )
            assert r1.status_code == 201, r1.text
            loc1 = r1.json()["item"]
            assert loc1["lantai"] == ""

            # Duplicate (Gedung J, "") must be rejected -> 409 LOCATION_ALREADY_EXISTS
            r_dup_empty = client.post(
                "/api/v1/admin/meta/locations",
                headers=headers,
                json={"nama_gedung": "gedung j", "lantai": "   "},
            )
            assert r_dup_empty.status_code == 409
            assert r_dup_empty.json()["code"] == "LOCATION_ALREADY_EXISTS"

            # Same building with different floor succeeds
            r2 = client.post(
                "/api/v1/admin/meta/locations",
                headers=headers,
                json={"nama_gedung": "Gedung J", "lantai": "Lantai 2", "keterangan": "Lab FKI"},
            )
            assert r2.status_code == 201
            loc2 = r2.json()["item"]

            r3 = client.post(
                "/api/v1/admin/meta/locations",
                headers=headers,
                json={"nama_gedung": "Gedung Induk Siti Walidah", "lantai": "Lantai 1"},
            )
            assert r3.status_code == 201
            loc3 = r3.json()["item"]

            # Public /meta/locations sorted by nama_gedung, lantai, id without audit fields
            r_pub = client.get("/api/v1/meta/locations")
            assert r_pub.status_code == 200
            pub_locs = r_pub.json()["locations"]
            assert [x["id"] for x in pub_locs] == [loc3["id"], loc1["id"], loc2["id"]]
            assert set(pub_locs[0].keys()) == {"id", "nama_gedung", "lantai", "keterangan"}

            # Admin search + update + deactivate + soft delete
            r_search = client.get(
                "/api/v1/admin/meta/locations",
                params={"search": "walidah", "sort_by": "nama_gedung", "sort_order": "desc"},
            )
            assert r_search.status_code == 200
            assert [x["id"] for x in r_search.json()["items"]] == [loc3["id"]]

            r_upd = client.patch(
                f"/api/v1/admin/meta/locations/{loc2['id']}",
                headers=headers,
                json={"keterangan": "Ruang Lab Komputer FKI", "is_active": False},
            )
            assert r_upd.status_code == 200
            assert r_upd.json()["item"]["is_active"] is False

            # Updating loc1 to duplicate loc2's (nama_gedung, lantai) -> 409
            r_upd_dup = client.patch(
                f"/api/v1/admin/meta/locations/{loc1['id']}",
                headers=headers,
                json={"lantai": "lantai 2"},
            )
            assert r_upd_dup.status_code == 409
            assert r_upd_dup.json()["code"] == "LOCATION_ALREADY_EXISTS"

            # Soft delete unreferenced location
            r_del = client.delete(f"/api/v1/admin/meta/locations/{loc3['id']}", headers=headers)
            assert r_del.status_code == 200
            assert r_del.json()["item"]["deleted_at"] is not None
    finally:
        _cleanup_wave43_data(isolated_test_db)


# ===========================================================================
# 5. Kategori Aspirasi CRUD & Sync with GET /api/v1/meta/categories
# ===========================================================================


def test_wave43_category_crud_and_public_meta_categories_sync(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify Kategori CRUD by Ketua Komisi I and real-time reflection in GET /api/v1/meta/categories."""
    _reset_limiter()
    _cleanup_wave43_data(isolated_test_db)
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as client:
            csrf = _login_koordinator(client)
            headers = _csrf_headers(csrf)

            # Create new category
            cat_name = f"{_TEST_CATEGORY_PREFIX}Layanan Digital Kampus"
            r_create = client.post(
                "/api/v1/admin/meta/categories",
                headers=headers,
                json={
                    "nama": cat_name,
                    "deskripsi": "Kendala SIA, Wi-Fi, dan sistem akademik daring.",
                    "target_sla_hari": 4,
                },
            )
            assert r_create.status_code == 201, r_create.text
            cat = r_create.json()["item"]
            assert cat["target_sla_hari"] == 4
            assert cat["is_active"] is True

            # Duplicate nama (case-insensitive) -> 409
            r_dup = client.post(
                "/api/v1/admin/meta/categories",
                headers=headers,
                json={"nama": cat_name.lower(), "target_sla_hari": 5},
            )
            assert r_dup.status_code == 409
            assert r_dup.json()["code"] == "CATEGORY_NAME_ALREADY_EXISTS"

            # Invalid SLA bounds -> 422
            assert (
                client.post(
                    "/api/v1/admin/meta/categories",
                    headers=headers,
                    json={"nama": f"{_TEST_CATEGORY_PREFIX}BadSLA1", "target_sla_hari": 0},
                ).status_code
                == 422
            )
            assert (
                client.post(
                    "/api/v1/admin/meta/categories",
                    headers=headers,
                    json={"nama": f"{_TEST_CATEGORY_PREFIX}BadSLA2", "target_sla_hari": 256},
                ).status_code
                == 422
            )

            # Appears in public GET /api/v1/meta/categories
            pub_ids = [c["id"] for c in client.get("/api/v1/meta/categories").json()["categories"]]
            assert cat["id"] in pub_ids

            # Update SLA & deactivate -> disappears from GET /api/v1/meta/categories
            r_upd = client.patch(
                f"/api/v1/admin/meta/categories/{cat['id']}",
                headers=headers,
                json={"target_sla_hari": 10, "is_active": False},
            )
            assert r_upd.status_code == 200
            assert r_upd.json()["item"]["target_sla_hari"] == 10
            assert r_upd.json()["item"]["is_active"] is False

            pub_ids_after = [c["id"] for c in client.get("/api/v1/meta/categories").json()["categories"]]
            assert cat["id"] not in pub_ids_after

            # Admin list search + sorting
            r_list = client.get(
                "/api/v1/admin/meta/categories",
                params={"search": _TEST_CATEGORY_PREFIX, "sort_by": "target_sla_hari", "sort_order": "desc"},
            )
            assert r_list.status_code == 200
            assert [x["id"] for x in r_list.json()["items"]] == [cat["id"]]

            # Soft delete unreferenced category
            r_del = client.delete(f"/api/v1/admin/meta/categories/{cat['id']}", headers=headers)
            assert r_del.status_code == 200
            assert r_del.json()["item"]["deleted_at"] is not None
    finally:
        _cleanup_wave43_data(isolated_test_db)


# ===========================================================================
# 6. Referenced Master Data Protection (Aspirasi / Child Prodi / ML / Isu)
# ===========================================================================


def test_wave43_referenced_master_data_protection_and_deactivate_fallback(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify referenced master records block DELETE (409 MASTER_DATA_IN_USE) while allowing safe PATCH deactivation."""
    _reset_limiter()
    _cleanup_wave43_data(isolated_test_db)
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as client:
            csrf = _login_koordinator(client)
            headers = _csrf_headers(csrf)

            # Create all 4 master items via API
            fak = client.post(
                "/api/v1/admin/meta/faculties",
                headers=headers,
                json={"kode": "FKI", "nama": "Fakultas Komunikasi dan Informatika"},
            ).json()["item"]
            fak_alt = client.post(
                "/api/v1/admin/meta/faculties",
                headers=headers,
                json={"kode": "FT", "nama": "Fakultas Teknik"},
            ).json()["item"]
            prodi = client.post(
                "/api/v1/admin/meta/study-programs",
                headers=headers,
                json={"fakultas_id": fak["id"], "kode": "L200", "nama": "Teknik Informatika", "jenjang": "S1"},
            ).json()["item"]
            prodi_child_only = client.post(
                "/api/v1/admin/meta/study-programs",
                headers=headers,
                json={"fakultas_id": fak_alt["id"], "kode": "D100", "nama": "Teknik Sipil", "jenjang": "S1"},
            ).json()["item"]
            loc = client.post(
                "/api/v1/admin/meta/locations",
                headers=headers,
                json={"nama_gedung": "Gedung J", "lantai": "Lantai 3"},
            ).json()["item"]
            cat = client.post(
                "/api/v1/admin/meta/categories",
                headers=headers,
                json={"nama": f"{_TEST_CATEGORY_PREFIX}Kategori Terpakai", "target_sla_hari": 5},
            ).json()["item"]
            cat_ml = client.post(
                "/api/v1/admin/meta/categories",
                headers=headers,
                json={"nama": f"{_TEST_CATEGORY_PREFIX}Kategori Prediksi ML", "target_sla_hari": 5},
            ).json()["item"]

            # Insert an Aspirasi referencing fak, prodi, loc, cat + PrediksiML referencing cat_ml
            async def _seed_references(session: AsyncSession) -> int:
                async with session.begin():
                    asp = Aspirasi(
                        kode_pelacakan="ASP-UMS-2026-W43REF01",
                        judul="Pengujian Integritas Referensi Master Data",
                        isi="Isi aspirasi pengujian untuk memastikan data master terpakai tidak dapat dihapus permanen.",
                        mode_identitas=ModeIdentitas.ANONIM,
                        fakultas_id=fak["id"],
                        program_studi_id=prodi["id"],
                        lokasi_id=loc["id"],
                        kategori_id=cat["id"],
                        status=StatusAspirasi.DITERIMA,
                        status_verifikasi=StatusVerifikasi.MENUNGGU_VERIFIKASI,
                    )
                    session.add(asp)
                    await session.flush()

                    pred = PrediksiML(
                        aspirasi_id=asp.id,
                        prediksi_kategori_id=cat_ml["id"],
                        status_inferensi=StatusInferensiML.BERHASIL,
                        status_validasi=StatusValidasiML.PENDING,
                    )
                    session.add(pred)
                    return int(asp.id)

            asp_id = isolated_test_db.run_sync(_seed_references)

            # 1. Detail endpoints expose is_referenced=True & accurate counts
            det_fak = client.get(f"/api/v1/admin/meta/faculties/{fak['id']}").json()
            assert det_fak["is_referenced"] is True
            assert det_fak["references"]["aspirasi"] == 1
            assert det_fak["references"]["program_studi"] == 1

            det_prodi = client.get(f"/api/v1/admin/meta/study-programs/{prodi['id']}").json()
            assert det_prodi["is_referenced"] is True
            assert det_prodi["references"]["aspirasi"] == 1

            det_loc = client.get(f"/api/v1/admin/meta/locations/{loc['id']}").json()
            assert det_loc["is_referenced"] is True
            assert det_loc["references"]["aspirasi"] == 1

            det_cat = client.get(f"/api/v1/admin/meta/categories/{cat['id']}").json()
            assert det_cat["is_referenced"] is True
            assert det_cat["references"]["aspirasi"] == 1

            # 2. DELETE blocked with 409 MASTER_DATA_IN_USE for all referenced items (including ML ref)
            for path in (
                f"/api/v1/admin/meta/faculties/{fak['id']}",
                f"/api/v1/admin/meta/study-programs/{prodi['id']}",
                f"/api/v1/admin/meta/locations/{loc['id']}",
                f"/api/v1/admin/meta/categories/{cat['id']}",
                f"/api/v1/admin/meta/categories/{cat_ml['id']}",
                f"/api/v1/admin/meta/faculties/{fak_alt['id']}",  # referenced by child prodi
            ):
                r_del = client.delete(path, headers=headers)
                assert r_del.status_code == 409, (path, r_del.text)
                body = r_del.json()
                assert body["code"] == "MASTER_DATA_IN_USE"
                assert "references" in body["details"]

            # 3. Reparenting referenced ProgramStudi to another faculty blocked -> 409 MASTER_DATA_IN_USE
            r_reparent = client.patch(
                f"/api/v1/admin/meta/study-programs/{prodi['id']}",
                headers=headers,
                json={"fakultas_id": fak_alt["id"]},
            )
            assert r_reparent.status_code == 409
            assert r_reparent.json()["code"] == "MASTER_DATA_IN_USE"

            # 4. Safe deactivation via PATCH {is_active: false} succeeds on all 4 referenced items
            for path in (
                f"/api/v1/admin/meta/faculties/{fak['id']}",
                f"/api/v1/admin/meta/study-programs/{prodi['id']}",
                f"/api/v1/admin/meta/locations/{loc['id']}",
                f"/api/v1/admin/meta/categories/{cat['id']}",
            ):
                r_deact = client.patch(path, headers=headers, json={"is_active": False})
                assert r_deact.status_code == 200, (path, r_deact.text)
                assert r_deact.json()["item"]["is_active"] is False
                assert r_deact.json()["item"]["deleted_at"] is None

            # Deactivated referenced items no longer appear in public /meta/* dropdowns
            assert fak["id"] not in [x["id"] for x in client.get("/api/v1/meta/faculties").json()["faculties"]]
            assert prodi["id"] not in [x["id"] for x in client.get("/api/v1/meta/study-programs").json()["study_programs"]]
            assert loc["id"] not in [x["id"] for x in client.get("/api/v1/meta/locations").json()["locations"]]
            assert cat["id"] not in [x["id"] for x in client.get("/api/v1/meta/categories").json()["categories"]]

            # Historical Aspirasi row & all FKs remain 100% intact in DB
            async def _verify_aspiration_intact(session: AsyncSession) -> bool:
                row = (
                    await session.execute(select(Aspirasi).where(Aspirasi.id == asp_id))
                ).scalar_one_or_none()
                return (
                    row is not None
                    and row.fakultas_id == fak["id"]
                    and row.program_studi_id == prodi["id"]
                    and row.lokasi_id == loc["id"]
                    and row.kategori_id == cat["id"]
                )

            assert isolated_test_db.run_sync(_verify_aspiration_intact) is True

            # 5. Once unreferenced child prodi is soft-deleted, parent fak_alt can be soft-deleted too
            assert (
                client.delete(
                    f"/api/v1/admin/meta/study-programs/{prodi_child_only['id']}",
                    headers=headers,
                ).status_code
                == 200
            )
            r_del_fak_alt = client.delete(
                f"/api/v1/admin/meta/faculties/{fak_alt['id']}",
                headers=headers,
            )
            assert r_del_fak_alt.status_code == 200
            assert r_del_fak_alt.json()["item"]["deleted_at"] is not None
    finally:
        _cleanup_wave43_data(isolated_test_db)
