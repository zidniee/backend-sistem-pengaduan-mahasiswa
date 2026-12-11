"""Phase 2.2.0 Wave 4.5.2 tests: Post-submit Linear SVM + TF-IDF integration, HITL validation, and reclassify.

Runs strictly against the isolated MySQL test DB (`db_pengaduan_aspirasi_pytest`).
All temporary LinearSVC + TF-IDF smoke estimators are written ONLY to pytest `tmp_path`
(never to the operational `ml/` directory) and unloaded cleanly after each test.
"""

import asyncio
import io
from pathlib import Path
from typing import Optional

from fastapi.testclient import TestClient
import pytest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.svm import LinearSVC
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.captcha import get_captcha_verifier
from app.core.config import settings
from app.core.logging import setup_logging
from app.core.rate_limiter import default_rate_limiter
from app.core.security import hash_password
from app.models import (
    Aspirasi,
    Kategori,
    Pengguna,
    PeranPengguna,
    Permission,
    PrediksiML,
    RiwayatStatus,
    RiwayatValidasiKlasifikasi,
    Role,
    RolePermission,
    StatusInferensiML,
    StatusValidasiML,
    UrgensiAspirasi,
)
from app.modules.classification.experiments.exporter import save_artifact_bundle
from app.modules.classification.ml.loader import ArtifactPaths
from app.modules.classification.ml.pipeline import default_model_registry
from app.modules.classification.ml.preprocessing import (
    IndonesianTextPreprocessor,
    PreprocessingConfig,
)
from app.modules.classification.repositories.classification_repository import ClassificationRepository
from app.modules.rbac.constants import PermissionCode
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_SUPER_ADMIN_EMAIL = "wave452.superadmin@dpm.ums.ac.id"
_SUPER_ADMIN_PASSWORD = "SuperAdminWave452!99"
_CAT_A_NAME = "Uji Fasilitas W452"
_CAT_B_NAME = "Uji Akademik W452"


class _PassCaptchaVerifier:
    async def verify(self, token: Optional[str], *, remote_ip: Optional[str] = None) -> None:
        _ = (token, remote_ip)
        return None


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


def _build_test_app(isolated_test_db: TestDatabaseContext):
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


def _cleanup_wave452_data(isolated_test_db: TestDatabaseContext) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(RiwayatValidasiKlasifikasi))
            await session.execute(delete(PrediksiML))
            await session.execute(delete(RiwayatStatus))
            await session.execute(delete(Aspirasi))
            await session.execute(
                delete(Kategori).where(Kategori.nama.in_([_CAT_A_NAME, _CAT_B_NAME]))
            )
            await session.execute(
                delete(Pengguna).where(Pengguna.email == _SUPER_ADMIN_EMAIL)
            )

    isolated_test_db.run_sync(_op)


def _seed_test_categories(isolated_test_db: TestDatabaseContext) -> tuple[int, int]:
    async def _op(session: AsyncSession) -> tuple[int, int]:
        async with session.begin():
            cat_a = Kategori(
                nama=_CAT_A_NAME,
                deskripsi="Kategori pengujian mekanis fasilitas (non-operasional).",
                target_sla_hari=5,
                is_active=True,
            )
            cat_b = Kategori(
                nama=_CAT_B_NAME,
                deskripsi="Kategori pengujian mekanis akademik (non-operasional).",
                target_sla_hari=7,
                is_active=True,
            )
            session.add_all([cat_a, cat_b])
            await session.flush()
            return int(cat_a.id), int(cat_b.id)

    return isolated_test_db.run_sync(_op)


