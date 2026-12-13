"""Functional, Authorization, Privacy, and Data Integrity tests for Dashboard Summary & Team."""

import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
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
    Kategori,
    KetersediaanPengurus,
    ModeIdentitas,
    Pengguna,
    PeranPengguna,
    Permission,
    PrediksiML,
    ProfilPengurus,
    RiwayatPenugasan,
    RiwayatStatus,
    Role,
    RolePermission,
    StatusAspirasi,
    StatusInferensiML,
    StatusValidasiML,
    StatusVerifikasi,
    SurveiKepuasan,
    UrgensiAspirasi,
)
from app.modules.rbac.constants import PermissionCode
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_SUPER_ADMIN_EMAIL = "dash.superadmin@dpm.ums.ac.id"
_SUPER_ADMIN_PW = "DashSuperAdmin!2026"
_MEMBER2_EMAIL = "dash.anggota2@dpm.ums.ac.id"
_MEMBER2_PW = "DashAnggotaTwo!2026"
_INACTIVE_MEMBER_EMAIL = "dash.inactive@dpm.ums.ac.id"
_INACTIVE_MEMBER_PW = "DashInactive!2026"


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


def _login(client: TestClient, identifier: str, password: str) -> None:
    res = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
    )
    assert res.status_code == 200, res.text


def _cleanup_dashboard_data(isolated_test_db: TestDatabaseContext) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(SurveiKepuasan))
            await session.execute(delete(PrediksiML))
            await session.execute(delete(RiwayatPenugasan))
            await session.execute(delete(RiwayatStatus))
            await session.execute(delete(Aspirasi))
            await session.execute(
                delete(Pengguna).where(
                    Pengguna.email.in_(
                        [_SUPER_ADMIN_EMAIL, _MEMBER2_EMAIL, _INACTIVE_MEMBER_EMAIL]
                    )
                )
            )

    isolated_test_db.run_sync(_op)


async def _toggle_role_permission(
    session: AsyncSession,
    *,
    role_code: str,
    perm_code: str,
    do_grant: bool,
) -> bool:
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


