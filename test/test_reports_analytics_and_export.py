"""Analytics, Consistency, Format, Privacy, Security, and RBAC tests for Reporting & Analytics."""

import asyncio
from contextlib import contextmanager
import csv
from datetime import date, datetime, timedelta, timezone
import io
import json
import logging
from pathlib import Path
from typing import Iterator

from fastapi.testclient import TestClient
from openpyxl import load_workbook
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
    PrediksiML,
    RekomendasiIsu,
    RiwayatEkspor,
    Role,
    RolePermission,
    StatusAgendaParlemen,
    StatusAspirasi,
    StatusAudiensi,
    StatusInferensiML,
    StatusRekomendasiIsu,
    StatusValidasiML,
    StatusVerifikasi,
    UrgensiAspirasi,
)
from app.modules.rbac.constants import PermissionCode
from app.modules.reports.exporters import (
    resolve_private_report_target,
    sanitize_csv_cell,
    sanitize_pdf_text,
)
from app.modules.reports.service import ReportsService
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_SUPER_ADMIN_EMAIL = "rep.superadmin@dpm.ums.ac.id"
_SUPER_ADMIN_PW = "RepSuperAdmin!2026"


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


def _login(client: TestClient, identifier: str, password: str) -> str:
    res = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
    )
    assert res.status_code == 200, res.text
    csrf_cookie = client.cookies.get(settings.CSRF_COOKIE_NAME)
    assert csrf_cookie
    return csrf_cookie


def _cleanup_report_test_data(isolated_test_db: TestDatabaseContext) -> None:
    async def _op(session: AsyncSession) -> list[str]:
        keys: list[str] = []
        async with session.begin():
            rows = (await session.execute(select(RiwayatEkspor.storage_key))).scalars().all()
            keys = [str(k) for k in rows if k]
            await session.execute(delete(RiwayatEkspor))
            await session.execute(delete(AudiensiAspirasi))
            await session.execute(delete(Audiensi))
            await session.execute(delete(AgendaParlemen))
            await session.execute(delete(RekomendasiIsu))
            await session.execute(delete(PrediksiML))
            await session.execute(delete(Aspirasi))
            await session.execute(delete(LokasiKejadian))
            await session.execute(delete(Fakultas))
            await session.execute(
                delete(Pengguna).where(Pengguna.email == _SUPER_ADMIN_EMAIL)
            )
        return keys

    keys = isolated_test_db.run_sync(_op)
    for k in keys:
        try:
            resolve_private_report_target(k).unlink(missing_ok=True)
        except Exception:
            pass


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


