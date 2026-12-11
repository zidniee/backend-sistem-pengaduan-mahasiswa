"""Integration, Analytics Parity, RBAC, CSRF, and Privacy tests for Advocacy Stages 3 & 4:
Bank Isu (`rekomendasi_isu`), Pemetaan Isu (`/issues/mapping`), and Agenda Parlemen (`agenda_parlemen`).
"""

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
    AgendaParlemen,
    Aspirasi,
    Audiensi,
    AudiensiAspirasi,
    Fakultas,
    Kategori,
    LokasiKejadian,
    ModeIdentitas,
    Pengguna,
    PeranPengguna,
    Permission,
    RekomendasiIsu,
    Role,
    RolePermission,
    StatusAspirasi,
    StatusVerifikasi,
    UrgensiAspirasi,
)
from app.modules.rbac.constants import PermissionCode
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_SUPER_ADMIN_EMAIL = "adv.superadmin@dpm.ums.ac.id"
_SUPER_ADMIN_PW = "AdvSuperAdmin!2026"
_INACTIVE_CAT_NAME = "Kategori Nonaktif Uji Advokasi"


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


def _cleanup_advocacy_data(isolated_test_db: TestDatabaseContext) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(AudiensiAspirasi))
            await session.execute(delete(Audiensi))
            await session.execute(delete(RekomendasiIsu))
            await session.execute(delete(AgendaParlemen))
            await session.execute(delete(Aspirasi))
            await session.execute(delete(LokasiKejadian))
            await session.execute(delete(Fakultas))
            await session.execute(
                delete(Kategori).where(Kategori.nama == _INACTIVE_CAT_NAME)
            )
            await session.execute(
                delete(Pengguna).where(Pengguna.email == _SUPER_ADMIN_EMAIL)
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


def _seed_advocacy_fixtures(isolated_test_db: TestDatabaseContext) -> dict[str, int]:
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

            sa = Pengguna(
                nama="Super Admin Adv",
                email=_SUPER_ADMIN_EMAIL,
                kata_sandi=hash_password(_SUPER_ADMIN_PW),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SAADV01",
                status_aktif=True,
            )
            inactive_cat = Kategori(
                nama=_INACTIVE_CAT_NAME,
                deskripsi="Tidak boleh dipilih untuk rekomendasi baru",
                target_sla_hari=7,
                is_active=False,
            )
            fak = Fakultas(kode="FKIP-ADV", nama="FKIP Uji Advokasi")
            lok = LokasiKejadian(nama_gedung="Gedung Induk Uji", lantai="Lantai 2")
            session.add_all([sa, inactive_cat, fak, lok])
            await session.flush()

            cats = list(
                (
                    await session.execute(
                        select(Kategori)
                        .where(Kategori.is_active.is_(True), Kategori.deleted_at.is_(None))
                        .order_by(Kategori.id.asc())
                    )
                ).scalars().all()
            )
            assert len(cats) >= 2
            cat_1, cat_2 = cats[0], cats[1]

            a1 = Aspirasi(
                kode_pelacakan="ASP-ADV-001",
                nomor_kasus="KAS-ADV-001",
                judul="Gangguan Jaringan Gedung Induk",
                isi="Wi-Fi putus berkali-kali",
                mode_identitas=ModeIdentitas.ANONIM,
                nama_pelapor="PII_NAMA_MAHASISWA_RAHASIA",
                nim_pelapor="L200230901",
                email_pelapor="l200230901@student.ums.ac.id",
                whatsapp_pelapor="081288889901",
                fakultas_id=fak.id,
                lokasi_id=lok.id,
                kategori_id=cat_1.id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.DITINDAKLANJUTI,
                urgensi=UrgensiAspirasi.TINGGI,
                created_at=now_utc - timedelta(days=3),
            )
            a2 = Aspirasi(
                kode_pelacakan="ASP-ADV-002",
                judul="Akses Portal SIA Lambat Saat KRS",
                isi="Server lambat pada jam sibuk",
                mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                nama_pelapor="PII_NAMA_TERIDENTIFIKASI_UJI",
                nim_pelapor="L200230902",
                email_pelapor="l200230902@student.ums.ac.id",
                whatsapp_pelapor="081288889902",
                fakultas_id=fak.id,
                kategori_id=cat_1.id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.DITERIMA,
                status=StatusAspirasi.DITERIMA,
                urgensi=UrgensiAspirasi.TINGGI,
                created_at=now_utc - timedelta(days=2),
            )
            a3_secret = Aspirasi(
                kode_pelacakan="ASP-ADV-003",
                judul="NARASI_RAHASIA_PPKPT_TIDAK_BOLEH_BOCOR",
                isi="Detail pengaduan sensitif rahasia",
                mode_identitas=ModeIdentitas.ANONIM,
                is_rahasia=True,
                nama_pelapor="PII_KORBAN_RAHASIA",
                nim_pelapor="L200230903",
                kategori_id=cat_2.id,
                unit_tujuan="Satgas PPKPT",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.DITINJAU,
                urgensi=UrgensiAspirasi.KRITIS,
                created_at=now_utc - timedelta(days=1),
            )
            session.add_all([a1, a2, a3_secret])
            await session.flush()

            return {
                "koor_id": int(koor.id),
                "cat_1_id": int(cat_1.id),
                "cat_2_id": int(cat_2.id),
                "inactive_cat_id": int(inactive_cat.id),
                "fak_id": int(fak.id),
                "lok_id": int(lok.id),
            }

    return isolated_test_db.run_sync(_op)


# ===========================================================================
# Stage 3 Tests: Rekomendasi Isu CRUD, Unique Code, Filters & Mapping Parity
# ===========================================================================


def test_issues_crud_duplicate_code_validation_and_mapping_parity(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify `rekomendasi_isu` CRUD, unique code guard, filters, zero-PII `/issues/mapping` & Reports parity."""
    _reset_limiter()
    _cleanup_advocacy_data(isolated_test_db)
    ids = _seed_advocacy_fixtures(isolated_test_db)

    try:
        with TestClient(app) as client:
            csrf = _login(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)

            # 1. Negative validation checks
            r_bad_cat = client.post(
                "/api/v1/dashboard/issues",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Rekomendasi Kategori Nonaktif",
                    "kategori_id": ids["inactive_cat_id"],
                    "cakupan_kampus": "Kampus 1 UMS",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    "isi_rekomendasi": "Isi rekomendasi kebijakan strategis yang panjangnya memadai.",
                },
            )
            assert r_bad_cat.status_code == 404
            assert r_bad_cat.json()["code"] == "CATEGORY_NOT_FOUND"

            r_bad_unit = client.post(
                "/api/v1/dashboard/issues",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Rekomendasi Unit Palsu",
                    "kategori_id": ids["cat_1_id"],
                    "cakupan_kampus": "Kampus 2 UMS",
                    "unit_tujuan": "Unit Luar UMS Tidak Sah",
                    "isi_rekomendasi": "Isi rekomendasi kebijakan strategis yang panjangnya memadai.",
                },
            )
            assert r_bad_unit.status_code == 400
            assert r_bad_unit.json()["code"] == "INVALID_TARGET_UNIT"

            # 2. Valid Create with auto-generated code & explicit code
            r_auto = client.post(
                "/api/v1/dashboard/issues",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Peningkatan Kapasitas Wi-Fi & Redundansi Server KRS",
                    "kategori_id": ids["cat_1_id"],
                    "cakupan_kampus": "Lintas Kampus UMS",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    "urgensi": "Tinggi",
                    "status": "Diajukan ke Rektorat",
                    "isi_rekomendasi": "Menambah access point dan load balancer menjelang minggu pengisian KRS.",
                },
            )
            assert r_auto.status_code == 201, r_auto.text
            iss_auto = r_auto.json()["issue"]
            assert iss_auto["kode"].startswith("ISU-")
            assert iss_auto["dibuat_oleh"]["id"] == ids["koor_id"]
            assert iss_auto["kategori"]["id"] == ids["cat_1_id"]

            r_explicit = client.post(
                "/api/v1/dashboard/issues",
                headers={"X-CSRF-Token": csrf},
                json={
                    "kode": "ISU-PPKPT-2026-01",
                    "judul": "Percepatan Mekanisme Perlindungan Pelapor PPKPT",
                    "kategori_id": ids["cat_2_id"],
                    "cakupan_kampus": "Seluruh Fakultas",
                    "unit_tujuan": "Satgas PPKPT",
                    "urgensi": "Kritis",
                    "status": "Kajian",
                    "isi_rekomendasi": "Menyusun SOP kanal aman terenkripsi dan pendampingan psikologis cepat.",
                },
            )
            assert r_explicit.status_code == 201
            iss_exp_id = r_explicit.json()["issue"]["id"]

            # 3. Duplicate kode rejected 409 (case-insensitive)
            r_dup = client.post(
                "/api/v1/dashboard/issues",
                headers={"X-CSRF-Token": csrf},
                json={
                    "kode": "isu-ppkpt-2026-01",
                    "judul": "Duplikat Kode Rekomendasi",
                    "kategori_id": ids["cat_2_id"],
                    "cakupan_kampus": "Kampus 1",
                    "unit_tujuan": "Satgas PPKPT",
                    "isi_rekomendasi": "Rekomendasi duplikat yang harus ditolak HTTP 409 Conflict.",
                },
            )
            assert r_dup.status_code == 409
            assert r_dup.json()["code"] == "DUPLICATE_ISSUE_CODE"

            # 4. List issues with filters + mapping_summary
            r_list = client.get(
                "/api/v1/dashboard/issues",
                params={"unit_tujuan": "Satgas PPKPT", "status": "Kajian", "cakupan_kampus": "Fakultas"},
            )
            assert r_list.status_code == 200
            j_list = r_list.json()
            assert j_list["meta"]["total_items"] == 1
            assert j_list["data"][0]["id"] == iss_exp_id
            assert j_list["mapping_summary"] is not None
            assert j_list["mapping_summary"]["total_rekomendasi"] == 1

            # 5. GET /api/v1/dashboard/issues/mapping (zero PII & exact parity with Reports Preview!)
            r_map = client.get("/api/v1/dashboard/issues/mapping")
            assert r_map.status_code == 200, r_map.text
            map_body = r_map.json()
            assert map_body["privacy_mode"] == "standar-kelembagaan"
            assert map_body["summary"]["total_isu"] == 3
            assert map_body["summary"]["tinggi_kritis"] == 3
            assert map_body["summary"]["total_rekomendasi"] == 2
            assert map_body["summary"]["recommendations_by_status"]["Diajukan ke Rektorat"] == 1
            assert map_body["summary"]["recommendations_by_status"]["Kajian"] == 1

            # Confirm clusters match `(cat_1, STI, Tinggi)` with 2 aspirations + 1 linked recommendation
            sti_cluster = next(
                c
                for c in map_body["clusters"]
                if c["unit_tujuan"] == "Direktorat Sistem dan Teknologi Informasi"
            )
            assert sti_cluster["jumlah_aspirasi"] == 2
            assert len(sti_cluster["rekomendasi_terkait"]) == 1
            assert sti_cluster["rekomendasi_terkait"][0]["kode"] == iss_auto["kode"]

            # Strictly ZERO PII or secret aspiration narrative anywhere in /issues/mapping!
            raw_map = json.dumps(map_body)
            for forbidden in (
                "PII_NAMA_MAHASISWA_RAHASIA",
                "PII_NAMA_TERIDENTIFIKASI_UJI",
                "PII_KORBAN_RAHASIA",
                "L200230901",
                "L200230902",
                "081288889901",
                "NARASI_RAHASIA_PPKPT_TIDAK_BOLEH_BOCOR",
            ):
                assert forbidden not in raw_map

            # Parity check against GET /api/v1/dashboard/reports/pemetaan-isu/preview
            r_rep = client.get("/api/v1/dashboard/reports/pemetaan-isu/preview")
            assert r_rep.status_code == 200
            rep_sum = r_rep.json()["summary"]
            assert rep_sum["total_isu"] == map_body["summary"]["total_isu"]
            assert rep_sum["tinggi_kritis"] == map_body["summary"]["tinggi_kritis"]
            assert rep_sum["total_rekomendasi"] == map_body["summary"]["total_rekomendasi"]
            assert rep_sum["dominant_unit_name"] == map_body["summary"]["dominant_unit_name"]

            # Invalid combination filter on /issues/mapping rejected cleanly
            assert (
                client.get(
                    "/api/v1/dashboard/issues/mapping",
                    params={"period": "2026", "date_from": "2026-12-01"},
                ).json()["code"]
                == "INVALID_FILTER_COMBINATION"
            )

            # 6. Detail, PATCH status update & soft delete
            r_det = client.get(f"/api/v1/dashboard/issues/{iss_exp_id}")
            assert r_det.status_code == 200
            assert r_det.json()["kode"] == "ISU-PPKPT-2026-01"

            r_patch = client.patch(
                f"/api/v1/dashboard/issues/{iss_exp_id}",
                headers={"X-CSRF-Token": csrf},
                json={"status": "Ditindaklanjuti"},
            )
            assert r_patch.status_code == 200
            assert r_patch.json()["issue"]["status"] == "Ditindaklanjuti"

            r_del = client.delete(
                f"/api/v1/dashboard/issues/{iss_exp_id}",
                headers={"X-CSRF-Token": csrf},
            )
            assert r_del.status_code == 200
            assert client.get(f"/api/v1/dashboard/issues/{iss_exp_id}").status_code == 404

            # Unique code constraint remains protected even after soft-delete!
            r_reuse_deleted = client.post(
                "/api/v1/dashboard/issues",
                headers={"X-CSRF-Token": csrf},
                json={
                    "kode": "ISU-PPKPT-2026-01",
                    "judul": "Coba Pakai Kode Sudah Diarsipkan",
                    "kategori_id": ids["cat_2_id"],
                    "cakupan_kampus": "Kampus 1",
                    "unit_tujuan": "Satgas PPKPT",
                    "isi_rekomendasi": "Kode unik uq_rekomendasi_kode wajib menolak tabrakan arsip.",
                },
            )
            assert r_reuse_deleted.status_code == 409
            assert r_reuse_deleted.json()["code"] == "DUPLICATE_ISSUE_CODE"
    finally:
        _cleanup_advocacy_data(isolated_test_db)


# ===========================================================================
# Stage 4 Tests: Agenda Parlemen CRUD, Summary & Reports Integration
# ===========================================================================


def test_agendas_crud_time_validation_and_dashboard_reports_integration(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify `agenda_parlemen` CRUD, time validation, and live reflection in Summary & Reports."""
    _reset_limiter()
    _cleanup_advocacy_data(isolated_test_db)
    _seed_advocacy_fixtures(isolated_test_db)

    try:
        with TestClient(app) as client:
            csrf = _login(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)

            # 1. Confirm NO public /api/v1/agendas route is exposed
            assert client.get("/api/v1/agendas").status_code == 404

            # 2. Time range & input conflict checks
            r_bad_time = client.post(
                "/api/v1/dashboard/agendas",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Rapat Dengar Pendapat Komisi I",
                    "jenis": "Rapat Kerja",
                    "tanggal": "2026-12-28",
                    "waktu_mulai": "15:00:00",
                    "waktu_selesai": "13:00:00",
                },
            )
            assert r_bad_time.status_code == 400
            assert r_bad_time.json()["code"] == "INVALID_TIME_RANGE"

            r_mix_time = client.post(
                "/api/v1/dashboard/agendas",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Sidang Paripurna",
                    "jenis": "Sidang",
                    "tanggal": "2026-12-28",
                    "waktu_label": "Siang",
                    "waktu_mulai": "10:00:00",
                    "waktu_selesai": "12:00:00",
                },
            )
            assert r_mix_time.status_code == 400
            assert r_mix_time.json()["code"] == "INVALID_TIME_INPUT"

            # 3. Create agenda with structured start/end time -> formatted WIB & synced to Dashboard/Reports
            r_ag1 = client.post(
                "/api/v1/dashboard/agendas",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Rapat Kerja Komisi I Evaluasi Layanan SIA",
                    "jenis": "Rapat Kerja",
                    "tanggal": "2026-12-28",
                    "waktu_mulai": "09:00:00",
                    "waktu_selesai": "11:30:00",
                    "lokasi": "Ruang Sidang DPM Lt. 2",
                    "penyelenggara": "Komisi I DPM UMS",
                    "status": "Terjadwal",
                },
            )
            assert r_ag1.status_code == 201, r_ag1.text
            ag1 = r_ag1.json()["agenda"]
            ag1_id = ag1["id"]
            assert ag1["waktu_label"] == "09:00 - 11:30 WIB"

            # Past-dated `Terjadwal` agenda MUST NOT appear in dashboard upcoming widget
            past_date = (datetime.now(timezone.utc).date() - timedelta(days=3)).isoformat()
            r_past = client.post(
                "/api/v1/dashboard/agendas",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Agenda Lampau Terjadwal",
                    "jenis": "Rapat Internal",
                    "tanggal": past_date,
                    "waktu_label": "08:00 - 09:00 WIB",
                    "status": "Terjadwal",
                },
            )
            assert r_past.status_code == 201
            ag_past_id = r_past.json()["agenda"]["id"]

            # 4. Verify live reflection into GET /api/v1/dashboard/summary (`agenda_mendatang`)
            r_sum = client.get("/api/v1/dashboard/summary")
            assert r_sum.status_code == 200
            upcoming = r_sum.json()["agenda_mendatang"]
            assert any(
                a["id"] == ag1_id and a["waktu_label"] == "09:00 - 11:30 WIB"
                for a in upcoming
            )
            assert all(a["id"] != ag_past_id for a in upcoming)

            # Delete temporary past agenda so following report count expectation remains exact
            assert client.delete(f"/api/v1/dashboard/agendas/{ag_past_id}", headers={"X-CSRF-Token": csrf}).status_code == 200

            # 5. Verify live reflection into GET /api/v1/dashboard/reports/aktivitas-advokasi/preview
            r_act = client.get(
                "/api/v1/dashboard/reports/aktivitas-advokasi/preview",
                params={"activity_type": "agenda"},
            )
            assert r_act.status_code == 200
            assert r_act.json()["summary"]["total_agenda_parlemen"] == 1
            assert any("Rapat Kerja Komisi I" in row["judul"] for row in r_act.json()["table"]["data"])

            # 6. Filters & period checks on GET /api/v1/dashboard/agendas
            r_ag2 = client.post(
                "/api/v1/dashboard/agendas",
                headers={"X-CSRF-Token": csrf},
                json={
                    "judul": "Pleno Penutupan Tahun 2027",
                    "jenis": "Sidang Pleno",
                    "tanggal": "2027-01-15",
                    "waktu_label": "13:00 - 15:00 WIB",
                    "status": "Berlangsung",
                },
            )
            assert r_ag2.status_code == 201
            ag2_id = r_ag2.json()["agenda"]["id"]

            r_list_2026 = client.get(
                "/api/v1/dashboard/agendas",
                params={"period": "2026-12", "jenis": "rapat kerja"},
            )
            assert r_list_2026.status_code == 200
            assert r_list_2026.json()["meta"]["total_items"] == 1
            assert r_list_2026.json()["data"][0]["id"] == ag1_id

            assert (
                client.get(
                    "/api/v1/dashboard/agendas",
                    params={"period": "2026", "date_from": "2026-12-01"},
                ).json()["code"]
                == "INVALID_FILTER_COMBINATION"
            )

            # 7. Detail, PATCH status -> Selesai (removed from upcoming summary widget), DELETE
            assert client.get(f"/api/v1/dashboard/agendas/{ag1_id}").status_code == 200
            r_upd = client.patch(
                f"/api/v1/dashboard/agendas/{ag1_id}",
                headers={"X-CSRF-Token": csrf},
                json={"status": "Selesai"},
            )
            assert r_upd.status_code == 200
            assert r_upd.json()["agenda"]["status"] == "Selesai"

            r_sum_after = client.get("/api/v1/dashboard/summary")
            assert all(a["id"] != ag1_id for a in r_sum_after.json()["agenda_mendatang"])
            assert any(a["id"] == ag2_id for a in r_sum_after.json()["agenda_mendatang"])

            r_del = client.delete(
                f"/api/v1/dashboard/agendas/{ag1_id}",
                headers={"X-CSRF-Token": csrf},
            )
            assert r_del.status_code == 200
            assert client.get(f"/api/v1/dashboard/agendas/{ag1_id}").status_code == 404
    finally:
        _cleanup_advocacy_data(isolated_test_db)