def _seed_dashboard_dataset(isolated_test_db: TestDatabaseContext) -> dict[str, int]:
    """Create rich deterministic aspirations, cases, assignments, ML predictions, and users."""
    now_utc = datetime.now(timezone.utc)
    # Place month-1 records cleanly within current month vs older year for period testing
    cur_year = now_utc.year
    prev_year = cur_year - 1

    async def _op(session: AsyncSession) -> dict[str, int]:
        async with session.begin():
            koor = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_COORDINATOR_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            anggota1 = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_MEMBER_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()

            sa = Pengguna(
                nama="Super Admin Dash",
                email=_SUPER_ADMIN_EMAIL,
                kata_sandi=hash_password(_SUPER_ADMIN_PW),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SADASH01",
                status_aktif=True,
            )
            anggota2 = Pengguna(
                nama="Anggota Kedua Komisi I",
                email=_MEMBER2_EMAIL,
                kata_sandi=hash_password(_MEMBER2_PW),
                peran=PeranPengguna.ANGGOTA,
                nomor_induk="DASHANG2",
                status_aktif=True,
            )
            anggota2.profil_pengurus = ProfilPengurus(
                komisi="Komisi I (Advokasi & Pengawasan)",
                jabatan="Anggota Komisi I — Bidang Keuangan & Beasiswa",
                ketersediaan=KetersediaanPengurus.PADAT,
                kapasitas_maksimal=4,
                spesialisasi_json=["Keuangan & Biaya Pendidikan"],
            )
            inactive = Pengguna(
                nama="Pengurus Nonaktif Dash",
                email=_INACTIVE_MEMBER_EMAIL,
                kata_sandi=hash_password(_INACTIVE_MEMBER_PW),
                peran=PeranPengguna.ANGGOTA,
                nomor_induk="DASHINA1",
                status_aktif=False,
            )
            session.add_all([sa, anggota2, inactive])
            await session.flush()

            cats = (
                await session.execute(
                    select(Kategori).where(Kategori.is_active.is_(True), Kategori.deleted_at.is_(None)).order_by(Kategori.id.asc())
                )
            ).scalars().all()
            cat_ti = next(c for c in cats if c.nama == "Teknologi Informasi & Jaringan")
            cat_fin = next(c for c in cats if c.nama == "Keuangan & Biaya Pendidikan")

            # --- 7 records covering every state & edge case ---
            # 1. Intake menunggu_verifikasi (current year, category NULL)
            a1_wait = Aspirasi(
                kode_pelacakan="ASP-UMS-DASH-001",
                judul="Lampu koridor redup Gedung C",
                isi="Lampu lorong lantai satu gedung C kurang terang saat malam hari.",
                mode_identitas=ModeIdentitas.ANONIM,
                email_pelapor="secret_anon_nim@student.ums.ac.id",
                whatsapp_pelapor="081200009999",
                kategori_id=None,
                unit_tujuan=None,
                status_verifikasi=StatusVerifikasi.MENUNGGU_VERIFIKASI,
                status=StatusAspirasi.DITERIMA,
                urgensi=UrgensiAspirasi.RENDAH,
                created_at=now_utc - timedelta(hours=10),
            )
            # 2. Intake butuh_info (current year)
            a2_info = Aspirasi(
                kode_pelacakan="ASP-UMS-DASH-002",
                judul="Kendala login SSO mahasiswa baru",
                isi="Akun SSO tidak bisa login ke portal akademik setelah reset password.",
                mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                nama_pelapor="Pelapor Identik Rahasia",
                nim_pelapor="L200230901",
                kategori_id=cat_ti.id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.BUTUH_INFO,
                status=StatusAspirasi.DITERIMA,
                urgensi=UrgensiAspirasi.SEDANG,
                created_at=now_utc - timedelta(hours=8),
            )
            # 3. Accepted non-case (diterima) -> MUST NOT count as case
            a3_noncase = Aspirasi(
                kode_pelacakan="ASP-UMS-DASH-003",
                judul="Saran penambahan jam buka perpustakaan",
                isi="Mohon pertimbangan perpanjangan jam operasional ruang baca saat UAS.",
                mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                nama_pelapor="Budi",
                nim_pelapor="L200230902",
                kategori_id=cat_ti.id,
                unit_tujuan="Direktorat Akademik dan Admisi",
                status_verifikasi=StatusVerifikasi.DITERIMA,
                status=StatusAspirasi.DITERIMA,
                urgensi=UrgensiAspirasi.RENDAH,
                created_at=now_utc - timedelta(hours=6),
            )
            # 4. Rejected (ditolak) -> MUST NOT count as case or active
            a4_rejected = Aspirasi(
                kode_pelacakan="ASP-UMS-DASH-004",
                judul="Promosi event luar kampus",
                isi="Undangan acara pihak luar tidak berhubungan dengan fasilitas UMS.",
                mode_identitas=ModeIdentitas.ANONIM,
                kategori_id=None,
                status_verifikasi=StatusVerifikasi.DITOLAK,
                status=StatusAspirasi.DITOLAK,
                urgensi=UrgensiAspirasi.RENDAH,
                created_at=now_utc - timedelta(hours=5),
            )
            # 5. Case 1: Active OVERDUE & ESCALATED, reassigned from anggota1 -> anggota2!
            # Response time = 2 hours; currently assigned strictly to anggota2.
            c1_created = now_utc - timedelta(days=5)
            c1_active_overdue = Aspirasi(
                kode_pelacakan="ASP-UMS-DASH-005",
                nomor_kasus="KAS-K1-DASH-001",
                judul="Gangguan portal KRS utama",
                isi="Portal KRS tidak bisa diakses seluruh angkatan menjelang penutupan KRS.",
                mode_identitas=ModeIdentitas.ANONIM,
                nama_pelapor=None,
                kategori_id=cat_ti.id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.DITINDAKLANJUTI,
                urgensi=UrgensiAspirasi.KRITIS,
                penanggung_jawab_id=anggota2.id,
                dieskalasi=True,
                tujuan_eskalasi="Wakil Rektor II",
                direspons_pertama_pada=c1_created + timedelta(hours=2),
                tenggat_sla=now_utc - timedelta(days=1),  # ACTIVE OVERDUE
                created_at=c1_created,
            )
            # 6. Case 2: Closed LATE (Selesai, selesai_pada > tenggat_sla), assigned to anggota2
            # Response time = 4 hours; Resolution time = 48 hours = 2.0 days
            c2_created = now_utc - timedelta(days=4)
            c2_closed_late = Aspirasi(
                kode_pelacakan="ASP-UMS-DASH-006",
                nomor_kasus="KAS-K1-DASH-002",
                judul="Banding cicilan UKT terlambat diproses",
                isi="Pengajuan cicilan UKT semester ini belum mendapat balasan dari biro.",
                mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                nama_pelapor="Siti Rahma",
                nim_pelapor="L200230903",
                kategori_id=cat_fin.id,
                unit_tujuan="Direktorat Keuangan",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.SELESAI,
                urgensi=UrgensiAspirasi.TINGGI,
                penanggung_jawab_id=anggota2.id,
                dieskalasi=False,
                direspons_pertama_pada=c2_created + timedelta(hours=4),
                tenggat_sla=c2_created + timedelta(days=1),
                selesai_pada=c2_created + timedelta(days=2),  # CLOSED AFTER SLA DEADLINE
                created_at=c2_created,
            )
            # 7. Case 3: Active ON-TIME, UNASSIGNED (`penanggung_jawab_id=None`), created PREVIOUS YEAR!
            c3_created = datetime(prev_year, 11, 15, 10, 0, 0, tzinfo=timezone.utc)
            c3_prev_year_unassigned = Aspirasi(
                kode_pelacakan="ASP-UMS-DASH-007",
                nomor_kasus="KAS-K1-DASH-003",
                judul="Pengembalian kelebihan pembayaran UKT",
                isi="Saldo kelebihan UKT tahun lalu belum masuk ke rekening mahasiswa.",
                mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                nama_pelapor="Doni",
                nim_pelapor="L200220904",
                kategori_id=cat_fin.id,
                unit_tujuan="Direktorat Keuangan",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.DITINJAU,
                urgensi=UrgensiAspirasi.SEDANG,
                penanggung_jawab_id=None,
                direspons_pertama_pada=c3_created + timedelta(hours=6),
                tenggat_sla=now_utc + timedelta(days=5),  # ON-TIME
                created_at=c3_created,
            )
            session.add_all(
                [a1_wait, a2_info, a3_noncase, a4_rejected, c1_active_overdue, c2_closed_late, c3_prev_year_unassigned]
            )
            await session.flush()

            # Reassignment trail: c1 was previously assigned to anggota1, then reassigned to anggota2!
            # anggota1 must have 0 active cases and 1 historical assignment; anggota2 has 1 active + 1 closed!
            session.add_all(
                [
                    RiwayatPenugasan(
                        aspirasi_id=c1_active_overdue.id,
                        pic_sebelumnya_id=None,
                        pic_baru_id=anggota1.id,
                        ditugaskan_oleh_id=koor.id,
                        catatan="PIC awal anggota1",
                    ),
                    RiwayatPenugasan(
                        aspirasi_id=c1_active_overdue.id,
                        pic_sebelumnya_id=anggota1.id,
                        pic_baru_id=anggota2.id,
                        ditugaskan_oleh_id=koor.id,
                        catatan="Dialihkan ke anggota2",
                    ),
                    RiwayatPenugasan(
                        aspirasi_id=c2_closed_late.id,
                        pic_sebelumnya_id=None,
                        pic_baru_id=anggota2.id,
                        ditugaskan_oleh_id=koor.id,
                        catatan="PIC anggota2",
                    ),
                ]
            )
            session.add_all(
                [
                    RiwayatStatus(
                        aspirasi_id=c1_active_overdue.id,
                        pengguna_id=anggota2.id,
                        status=StatusAspirasi.DITINDAKLANJUTI,
                        status_verifikasi="diteruskan_kasus",
                        aksi_label="Tindak Lanjut Advokasi",
                        catatan_publik="CATATAN_RAHASIA_TIDAK_UNTUK_ACTIVITY_FEED secret_anon_nim@student.ums.ac.id",
                        tampil_publik=False,
                    ),
                    RiwayatStatus(
                        aspirasi_id=c2_closed_late.id,
                        pengguna_id=koor.id,
                        status=StatusAspirasi.SELESAI,
                        status_verifikasi="diteruskan_kasus",
                        aksi_label="Kasus Diselesaikan",
                        catatan_publik="Diselesaikan koordinasi keuangan.",
                        tampil_publik=True,
                    ),
                ]
            )
            session.add_all(
                [
                    PrediksiML(
                        aspirasi_id=a1_wait.id,
                        prediksi_kategori_id=cat_ti.id,
                        prediksi_urgensi=UrgensiAspirasi.SEDANG,
                        prediksi_unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                        status_inferensi=StatusInferensiML.BERHASIL,
                        status_validasi=StatusValidasiML.PENDING,
                    ),
                    PrediksiML(
                        aspirasi_id=c1_active_overdue.id,
                        prediksi_kategori_id=cat_ti.id,
                        prediksi_urgensi=UrgensiAspirasi.TINGGI,
                        prediksi_unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                        status_inferensi=StatusInferensiML.BERHASIL,
                        status_validasi=StatusValidasiML.CORRECTED,
                    ),
                    PrediksiML(
                        aspirasi_id=a4_rejected.id,
                        status_inferensi=StatusInferensiML.GAGAL,
                        status_validasi=StatusValidasiML.PENDING,
                    ),
                ]
            )
            await session.flush()

            return {
                "koordinator": int(koor.id),
                "anggota1": int(anggota1.id),
                "anggota2": int(anggota2.id),
                "cat_ti_id": int(cat_ti.id),
                "cat_fin_id": int(cat_fin.id),
                "c1_id": int(c1_active_overdue.id),
                "c2_id": int(c2_closed_late.id),
                "cur_year": cur_year,
                "prev_year": prev_year,
            }

    return isolated_test_db.run_sync(_op)


