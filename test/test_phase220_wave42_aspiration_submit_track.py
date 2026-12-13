"""Phase 2.2.0 Wave 4.2 tests: aspiration submission (3 identity models), 2FA tracking, privacy, CAPTCHA, and logs.

Runs strictly against the isolated MySQL test DB (`db_pengaduan_aspirasi_pytest`).
"""

import asyncio
from datetime import date, datetime, timedelta, timezone
import io
import json
from pathlib import Path
from typing import Optional

from fastapi.testclient import TestClient
import httpx
import pytest
import redis.exceptions as redis_exc
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.captcha import TurnstileCaptchaVerifier, get_captcha_verifier
from app.core.config import settings
from app.core.exceptions import (
    BadRequestException,
    ForbiddenException,
    ServiceUnavailableException,
    ValidationException,
)
from app.core.logging import setup_logging
from app.core.rate_limiter import (
    RedisRateLimitStore,
    build_rate_limit_store,
    default_rate_limiter,
)
from app.core.security import hash_access_code, hash_password, verify_access_code
from app.models import (
    Aspirasi,
    Fakultas,
    Kategori,
    Lampiran,
    LokasiKejadian,
    ModeIdentitas,
    Pengguna,
    PeranPengguna,
    ProfilMahasiswa,
    ProgramStudi,
    RiwayatStatus,
    StatusAspirasi,
    StatusVerifikasi,
    SurveiKepuasan,
)
from app.modules.aspirations.privacy import AspirationPrivacyPolicy
from app.modules.aspirations.schemas import PublicAspirationCreateRequest
from app.modules.aspirations.service import AspirationService
from app.modules.rbac.service import RbacService
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")


class _PassCaptchaVerifier:
    """Deterministic test CAPTCHA verifier accepting non-empty tokens."""

    async def verify(self, token: Optional[str], *, remote_ip: Optional[str] = None) -> None:
        _ = remote_ip
        if not token or not token.strip():
            raise BadRequestException(
                message="Verifikasi CAPTCHA wajib diisi sebelum mengirim aspirasi.",
                code="CAPTCHA_REQUIRED",
            )
        if token.strip() == "INVALID_TOKEN":
            raise ValidationException(
                message="Verifikasi CAPTCHA tidak valid atau telah kedaluwarsa.",
                code="CAPTCHA_INVALID",
            )


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


def _build_test_app(
    isolated_test_db: TestDatabaseContext,
    *,
    captcha_verifier=None,
):
    app = isolated_test_db.create_app()
    verifier = captcha_verifier or _PassCaptchaVerifier()
    app.dependency_overrides[get_captcha_verifier] = lambda: verifier
    return app


def _login_client(client: TestClient, identifier: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"identifier": identifier, "password": password})
    assert res.status_code == 200, res.text
    csrf_val = client.cookies.get(settings.CSRF_COOKIE_NAME)
    assert csrf_val
    return csrf_val


def _csrf_headers(csrf_token: str) -> dict[str, str]:
    return {
        settings.CSRF_HEADER_NAME: csrf_token,
        "Origin": "http://localhost:3000",
    }


def _cleanup_aspirations_and_masters(isolated_test_db: TestDatabaseContext) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(SurveiKepuasan))
            await session.execute(delete(Lampiran))
            await session.execute(delete(RiwayatStatus))
            await session.execute(delete(Aspirasi))
            await session.execute(delete(ProfilMahasiswa))
            await session.execute(delete(LokasiKejadian))
            await session.execute(delete(ProgramStudi))
            await session.execute(delete(Fakultas))

    isolated_test_db.run_sync(_op)


# ===========================================================================
# Scenarios 1, 2, 3, 4: All 3 Submission Identity Models + Privacy Defaults
# ===========================================================================


def test_wave42_submit_model1a_anonymous_without_login(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Scenario 1 & 7: Anonymous without login (optional contacts, hashed access code, is_publik=False)."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            # 1a-i: Pure anonymous with NO email and NO WhatsApp
            res_empty = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Fasilitas stop kontak ruang kuliah banyak rusak",
                    "isi": "Beberapa stop kontak pada ruang kuliah lantai dua tidak berfungsi selama dua pekan.",
                    "is_anonymous": True,
                    "captcha_token": "ok-token-1",
                },
            )
            assert res_empty.status_code == 201, res_empty.text
            body_empty = res_empty.json()
            assert body_empty["is_anonymous"] is True
            assert body_empty["is_publik"] is False
            assert body_empty["status"] == "Diterima"
            assert body_empty["status_verifikasi"] == "menunggu_verifikasi"
            assert body_empty["kode_pelacakan"].startswith("ASP-UMS-")
            assert body_empty["kode_akses"] and len(body_empty["kode_akses"]) >= 16
            assert body_empty["kode_akses_notice"] is not None

            # 1a-ii: Anonymous with voluntary email & WA (both optional, stored strictly hashed/restricted)
            res_vol = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Penerangan koridor gedung kuliah malam terlalu redup",
                    "isi": "Lampu koridor utara padam sehingga mahasiswa kesulitan berjalan saat kuliah sore.",
                    "is_anonymous": True,
                    "email_pelapor": "L200230555@student.ums.ac.id",
                    "whatsapp_pelapor": "081234567555",
                    "nama_pelapor": "Nama Yang Harus Diabaikan",
                    "nim_pelapor": "L200230555",
                    "lokasi_lainnya": "Koridor utara lantai 2",
                    "captcha_token": "ok-token-2",
                },
            )
            assert res_vol.status_code == 201, res_vol.text
            body_vol = res_vol.json()
            raw_code = body_vol["kode_akses"]
            assert raw_code

        # Verify DB state directly: kategori_id NULL, hash stored (never plaintext), identity cleared
        async def _check_db(session: AsyncSession) -> None:
            row_empty = (
                await session.execute(
                    select(Aspirasi).where(Aspirasi.kode_pelacakan == body_empty["kode_pelacakan"])
                )
            ).scalar_one()
            assert row_empty.pelapor_id is None
            assert row_empty.kategori_id is None
            assert row_empty.is_publik is False
            assert row_empty.is_rahasia is False
            assert row_empty.email_pelapor is None
            assert row_empty.whatsapp_pelapor is None
            assert row_empty.kode_akses_hash is not None
            assert row_empty.kode_akses_hash != body_empty["kode_akses"]
            assert len(row_empty.kode_akses_hash) == 64
            assert verify_access_code(body_empty["kode_akses"], row_empty.kode_akses_hash)
            assert row_empty.ip_pengirim_hash is not None and len(row_empty.ip_pengirim_hash) == 64
            assert "testclient" not in row_empty.ip_pengirim_hash

            row_vol = (
                await session.execute(
                    select(Aspirasi).where(Aspirasi.kode_pelacakan == body_vol["kode_pelacakan"])
                )
            ).scalar_one()
            assert row_vol.mode_identitas == ModeIdentitas.ANONIM
            assert row_vol.nama_pelapor is None
            assert row_vol.nim_pelapor is None
            assert row_vol.email_pelapor == "l200230555@student.ums.ac.id"
            assert row_vol.whatsapp_pelapor == "081234567555"
            assert row_vol.kode_akses_hash == hash_access_code(raw_code)

        isolated_test_db.run_sync(_check_db)
    finally:
        _cleanup_aspirations_and_masters(isolated_test_db)


def test_wave42_submit_model1b_anonymous_with_login(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Scenario 2: Logged-in anonymous preserves pelapor_id for /my/aspirations but strips PII & access code."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            csrf = _login_client(
                client,
                settings.SEED_STUDENT_EMAIL,
                settings.SEED_STUDENT_PASSWORD,
            )

            # Missing CSRF when logged in must be blocked 403
            res_no_csrf = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Kualitas koneksi wifi perpustakaan sering terputus",
                    "isi": "Koneksi jaringan wifi di lantai dua perpustakaan sering terputus saat jam sibuk.",
                    "is_anonymous": True,
                    "captcha_token": "ok-token",
                },
            )
            assert res_no_csrf.status_code == 403
            assert res_no_csrf.json()["code"] == "CSRF_VALIDATION_FAILED"

            # With valid CSRF -> succeeds, no kode_akses issued, linked to student account
            res = client.post(
                "/api/v1/public/aspirations",
                headers=_csrf_headers(csrf),
                json={
                    "judul": "Kualitas koneksi wifi perpustakaan sering terputus",
                    "isi": "Koneksi jaringan wifi di lantai dua perpustakaan sering terputus saat jam sibuk.",
                    "is_anonymous": True,
                    "captcha_token": "ok-token",
                },
            )
            assert res.status_code == 201, res.text
            body = res.json()
            assert body["is_anonymous"] is True
            assert body["kode_akses"] is None
            assert body["kode_akses_notice"] is None

            # Permanent account history shows the user's own anonymous submission (zero unit_tujuan leakage)
            my_list = client.get("/api/v1/my/aspirations")
            assert my_list.status_code == 200
            items = my_list.json()["data"]
            assert len(items) == 1
            assert items[0]["kode_pelacakan"] == body["kode_pelacakan"]
            assert items[0]["is_anonymous"] is True
            assert "unit_tujuan" not in items[0]

            my_detail = client.get(f"/api/v1/my/aspirations/{body['id']}")
            assert my_detail.status_code == 200
            detail_json = my_detail.json()
            assert detail_json["kode_pelacakan"] == body["kode_pelacakan"]
            assert "unit_tujuan" not in detail_json
            assert "kode_akses" not in detail_json
            assert "kode_akses_hash" not in detail_json

        async def _check_db(session: AsyncSession) -> None:
            student = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_STUDENT_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            row = (
                await session.execute(select(Aspirasi).where(Aspirasi.id == body["id"]))
            ).scalar_one()
            assert row.pelapor_id == student.id
            assert row.mode_identitas == ModeIdentitas.ANONIM
            assert row.nama_pelapor is None
            assert row.nim_pelapor is None
            assert row.email_pelapor is None
            assert row.whatsapp_pelapor is None
            assert row.kode_akses_hash is None

        isolated_test_db.run_sync(_check_db)
    finally:
        _cleanup_aspirations_and_masters(isolated_test_db)


