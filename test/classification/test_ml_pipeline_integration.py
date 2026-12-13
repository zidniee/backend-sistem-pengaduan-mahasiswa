"""Comprehensive Unit, Integration, and API tests for the final Linear SVM + TF-IDF pipeline artifact."""

import asyncio
import json
from pathlib import Path
import shutil
from typing import Optional

from fastapi.testclient import TestClient
import joblib
import pytest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.multioutput import MultiOutputClassifier
from sklearn.pipeline import Pipeline
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.captcha import get_captcha_verifier
from app.core.config import ROOT_DIR, settings
from app.core.rate_limiter import default_rate_limiter
from app.models import (
    Aspirasi,
    Kategori,
    PrediksiML,
    RiwayatPenugasan,
    RiwayatStatus,
    RiwayatValidasiKlasifikasi,
    StatusInferensiML,
    StatusValidasiML,
    UrgensiAspirasi,
)
from app.modules.classification.ml.loader import (
    ArtifactLoader,
    ArtifactPaths,
    ModelLoadState,
)
from app.modules.classification.ml.constants import (
    CANONICAL_CATEGORY_NAMES,
    CANONICAL_TARGET_UNITS,
    CANONICAL_TARGET_UNIT_SET,
    CANONICAL_URGENCY_LABELS,
)
from app.modules.classification.ml.pipeline import ModelRegistry, default_model_registry
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_PIPELINE_FILE = ROOT_DIR / "app" / "modules" / "classification" / "artifacts" / "model_result" / "pipeline_aspirasi_ums.joblib"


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


def _cleanup_ml_test_rows(isolated_test_db: TestDatabaseContext) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(RiwayatValidasiKlasifikasi))
            await session.execute(delete(PrediksiML))
            await session.execute(delete(RiwayatPenugasan))
            await session.execute(delete(RiwayatStatus))
            await session.execute(delete(Aspirasi))

    isolated_test_db.run_sync(_op)


# ===========================================================================
# 1. Unit Tests — Final Pipeline Artifact Loading, Parity & Failure Guards
# ===========================================================================