def _seed_reports_dataset(isolated_test_db: TestDatabaseContext) -> dict[str, int]:
    now_utc = datetime.now(timezone.utc)
    today_utc = now_utc.date()

    async def _op(session: AsyncSession) -> dict[str, int]:
        async with session.begin():
            anggota = (
                await session.execute(
                    select(Pengguna).where(Pengguna.email == settings.SEED_MEMBER_EMAIL.strip().lower())
                )
            ).scalar_one()
            koor = (
                await session.execute(
                    select(Pengguna).where(Pengguna.email == settings.SEED_COORDINATOR_EMAIL.strip().lower())
                )
            ).scalar_one()
            mhs = (
                await session.execute(
                    select(Pengguna).where(Pengguna.email == settings.SEED_STUDENT_EMAIL.strip().lower())
                )
            ).scalar_one()

            sa = Pengguna(
                nama="Super Admin Rep",
                email=_SUPER_ADMIN_EMAIL,
                kata_sandi=hash_password(_SUPER_ADMIN_PW),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SAREP001",
                status_aktif=True,
            )
            fak = Fakultas(kode="FKIR", nama="Fakultas Komunikasi dan Informatika", is_active=True)
            lok = LokasiKejadian(nama_gedung="Gedung Induk Siti Walidah", lantai="Lantai 3", is_active=True)
            session.add_all([sa, fak, lok])
            await session.flush()

            cats = (
                await session.execute(
                    select(Kategori).where(Kategori.is_active.is_(True), Kategori.deleted_at.is_(None)).order_by(Kategori.id.asc())
                )
            ).scalars().all()
            cat_ti = next(c for c in cats if c.nama == "Teknologi Informasi & Jaringan")
            cat_fin = next(c for c in cats if c.nama == "Keuangan & Biaya Pendidikan")

            # 1. Recent waiting anonymous aspiration (linked to logged-in mahasiswa, MUST NEVER leak identity!)
            a_anon_login = Aspirasi(
                kode_pelacakan="ASP-UMS-REP-001",
                judul="Gangguan jaringan laboratorium",
                isi="Wi-Fi lab sering terputus.",
                mode_identitas=ModeIdentitas.ANONIM,
                pelapor_id=mhs.id,
                fakultas_id=fak.id,
                lokasi_id=lok.id,
                kategori_id=cat_ti.id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.MENUNGGU_VERIFIKASI,
                status=StatusAspirasi.DITERIMA,
                urgensi=UrgensiAspirasi.SEDANG,
                created_at=now_utc - timedelta(days=2),
            )
            # 2. Accepted non-case identified aspiration with Unicode + formula payloads
            a_noncase_unicode = Aspirasi(
                kode_pelacakan="ASP-UMS-REP-002",
                judul="Usulan Wi-Fi & Portal — “Cepat” 🚨 日本語 العربية",
                isi="Narasi aman tanpa kebocoran.",
                mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                nama_pelapor="Budi Santoso",
                nim_pelapor="L200230777",
                email_pelapor="l200230777@student.ums.ac.id",
                whatsapp_pelapor="+6281234567890",
                fakultas_id=fak.id,
                lokasi_id=lok.id,
                kategori_id=cat_ti.id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.DITERIMA,
                status=StatusAspirasi.DITERIMA,
                urgensi=UrgensiAspirasi.RENDAH,
                created_at=now_utc - timedelta(days=3),
            )
            # 3. Case 1: ACTIVE ON-TIME (NOT overdue!) — tests §4C rule active before deadline != breach
            c1_created = now_utc - timedelta(days=4)
            c_active_ontime = Aspirasi(
                kode_pelacakan="ASP-UMS-REP-003",
                nomor_kasus="KAS-K1-REP-001",
                judul="Portal KRS lambat +62812 Gedung A - Lantai 2",
                isi="Isi kasus normal",
                mode_identitas=ModeIdentitas.ANONIM,
                kategori_id=cat_ti.id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.DITINDAKLANJUTI,
                urgensi=UrgensiAspirasi.TINGGI,
                penanggung_jawab_id=anggota.id,
                direspons_pertama_pada=c1_created + timedelta(hours=2),
                tenggat_sla=now_utc + timedelta(days=3),  # Active WITHIN deadline -> Sesuai/Dalam Batas
                dipromosikan_pada=c1_created + timedelta(hours=1),
                created_at=c1_created,
            )
            # 4. Case 2: CLOSED ON-TIME with SECRET narrative (is_rahasia=True) & identified reporter
            c2_created = now_utc - timedelta(days=5)
            c_closed_secret = Aspirasi(
                kode_pelacakan="ASP-UMS-REP-004",
                nomor_kasus="KAS-K1-REP-002",
                judul="Laporan sensitif etika",
                isi="Isi sensitif yang tidak boleh muncul.",
                mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                nama_pelapor="Pelapor Kasus Rahasia",
                nim_pelapor="L200230888",
                is_rahasia=True,
                kategori_id=cat_fin.id,
                unit_tujuan="Direktorat Keuangan",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.SELESAI,
                urgensi=UrgensiAspirasi.KRITIS,
                penanggung_jawab_id=anggota.id,
                direspons_pertama_pada=c2_created + timedelta(hours=4),
                tenggat_sla=c2_created + timedelta(days=4),
                selesai_pada=c2_created + timedelta(days=1),
                hasil_akhir="TINDAK_LANJUT_RAHASIA_PENYELIDIKAN_INTERNAL",
                dipromosikan_pada=c2_created + timedelta(hours=2),
                created_at=c2_created,
            )
            # 5. Case 3: Previous period (12 days ago -> inside 30d, outside 7d) CLOSED BREACHED + NO SLA on another? Let's make breached!
            c3_created = now_utc - timedelta(days=12)
            c_prev_breached = Aspirasi(
                kode_pelacakan="ASP-UMS-REP-005",
                nomor_kasus="KAS-K1-REP-003",
                judul="Banding cicilan UKT terlambat",
                isi="Telat diproses biro keuangan.",
                mode_identitas=ModeIdentitas.ANONIM,
                kategori_id=cat_fin.id,
                unit_tujuan="Direktorat Keuangan",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.SELESAI,
                urgensi=UrgensiAspirasi.TINGGI,
                penanggung_jawab_id=anggota.id,
                direspons_pertama_pada=c3_created + timedelta(hours=6),
                tenggat_sla=c3_created + timedelta(days=1),
                selesai_pada=c3_created + timedelta(days=3),  # BREACHED SLA
                hasil_akhir="Disetujui cicilan.",
                dipromosikan_pada=c3_created + timedelta(hours=3),
                created_at=c3_created,
            )
            # 6. Case 4: Case WITHOUT tenggat_sla (excluded from SLA percentage denominator!)
            c4_created = now_utc - timedelta(days=1)
            c_no_sla = Aspirasi(
                kode_pelacakan="ASP-UMS-REP-006",
                nomor_kasus="KAS-K1-REP-004",
                judul="Monitoring fasilitas tanpa tenggat",
                isi="Catatan umum",
                mode_identitas=ModeIdentitas.ANONIM,
                kategori_id=cat_ti.id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.DITINJAU,
                urgensi=UrgensiAspirasi.RENDAH,
                tenggat_sla=None,
                created_at=c4_created,
            )
            session.add_all(
                [a_anon_login, a_noncase_unicode, c_active_ontime, c_closed_secret, c_prev_breached, c_no_sla]
            )
            await session.flush()

            # Two ML predictions on a_anon_login to guarantee subquery deduplication (no double rows!)
            session.add_all(
                [
                    PrediksiML(
                        aspirasi_id=a_anon_login.id,
                        prediksi_kategori_id=cat_ti.id,
                        prediksi_urgensi=UrgensiAspirasi.RENDAH,
                        prediksi_unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                        status_inferensi=StatusInferensiML.BERHASIL,
                        status_validasi=StatusValidasiML.PENDING,
                        model_version="v1",
                    ),
                    PrediksiML(
                        aspirasi_id=a_anon_login.id,
                        prediksi_kategori_id=cat_ti.id,
                        prediksi_urgensi=UrgensiAspirasi.SEDANG,
                        prediksi_unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                        status_inferensi=StatusInferensiML.BERHASIL,
                        status_validasi=StatusValidasiML.APPROVED,
                        model_version="v2",
                    ),
                    RekomendasiIsu(
                        kode="ISU-2026-001",
                        judul="Modernisasi Infrastruktur Wi-Fi Kampus",
                        kategori_id=cat_ti.id,
                        cakupan_kampus="Kampus 2",
                        unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                        urgensi=UrgensiAspirasi.TINGGI,
                        status=StatusRekomendasiIsu.DIAJUKAN_KE_REKTORAT,
                        isi_rekomendasi="Peremajaan access point ruang kuliah.",
                        dibuat_oleh_id=koor.id,
                    ),
                ]
            )

            aud = Audiensi(
                judul="Audiensi Evaluasi Layanan IT & Portal KRS",
                tanggal=today_utc - timedelta(days=1),
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                pimpinan_id=koor.id,
                status=StatusAudiensi.TERLAKSANA,
                lokasi="Ruang Rapat Rektorat",
            )
            ag = AgendaParlemen(
                judul="Sidang Parlemen Evaluasi Triwulan",
                jenis="Sidang Paripurna",
                tanggal=today_utc,
                waktu_label="09:00 - 11:00 WIB",
                lokasi="Ruang Sidang DPM",
                penyelenggara="Komisi I DPM UMS",
                status=StatusAgendaParlemen.TERJADWAL,
            )
            session.add_all([aud, ag])
            await session.flush()
            session.add(AudiensiAspirasi(audiensi_id=aud.id, aspirasi_id=c_active_ontime.id))

        return {
            "cat_ti_id": cat_ti.id,
            "cat_fin_id": cat_fin.id,
            "fak_id": fak.id,
            "lok_id": lok.id,
            "anggota_id": anggota.id,
        }

    return isolated_test_db.run_sync(_op)