@pytest.mark.integration
def test_dashboard_summary_team_metrics_filters_and_data_integrity(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify exact SQL KPI calculations, filters, privacy stripping, and anti-double-counting integrity."""
    _reset_limiter()
    _cleanup_dashboard_data(isolated_test_db)
    meta = _seed_dashboard_dataset(isolated_test_db)
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as client:
            _login(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)

            # 1. Summary with period=all & range=6
            r_sum = client.get("/api/v1/dashboard/summary", params={"period": "all", "range": 6})
            assert r_sum.status_code == 200, r_sum.text
            s = r_sum.json()

            assert s["period_key"] == "all"
            assert s["range_months"] == 6
            assert len(s["tren_bulanan"]) == 6

            # Aspiration summary counts (7 records, no double counting between non-case & cases)
            ra = s["ringkasan_aspirasi"]
            assert ra["total_aspirasi"] == 7
            assert ra["aspirasi_masuk_periode"] == 7
            assert ra["aspirasi_menunggu_verifikasi"] == 1
            assert ra["aspirasi_butuh_info"] == 1
            assert ra["aspirasi_dalam_verifikasi"] == 2
            assert ra["aspirasi_diterima_non_kasus"] == 1
            assert ra["aspirasi_diterima_total"] == 4  # 1 non-case + 3 cases
            assert ra["aspirasi_ditolak"] == 1

            # Case summary counts (strictly 3 promoted cases; completed NOT counted as active!)
            rk = s["ringkasan_kasus"]
            assert rk["total_kasus"] == 3
            assert rk["kasus_aktif"] == 2  # c1 Ditindaklanjuti + c3 Ditinjau
            assert rk["kasus_ditinjau"] == 1
            assert rk["kasus_ditindaklanjuti"] == 1
            assert rk["kasus_menunggu_tanggapan"] == 0
            assert rk["kasus_selesai"] == 1  # c2
            assert rk["kasus_terlambat"] == 2  # c1 active overdue + c2 closed late
            assert rk["kasus_terlambat_aktif"] == 1  # c1 only!

            # KPI checks (response hours avg of 2h, 4h, 6h = 4.0h; resolution 1/3 = 33.33%; days = 2.0)
            kpi = s["kpi"]
            assert kpi["fast_response_hours"] == pytest.approx(4.0, abs=0.05)
            assert kpi["resolution_rate_percent"] == pytest.approx(33.33, abs=0.05)
            assert kpi["avg_resolution_days"] == pytest.approx(2.0, abs=0.05)
            assert kpi["escalated_cases_count"] == 1
            assert kpi["escalation_rate_percent"] == pytest.approx(33.33, abs=0.05)

            # Survey unavailable -> NEVER fabricates default score
            assert s["kepuasan_mahasiswa"] == {
                "available": False,
                "avg_score": None,
                "respondent_count": 0,
            }

            # Distributions & ML summary
            cat_dist = {d["kategori_nama"]: d for d in s["distribusi_kategori"]}
            assert cat_dist["Teknologi Informasi & Jaringan"]["jumlah_aspirasi"] == 3
            assert cat_dist["Teknologi Informasi & Jaringan"]["jumlah_kasus"] == 1
            assert cat_dist["Keuangan & Biaya Pendidikan"]["jumlah_aspirasi"] == 2
            assert cat_dist["Keuangan & Biaya Pendidikan"]["jumlah_kasus"] == 2
            assert cat_dist["Belum Dikategorikan"]["jumlah_aspirasi"] == 2
            assert cat_dist["Belum Dikategorikan"]["jumlah_kasus"] == 0

            urg_dist = {d["urgensi"]: d for d in s["distribusi_urgensi"]}
            assert urg_dist["Kritis"]["jumlah_aspirasi"] == 1
            assert urg_dist["Tinggi"]["jumlah_aspirasi"] == 1

            unit_dist = {d["unit_tujuan"]: d for d in s["distribusi_unit_tujuan"]}
            assert unit_dist["Direktorat Sistem dan Teknologi Informasi"]["jumlah_aspirasi"] == 2
            assert unit_dist["Direktorat Keuangan"]["jumlah_aspirasi"] == 2

            assert s["rekap_ml"] == {
                "total_prediksi": 3,
                "berhasil": 2,
                "gagal": 1,
                "pending_validasi": 2,
                "approved": 0,
                "corrected": 1,
            }

            # Phase 8.6.4: ml_readiness, distribusi_prediksi_ml, prediksi_ml_terbaru & validasi_ml_terbaru
            readiness = s["ml_readiness"]
            assert readiness["state"] in {"ready", "degraded", "unavailable", "not_loaded"}
            assert "checksum_verified" in readiness
            assert "sklearn_compatible" in readiness
            assert "targets" in readiness
            assert "sha256" not in str(readiness).lower() or "checksum_verified" in readiness

            ml_dist_kat = {d["label"]: d["jumlah"] for d in s["distribusi_prediksi_ml"]["kategori"]}
            assert sum(ml_dist_kat.values()) == 2
            ml_dist_unit = {d["label"]: d["jumlah"] for d in s["distribusi_prediksi_ml"]["unit_tujuan"]}
            assert sum(ml_dist_unit.values()) == 2

            assert len(s["prediksi_ml_terbaru"]) == 3
            pred_statuses = {p["status_inferensi"] for p in s["prediksi_ml_terbaru"]}
            assert pred_statuses == {"berhasil", "gagal"}
            assert s["validasi_ml_terbaru"] == []

            # Attention cases prioritize active overdue critical escalated case #1 & leak zero PII
            assert s["top_kasus_perhatian"][0]["id"] == meta["c1_id"]
            assert s["top_kasus_perhatian"][0]["is_overdue"] is True
            raw_sum_text = r_sum.text
            for secret_str in (
                "secret_anon_nim@student.ums.ac.id",
                "081200009999",
                "CATATAN_RAHASIA_TIDAK_UNTUK_ACTIVITY_FEED",
                "Pelapor Identik Rahasia",
                "L200230901",
            ):
                assert secret_str not in raw_sum_text

            # 2. Seed a satisfaction survey -> summary reflects real average score
            async def _add_survey(session: AsyncSession) -> None:
                async with session.begin():
                    session.add(SurveiKepuasan(aspirasi_id=meta["c2_id"], skor_bintang=4, ulasan="Baik"))

            isolated_test_db.run_sync(_add_survey)
            s_with_surv = client.get("/api/v1/dashboard/summary").json()
            assert s_with_surv["kepuasan_mahasiswa"] == {
                "available": True,
                "avg_score": 4.0,
                "respondent_count": 1,
            }

            # 3. Period filter (`prev_year` isolates the single unassigned case from previous year!)
            s_prev = client.get("/api/v1/dashboard/summary", params={"period": str(meta["prev_year"])}).json()
            assert s_prev["ringkasan_aspirasi"]["total_aspirasi"] == 7  # all-time dimension baseline
            assert s_prev["ringkasan_aspirasi"]["aspirasi_masuk_periode"] == 1
            assert s_prev["ringkasan_kasus"]["total_kasus"] == 1
            assert s_prev["ringkasan_kasus"]["kasus_aktif"] == 1

            # Dimension filters: kategori_id & unit_tujuan & date_from/date_to
            s_fin = client.get(
                "/api/v1/dashboard/summary",
                params={
                    "kategori_id": meta["cat_fin_id"],
                    "unit_tujuan": "direktorat keuangan",
                    "status": "Selesai",
                },
            ).json()
            assert s_fin["ringkasan_aspirasi"]["aspirasi_masuk_periode"] == 1
            assert s_fin["ringkasan_kasus"]["kasus_selesai"] == 1

            # Validation errors: invalid period, conflict period + date_from, invalid date range, invalid unit
            assert client.get("/api/v1/dashboard/summary", params={"period": "bad-period"}).json()["code"] == "INVALID_PERIOD"
            assert (
                client.get(
                    "/api/v1/dashboard/summary",
                    params={"period": str(meta["cur_year"]), "date_from": f"{meta['cur_year']}-01-01"},
                ).json()["code"]
                == "INVALID_FILTER_COMBINATION"
            )
            assert (
                client.get(
                    "/api/v1/dashboard/summary",
                    params={"date_from": "2026-12-10", "date_to": "2026-12-01"},
                ).json()["code"]
                == "INVALID_DATE_RANGE"
            )
            assert (
                client.get(
                    "/api/v1/dashboard/summary",
                    params={"unit_tujuan": "Unit Tidak Resmi"},
                ).json()["code"]
                == "INVALID_TARGET_UNIT"
            )

            # 4. Team endpoint verification (`/api/v1/dashboard/team`)
            r_team = client.get("/api/v1/dashboard/team", params={"period": "all"})
            assert r_team.status_code == 200, r_team.text
            t = r_team.json()
            assert t["unassigned_active_count"] == 1  # c3 only!
            assert "secret_anon_nim" not in r_team.text
            assert "CATATAN_RAHASIA_TIDAK_UNTUK_ACTIVITY_FEED" not in r_team.text

            members_by_id = {m["pengguna_id"]: m for m in t["team"]}
            assert len(members_by_id) == 3  # koordinator, anggota1, anggota2 (inactive excluded!)

            # anggota1: c1 was reassigned away -> 0 active cases, 1 historical assignment!
            m_a1 = members_by_id[meta["anggota1"]]
            assert m_a1["kasus_aktif"] == 0
            assert m_a1["total_penugasan_historis"] == 1
            assert m_a1["utilisasi_persen"] == 0

            # anggota2: 1 active case (c1), 1 closed case (c2 -> MUST NOT count as active!),
            # 2 SLA breaches, capacity 4 -> 25% utilization!
            m_a2 = members_by_id[meta["anggota2"]]
            assert m_a2["kasus_aktif"] == 1
            assert m_a2["kasus_selesai"] == 1
            assert m_a2["kasus_terlambat"] == 2
            assert m_a2["kasus_terlambat_aktif"] == 1
            assert m_a2["kasus_prioritas_tinggi_kritis"] == 2
            assert m_a2["total_kasus_periode"] == 2
            assert m_a2["total_penugasan_historis"] == 2
            assert m_a2["utilisasi_persen"] == 25
            assert m_a2["avg_response_hours"] == pytest.approx(3.0, abs=0.05)  # avg(2h, 4h)
            assert m_a2["avg_resolution_days"] == pytest.approx(2.0, abs=0.05)

            # Commission distribution matches sum across team members
            kom_dist = {k["komisi"]: k for k in t["distribusi_komisi"]}
            kom1 = kom_dist["Komisi I (Advokasi & Pengawasan)"]
            assert kom1["jumlah_anggota"] == 3
            assert kom1["kasus_aktif"] == 1
            assert kom1["kasus_selesai"] == 1
            assert kom1["kasus_terlambat"] == 2

            # Progression breakdown across all 3 cases
            prog = {p["status"]: p["jumlah"] for p in t["perkembangan_penyelesaian"]}
            assert prog == {
                "Ditinjau": 1,
                "Ditindaklanjuti": 1,
                "Menunggu Tanggapan": 0,
                "Selesai": 1,
            }
            assert len(t["aktivitas_penanganan_terbaru"]) >= 2

            # Invalid filter combinations rejected on /team too
            assert (
                client.get(
                    "/api/v1/dashboard/team",
                    params={"period": str(meta["cur_year"]), "date_to": f"{meta['cur_year']}-12-31"},
                ).json()["code"]
                == "INVALID_FILTER_COMBINATION"
            )
    finally:
        _cleanup_dashboard_data(isolated_test_db)


@pytest.mark.integration
def test_dashboard_summary_remains_200_and_reports_unavailable_readiness_on_ml_failure(
    isolated_test_db: TestDatabaseContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When ML artifact checksum fails, `/dashboard/summary` still returns 200 OK with `unavailable` readiness."""
    import json
    import shutil
    from app.modules.classification.ml.pipeline import default_model_registry

    _reset_limiter()
    _cleanup_dashboard_data(isolated_test_db)
    _seed_dashboard_dataset(isolated_test_db)

    bad_manifest = tmp_path / "manifest.json"
    raw_manifest = json.loads(
        (settings.ML_ARTIFACTS_DIR / "manifest.json").read_text(encoding="utf-8")
    )
    raw_manifest["pipeline"]["sha256"] = "a" * 64
    model_dir = tmp_path / "model_result"
    model_dir.mkdir(parents=True)
    shutil.copy2(
        settings.ML_ARTIFACTS_DIR / "model_result" / "pipeline_aspirasi_ums.joblib",
        model_dir / "pipeline_aspirasi_ums.joblib",
    )
    bad_manifest.write_text(json.dumps(raw_manifest), encoding="utf-8")

    monkeypatch.setattr(settings, "ML_MANIFEST_PATH", str(bad_manifest))
    monkeypatch.setattr(settings, "ML_VERIFY_CHECKSUMS", True)

    app = isolated_test_db.create_app()
    try:
        with TestClient(app) as client:
            _login(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)
            res = client.get("/api/v1/dashboard/summary")
            assert res.status_code == 200, res.text
            body = res.json()
            readiness = body["ml_readiness"]
            assert readiness["state"] == "unavailable"
            assert readiness["error_code"] == "CHECKSUM_MISMATCH"
            assert readiness["checksum_verified"] is False
            assert readiness["checked_at"] is not None
            # Must never leak filesystem paths or full SHA-256 digests
            assert str(tmp_path) not in res.text
            assert ("a" * 64) not in res.text
    finally:
        default_model_registry.unload()
        _cleanup_dashboard_data(isolated_test_db)


@pytest.mark.integration
def test_dashboard_rbac_authorization_and_permission_enforcement(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify RBAC enforces `dashboard.view` strictly via DB permissions without role bypasses."""
    _reset_limiter()
    _cleanup_dashboard_data(isolated_test_db)
    _seed_dashboard_dataset(isolated_test_db)
    app = isolated_test_db.create_app()

    try:
        # 1. Unauthenticated -> 401
        with TestClient(app) as anon_client:
            for path in ("/api/v1/dashboard/summary", "/api/v1/dashboard/team"):
                r_unauth = anon_client.get(path)
                assert r_unauth.status_code == 401
                assert r_unauth.json()["code"] == "UNAUTHENTICATED"

        # 2. anggota, mahasiswa, and super_admin denied by default (403 FORBIDDEN_PERMISSION)
        for email, pw in (
            (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
            (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
            (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PW),
        ):
            _reset_limiter()
            with TestClient(app) as denied_client:
                _login(denied_client, email, pw)
                for path in ("/api/v1/dashboard/summary", "/api/v1/dashboard/team"):
                    r_den = denied_client.get(path)
                    assert r_den.status_code == 403
                    assert r_den.json()["code"] == "FORBIDDEN_PERMISSION"

        # 3. Live DB permission revocation blocks koordinator; explicit DB grant enables access
        _reset_limiter()
        with TestClient(app) as koor_client:
            _login(koor_client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)
            assert koor_client.get("/api/v1/dashboard/summary").status_code == 200
            assert koor_client.get("/api/v1/dashboard/team").status_code == 200

            with _temp_role_permission(
                isolated_test_db,
                role_code=PeranPengguna.KOORDINATOR.value,
                perm_code=PermissionCode.DASHBOARD_VIEW.value,
                grant=False,
            ):
                assert koor_client.get("/api/v1/dashboard/summary").json()["code"] == "FORBIDDEN_PERMISSION"
                assert koor_client.get("/api/v1/dashboard/team").json()["code"] == "FORBIDDEN_PERMISSION"

        _reset_limiter()
        with TestClient(app) as sa_client:
            _login(sa_client, _SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PW)
            assert sa_client.get("/api/v1/dashboard/summary").status_code == 403
            with _temp_role_permission(
                isolated_test_db,
                role_code=PeranPengguna.SUPER_ADMIN.value,
                perm_code=PermissionCode.DASHBOARD_VIEW.value,
                grant=True,
            ):
                assert sa_client.get("/api/v1/dashboard/summary").status_code == 200
                assert sa_client.get("/api/v1/dashboard/team").status_code == 200
    finally:
        _cleanup_dashboard_data(isolated_test_db)


@pytest.mark.integration
def test_dashboard_summary_remains_200_and_reports_unavailable_readiness_on_ml_failure(
    isolated_test_db: TestDatabaseContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When ML artifact checksum fails, `/dashboard/summary` still returns 200 OK with `unavailable` readiness."""
    import json
    import shutil
    from app.modules.classification.ml.pipeline import default_model_registry

    _reset_limiter()
    _cleanup_dashboard_data(isolated_test_db)
    _seed_dashboard_dataset(isolated_test_db)

    bad_manifest = tmp_path / "manifest.json"
    raw_manifest = json.loads(
        (settings.ML_ARTIFACTS_DIR / "manifest.json").read_text(encoding="utf-8")
    )
    raw_manifest["pipeline"]["sha256"] = "a" * 64
    model_dir = tmp_path / "model_result"
    model_dir.mkdir(parents=True)
    shutil.copy2(
        settings.ML_ARTIFACTS_DIR / "model_result" / "pipeline_aspirasi_ums.joblib",
        model_dir / "pipeline_aspirasi_ums.joblib",
    )
    bad_manifest.write_text(json.dumps(raw_manifest), encoding="utf-8")

    monkeypatch.setattr(settings, "ML_MANIFEST_PATH", str(bad_manifest))
    monkeypatch.setattr(settings, "ML_VERIFY_CHECKSUMS", True)

    app = isolated_test_db.create_app()
    try:
        with TestClient(app) as client:
            _login(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)
            res = client.get("/api/v1/dashboard/summary")
            assert res.status_code == 200, res.text
            body = res.json()
            readiness = body["ml_readiness"]
            assert readiness["state"] == "unavailable"
            assert readiness["error_code"] == "CHECKSUM_MISMATCH"
            assert readiness["checksum_verified"] is False
            assert readiness["checked_at"] is not None
            # Must never leak filesystem paths or full SHA-256 digests
            assert str(tmp_path) not in res.text
            assert ("a" * 64) not in res.text
    finally:
        default_model_registry.unload()
        _cleanup_dashboard_data(isolated_test_db)