@pytest.mark.unit
def test_final_pipeline_artifact_loads_once_and_matches_experiment_parity() -> None:
    """ArtifactLoader loads `pipeline_aspirasi_ums.joblib` cleanly and matches raw pipeline predictions."""
    assert _PIPELINE_FILE.is_file(), f"Artifact final tidak ditemukan di {_PIPELINE_FILE}"

    registry = ModelRegistry()
    report = registry.load_from_settings()
    try:
        assert report.state == ModelLoadState.READY
        assert report.manifest_present is True
        assert report.model_version == "pipeline-aspirasi-ums-mvp-v1"
        assert report.vectorizer_loaded is True
        assert report.error_code is None
        assert report.bundle is not None
        assert report.bundle.preprocessing_mode == "experiment_raw"
        assert report.targets["kategori"].loaded is True
        assert report.targets["kategori"].classes_count == 9
        assert report.targets["kategori"].calibrated is True
        assert report.targets["urgensi"].loaded is True
        assert report.targets["urgensi"].classes_count == 4
        assert report.targets["urgensi"].calibrated is True
        assert report.targets["unit_tujuan"].loaded is True
        assert report.targets["unit_tujuan"].classes_count == 13
        assert report.targets["unit_tujuan"].calibrated is True

        sample_judul = "AC ruang kuliah gedung J lantai 2 rusak dan bocor"
        sample_isi = (
            "Sudah tiga hari AC di ruang kuliah J.2.1 mati dan air menetes ke meja mahasiswa "
            "sehingga mengganggu proses perkuliahan."
        )
        outcome = registry.predict(sample_judul, sample_isi)
        assert outcome.status_inferensi == StatusInferensiML.BERHASIL
        assert outcome.kategori_label in CANONICAL_CATEGORY_NAMES
        assert outcome.urgensi is not None and outcome.urgensi.value in CANONICAL_URGENCY_LABELS
        assert outcome.unit_tujuan in CANONICAL_TARGET_UNIT_SET
        assert outcome.prob_kategori is not None and 0.0 <= outcome.prob_kategori <= 1.0
        assert outcome.prob_urgensi is not None and 0.0 <= outcome.prob_urgensi <= 1.0
        assert outcome.prob_unit_tujuan is not None and 0.0 <= outcome.prob_unit_tujuan <= 1.0

        # Parity check against raw serialized sklearn Pipeline (no training-serving skew)
        raw_pipe = joblib.load(_PIPELINE_FILE)
        raw_pred = raw_pipe.predict([f"{sample_judul} {sample_isi}"])[0]
        assert outcome.kategori_label == str(raw_pred[0])
        assert outcome.urgensi.value == str(raw_pred[1])
        assert outcome.unit_tujuan == str(raw_pred[2])

        # Inline PII anonymization before vectorization: predictions and token count must be invariant to inline PII
        pii_outcome = registry.predict(
            f"{sample_judul} L200230099",
            f"{sample_isi} l200230099@student.ums.ac.id 0812-3456-7890 https://example.com/foto 3311012345678901",
        )
        assert pii_outcome.status_inferensi == StatusInferensiML.BERHASIL
        assert pii_outcome.kategori_label == outcome.kategori_label
        assert pii_outcome.urgensi == outcome.urgensi
        assert pii_outcome.unit_tujuan == outcome.unit_tujuan
        assert pii_outcome.prob_kategori == outcome.prob_kategori
        assert pii_outcome.prob_urgensi == outcome.prob_urgensi
        assert pii_outcome.prob_unit_tujuan == outcome.prob_unit_tujuan
        assert pii_outcome.preprocessed_token_count == outcome.preprocessed_token_count

        # Text containing ONLY inline PII becomes empty after anonymization -> graceful GAGAL
        pii_only_out = registry.predict(
            "L200230099",
            "l200230099@student.ums.ac.id +62 812-3456-7890 https://ums.ac.id",
        )
        assert pii_only_out.status_inferensi == StatusInferensiML.GAGAL
        assert pii_only_out.failure_reason == "EMPTY_PREPROCESSED_TEXT"

        # Empty / whitespace / punctuation-only input handled gracefully without fallback labels
        for bad_judul, bad_isi in (("", ""), ("   ", "   "), ("!!! ???", "--- ..."), (None, None)):
            empty_out = registry.predict(bad_judul, bad_isi)
            assert empty_out.status_inferensi == StatusInferensiML.GAGAL
            assert empty_out.kategori_label is None
            assert empty_out.urgensi is None
            assert empty_out.unit_tujuan is None
            assert empty_out.prob_kategori is None
            assert empty_out.prob_urgensi is None
            assert empty_out.prob_unit_tujuan is None
            assert empty_out.failure_reason == "EMPTY_PREPROCESSED_TEXT"
    finally:
        registry.unload()


@pytest.mark.unit
def test_artifact_loader_handles_missing_and_incompatible_pipeline_cleanly(tmp_path: Path) -> None:
    """Missing, corrupt, or non-LinearSVC pipelines degrade gracefully to UNAVAILABLE."""
    # 1. Missing pipeline path
    missing_paths = ArtifactPaths(
        artifacts_dir=tmp_path,
        manifest_path=tmp_path / "manifest.json",
        tfidf_path=tmp_path / "tfidf.joblib",
        category_model_path=tmp_path / "cat.joblib",
        priority_model_path=tmp_path / "urg.joblib",
        target_unit_model_path=tmp_path / "unit.joblib",
        pipeline_path=tmp_path / "does_not_exist.joblib",
        enable_target_unit=True,
    )
    rep_missing = ArtifactLoader.load(missing_paths)
    assert rep_missing.state == ModelLoadState.UNAVAILABLE
    assert rep_missing.error_code == "ARTIFACT_MISSING"

    # 2. Corrupt joblib file
    corrupt_file = tmp_path / "corrupt.joblib"
    corrupt_file.write_bytes(b"not-a-valid-joblib-payload")
    corrupt_paths = ArtifactPaths(
        artifacts_dir=tmp_path,
        manifest_path=tmp_path / "manifest.json",
        tfidf_path=tmp_path / "tfidf.joblib",
        category_model_path=tmp_path / "cat.joblib",
        priority_model_path=tmp_path / "urg.joblib",
        target_unit_model_path=tmp_path / "unit.joblib",
        pipeline_path=corrupt_file,
        enable_target_unit=True,
    )
    rep_corrupt = ArtifactLoader.load(corrupt_paths)
    assert rep_corrupt.state == ModelLoadState.UNAVAILABLE
    assert rep_corrupt.error_code == "ARTIFACT_DESERIALIZATION_ERROR"

    # 3. Non-LinearSVC MultiOutput Pipeline rejected strictly
    bad_pipe = Pipeline(
        [
            ("tfidf", TfidfVectorizer()),
            ("clf", MultiOutputClassifier(LogisticRegression())),
        ]
    )
    bad_pipe.fit(
        ["fasilitas rusak gedung", "uang kuliah tunggal ukt", "jaringan wifi putus"],
        [
            ["Fasilitas & Infrastruktur Kampus", "Tinggi", "Direktorat Aset, Sarana, dan Prasarana"],
            ["Keuangan & Biaya Pendidikan", "Sedang", "Direktorat Keuangan"],
            ["Teknologi Informasi & Jaringan", "Rendah", "Direktorat Sistem dan Teknologi Informasi"],
        ],
    )
    bad_pipe_file = tmp_path / "logreg_pipeline.joblib"
    joblib.dump(bad_pipe, bad_pipe_file)
    bad_paths = ArtifactPaths(
        artifacts_dir=tmp_path,
        manifest_path=tmp_path / "manifest.json",
        tfidf_path=tmp_path / "tfidf.joblib",
        category_model_path=tmp_path / "cat.joblib",
        priority_model_path=tmp_path / "urg.joblib",
        target_unit_model_path=tmp_path / "unit.joblib",
        pipeline_path=bad_pipe_file,
        enable_target_unit=True,
    )
    rep_bad = ArtifactLoader.load(bad_paths)
    assert rep_bad.state == ModelLoadState.UNAVAILABLE
    assert rep_bad.error_code == "NO_ACTIVE_CLASSIFIER"
    assert rep_bad.targets["kategori"].error_code == "ESTIMATOR_TYPE_INVALID"


