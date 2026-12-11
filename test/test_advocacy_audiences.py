"""Unit, Integration, RBAC, CSRF, and Privacy tests for Stage 2: Audiensi Management."""

import asyncio
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import json
from typing import Iterator

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rate_limiter import default_rate_limiter
from app.core.security import hash_password
from app.main import app
from app.models import (
    Aspirasi,
    Audiensi,
    AudiensiAspirasi,
    Kategori,
    ModeIdentitas,
    Pengguna,
    PeranPengguna,
    Permission,
    Role,
    RolePermission,
    StatusAspirasi,
    StatusVerifikasi,
    UrgensiAspirasi,
)
from app.modules.rbac.constants import PermissionCode
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_SUPER_ADMIN_EMAIL = "aud.superadmin@dpm.ums.ac.id"
_SUPER_ADMIN_PW = "AudSuperAdmin!2026"
_INACTIVE_STAFF_EMAIL = "aud.inactive@dpm.ums.ac.id"
_INACTIVE_STAFF_PW = "AudInactive!2026"


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


def _login(client: TestClient, identifier: str, password: str) -> str:
    res = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
    )
    assert res.status_code == 200, res.text
    csrf = client.cookies.get(settings.CSRF_COOKIE_NAME)
    assert csrf
    return csrf


def _cleanup_audience_data(isolated_test_db: TestDatabaseContext) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(AudiensiAspirasi))
            await session.execute(delete(Audiensi))
            await session.execute(delete(Aspirasi))
            await session.execute(
                delete(Pengguna).where(
                    Pengguna.email.in_([_SUPER_ADMIN_EMAIL, _INACTIVE_STAFF_EMAIL])
                )
            )

    isolated_test_db.run_sync(_op)


@contextmanager
def _temp_role_permission(
    isolated_test_db: TestDatabaseContext,
    *,
    role_code: str,
    perm_code: str,
    grant: bool,
) -> Iterator[None]:
    async def _toggle(session: AsyncSession, do_grant: bool) -> bool:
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
            if do_grant and existing is None:
                session.add(RolePermission(role_id=role_row.id, permission_id=perm_row.id))
                return True
            if not do_grant and existing is not None:
                await session.delete(existing)
                return True
            return False

    changed = isolated_test_db.run_sync(lambda s: _toggle(s, grant))
    try:
        yield
    finally:
        if changed:
            isolated_test_db.run_sync(lambda s: _toggle(s, not grant))