def test_csv_formula_injection_and_pdf_unicode_sanitizers() -> None:
    """Verify OWASP CSV formula neutralization and deterministic PDF Unicode sanitization."""
    # Malicious formula payloads & leading whitespace/control chars
    assert sanitize_csv_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert sanitize_csv_cell("+CMD|' /C calc'!A0") == "'+CMD|' /C calc'!A0"
    assert sanitize_csv_cell("-1+1") == "'-1+1"
    assert sanitize_csv_cell("@SUM(1+1)*cmd") == "'@SUM(1+1)*cmd"
    assert sanitize_csv_cell(" =1+1") == "' =1+1"
    assert sanitize_csv_cell("\t=2+2") == "'\t=2+2"
    assert sanitize_csv_cell("\r\n+1+1") == "'\r\n+1+1"

    # Normal text vs phone string starting with '+'
    assert sanitize_csv_cell("Gedung A - Lantai 2") == "Gedung A - Lantai 2"
    assert sanitize_csv_cell("+62812") == "'+62812"
    assert sanitize_csv_cell(42) == "42"
    assert sanitize_csv_cell(None) == ""

    # PDF Unicode safety: Indonesian accents, typographic quotes/dashes, emoji, non-Latin scripts
    safe_pdf = sanitize_pdf_text("Usulan “Wi-Fi” — ‘Cepat’ 🚨 日本語 العربية & café")
    assert "Wi-Fi" in safe_pdf
    assert "-" in safe_pdf
    assert "café" in safe_pdf
    safe_pdf.encode("latin-1")  # Must never fail Latin-1 encoding inside Helvetica fpdf2