@pytest.mark.unit
def test_unified_pipeline_manifest_security_and_checksum_enforcement(tmp_path: Path) -> None:
    """Unified manifest verifies SHA-256, rejects tampering/traversal/missing-checksum/sklearn-mismatch safely."""
    manifest_src = settings.ML_ARTIFACTS_DIR / "manifest.json"
    assert manifest_src.is_file()
    raw_manifest = json.loads(manifest_src.read_text(encoding="utf-8"))

    # Copy active pipeline into isolated tmp_path for safe tamper testing
    bundle_dir = tmp_path / "unified_bundle"
    model_dir = bundle_dir / "model_result"
    model_dir.mkdir(parents=True)
    copied_pipe = model_dir / "pipeline_aspirasi_ums.joblib"
    shutil.copy2(_PIPELINE_FILE, copied_pipe)
    manifest_file = bundle_dir / "manifest.json"

    def _load_tmp(verify_checksums: bool = True):
        return ArtifactLoader.load(
            ArtifactPaths(
                artifacts_dir=bundle_dir,
                manifest_path=manifest_file,
                tfidf_path=bundle_dir / "tfidf.joblib",
                category_model_path=bundle_dir / "cat.joblib",
                priority_model_path=bundle_dir / "urg.joblib",
                target_unit_model_path=bundle_dir / "unit.joblib",
                pipeline_path=copied_pipe,
                enable_target_unit=True,
                verify_checksums=verify_checksums,
            )
        )

    # 1. Valid manifest loads READY
    manifest_file.write_text(json.dumps(raw_manifest), encoding="utf-8")
    ok_rep = _load_tmp(verify_checksums=True)
    assert ok_rep.state == ModelLoadState.READY
    assert ok_rep.manifest_present is True

    # 2. Checksum mismatch -> UNAVAILABLE (CHECKSUM_MISMATCH)
    bad_sha = json.loads(json.dumps(raw_manifest))
    bad_sha["pipeline"]["sha256"] = "0" * 64
    manifest_file.write_text(json.dumps(bad_sha), encoding="utf-8")
    rep_sha = _load_tmp(verify_checksums=True)
    assert rep_sha.state == ModelLoadState.UNAVAILABLE
    assert rep_sha.error_code == "CHECKSUM_MISMATCH"

    # 3. Missing checksum while verify_checksums=True -> UNAVAILABLE (CHECKSUM_MISSING)
    no_sha = json.loads(json.dumps(raw_manifest))
    no_sha["pipeline"]["sha256"] = None
    manifest_file.write_text(json.dumps(no_sha), encoding="utf-8")
    rep_nosha = _load_tmp(verify_checksums=True)
    assert rep_nosha.state == ModelLoadState.UNAVAILABLE
    assert rep_nosha.error_code == "CHECKSUM_MISSING"

    # 4. Path traversal -> UNAVAILABLE (UNSAFE_ARTIFACT_PATH)
    trav = json.loads(json.dumps(raw_manifest))
    trav["pipeline"]["artifact_file"] = "../outside.joblib"
    manifest_file.write_text(json.dumps(trav), encoding="utf-8")
    rep_trav = _load_tmp(verify_checksums=True)
    assert rep_trav.state == ModelLoadState.UNAVAILABLE
    assert rep_trav.error_code == "UNSAFE_ARTIFACT_PATH"

    # 5. Incompatible sklearn version -> UNAVAILABLE (SKLEARN_VERSION_INCOMPATIBLE)
    bad_sk = json.loads(json.dumps(raw_manifest))
    bad_sk["compatible_sklearn_versions"] = ["0.99.*"]
    manifest_file.write_text(json.dumps(bad_sk), encoding="utf-8")
    rep_sk = _load_tmp(verify_checksums=True)
    assert rep_sk.state == ModelLoadState.UNAVAILABLE
    assert rep_sk.error_code == "SKLEARN_VERSION_INCOMPATIBLE"

    # 6. Class mismatch on target -> DEGRADED (kategori rejected, other heads still safe)
    bad_cls = json.loads(json.dumps(raw_manifest))
    bad_cls["targets"]["kategori"]["classes"] = ["Kelas A", "Kelas B"]
    manifest_file.write_text(json.dumps(bad_cls), encoding="utf-8")
    rep_cls = _load_tmp(verify_checksums=True)
    assert rep_cls.state == ModelLoadState.DEGRADED
    assert rep_cls.targets["kategori"].loaded is False
    assert rep_cls.targets["kategori"].error_code == "MANIFEST_CLASSES_MISMATCH"

    # 7. Corrupt manifest JSON -> UNAVAILABLE (MANIFEST_INVALID)
    manifest_file.write_text("{corrupt-json", encoding="utf-8")
    rep_corrupt = _load_tmp(verify_checksums=True)
    assert rep_corrupt.state == ModelLoadState.UNAVAILABLE
    assert rep_corrupt.error_code == "MANIFEST_INVALID"