def _build_ephemeral_svm_bundle(
    target_dir: Path,
    *,
    model_version: str,
    cat_a_label: str = _CAT_A_NAME,
    cat_b_label: str = _CAT_B_NAME,
    flip_labels: bool = False,
) -> ArtifactPaths:
    """Create a purely mechanical in-test LinearSVC + TF-IDF bundle inside `tmp_path`."""
    config = PreprocessingConfig()
    preprocessor = IndonesianTextPreprocessor(config)

    # Mechanical separable toy samples solely to exercise serialization/inference code paths
    raw_texts = [
        "lampu ruang kuliah rusak proyektor padam stop kontak listrik gedung",
        "ac ruang kuliah bocor kursi meja rusak kipas angin gedung padam",
        "lampu koridor gedung padam listrik ruang kuliah mati total",
        "nilai krs portal sia akademik transkrip jadwal kuliah dosen terlambat",
        "sinkronisasi nilai praktikum transkrip akademik krs portal sia bermasalah",
        "jadwal ujian akademik krs mahasiswa portal sia belum muncul",
    ]
    processed = preprocessor.preprocess_batch(raw_texts)

    if not flip_labels:
        cat_labels = [cat_a_label, cat_a_label, cat_a_label, cat_b_label, cat_b_label, cat_b_label]
        urg_labels = ["Tinggi", "Tinggi", "Tinggi", "Rendah", "Rendah", "Rendah"]
    else:
        cat_labels = [cat_b_label, cat_b_label, cat_b_label, cat_a_label, cat_a_label, cat_a_label]
        urg_labels = ["Rendah", "Rendah", "Rendah", "Tinggi", "Tinggi", "Tinggi"]

    vectorizer = TfidfVectorizer()
    matrix = vectorizer.fit_transform(processed)

    cat_clf = LinearSVC(random_state=42)
    cat_clf.fit(matrix, cat_labels)

    urg_clf = LinearSVC(random_state=42)
    urg_clf.fit(matrix, urg_labels)

    save_artifact_bundle(
        target_dir,
        model_version=model_version,
        vectorizer=vectorizer,
        category_model=cat_clf,
        priority_model=urg_clf,
        target_unit_model=None,
        preprocessing_config=config,
    )
    return ArtifactPaths(
        artifacts_dir=target_dir,
        manifest_path=target_dir / "manifest.json",
        tfidf_path=target_dir / "tfidf_vectorizer.joblib",
        category_model_path=target_dir / "svm_kategori.joblib",
        priority_model_path=target_dir / "svm_prioritas.joblib",
        target_unit_model_path=target_dir / "svm_unit_tujuan.joblib",
        enable_target_unit=False,
        verify_checksums=True,
    )


def _assert_no_confidence_keys(obj) -> None:
    forbidden = ("confidence", "skor_kepercayaan", "score")
    if isinstance(obj, dict):
        for k, v in obj.items():
            lower_k = str(k).lower()
            assert not any(term in lower_k for term in forbidden), f"Forbidden key found: {k}"
            if lower_k in {"prob_kategori", "prob_urgensi", "prob_unit_tujuan"} and v is not None:
                assert 0.0 <= float(v) <= 1.0
            _assert_no_confidence_keys(v)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_confidence_keys(item)


# ===========================================================================
# 1. Post-Submit Inference When Model Is Active + PrediksiML Persistence
# ===========================================================================


def test_wave452_post_submit_with_active_model_and_prediksi_ml_persistence(
    isolated_test_db: TestDatabaseContext,
    tmp_path: Path,
) -> None:
    """Submitting an aspiration with an active Linear SVM bundle persists `prediksi_ml` cleanly."""
    _reset_limiter()
    _cleanup_wave452_data(isolated_test_db)
    cat_a_id, _cat_b_id = _seed_test_categories(isolated_test_db)
    bundle_paths = _build_ephemeral_svm_bundle(
        tmp_path / "bundle_v1",
        model_version="test-svm-v1.0",
    )
    app = _build_test_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            report = default_model_registry.load(bundle_paths)
            assert report.state.value == "ready"

            res = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Lampu dan proyektor ruang kuliah gedung padam total",
                    "isi": "Stop kontak listrik dan lampu ruang kuliah rusak sehingga aktivitas belajar terganggu.",
                    "is_anonymous": True,
                    "captcha_token": "ok-token",
                },
            )
            assert res.status_code == 201, res.text
            body = res.json()
            assert body["ml_status"] == "berhasil"
            aspiration_id = body["id"]

            # Login as Koordinator to inspect both dashboard detail and classification endpoint
            _login_and_csrf(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)

            r_cls = client.get(f"/api/v1/dashboard/aspirations/{aspiration_id}/classification")
            assert r_cls.status_code == 200, r_cls.text
            cls_body = r_cls.json()
            _assert_no_confidence_keys(cls_body)

            assert cls_body["current_classification"]["kategori_id"] is None
            assert cls_body["current_classification"]["is_human_validated"] is False
            pred = cls_body["prediksi_ml_terbaru"]
            assert pred is not None
            assert pred["status_inferensi"] == "berhasil"
            assert pred["status_validasi"] == "pending"
            assert pred["model_version"] == "test-svm-v1.0"
            assert pred["prediksi_kategori_id"] == cat_a_id
            assert pred["prediksi_kategori_nama"] == _CAT_A_NAME
            assert pred["prediksi_urgensi"] == "Tinggi"
            assert pred["prediksi_unit_tujuan"] is None  # O-02 stays OPEN
            assert len(cls_body["riwayat_prediksi_ml"]) == 1
            assert cls_body["riwayat_validasi_klasifikasi"] == []

            # Dashboard aspiration detail also exposes ML recommendation cleanly
            r_det = client.get(f"/api/v1/dashboard/aspirations/{aspiration_id}")
            assert r_det.status_code == 200, r_det.text
            det_body = r_det.json()
            _assert_no_confidence_keys(det_body)
            assert det_body["prediksi_ml_terbaru"]["id"] == pred["id"]
            assert det_body["item"]["kategori_id"] is None  # Human hasn't validated yet!

        # Verify directly in isolated MySQL DB
        async def _verify_db(session: AsyncSession) -> None:
            asp = (
                await session.execute(select(Aspirasi).where(Aspirasi.id == aspiration_id))
            ).scalar_one()
            assert asp.kategori_id is None
            assert asp.unit_tujuan is None

            preds = list(
                (
                    await session.execute(
                        select(PrediksiML).where(PrediksiML.aspirasi_id == aspiration_id)
                    )
                ).scalars().all()
            )
            assert len(preds) == 1
            assert preds[0].status_inferensi == StatusInferensiML.BERHASIL
            assert preds[0].status_validasi == StatusValidasiML.PENDING
            assert preds[0].prediksi_kategori_id == cat_a_id
            assert preds[0].prediksi_urgensi == UrgensiAspirasi.TINGGI
            assert preds[0].prediksi_unit_tujuan is None
            assert preds[0].model_version == "test-svm-v1.0"

        isolated_test_db.run_sync(_verify_db)
    finally:
        default_model_registry.unload()
        _cleanup_wave452_data(isolated_test_db)


