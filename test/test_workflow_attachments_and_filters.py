"""Unit, integration, and API tests for workflow manual intake, filters, unified timeline, and private attachment downloads."""

import asyncio
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestException, ValidationException
from app.core.rate_limiter import default_rate_limiter
from app.core.security import hash_access_code, hash_password
from app.models import (
    Aspirasi,
    KetersediaanPengurus,
    Lampiran,
    ModeIdentitas,
    Pengguna,
    PeranPengguna,
    PrediksiML,
    ProfilPengurus,
    RiwayatPenugasan,
    RiwayatStatus,
    RiwayatValidasiKlasifikasi,
    StatusAspirasi,
    StatusVerifikasi,
    TipeLampiran,
    UrgensiAspirasi,
)
from app.modules.classification import default_model_registry
from app.modules.users.models import Pengguna as UserModel
from app.modules.workflow.models import (
    RiwayatPenugasan as PenugasanModel,
    RiwayatStatus as StatusHistoryModel,
)
from app.modules.workflow.schemas import PromoteAspirationRequest
from app.modules.workflow.service import WorkflowService
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_SUPER_ADMIN_EMAIL = "wfext.superadmin@dpm.ums.ac.id"
_SUPER_ADMIN_PASSWORD = "SuperAdminWfExt!99"
_MEMBER2_EMAIL = "wfext.anggota2@dpm.ums.ac.id"
_MEMBER2_PASSWORD = "AnggotaTwoWfExt!99"

_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


def _login_and_csrf(client: TestClient, identifier: str, password: str) -> str:
    res = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
    )
    assert res.status_code == 200, res.text
    csrf_val = client.cookies.get(settings.CSRF_COOKIE_NAME)
    assert csrf_val
    return csrf_val


def _csrf_headers(csrf_token: str) -> dict[str, str]:
    return {
        settings.CSRF_HEADER_NAME: csrf_token,
        "Origin": "http://localhost:3000",
    }


def _cleanup_wfext_data(
    isolated_test_db: TestDatabaseContext,
    *,
    attachment_paths: Optional[list[Path]] = None,
) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(RiwayatValidasiKlasifikasi))
            await session.execute(delete(PrediksiML))
            await session.execute(delete(Lampiran))
            await session.execute(delete(RiwayatPenugasan))
            await session.execute(delete(RiwayatStatus))
            await session.execute(delete(Aspirasi))
            await session.execute(
                delete(Pengguna).where(
                    Pengguna.email.in_([_SUPER_ADMIN_EMAIL, _MEMBER2_EMAIL])
                )
            )

    isolated_test_db.run_sync(_op)
    for file_path in attachment_paths or []:
        try:
            file_path.unlink(missing_ok=True)
        except OSError:
            pass


def _seed_extra_users(isolated_test_db: TestDatabaseContext) -> dict[str, int]:
    async def _op(session: AsyncSession) -> dict[str, int]:
        async with session.begin():
            koor = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_COORDINATOR_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            member1 = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_MEMBER_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            student = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_STUDENT_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()

            sa_user = Pengguna(
                nama="Super Admin Uji WFExt",
                email=_SUPER_ADMIN_EMAIL,
                kata_sandi=hash_password(_SUPER_ADMIN_PASSWORD),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SAWFE001",
                status_aktif=True,
            )
            member2 = Pengguna(
                nama="Anggota Dua WFExt",
                email=_MEMBER2_EMAIL,
                kata_sandi=hash_password(_MEMBER2_PASSWORD),
                peran=PeranPengguna.ANGGOTA,
                nomor_induk="WFEANG2",
                status_aktif=True,
            )
            member2.profil_pengurus = ProfilPengurus(
                komisi="Komisi I (Advokasi & Pengawasan)",
                jabatan="Anggota Komisi I — Bidang Advokasi",
                ketersediaan=KetersediaanPengurus.TERSEDIA,
                kapasitas_maksimal=5,
            )
            session.add_all([sa_user, member2])
            await session.flush()
            return {
                "koordinator": int(koor.id),
                "anggota1": int(member1.id),
                "anggota2": int(member2.id),
                "mahasiswa": int(student.id),
                "super_admin": int(sa_user.id),
            }

    return isolated_test_db.run_sync(_op)