def _seed_audience_fixtures(isolated_test_db: TestDatabaseContext) -> dict[str, int]:
    now_utc = datetime.now(timezone.utc)

    async def _op(session: AsyncSession) -> dict[str, int]:
        async with session.begin():
            koor = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_COORDINATOR_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            anggota = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_MEMBER_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            mhs = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_STUDENT_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()

            sa = Pengguna(
                nama="Super Admin Aud",
                email=_SUPER_ADMIN_EMAIL,
                kata_sandi=hash_password(_SUPER_ADMIN_PW),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SAAUD01",
                status_aktif=True,
            )
            inactive_staff = Pengguna(
                nama="Staff Nonaktif Aud",
                email=_INACTIVE_STAFF_EMAIL,
                kata_sandi=hash_password(_INACTIVE_STAFF_PW),
                peran=PeranPengguna.ANGGOTA,
                nomor_induk="INAUD01",
                status_aktif=False,
            )
            session.add_all([sa, inactive_staff])
            await session.flush()

            cat = (
                await session.execute(
                    select(Kategori)
                    .where(Kategori.is_active.is_(True), Kategori.deleted_at.is_(None))
                    .order_by(Kategori.id.asc())
                )
            ).scalars().first()
            assert cat is not None

            a1 = Aspirasi(
                kode_pelacakan="ASP-AUD-001",
                nomor_kasus="KAS-AUD-001",
                judul="Gangguan Portal KRS Semester Ganjil",
                isi="Narasi aspirasi satu",
                mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                nama_pelapor="PII_NAMA_TIDAK_BOLEH_BOCOR",
                nim_pelapor="L200230701",
                email_pelapor="l200230701@student.ums.ac.id",
                whatsapp_pelapor="081277770001",
                kategori_id=cat.id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.DITINDAKLANJUTI,
                urgensi=UrgensiAspirasi.TINGGI,
                created_at=now_utc - timedelta(days=2),
            )
            a2 = Aspirasi(
                kode_pelacakan="ASP-AUD-002",
                judul="Permintaan perbaikan jaringan Wi-Fi",
                isi="Narasi aspirasi dua",
                mode_identitas=ModeIdentitas.ANONIM,
                kategori_id=cat.id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.DITERIMA,
                status=StatusAspirasi.DITERIMA,
                urgensi=UrgensiAspirasi.SEDANG,
                created_at=now_utc - timedelta(days=1),
            )
            a3_secret = Aspirasi(
                kode_pelacakan="ASP-AUD-003",
                judul="JUDUL_RAHASIA_SENSITIF_HARUS_DISENSOR",
                isi="Narasi rahasia",
                mode_identitas=ModeIdentitas.ANONIM,
                is_rahasia=True,
                kategori_id=cat.id,
                unit_tujuan="Satgas PPKPT",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.DITINJAU,
                urgensi=UrgensiAspirasi.KRITIS,
                created_at=now_utc - timedelta(hours=12),
            )
            a_deleted = Aspirasi(
                kode_pelacakan="ASP-AUD-DEL",
                judul="Aspirasi Terhapus",
                isi="Sudah dihapus",
                mode_identitas=ModeIdentitas.ANONIM,
                kategori_id=cat.id,
                deleted_at=now_utc - timedelta(hours=1),
            )
            session.add_all([a1, a2, a3_secret, a_deleted])
            await session.flush()

            return {
                "koor_id": int(koor.id),
                "anggota_id": int(anggota.id),
                "mhs_id": int(mhs.id),
                "sa_id": int(sa.id),
                "inactive_staff_id": int(inactive_staff.id),
                "a1_id": int(a1.id),
                "a2_id": int(a2.id),
                "a3_secret_id": int(a3_secret.id),
                "a_deleted_id": int(a_deleted.id),
            }

    return isolated_test_db.run_sync(_op)