# ===========================================================================
# 2 & 3. Model Unavailable & Inference/Persistence Failure Graceful Degradation
# ===========================================================================


def test_wave452_post_submit_unavailable_model_and_persistence_failure_never_lose_aspiration(
    isolated_test_db: TestDatabaseContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing artifacts or post-commit ML persistence exceptions must NEVER fail aspiration saving."""
    _reset_limiter()
    _cleanup_wave452_data(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            # Subcase A: Model unavailable (ml/ empty -> registry unavailable)
            default_model_registry.unload()
            r_unavail = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Pengajuan saat model klasifikasi belum dimuat sama sekali",
                    "isi": "Aspirasi tetap wajib tersimpan dan mencatat status inferensi gagal tanpa fallback.",
                    "is_anonymous": True,
                    "captcha_token": "ok-token-a",
                },
            )
            assert r_unavail.status_code == 201, r_unavail.text
            b_unavail = r_unavail.json()
            assert b_unavail["ml_status"] == "gagal"
            asp_a_id = b_unavail["id"]

            # Subcase B: Unexpected DB error while saving `prediksi_ml` after `aspirasi` commit
            async def _boom_create_prediction(session, prediction):
                _ = (session, prediction)
                raise RuntimeError("Simulated DB crash while persisting prediksi_ml")

            monkeypatch.setattr(
                ClassificationRepository,
                "create_prediction",
                staticmethod(_boom_create_prediction),
            )
            r_crash = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Pengajuan saat penyimpanan prediksi ML mengalami exception runtime",
                    "isi": "Transaksi penyimpanan aspirasi yang sudah commit tidak boleh dibatalkan oleh error ML.",
                    "is_anonymous": True,
                    "captcha_token": "ok-token-b",
                },
            )
            monkeypatch.undo()
            assert r_crash.status_code == 201, r_crash.text
            b_crash = r_crash.json()
            assert b_crash["ml_status"] == "deferred"
            asp_b_id = b_crash["id"]

            # Both aspirations are persisted and immediately trackable via 2FA!
            for body in (b_unavail, b_crash):
                tr = client.post(
                    "/api/v1/public/aspirations/track",
                    json={
                        "kode_pelacakan": body["kode_pelacakan"],
                        "kode_akses": body["kode_akses"],
                    },
                )
                assert tr.status_code == 200, tr.text
                assert tr.json()["item"]["kode_pelacakan"] == body["kode_pelacakan"]

        async def _verify_db(session: AsyncSession) -> None:
            # Subcase A has an explicit GAGAL prediksi_ml row with NULL targets (no fabricated labels)
            preds_a = list(
                (
                    await session.execute(
                        select(PrediksiML).where(PrediksiML.aspirasi_id == asp_a_id)
                    )
                ).scalars().all()
            )
            assert len(preds_a) == 1
            assert preds_a[0].status_inferensi == StatusInferensiML.GAGAL
            assert preds_a[0].status_validasi == StatusValidasiML.PENDING
            assert preds_a[0].prediksi_kategori_id is None
            assert preds_a[0].prediksi_urgensi is None
            assert preds_a[0].prediksi_unit_tujuan is None
            assert preds_a[0].model_version is None
            assert preds_a[0].pesan_error_ringkas is not None

            # Subcase B aspiration still exists cleanly even though prediksi_ml failed to persist
            asp_b = (
                await session.execute(select(Aspirasi).where(Aspirasi.id == asp_b_id))
            ).scalar_one_or_none()
            assert asp_b is not None
            preds_b = list(
                (
                    await session.execute(
                        select(PrediksiML).where(PrediksiML.aspirasi_id == asp_b_id)
                    )
                ).scalars().all()
            )
            assert len(preds_b) == 0

        isolated_test_db.run_sync(_verify_db)
    finally:
        monkeypatch.undo()
        default_model_registry.unload()
        _cleanup_wave452_data(isolated_test_db)


# ===========================================================================
# 5 & 7. HITL Validation (Approve, Correct, Manual) & Prediction/Validation Separation
# ===========================================================================


def test_wave452_hitl_validation_approval_correction_manual_and_o02_guard(
    isolated_test_db: TestDatabaseContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Coordinator can approve, correct, or manually classify while keeping ML predictions immutable."""
    _reset_limiter()
    _cleanup_wave452_data(isolated_test_db)
    cat_a_id, cat_b_id = _seed_test_categories(isolated_test_db)
    bundle_paths = _build_ephemeral_svm_bundle(
        tmp_path / "bundle_hitl",
        model_version="test-hitl-v1",
    )
    app = _build_test_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            # 1. Submit Aspiration #1 with active model (predicts Cat A + Tinggi)
            default_model_registry.load(bundle_paths)
            r_sub1 = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Proyektor dan lampu ruang kuliah gedung rusak parah",
                    "isi": "Kerusakan listrik dan lampu ruang kuliah mengganggu jalannya perkuliahan.",
                    "is_anonymous": True,
                    "captcha_token": "ok-1",
                },
            )
            assert r_sub1.status_code == 201, r_sub1.text
            asp1_id = r_sub1.json()["id"]

            # 2. Submit Aspiration #2 when model is unavailable (predicts GAGAL)
            default_model_registry.unload()
            r_sub2 = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Keterlambatan sinkronisasi nilai KRS pada portal SIA",
                    "isi": "Nilai praktikum akademik belum tampil di transkrip portal SIA mahasiswa.",
                    "is_anonymous": True,
                    "captcha_token": "ok-2",
                },
            )
            assert r_sub2.status_code == 201, r_sub2.text
            asp2_id = r_sub2.json()["id"]

            # Login as Koordinator
            csrf = _login_and_csrf(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers = _csrf_headers(csrf)

            # Guard A: target unit must be rejected when ML_ENABLE_TARGET_UNIT=False
            monkeypatch.setattr(settings, "ML_ENABLE_TARGET_UNIT", False)
            r_o02 = client.post(
                f"/api/v1/dashboard/aspirations/{asp1_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "approved",
                    "final_unit_tujuan": "Direktorat Aset, Sarana, dan Prasarana",
                },
            )
            assert r_o02.status_code == 422
            assert r_o02.json()["code"] == "TARGET_UNIT_DISABLED"
            monkeypatch.undo()

            # Guard B: Approval mismatch rejected cleanly
            r_mismatch = client.post(
                f"/api/v1/dashboard/aspirations/{asp1_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "approved",
                    "final_kategori_id": cat_b_id,
                },
            )
            assert r_mismatch.status_code == 422
            assert r_mismatch.json()["code"] == "CLASSIFICATION_APPROVAL_MISMATCH"

            # Action 1: Approve ML prediction on Aspiration #1
            r_approve = client.post(
                f"/api/v1/dashboard/aspirations/{asp1_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "approved",
                    "catatan": "Prediksi kategori dan urgensi sudah sesuai fakta lapangan.",
                },
            )
            assert r_approve.status_code == 200, r_approve.text
            b_app = r_approve.json()
            _assert_no_confidence_keys(b_app)
            assert b_app["current_classification"]["kategori_id"] == cat_a_id
            assert b_app["current_classification"]["urgensi"] == "Tinggi"
            assert b_app["current_classification"]["unit_tujuan"] is None
            assert b_app["current_classification"]["is_human_validated"] is True
            assert b_app["prediksi_ml_terbaru"]["status_validasi"] == "approved"
            assert b_app["validation"]["keputusan"] == "approved"
            assert b_app["validation"]["awal_kategori_id"] == cat_a_id
            assert b_app["validation"]["final_kategori_id"] == cat_a_id
            assert b_app["validation"]["final_unit_tujuan"] is None

            # Action 2: Correct Aspiration #1 to Category B + Kritis
            r_corr = client.post(
                f"/api/v1/dashboard/aspirations/{asp1_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "corrected",
                    "final_kategori_id": cat_b_id,
                    "final_urgensi": "Kritis",
                    "catatan": "Setelah verifikasi lanjutan, terdampak jadwal ujian akademik.",
                },
            )
            assert r_corr.status_code == 200, r_corr.text
            b_corr = r_corr.json()
            assert b_corr["current_classification"]["kategori_id"] == cat_b_id
            assert b_corr["current_classification"]["urgensi"] == "Kritis"
            # Original ML prediction outputs remain 100% immutable!
            assert b_corr["prediksi_ml_terbaru"]["prediksi_kategori_id"] == cat_a_id
            assert b_corr["prediksi_ml_terbaru"]["prediksi_urgensi"] == "Tinggi"
            assert b_corr["prediksi_ml_terbaru"]["status_validasi"] == "corrected"
            # Both validation history entries preserved append-only!
            assert len(b_corr["riwayat_validasi_klasifikasi"]) == 2
            assert b_corr["riwayat_validasi_klasifikasi"][0]["keputusan"] == "approved"
            assert b_corr["riwayat_validasi_klasifikasi"][1]["keputusan"] == "corrected"
            assert b_corr["riwayat_validasi_klasifikasi"][1]["awal_kategori_id"] == cat_a_id
            assert b_corr["riwayat_validasi_klasifikasi"][1]["final_kategori_id"] == cat_b_id
            assert b_corr["riwayat_validasi_klasifikasi"][1]["final_urgensi"] == "Kritis"

            # Action 3: Aspiration #2 had failed ML -> approve must fail 409, manual corrected succeeds!
            r_bad_app = client.post(
                f"/api/v1/dashboard/aspirations/{asp2_id}/classification/validate",
                headers=headers,
                json={"keputusan": "approved"},
            )
            assert r_bad_app.status_code == 409
            assert r_bad_app.json()["code"] == "NO_VALID_ML_PREDICTION_TO_APPROVE"

            r_manual = client.post(
                f"/api/v1/dashboard/aspirations/{asp2_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "corrected",
                    "final_kategori_id": cat_b_id,
                    "final_urgensi": "Sedang",
                    "catatan": "Penetapan manual oleh koordinator karena artifact ML belum tersedia.",
                },
            )
            assert r_manual.status_code == 200, r_manual.text
            b_man = r_manual.json()
            assert b_man["current_classification"]["kategori_id"] == cat_b_id
            assert b_man["current_classification"]["urgensi"] == "Sedang"
            assert b_man["current_classification"]["is_human_validated"] is True
            assert b_man["validation"]["awal_kategori_id"] is None
            assert b_man["validation"]["awal_urgensi"] is None
            assert b_man["validation"]["final_kategori_id"] == cat_b_id
            assert b_man["validation"]["final_unit_tujuan"] is None
            # Failed ML prediction stays recorded cleanly as GAGAL with NULL targets
            assert b_man["prediksi_ml_terbaru"]["status_inferensi"] == "gagal"
            assert b_man["prediksi_ml_terbaru"]["prediksi_kategori_id"] is None
    finally:
        default_model_registry.unload()
        _cleanup_wave452_data(isolated_test_db)