@pytest.mark.unit
def test_workflow_unit_date_range_unit_filter_and_unified_timeline() -> None:
    """Validate date range bounds, canonical unit filter normalization, and unified timeline transitions."""
    # 1. Date range validation
    start_dt, end_dt = WorkflowService._parse_date_range(date(2026, 12, 1), date(2026, 12, 10))
    assert start_dt == datetime(2026, 12, 1, 0, 0, 0)
    assert end_dt == datetime(2026, 12, 10, 23, 59, 59, 999999)

    with pytest.raises(BadRequestException) as exc_info:
        WorkflowService._parse_date_range(date(2026, 12, 11), date(2026, 12, 10))
    assert exc_info.value.code == "INVALID_DATE_RANGE"

    # 2. Target unit filter normalization & invalid target rejection
    assert WorkflowService._parse_unit_filter(None) is None
    assert WorkflowService._parse_unit_filter("all") is None
    assert WorkflowService._parse_unit_filter("direktorat keuangan") == "Direktorat Keuangan"
    with pytest.raises(ValidationException) as unit_exc:
        WorkflowService._parse_unit_filter("Unit Tidak Resmi Kampus")
    assert unit_exc.value.code == "INVALID_TARGET_UNIT"

    # 3. Unified timeline merges status updates & PIC assignment chronologically with status_sebelum/sesudah
    koor = UserModel(id=1, nama="Ketua K1", email="k1@dpm.ums.ac.id", kata_sandi="x", peran=PeranPengguna.KOORDINATOR, status_aktif=True)
    pic1 = UserModel(id=2, nama="Anggota 1", email="a1@dpm.ums.ac.id", kata_sandi="x", peran=PeranPengguna.ANGGOTA, status_aktif=True)
    pic2 = UserModel(id=3, nama="Anggota 2", email="a2@dpm.ums.ac.id", kata_sandi="x", peran=PeranPengguna.ANGGOTA, status_aktif=True)

    t0 = datetime(2026, 12, 1, 1, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(hours=1)
    t2 = t0 + timedelta(hours=2)
    t3 = t0 + timedelta(hours=3)
    t4 = t0 + timedelta(hours=4)

    status_rows = [
        StatusHistoryModel(
            id=1, aspirasi_id=10, pengguna_id=None, pengguna=None,
            status=StatusAspirasi.DITERIMA, status_verifikasi="menunggu_verifikasi",
            aksi_label="Aspirasi Diterima", catatan_publik="Masuk antrean.", tampil_publik=True,
            created_at=t0, deleted_at=None,
        ),
        StatusHistoryModel(
            id=2, aspirasi_id=10, pengguna_id=1, pengguna=koor,
            status=StatusAspirasi.DITINJAU, status_verifikasi="diteruskan_kasus",
            aksi_label="Dipromosikan ke Kasus Operasional", catatan_publik="Dipromosikan.", tampil_publik=True,
            created_at=t1, deleted_at=None,
        ),
        StatusHistoryModel(
            id=3, aspirasi_id=10, pengguna_id=1, pengguna=koor,
            status=StatusAspirasi.SELESAI, status_verifikasi="diteruskan_kasus",
            aksi_label="Kasus Diselesaikan", catatan_publik="Selesai ditangani.", tampil_publik=True,
            created_at=t2, deleted_at=None,
        ),
        StatusHistoryModel(
            id=4, aspirasi_id=10, pengguna_id=1, pengguna=koor,
            status=StatusAspirasi.DITINDAKLANJUTI, status_verifikasi="diteruskan_kasus",
            aksi_label="Kasus Dibuka Kembali", catatan_publik="Muncul kendala lanjutan.", tampil_publik=False,
            created_at=t3, deleted_at=None,
        ),
    ]
    assignment_rows = [
        PenugasanModel(
            id=11, aspirasi_id=10, pic_sebelumnya_id=None, pic_sebelumnya=None,
            pic_baru_id=2, pic_baru=pic1, ditugaskan_oleh_id=1, ditugaskan_oleh=koor,
            catatan="PIC awal", created_at=t1 + timedelta(minutes=5), deleted_at=None,
        ),
        PenugasanModel(
            id=12, aspirasi_id=10, pic_sebelumnya_id=2, pic_sebelumnya=pic1,
            pic_baru_id=3, pic_baru=pic2, ditugaskan_oleh_id=1, ditugaskan_oleh=koor,
            catatan="Dialihkan beban kerja", created_at=t4, deleted_at=None,
        ),
    ]

    timeline = WorkflowService._build_unified_timeline(status_rows, assignment_rows)
    assert [e.event_id for e in timeline] == [
        "status-1", "status-2", "assignment-11", "status-3", "status-4", "assignment-12"
    ]
    assert [e.jenis_aktivitas for e in timeline] == [
        "verification", "promoted", "pic_assigned", "resolved", "reopened", "pic_reassigned"
    ]
    assert timeline[1].status_sebelum == "Diterima" and timeline[1].status_sesudah == "Ditinjau"
    assert timeline[3].status_sebelum == "Ditinjau" and timeline[3].status_sesudah == "Selesai"
    assert timeline[4].status_sebelum == "Selesai" and timeline[4].status_sesudah == "Ditindaklanjuti"
    assert timeline[4].tampil_publik is False
    assert timeline[2].tampil_publik is False
    assert timeline[5].pic_sebelumnya.id == 2 and timeline[5].pic_baru.id == 3


@pytest.mark.integration
def test_workflow_manual_intake_ml_isolation_and_transaction_rollback(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify POST /dashboard/aspirations RBAC/ML isolation, rollback atomicity, and HITL immutability."""
    _reset_limiter()
    _cleanup_wfext_data(isolated_test_db)
    _seed_extra_users(isolated_test_db)
    app = isolated_test_db.create_app()

    try:
        # 1. Unauthorized/role restrictions on POST /api/v1/dashboard/aspirations
        with TestClient(app) as anon_client:
            r_unauth = anon_client.post(
                "/api/v1/dashboard/aspirations",
                json={"judul": "Test unauthenticated", "isi": "Isi aspirasi percobaan tidak terautentikasi"},
            )
            assert r_unauth.status_code == 401

        for email, password in (
            (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
            (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
            (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PASSWORD),
        ):
            _reset_limiter()
            with TestClient(app) as denied_client:
                csrf = _login_and_csrf(denied_client, email, password)
                r_denied = denied_client.post(
                    "/api/v1/dashboard/aspirations",
                    headers=_csrf_headers(csrf),
                    json={
                        "judul": "Keluhan jaringan Wi-Fi ruang kelas gedung G",
                        "isi": "Wi-Fi gedung G selalu terputus ketika mahasiswa mengakses KRS dan ujian daring.",
                        "is_anonymous": True,
                    },
                )
                assert r_denied.status_code == 403
                assert r_denied.json()["code"] == "FORBIDDEN_PERMISSION"

        # 2. Koordinator creates manual aspiration (with active ML & with ML unavailable graceful degradation)
        _reset_limiter()
        with TestClient(app) as koor_client:
            csrf = _login_and_csrf(
                koor_client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers = _csrf_headers(csrf)

            # Missing CSRF -> 403
            r_no_csrf = koor_client.post(
                "/api/v1/dashboard/aspirations",
                json={"judul": "Test tanpa csrf token", "isi": "Isi aspirasi percobaan tanpa header CSRF"},
            )
            assert r_no_csrf.status_code == 403
            assert r_no_csrf.json()["code"] == "CSRF_VALIDATION_FAILED"

            # Valid non-anonymous manual intake pre-verified
            r_manual = koor_client.post(
                "/api/v1/dashboard/aspirations",
                headers=headers,
                json={
                    "judul": "Gangguan jaringan Wi-Fi dan portal MyKRS di Gedung F",
                    "isi": "Sejak pagi akses Wi-Fi di lantai tiga Gedung F terus terputus saat mahasiswa mengisi KRS.",
                    "is_anonymous": False,
                    "nama_pelapor": "Rani Puspita",
                    "nim_pelapor": "L200230077",
                    "email_pelapor": "l200230077@student.ums.ac.id",
                    "whatsapp_pelapor": "081233445566",
                    "unit_tujuan": "Direktorat Sistem dan Teknologi Informasi",
                    "status_verifikasi": "diterima",
                    "urgensi": "Tinggi",
                    "is_publik": False,
                    "catatan": "Dicatat koordinator dari audiensi langsung perwakilan kelas.",
                },
            )
            assert r_manual.status_code == 201, r_manual.text
            body = r_manual.json()
            asp_id = body["item"]["id"]
            assert body["item"]["status_verifikasi"] == "diterima"
            assert body["item"]["unit_tujuan"] == "Direktorat Sistem dan Teknologi Informasi"
            assert body["item"]["kontak_tindak_lanjut"]["nim_pelapor"] == "L200230077"
            assert body["ml_status"] == "berhasil"
            assert body["prediksi_ml_terbaru"] is not None
            initial_pred_id = body["prediksi_ml_terbaru"]["id"]
            initial_pred_unit = body["prediksi_ml_terbaru"]["prediksi_unit_tujuan"]

            # Graceful degradation: unloaded model NEVER blocks manual creation
            default_model_registry.unload()
            try:
                r_degraded = koor_client.post(
                    "/api/v1/dashboard/aspirations",
                    headers=headers,
                    json={
                        "judul": "AC ruang kuliah J.2.3 mati total selama tiga hari",
                        "isi": "Pendingin ruangan di ruang J.2.3 tidak menyala dan membuat suasana perkuliahan pengap.",
                        "is_anonymous": True,
                    },
                )
                assert r_degraded.status_code == 201, r_degraded.text
                assert r_degraded.json()["ml_status"] == "gagal"
                assert r_degraded.json()["item"]["is_anonymous"] is True
                degraded_id = r_degraded.json()["item"]["id"]
            finally:
                default_model_registry.load_from_settings()

            # 3. HITL classification correction stays separate from ML snapshot even after workflow mutations
            cats = koor_client.get("/api/v1/meta/categories").json()["categories"]
            r_hitl = koor_client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "corrected",
                    "final_kategori_id": cats[0]["id"],
                    "final_urgensi": "Kritis",
                    "final_unit_tujuan": "Direktorat Keuangan",
                    "catatan": "Koreksi manual untuk menguji isolasi snapshot prediksi awal.",
                },
            )
            assert r_hitl.status_code == 200, r_hitl.text

            r_prom = koor_client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/promote",
                headers=headers,
                json={},
            )
            assert r_prom.status_code == 200
            assert (
                koor_client.patch(
                    f"/api/v1/dashboard/cases/{asp_id}",
                    headers=headers,
                    json={"status": "Ditindaklanjuti", "catatan": "Unit sudah dihubungi."},
                ).status_code
                == 200
            )
            det_after = koor_client.get(f"/api/v1/dashboard/cases/{asp_id}").json()
            assert det_after["prediksi_ml_terbaru"]["id"] == initial_pred_id
            assert det_after["prediksi_ml_terbaru"]["prediksi_unit_tujuan"] == initial_pred_unit
            assert det_after["riwayat_validasi_klasifikasi"][0]["keputusan"] == "corrected"

        # 4. Transaction rollback atomicity: simulated commit failure leaves zero partial promotion state
        async def _verify_rollback(session: AsyncSession) -> None:
            koor = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_COORDINATOR_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            from app.modules.rbac.service import RbacService

            ctx = await RbacService.resolve_context(session, koor)
            with patch.object(session, "commit", side_effect=RuntimeError("Simulated DB commit failure")):
                with pytest.raises(RuntimeError, match="Simulated DB commit failure"):
                    await WorkflowService.promote_to_case(
                        session,
                        actor_ctx=ctx,
                        aspiration_id=degraded_id,
                        payload=PromoteAspirationRequest(penanggung_jawab_id=koor.id),
                    )
            await session.rollback()
            row = (await session.execute(select(Aspirasi).where(Aspirasi.id == degraded_id))).scalar_one()
            assert row.nomor_kasus is None
            assert row.status_verifikasi == StatusVerifikasi.MENUNGGU_VERIFIKASI
            assigns = (
                await session.execute(select(RiwayatPenugasan).where(RiwayatPenugasan.aspirasi_id == degraded_id))
            ).scalars().all()
            assert assigns == []

        isolated_test_db.run_sync(_verify_rollback)
    finally:
        default_model_registry.load_from_settings()
        _cleanup_wfext_data(isolated_test_db)


@pytest.mark.integration
def test_workflow_filters_timeline_and_attachment_download_bola(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify unit/date/SLA/overdue filters, unified timeline, expired tracking, and BOLA attachment downloads."""
    _reset_limiter()
    _cleanup_wfext_data(isolated_test_db)
    ids = _seed_extra_users(isolated_test_db)
    created_files: list[Path] = []
    app = isolated_test_db.create_app()

    try:
        # Seed intake/case records + private binary PNG files outside webroot
        upload_root = settings.UPLOAD_DIR.resolve()
        sub_dir = upload_root / "aspirations"
        sub_dir.mkdir(parents=True, exist_ok=True)
        valid_key_intake = "aspirations/wfext_intake_bukti.png"
        valid_key_case = "aspirations/wfext_case_bukti.png"
        (upload_root / valid_key_intake).write_bytes(_MINIMAL_PNG)
        (upload_root / valid_key_case).write_bytes(_MINIMAL_PNG)
        created_files.extend([upload_root / valid_key_intake, upload_root / valid_key_case])

        now_utc = datetime.now(timezone.utc)

        async def _seed_cases_and_attachments(session: AsyncSession) -> dict[str, int]:
            async with session.begin():
                # 1. Unpromoted intake aspiration (unit Keuangan, older created_at) with attachment
                intake_asp = Aspirasi(
                    kode_pelacakan="ASP-UMS-2026-WFEINT01",
                    judul="Pertanyaan potongan biaya praktikum lab",
                    isi="Mohon rincian komponen biaya praktikum semester ini yang tertera pada tagihan.",
                    mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                    nama_pelapor="Ahmad Fauzan",
                    nim_pelapor="L200230011",
                    email_pelapor="l200230011@student.ums.ac.id",
                    whatsapp_pelapor="081211112222",
                    unit_tujuan="Direktorat Keuangan",
                    status_verifikasi=StatusVerifikasi.MENUNGGU_VERIFIKASI,
                    status=StatusAspirasi.DITERIMA,
                    urgensi=UrgensiAspirasi.SEDANG,
                    is_publik=False,
                    created_at=now_utc - timedelta(days=10),
                )
                # 2. Overdue active case assigned to anggota1 (tenggat_sla in past) + valid & traversal/missing attachments
                overdue_case = Aspirasi(
                    kode_pelacakan="ASP-UMS-2026-WFEOVD01",
                    nomor_kasus="KAS-K1-2026-WFEOVD01",
                    judul="Kerusakan AC perpustakaan pusat",
                    isi="Suhu ruang baca lantai dua panas karena AC mati sejak minggu lalu.",
                    mode_identitas=ModeIdentitas.ANONIM,
                    unit_tujuan="Direktorat Aset, Sarana, dan Prasarana",
                    status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                    status=StatusAspirasi.DITINDAKLANJUTI,
                    urgensi=UrgensiAspirasi.TINGGI,
                    penanggung_jawab_id=ids["anggota1"],
                    tenggat_sla=now_utc - timedelta(days=2),
                    is_publik=False,
                    created_at=now_utc - timedelta(days=6),
                )
                # 3. Closed-late case assigned to anggota2 (selesai_pada > tenggat_sla + expired access code > 30d)
                closed_late_case = Aspirasi(
                    kode_pelacakan="ASP-UMS-2026-WFEEXP01",
                    nomor_kasus="KAS-K1-2026-WFEEXP01",
                    judul="Gangguan portal pengisian nilai SIAKAD",
                    isi="Portal SIAKAD gagal menyimpan nilai praktikum oleh dosen pengampu.",
                    mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                    nama_pelapor="Dina Kartika",
                    nim_pelapor="L200230022",
                    email_pelapor="l200230022@student.ums.ac.id",
                    whatsapp_pelapor="081299990000",
                    kode_akses_hash=hash_access_code("ExpiredCodeWfExt!2026"),
                    selesai_pada=now_utc - timedelta(days=35),
                    kode_akses_expires_at=now_utc - timedelta(days=5),
                    unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                    status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                    status=StatusAspirasi.SELESAI,
                    urgensi=UrgensiAspirasi.KRITIS,
                    penanggung_jawab_id=ids["anggota2"],
                    tenggat_sla=now_utc - timedelta(days=40),
                    is_publik=False,
                    created_at=now_utc - timedelta(days=50),
                )
                # 4. On-track active case assigned to anggota1 (tenggat_sla in future)
                ontrack_case = Aspirasi(
                    kode_pelacakan="ASP-UMS-2026-WFEONT01",
                    nomor_kasus="KAS-K1-2026-WFEONT01",
                    judul="Permintaan perpanjangan waktu pendaftaran beasiswa",
                    isi="Banyak mahasiswa belum memperoleh surat keterangan aktif fakultas tepat waktu.",
                    mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                    nama_pelapor="Bima Sakti",
                    nim_pelapor="L200230033",
                    email_pelapor="l200230033@student.ums.ac.id",
                    whatsapp_pelapor="081288887777",
                    unit_tujuan="Direktorat Kemahasiswaan dan Pengembangan Talenta Inovasi",
                    status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                    status=StatusAspirasi.DITINJAU,
                    urgensi=UrgensiAspirasi.RENDAH,
                    penanggung_jawab_id=ids["anggota1"],
                    tenggat_sla=now_utc + timedelta(days=5),
                    is_publik=False,
                    created_at=now_utc - timedelta(days=1),
                )
                session.add_all([intake_asp, overdue_case, closed_late_case, ontrack_case])
                await session.flush()

                att_intake = Lampiran(
                    aspirasi_id=intake_asp.id, nama_file="tagihan.png", storage_key=valid_key_intake,
                    mime_type="image/png", ukuran_kb=1, tipe_lampiran=TipeLampiran.BUKTI_PELAPOR,
                )
                att_case = Lampiran(
                    aspirasi_id=overdue_case.id, nama_file="ac_rusak.png", storage_key=valid_key_case,
                    mime_type="image/png", ukuran_kb=1, tipe_lampiran=TipeLampiran.BUKTI_PELAPOR,
                )
                att_traversal = Lampiran(
                    aspirasi_id=overdue_case.id, nama_file="evil.png", storage_key="../../.env",
                    mime_type="image/png", ukuran_kb=1, tipe_lampiran=TipeLampiran.BUKTI_PELAPOR,
                )
                att_missing = Lampiran(
                    aspirasi_id=overdue_case.id, nama_file="missing.png", storage_key="aspirations/nonexistent_file.png",
                    mime_type="image/png", ukuran_kb=1, tipe_lampiran=TipeLampiran.BUKTI_PELAPOR,
                )
                session.add_all([att_intake, att_case, att_traversal, att_missing])
                session.add(
                    RiwayatStatus(
                        aspirasi_id=overdue_case.id, pengguna_id=ids["koordinator"],
                        status=StatusAspirasi.DITINDAKLANJUTI, status_verifikasi="diteruskan_kasus",
                        aksi_label="Dipromosikan ke Kasus Operasional", catatan_publik="Audit timeline.",
                        tampil_publik=True,
                    )
                )
                session.add(
                    RiwayatPenugasan(
                        aspirasi_id=overdue_case.id, pic_sebelumnya_id=None,
                        pic_baru_id=ids["anggota1"], ditugaskan_oleh_id=ids["koordinator"],
                        catatan="Cek gedung perpustakaan.",
                    )
                )
                await session.flush()
                return {
                    "intake_id": int(intake_asp.id),
                    "overdue_case_id": int(overdue_case.id),
                    "closed_late_id": int(closed_late_case.id),
                    "ontrack_id": int(ontrack_case.id),
                    "att_intake_id": int(att_intake.id),
                    "att_case_id": int(att_case.id),
                    "att_traversal_id": int(att_traversal.id),
                    "att_missing_id": int(att_missing.id),
                }

        seeded = isolated_test_db.run_sync(_seed_cases_and_attachments)

        # 1. Public tracking expired vs wrong access code
        with TestClient(app) as pub_client:
            r_bad_code = pub_client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": "ASP-UMS-2026-WFEEXP01", "kode_akses": "WrongCode!123"},
            )
            assert r_bad_code.status_code == 401
            assert r_bad_code.json()["code"] == "ACCESS_CODE_INVALID"

            r_expired = pub_client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": "ASP-UMS-2026-WFEEXP01", "kode_akses": "ExpiredCodeWfExt!2026"},
            )
            assert r_expired.status_code == 410
            assert r_expired.json()["code"] == "ACCESS_CODE_EXPIRED"

        # 2. Koordinator tests intake filters, case filters (unit, sla_from/to, overdue), unified timeline, & attachment download
        _reset_limiter()
        with TestClient(app) as koor_client:
            _login_and_csrf(koor_client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)

            # Intake filters: unit_tujuan + date_from/date_to
            r_unit = koor_client.get(
                "/api/v1/dashboard/aspirations",
                params={"unit_tujuan": "Direktorat Keuangan"},
            )
            assert r_unit.status_code == 200
            assert [i["id"] for i in r_unit.json()["items"]] == [seeded["intake_id"]]

            r_date = koor_client.get(
                "/api/v1/dashboard/aspirations",
                params={
                    "date_from": (now_utc - timedelta(days=12)).date().isoformat(),
                    "date_to": (now_utc - timedelta(days=8)).date().isoformat(),
                },
            )
            assert r_date.status_code == 200
            assert [i["id"] for i in r_date.json()["items"]] == [seeded["intake_id"]]

            assert (
                koor_client.get(
                    "/api/v1/dashboard/aspirations",
                    params={"date_from": "2026-12-10", "date_to": "2026-12-01"},
                ).json()["code"]
                == "INVALID_DATE_RANGE"
            )
            assert (
                koor_client.get(
                    "/api/v1/dashboard/aspirations",
                    params={"unit_tujuan": "Unit Fiktif"},
                ).json()["code"]
                == "INVALID_TARGET_UNIT"
            )

            # Case filters: unit_tujuan, overdue=true/false, sla_from/sla_to
            r_ovd = koor_client.get("/api/v1/dashboard/cases", params={"overdue": "true"})
            assert r_ovd.status_code == 200
            assert {i["id"] for i in r_ovd.json()["items"]} == {
                seeded["overdue_case_id"],
                seeded["closed_late_id"],
            }

            r_ontrack = koor_client.get("/api/v1/dashboard/cases", params={"overdue": "false"})
            assert r_ontrack.status_code == 200
            assert [i["id"] for i in r_ontrack.json()["items"]] == [seeded["ontrack_id"]]

            r_sla = koor_client.get(
                "/api/v1/dashboard/cases",
                params={
                    "sla_from": (now_utc + timedelta(days=1)).date().isoformat(),
                    "sla_to": (now_utc + timedelta(days=10)).date().isoformat(),
                    "unit_tujuan": "Direktorat Kemahasiswaan dan Pengembangan Talenta Inovasi",
                },
            )
            assert r_sla.status_code == 200
            assert [i["id"] for i in r_sla.json()["items"]] == [seeded["ontrack_id"]]

            # Unified timeline on /cases/{id}/history
            r_hist = koor_client.get(f"/api/v1/dashboard/cases/{seeded['overdue_case_id']}/history")
            assert r_hist.status_code == 200
            hist_body = r_hist.json()
            assert len(hist_body["timeline"]) == 2
            assert {e["jenis_aktivitas"] for e in hist_body["timeline"]} == {"promoted", "pic_assigned"}

            # Attachment download checks for koordinator
            r_dl_intake = koor_client.get(f"/api/v1/dashboard/attachments/{seeded['att_intake_id']}/download")
            assert r_dl_intake.status_code == 200
            assert r_dl_intake.content == _MINIMAL_PNG
            assert "attachment;" in r_dl_intake.headers["content-disposition"].lower()
            assert r_dl_intake.headers.get("x-content-type-options") == "nosniff"

            r_dl_trav = koor_client.get(f"/api/v1/dashboard/attachments/{seeded['att_traversal_id']}/download")
            assert r_dl_trav.status_code == 400
            assert r_dl_trav.json()["code"] == "INVALID_ATTACHMENT_PATH"
            assert str(upload_root) not in r_dl_trav.text

            r_dl_miss = koor_client.get(f"/api/v1/dashboard/attachments/{seeded['att_missing_id']}/download")
            assert r_dl_miss.status_code == 404
            assert r_dl_miss.json()["code"] == "ATTACHMENT_FILE_NOT_FOUND"
            assert str(upload_root) not in r_dl_miss.text

        # 3. Attachment BOLA & anggota DB scoping checks
        _reset_limiter()
        with TestClient(app) as a1_client:
            _login_and_csrf(a1_client, settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD)
            # anggota1 with overdue=true ONLY sees own overdue case (never anggota2's closed_late_case)
            r_a1_ovd = a1_client.get("/api/v1/dashboard/cases", params={"overdue": "true"})
            assert r_a1_ovd.status_code == 200
            assert [i["id"] for i in r_a1_ovd.json()["items"]] == [seeded["overdue_case_id"]]

            # anggota1 CAN download attachment of own case
            r_a1_dl = a1_client.get(f"/api/v1/dashboard/attachments/{seeded['att_case_id']}/download")
            assert r_a1_dl.status_code == 200
            assert r_a1_dl.content == _MINIMAL_PNG

            # anggota1 CANNOT download unpromoted intake attachment -> 403 FORBIDDEN_CASE_OWNER
            r_a1_intake = a1_client.get(f"/api/v1/dashboard/attachments/{seeded['att_intake_id']}/download")
            assert r_a1_intake.status_code == 403
            assert r_a1_intake.json()["code"] == "FORBIDDEN_CASE_OWNER"

        _reset_limiter()
        with TestClient(app) as a2_client:
            _login_and_csrf(a2_client, _MEMBER2_EMAIL, _MEMBER2_PASSWORD)
            # anggota2 CANNOT download anggota1's case attachment -> 403 FORBIDDEN_CASE_OWNER
            r_a2_dl = a2_client.get(f"/api/v1/dashboard/attachments/{seeded['att_case_id']}/download")
            assert r_a2_dl.status_code == 403
            assert r_a2_dl.json()["code"] == "FORBIDDEN_CASE_OWNER"

        # 4. mahasiswa & super_admin denied attachment download -> 403 FORBIDDEN_PERMISSION
        for email, password in (
            (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
            (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PASSWORD),
        ):
            _reset_limiter()
            with TestClient(app) as denied_client:
                _login_and_csrf(denied_client, email, password)
                r_den = denied_client.get(f"/api/v1/dashboard/attachments/{seeded['att_case_id']}/download")
                assert r_den.status_code == 403
                assert r_den.json()["code"] == "FORBIDDEN_PERMISSION"

        # 5. Unauthenticated denied -> 401 UNAUTHENTICATED
        with TestClient(app) as anon_client:
            r_anon = anon_client.get(f"/api/v1/dashboard/attachments/{seeded['att_case_id']}/download")
            assert r_anon.status_code == 401
            assert r_anon.json()["code"] == "UNAUTHENTICATED"
    finally:
        _cleanup_wfext_data(isolated_test_db, attachment_paths=created_files)