# ===========================================================================
# 2. Integration & API Tests — End-to-End Pipeline + HITL + Workflow
# ===========================================================================


@pytest.mark.integration
def test_end_to_end_final_pipeline_submit_hitl_correction_and_case_promotion(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """End-to-end flow: submit -> 3-target + prob_* persistence -> HITL correction -> workflow promotion."""
    _reset_limiter()
    _cleanup_ml_test_rows(isolated_test_db)
    app = _build_test_app(isolated_test_db)

    try:
        with TestClient(app) as client:
            # 0. Verify startup loaded the real experiment pipeline
            assert default_model_registry.state == ModelLoadState.READY

            # Verify legacy public target-units route removed (404) & internal route requires auth (401)
            assert client.get("/api/v1/meta/target-units").status_code == 404
            assert client.get("/api/v1/dashboard/meta/target-units").status_code == 401

            # Verify canonical 9 categories public endpoint
            r_cats = client.get("/api/v1/meta/categories")
            assert r_cats.status_code == 200
            cats = r_cats.json()["categories"]
            assert [c["nama"] for c in cats] == list(CANONICAL_CATEGORY_NAMES)
            cat_by_name = {c["nama"]: c["id"] for c in cats}

            # 1. Student submits aspiration -> 3-model classification persists to prediksi_ml
            r_sub = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Gangguan jaringan Wi-Fi kampus dan error portal SIA saat KRS",
                    "isi": (
                        "Sejak pagi jaringan Wi-Fi di gedung kuliah terputus dan portal MyKRS "
                        "tidak dapat diakses oleh mahasiswa saat pengisian KRS."
                    ),
                    "is_anonymous": True,
                    "captcha_token": "valid-token",
                },
            )
            assert r_sub.status_code == 201, r_sub.text
            sub_body = r_sub.json()
            assert sub_body["ml_status"] == "berhasil"
            asp_id = sub_body["id"]

            # 2. Koordinator inspects classification overview & internal target-units endpoint
            csrf = _login_and_csrf(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers = _csrf_headers(csrf)

            r_units = client.get("/api/v1/dashboard/meta/target-units")
            assert r_units.status_code == 200
            unit_names = [u["nama"] for u in r_units.json()["target_units"]]
            assert tuple(unit_names) == CANONICAL_TARGET_UNITS
            assert len(unit_names) == 13

            r_cls = client.get(f"/api/v1/dashboard/aspirations/{asp_id}/classification")
            assert r_cls.status_code == 200, r_cls.text
            cls_body = r_cls.json()
            pred = cls_body["prediksi_ml_terbaru"]
            assert pred is not None
            assert pred["status_inferensi"] == "berhasil"
            assert pred["status_validasi"] == "pending"
            assert pred["prediksi_kategori_nama"] in CANONICAL_CATEGORY_NAMES
            assert pred["prediksi_urgensi"] in CANONICAL_URGENCY_LABELS
            assert pred["prediksi_unit_tujuan"] in CANONICAL_TARGET_UNIT_SET
            assert pred["prob_kategori"] is not None and 0.0 <= pred["prob_kategori"] <= 1.0
            assert pred["prob_urgensi"] is not None and 0.0 <= pred["prob_urgensi"] <= 1.0
            assert pred["prob_unit_tujuan"] is not None and 0.0 <= pred["prob_unit_tujuan"] <= 1.0
            assert cls_body["current_classification"]["kategori_id"] is None
            assert cls_body["current_classification"]["unit_tujuan"] is None
            assert cls_body["current_classification"]["is_human_validated"] is False
            assert cls_body["model_readiness"]["state"] == "ready"
            assert cls_body["model_readiness"]["checksum_verified"] is True
            assert cls_body["model_readiness"]["sklearn_compatible"] is True
            assert cls_body["model_readiness"]["bundle_format"] == "unified_pipeline"
            assert cls_body["model_readiness"]["preprocessing_mode"] == "experiment_raw"
            assert cls_body["model_readiness"]["checked_at"] is not None

            initial_pred_cat_id = pred["prediksi_kategori_id"]
            initial_pred_urg = pred["prediksi_urgensi"]
            initial_pred_unit = pred["prediksi_unit_tujuan"]

            # 3. Invalid target unit on HITL validate -> 422 INVALID_TARGET_UNIT
            r_bad_unit = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "corrected",
                    "final_kategori_id": cat_by_name["Akademik & Pembelajaran"],
                    "final_urgensi": "Tinggi",
                    "final_unit_tujuan": "Unit Fiktif Tidak Resmi",
                },
            )
            assert r_bad_unit.status_code == 422
            assert r_bad_unit.json()["code"] == "INVALID_TARGET_UNIT"

            # 4. Koordinator approves initial 3-target ML recommendation
            r_app = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "approved",
                    "catatan": "Rekomendasi awal ketiga model sesuai.",
                },
            )
            assert r_app.status_code == 200, r_app.text
            app_body = r_app.json()
            assert app_body["current_classification"]["kategori_id"] == initial_pred_cat_id
            assert app_body["current_classification"]["urgensi"] == initial_pred_urg
            assert app_body["current_classification"]["unit_tujuan"] == initial_pred_unit
            assert app_body["validation"]["final_unit_tujuan"] == initial_pred_unit
            assert app_body["validation"]["validator"]["id"] >= 1

            # 5. Koordinator corrects kategori, urgensi, and unit_tujuan -> initial prediction remains immutable
            corrected_cat_id = cat_by_name["Akademik & Pembelajaran"]
            corrected_unit = "Direktorat Akademik dan Admisi"
            r_corr = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                headers=headers,
                json={
                    "keputusan": "corrected",
                    "final_kategori_id": corrected_cat_id,
                    "final_urgensi": "Kritis",
                    "final_unit_tujuan": corrected_unit,
                    "catatan": "Koreksi ke Direktorat Akademik dan Admisi karena mendesak penutupan KRS.",
                },
            )
            assert r_corr.status_code == 200, r_corr.text
            corr_body = r_corr.json()
            assert corr_body["current_classification"]["kategori_id"] == corrected_cat_id
            assert corr_body["current_classification"]["urgensi"] == "Kritis"
            assert corr_body["current_classification"]["unit_tujuan"] == corrected_unit
            # Initial ML recommendation in prediksi_ml MUST NOT be overwritten
            assert corr_body["prediksi_ml_terbaru"]["prediksi_kategori_id"] == initial_pred_cat_id
            assert corr_body["prediksi_ml_terbaru"]["prediksi_urgensi"] == initial_pred_urg
            assert corr_body["prediksi_ml_terbaru"]["prediksi_unit_tujuan"] == initial_pred_unit
            assert corr_body["prediksi_ml_terbaru"]["status_validasi"] == "corrected"
            assert len(corr_body["riwayat_validasi_klasifikasi"]) == 2

            # 6. Promote aspiration to operational case and verify unit_tujuan flows into workflow
            r_prom = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/promote",
                headers=headers,
                json={"catatan": "Dipromosikan ke kasus aktif dengan unit tujuan terverifikasi."},
            )
            assert r_prom.status_code == 200, r_prom.text
            prom_item = r_prom.json()["item"]
            assert prom_item["kategori_id"] == corrected_cat_id
            assert prom_item["urgensi"] == "Kritis"
            assert prom_item["unit_tujuan"] == corrected_unit

            r_case = client.get(f"/api/v1/dashboard/cases/{asp_id}")
            assert r_case.status_code == 200
            assert r_case.json()["item"]["unit_tujuan"] == corrected_unit

        # Verify persisted DB state directly
        async def _verify_db(session: AsyncSession) -> None:
            asp = (await session.execute(select(Aspirasi).where(Aspirasi.id == asp_id))).scalar_one()
            assert asp.kategori_id == corrected_cat_id
            assert asp.urgensi == UrgensiAspirasi.KRITIS
            assert asp.unit_tujuan == corrected_unit

            pred_row = (
                await session.execute(select(PrediksiML).where(PrediksiML.aspirasi_id == asp_id))
            ).scalar_one()
            assert pred_row.prediksi_kategori_id == initial_pred_cat_id
            assert pred_row.prediksi_urgensi.value == initial_pred_urg
            assert pred_row.prediksi_unit_tujuan == initial_pred_unit
            assert pred_row.status_validasi == StatusValidasiML.CORRECTED
            assert pred_row.prob_kategori is not None
            assert pred_row.prob_urgensi is not None
            assert pred_row.prob_unit_tujuan is not None

        isolated_test_db.run_sync(_verify_db)
    finally:
        default_model_registry.unload()
        _cleanup_ml_test_rows(isolated_test_db)