def test_wave42_submit_model2_non_anonymous_without_login_and_attachment(
    isolated_test_db: TestDatabaseContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scenario 3: Non-anonymous guest with master lookup, multipart PNG magic bytes, and forbidden fields."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    monkeypatch.setattr(settings, "UPLOAD_DIR", tmp_path / "uploads")
    app = _build_test_app(isolated_test_db)

    async def _seed_master_fixtures(session: AsyncSession) -> tuple[int, int, int]:
        async with session.begin():
            fak = Fakultas(kode="FKI-W42", nama="FKI Wave42 (Uji)")
            session.add(fak)
            await session.flush()
            prodi = ProgramStudi(fakultas_id=fak.id, nama="Informatika Wave42 (Uji)", jenjang="S1")
            lok = LokasiKejadian(nama_gedung="Gedung J Wave42 (Uji)", lantai="Lantai 2")
            session.add_all([prodi, lok])
            await session.flush()
            return int(fak.id), int(prodi.id), int(lok.id)

    fak_id, prodi_id, lok_id = isolated_test_db.run_sync(_seed_master_fixtures)

    try:
        with TestClient(app) as client:
            # Manual kategori_id or is_rahasia must be rejected (extra="forbid")
            res_cat = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Pengajuan mencoba menyuntik kategori secara manual",
                    "isi": "Mahasiswa tidak boleh memilih kategori atau is_rahasia secara manual saat submit.",
                    "kategori_id": 1,
                    "captcha_token": "ok-token",
                },
            )
            assert res_cat.status_code == 422
            assert res_cat.json()["code"] == "VALIDATION_ERROR"

            # Fake PNG magic bytes rejected with 415 UNSUPPORTED_MEDIA_TYPE
            res_bad_file = client.post(
                "/api/v1/public/aspirations",
                data={
                    "judul": "AC ruang kuliah bocor di gedung pengujian lantai dua",
                    "isi": "Air dari unit AC menetes ke meja mahasiswa sehingga mengganggu perkuliahan.",
                    "is_anonymous": "false",
                    "nama_pelapor": "Rizky Pratama",
                    "nim_pelapor": "L200230777",
                    "email_pelapor": "l200230777@student.ums.ac.id",
                    "whatsapp_pelapor": "081234567777",
                    "lokasi_id": str(lok_id),
                    "captcha_token": "ok-token",
                },
                files={"attachment": ("bukti.png", b"NOT_A_REAL_PNG_CONTENT", "image/png")},
            )
            assert res_bad_file.status_code == 415
            assert res_bad_file.json()["code"] == "UNSUPPORTED_MEDIA_TYPE"

            # Valid multipart submission with genuine PNG magic header
            valid_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
            res_ok = client.post(
                "/api/v1/public/aspirations",
                data={
                    "judul": "AC ruang kuliah bocor di gedung pengujian lantai dua",
                    "isi": "Air dari unit AC menetes ke meja mahasiswa sehingga mengganggu perkuliahan.",
                    "is_anonymous": "false",
                    "nama_pelapor": "Rizky Pratama",
                    "nim_pelapor": "L200230777",
                    "email_pelapor": "L200230777@student.ums.ac.id",
                    "whatsapp_pelapor": "081234567777",
                    "fakultas_id": str(fak_id),
                    "program_studi_id": str(prodi_id),
                    "lokasi_id": str(lok_id),
                    "tanggal_kejadian": date.today().isoformat(),
                    "captcha_token": "ok-token",
                },
                files={"attachment": ("foto bukti.png", valid_png, "image/png")},
            )
            assert res_ok.status_code == 201, res_ok.text
            body = res_ok.json()
            assert body["is_anonymous"] is False
            assert body["is_publik"] is False
            assert body["lampiran_count"] == 1
            assert body["kode_akses"] is not None

        async def _check_db(session: AsyncSession) -> None:
            row = (
                await session.execute(select(Aspirasi).where(Aspirasi.id == body["id"]))
            ).scalar_one()
            assert row.pelapor_id is None
            assert row.nama_pelapor == "Rizky Pratama"
            assert row.nim_pelapor == "L200230777"
            assert row.email_pelapor == "l200230777@student.ums.ac.id"
            assert row.fakultas_id == fak_id
            assert row.program_studi_id == prodi_id
            assert row.lokasi_id == lok_id
            assert row.kategori_id is None

            att = (
                await session.execute(select(Lampiran).where(Lampiran.aspirasi_id == row.id))
            ).scalar_one()
            assert att.url_file is None
            assert att.mime_type == "image/png"
            assert (settings.UPLOAD_DIR / att.storage_key).exists()

        isolated_test_db.run_sync(_check_db)
    finally:
        _cleanup_aspirations_and_masters(isolated_test_db)