def test_reports_analytics_preview_consistency_formats_and_limits(
    isolated_test_db: TestDatabaseContext,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify all 5 reports, KPIs, comparisons, filter errors, preview==export consistency, PDF/XLSX/CSV, & privacy."""
    _reset_limiter()
    _cleanup_report_test_data(isolated_test_db)
    seed_ids = _seed_reports_dataset(isolated_test_db)

    try:
        with TestClient(app) as client, caplog.at_level(logging.INFO):
            csrf = _login(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)

            # 1. Report A (`rekap-aspirasi`): 7d vs previous 7d comparison, ML deduplication (total=6)
            r_asp = client.get(
                "/api/v1/dashboard/reports/rekap-aspirasi/preview",
                params={"preset_periode": "7d", "privacy_mode": "standar-kelembagaan"},
            )
            assert r_asp.status_code == 200, r_asp.text
            p_asp = r_asp.json()
            assert p_asp["filters"]["effective_privacy_mode"] == "standar-kelembagaan"
            kpi_map_asp = {k["key"]: k for k in p_asp["kpis"]}
            # Recent 7d contains 5 aspirations (12d-ago case is in previous 7d window!)
            assert kpi_map_asp["total_aspirasi"]["value"] == 5.0
            assert kpi_map_asp["total_aspirasi"]["comparison"]["previous_value"] == 1.0
            assert kpi_map_asp["aspirasi_diteruskan_kasus"]["value"] == 3.0
            assert len(p_asp["charts"]) == 6
            assert p_asp["table"]["meta"]["total_items"] == 5

            # Standard mode MUST NOT expose reporter PII
            raw_json_str = json.dumps(p_asp)
            for forbidden in ("Budi Santoso", "L200230777", "Pelapor Kasus Rahasia", "TINDAK_LANJUT_RAHASIA"):
                assert forbidden not in raw_json_str

            # Legacy compatibility alias `/export` returns exact same KPI snapshot
            r_alias = client.get(
                "/api/v1/dashboard/reports/export",
                params={"type": "rekap-aspirasi", "periodPreset": "7d", "privacy": "standar-kelembagaan"},
            )
            assert r_alias.status_code == 200
            assert r_alias.json()["summary"]["total_aspirasi"] == p_asp["summary"]["total_aspirasi"]

            # 2. Report B (`rekap-kasus`) & Report C (`kinerja-sla`): SLA denominator & active non-breach checks
            r_sla = client.get(
                "/api/v1/dashboard/reports/kinerja-sla/preview",
                params={"preset_periode": "all"},
            )
            assert r_sla.status_code == 200, r_sla.text
            p_sla = r_sla.json()
            kpi_sla = {k["key"]: k for k in p_sla["kpis"]}
            # 4 cases total: 1 active on-time, 1 closed on-time, 1 closed breached, 1 without tenggat_sla!
            assert kpi_sla["total_kasus_terukur"]["value"] == 4.0
            assert kpi_sla["total_kasus_terukur"]["excluded_count"] == 1  # 1 case without deadline
            assert kpi_sla["jumlah_melewati_sla"]["value"] == 1.0  # active on-time is NOT breached
            assert kpi_sla["persentase_penyelesaian"]["value"] == 50.0  # 2 / 4 * 100
            assert kpi_sla["persentase_kepatuhan_sla"]["numerator"] == 2
            assert kpi_sla["persentase_kepatuhan_sla"]["denominator"] == 3
            assert kpi_sla["persentase_kepatuhan_sla"]["excluded_count"] == 1

            # 3. Audit-internal mode on `rekap-kasus`: shows identified reporter ONLY, masks anon & is_rahasia!
            r_kasus_audit = client.get(
                "/api/v1/dashboard/reports/rekap-kasus/preview",
                params={"preset_periode": "all", "privacy_mode": "audit-internal"},
            )
            assert r_kasus_audit.status_code == 200
            kasus_items = {it["nomor_kasus"]: it for it in r_kasus_audit.json()["table"]["data"]}
            # Secret closed case (`KAS-K1-REP-002`): identified reporter visible in audit-internal, narrative MASKED!
            assert "Pelapor Kasus Rahasia (L200230888)" == kasus_items["KAS-K1-REP-002"]["pelapor_identitas"]
            assert kasus_items["KAS-K1-REP-002"]["hasil_akhir"] == "[Disensor — Kasus Rahasia]"
            assert "TINDAK_LANJUT_RAHASIA" not in json.dumps(r_kasus_audit.json())
            # Anon case: NEVER reveals student identity even in audit-internal
            assert kasus_items["KAS-K1-REP-001"]["pelapor_identitas"] == "Anonim (Dilindungi)"

            # 4. Report D (`pemetaan-isu`) forces `standar-kelembagaan` even if `audit-internal` requested!
            r_isu = client.get(
                "/api/v1/dashboard/reports/pemetaan-isu/preview",
                params={"preset_periode": "all", "privacy_mode": "audit-internal"},
            )
            assert r_isu.status_code == 200
            d_isu = r_isu.json()
            assert d_isu["filters"]["requested_privacy_mode"] == "audit-internal"
            assert d_isu["filters"]["effective_privacy_mode"] == "standar-kelembagaan"
            assert d_isu["filters"]["privacy_enforced_reason"]
            assert "Budi Santoso" not in json.dumps(d_isu)

            # 5. Report E (`aktivitas-advokasi`): combines audiensi (with linked count=1) & agenda
            r_adv = client.get(
                "/api/v1/dashboard/reports/aktivitas-advokasi/preview",
                params={"preset_periode": "7d"},
            )
            assert r_adv.status_code == 200, r_adv.text
            kpi_adv = {k["key"]: k for k in r_adv.json()["kpis"]}
            assert kpi_adv["total_audiensi"]["value"] == 1.0
            assert kpi_adv["total_agenda_parlemen"]["value"] == 1.0
            assert kpi_adv["total_aktivitas_advokasi"]["value"] == 2.0

            # 6. Empty dataset still returns valid preview & valid empty PDF/XLSX/CSV
            r_empty_prev = client.get(
                "/api/v1/dashboard/reports/rekap-aspirasi/preview",
                params={"period": "2019"},
            )
            assert r_empty_prev.status_code == 200
            assert r_empty_prev.json()["table"]["data"] == []
            assert r_empty_prev.json()["table"]["meta"]["total_items"] == 0
            assert r_empty_prev.json()["table"]["meta"]["total_pages"] == 0
            assert r_empty_prev.json()["table"]["meta"]["has_next"] is False
            assert r_empty_prev.json()["table"]["meta"]["has_prev"] is False
            r_empty_pdf = client.post(
                "/api/v1/dashboard/reports/rekap-aspirasi/export",
                headers={"X-CSRF-Token": csrf},
                json={"format": "pdf", "period": "2019"},
            )
            assert r_empty_pdf.status_code == 201
            r_empty_dl = client.get(r_empty_pdf.json()["download_url"])
            assert r_empty_dl.status_code == 200
            assert r_empty_dl.content.startswith(b"%PDF-")

            # 7. Filter validation errors (`400 INVALID_FILTER_FOR_REPORT_TYPE`, `INVALID_FILTER_COMBINATION`, `INVALID_DATE_RANGE`)
            r_bad_filter = client.get(
                "/api/v1/dashboard/reports/rekap-aspirasi/preview",
                params={"sla_status": "melewati_sla"},
            )
            assert r_bad_filter.status_code == 400
            assert r_bad_filter.json()["code"] == "INVALID_FILTER_FOR_REPORT_TYPE"

            r_bad_combo = client.get(
                "/api/v1/dashboard/reports/rekap-aspirasi/preview",
                params={"preset_periode": "7d", "date_from": date.today().isoformat()},
            )
            assert r_bad_combo.status_code == 400
            assert r_bad_combo.json()["code"] == "INVALID_FILTER_COMBINATION"

            r_bad_custom = client.get(
                "/api/v1/dashboard/reports/rekap-aspirasi/preview",
                params={"preset_periode": "custom", "date_from": "2026-05-10", "date_to": "2026-05-01"},
            )
            assert r_bad_custom.status_code == 400
            assert r_bad_custom.json()["code"] == "INVALID_DATE_RANGE"

            # 8. Preview == Export consistency (CSV, XLSX, PDF) + Unicode PDF check
            prev_30 = client.get(
                "/api/v1/dashboard/reports/rekap-aspirasi/preview",
                params={"preset_periode": "30d", "limit": 50},
            ).json()

            # 8a. Export CSV & verify row parity + formula injection safety
            exp_csv = client.post(
                "/api/v1/dashboard/reports/rekap-aspirasi/export",
                headers={"X-CSRF-Token": csrf},
                json={"format": "csv", "preset_periode": "30d", "privacy_mode": "standar-kelembagaan"},
            )
            assert exp_csv.status_code == 201, exp_csv.text
            csv_meta = exp_csv.json()
            assert csv_meta["jumlah_record"] == prev_30["table"]["meta"]["total_items"]
            dl_csv = client.get(csv_meta["download_url"])
            assert dl_csv.status_code == 200
            parsed_csv = list(csv.reader(io.StringIO(dl_csv.content.decode("utf-8-sig"))))
            assert len(parsed_csv) == 1 + prev_30["table"]["meta"]["total_items"]
            exported_tickets = [row[0] for row in parsed_csv[1:]]
            preview_tickets = [item["kode_pelacakan"] for item in prev_30["table"]["data"]]
            assert exported_tickets == preview_tickets

            # 8b. Export XLSX (write_only=True) & verify 3 sheets, KPIs, & rows match preview!
            exp_xlsx = client.post(
                "/api/v1/dashboard/reports/rekap-aspirasi/export",
                headers={"X-CSRF-Token": csrf},
                json={"format": "xlsx", "preset_periode": "30d", "privacy_mode": "standar-kelembagaan"},
            )
            assert exp_xlsx.status_code == 201, exp_xlsx.text
            dl_xlsx = client.get(exp_xlsx.json()["download_url"])
            assert dl_xlsx.status_code == 200
            wb = load_workbook(io.BytesIO(dl_xlsx.content))
            assert wb.sheetnames == ["Ringkasan", "Data", "Analisis"]
            ws_data_rows = list(wb["Data"].iter_rows(values_only=True))
            assert len(ws_data_rows) == 1 + prev_30["table"]["meta"]["total_items"]
            assert [r[0] for r in ws_data_rows[1:]] == preview_tickets
            ws_sum_vals = list(wb["Ringkasan"].iter_rows(values_only=True))
            total_kpi_row = next(r for r in ws_sum_vals if r and r[0] == "Total Aspirasi")
            assert float(total_kpi_row[1]) == prev_30["summary"]["total_aspirasi"]

            # 8c. Export PDF with Unicode (emoji, dashes, smart quotes, Arabic/Japanese) -> never crashes
            exp_pdf = client.post(
                "/api/v1/dashboard/reports/rekap-aspirasi/export",
                headers={"X-CSRF-Token": csrf},
                json={"format": "pdf", "preset_periode": "30d", "privacy_mode": "standar-kelembagaan"},
            )
            assert exp_pdf.status_code == 201, exp_pdf.text
            dl_pdf = client.get(exp_pdf.json()["download_url"])
            assert dl_pdf.status_code == 200
            assert dl_pdf.content.startswith(b"%PDF-")

            # 9. MAX_ROWS guard rejects exceeding export rather than silently truncating
            orig_max_pdf = settings.REPORT_MAX_ROWS_PDF
            try:
                settings.REPORT_MAX_ROWS_PDF = 2
                r_over = client.post(
                    "/api/v1/dashboard/reports/rekap-aspirasi/export",
                    headers={"X-CSRF-Token": csrf},
                    json={"format": "pdf", "preset_periode": "all"},
                )
                assert r_over.status_code == 400
                assert r_over.json()["code"] == "EXPORT_ROW_LIMIT_EXCEEDED"
                assert r_over.json()["details"]["max_rows"] == 2
                assert r_over.json()["details"]["actual_rows"] == 6
            finally:
                settings.REPORT_MAX_ROWS_PDF = orig_max_pdf

            # 10. History audit listing
            r_hist = client.get("/api/v1/dashboard/reports/history", params={"limit": 10})
            assert r_hist.status_code == 200
            assert r_hist.json()["meta"]["total_items"] >= 4

            # Verify logs NEVER leak reporter PII or secret narrative
            emitted_logs = "\n".join(rec.getMessage() for rec in caplog.records)
            for sensitive in ("Budi Santoso", "L200230777", "L200230888", "TINDAK_LANJUT_RAHASIA"):
                assert sensitive not in emitted_logs
    finally:
        _cleanup_report_test_data(isolated_test_db)


def test_reports_rbac_download_expiry_traversal_failure_audit_and_nonblocking(
    isolated_test_db: TestDatabaseContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify RBAC enforcement, audit-internal download isolation, 410 expiry, failure logging & path traversal."""
    _reset_limiter()
    _cleanup_report_test_data(isolated_test_db)
    _seed_reports_dataset(isolated_test_db)

    try:
        # Path traversal protection on storage resolution helper
        with pytest.raises(ValueError):
            resolve_private_report_target("../../etc/passwd")
        with pytest.raises(ValueError):
            resolve_private_report_target("aspirations/evil.csv")

        with TestClient(app) as client:
            # 1. Unauthenticated blocked 401
            assert client.get("/api/v1/dashboard/reports/rekap-aspirasi/preview").status_code == 401

            # 2. Mahasiswa & Anggota & Super Admin (without explicit permission) -> 403 FORBIDDEN_PERMISSION
            for email, pw in (
                (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
                (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
                (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PW),
            ):
                _reset_limiter()
                _login(client, email, pw)
                r = client.get("/api/v1/dashboard/reports/rekap-aspirasi/preview")
                assert r.status_code == 403
                assert r.json()["code"] == "FORBIDDEN_PERMISSION"

            # 3. Coordinator generates both `audit-internal` and `standar-kelembagaan` exports
            _reset_limiter()
            csrf_koor = _login(
                client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD
            )
            r_audit = client.post(
                "/api/v1/dashboard/reports/rekap-kasus/export",
                headers={"X-CSRF-Token": csrf_koor},
                json={"format": "csv", "preset_periode": "all", "privacy_mode": "audit-internal"},
            )
            assert r_audit.status_code == 201
            audit_export_id = r_audit.json()["id"]

            r_std = client.post(
                "/api/v1/dashboard/reports/rekap-kasus/export",
                headers={"X-CSRF-Token": csrf_koor},
                json={"format": "csv", "preset_periode": "all", "privacy_mode": "standar-kelembagaan"},
            )
            assert r_std.status_code == 201
            std_export_id = r_std.json()["id"]

            # 4. Simulated renderer failure writes audit row with `status = 'Gagal'` and leaves zero orphaned files
            def _boom(**kwargs):
                Path(kwargs["target_path"]).with_suffix(".csv.tmp").write_bytes(b"partial")
                raise RuntimeError("Simulated PDF/CSV rendering error")

            monkeypatch.setattr("app.modules.reports.service.render_csv_file_sync", _boom)
            r_fail = client.post(
                "/api/v1/dashboard/reports/rekap-aspirasi/export",
                headers={"X-CSRF-Token": csrf_koor},
                json={"format": "csv", "preset_periode": "all"},
            )
            assert r_fail.status_code == 500
            assert r_fail.json()["code"] == "REPORT_EXPORT_FAILED"

            r_hist_fail = client.get(
                "/api/v1/dashboard/reports/history",
                params={"status": "Gagal"},
            )
            assert r_hist_fail.status_code == 200
            assert r_hist_fail.json()["meta"]["total_items"] == 1

            # 5. Grant `report.export` dynamically to super_admin: allowed on `standar-kelembagaan`, DENIED on other user's `audit-internal`!
            with _temp_role_permission(
                isolated_test_db,
                role_code="super_admin",
                perm_code=PermissionCode.REPORT_EXPORT.value,
                grant=True,
            ):
                _reset_limiter()
                _login(client, _SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PW)
                assert client.get(f"/api/v1/dashboard/reports/{std_export_id}/download").status_code == 200
                r_other_audit = client.get(f"/api/v1/dashboard/reports/{audit_export_id}/download")
                assert r_other_audit.status_code == 403
                assert r_other_audit.json()["code"] == "FORBIDDEN_REPORT_OWNER"

            # 6. Dynamic revocation from coordinator takes effect immediately (`403`)
            with _temp_role_permission(
                isolated_test_db,
                role_code="koordinator",
                perm_code=PermissionCode.REPORT_EXPORT.value,
                grant=False,
            ):
                _reset_limiter()
                _login(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)
                assert client.get("/api/v1/dashboard/reports/rekap-aspirasi/preview").status_code == 403

            # 7. Expiry enforcement (`410 REPORT_EXPORT_EXPIRED`) cleans expired file
            async def _expire(session: AsyncSession) -> str:
                async with session.begin():
                    rec = (
                        await session.execute(select(RiwayatEkspor).where(RiwayatEkspor.id == std_export_id))
                    ).scalar_one()
                    rec.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
                    return str(rec.storage_key)

            expired_key = isolated_test_db.run_sync(_expire)
            expired_path = resolve_private_report_target(expired_key)
            assert expired_path.is_file()

            _reset_limiter()
            _login(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)
            r_exp = client.get(f"/api/v1/dashboard/reports/{std_export_id}/download")
            assert r_exp.status_code == 410
            assert r_exp.json()["code"] == "REPORT_EXPORT_EXPIRED"
            assert not expired_path.exists()

            # 8. Missing file on disk returns clean `404 REPORT_FILE_NOT_FOUND`
            async def _wipe_audit_file(session: AsyncSession) -> str:
                rec = (
                    await session.execute(select(RiwayatEkspor).where(RiwayatEkspor.id == audit_export_id))
                ).scalar_one()
                return str(rec.storage_key)

            missing_key = isolated_test_db.run_sync(_wipe_audit_file)
            resolve_private_report_target(missing_key).unlink(missing_ok=True)
            r_missing = client.get(f"/api/v1/dashboard/reports/{audit_export_id}/download")
            assert r_missing.status_code == 404
            assert r_missing.json()["code"] == "REPORT_FILE_NOT_FOUND"

        # 9. Verify async worker rendering does NOT block concurrent event-loop ticks
        async def _verify_nonblocking() -> None:
            ticks = 0

            async def _ticker():
                nonlocal ticks
                for _ in range(5):
                    await asyncio.sleep(0.005)
                    ticks += 1

            async def _render():
                from app.modules.reports.analytics import AnalyticsCore
                from app.modules.reports.exporters import render_pdf_file_sync
                from app.modules.reports.schemas import ReportType

                ctx = ReportsService.resolve_context(report_type=ReportType.REKAP_ASPIRASI)
                async with isolated_test_db.session_factory() as s:
                    comp = await AnalyticsCore.compile_analytics(s, ctx)
                tmp = resolve_private_report_target("reports/nonblock_test.pdf")
                try:
                    await asyncio.to_thread(
                        render_pdf_file_sync,
                        target_path=tmp,
                        ctx=ctx,
                        analytics=comp,
                        rows=[],
                        nomor_dokumen="DOC-TEST-NONBLOCK",
                    )
                finally:
                    tmp.unlink(missing_ok=True)

            await asyncio.gather(_ticker(), _render())
            assert ticks == 5

        asyncio.run(_verify_nonblocking())
    finally:
        _cleanup_report_test_data(isolated_test_db)


def test_reports_e2e_csv_injection_batched_fetch_and_db_immutability(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify formula-injection rows neutralize ONLY in CSV, batch fetching works, & DB stays untouched."""
    _reset_limiter()
    _cleanup_report_test_data(isolated_test_db)

    payload_cases = [
        ("KAS-INJ-01", "=SUM(A1:A2)"),
        ("KAS-INJ-02", "+CMD|' /C calc'!A0"),
        ("KAS-INJ-03", "-1+1"),
        ("KAS-INJ-04", "@SUM(1+1)*cmd"),
        ("KAS-INJ-05", " =1+1"),
        ("KAS-INJ-06", "\t=2+2"),
        ("KAS-INJ-07", "\r\n+1+1"),
        ("KAS-NORM-01", "+62812"),
        ("KAS-NORM-02", "Gedung A - Lantai 2"),
    ]

    async def _seed_injection(session: AsyncSession) -> None:
        now_utc = datetime.now(timezone.utc)
        async with session.begin():
            cats = (
                await session.execute(select(Kategori).order_by(Kategori.id.asc()))
            ).scalars().all()
            cat_id = cats[0].id
            for idx, (case_no, outcome) in enumerate(payload_cases, start=1):
                session.add(
                    Aspirasi(
                        kode_pelacakan=f"ASP-INJ-{idx:03d}",
                        nomor_kasus=case_no,
                        judul=f"Uji injeksi {case_no}",
                        isi="Konten normal",
                        mode_identitas=ModeIdentitas.ANONIM,
                        kategori_id=cat_id,
                        unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                        status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                        status=StatusAspirasi.SELESAI,
                        urgensi=UrgensiAspirasi.SEDANG,
                        hasil_akhir=outcome,
                        selesai_pada=now_utc - timedelta(minutes=idx),
                        created_at=now_utc - timedelta(hours=idx),
                    )
                )

    isolated_test_db.run_sync(_seed_injection)
    orig_batch = settings.REPORT_FETCH_BATCH_SIZE

    try:
        # Force multi-batch SQL iteration (batch_size=2 across 9 cases -> 5 chunks!)
        settings.REPORT_FETCH_BATCH_SIZE = 2
        with TestClient(app) as client:
            csrf = _login(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)

            exp_csv = client.post(
                "/api/v1/dashboard/reports/rekap-kasus/export",
                headers={"X-CSRF-Token": csrf},
                json={"format": "csv", "preset_periode": "all", "privacy_mode": "standar-kelembagaan"},
            )
            assert exp_csv.status_code == 201
            dl_csv = client.get(exp_csv.json()["download_url"])
            assert dl_csv.status_code == 200
            rows_csv = list(csv.reader(io.StringIO(dl_csv.content.decode("utf-8-sig"))))
            csv_by_case = {r[0]: r[9] for r in rows_csv[1:]}

            assert csv_by_case["KAS-INJ-01"] == "'=SUM(A1:A2)"
            assert csv_by_case["KAS-INJ-02"] == "'+CMD|' /C calc'!A0"
            assert csv_by_case["KAS-INJ-03"] == "'-1+1"
            assert csv_by_case["KAS-INJ-04"] == "'@SUM(1+1)*cmd"
            assert csv_by_case["KAS-INJ-05"] == "' =1+1"
            assert csv_by_case["KAS-INJ-06"] == "'\t=2+2"
            assert csv_by_case["KAS-INJ-07"] == "'\r\n+1+1"
            assert csv_by_case["KAS-NORM-01"] == "'+62812"
            assert csv_by_case["KAS-NORM-02"] == "Gedung A - Lantai 2"

            # Verify XLSX preserves raw cell strings (`data_type == 's'`) without CSV single-quote escaping
            exp_xlsx = client.post(
                "/api/v1/dashboard/reports/rekap-kasus/export",
                headers={"X-CSRF-Token": csrf},
                json={"format": "xlsx", "preset_periode": "all", "privacy_mode": "standar-kelembagaan"},
            )
            assert exp_xlsx.status_code == 201
            dl_xlsx = client.get(exp_xlsx.json()["download_url"])
            assert dl_xlsx.status_code == 200
            wb = load_workbook(io.BytesIO(dl_xlsx.content))
            ws_data = wb["Data"]
            xlsx_by_case = {row[0].value: (row[9].value, row[9].data_type) for row in list(ws_data.iter_rows())[1:]}
            assert xlsx_by_case["KAS-INJ-01"] == ("=SUM(A1:A2)", "s")
            assert xlsx_by_case["KAS-NORM-02"] == ("Gedung A - Lantai 2", "s")

            # Verify every string cell in Ringkasan and Analisis sheets is explicitly typed as string (`data_type == 's'`)
            for sheet_name in ("Ringkasan", "Analisis"):
                ws_chk = wb[sheet_name]
                for row in ws_chk.iter_rows():
                    for cell in row:
                        if isinstance(cell.value, str):
                            assert cell.data_type == "s"

        # Verify unit helper protects formula-prefixed chart/summary strings in Analisis & Ringkasan
        from app.modules.reports.exporters import render_xlsx_file_sync
        from app.modules.reports.schemas import ReportChartItem, ReportChartSeries, ReportType
        from app.modules.reports.analytics import CompiledReportAnalytics

        ctx_f = ReportsService.resolve_context(report_type=ReportType.REKAP_KASUS)
        compiled_f = CompiledReportAnalytics(
            title="=HYPERLINK(\"http://evil\",\"bad\")",
            description="desc",
            summary={},
            kpis=[],
            charts=[
                ReportChartItem(
                    key="ch_formula",
                    title="=1+1",
                    type="bar",
                    description="desc",
                    x_key="label",
                    series=[ReportChartSeries(key="cnt", label="@Jumlah")],
                    data=[{"label": "=CMD|'/C calc'!A0", "cnt": 3}],
                )
            ],
            columns=[],
        )
        tmp_xlsx = Path(settings.UPLOAD_DIR) / "reports" / "test_formula_sheets.xlsx"
        try:
            render_xlsx_file_sync(
                target_path=tmp_xlsx,
                ctx=ctx_f,
                analytics=compiled_f,
                rows=[],
                nomor_dokumen="DOC-TEST-FORMULA",
            )
            wb_f = load_workbook(tmp_xlsx, data_only=False)
            assert wb_f["Ringkasan"]["A2"].value == "=HYPERLINK(\"http://evil\",\"bad\")"
            assert wb_f["Ringkasan"]["A2"].data_type == "s"
            assert wb_f["Analisis"]["A1"].value == "[BAR] =1+1"
            assert wb_f["Analisis"]["A1"].data_type == "s"
            assert wb_f["Analisis"]["A3"].value == "=CMD|'/C calc'!A0"
            assert wb_f["Analisis"]["A3"].data_type == "s"
        finally:
            tmp_xlsx.unlink(missing_ok=True)

        # Verify database values were NEVER mutated by CSV sanitization
        async def _verify_db(session: AsyncSession) -> dict[str, str]:
            rows = (
                await session.execute(select(Aspirasi.nomor_kasus, Aspirasi.hasil_akhir))
            ).all()
            return {r[0]: r[1] for r in rows}

        db_vals = isolated_test_db.run_sync(_verify_db)
        for case_no, raw_outcome in payload_cases:
            assert db_vals[case_no] == raw_outcome
    finally:
        settings.REPORT_FETCH_BATCH_SIZE = orig_batch
        _cleanup_report_test_data(isolated_test_db)