@pytest.mark.integration
def test_manifest_checksum_failure_never_blocks_startup_or_aspiration_submission(
    isolated_test_db: TestDatabaseContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tampered manifest/artifact degrades ML gracefully to UNAVAILABLE without failing startup or POST submit."""
    _reset_limiter()
    _cleanup_ml_test_rows(isolated_test_db)

    bad_manifest = tmp_path / "manifest.json"
    raw_manifest = json.loads(
        (settings.ML_ARTIFACTS_DIR / "manifest.json").read_text(encoding="utf-8")
    )
    raw_manifest["pipeline"]["artifact_file"] = "model_result/pipeline_aspirasi_ums.joblib"
    raw_manifest["pipeline"]["sha256"] = "f" * 64
    model_dir = tmp_path / "model_result"
    model_dir.mkdir(parents=True)
    shutil.copy2(_PIPELINE_FILE, model_dir / "pipeline_aspirasi_ums.joblib")
    bad_manifest.write_text(json.dumps(raw_manifest), encoding="utf-8")

    monkeypatch.setattr(settings, "ML_MANIFEST_PATH", str(bad_manifest))
    monkeypatch.setattr(settings, "ML_VERIFY_CHECKSUMS", True)

    app = _build_test_app(isolated_test_db)
    try:
        with TestClient(app) as client:
            # Startup succeeds non-blocking even though checksum failed
            assert default_model_registry.state == ModelLoadState.UNAVAILABLE
            assert default_model_registry.report.error_code == "CHECKSUM_MISMATCH"

            r_sub = client.post(
                "/api/v1/public/aspirations",
                json={
                    "judul": "Wi-Fi perpustakaan lambat saat jam kuliah",
                    "isi": "Koneksi Wi-Fi sering terputus di ruang baca lantai 2.",
                    "is_anonymous": True,
                    "captcha_token": "valid-token",
                },
            )
            assert r_sub.status_code == 201, r_sub.text
            body = r_sub.json()
            assert body["ml_status"] == "gagal"
            asp_id = body["id"]

        async def _verify_db(session: AsyncSession) -> None:
            asp = (await session.execute(select(Aspirasi).where(Aspirasi.id == asp_id))).scalar_one()
            assert asp.kategori_id is None
            pred = (
                await session.execute(select(PrediksiML).where(PrediksiML.aspirasi_id == asp_id))
            ).scalar_one()
            assert pred.status_inferensi == StatusInferensiML.GAGAL
            assert pred.pesan_error_ringkas == "CHECKSUM_MISMATCH"

        isolated_test_db.run_sync(_verify_db)
    finally:
        default_model_registry.unload()
        _cleanup_ml_test_rows(isolated_test_db)