def test_wave42_submit_model3_non_anonymous_with_login_autofill_and_ownership(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Scenario 4: Non-anonymous logged-in auto-fills from account + profil_mahasiswa; isolates /my/aspirations."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    async def _attach_student_profile(session: AsyncSession) -> tuple[int, int, int]:
        async with session.begin():
            fak = Fakultas(kode="FT-W42", nama="Fakultas Teknik Wave42 (Uji)")
            session.add(fak)
            await session.flush()
            prodi = ProgramStudi(fakultas_id=fak.id, nama="Teknik Sipil Wave42 (Uji)", jenjang="S1")
            session.add(prodi)
            await session.flush()

            student = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_STUDENT_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            session.add(
                ProfilMahasiswa(
                    pengguna_id=student.id,
                    fakultas_id=fak.id,
                    program_studi_id=prodi.id,
                    nomor_whatsapp="081234560001",
                )
            )
            return int(student.id), int(fak.id), int(prodi.id)

    student_id, fak_id, prodi_id = isolated_test_db.run_sync(_attach_student_profile)

    try:
        with TestClient(app) as client:
            csrf = _login_client(
                client,
                settings.SEED_STUDENT_EMAIL,
                settings.SEED_STUDENT_PASSWORD,
            )
            # Submit WITHOUT typing nama/nim/email/wa/fakultas/prodi -> auto-filled from account!
            res = client.post(
                "/api/v1/public/aspirations",
                headers=_csrf_headers(csrf),
                json={
                    "judul": "Keterlambatan sinkronisasi nilai mata kuliah pada portal SIA",
                    "isi": "Nilai praktikum semester lalu belum muncul di transkrip sementara pada portal SIA.",
                    "is_anonymous": False,
                    "captcha_token": "ok-token",
                },
            )
            assert res.status_code == 201, res.text
            body = res.json()
            assert body["is_anonymous"] is False
            assert body["kode_akses"] is None

            # Even when internal workflow sets unit_tujuan on DB row, /my/aspirations* must NEVER expose it
            async def _set_internal_unit(session: AsyncSession) -> None:
                async with session.begin():
                    row = (
                        await session.execute(select(Aspirasi).where(Aspirasi.id == body["id"]))
                    ).scalar_one()
                    row.unit_tujuan = "Direktorat Keuangan"

            isolated_test_db.run_sync(_set_internal_unit)

            # Verify detail & list accessible by owner without exposing unit_tujuan
            own_list = client.get("/api/v1/my/aspirations")
            assert own_list.status_code == 200
            assert "unit_tujuan" not in own_list.json()["data"][0]
            assert "Direktorat Keuangan" not in own_list.text

            own_detail = client.get(f"/api/v1/my/aspirations/{body['id']}")
            assert own_detail.status_code == 200
            assert own_detail.json()["kode_pelacakan"] == body["kode_pelacakan"]
            assert "unit_tujuan" not in own_detail.json()
            assert "Direktorat Keuangan" not in own_detail.text

            # Another authenticated user (anggota) must NOT see student's aspiration via /my/aspirations/{id}
            client.cookies.clear()
            _login_client(client, settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD)
            other_detail = client.get(f"/api/v1/my/aspirations/{body['id']}")
            assert other_detail.status_code == 404
            assert other_detail.json()["code"] == "ASPIRATION_NOT_FOUND"

        async def _check_db(session: AsyncSession) -> None:
            row = (
                await session.execute(select(Aspirasi).where(Aspirasi.id == body["id"]))
            ).scalar_one()
            assert row.pelapor_id == student_id
            assert row.mode_identitas == ModeIdentitas.TERIDENTIFIKASI
            assert row.email_pelapor == settings.SEED_STUDENT_EMAIL.strip().lower()
            assert row.whatsapp_pelapor == "081234560001"
            assert row.fakultas_id == fak_id
            assert row.program_studi_id == prodi_id
            assert row.kode_akses_hash is None

        isolated_test_db.run_sync(_check_db)
    finally:
        _cleanup_aspirations_and_masters(isolated_test_db)


# ===========================================================================
# Scenario 5: NIM, UMS Student Email, Location & Date Validation
# ===========================================================================


def test_wave42_validation_nim_email_location_and_date(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Scenario 5: Enforce nim@student.ums.ac.id, NIM-email match, 3 location rules, and non-future date."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    async def _seed_two_faculties(session: AsyncSession) -> tuple[int, int, int]:
        async with session.begin():
            f1 = Fakultas(kode="F1-VAL", nama="Fakultas Satu (Uji)")
            f2 = Fakultas(kode="F2-VAL", nama="Fakultas Dua (Uji)")
            session.add_all([f1, f2])
            await session.flush()
            p2 = ProgramStudi(fakultas_id=f2.id, nama="Prodi Fakultas Dua (Uji)", jenjang="S1")
            lok = LokasiKejadian(nama_gedung="Gedung Val (Uji)", lantai="Lantai 1")
            session.add_all([p2, lok])
            await session.flush()
            return int(f1.id), int(p2.id), int(lok.id)

    f1_id, p2_id, lok_id = isolated_test_db.run_sync(_seed_two_faculties)

    try:
        with TestClient(app) as client:
            base = {
                "judul": "Validasi identitas email NIM dan lokasi kejadian",
                "isi": "Isi aspirasi pengujian validasi aturan bisnis Phase 2.2.0 minimal 25 karakter.",
                "captcha_token": "ok-token",
            }

            # 1. Non-UMS email domain rejected with INVALID_STUDENT_EMAIL
            r1 = client.post(
                "/api/v1/public/aspirations",
                json={
                    **base,
                    "is_anonymous": False,
                    "nama_pelapor": "Budi Santoso",
                    "nim_pelapor": "L200230111",
                    "email_pelapor": "budi@gmail.com",
                    "whatsapp_pelapor": "081234567111",
                },
            )
            assert r1.status_code == 422
            assert r1.json()["code"] == "INVALID_STUDENT_EMAIL"

            # 2. NIM != email local-part rejected with EMAIL_NIM_MISMATCH
            r2 = client.post(
                "/api/v1/public/aspirations",
                json={
                    **base,
                    "is_anonymous": False,
                    "nama_pelapor": "Budi Santoso",
                    "nim_pelapor": "L200230111",
                    "email_pelapor": "l200230999@student.ums.ac.id",
                    "whatsapp_pelapor": "081234567111",
                },
            )
            assert r2.status_code == 422
            assert r2.json()["code"] == "EMAIL_NIM_MISMATCH"

            # 3. Voluntary email on anonymous mode still validated as @student.ums.ac.id
            r3 = client.post(
                "/api/v1/public/aspirations",
                json={**base, "is_anonymous": True, "email_pelapor": "anon@yahoo.com"},
            )
            assert r3.status_code == 422
            assert r3.json()["code"] == "INVALID_STUDENT_EMAIL"

            # 4. Both lokasi_id and lokasi_lainnya set -> INVALID_LOCATION_COMBINATION
            _reset_limiter()
            r4 = client.post(
                "/api/v1/public/aspirations",
                json={
                    **base,
                    "is_anonymous": True,
                    "lokasi_id": lok_id,
                    "lokasi_lainnya": "Parkiran belakang",
                },
            )
            assert r4.status_code == 422
            assert r4.json()["code"] == "INVALID_LOCATION_COMBINATION"

            # 5. Mismatched fakultas_id & program_studi_id -> FACULTY_STUDY_PROGRAM_MISMATCH
            r5 = client.post(
                "/api/v1/public/aspirations",
                json={
                    **base,
                    "is_anonymous": False,
                    "nama_pelapor": "Budi Santoso",
                    "nim_pelapor": "L200230111",
                    "email_pelapor": "l200230111@student.ums.ac.id",
                    "whatsapp_pelapor": "081234567111",
                    "fakultas_id": f1_id,
                    "program_studi_id": p2_id,
                },
            )
            assert r5.status_code == 422
            assert r5.json()["code"] == "FACULTY_STUDY_PROGRAM_MISMATCH"

            # 6. Future tanggal_kejadian rejected
            r6 = client.post(
                "/api/v1/public/aspirations",
                json={
                    **base,
                    "is_anonymous": True,
                    "tanggal_kejadian": (date.today() + timedelta(days=5)).isoformat(),
                },
            )
            assert r6.status_code == 422
            assert r6.json()["code"] == "VALIDATION_ERROR"
    finally:
        _cleanup_aspirations_and_masters(isolated_test_db)


# ===========================================================================
# Scenario 6: Unique Ticket Generation Under Collision & Concurrent Requests
# ===========================================================================


def test_wave42_unique_ticket_collision_retry_and_concurrency(
    isolated_test_db: TestDatabaseContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scenario 6: Ticket generator survives forced DB collision and 8 concurrent parallel submissions."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)

    async def _run_concurrency_checks() -> None:
        verifier = _PassCaptchaVerifier()
        base_payload = PublicAspirationCreateRequest(
            judul="Pengujian konkurensi pembuatan nomor tiket unik",
            isi="Memastikan beberapa pengiriman paralel menghasilkan nomor tiket unik tanpa duplikasi.",
            is_anonymous=True,
            captcha_token="ok-token",
        )

        # 1. Seed one known ticket, then force generator to collide on attempt #1 and succeed on attempt #2
        fixed_ticket = "ASP-UMS-2026-COLLIDE1"
        fresh_ticket = "ASP-UMS-2026-RECOVER2"
        sequence = iter([fixed_ticket, fixed_ticket, fresh_ticket])
        monkeypatch.setattr(
            AspirationService,
            "generate_ticket_code",
            staticmethod(lambda *, year=None: next(sequence)),
        )

        async with isolated_test_db.session_factory() as s1:
            first = await AspirationService.submit_aspiration(
                s1,
                payload=base_payload,
                captcha_verifier=verifier,
                current_user=None,
                client_ip="127.0.0.1",
            )
            assert first.kode_pelacakan == fixed_ticket

        async with isolated_test_db.session_factory() as s2:
            second = await AspirationService.submit_aspiration(
                s2,
                payload=base_payload,
                captcha_verifier=verifier,
                current_user=None,
                client_ip="127.0.0.1",
            )
            assert second.kode_pelacakan == fresh_ticket

        monkeypatch.undo()

        # 2. Fire 8 concurrent submissions in parallel on independent async DB sessions
        async def _submit_one(idx: int) -> str:
            async with isolated_test_db.session_factory() as sess:
                res = await AspirationService.submit_aspiration(
                    sess,
                    payload=PublicAspirationCreateRequest(
                        judul=f"Pengajuan paralel serentak nomor uji {idx:02d}",
                        isi=f"Uraian aspirasi pengiriman konkuren nomor {idx:02d} dengan panjang mencukupi.",
                        is_anonymous=True,
                        captcha_token="ok-token",
                    ),
                    captcha_verifier=verifier,
                    current_user=None,
                    client_ip="127.0.0.1",
                )
                return res.kode_pelacakan

        tickets = await asyncio.gather(*[_submit_one(i) for i in range(8)])
        assert len(tickets) == 8
        assert len(set(tickets)) == 8

    try:
        asyncio.run(_run_concurrency_checks())
    finally:
        monkeypatch.undo()
        _cleanup_aspirations_and_masters(isolated_test_db)


# ===========================================================================
# Scenarios 7, 8, 9, 10: 2FA Tracking (Valid, Wrong Code, Expired, Public Feed)
# ===========================================================================


def test_wave42_tracking_valid_invalid_expired_and_public_feed_isolation(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Scenarios 7, 8, 9, 10: 2FA tracking, zero secret/PII leak, wrong code 401/429, >30d expired 410."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            res_sub = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Permintaan perbaikan proyektor ruang seminar utama",
                    "isi": "Proyektor ruang seminar sering mati mendadak saat presentasi tugas akhir mahasiswa.",
                    "is_anonymous": False,
                    "nama_pelapor": "Siti Rahma",
                    "nim_pelapor": "L200230444",
                    "email_pelapor": "l200230444@student.ums.ac.id",
                    "whatsapp_pelapor": "081234567444",
                    "captcha_token": "ok-token",
                },
            )
            assert res_sub.status_code == 201, res_sub.text
            sub_body = res_sub.json()
            ticket = sub_body["kode_pelacakan"]
            raw_code = sub_body["kode_akses"]
            asp_id = sub_body["id"]

            # Add an internal (tampil_publik=False) note -> must NEVER appear in tracking or public feed
            async def _add_internal_note(session: AsyncSession) -> None:
                async with session.begin():
                    session.add(
                        RiwayatStatus(
                            aspirasi_id=asp_id,
                            status=StatusAspirasi.DITERIMA,
                            aksi_label="Catatan Internal Rahasia",
                            catatan_publik="INTERNAL_ONLY_DO_NOT_EXPOSE",
                            tampil_publik=False,
                        )
                    )

            isolated_test_db.run_sync(_add_internal_note)

            # Newly created aspiration has is_publik=False -> MUST NOT appear on GET /public/aspirations
            feed_hidden = client.get("/api/v1/public/aspirations")
            assert feed_hidden.status_code == 200
            assert feed_hidden.json()["data"] == []
            assert feed_hidden.json()["meta"] == {
                "page": 1,
                "limit": 10,
                "total_items": 0,
                "total_pages": 0,
                "has_next": False,
                "has_prev": False,
            }

            # Scenario 8: Valid ticket + valid access code -> 200 OK without PII/secrets/internal notes
            track_ok = client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": ticket, "kode_akses": raw_code},
            )
            assert track_ok.status_code == 200, track_ok.text
            track_raw = json.dumps(track_ok.json())
            assert track_ok.json()["item"]["kode_pelacakan"] == ticket
            assert track_ok.json()["item"]["status_publik"] == "Menunggu Verifikasi"
            assert track_ok.json()["item"]["progress_percent"] == 25
            assert len(track_ok.json()["public_timeline"]) == 1
            for forbidden in (
                raw_code,
                "Siti Rahma",
                "L200230444",
                "l200230444@student.ums.ac.id",
                "081234567444",
                "INTERNAL_ONLY_DO_NOT_EXPOSE",
                "kode_akses_hash",
                "ip_pengirim_hash",
                "is_rahasia",
            ):
                assert forbidden not in track_raw

            # Scenario 9: Wrong access code -> 401 ACCESS_CODE_INVALID (same for unknown ticket)
            track_wrong = client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": ticket, "kode_akses": "WRONG-ACCESS-CODE-XYZ"},
            )
            assert track_wrong.status_code == 401
            assert track_wrong.json()["code"] == "ACCESS_CODE_INVALID"

            track_unknown = client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": "ASP-UMS-2026-NOTEXIST", "kode_akses": "WRONG-ACCESS-CODE-XYZ"},
            )
            assert track_unknown.status_code == 401
            assert track_unknown.json()["code"] == "ACCESS_CODE_INVALID"

            # Publish aspiration (is_publik=True) -> now visible on GET /public/aspirations with ZERO PII/code
            async def _mark_published_and_recent_selesai(session: AsyncSession) -> None:
                async with session.begin():
                    row = (
                        await session.execute(select(Aspirasi).where(Aspirasi.id == asp_id))
                    ).scalar_one()
                    recent_done = datetime.now(timezone.utc) - timedelta(days=10)
                    row.is_publik = True
                    row.status = StatusAspirasi.SELESAI
                    row.status_verifikasi = StatusVerifikasi.DITERUSKAN_KASUS
                    row.selesai_pada = recent_done
                    row.kode_akses_expires_at = recent_done + timedelta(days=30)

            isolated_test_db.run_sync(_mark_published_and_recent_selesai)

            feed_visible = client.get("/api/v1/public/aspirations")
            assert feed_visible.status_code == 200
            feed_body = feed_visible.json()
            assert len(feed_body["data"]) == 1
            feed_str = json.dumps(feed_body)
            assert ticket in feed_str
            for forbidden in (raw_code, "Siti Rahma", "L200230444", "081234567444", "INTERNAL_ONLY"):
                assert forbidden not in feed_str

            # Within 30-day post-Selesai window -> tracking STILL works & enables survey
            track_within_30d = client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": ticket, "kode_akses": raw_code},
            )
            assert track_within_30d.status_code == 200
            assert track_within_30d.json()["item"]["progress_percent"] == 100
            assert track_within_30d.json()["can_submit_survey"] is True

            # Scenario 10: Past selesai_pada + 30 days -> 410 ACCESS_CODE_EXPIRED, record stays archived
            async def _expire_access_code(session: AsyncSession) -> None:
                async with session.begin():
                    row = (
                        await session.execute(select(Aspirasi).where(Aspirasi.id == asp_id))
                    ).scalar_one()
                    old_done = datetime.now(timezone.utc) - timedelta(days=35)
                    row.selesai_pada = old_done
                    row.kode_akses_expires_at = old_done + timedelta(days=30)

            isolated_test_db.run_sync(_expire_access_code)

            track_expired = client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": ticket, "kode_akses": raw_code},
            )
            assert track_expired.status_code == 410
            assert track_expired.json()["code"] == "ACCESS_CODE_EXPIRED"

            # Verify aspiration & ticket remain permanently archived in DB
            async def _confirm_archived(session: AsyncSession) -> None:
                archived = (
                    await session.execute(select(Aspirasi).where(Aspirasi.kode_pelacakan == ticket))
                ).scalar_one_or_none()
                assert archived is not None
                assert archived.deleted_at is None

            isolated_test_db.run_sync(_confirm_archived)
    finally:
        _cleanup_aspirations_and_masters(isolated_test_db)


