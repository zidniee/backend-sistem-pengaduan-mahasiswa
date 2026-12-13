"""End-to-End cross-module integration verification: Classification -> Aspirations -> Workflow.

Verifies the complete lifecycle over real FastAPI HTTP routes and an isolated MySQL test DB:
1. Public aspiration submission (anonymous & identified, multipart upload) + Linear SVM inference.
2. Human-in-the-Loop classification review & correction (without mutating initial ML snapshot).
3. Commission I intake verification (`request_info` -> `reopen_verification` -> `accept` / `reject`).
4. Case promotion + concurrent promotion race-safety (`SELECT ... FOR UPDATE`).
5. PIC assignment & reassignment + immediate BOLA revocation for prior PIC.
6. Case follow-up transitions, escalation, closing (`Selesai + 30d`), & re-open.
7. Public 2FA tracking, `is_publik` feed isolation, expired code (`410`), & permanent `/my/aspirations`.
8. Private attachment downloads with BOLA, path-traversal defense, & non-webroot isolation.
9. DB referential integrity & KPI query readiness + ML graceful degradation + `sklearn` artifact compatibility audit.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import AsyncIterator, Optional
import warnings

from fastapi.testclient import TestClient
import httpx
import joblib
import pandas as pd
import pytest
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.multioutput import MultiOutputClassifier
from sklearn.svm import LinearSVC
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.captcha import get_captcha_verifier
from app.core.config import ROOT_DIR, settings
from app.core.rate_limiter import default_rate_limiter, parse_rate_limit
from app.core.security import hash_password, verify_access_code
from app.main import create_app
from app.models import (
    Aspirasi,
    Fakultas,
    Kategori,
    KetersediaanPengurus,
    Lampiran,
    LokasiKejadian,
    Pengguna,
    PeranPengguna,
    PrediksiML,
    ProfilPengurus,
    ProgramStudi,
    RiwayatPenugasan,
    RiwayatStatus,
    RiwayatValidasiKlasifikasi,
    StatusAspirasi,
    StatusInferensiML,
    StatusValidasiML,
    StatusVerifikasi,
)
from app.models.base import register_mysql_utc_listener
import app.models.dependencies as deps_mod
from app.modules.aspirations.privacy import ensure_utc
from app.modules.classification.ml.constants import (
    CANONICAL_CATEGORY_NAMES,
    CANONICAL_TARGET_UNIT_SET,
    CANONICAL_URGENCY_LABELS,
)
from app.modules.classification.ml.loader import ModelLoadState
from app.modules.classification.ml.pipeline import ModelRegistry, default_model_registry
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_PIPELINE_FILE = (
    ROOT_DIR / "app" / "modules" / "classification" / "artifacts" / "model_result" / "pipeline_aspirasi_ums.joblib"
)
_DATASET_FILE = (
    ROOT_DIR / "app" / "modules" / "classification" / "artifacts" / "dataset" / "dataset_aspirasi_ums_full.csv"
)

_E2E_SUPER_ADMIN_EMAIL = "e2e.superadmin@dpm.ums.ac.id"
_E2E_SUPER_ADMIN_PW = "SuperAdminE2E!2026"
_E2E_MEMBER2_EMAIL = "e2e.anggota2@dpm.ums.ac.id"
_E2E_MEMBER2_PW = "AnggotaTwoE2E!2026"
_E2E_STUDENT2_EMAIL = "e2e.student2@student.ums.ac.id"
_E2E_STUDENT2_PW = "StudentTwoE2E!2026"

_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _PassCaptchaVerifier:
    async def verify(self, token: Optional[str], *, remote_ip: Optional[str] = None) -> None:
        _ = (token, remote_ip)
        return None


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


def _build_app(isolated_test_db: TestDatabaseContext):
    app = isolated_test_db.create_app()
    app.dependency_overrides[get_captcha_verifier] = lambda: _PassCaptchaVerifier()
    return app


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


def _cleanup_e2e_data(isolated_test_db: TestDatabaseContext, *, storage_keys: Optional[list[str]] = None) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(RiwayatValidasiKlasifikasi))
            await session.execute(delete(PrediksiML))
            await session.execute(delete(Lampiran))
            await session.execute(delete(RiwayatPenugasan))
            await session.execute(delete(RiwayatStatus))
            await session.execute(delete(Aspirasi))
            await session.execute(delete(ProgramStudi))
            await session.execute(delete(Fakultas))
            await session.execute(delete(LokasiKejadian))
            await session.execute(
                delete(Pengguna).where(
                    Pengguna.email.in_(
                        [_E2E_SUPER_ADMIN_EMAIL, _E2E_MEMBER2_EMAIL, _E2E_STUDENT2_EMAIL]
                    )
                )
            )

    isolated_test_db.run_sync(_op)
    upload_root = settings.UPLOAD_DIR.resolve()
    for key in storage_keys or []:
        try:
            (upload_root / key).unlink(missing_ok=True)
        except OSError:
            pass


def _seed_e2e_actors_and_masters(isolated_test_db: TestDatabaseContext) -> dict[str, int]:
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
            student1 = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_STUDENT_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()

            sa = Pengguna(
                nama="Super Admin E2E",
                email=_E2E_SUPER_ADMIN_EMAIL,
                kata_sandi=hash_password(_E2E_SUPER_ADMIN_PW),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SAE2E01",
                status_aktif=True,
            )
            anggota2 = Pengguna(
                nama="Anggota Dua E2E",
                email=_E2E_MEMBER2_EMAIL,
                kata_sandi=hash_password(_E2E_MEMBER2_PW),
                peran=PeranPengguna.ANGGOTA,
                nomor_induk="E2EANG2",
                status_aktif=True,
            )
            anggota2.profil_pengurus = ProfilPengurus(
                komisi="Komisi I (Advokasi & Pengawasan)",
                jabatan="Anggota Komisi I — Bidang Jaringan",
                ketersediaan=KetersediaanPengurus.TERSEDIA,
                kapasitas_maksimal=5,
            )
            student2 = Pengguna(
                nama="Mahasiswa Lain E2E",
                email=_E2E_STUDENT2_EMAIL,
                kata_sandi=hash_password(_E2E_STUDENT2_PW),
                peran=PeranPengguna.MAHASISWA,
                nomor_induk="L200239991",
                status_aktif=True,
            )

            fak = Fakultas(kode="FKI-E2E", nama="Fakultas Komunikasi dan Informatika E2E", is_active=True)
            session.add_all([sa, anggota2, student2, fak])
            await session.flush()

            prodi = ProgramStudi(fakultas_id=fak.id, nama="Teknik Informatika E2E", jenjang="S1", is_active=True)
            lokasi = LokasiKejadian(nama_gedung="Gedung J", lantai="Lantai 2", is_active=True)
            session.add_all([prodi, lokasi])
            await session.flush()

            return {
                "koordinator": int(koor.id),
                "anggota1": int(anggota1.id),
                "anggota2": int(anggota2.id),
                "student1": int(student1.id),
                "student2": int(student2.id),
                "super_admin": int(sa.id),
                "fakultas_id": int(fak.id),
                "prodi_id": int(prodi.id),
                "lokasi_id": int(lokasi.id),
            }

    return isolated_test_db.run_sync(_op)


# ===========================================================================
# 1. Complete HTTP-Driven Cross-Module E2E Lifecycle (Scenarios 1..8 + KPI/DB)
# ===========================================================================


@pytest.mark.integration
def test_e2e_full_chain_public_submit_to_close_tracking_attachments_and_kpi(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Exercise every E2E scenario across Aspirations, Classification, and Workflow through HTTP API."""
    _reset_limiter()
    _cleanup_e2e_data(isolated_test_db)
    ids = _seed_e2e_actors_and_masters(isolated_test_db)
    app = _build_app(isolated_test_db)
    created_storage_keys: list[str] = []

    try:
        # Webroot check: OpenAPI must NOT expose static /uploads paths
        openapi_paths = app.openapi()["paths"]
        assert not any(p.startswith("/uploads") for p in openapi_paths)

        # -------------------------------------------------------------------
        # SCENARIO 1: Public Submission (A: Non-login + PNG upload, B: Login Anonymous without optional email/WA)
        # -------------------------------------------------------------------
        with TestClient(app) as pub_client:
            assert default_model_registry.state == ModelLoadState.READY

            # 1A. Non-login identified submission with multipart PNG attachment & NO category input
            r_sub_a = pub_client.post(
                "/api/v1/public/aspirations",
                data={
                    "judul": "Gangguan jaringan Wi-Fi dan portal MyKRS Gedung J",
                    "isi": (
                        "Sejak pagi jaringan Wi-Fi di Gedung J lantai 2 sering terputus dan mahasiswa "
                        "kesulitan membuka portal MyKRS saat pengisian rencana studi."
                    ),
                    "is_anonymous": "false",
                    "nama_pelapor": "Nadia Kusuma",
                    "nim_pelapor": "L200230088",
                    "email_pelapor": "l200230088@student.ums.ac.id",
                    "whatsapp_pelapor": "081234567888",
                    "fakultas_id": str(ids["fakultas_id"]),
                    "program_studi_id": str(ids["prodi_id"]),
                    "lokasi_id": str(ids["lokasi_id"]),
                    "captcha_token": "e2e-ok-1",
                },
                files={"attachment": ("bukti_wifi.png", _MINIMAL_PNG, "image/png")},
            )
            assert r_sub_a.status_code == 201, r_sub_a.text
            body_a = r_sub_a.json()
            asp_a_id = body_a["id"]
            ticket_a = body_a["kode_pelacakan"]
            raw_access_a = body_a["kode_akses"]
            assert body_a["is_anonymous"] is False
            assert body_a["is_publik"] is False
            assert body_a["ml_status"] == "berhasil"
            assert body_a["lampiran_count"] == 1
            assert raw_access_a and len(raw_access_a) >= 16

        # Disposable aspiration for rejection & unpromoted promotion guard test (Scenario 3)
        _reset_limiter()
        with TestClient(app) as pub_client2:
            r_rej_sub = pub_client2.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Laporan kegiatan eksternal di luar kampus UMS",
                    "isi": "Mohon penertiban acara komunitas umum di luar area kampus yang tidak terkait kampus.",
                    "is_anonymous": True,
                    "captcha_token": "e2e-ok-rej",
                },
            )
            assert r_rej_sub.status_code == 201
            asp_rej_id = r_rej_sub.json()["id"]

        # 1B. Logged-in student anonymous submission with NO optional email and NO WhatsApp
        _reset_limiter()
        with TestClient(app) as student1_client:
            csrf_s1 = _login_and_csrf(
                student1_client,
                settings.SEED_STUDENT_EMAIL,
                settings.SEED_STUDENT_PASSWORD,
            )
            r_sub_b = student1_client.post(
                "/api/v1/public/aspirations",
                headers=_csrf_headers(csrf_s1),
                json={
                    "judul": "Pendingin ruangan ruang kuliah H.1.2 mengeluarkan suara bising",
                    "isi": (
                        "AC di ruang kuliah H.1.2 sudah berbunyi keras dan tidak dingin sejak dua hari "
                        "lalu sehingga perkuliahan kurang kondusif."
                    ),
                    "is_anonymous": True,
                    "captcha_token": "e2e-ok-2",
                },
            )
            assert r_sub_b.status_code == 201, r_sub_b.text
            body_b = r_sub_b.json()
            asp_b_id = body_b["id"]
            assert body_b["is_anonymous"] is True
            assert body_b["is_publik"] is False
            assert body_b["kode_akses"] is None  # Logged-in reporters use /my/aspirations
            assert body_b["ml_status"] == "berhasil"

        # Inspect persisted DB state after Scenario 1
        async def _verify_post_submit_db(session: AsyncSession) -> dict[str, int]:
            asp_a = (await session.execute(select(Aspirasi).where(Aspirasi.id == asp_a_id))).scalar_one()
            asp_b = (await session.execute(select(Aspirasi).where(Aspirasi.id == asp_b_id))).scalar_one()
            assert asp_a.kategori_id is None
            assert asp_a.is_publik is False
            assert verify_access_code(raw_access_a, asp_a.kode_akses_hash)
            assert asp_b.pelapor_id == ids["student1"]
            assert asp_b.nama_pelapor is None and asp_b.email_pelapor is None and asp_b.whatsapp_pelapor is None

            preds_a = (
                await session.execute(select(PrediksiML).where(PrediksiML.aspirasi_id == asp_a_id))
            ).scalars().all()
            assert len(preds_a) == 1
            pred_a = preds_a[0]
            assert pred_a.status_inferensi == StatusInferensiML.BERHASIL
            assert pred_a.status_validasi == StatusValidasiML.PENDING
            assert pred_a.prediksi_kategori_id is not None
            assert pred_a.prediksi_urgensi.value in CANONICAL_URGENCY_LABELS
            assert pred_a.prediksi_unit_tujuan in CANONICAL_TARGET_UNIT_SET
            assert 0.0 <= float(pred_a.prob_kategori) <= 1.0
            assert 0.0 <= float(pred_a.prob_urgensi) <= 1.0
            assert 0.0 <= float(pred_a.prob_unit_tujuan) <= 1.0

            atts_a = (
                await session.execute(select(Lampiran).where(Lampiran.aspirasi_id == asp_a_id))
            ).scalars().all()
            assert len(atts_a) == 1
            created_storage_keys.append(atts_a[0].storage_key)
            assert (settings.UPLOAD_DIR.resolve() / atts_a[0].storage_key).is_file()
            return {"att_a_id": int(atts_a[0].id), "pred_a_id": int(pred_a.id)}

        sub_meta = isolated_test_db.run_sync(_verify_post_submit_db)
        att_a_id = sub_meta["att_a_id"]

        # -------------------------------------------------------------------
        # SCENARIO 2 & 3: ML HITL Validation & Intake Verification + RBAC Guards
        # -------------------------------------------------------------------
        for denied_email, denied_pw in (
            (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
            (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
            (_E2E_SUPER_ADMIN_EMAIL, _E2E_SUPER_ADMIN_PW),
        ):
            _reset_limiter()
            with TestClient(app) as denied_client:
                csrf_d = _login_and_csrf(denied_client, denied_email, denied_pw)
                assert denied_client.get(f"/api/v1/dashboard/aspirations/{asp_a_id}/classification").status_code == 403
                assert (
                    denied_client.post(
                        f"/api/v1/dashboard/aspirations/{asp_a_id}/classification/validate",
                        headers=_csrf_headers(csrf_d),
                        json={"keputusan": "approved"},
                    ).status_code
                    == 403
                )
                assert (
                    denied_client.patch(
                        f"/api/v1/dashboard/aspirations/{asp_a_id}",
                        headers=_csrf_headers(csrf_d),
                        json={"action": "accept"},
                    ).status_code
                    == 403
                )

        _reset_limiter()
        with TestClient(app) as koor_client:
            csrf_k = _login_and_csrf(
                koor_client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers_k = _csrf_headers(csrf_k)

            # Detail shows 3 read-only ML predictions
            r_det_intake = koor_client.get(f"/api/v1/dashboard/aspirations/{asp_a_id}")
            assert r_det_intake.status_code == 200
            pred_init = r_det_intake.json()["prediksi_ml_terbaru"]
            assert pred_init is not None
            init_pred_cat_id = pred_init["prediksi_kategori_id"]
            init_pred_urg = pred_init["prediksi_urgensi"]
            init_pred_unit = pred_init["prediksi_unit_tujuan"]

            # Reject disposable aspiration -> requires >=10 char reason & blocks promote
            assert (
                koor_client.patch(
                    f"/api/v1/dashboard/aspirations/{asp_rej_id}",
                    headers=headers_k,
                    json={"action": "reject", "alasan_penolakan": "pendek"},
                ).status_code
                == 422
            )
            r_rej = koor_client.patch(
                f"/api/v1/dashboard/aspirations/{asp_rej_id}",
                headers=headers_k,
                json={
                    "action": "reject",
                    "alasan_penolakan": "Laporan kegiatan di luar kewenangan internal Universitas Muhammadiyah Surakarta.",
                },
            )
            assert r_rej.status_code == 200
            assert r_rej.json()["item"]["status_verifikasi"] == "ditolak"
            assert (
                koor_client.post(
                    f"/api/v1/dashboard/aspirations/{asp_rej_id}/promote",
                    headers=headers_k,
                    json={},
                ).status_code
                == 409
            )

            # HITL validation: Koordinator corrects classification cleanly -> preserves initial ML snapshot
            cats = koor_client.get("/api/v1/meta/categories").json()["categories"]
            target_cat = next(c for c in cats if c["nama"] == "Teknologi Informasi & Jaringan")
            expected_sla_days = int(target_cat["target_sla_hari"])
            final_unit = "Direktorat Sistem dan Teknologi Informasi"

            r_val = koor_client.post(
                f"/api/v1/dashboard/aspirations/{asp_a_id}/classification/validate",
                headers=headers_k,
                json={
                    "keputusan": "corrected",
                    "final_kategori_id": target_cat["id"],
                    "final_urgensi": "Kritis",
                    "final_unit_tujuan": final_unit,
                    "catatan": "Koreksi HITL ke kategori TI & urgensi Kritis karena berdampak pada KRS.",
                },
            )
            assert r_val.status_code == 200, r_val.text
            val_body = r_val.json()
            assert val_body["current_classification"]["kategori_id"] == target_cat["id"]
            assert val_body["current_classification"]["urgensi"] == "Kritis"
            assert val_body["current_classification"]["unit_tujuan"] == final_unit
            # Initial ML snapshot untouched
            assert val_body["prediksi_ml_terbaru"]["prediksi_kategori_id"] == init_pred_cat_id
            assert val_body["prediksi_ml_terbaru"]["prediksi_urgensi"] == init_pred_urg
            assert val_body["prediksi_ml_terbaru"]["prediksi_unit_tujuan"] == init_pred_unit
            assert val_body["prediksi_ml_terbaru"]["status_validasi"] == "corrected"
            assert val_body["validation"]["validator"]["id"] == ids["koordinator"]

            # Detail item exposes actual `unit_tujuan_id` & Dashboard summary reflects real readiness + ML previews
            r_det_after_val = koor_client.get(f"/api/v1/dashboard/aspirations/{asp_a_id}")
            assert r_det_after_val.status_code == 200
            assert r_det_after_val.json()["item"]["unit_tujuan_id"] is not None
            assert r_det_after_val.json()["item"]["unit_tujuan"] == final_unit

            r_dash_sum = koor_client.get("/api/v1/dashboard/summary")
            assert r_dash_sum.status_code == 200, r_dash_sum.text
            dash_sum = r_dash_sum.json()
            assert dash_sum["ml_readiness"]["state"] == "ready"
            assert dash_sum["ml_readiness"]["manifest_present"] is True
            assert dash_sum["ml_readiness"]["checksum_verified"] is True
            assert dash_sum["ml_readiness"]["sklearn_compatible"] is True
            assert dash_sum["ml_readiness"]["bundle_format"] == "unified_pipeline"
            assert dash_sum["ml_readiness"]["preprocessing_mode"] == "experiment_raw"
            assert dash_sum["ml_readiness"]["checked_at"] is not None
            assert len(dash_sum["prediksi_ml_terbaru"]) >= 2
            assert len(dash_sum["validasi_ml_terbaru"]) >= 1
            assert dash_sum["validasi_ml_terbaru"][0]["keputusan"] == "corrected"
            assert len(dash_sum["distribusi_prediksi_ml"]["kategori"]) >= 1

            # Intake cycle: request_info -> reopen_verification -> accept (is_publik=True)
            r_req = koor_client.patch(
                f"/api/v1/dashboard/aspirations/{asp_a_id}",
                headers=headers_k,
                json={"action": "request_info", "catatan": "Mohon konfirmasi SSID Wi-Fi yang bermasalah di Gedung J."},
            )
            assert r_req.status_code == 200
            assert r_req.json()["item"]["status_verifikasi"] == "butuh_info"

            r_reopen_v = koor_client.patch(
                f"/api/v1/dashboard/aspirations/{asp_a_id}",
                headers=headers_k,
                json={"action": "reopen_verification", "catatan": "Konfirmasi SSID eduroam telah diterima dari pelapor."},
            )
            assert r_reopen_v.status_code == 200
            assert r_reopen_v.json()["item"]["status_verifikasi"] == "menunggu_verifikasi"

            r_acc = koor_client.patch(
                f"/api/v1/dashboard/aspirations/{asp_a_id}",
                headers=headers_k,
                json={
                    "action": "accept",
                    "is_publik": True,
                    "catatan": "Verifikasi intake diterima dan disetujui untuk dipantau secara publik.",
                },
            )
            assert r_acc.status_code == 200
            assert r_acc.json()["item"]["status_verifikasi"] == "diterima"
            assert r_acc.json()["item"]["is_publik"] is True
            # Intake kept separate from operational case & preserves all prior history
            assert r_acc.json()["item"]["nomor_kasus"] is None
            assert len(r_acc.json()["riwayat_status"]) == 4

            # -----------------------------------------------------------------
            # SCENARIO 4: Promote Aspiration to Operational Case (using HITL verified fields & SLA formula)
            # -----------------------------------------------------------------
            r_prom = koor_client.post(
                f"/api/v1/dashboard/aspirations/{asp_a_id}/promote",
                headers=headers_k,
                json={"catatan": "Kasus dipromosikan untuk koordinasi segera dengan DSTI."},
            )
            assert r_prom.status_code == 200, r_prom.text
            prom_item = r_prom.json()["item"]
            assert prom_item["nomor_kasus"].startswith("KAS-K1-")
            assert prom_item["status_verifikasi"] == "diteruskan_kasus"
            assert prom_item["status"] == "Ditinjau"
            assert prom_item["kategori_id"] == target_cat["id"]
            assert prom_item["urgensi"] == "Kritis"
            assert prom_item["unit_tujuan"] == final_unit

            # Verify PRD SLA deadline formula: tenggat_sla == dipromosikan_pada + target_sla_hari
            prom_at = datetime.fromisoformat(prom_item["dipromosikan_pada"].replace("Z", "+00:00"))
            sla_at = datetime.fromisoformat(prom_item["tenggat_sla"].replace("Z", "+00:00"))
            assert ensure_utc(sla_at) - ensure_utc(prom_at) == timedelta(days=expected_sla_days)

            # Duplicate promotion -> 409 CASE_ALREADY_PROMOTED
            r_dup_prom = koor_client.post(
                f"/api/v1/dashboard/aspirations/{asp_a_id}/promote",
                headers=headers_k,
                json={},
            )
            assert r_dup_prom.status_code == 409
            assert r_dup_prom.json()["code"] == "CASE_ALREADY_PROMOTED"

            # -----------------------------------------------------------------
            # SCENARIO 5 (Part 1): Assign PIC to anggota1
            # -----------------------------------------------------------------
            r_assign1 = koor_client.post(
                f"/api/v1/dashboard/cases/{asp_a_id}/assign",
                headers=headers_k,
                json={"penanggung_jawab_id": ids["anggota1"], "catatan": "Penugasan PIC awal."},
            )
            assert r_assign1.status_code == 200
            assert r_assign1.json()["item"]["penanggung_jawab"]["id"] == ids["anggota1"]

        # anggota1 accesses case detail & downloads attachment successfully
        _reset_limiter()
        with TestClient(app) as a1_client:
            csrf_a1 = _login_and_csrf(a1_client, settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD)
            assert a1_client.get(f"/api/v1/dashboard/cases/{asp_a_id}").status_code == 200
            r_dl_a1 = a1_client.get(f"/api/v1/dashboard/attachments/{att_a_id}/download")
            assert r_dl_a1.status_code == 200
            assert r_dl_a1.content == _MINIMAL_PNG

        # ---------------------------------------------------------------------
        # SCENARIO 5 (Part 2): Koordinator reassigns PIC anggota1 -> anggota2; anggota1 loses access!
        # ---------------------------------------------------------------------
        _reset_limiter()
        with TestClient(app) as koor_client:
            csrf_k = _login_and_csrf(
                koor_client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            r_assign2 = koor_client.post(
                f"/api/v1/dashboard/cases/{asp_a_id}/assign",
                headers=_csrf_headers(csrf_k),
                json={"penanggung_jawab_id": ids["anggota2"], "catatan": "Pengalihan PIC ke bidang jaringan."},
            )
            assert r_assign2.status_code == 200
            assert r_assign2.json()["item"]["penanggung_jawab"]["id"] == ids["anggota2"]

        # Old PIC (anggota1) MUST immediately be denied BOLA across detail, history, update, and attachment download
        _reset_limiter()
        with TestClient(app) as a1_client:
            csrf_a1 = _login_and_csrf(a1_client, settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD)
            for meth, url in (
                ("GET", f"/api/v1/dashboard/cases/{asp_a_id}"),
                ("GET", f"/api/v1/dashboard/cases/{asp_a_id}/history"),
                ("GET", f"/api/v1/dashboard/attachments/{att_a_id}/download"),
            ):
                r_old = a1_client.request(meth, url)
                assert r_old.status_code == 403
                assert r_old.json()["code"] == "FORBIDDEN_CASE_OWNER"
            r_old_patch = a1_client.patch(
                f"/api/v1/dashboard/cases/{asp_a_id}",
                headers=_csrf_headers(csrf_a1),
                json={"catatan": "Eks-PIC mencoba update kasus."},
            )
            assert r_old_patch.status_code == 403
            assert r_old_patch.json()["code"] == "FORBIDDEN_CASE_OWNER"

        # ---------------------------------------------------------------------
        # SCENARIO 6 & 8: New PIC (anggota2) updates progress & downloads attachment; Koordinator escalates & closes
        # ---------------------------------------------------------------------
        _reset_limiter()
        with TestClient(app) as a2_client:
            csrf_a2 = _login_and_csrf(a2_client, _E2E_MEMBER2_EMAIL, _E2E_MEMBER2_PW)
            headers_a2 = _csrf_headers(csrf_a2)

            r_a2_list = a2_client.get("/api/v1/dashboard/cases")
            assert [i["id"] for i in r_a2_list.json()["data"]] == [asp_a_id]

            r_dl_a2 = a2_client.get(f"/api/v1/dashboard/attachments/{att_a_id}/download")
            assert r_dl_a2.status_code == 200
            assert r_dl_a2.content == _MINIMAL_PNG
            assert "attachment;" in r_dl_a2.headers["content-disposition"].lower()
            assert r_dl_a2.headers.get("x-content-type-options") == "nosniff"

            # Progress transitions & internal note (tampil_publik=False)
            assert (
                a2_client.patch(
                    f"/api/v1/dashboard/cases/{asp_a_id}",
                    headers=headers_a2,
                    json={"status": "Ditindaklanjuti", "catatan": "Tim telah menghubungi admin jaringan Gedung J."},
                ).status_code
                == 200
            )
            assert (
                a2_client.patch(
                    f"/api/v1/dashboard/cases/{asp_a_id}",
                    headers=headers_a2,
                    json={"catatan": "CATATAN_INTERNAL_RAHASIA_E2E_SWITCH_MAC", "tampil_publik": False},
                ).status_code
                == 200
            )
            assert (
                a2_client.patch(
                    f"/api/v1/dashboard/cases/{asp_a_id}",
                    headers=headers_a2,
                    json={"status": "Menunggu Tanggapan", "catatan": "Menunggu penggantian switch dari DSTI."},
                ).status_code
                == 200
            )
            # Illegal transition -> 409; forbidden resolve actions for anggota -> 403
            assert (
                a2_client.patch(
                    f"/api/v1/dashboard/cases/{asp_a_id}",
                    headers=headers_a2,
                    json={"status": "Ditinjau", "catatan": "Mundur ilegal"},
                ).status_code
                == 409
            )
            assert (
                a2_client.patch(
                    f"/api/v1/dashboard/cases/{asp_a_id}",
                    headers=headers_a2,
                    json={"status": "Selesai", "hasil_akhir": "PIC tidak berhak menutup kasus operasional."},
                ).status_code
                == 403
            )

        _reset_limiter()
        with TestClient(app) as koor_client:
            csrf_k = _login_and_csrf(
                koor_client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers_k = _csrf_headers(csrf_k)

            # Escalate + Close -> Reopen -> Close again
            assert (
                koor_client.patch(
                    f"/api/v1/dashboard/cases/{asp_a_id}",
                    headers=headers_k,
                    json={
                        "dieskalasi": True,
                        "tujuan_eskalasi": "Wakil Rektor II & Kepala DSTI",
                        "catatan": "Dieskalasi agar perbaikan access point diprioritaskan minggu ini.",
                    },
                ).status_code
                == 200
            )
            r_close1 = koor_client.patch(
                f"/api/v1/dashboard/cases/{asp_a_id}",
                headers=headers_k,
                json={"status": "Selesai", "hasil_akhir": "Access point Gedung J telah diganti dan portal kembali normal."},
            )
            assert r_close1.status_code == 200
            assert r_close1.json()["item"]["status"] == "Selesai"

            r_reopen_c = koor_client.patch(
                f"/api/v1/dashboard/cases/{asp_a_id}",
                headers=headers_k,
                json={"status": "Ditindaklanjuti", "catatan": "Ditemukan gangguan lanjutan pada lantai 3 saat jam puncak."},
            )
            assert r_reopen_c.status_code == 200
            assert r_reopen_c.json()["item"]["selesai_pada"] is None

            r_close2 = koor_client.patch(
                f"/api/v1/dashboard/cases/{asp_a_id}",
                headers=headers_k,
                json={"status": "Selesai", "hasil_akhir": "Seluruh access point lantai 2 dan 3 sudah terverifikasi stabil."},
            )
            assert r_close2.status_code == 200

            # Unified timeline check preserves full audit trail
            r_hist = koor_client.get(f"/api/v1/dashboard/cases/{asp_a_id}/history")
            assert r_hist.status_code == 200
            hist_json = r_hist.json()
            assert len(hist_json["riwayat_penugasan"]) == 2
            timeline_types = {e["jenis_aktivitas"] for e in hist_json["timeline"]}
            assert {"promoted", "pic_assigned", "pic_reassigned", "escalated", "resolved", "reopened"}.issubset(timeline_types)

        # Denied roles cannot download attachment
        for denied_email, denied_pw in (
            (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
            (_E2E_SUPER_ADMIN_EMAIL, _E2E_SUPER_ADMIN_PW),
        ):
            _reset_limiter()
            with TestClient(app) as denied_c:
                _login_and_csrf(denied_c, denied_email, denied_pw)
                assert denied_c.get(f"/api/v1/dashboard/attachments/{att_a_id}/download").status_code == 403

        # ---------------------------------------------------------------------
        # SCENARIO 7: Public Tracking, Public Feed (`is_publik`), Rate Limit, & My Aspirations
        # ---------------------------------------------------------------------
        _reset_limiter()
        with TestClient(app) as pub_client:
            # Valid 2FA tracking returns ONLY tampil_publik=True notes (zero PII, zero internal notes, zero assignment logs, zero ML)
            r_track = pub_client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": ticket_a, "kode_akses": raw_access_a},
            )
            assert r_track.status_code == 200, r_track.text
            track_text = r_track.text
            assert r_track.json()["item"]["status"] == "Selesai"
            assert r_track.json()["item"]["status_publik"] == "Selesai"
            assert r_track.json()["item"]["progress_percent"] == 100
            assert "CATATAN_INTERNAL_RAHASIA_E2E_SWITCH_MAC" not in track_text
            assert "Nadia Kusuma" not in track_text
            assert "L200230088" not in track_text
            assert "081234567888" not in track_text
            assert "prediksi_ml" not in track_text
            assert "Pengalihan PIC Kasus" not in track_text

            # Public feed ONLY includes is_publik=True (Asp A), NEVER Asp B (is_publik=False)
            r_feed = pub_client.get("/api/v1/public/aspirations")
            assert r_feed.status_code == 200
            feed_tickets = {i["kode_pelacakan"] for i in r_feed.json()["data"]}
            assert ticket_a in feed_tickets
            assert body_b["kode_pelacakan"] not in feed_tickets
            assert "CATATAN_INTERNAL_RAHASIA_E2E_SWITCH_MAC" not in r_feed.text
            assert "Nadia Kusuma" not in r_feed.text

            # Rate limiting triggers 429 once per-ticket invalid attempt quota is exhausted
            ticket_limit = parse_rate_limit(settings.RATE_LIMIT_PUBLIC_TRACK_TICKET).max_requests
            for attempt in range(ticket_limit):
                r_bad = pub_client.post(
                    "/api/v1/public/aspirations/track",
                    json={"kode_pelacakan": ticket_a, "kode_akses": f"SalahKode!{attempt}"},
                )
                assert r_bad.status_code == 401
            r_rl = pub_client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": ticket_a, "kode_akses": "SalahKode!Overflow"},
            )
            assert r_rl.status_code == 429
            assert r_rl.json()["code"] == "RATE_LIMIT_EXCEEDED"

        # Shift selesai_pada > 30 days ago on DB -> track fails 410 ACCESS_CODE_EXPIRED; student /my/aspirations stays active
        async def _expire_tracking_and_close_b(session: AsyncSession) -> None:
            async with session.begin():
                past_close = datetime.now(timezone.utc) - timedelta(days=35)
                row_a = (await session.execute(select(Aspirasi).where(Aspirasi.id == asp_a_id))).scalar_one()
                row_a.selesai_pada = past_close
                row_a.kode_akses_expires_at = past_close + timedelta(days=settings.ACCESS_CODE_GRACE_DAYS)

                row_b = (await session.execute(select(Aspirasi).where(Aspirasi.id == asp_b_id))).scalar_one()
                row_b.selesai_pada = past_close
                row_b.status = StatusAspirasi.SELESAI

        isolated_test_db.run_sync(_expire_tracking_and_close_b)

        _reset_limiter()
        with TestClient(app) as pub_client:
            r_exp = pub_client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": ticket_a, "kode_akses": raw_access_a},
            )
            assert r_exp.status_code == 410
            assert r_exp.json()["code"] == "ACCESS_CODE_EXPIRED"

        # Student1 sees own anonymous closed aspiration in /my/aspirations permanently, Student2 gets 404
        _reset_limiter()
        with TestClient(app) as student1_client:
            _login_and_csrf(student1_client, settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD)
            r_my_list = student1_client.get("/api/v1/my/aspirations")
            assert [i["id"] for i in r_my_list.json()["data"]] == [asp_b_id]
            r_my_det = student1_client.get(f"/api/v1/my/aspirations/{asp_b_id}")
            assert r_my_det.status_code == 200
            assert "prediksi_ml" not in r_my_det.text

        _reset_limiter()
        with TestClient(app) as student2_client:
            _login_and_csrf(student2_client, _E2E_STUDENT2_EMAIL, _E2E_STUDENT2_PW)
            assert student2_client.get(f"/api/v1/my/aspirations/{asp_b_id}").status_code == 404

        # ---------------------------------------------------------------------
        # SCENARIO 9 (DB Integrity & Dashboard KPI Data Consistency Audit §13–14)
        # ---------------------------------------------------------------------
        async def _verify_db_integrity_and_kpis(session: AsyncSession) -> None:
            all_asps = (await session.execute(select(Aspirasi).where(Aspirasi.deleted_at.is_(None)))).scalars().all()
            assert len(all_asps) == 3

            # Unique nomor_kasus, zero duplicates, non-null metrics on resolved case
            case_numbers = [a.nomor_kasus for a in all_asps if a.nomor_kasus is not None]
            assert len(case_numbers) == 1 and len(set(case_numbers)) == 1

            asp_a_db = (await session.execute(select(Aspirasi).where(Aspirasi.id == asp_a_id))).scalar_one()
            assert asp_a_db.direspons_pertama_pada is not None
            assert asp_a_db.selesai_pada is not None
            assert asp_a_db.tenggat_sla is not None
            assert asp_a_db.penanggung_jawab_id == ids["anggota2"]

            # ML snapshot remains untouched by workflow & HITL validation
            pred_rows = (await session.execute(select(PrediksiML).where(PrediksiML.aspirasi_id == asp_a_id))).scalars().all()
            assert len(pred_rows) == 1
            assert pred_rows[0].status_validasi == StatusValidasiML.CORRECTED
            val_rows = (
                await session.execute(
                    select(RiwayatValidasiKlasifikasi).where(RiwayatValidasiKlasifikasi.aspirasi_id == asp_a_id)
                )
            ).scalars().all()
            assert len(val_rows) == 1

            # Verify all 11 Dashboard KPI queries execute cleanly over produced workflow data
            total_masuk = int((await session.execute(select(func.count(Aspirasi.id)))).scalar_one())
            by_cat = (await session.execute(select(Aspirasi.kategori_id, func.count(Aspirasi.id)).group_by(Aspirasi.kategori_id))).all()
            by_urg = (await session.execute(select(Aspirasi.urgensi, func.count(Aspirasi.id)).group_by(Aspirasi.urgensi))).all()
            by_unit = (await session.execute(select(Aspirasi.unit_tujuan, func.count(Aspirasi.id)).group_by(Aspirasi.unit_tujuan))).all()
            by_status = (await session.execute(select(Aspirasi.status, func.count(Aspirasi.id)).group_by(Aspirasi.status))).all()
            by_pic = (await session.execute(select(Aspirasi.penanggung_jawab_id, func.count(Aspirasi.id)).where(Aspirasi.nomor_kasus.is_not(None)).group_by(Aspirasi.penanggung_jawab_id))).all()
            closed_cnt = int((await session.execute(select(func.count(Aspirasi.id)).where(Aspirasi.status == StatusAspirasi.SELESAI))).scalar_one())
            sla_breach_cnt = int(
                (
                    await session.execute(
                        select(func.count(Aspirasi.id)).where(
                            Aspirasi.tenggat_sla.is_not(None),
                            Aspirasi.selesai_pada > Aspirasi.tenggat_sla,
                        )
                    )
                ).scalar_one()
            )
            response_rows = (await session.execute(select(Aspirasi.created_at, Aspirasi.direspons_pertama_pada, Aspirasi.selesai_pada).where(Aspirasi.id == asp_a_id))).one()
            assert total_masuk == 3
            assert len(by_cat) >= 2 and len(by_urg) >= 2 and len(by_unit) >= 2 and len(by_status) >= 2
            assert dict(by_pic).get(ids["anggota2"]) == 1
            assert closed_cnt >= 1 and sla_breach_cnt >= 0
            assert response_rows.direspons_pertama_pada is not None and response_rows.selesai_pada is not None

        isolated_test_db.run_sync(_verify_db_integrity_and_kpis)
    finally:
        default_model_registry.load_from_settings()
        _cleanup_e2e_data(isolated_test_db, storage_keys=created_storage_keys)


# ===========================================================================
# 2. True Concurrent Case Promotion Test (Two Independent DB Transactions)
# ===========================================================================


@pytest.mark.integration
def test_e2e_concurrent_case_promotion_single_winner(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Two simultaneous POST /promote requests in independent transactions produce 1 case (200) and 1 409."""
    _reset_limiter()
    _cleanup_e2e_data(isolated_test_db)
    _seed_e2e_actors_and_masters(isolated_test_db)

    async def _run_concurrent_promote() -> None:
        pooled_engine = create_async_engine(
            isolated_test_db.url,
            pool_size=6,
            max_overflow=4,
            pool_pre_ping=True,
        )
        register_mysql_utc_listener(pooled_engine.sync_engine)
        session_factory = async_sessionmaker(
            bind=pooled_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autocommit=False,
            autoflush=False,
        )

        app = create_app()
        app.dependency_overrides[get_captcha_verifier] = lambda: _PassCaptchaVerifier()

        async def _override_get_db() -> AsyncIterator[AsyncSession]:
            async with session_factory() as session:
                try:
                    yield session
                except Exception:
                    await session.rollback()
                    raise

        app.dependency_overrides[deps_mod.get_db] = _override_get_db
        transport = httpx.ASGITransport(app=app)

        try:
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                # 1. Submit an aspiration via real HTTP API
                r_sub = await client.post(
                    "/api/v1/public/aspirations",
                    json={
                        "judul": "Lampu taman depan perpustakaan mati total malam hari",
                        "isi": "Beberapa titik lampu taman di jalur pejalan kaki menuju perpustakaan padam total.",
                        "is_anonymous": True,
                        "captcha_token": "e2e-conc-1",
                    },
                )
                assert r_sub.status_code == 201, r_sub.text
                asp_id = r_sub.json()["id"]

                # 2. Login as Koordinator to capture auth & CSRF cookies
                r_log = await client.post(
                    "/api/v1/auth/login",
                    json={
                        "identifier": settings.SEED_COORDINATOR_EMAIL,
                        "password": settings.SEED_COORDINATOR_PASSWORD,
                    },
                )
                assert r_log.status_code == 200
                cookies = dict(r_log.cookies)
                csrf_tok = cookies[settings.CSRF_COOKIE_NAME]
                headers = {
                    settings.CSRF_HEADER_NAME: csrf_tok,
                    "Origin": "http://localhost:3000",
                }

            # 3. Fire two truly concurrent HTTP POST /promote requests using separate clients & DB sessions
            async def _fire_promote():
                async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ci:
                    for ck, cv in cookies.items():
                        ci.cookies.set(ck, cv)
                    return await ci.post(
                        f"/api/v1/dashboard/aspirations/{asp_id}/promote",
                        headers=headers,
                        json={"catatan": "Uji promosi konkuren."},
                    )

            r1, r2 = await asyncio.gather(_fire_promote(), _fire_promote())
            statuses = sorted([r1.status_code, r2.status_code])
            assert statuses == [200, 409], f"Unexpected concurrent promote statuses: {statuses}, {[r1.text, r2.text]}"
            loser = r1 if r1.status_code == 409 else r2
            assert loser.json()["code"] == "CASE_ALREADY_PROMOTED"

            # 4. Verify database has exactly 1 promoted case and 1 promotion history row
            async with session_factory() as verify_s:
                asp_row = (await verify_s.execute(select(Aspirasi).where(Aspirasi.id == asp_id))).scalar_one()
                assert asp_row.nomor_kasus is not None
                assert asp_row.status_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS

                promo_hist = (
                    await verify_s.execute(
                        select(RiwayatStatus).where(
                            RiwayatStatus.aspirasi_id == asp_id,
                            RiwayatStatus.aksi_label == "Dipromosikan ke Kasus Operasional",
                        )
                    )
                ).scalars().all()
                assert len(promo_hist) == 1
        finally:
            await pooled_engine.dispose()

    try:
        asyncio.run(_run_concurrent_promote())
    finally:
        _cleanup_e2e_data(isolated_test_db)


# ===========================================================================
# 3. Graceful Degradation When ML Unavailable + Manual HITL + Reclassification
# ===========================================================================


@pytest.mark.integration
def test_e2e_ml_failure_graceful_degradation_manual_validation_and_reclassify(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify submit succeeds when ML model is absent, HITL manual works, and reclassify preserves human decision."""
    _reset_limiter()
    _cleanup_e2e_data(isolated_test_db)
    _seed_e2e_actors_and_masters(isolated_test_db)
    app = _build_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            # Unload ML registry before submission to simulate missing/failed artifact runtime
            default_model_registry.unload()
            assert default_model_registry.is_available is False

            r_sub = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Prosedur banding UKT semester genap belum jelas",
                    "isi": "Mahasiswa kesulitan menemukan jadwal dan berkas pengajuan keringanan biaya UKT semester ini.",
                    "is_anonymous": True,
                    "captcha_token": "e2e-ml-fail",
                },
            )
            assert r_sub.status_code == 201, r_sub.text
            sub_body = r_sub.json()
            asp_id = sub_body["id"]
            assert sub_body["ml_status"] == "gagal"

            # Verify failed prediction row recorded with NULL target values (never fake fallback labels)
            async def _check_failed_pred(session: AsyncSession) -> None:
                pred = (
                    await session.execute(select(PrediksiML).where(PrediksiML.aspirasi_id == asp_id))
                ).scalar_one()
                assert pred.status_inferensi == StatusInferensiML.GAGAL
                assert pred.prediksi_kategori_id is None
                assert pred.prediksi_urgensi is None
                assert pred.prediksi_unit_tujuan is None
                assert pred.prob_kategori is None

            isolated_test_db.run_sync(_check_failed_pred)

            # Koordinator manually classifies via HITL, promotes, & processes through workflow
            csrf_k = _login_and_csrf(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)
            headers_k = _csrf_headers(csrf_k)

            cats = client.get("/api/v1/meta/categories").json()["categories"]
            fin_cat = next(c for c in cats if c["nama"] == "Keuangan & Biaya Pendidikan")
            r_man = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                headers=headers_k,
                json={
                    "keputusan": "corrected",
                    "final_kategori_id": fin_cat["id"],
                    "final_urgensi": "Tinggi",
                    "final_unit_tujuan": "Direktorat Keuangan",
                    "catatan": "Klasifikasi manual karena layanan ML tidak aktif saat submit.",
                },
            )
            assert r_man.status_code == 200, r_man.text

            assert (
                client.post(
                    f"/api/v1/dashboard/aspirations/{asp_id}/promote",
                    headers=headers_k,
                    json={},
                ).status_code
                == 200
            )
            assert (
                client.patch(
                    f"/api/v1/dashboard/cases/{asp_id}",
                    headers=headers_k,
                    json={"status": "Selesai", "hasil_akhir": "Informasi banding UKT telah dipublikasikan melalui biro keuangan."},
                ).status_code
                == 200
            )

            # Reload model & run reclassify -> appends NEW successful PrediksiML WITHOUT altering human decision
            default_model_registry.load_from_settings()
            assert default_model_registry.is_available is True

            r_recls = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/reclassify",
                headers=headers_k,
            )
            assert r_recls.status_code == 200, r_recls.text
            recls_body = r_recls.json()
            assert recls_body["prediksi_count"] == 2
            assert recls_body["human_decision_preserved"] is True
            assert recls_body["prediction"]["status_inferensi"] == "berhasil"
            assert recls_body["current_classification"]["kategori_id"] == fin_cat["id"]
            assert recls_body["current_classification"]["urgensi"] == "Tinggi"
            assert recls_body["current_classification"]["unit_tujuan"] == "Direktorat Keuangan"
    finally:
        default_model_registry.load_from_settings()
        _cleanup_e2e_data(isolated_test_db)