# ===========================================================================
# 6. RBAC Live DB Permission Matrix & CSRF Enforcement
# ===========================================================================


def test_wave452_rbac_denies_anggota_mahasiswa_super_admin_and_respects_live_db(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Only live-DB holders of `classification.validate` (+ CSRF on POST) may access HITL/reclassify."""
    _reset_limiter()
    _cleanup_wave452_data(isolated_test_db)
    cat_a_id, _ = _seed_test_categories(isolated_test_db)

    async def _seed_super_admin_and_asp(session: AsyncSession) -> int:
        async with session.begin():
            sa_user = Pengguna(
                nama="Super Admin Uji W452",
                email=_SUPER_ADMIN_EMAIL,
                kata_sandi=hash_password(_SUPER_ADMIN_PASSWORD),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SA452001",
                status_aktif=True,
            )
            asp = Aspirasi(
                kode_pelacakan="ASP-W452-RBAC01",
                judul="Uji otorisasi endpoint klasifikasi ML dan HITL",
                isi="Memastikan hanya pemegang izin classification.validate dari database yang berwenang.",
            )
            session.add_all([sa_user, asp])
            await session.flush()
            return int(asp.id)

    asp_id = isolated_test_db.run_sync(_seed_super_admin_and_asp)
    app = _build_test_app(isolated_test_db)

    async def _set_koordinator_validate_perm(session: AsyncSession, *, granted: bool) -> None:
        async with session.begin():
            role = (
                await session.execute(select(Role).where(Role.kode == PeranPengguna.KOORDINATOR.value))
            ).scalar_one()
            perm = (
                await session.execute(
                    select(Permission).where(
                        Permission.kode == PermissionCode.CLASSIFICATION_VALIDATE.value
                    )
                )
            ).scalar_one()
            existing = (
                await session.execute(
                    select(RolePermission).where(
                        RolePermission.role_id == role.id,
                        RolePermission.permission_id == perm.id,
                    )
                )
            ).scalar_one_or_none()
            if granted and existing is None:
                session.add(RolePermission(role_id=role.id, permission_id=perm.id))
            elif not granted and existing is not None:
                await session.delete(existing)

    try:
        with TestClient(app) as client:
            # 1. Unauthenticated -> 401
            assert client.get(f"/api/v1/dashboard/aspirations/{asp_id}/classification").status_code == 401
            assert (
                client.post(
                    f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                    json={
                        "keputusan": "corrected",
                        "final_kategori_id": cat_a_id,
                        "final_urgensi": "Sedang",
                    },
                ).status_code
                == 401
            )
            assert client.post(f"/api/v1/dashboard/aspirations/{asp_id}/reclassify").status_code == 401

            # 2. Anggota, Mahasiswa, Super Admin -> 403 FORBIDDEN_PERMISSION on all 3 endpoints
            for email, password in (
                (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
                (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
                (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PASSWORD),
            ):
                client.cookies.clear()
                csrf = _login_and_csrf(client, email, password)
                hdrs = _csrf_headers(csrf)

                r_get = client.get(f"/api/v1/dashboard/aspirations/{asp_id}/classification")
                assert r_get.status_code == 403
                assert r_get.json()["code"] == "FORBIDDEN_PERMISSION"

                r_val = client.post(
                    f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                    headers=hdrs,
                    json={
                        "keputusan": "corrected",
                        "final_kategori_id": cat_a_id,
                        "final_urgensi": "Sedang",
                    },
                )
                assert r_val.status_code == 403
                assert r_val.json()["code"] == "FORBIDDEN_PERMISSION"

                r_rec = client.post(
                    f"/api/v1/dashboard/aspirations/{asp_id}/reclassify",
                    headers=hdrs,
                )
                assert r_rec.status_code == 403
                assert r_rec.json()["code"] == "FORBIDDEN_PERMISSION"

            # 3. Koordinator without CSRF -> 403 CSRF_VALIDATION_FAILED on POST endpoints
            client.cookies.clear()
            csrf_koor = _login_and_csrf(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            r_no_csrf_val = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                json={
                    "keputusan": "corrected",
                    "final_kategori_id": cat_a_id,
                    "final_urgensi": "Sedang",
                },
            )
            assert r_no_csrf_val.status_code == 403
            assert r_no_csrf_val.json()["code"] == "CSRF_VALIDATION_FAILED"

            r_no_csrf_rec = client.post(f"/api/v1/dashboard/aspirations/{asp_id}/reclassify")
            assert r_no_csrf_rec.status_code == 403
            assert r_no_csrf_rec.json()["code"] == "CSRF_VALIDATION_FAILED"

            # 4. Revoke `classification.validate` live in DB -> Koordinator immediately denied 403!
            isolated_test_db.run_sync(lambda s: _set_koordinator_validate_perm(s, granted=False))
            r_revoked = client.get(f"/api/v1/dashboard/aspirations/{asp_id}/classification")
            assert r_revoked.status_code == 403
            assert r_revoked.json()["code"] == "FORBIDDEN_PERMISSION"

            r_revoked_rec = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/reclassify",
                headers=_csrf_headers(csrf_koor),
            )
            assert r_revoked_rec.status_code == 403
            assert r_revoked_rec.json()["code"] == "FORBIDDEN_PERMISSION"
    finally:
        isolated_test_db.run_sync(lambda s: _set_koordinator_validate_perm(s, granted=True))
        default_model_registry.unload()
        _cleanup_wave452_data(isolated_test_db)


# ===========================================================================
# 8. Re-classification History Preservation & Protection of Human Decisions
# ===========================================================================


def test_wave452_reclassify_preserves_prior_predictions_and_human_decisions(
    isolated_test_db: TestDatabaseContext,
    tmp_path: Path,
) -> None:
    """POST /reclassify rejects unavailable model (503), appends history, and never overwrites HITL."""
    _reset_limiter()
    _cleanup_wave452_data(isolated_test_db)
    cat_a_id, cat_b_id = _seed_test_categories(isolated_test_db)

    bundle_v1 = _build_ephemeral_svm_bundle(
        tmp_path / "reclass_v1",
        model_version="test-reclass-v1.0",
        flip_labels=False,
    )
    bundle_v2 = _build_ephemeral_svm_bundle(
        tmp_path / "reclass_v2",
        model_version="test-reclass-v2.0",
        flip_labels=True,
    )
    app = _build_test_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            # Step 1: Submit with model unavailable -> initial prediksi_ml row #1 (GAGAL)
            default_model_registry.unload()
            r_sub = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Lampu dan proyektor ruang kuliah gedung padam total",
                    "isi": "Stop kontak listrik dan lampu ruang kuliah rusak sehingga kuliah terganggu.",
                    "is_anonymous": True,
                    "captcha_token": "ok-reclass",
                },
            )
            assert r_sub.status_code == 201, r_sub.text
            asp_id = r_sub.json()["id"]

            csrf = _login_and_csrf(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers = _csrf_headers(csrf)

            # 404 when aspiration does not exist
            r_404 = client.post(
                "/api/v1/dashboard/aspirations/999999/reclassify",
                headers=headers,
            )
            assert r_404.status_code == 404
            assert r_404.json()["code"] == "ASPIRATION_NOT_FOUND"

            # 503 when ML model is unavailable (does NOT add fake row)
            r_503 = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/reclassify",
                headers=headers,
            )
            assert r_503.status_code == 503
            assert r_503.json()["code"] == "ML_MODEL_UNAVAILABLE"

            # Step 2: Load v1.0 and reclassify -> appends prediksi_ml row #2 (Cat A + Tinggi)
            default_model_registry.load(bundle_v1)
            r_rec1 = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/reclassify",
                headers=headers,
            )
            assert r_rec1.status_code == 200, r_rec1.text
            b_rec1 = r_rec1.json()
            _assert_no_confidence_keys(b_rec1)
            assert b_rec1["prediksi_count"] == 2
            assert b_rec1["human_decision_preserved"] is False
            assert b_rec1["prediction"]["model_version"] == "test-reclass-v1.0"
            assert b_rec1["prediction"]["prediksi_kategori_id"] == cat_a_id
            assert b_rec1["prediction"]["prediksi_urgensi"] == "Tinggi"
            assert b_rec1["current_classification"]["kategori_id"] is None  # Still not auto-applied!
            assert b_rec1["riwayat_prediksi_ml"][0]["status_inferensi"] == "gagal"
            assert b_rec1["riwayat_prediksi_ml"][1]["status_inferensi"] == "berhasil"

            # Step 3: Coordinator validates/sets human decision to Cat A + Kritis
            r_val = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "corrected",
                    "final_kategori_id": cat_a_id,
                    "final_urgensi": "Kritis",
                    "catatan": "Korsleting listrik berisiko keselamatan mahasiswa.",
                },
            )
            assert r_val.status_code == 200, r_val.text

            # Step 4: Deploy v2.0 (predicts flipped Cat B + Rendah) and reclassify!
            default_model_registry.load(bundle_v2)
            r_rec2 = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/reclassify",
                headers=headers,
            )
            assert r_rec2.status_code == 200, r_rec2.text
            b_rec2 = r_rec2.json()
            assert b_rec2["prediksi_count"] == 3
            assert b_rec2["human_decision_preserved"] is True
            assert b_rec2["prediction"]["model_version"] == "test-reclass-v2.0"
            assert b_rec2["prediction"]["prediksi_kategori_id"] == cat_b_id
            assert b_rec2["prediction"]["prediksi_urgensi"] == "Rendah"
            assert b_rec2["prediction"]["status_validasi"] == "pending"

            # CRITICAL: Human decision on `aspirasi` & prior validation/prediction history UNTOUCHED!
            assert b_rec2["current_classification"]["kategori_id"] == cat_a_id
            assert b_rec2["current_classification"]["urgensi"] == "Kritis"
            assert b_rec2["current_classification"]["is_human_validated"] is True
            assert len(b_rec2["riwayat_validasi_klasifikasi"]) == 1
            assert len(b_rec2["riwayat_prediksi_ml"]) == 3
            assert b_rec2["riwayat_prediksi_ml"][0]["status_inferensi"] == "gagal"
            assert b_rec2["riwayat_prediksi_ml"][1]["model_version"] == "test-reclass-v1.0"
            assert b_rec2["riwayat_prediksi_ml"][1]["status_validasi"] == "corrected"
            assert b_rec2["riwayat_prediksi_ml"][2]["model_version"] == "test-reclass-v2.0"
            assert b_rec2["riwayat_prediksi_ml"][2]["status_validasi"] == "pending"
    finally:
        default_model_registry.unload()
        _cleanup_wave452_data(isolated_test_db)


# ===========================================================================
# 9. Anonymous Privacy Protection & Zero Sensitive Text/PII in Logs
# ===========================================================================


def test_wave452_anonymous_privacy_and_zero_sensitive_text_in_logs(
    isolated_test_db: TestDatabaseContext,
    tmp_path: Path,
) -> None:
    """Neither classification responses nor structured logs may leak raw aspiration text or anonymous PII."""
    _reset_limiter()
    _cleanup_wave452_data(isolated_test_db)
    cat_a_id, _ = _seed_test_categories(isolated_test_db)
    bundle_paths = _build_ephemeral_svm_bundle(
        tmp_path / "bundle_priv",
        model_version="test-priv-v1",
    )
    app = _build_test_app(isolated_test_db)

    secret_judul = "RAHASIA_JUDUL_ANONIM_W452 lampu ruang kuliah rusak"
    secret_isi = "RAHASIA_ISI_ANONIM_W452 proyektor listrik padam di lantai dua gedung kuliah."
    secret_email = "l200239991@student.ums.ac.id"
    secret_wa = "081299994521"
    secret_catatan = "RAHASIA_CATATAN_VALIDASI_INTERNAL_W452"

    log_stream = io.StringIO()
    ml_dir = settings.ML_ARTIFACTS_DIR
    ml_snapshot_before = sorted(p.relative_to(ml_dir).as_posix() for p in ml_dir.rglob("*"))
    try:
        with TestClient(app) as client:
            setup_logging(log_level="INFO", stream=log_stream)
            default_model_registry.load(bundle_paths)

            r_sub = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": secret_judul,
                    "isi": secret_isi,
                    "is_anonymous": True,
                    "email_pelapor": secret_email,
                    "whatsapp_pelapor": secret_wa,
                    "captcha_token": "ok-priv",
                },
            )
            assert r_sub.status_code == 201, r_sub.text
            sub_body = r_sub.json()
            asp_id = sub_body["id"]
            raw_access_code = sub_body["kode_akses"]
            assert raw_access_code

            # Public tracking must NOT leak raw ML predictions or validation history
            r_track = client.post(
                "/api/v1/public/aspirations/track",
                json={
                    "kode_pelacakan": sub_body["kode_pelacakan"],
                    "kode_akses": raw_access_code,
                },
            )
            assert r_track.status_code == 200
            track_text = r_track.text
            assert "prediksi_ml" not in track_text
            assert "riwayat_validasi_klasifikasi" not in track_text
            assert secret_email not in track_text
            assert secret_wa not in track_text

            # Koordinator inspects classification, validates, and reclassifies
            csrf = _login_and_csrf(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers = _csrf_headers(csrf)

            r_get = client.get(f"/api/v1/dashboard/aspirations/{asp_id}/classification")
            assert r_get.status_code == 200
            for forbidden_pii in (secret_email, secret_wa, raw_access_code, "email_pelapor", "whatsapp_pelapor"):
                assert forbidden_pii not in r_get.text

            r_val = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "corrected",
                    "final_kategori_id": cat_a_id,
                    "final_urgensi": "Tinggi",
                    "catatan": secret_catatan,
                },
            )
            assert r_val.status_code == 200
            for forbidden_pii in (secret_email, secret_wa, raw_access_code):
                assert forbidden_pii not in r_val.text

            r_rec = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/reclassify",
                headers=headers,
            )
            assert r_rec.status_code == 200
            for forbidden_pii in (secret_email, secret_wa, raw_access_code):
                assert forbidden_pii not in r_rec.text

        logs = log_stream.getvalue()
        for sensitive in (
            "RAHASIA_JUDUL_ANONIM_W452",
            "RAHASIA_ISI_ANONIM_W452",
            secret_catatan,
            secret_email,
            secret_wa,
            raw_access_code,
        ):
            assert sensitive not in logs, f"Sensitive value leaked into logs: {sensitive}"

        # Confirm operational ml/ directory remains untouched (zero test artifacts persisted there)
        ml_snapshot_after = sorted(p.relative_to(ml_dir).as_posix() for p in ml_dir.rglob("*"))
        assert ml_snapshot_after == ml_snapshot_before
    finally:
        setup_logging(log_level=settings.LOG_LEVEL)
        default_model_registry.unload()
        _cleanup_wave452_data(isolated_test_db)