# ===========================================================================
# Scenario 11: Aspiration Persists When Post-Commit Downstream Process Fails
# ===========================================================================


def test_wave42_aspiration_persists_when_downstream_hook_fails(
    isolated_test_db: TestDatabaseContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scenario 11: Failure in post-commit downstream hook (e.g., future ML) never loses saved aspiration."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    async def _failing_hook(aspiration_id: int) -> str:
        raise RuntimeError(f"Simulated downstream ML failure for aspiration_id={aspiration_id}")

    monkeypatch.setattr(AspirationService, "_run_post_submit_hook", staticmethod(_failing_hook))

    try:
        with TestClient(app) as client:
            res = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Pengujian ketahanan penyimpanan saat proses lanjutan gagal",
                    "isi": "Aspirasi wajib tetap tersimpan di database walaupun proses ML atau lanjutan mengalami error.",
                    "is_anonymous": True,
                    "captcha_token": "ok-token",
                },
            )
            assert res.status_code == 201, res.text
            body = res.json()
            assert body["ml_status"] == "deferred"
            assert body["kode_akses"] is not None

            # Saved aspiration can immediately be tracked via 2FA!
            track = client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": body["kode_pelacakan"], "kode_akses": body["kode_akses"]},
            )
            assert track.status_code == 200
            assert track.json()["item"]["kode_pelacakan"] == body["kode_pelacakan"]
    finally:
        monkeypatch.undo()
        _cleanup_aspirations_and_masters(isolated_test_db)


# ===========================================================================
# Scenario 12: Server-Side Anonymous Reporter Contact Access Restrictions
# ===========================================================================