# ===========================================================================
# RBAC (`advocacy.manage`), Dynamic DB Toggle & CSRF Across Issues & Agendas
# ===========================================================================


def test_issues_and_agendas_rbac_dynamic_permissions_and_csrf(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify RBAC & CSRF enforcement across all `/dashboard/issues*` and `/dashboard/agendas*` routes."""
    _reset_limiter()
    _cleanup_advocacy_data(isolated_test_db)
    ids = _seed_advocacy_fixtures(isolated_test_db)

    try:
        with TestClient(app) as client:
            # 1. Unauthenticated blocked 401
            for path in (
                "/api/v1/dashboard/issues",
                "/api/v1/dashboard/issues/mapping",
                "/api/v1/dashboard/agendas",
            ):
                assert client.get(path).status_code == 401

            # 2. Mahasiswa, Anggota, and Super Admin blocked 403 FORBIDDEN_PERMISSION
            for email, pw in (
                (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
                (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
                (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PW),
            ):
                _reset_limiter()
                csrf_denied = _login(client, email, pw)
                for path in (
                    "/api/v1/dashboard/issues",
                    "/api/v1/dashboard/issues/mapping",
                    "/api/v1/dashboard/agendas",
                ):
                    r_g = client.get(path)
                    assert r_g.status_code == 403
                    assert r_g.json()["code"] == "FORBIDDEN_PERMISSION"

                r_pi = client.post(
                    "/api/v1/dashboard/issues",
                    headers={"X-CSRF-Token": csrf_denied},
                    json={
                        "judul": "Unauthorized Issue",
                        "kategori_id": ids["cat_1_id"],
                        "cakupan_kampus": "Kampus 1",
                        "unit_tujuan": "Satgas PPKPT",
                        "isi_rekomendasi": "Unauthorized recommendation text length valid.",
                    },
                )
                assert r_pi.status_code == 403

                r_pa = client.post(
                    "/api/v1/dashboard/agendas",
                    headers={"X-CSRF-Token": csrf_denied},
                    json={
                        "judul": "Unauthorized Agenda",
                        "jenis": "Rapat",
                        "tanggal": "2026-12-28",
                    },
                )
                assert r_pa.status_code == 403

            # 3. Coordinator CSRF checks & dynamic live permission toggle
            _reset_limiter()
            csrf_koor = _login(
                client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD
            )
            assert (
                client.post(
                    "/api/v1/dashboard/agendas",
                    json={"judul": "No CSRF Agenda", "jenis": "Rapat", "tanggal": "2026-12-28"},
                ).status_code
                == 403
            )
            r_ag = client.post(
                "/api/v1/dashboard/agendas",
                headers={"X-CSRF-Token": csrf_koor},
                json={"judul": "Valid CSRF Agenda", "jenis": "Rapat", "tanggal": "2026-12-28"},
            )
            assert r_ag.status_code == 201
            ag_id = r_ag.json()["agenda"]["id"]
            assert (
                client.patch(
                    f"/api/v1/dashboard/agendas/{ag_id}",
                    json={"status": "Selesai"},
                ).status_code
                == 403
            )
            assert client.delete(f"/api/v1/dashboard/agendas/{ag_id}").status_code == 403

            # Dynamic revoke from coordinator
            with _temp_role_permission(
                isolated_test_db,
                role_code="koordinator",
                perm_code=PermissionCode.ADVOCACY_MANAGE.value,
                grant=False,
            ):
                assert client.get("/api/v1/dashboard/issues").status_code == 403
                assert client.get("/api/v1/dashboard/issues/mapping").status_code == 403
                assert client.get("/api/v1/dashboard/agendas").status_code == 403

            # Dynamic temporary grant to super_admin -> allowed while active, revoked immediately after
            with _temp_role_permission(
                isolated_test_db,
                role_code="super_admin",
                perm_code=PermissionCode.ADVOCACY_MANAGE.value,
                grant=True,
            ):
                _reset_limiter()
                _login(client, _SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PW)
                assert client.get("/api/v1/dashboard/issues/mapping").status_code == 200
                assert client.get(f"/api/v1/dashboard/agendas/{ag_id}").status_code == 200

            assert client.get("/api/v1/dashboard/issues").status_code == 403
            assert client.get("/api/v1/dashboard/agendas").status_code == 403
    finally:
        _cleanup_advocacy_data(isolated_test_db)