# ===========================================================================
# 4. ML Artifact Compatibility Audit (`sklearn 1.6.1 -> 1.9.1`)
# ===========================================================================


@pytest.mark.unit
def test_e2e_ml_artifact_compatibility_across_stratified_dataset() -> None:
    """Audit joblib artifact behavior under runtime scikit-learn without hiding version warnings."""
    assert _PIPELINE_FILE.is_file()
    assert _DATASET_FILE.is_file()

    # Do NOT suppress InconsistentVersionWarning so compatibility signals remain visible
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        pipeline = joblib.load(_PIPELINE_FILE)

    sklearn_warnings = [w for w in caught if "InconsistentVersionWarning" in type(w.message).__name__]
    assert len(sklearn_warnings) == 0

    # 1. Inspect internal architecture
    tfidf = pipeline.named_steps["tfidf"]
    clf = pipeline.named_steps["clf"]
    assert isinstance(tfidf, TfidfVectorizer)
    assert len(tfidf.vocabulary_) == 10360
    assert isinstance(clf, MultiOutputClassifier)
    assert len(clf.estimators_) == 3
    for idx, est in enumerate(clf.estimators_):
        assert isinstance(est, CalibratedClassifierCV)
        assert est.method == "sigmoid"
        assert isinstance(est.estimator, LinearSVC)
        expected_n_classes = (9, 4, 13)[idx]
        assert len(est.classes_) == expected_n_classes

    # 2. Load stratified sample across all 9 categories (15 samples/category = 135 rows)
    df = pd.read_csv(_DATASET_FILE)
    stratified = pd.concat(
        [g.sample(n=min(15, len(g)), random_state=42) for _, g in df.groupby("kategori")],
        ignore_index=True,
    )
    texts = (stratified["judul"].fillna("") + " " + stratified["isi"].fillna("")).tolist()

    batch_preds = pipeline.predict(texts)
    batch_probas = pipeline.predict_proba(texts)  # list of 3 arrays (N, C_k)
    assert len(batch_probas) == 3

    registry = ModelRegistry()
    report = registry.load_from_settings()
    assert report.state == ModelLoadState.READY

    try:
        cat_hits = 0
        urg_hits = 0
        unit_hits = 0
        for i, row in stratified.iterrows():
            pred_cat, pred_urg, pred_unit = str(batch_preds[i][0]), str(batch_preds[i][1]), str(batch_preds[i][2])
            assert pred_cat in CANONICAL_CATEGORY_NAMES
            assert pred_urg in CANONICAL_URGENCY_LABELS
            assert pred_unit in CANONICAL_TARGET_UNIT_SET

            # Calibrated probability vectors must be valid probabilities summing to ~1.0 per head
            for head_idx in range(3):
                vec = batch_probas[head_idx][i]
                assert all(0.0 <= float(v) <= 1.0 for v in vec)
                assert abs(float(vec.sum()) - 1.0) <= 1e-6

            # Parity between direct pipeline call and runtime ModelRegistry.predict
            rt_out = registry.predict(str(row["judul"]), str(row["isi"]))
            assert rt_out.status_inferensi == StatusInferensiML.BERHASIL
            assert rt_out.kategori_label == pred_cat
            assert rt_out.urgensi is not None and rt_out.urgensi.value == pred_urg
            assert rt_out.unit_tujuan == pred_unit

            cat_hits += int(pred_cat == str(row["kategori"]))
            urg_hits += int(pred_urg == str(row["urgensi"]))
            unit_hits += int(pred_unit == str(row["unit_tujuan"]))

        n = len(stratified)
        assert n == 135
        # Sanity benchmark threshold on reference experiment dataset (not independent holdout generalization)
        assert (cat_hits / n) >= 0.90
        assert (urg_hits / n) >= 0.90
        assert (unit_hits / n) >= 0.90
    finally:
        registry.unload()