def test_wave42_anonymous_contact_access_restrictions_enforced_server_side(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Scenario 12: Voluntary anonymous contact restricted strictly to koordinator & assigned PIC anggota."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)

    async def _verify_privacy_matrix(session: AsyncSession) -> None:
        koordinator = (
            await session.execute(
                select(Pengguna).where(
                    Pengguna.email == settings.SEED_COORDINATOR_EMAIL.strip().lower()
                )
            )
        ).scalar_one()
        pic_anggota = (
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

        other_anggota = Pengguna(
            nama="Anggota Lain Non-PIC",
            email="anggota.nonpic.w42@dpm.ums.ac.id",
            kata_sandi=hash_password("NonPic!2026"),
            peran=PeranPengguna.ANGGOTA,
            nomor_induk="ANG-W42-99",
            status_aktif=True,
        )
        super_admin = Pengguna(
            nama="Super Admin Privacy Uji",
            email="superadmin.priv.w42@dpm.ums.ac.id",
            kata_sandi=hash_password("SuperPriv!2026"),
            peran=PeranPengguna.SUPER_ADMIN,
            nomor_induk="SA-W42-99",
            status_aktif=True,
        )
        session.add_all([other_anggota, super_admin])
        await session.flush()

        anon_asp = Aspirasi(
            kode_pelacakan="ASP-PRIV-0001",
            judul="Laporan anonim dengan kontak tindak lanjut sukarela",
            isi="Pelapor anonim menyertakan email dan WhatsApp sukarela untuk konfirmasi tindak lanjut.",
            mode_identitas=ModeIdentitas.ANONIM,
            pelapor_id=student.id,
            penanggung_jawab_id=pic_anggota.id,
            email_pelapor="l200230118@student.ums.ac.id",
            whatsapp_pelapor="081234567888",
            kategori_id=None,
        )
        session.add(anon_asp)
        await session.flush()

        ctx_koor = await RbacService.resolve_context(session, koordinator)
        ctx_pic = await RbacService.resolve_context(session, pic_anggota)
        ctx_non_pic = await RbacService.resolve_context(session, other_anggota)
        ctx_mhs = await RbacService.resolve_context(session, student)
        ctx_sa = await RbacService.resolve_context(session, super_admin)

        # 1. List projection ALWAYS hides all identity & contact on anonymous rows
        list_proj = AspirationPrivacyPolicy.project_internal_list_reporter(anon_asp)
        assert list_proj.is_anonymous is True
        assert list_proj.label_pelapor == "Anonim"
        assert list_proj.nama_pelapor is None
        assert list_proj.nim_pelapor is None

        # 2. Koordinator -> allowed voluntary contact, identity remains strictly hidden
        koor_contact = AspirationPrivacyPolicy.resolve_reporter_contact_for_actor(anon_asp, ctx_koor)
        assert koor_contact.is_anonymous is True
        assert koor_contact.nama_pelapor is None
        assert koor_contact.nim_pelapor is None
        assert koor_contact.email_pelapor == "l200230118@student.ums.ac.id"
        assert koor_contact.whatsapp_pelapor == "081234567888"

        # 3. Assigned PIC anggota -> allowed voluntary contact, identity remains strictly hidden
        pic_contact = AspirationPrivacyPolicy.resolve_reporter_contact_for_actor(anon_asp, ctx_pic)
        assert pic_contact.is_anonymous is True
        assert pic_contact.nama_pelapor is None
        assert pic_contact.nim_pelapor is None
        assert pic_contact.email_pelapor == "l200230118@student.ums.ac.id"
        assert pic_contact.whatsapp_pelapor == "081234567888"

        # 4. Non-PIC anggota -> DENIED 403 FORBIDDEN_CASE_OWNER
        with pytest.raises(ForbiddenException) as exc_non_pic:
            AspirationPrivacyPolicy.resolve_reporter_contact_for_actor(anon_asp, ctx_non_pic)
        assert exc_non_pic.value.code == "FORBIDDEN_CASE_OWNER"

        # 5. Mahasiswa & super_admin -> DENIED 403 FORBIDDEN_PERMISSION (separation of duties)
        for denied_ctx in (ctx_mhs, ctx_sa):
            with pytest.raises(ForbiddenException) as exc_denied:
                AspirationPrivacyPolicy.resolve_reporter_contact_for_actor(anon_asp, denied_ctx)
            assert exc_denied.value.code == "FORBIDDEN_PERMISSION"

        await session.rollback()

    isolated_test_db.run_sync(_verify_privacy_matrix)


# ===========================================================================
# Scenario 13: CAPTCHA (Turnstile) & Rate Limiter Including Service Unavailable
# ===========================================================================


def test_wave42_captcha_turnstile_and_rate_limit_including_unavailable(
    isolated_test_db: TestDatabaseContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scenario 13: Real Turnstile verifier (400/422/503), submit 429, and Redis unavailable 503."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)

    # 1. Test Settings canonical + backward-compatible Turnstile alias (`TURNSTILE_SECRET_KEY` -> `CAPTCHA_SECRET_KEY`)
    from app.core.config import Settings

    alias_settings = Settings(_env_file=None, TURNSTILE_SECRET_KEY="alias-turnstile-secret-val")
    assert alias_settings.CAPTCHA_SECRET_KEY == "alias-turnstile-secret-val"
    canonical_settings = Settings(
        _env_file=None,
        CAPTCHA_SECRET_KEY="canonical-captcha-secret-val",
        TURNSTILE_SECRET_KEY="alias-turnstile-secret-val",
    )
    assert canonical_settings.CAPTCHA_SECRET_KEY == "canonical-captcha-secret-val"

    # 2. Test real TurnstileCaptchaVerifier with httpx.MockTransport
    def _mock_handler(req: httpx.Request) -> httpx.Response:
        body_text = req.content.decode("utf-8")
        if "TOKEN_GOOD" in body_text:
            return httpx.Response(200, json={"success": True})
        if "TOKEN_EXPIRED" in body_text:
            return httpx.Response(200, json={"success": False, "error-codes": ["timeout-or-duplicate"]})
        if "TOKEN_UPSTREAM_502" in body_text:
            return httpx.Response(502, text="Bad Gateway")
        if "TOKEN_TIMEOUT" in body_text:
            raise httpx.ReadTimeout("Turnstile timeout")
        return httpx.Response(200, json={"success": False, "error-codes": ["invalid-input-response"]})

    mock_verifier = TurnstileCaptchaVerifier(
        secret_key="test-turnstile-secret-never-log",
        transport=httpx.MockTransport(_mock_handler),
    )
    app = _build_test_app(isolated_test_db, captcha_verifier=mock_verifier)

    try:
        base_payload = {
            "judul": "Pengujian CAPTCHA Turnstile dan pembatasan laju permintaan",
            "isi": "Memverifikasi bahwa CAPTCHA dan rate limiter bekerja fail-closed saat gangguan layanan.",
            "is_anonymous": True,
        }
        with TestClient(app) as client:
            # Missing token -> 400 CAPTCHA_REQUIRED
            r_req = client.post("/api/v1/public/aspirations", json={**base_payload})
            assert r_req.status_code == 400
            assert r_req.json()["code"] == "CAPTCHA_REQUIRED"

            # Rejected token -> 422 CAPTCHA_INVALID
            r_inv = client.post(
                "/api/v1/public/aspirations",
                json={**base_payload, "captcha_token": "TOKEN_REJECTED"},
            )
            assert r_inv.status_code == 422
            assert r_inv.json()["code"] == "CAPTCHA_INVALID"

            # Expired/duplicate token -> 422 CAPTCHA_INVALID
            r_exp = client.post(
                "/api/v1/public/aspirations",
                json={**base_payload, "captcha_token": "TOKEN_EXPIRED"},
            )
            assert r_exp.status_code == 422
            assert r_exp.json()["code"] == "CAPTCHA_INVALID"
            assert "kedaluwarsa" in r_exp.json()["error"].lower()

            # Upstream 502 -> fail-closed 503 CAPTCHA_UNAVAILABLE
            r_502 = client.post(
                "/api/v1/public/aspirations",
                json={**base_payload, "captcha_token": "TOKEN_UPSTREAM_502"},
            )
            assert r_502.status_code == 503
            assert r_502.json()["code"] == "CAPTCHA_UNAVAILABLE"

            # Upstream timeout -> fail-closed 503 CAPTCHA_UNAVAILABLE
            r_to = client.post(
                "/api/v1/public/aspirations",
                json={**base_payload, "captcha_token": "TOKEN_TIMEOUT"},
            )
            assert r_to.status_code == 503
            assert r_to.json()["code"] == "CAPTCHA_UNAVAILABLE"

            # Valid token -> 201 Created; hitting submit quota (5/15minute) -> 6th returns 429
            _reset_limiter()
            for _ in range(5):
                r_ok = client.post(
                    "/api/v1/public/aspirations",
                    json={**base_payload, "captcha_token": "TOKEN_GOOD"},
                )
                assert r_ok.status_code == 201, r_ok.text

            r_429 = client.post(
                "/api/v1/public/aspirations",
                json={**base_payload, "captcha_token": "TOKEN_GOOD"},
            )
            assert r_429.status_code == 429
            assert r_429.json()["code"] == "RATE_LIMIT_EXCEEDED"
            assert "Retry-After" in r_429.headers

            # Redis rate limiter unavailable -> fail-closed 503 SERVICE_UNAVAILABLE
            broken_store = RedisRateLimitStore(
                redis_url="redis://127.0.0.1:16399/0",
                key_prefix="dpm_ums:pytest_broken:",
                timeout_seconds=0.3,
            )
            default_rate_limiter.configure_store(broken_store)
            try:
                r_rl_down = client.post(
                    "/api/v1/public/aspirations",
                    json={**base_payload, "captcha_token": "TOKEN_GOOD"},
                )
                assert r_rl_down.status_code == 503
                assert r_rl_down.json()["code"] == "SERVICE_UNAVAILABLE"
            finally:
                asyncio.run(broken_store.aclose())
                default_rate_limiter.configure_store(build_rate_limit_store())

        # Unconfigured secret key on TurnstileCaptchaVerifier -> fail-closed 503 CAPTCHA_UNAVAILABLE
        unconfigured = TurnstileCaptchaVerifier(secret_key="")
        with pytest.raises(ServiceUnavailableException) as exc_unconf:
            asyncio.run(unconfigured.verify("ANY_TOKEN"))
        assert exc_unconf.value.code == "CAPTCHA_UNAVAILABLE"
    finally:
        monkeypatch.undo()
        default_rate_limiter.configure_store(build_rate_limit_store())
        _cleanup_aspirations_and_masters(isolated_test_db)


# ===========================================================================
# Scenario 14: Zero Sensitive Data Leakage in Structured JSON Application Logs
# ===========================================================================


def test_wave42_logs_never_expose_sensitive_aspiration_data(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Scenario 14: Submit + track logs must contain zero PII, content, access codes, CAPTCHA, or raw IP."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)
    log_stream = io.StringIO()

    secret_captcha = "CF-TURNSTILE-TOP-SECRET-TOKEN-999"
    sensitive_isi = "ISI_SENSITIF_RAHASIA_MAHASISWA_TIDAK_BOLEH_MASUK_LOG_987654"
    sensitive_email = "l200230888@student.ums.ac.id"
    sensitive_wa = "081299988877"
    sensitive_name = "Aulia Rahmasari Rahasia"
    sensitive_nim = "L200230888"

    try:
        with TestClient(app) as client:
            setup_logging(log_level="INFO", stream=log_stream)
            res = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Uji audit keamanan log pengajuan aspirasi",
                    "isi": sensitive_isi,
                    "is_anonymous": False,
                    "nama_pelapor": sensitive_name,
                    "nim_pelapor": sensitive_nim,
                    "email_pelapor": sensitive_email,
                    "whatsapp_pelapor": sensitive_wa,
                    "captcha_token": secret_captcha,
                },
            )
            assert res.status_code == 201, res.text
            ticket = res.json()["kode_pelacakan"]
            raw_code = res.json()["kode_akses"]

            # Valid + invalid tracking requests
            assert (
                client.post(
                    "/api/v1/public/aspirations/track",
                    json={"kode_pelacakan": ticket, "kode_akses": raw_code},
                ).status_code
                == 200
            )
            assert (
                client.post(
                    "/api/v1/public/aspirations/track",
                    json={"kode_pelacakan": ticket, "kode_akses": "WRONG-SECRET-ATTEMPT-777"},
                ).status_code
                == 401
            )

        captured_logs = log_stream.getvalue()
        assert captured_logs.strip() != ""
        for forbidden in (
            secret_captcha,
            sensitive_isi,
            sensitive_email,
            sensitive_wa,
            sensitive_name,
            sensitive_nim,
            raw_code,
            "WRONG-SECRET-ATTEMPT-777",
            hash_access_code(raw_code),
            '"client_ip": "testclient"',
        ):
            assert forbidden not in captured_logs, f"Sensitive value leaked into logs: {forbidden!r}"
    finally:
        setup_logging()
        _cleanup_aspirations_and_masters(isolated_test_db)


# ===========================================================================
# Scenario 15: Post-Selesai Satisfaction Survey Submission (Owner Session & 2FA)
# ===========================================================================


def test_wave42_public_survey_submission_session_and_2fa_lifecycle(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Scenario 15: Verify owner-session & 2FA access-code survey guards, 30d window, and 1x uniqueness."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            # 1. Submit non-login anonymous aspiration -> receives ticket & kode_akses
            r_anon = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Lampu koridor gedung uji belum menyala pada malam hari",
                    "isi": "Beberapa titik lampu koridor mati sejak pekan lalu sehingga gelap saat mahasiswa pulang.",
                    "is_anonymous": True,
                    "captcha_token": "valid-token",
                },
            )
            assert r_anon.status_code == 201, r_anon.text
            ticket_2fa = r_anon.json()["kode_pelacakan"]
            code_2fa = r_anon.json()["kode_akses"]

            # Submit expired-to-be non-login aspiration
            r_exp = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Uji kedaluwarsa kode akses survei lebih dari 30 hari",
                    "isi": "Pengaduan simulasi untuk memverifikasi blokir survei saat kode akses sudah lewat masa aktif.",
                    "is_anonymous": True,
                    "captcha_token": "valid-token",
                },
            )
            assert r_exp.status_code == 201, r_exp.text
            ticket_exp = r_exp.json()["kode_pelacakan"]
            code_exp = r_exp.json()["kode_akses"]

            # Login student and submit Model 1b (anonymous WITH login)
            student_csrf = _login_client(
                client,
                settings.SEED_STUDENT_EMAIL,
                settings.SEED_STUDENT_PASSWORD,
            )
            r_login_asp = client.post(
                "/api/v1/public/aspirations",
                headers=_csrf_headers(student_csrf),
                json={
                    "judul": "Aspirasi anonim dengan sesi login untuk uji survei akun",
                    "isi": "Mahasiswa mengirim laporan anonim dalam keadaan login dan mengisi survei via riwayat akun.",
                    "is_anonymous": True,
                    "captcha_token": "valid-token",
                },
            )
            assert r_login_asp.status_code == 201, r_login_asp.text
            login_asp_id = r_login_asp.json()["id"]
            login_ticket = r_login_asp.json()["kode_pelacakan"]

            # Before Selesai -> 409 SURVEY_NOT_ELIGIBLE (owner session & 2FA)
            r_not_done_session = client.post(
                f"/api/v1/public/aspirations/{login_ticket}/survey",
                headers=_csrf_headers(student_csrf),
                json={"skor_bintang": 5, "ulasan": "Belum selesai"},
            )
            assert r_not_done_session.status_code == 409
            assert r_not_done_session.json()["code"] == "SURVEY_NOT_ELIGIBLE"

            # Mark 2FA ticket as Selesai (within 30 days), expired ticket >31 days, login ticket as Selesai
            async def _mark_selesai(session: AsyncSession) -> None:
                now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
                async with session.begin():
                    for t_code, selesai_dt in (
                        (ticket_2fa, now_naive - timedelta(days=2)),
                        (login_ticket, now_naive - timedelta(days=1)),
                        (ticket_exp, now_naive - timedelta(days=settings.ACCESS_CODE_GRACE_DAYS + 2)),
                    ):
                        row = (
                            await session.execute(
                                select(Aspirasi).where(Aspirasi.kode_pelacakan == t_code)
                            )
                        ).scalar_one()
                        row.status_verifikasi = StatusVerifikasi.DITERIMA
                        row.status = StatusAspirasi.SELESAI
                        row.selesai_pada = selesai_dt
                        row.kode_akses_expires_at = (
                            selesai_dt + timedelta(days=settings.ACCESS_CODE_GRACE_DAYS)
                            if row.kode_akses_hash is not None
                            else None
                        )

            isolated_test_db.run_sync(_mark_selesai)

            # Owner session without CSRF header -> 403 CSRF_VALIDATION_FAILED
            r_no_csrf = client.post(
                f"/api/v1/public/aspirations/{login_ticket}/survey",
                json={"skor_bintang": 5},
            )
            assert r_no_csrf.status_code == 403
            assert r_no_csrf.json()["code"] == "CSRF_VALIDATION_FAILED"

            # Logged in non-owner student cannot submit without kode_akses -> 403 FORBIDDEN_ACCESS
            member_csrf = _login_client(
                client,
                settings.SEED_MEMBER_EMAIL,
                settings.SEED_MEMBER_PASSWORD,
            )
            r_wrong_owner = client.post(
                f"/api/v1/public/aspirations/{login_ticket}/survey",
                headers=_csrf_headers(member_csrf),
                json={"skor_bintang": 4},
            )
            assert r_wrong_owner.status_code == 403
            assert r_wrong_owner.json()["code"] == "FORBIDDEN_ACCESS"

            # Logged in user querying nonexistent ticket without kode_akses -> 404 ASPIRATION_NOT_FOUND
            r_missing = client.post(
                "/api/v1/public/aspirations/ASP-TIDAK-ADA-9999/survey",
                headers=_csrf_headers(member_csrf),
                json={"skor_bintang": 4},
            )
            assert r_missing.status_code == 404
            assert r_missing.json()["code"] == "ASPIRATION_NOT_FOUND"

            # Owner session submits survey WITHOUT kode_akses -> 201 Created
            student_csrf = _login_client(
                client,
                settings.SEED_STUDENT_EMAIL,
                settings.SEED_STUDENT_PASSWORD,
            )
            r_owner_ok = client.post(
                f"/api/v1/public/aspirations/{login_ticket}/survey",
                headers=_csrf_headers(student_csrf),
                json={"skor_bintang": 5, "ulasan": "Penanganan sangat responsif dan tuntas."},
            )
            assert r_owner_ok.status_code == 201, r_owner_ok.text
            assert r_owner_ok.json()["survey_submitted"] is True
            assert r_owner_ok.json()["skor_bintang"] == 5

            # Owner detail endpoint now reflects survey_submitted=True & can_submit_survey=False
            r_my = client.get(f"/api/v1/my/aspirations/{login_asp_id}")
            assert r_my.status_code == 200
            assert r_my.json()["survey_submitted"] is True
            assert r_my.json()["can_submit_survey"] is False

            # Duplicate owner survey -> 409 SURVEY_ALREADY_SUBMITTED
            r_owner_dup = client.post(
                f"/api/v1/public/aspirations/{login_ticket}/survey",
                headers=_csrf_headers(student_csrf),
                json={"skor_bintang": 4},
            )
            assert r_owner_dup.status_code == 409
            assert r_owner_dup.json()["code"] == "SURVEY_ALREADY_SUBMITTED"

            # Clear cookies -> unauthenticated guest tests
            client.cookies.clear()

            # Unauthenticated without kode_akses -> 401 SURVEY_AUTH_REQUIRED
            r_unauth = client.post(
                f"/api/v1/public/aspirations/{ticket_2fa}/survey",
                json={"skor_bintang": 5},
            )
            assert r_unauth.status_code == 401
            assert r_unauth.json()["code"] == "SURVEY_AUTH_REQUIRED"

            # Expired >30d 2FA -> 410 ACCESS_CODE_EXPIRED
            r_expired = client.post(
                f"/api/v1/public/aspirations/{ticket_exp}/survey",
                json={"skor_bintang": 3, "kode_akses": code_exp},
            )
            assert r_expired.status_code == 410
            assert r_expired.json()["code"] == "ACCESS_CODE_EXPIRED"

            # Wrong kode_akses -> 401 ACCESS_CODE_INVALID (plus per-ticket brute force 429)
            r_bad_code = client.post(
                f"/api/v1/public/aspirations/{ticket_2fa}/survey",
                json={"skor_bintang": 5, "kode_akses": "SALAH-KODE-999"},
            )
            assert r_bad_code.status_code == 401
            assert r_bad_code.json()["code"] == "ACCESS_CODE_INVALID"

            # Valid 2FA submission -> 201 Created
            r_2fa_ok = client.post(
                f"/api/v1/public/aspirations/{ticket_2fa}/survey",
                json={"skor_bintang": 4, "ulasan": "Lampu sudah menyala kembali.", "kode_akses": code_2fa},
            )
            assert r_2fa_ok.status_code == 201, r_2fa_ok.text
            assert r_2fa_ok.json()["kode_pelacakan"] == ticket_2fa
            assert r_2fa_ok.json()["skor_bintang"] == 4

            # Subsequent track confirms survey_submitted=True & can_submit_survey=False
            r_track = client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": ticket_2fa, "kode_akses": code_2fa},
            )
            assert r_track.status_code == 200
            assert r_track.json()["survey_submitted"] is True
            assert r_track.json()["can_submit_survey"] is False

            # Duplicate 2FA submission -> 409 SURVEY_ALREADY_SUBMITTED
            r_2fa_dup = client.post(
                f"/api/v1/public/aspirations/{ticket_2fa}/survey",
                json={"skor_bintang": 5, "kode_akses": code_2fa},
            )
            assert r_2fa_dup.status_code == 409
            assert r_2fa_dup.json()["code"] == "SURVEY_ALREADY_SUBMITTED"
    finally:
        _cleanup_aspirations_and_masters(isolated_test_db)