def test_audience_crud_pivot_dedup_validation_and_soft_delete(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify audience CRUD, multi-aspiration dedup, pivot updates, time/unit/leader validations, & soft delete."""
    _reset_limiter()
    _cleanup_audience_data(isolated_test_db)
    ids = _seed_audience_fixtures(isolated_test_db)

    try:
        with TestClient(app) as client:
            csrf = _login(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)

            # 1. Negative validation checks
            # 1a. Non-canonical target unit -> 400 INVALID_TARGET_UNIT
            r_bad_unit = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Unit Tidak Valid",
                    "tanggal": "2026-12-15",
                    "unit_tujuan": "Unit Fiktif Luar Kampus",
                },
            )
            assert r_bad_unit.status_code == 400
            assert r_bad_unit.json()["code"] == "INVALID_TARGET_UNIT"

            # 1b. Conflicting waktu_label + waktu_mulai -> 400 INVALID_TIME_INPUT
            r_bad_time_mix = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Konflik Waktu",
                    "tanggal": "2026-12-15",
                    "waktu_label": "Pagi",
                    "waktu_mulai": "09:00:00",
                    "waktu_selesai": "11:00:00",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                },
            )
            assert r_bad_time_mix.status_code == 400
            assert r_bad_time_mix.json()["code"] == "INVALID_TIME_INPUT"

            # 1c. Incomplete pair (waktu_mulai only) -> 400 INVALID_TIME_INPUT
            r_half_time = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Waktu Tidak Lengkap",
                    "tanggal": "2026-12-15",
                    "waktu_mulai": "09:00:00",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                },
            )
            assert r_half_time.status_code == 400
            assert r_half_time.json()["code"] == "INVALID_TIME_INPUT"

            # 1d. Invalid range (waktu_mulai >= waktu_selesai) -> 400 INVALID_TIME_RANGE
            r_bad_range = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Rentang Waktu Terbalik",
                    "tanggal": "2026-12-15",
                    "waktu_mulai": "13:00:00",
                    "waktu_selesai": "10:00:00",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                },
            )
            assert r_bad_range.status_code == 400
            assert r_bad_range.json()["code"] == "INVALID_TIME_RANGE"

            # 1e. Invalid leader (mahasiswa, inactive staff, missing user)
            r_mhs_lead = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Pimpinan Mahasiswa",
                    "tanggal": "2026-12-15",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    "pimpinan_id": ids["mhs_id"],
                },
            )
            assert r_mhs_lead.status_code == 400
            assert r_mhs_lead.json()["code"] == "INVALID_AUDIENCE_LEADER"

            r_inact_lead = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Pimpinan Nonaktif",
                    "tanggal": "2026-12-15",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    "pimpinan_id": ids["inactive_staff_id"],
                },
            )
            assert r_inact_lead.status_code == 400
            assert r_inact_lead.json()["code"] == "INVALID_AUDIENCE_LEADER"

            r_missing_lead = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Pimpinan Tidak Ada",
                    "tanggal": "2026-12-15",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    "pimpinan_id": 999999,
                },
            )
            assert r_missing_lead.status_code == 404
            assert r_missing_lead.json()["code"] == "USER_NOT_FOUND"

            # 1f. Linking missing or soft-deleted aspiration -> 404 ASPIRATION_NOT_FOUND
            r_bad_asp = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Aspirasi Terhapus",
                    "tanggal": "2026-12-15",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    "aspirasi_ids": [ids["a_deleted_id"]],
                },
            )
            assert r_bad_asp.status_code == 404
            assert r_bad_asp.json()["code"] == "ASPIRATION_NOT_FOUND"

            r_bad_ticket = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Tiket Palsu",
                    "tanggal": "2026-12-15",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    "related_ticket_codes": ["ASP-TIDAK-ADA"],
                },
            )
            assert r_bad_ticket.status_code == 404
            assert r_bad_ticket.json()["code"] == "ASPIRATION_NOT_FOUND"

            # 2. Valid Create with duplicate IDs/codes + waktu_mulai/waktu_selesai -> formatted WIB + deduped!
            r_create1 = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Evaluasi Portal KRS & Wi-Fi",
                    "tanggal": "2026-12-20",
                    "waktu_mulai": "09:00:00",
                    "waktu_selesai": "11:30:00",
                    "lokasi": "Ruang Rapat Rektorat Lt. 2",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    "pimpinan_id": ids["koor_id"],
                    "status": "Terjadwal",
                    "ringkasan": "Pembahasan SLA perbaikan jaringan dan Portal KRS.",
                    "aspirasi_ids": [ids["a1_id"], ids["a1_id"]],
                    "related_ticket_codes": ["asp-aud-001", "ASP-AUD-002", "ASP-AUD-003"],
                },
            )
            assert r_create1.status_code == 201, r_create1.text
            d1 = r_create1.json()["audience"]
            aud1_id = d1["id"]
            assert d1["waktu_label"] == "09:00 - 11:30 WIB"
            assert d1["pimpinan"]["id"] == ids["koor_id"]
            assert d1["linked_aspirations_count"] == 3
            assert [a["id"] for a in d1["linked_aspirations"]] == [
                ids["a1_id"],
                ids["a2_id"],
                ids["a3_secret_id"],
            ]
            # Verify zero PII & masked secret aspiration title in linked_aspirations!
            raw1 = json.dumps(d1)
            for leaked in ("PII_NAMA_TIDAK_BOLEH_BOCOR", "L200230701", "081277770001", "JUDUL_RAHASIA_SENSITIF"):
                assert leaked not in raw1
            secret_item = next(a for a in d1["linked_aspirations"] if a["id"] == ids["a3_secret_id"])
            assert secret_item["judul"] == "[Disensor — Kasus Rahasia]"

            # Create second audience for pagination & filters
            r_create2 = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Audiensi Koordinasi Satgas PPKPT",
                    "tanggal": "2026-12-22",
                    "waktu_label": "13:00 - 14:30 WIB",
                    "lokasi": "Gedung A Kampus 1",
                    "unit_tujuan": "Satgas PPKPT",
                    "pimpinan_id": ids["anggota_id"],
                    "status": "Menunggu Tindak Lanjut",
                    "aspirasi_ids": [ids["a3_secret_id"]],
                },
            )
            assert r_create2.status_code == 201
            aud2_id = r_create2.json()["audience"]["id"]

            # 3. Pagination & filters
            r_p1 = client.get("/api/v1/dashboard/audiences", params={"page": 1, "limit": 1})
            assert r_p1.status_code == 200
            j_p1 = r_p1.json()
            assert j_p1["meta"]["total_items"] == 2
            assert j_p1["meta"]["total_pages"] == 2
            assert j_p1["meta"]["has_next"] is True
            assert j_p1["data"][0]["id"] == aud2_id  # ordered tanggal DESC

            r_filt_status = client.get(
                "/api/v1/dashboard/audiences",
                params={"status": "Terjadwal", "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi"},
            )
            assert r_filt_status.status_code == 200
            assert r_filt_status.json()["meta"]["total_items"] == 1
            assert r_filt_status.json()["data"][0]["id"] == aud1_id

            r_filt_search = client.get(
                "/api/v1/dashboard/audiences",
                params={"search": "Satgas", "date_from": "2026-12-21", "date_to": "2026-12-25"},
            )
            assert r_filt_search.status_code == 200
            assert r_filt_search.json()["meta"]["total_items"] == 1
            assert r_filt_search.json()["data"][0]["id"] == aud2_id

            assert (
                client.get(
                    "/api/v1/dashboard/audiences",
                    params={"date_from": "2026-12-25", "date_to": "2026-12-20"},
                ).json()["code"]
                == "INVALID_DATE_RANGE"
            )

            # 4. Detail GET
            r_det = client.get(f"/api/v1/dashboard/audiences/{aud1_id}")
            assert r_det.status_code == 200
            assert r_det.json()["linked_aspirations_count"] == 3

            # 5. PATCH update: omitting link fields preserves existing links
            r_patch_meta = client.patch(
                f"/api/v1/dashboard/audiences/{aud1_id}",
                headers={"X-CSRF-Token": csrf},
                json={
                    "status": "Terlaksana",
                    "hasil": "Disepakati upgrade bandwidth Wi-Fi kampus dan perbaikan SLA KRS.",
                },
            )
            assert r_patch_meta.status_code == 200
            assert r_patch_meta.json()["audience"]["status"] == "Terlaksana"
            assert "upgrade bandwidth" in r_patch_meta.json()["audience"]["hasil"]
            assert r_patch_meta.json()["audience"]["linked_aspirations_count"] == 3

            # 5b. PATCH pivot sync (replace links idempotently -> keep only a2_id)
            r_patch_links = client.patch(
                f"/api/v1/dashboard/audiences/{aud1_id}",
                headers={"X-CSRF-Token": csrf},
                json={"aspirasi_ids": [ids["a2_id"], ids["a2_id"]]},
            )
            assert r_patch_links.status_code == 200
            assert r_patch_links.json()["audience"]["linked_aspirations_count"] == 1
            assert r_patch_links.json()["audience"]["linked_aspirations"][0]["id"] == ids["a2_id"]

            # Verify DB pivot table has exact 1 link for aud1_id
            async def _count_pivots(session: AsyncSession) -> int:
                rows = (
                    await session.execute(
                        select(AudiensiAspirasi).where(AudiensiAspirasi.audiensi_id == aud1_id)
                    )
                ).scalars().all()
                return len(rows)

            assert isolated_test_db.run_sync(_count_pivots) == 1

            # 6. Soft delete & post-delete behavior
            r_del = client.delete(
                f"/api/v1/dashboard/audiences/{aud1_id}",
                headers={"X-CSRF-Token": csrf},
            )
            assert r_del.status_code == 200
            assert r_del.json()["audience"]["id"] == aud1_id

            assert client.get(f"/api/v1/dashboard/audiences/{aud1_id}").status_code == 404
            assert (
                client.patch(
                    f"/api/v1/dashboard/audiences/{aud1_id}",
                    headers={"X-CSRF-Token": csrf},
                    json={"judul": "Update Deleted"},
                ).status_code
                == 404
            )
            assert (
                client.delete(
                    f"/api/v1/dashboard/audiences/{aud1_id}",
                    headers={"X-CSRF-Token": csrf},
                ).status_code
                == 404
            )
            # Only aud2_id remains visible in list
            r_list_after = client.get("/api/v1/dashboard/audiences")
            assert r_list_after.status_code == 200
            assert r_list_after.json()["meta"]["total_items"] == 1
    finally:
        _cleanup_audience_data(isolated_test_db)


def test_audience_rbac_dynamic_permissions_and_csrf_protection(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify RBAC (`advocacy.manage`), no `super_admin` bypass, dynamic DB toggle, and CSRF enforcement."""
    _reset_limiter()
    _cleanup_audience_data(isolated_test_db)
    ids = _seed_audience_fixtures(isolated_test_db)

    try:
        with TestClient(app) as client:
            # 1. Unauthenticated blocked 401
            assert client.get("/api/v1/dashboard/audiences").status_code == 401

            # 2. Mahasiswa, Anggota, and Super Admin (no auto-bypass!) blocked 403 FORBIDDEN_PERMISSION
            for email, pw in (
                (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
                (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
                (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PW),
            ):
                _reset_limiter()
                csrf_non_auth = _login(client, email, pw)
                r_get = client.get("/api/v1/dashboard/audiences")
                assert r_get.status_code == 403
                assert r_get.json()["code"] == "FORBIDDEN_PERMISSION"

                r_post = client.post(
                    "/api/v1/dashboard/audiences",
                    headers={"X-CSRF-Token": csrf_non_auth},
                    json={
                        "judul": "Unauthorized Audience",
                        "tanggal": "2026-12-20",
                        "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    },
                )
                assert r_post.status_code == 403
                assert r_post.json()["code"] == "FORBIDDEN_PERMISSION"

            # 3. Coordinator with missing/invalid CSRF rejected 403 CSRF_TOKEN_INVALID
            _reset_limiter()
            csrf_koor = _login(
                client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD
            )
            r_no_csrf = client.post(
                "/api/v1/dashboard/audiences",
                json={
                    "judul": "Missing CSRF",
                    "tanggal": "2026-12-20",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                },
            )
            assert r_no_csrf.status_code == 403

            r_ok = client.post(
                "/api/v1/dashboard/audiences",
                headers={"X-CSRF-Token": csrf_koor},
                json={
                    "judul": "Audiensi Sah Koordinator",
                    "tanggal": "2026-12-20",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    "aspirasi_ids": [ids["a1_id"]],
                },
            )
            assert r_ok.status_code == 201
            aud_id = r_ok.json()["audience"]["id"]

            # CSRF required on PATCH and DELETE too
            assert (
                client.patch(
                    f"/api/v1/dashboard/audiences/{aud_id}",
                    json={"status": "Terlaksana"},
                ).status_code
                == 403
            )
            assert client.delete(f"/api/v1/dashboard/audiences/{aud_id}").status_code == 403

            # 4. Dynamic revocation from coordinator -> immediately 403
            with _temp_role_permission(
                isolated_test_db,
                role_code="koordinator",
                perm_code=PermissionCode.ADVOCACY_MANAGE.value,
                grant=False,
            ):
                assert client.get("/api/v1/dashboard/audiences").status_code == 403

            # 5. Dynamic grant to super_admin -> granted while mapped in live DB, revoked immediately after!
            with _temp_role_permission(
                isolated_test_db,
                role_code="super_admin",
                perm_code=PermissionCode.ADVOCACY_MANAGE.value,
                grant=True,
            ):
                _reset_limiter()
                _login(client, _SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PW)
                r_dyn_ok = client.get(f"/api/v1/dashboard/audiences/{aud_id}")
                assert r_dyn_ok.status_code == 200

            r_dyn_revoked = client.get(f"/api/v1/dashboard/audiences/{aud_id}")
            assert r_dyn_revoked.status_code == 403
    finally:
        _cleanup_audience_data(isolated_test_db)