# ===========================================================================
# Scenario 16: Public Transparency Aggregate Statistics (UTC Period & Zero PII)
# ===========================================================================


def test_wave42_public_statistics_aggregates_period_utc_and_zero_pii(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Scenario 16: Verify /api/v1/public/aspirations/statistics period validation, aggregates, and PII safety."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    secret_custom_loc = "Ruang Lab Khusus Pelapor Rahasia Lt 4"
    secret_reporter_name = "Mahasiswa Statistik Rahasia"
    secret_reporter_email = "l200240777@student.ums.ac.id"
    secret_reporter_wa = "081377776666"
    secret_title = "Judul Aspirasi Rahasia Untuk Uji Agregat Statistik Publik"

    try:
        with TestClient(app) as client:
            # 1. Empty state returns clean zeroes and "Belum Tersedia" survey status
            r_empty = client.get("/api/v1/public/aspirations/statistics")
            assert r_empty.status_code == 200, r_empty.text
            empty_body = r_empty.json()
            assert empty_body["period"] == "all"
            assert empty_body["summary"]["total_aspirasi"] == 0
            assert empty_body["summary"]["survei_total_responden"] == 0
            assert empty_body["summary"]["survei_rata_rata_bintang"] is None
            assert empty_body["summary"]["survei_status"] == "Belum Tersedia"
            assert empty_body["summary"]["rata_rata_penyelesaian_hari"] is None
            assert len(empty_body["monthly_trends"]) == 6

            # 2. Seed diverse non-PII and PII aspirations + 1 registered location + 1 completed survey
            async def _seed_stats_rows(session: AsyncSession) -> tuple[str, str]:
                now_utc = datetime.now(timezone.utc)
                ym_now = f"{now_utc.year:04d}-{now_utc.month:02d}"
                year_now = f"{now_utc.year:04d}"
                created_naive = now_utc.replace(tzinfo=None) - timedelta(days=4)
                selesai_naive = now_utc.replace(tzinfo=None)

                async with session.begin():
                    lok = LokasiKejadian(nama_gedung="Gedung Statistik (Uji)", lantai="Lantai 1")
                    session.add(lok)
                    await session.flush()

                    # A: Selesai + registered location + survey 5
                    a1 = Aspirasi(
                        kode_pelacakan="ASP-STAT-0001",
                        kode_akses_hash=hash_access_code("STAT-CODE-0001"),
                        mode_identitas=ModeIdentitas.ANONIM,
                        lokasi_id=lok.id,
                        judul=secret_title,
                        isi="Uraian fasilitas terdaftar yang sudah diselesaikan dengan baik.",
                        status_verifikasi=StatusVerifikasi.DITERIMA,
                        status=StatusAspirasi.SELESAI,
                        selesai_pada=selesai_naive,
                        created_at=created_naive,
                        updated_at=selesai_naive,
                    )
                    # B: Dalam Penanganan + raw lokasi_lainnya + full PII (MUST NOT leak!)
                    a2 = Aspirasi(
                        kode_pelacakan="ASP-STAT-0002",
                        kode_akses_hash=hash_access_code("STAT-CODE-0002"),
                        mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                        nama_pelapor=secret_reporter_name,
                        nim_pelapor="L200240777",
                        email_pelapor=secret_reporter_email,
                        whatsapp_pelapor=secret_reporter_wa,
                        lokasi_lainnya=secret_custom_loc,
                        judul="Keluhan proses administrasi akademik fakultas",
                        isi="Mohon percepatan layanan surat keterangan aktif mahasiswa semester ini.",
                        status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                        status=StatusAspirasi.DITINDAKLANJUTI,
                        created_at=selesai_naive,
                        updated_at=selesai_naive,
                    )
                    # C: Menunggu Verifikasi + no location
                    a3 = Aspirasi(
                        kode_pelacakan="ASP-STAT-0003",
                        kode_akses_hash=hash_access_code("STAT-CODE-0003"),
                        mode_identitas=ModeIdentitas.ANONIM,
                        judul="Usulan penambahan jam buka perpustakaan saat pekan ujian",
                        isi="Mohon dipertimbangkan perpanjangan layanan baca malam di perpustakaan.",
                        status_verifikasi=StatusVerifikasi.MENUNGGU_VERIFIKASI,
                        status=StatusAspirasi.DITERIMA,
                        created_at=selesai_naive,
                        updated_at=selesai_naive,
                    )
                    # D: Ditolak
                    a4 = Aspirasi(
                        kode_pelacakan="ASP-STAT-0004",
                        kode_akses_hash=hash_access_code("STAT-CODE-0004"),
                        mode_identitas=ModeIdentitas.ANONIM,
                        judul="Aspirasi tidak memenuhi kelengkapan informasi verifikasi",
                        isi="Laporan pengujian status ditolak pada agregat statistik publik.",
                        status_verifikasi=StatusVerifikasi.DITOLAK,
                        status=StatusAspirasi.DITOLAK,
                        created_at=selesai_naive,
                        updated_at=selesai_naive,
                    )
                    session.add_all([a1, a2, a3, a4])
                    await session.flush()

                    session.add(
                        SurveiKepuasan(
                            aspirasi_id=a1.id,
                            skor_bintang=5,
                            ulasan="Ulasan survei tidak boleh muncul di statistik publik.",
                        )
                    )
                return year_now, ym_now

            year_now, ym_now = isolated_test_db.run_sync(_seed_stats_rows)

            r_stats = client.get("/api/v1/public/aspirations/statistics")
            assert r_stats.status_code == 200, r_stats.text
            stats = r_stats.json()
            assert stats["period"] == "all"
            assert stats["summary"]["total_aspirasi"] == 4
            assert stats["summary"]["selesai"] == 1
            assert stats["summary"]["sedang_diproses"] == 1
            assert stats["summary"]["menunggu_verifikasi"] == 1
            assert stats["summary"]["ditolak"] == 1
            assert stats["summary"]["tingkat_penyelesaian_persen"] == 25.0
            assert stats["summary"]["rata_rata_penyelesaian_hari"] is not None
            assert stats["summary"]["rata_rata_penyelesaian_hari"] >= 3.5
            assert stats["summary"]["survei_total_responden"] == 1
            assert stats["summary"]["survei_rata_rata_bintang"] == 5.0
            assert stats["summary"]["survei_status"] == "Tersedia"

            loc_labels = {item["lokasi_label"]: item["total"] for item in stats["by_location"]}
            assert loc_labels == {
                "Gedung Statistik (Uji)": 1,
                "Lokasi Lainnya": 1,
                "Tidak Mencantumkan Lokasi": 2,
            }

            dumped = json.dumps(stats)
            for forbidden in (
                secret_custom_loc,
                secret_reporter_name,
                secret_reporter_email,
                secret_reporter_wa,
                secret_title,
                "L200240777",
                "Ulasan survei tidak boleh muncul",
                "ASP-STAT-",
            ):
                assert forbidden not in dumped

            # 3. Period YYYY and YYYY-MM filtering in UTC
            r_year = client.get("/api/v1/public/aspirations/statistics", params={"period": year_now})
            assert r_year.status_code == 200
            assert r_year.json()["period"] == year_now
            assert r_year.json()["summary"]["total_aspirasi"] == 4
            assert len(r_year.json()["monthly_trends"]) == 12

            r_ym = client.get("/api/v1/public/aspirations/statistics", params={"period": ym_now})
            assert r_ym.status_code == 200
            assert r_ym.json()["period"] == ym_now
            assert len(r_ym.json()["monthly_trends"]) == 1

            r_past_year = client.get("/api/v1/public/aspirations/statistics", params={"period": "2021"})
            assert r_past_year.status_code == 200
            assert r_past_year.json()["summary"]["total_aspirasi"] == 0

            # 4. Strict period validation -> 400 INVALID_PERIOD
            for bad_period in ("", "invalid", "2026-13", "2026-1", "1999", "2026/05"):
                r_bad = client.get(
                    "/api/v1/public/aspirations/statistics",
                    params={"period": bad_period},
                )
                assert r_bad.status_code == 400, f"Expected 400 for period={bad_period!r}"
                assert r_bad.json()["code"] == "INVALID_PERIOD"
    finally:
        _cleanup_aspirations_and_masters(isolated_test_db)


def test_wave42_model2_optional_identity_and_partial_validation(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """GAP-01: Model 2 (Non-Anonim Tanpa Login) treats all identity & contact fields as optional."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            # 1. Submit non-anonymous without login and WITHOUT any identity/contact fields -> 201
            res_empty = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Keluhan jadwal praktikum laboratorium komputer malam",
                    "isi": "Jadwal praktikum malam sering bentrok dengan kelas pengganti mahasiswa semester lima.",
                    "is_anonymous": False,
                    "captcha_token": "ok-token",
                },
            )
            assert res_empty.status_code == 201, res_empty.text
            body_empty = res_empty.json()
            assert body_empty["is_anonymous"] is False
            assert body_empty["kode_akses"] is not None

            # 2. Submit Model 2 with partial identity (only nama + email without NIM) -> 201
            res_partial = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Usulan penambahan jam layanan perpustakaan saat UTS",
                    "isi": "Mahasiswa membutuhkan perpanjangan jam baca perpustakaan hingga pukul sembilan malam saat UTS.",
                    "is_anonymous": False,
                    "nama_pelapor": "Sari Dewi",
                    "email_pelapor": "l200230321@student.ums.ac.id",
                    "captcha_token": "ok-token",
                },
            )
            assert res_partial.status_code == 201, res_partial.text

            # 3. Short nama_pelapor (< 2 chars) if provided -> 422
            res_short_name = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Pengujian panjang nama pelapor non anonim opsional",
                    "isi": "Menguji bahwa nama satu karakter tetap ditolak apabila diisi pada model dua.",
                    "is_anonymous": False,
                    "nama_pelapor": "X",
                    "captcha_token": "ok-token",
                },
            )
            assert res_short_name.status_code == 422

            # 4. Dashboard intake list projects missing nama_pelapor safely as "Mahasiswa UMS"
            _login_client(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            r_dash = client.get(
                "/api/v1/dashboard/aspirations",
                params={"search": body_empty["kode_pelacakan"]},
            )
            assert r_dash.status_code == 200, r_dash.text
            dash_items = r_dash.json()["data"]
            assert len(dash_items) == 1
            assert dash_items[0]["pelapor"]["label_pelapor"] == "Mahasiswa UMS"
            assert dash_items[0]["pelapor"]["nama_pelapor"] is None

        async def _check_db(session: AsyncSession) -> None:
            row = (
                await session.execute(
                    select(Aspirasi).where(Aspirasi.kode_pelacakan == body_empty["kode_pelacakan"])
                )
            ).scalar_one()
            assert row.mode_identitas == ModeIdentitas.TERIDENTIFIKASI
            assert row.pelapor_id is None
            assert row.nama_pelapor is None
            assert row.nim_pelapor is None
            assert row.email_pelapor is None
            assert row.whatsapp_pelapor is None

        isolated_test_db.run_sync(_check_db)
    finally:
        _cleanup_aspirations_and_masters(isolated_test_db)


def test_wave42_public_feed_filters_and_strict_unit_tujuan_exclusion(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """GAP-03: Public feed/tracking exclude `unit_tujuan` key; feed supports safe filters without PII leak."""
    _reset_limiter()
    _cleanup_aspirations_and_masters(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    async def _seed_feed_rows(session: AsyncSession) -> tuple[int, int, str, str]:
        async with session.begin():
            cats = (
                await session.execute(select(Kategori).where(Kategori.deleted_at.is_(None)).order_by(Kategori.id.asc()))
            ).scalars().all()
            cat1_id = int(cats[0].id)
            cat2_id = int(cats[1].id)
            raw_code = "PUBFEED-SECRET-CODE-99"
            code_hash = hash_access_code(raw_code)

            row1 = Aspirasi(
                kode_pelacakan="ASP-UMS-2026-PUBF0001",
                judul="Perbaikan Atap Koridor Fakultas Teknik",
                isi="ISI_INTERNAL_RAHASIA_SATU atap bocor di gedung utama saat hujan deras turun.",
                mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                nama_pelapor="Budi Rahasia",
                nim_pelapor="L200239901",
                email_pelapor="l200239901@student.ums.ac.id",
                kategori_id=cat1_id,
                unit_tujuan="Direktorat Keuangan",
                status_verifikasi=StatusVerifikasi.DITERIMA,
                status=StatusAspirasi.SELESAI,
                is_publik=True,
                kode_akses_hash=code_hash,
                created_at=datetime(2026, 4, 10, 8, 0, 0),
                selesai_pada=datetime.now(timezone.utc).replace(tzinfo=None),
            )
            row2 = Aspirasi(
                kode_pelacakan="ASP-UMS-2025-PUBF0002",
                judul="Kuota Sistem KRS Online Lambat",
                isi="Server KRS sering lambat ketika masa pengisian kartu rencana studi dibuka.",
                mode_identitas=ModeIdentitas.ANONIM,
                kategori_id=cat2_id,
                unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                status_verifikasi=StatusVerifikasi.DITERUSKAN_KASUS,
                status=StatusAspirasi.DITINDAKLANJUTI,
                is_publik=True,
                created_at=datetime(2025, 9, 15, 8, 0, 0),
            )
            row3_hidden = Aspirasi(
                kode_pelacakan="ASP-UMS-2026-PRIV0003",
                judul="Aspirasi Privat Tidak Dipublikasikan",
                isi="Tidak boleh tampil di feed publik walaupun dicari lewat search parameter.",
                mode_identitas=ModeIdentitas.ANONIM,
                kategori_id=cat1_id,
                unit_tujuan="Direktorat Keuangan",
                status_verifikasi=StatusVerifikasi.DITERIMA,
                status=StatusAspirasi.SELESAI,
                is_publik=False,
                created_at=datetime(2026, 5, 1, 8, 0, 0),
            )
            session.add_all([row1, row2, row3_hidden])
            await session.flush()
            return cat1_id, cat2_id, raw_code, str(row1.id)

    cat1_id, cat2_id, raw_code, row1_id = isolated_test_db.run_sync(_seed_feed_rows)

    try:
        with TestClient(app) as client:
            # 1. Public feed strictly excludes `unit_tujuan` key & any unit value
            r_all = client.get("/api/v1/public/aspirations")
            assert r_all.status_code == 200, r_all.text
            all_json = r_all.json()
            assert all_json["meta"]["total_items"] == 2
            for item in all_json["data"]:
                assert "unit_tujuan" not in item
            dumped_feed = json.dumps(all_json)
            assert "unit_tujuan" not in dumped_feed
            assert "Direktorat Keuangan" not in dumped_feed
            assert "Direktorat Sistem dan Teknologi Informasi" not in dumped_feed
            assert "Budi Rahasia" not in dumped_feed
            assert "L200239901" not in dumped_feed
            assert "ASP-UMS-2026-PRIV0003" not in dumped_feed

            # 2. Tracking response strictly excludes `unit_tujuan` key
            r_track = client.post(
                "/api/v1/public/aspirations/track",
                json={
                    "kode_pelacakan": "ASP-UMS-2026-PUBF0001",
                    "kode_akses": raw_code,
                },
            )
            assert r_track.status_code == 200, r_track.text
            track_json = r_track.json()
            assert "unit_tujuan" not in track_json["item"]
            assert "unit_tujuan" not in json.dumps(track_json)
            assert "Direktorat Keuangan" not in json.dumps(track_json)
            assert len(track_json["item"]["status_publik"]) > 0

            # 3. Search filters by title/ticket ONLY (never private row, never reporter PII, never isi, never unit_tujuan)
            r_search_title = client.get(
                "/api/v1/public/aspirations",
                params={"search": "Atap Koridor"},
            )
            assert r_search_title.status_code == 200
            assert r_search_title.json()["meta"]["total_items"] == 1
            assert r_search_title.json()["data"][0]["kode_pelacakan"] == "ASP-UMS-2026-PUBF0001"

            for sensitive_q in (
                "Budi Rahasia",
                "L200239901",
                "Direktorat Keuangan",
                "ISI_INTERNAL_RAHASIA_SATU",
                "ASP-UMS-2026-PRIV0003",
            ):
                r_oracle = client.get("/api/v1/public/aspirations", params={"search": sensitive_q})
                assert r_oracle.status_code == 200
                assert r_oracle.json()["meta"]["total_items"] == 0

            # 4. Filter by status, category_id, year, and reject invalid status
            r_status = client.get("/api/v1/public/aspirations", params={"status": "Selesai"})
            assert r_status.status_code == 200
            assert [it["kode_pelacakan"] for it in r_status.json()["data"]] == ["ASP-UMS-2026-PUBF0001"]

            r_cat = client.get("/api/v1/public/aspirations", params={"category_id": cat2_id})
            assert r_cat.status_code == 200
            assert [it["kode_pelacakan"] for it in r_cat.json()["data"]] == ["ASP-UMS-2025-PUBF0002"]

            r_year = client.get("/api/v1/public/aspirations", params={"year": 2025})
            assert r_year.status_code == 200
            assert [it["kode_pelacakan"] for it in r_year.json()["data"]] == ["ASP-UMS-2025-PUBF0002"]

            r_bad_status = client.get("/api/v1/public/aspirations", params={"status": "InvalidStatus"})
            assert r_bad_status.status_code == 422

            # 5. Internal dashboard endpoint STILL accesses unit_tujuan with proper permission
            _login_client(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            r_internal = client.get(f"/api/v1/dashboard/aspirations/{row1_id}")
            assert r_internal.status_code == 200, r_internal.text
            assert r_internal.json()["item"]["unit_tujuan"] == "Direktorat Keuangan"
    finally:
        _cleanup_aspirations_and_masters(isolated_test_db)
