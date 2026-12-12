"""Phase 2.2.0 Wave 4.5.1 tests: Linear SVM + TF-IDF pipeline foundation, preprocessing & artifact loader.

NOTE: Mechanical toy fixtures created inside pytest `tmp_path` exist ONLY to verify binary
serialization, checksum verification, type guards, and inference mechanics. They are NEVER saved
to `ml/` or `data/` and are NOT a research dataset (O-01 & O-02 remain OPEN).
"""

from dataclasses import fields as dataclass_fields
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
import joblib
import pytest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.svm import LinearSVC

from app.core.logging import setup_logging
from app.main import create_app
from app.modules.aspirations.models import UrgensiAspirasi
from app.modules.classification.experiments.exporter import save_artifact_bundle
from app.modules.classification.ml.loader import (
    ArtifactLoader,
    ArtifactPaths,
    ArtifactValidationError,
    ModelArtifactManifest,
    ModelLoadState,
    validate_linear_svm_estimator,
    validate_tfidf_vectorizer,
)
from app.modules.classification.models import StatusInferensiML
from app.modules.classification.ml.predictor import PredictionOutcome
from app.modules.classification.ml.pipeline import (
    LinearSvmPipeline,
    ModelRegistry,
    default_model_registry,
)
from app.modules.classification.ml.preprocessing import (
    IndonesianTextPreprocessor,
    PreprocessingConfig,
    combine_aspiration_text,
)


def _build_ephemeral_smoke_estimators(
    *,
    use_stemming: bool = False,
) -> tuple[PreprocessingConfig, TfidfVectorizer, LinearSVC, LinearSVC, LinearSVC]:
    """Build tiny mechanical sklearn estimators purely for serialization/loader unit verification."""
    cfg = PreprocessingConfig(use_stemming=use_stemming)
    prep = IndonesianTextPreprocessor(cfg)

    # Purely mechanical token groups (not a UMS research dataset)
    corpus = prep.preprocess_batch(
        [
            "tokenalpha lampu ruang kelas rusak padam",
            "tokenalpha kursi meja proyektor rusak gedung",
            "tokenbeta pembayaran administrasi biaya jadwal",
            "tokenbeta surat berkas layanan daring sistem",
            "tokengamma darurat bahaya keamanan segera",
            "tokengamma ancaman kecelakaan darurat segera",
        ]
    )
    y_cat = ["KELAS_A", "KELAS_A", "KELAS_B", "KELAS_B", "KELAS_C", "KELAS_C"]
    y_urg = [
        UrgensiAspirasi.SEDANG.value,
        UrgensiAspirasi.RENDAH.value,
        UrgensiAspirasi.SEDANG.value,
        UrgensiAspirasi.RENDAH.value,
        UrgensiAspirasi.KRITIS.value,
        UrgensiAspirasi.TINGGI.value,
    ]
    y_unit = ["UNIT_1", "UNIT_1", "UNIT_2", "UNIT_2", "UNIT_3", "UNIT_3"]

    vec = TfidfVectorizer()
    X = vec.fit_transform(corpus)

    cat_clf = LinearSVC(random_state=42)
    cat_clf.fit(X, y_cat)

    urg_clf = LinearSVC(random_state=42)
    urg_clf.fit(X, y_urg)

    unit_clf = LinearSVC(random_state=42)
    unit_clf.fit(X, y_unit)

    return cfg, vec, cat_clf, urg_clf, unit_clf


def _paths_for_dir(
    root: Path,
    *,
    enable_target_unit: bool = False,
    verify_checksums: bool = True,
) -> ArtifactPaths:
    return ArtifactPaths(
        artifacts_dir=root,
        manifest_path=root / "manifest.json",
        tfidf_path=root / "tfidf_vectorizer.joblib",
        category_model_path=root / "svm_kategori.joblib",
        priority_model_path=root / "svm_prioritas.joblib",
        target_unit_model_path=root / "svm_unit_tujuan.joblib",
        enable_target_unit=enable_target_unit,
        verify_checksums=verify_checksums,
    )


# ===========================================================================
# 1. Deterministic Indonesian Text Preprocessing
# ===========================================================================


@pytest.mark.unit
def test_wave451_indonesian_preprocessing_determinism_privacy_and_stemming() -> None:
    """Verify offline PySastrawi preprocessing: normalization, email/URL scrub, stopwords, stemming."""
    cfg_default = PreprocessingConfig()
    prep = IndonesianTextPreprocessor(cfg_default)

    raw_title = "Lampu Koridor RUSAK!! 2026"
    raw_body = (
        "Silakan cek https://example.com dan hubungi l200230099@student.ums.ac.id "
        "karena perbaikan penerangan yang sangat mengganggu perkuliahan."
    )

    out1 = prep.preprocess_aspiration(raw_title, raw_body)
    out2 = prep.preprocess_aspiration(raw_title, raw_body)
    assert out1 == out2
    assert out1 != ""
    # Privacy & noise scrubbing
    assert "http" not in out1
    assert "example" not in out1
    assert "l200230099" not in out1
    assert "student" not in out1
    assert "2026" not in out1
    # Stemming verified offline via PySastrawi (penerangan->terang, mengganggu->ganggu, perkuliahan->kuliah)
    tokens = out1.split()
    assert "terang" in tokens
    assert "ganggu" in tokens
    assert "kuliah" in tokens
    assert "hubung" in tokens
    assert "lampu" in tokens
    assert "yang" not in tokens
    assert "karena" not in tokens

    # Non-stemming config preserves surface forms deterministically
    prep_nostem = IndonesianTextPreprocessor(PreprocessingConfig(use_stemming=False))
    out_nostem = prep_nostem.preprocess_aspiration(raw_title, raw_body)
    assert "penerangan" in out_nostem.split()
    assert "perkuliahan" in out_nostem.split()

    # Empty / punctuation-only / URL-only text cleanly yields ""
    assert prep.preprocess_text("   !!! 12345 https://ums.ac.id a@b.com ") == ""
    assert prep.preprocess_text(None) == ""

    # Title repeat & fingerprint sensitivity
    combined_2x = combine_aspiration_text("Judul", "Isi", title_repeat=2)
    assert combined_2x == "Judul Judul Isi"
    cfg_nostem = PreprocessingConfig(use_stemming=False)
    assert cfg_default.fingerprint() != cfg_nostem.fingerprint()
    assert PreprocessingConfig.from_dict(cfg_default.to_dict()).fingerprint() == cfg_default.fingerprint()


# ===========================================================================
# 2. Artifact Bundle Save/Load, Manifest Contract & Discrete Inference
# ===========================================================================


@pytest.mark.unit
def test_wave451_artifact_bundle_save_load_manifest_and_discrete_inference(
    tmp_path: Path,
) -> None:
    """Verify bundle serialization, SHA-256 manifest load, discrete predictions, and zero confidence."""
    cfg, vec, cat_clf, urg_clf, _ = _build_ephemeral_smoke_estimators(use_stemming=False)

    manifest = save_artifact_bundle(
        tmp_path,
        model_version="svm-tfidf-smoke-v1",
        vectorizer=vec,
        preprocessing_config=cfg,
        category_model=cat_clf,
        priority_model=urg_clf,
        target_unit_model=None,
    )
    assert manifest.algorithm == "linear_svm_tfidf"
    assert manifest.confidence_score_enabled is False
    assert manifest.targets.kategori.enabled is True
    assert manifest.targets.urgensi.enabled is True
    assert manifest.targets.unit_tujuan.enabled is False
    assert manifest.dependencies.pysastrawi_installed is True
    assert (tmp_path / "manifest.json").is_file()

    # Verify zero fabricated confidence/score fields exist on PredictionOutcome; uncalibrated LinearSVC yields None probs
    outcome_field_names = {f.name for f in dataclass_fields(PredictionOutcome)}
    for forbidden in ("confidence", "confidence_score", "score", "scores"):
        assert forbidden not in outcome_field_names

    # Load into ModelRegistry
    registry = ModelRegistry()
    report = registry.load(_paths_for_dir(tmp_path, enable_target_unit=False))
    assert report.state == ModelLoadState.READY
    assert report.manifest_present is True
    assert report.vectorizer_loaded is True
    assert report.model_version == "svm-tfidf-smoke-v1"
    assert report.targets["kategori"].loaded is True
    assert report.targets["urgensi"].loaded is True
    assert report.targets["unit_tujuan"].loaded is False
    assert report.targets["unit_tujuan"].error_code == "TARGET_DISABLED_OPEN_O02"
    assert registry.is_available is True

    # Discrete inference succeeds with canonical urgency & unit_tujuan=None
    outcome = registry.predict("tokenalpha lampu rusak", "proyektor ruang kelas padam")
    assert outcome.status_inferensi == StatusInferensiML.BERHASIL
    assert outcome.kategori_label == "KELAS_A"
    assert isinstance(outcome.urgensi, UrgensiAspirasi)
    assert outcome.unit_tujuan is None
    assert outcome.model_version == "svm-tfidf-smoke-v1"
    assert outcome.preprocessed_token_count > 0
    assert outcome.failure_reason is None

    # Empty preprocessed text returns graceful GAGAL (no invented fallback)
    empty_outcome = registry.predict("12345 !!!", "??? ###")
    assert empty_outcome.status_inferensi == StatusInferensiML.GAGAL
    assert empty_outcome.kategori_label is None
    assert empty_outcome.urgensi is None
    assert empty_outcome.unit_tujuan is None
    assert empty_outcome.failure_reason == "EMPTY_PREPROCESSED_TEXT"

    # Diagnostic snapshot is clean and serializable
    snap = registry.status_snapshot()
    assert snap["state"] == "ready"
    assert snap["targets"]["kategori"]["loaded"] is True
    assert snap["targets"]["unit_tujuan"]["loaded"] is False


# ===========================================================================
# 3. Strict Validation: Types, Checksums, Traversal, Dimensions & Manifest
# ===========================================================================


@pytest.mark.unit
def test_wave451_artifact_validation_rejects_bad_types_checksum_traversal_and_dim_mismatch(
    tmp_path: Path,
) -> None:
    """Verify loader rejects non-LinearSVC, checksum tampering, path traversal, dim mismatch, and confidence."""
    cfg, vec, cat_clf, urg_clf, _ = _build_ephemeral_smoke_estimators(use_stemming=False)

    # 1. Direct validator guards: non-TfidfVectorizer & non-LinearSVC rejected
    with pytest.raises(ArtifactValidationError) as exc_vec:
        validate_tfidf_vectorizer({"not": "a_vectorizer"})
    assert exc_vec.value.code == "ESTIMATOR_TYPE_INVALID"

    with pytest.raises(ArtifactValidationError) as exc_unfitted:
        validate_tfidf_vectorizer(TfidfVectorizer())
    assert exc_unfitted.value.code == "ESTIMATOR_NOT_FITTED"

    log_reg = LogisticRegression().fit(
        vec.transform(["tokenalpha", "tokenbeta"]),
        ["A", "B"],
    )
    with pytest.raises(ArtifactValidationError) as exc_clf:
        validate_linear_svm_estimator(
            log_reg,
            expected_n_features=len(vec.vocabulary_),
            target_name="kategori",
        )
    assert exc_clf.value.code == "ESTIMATOR_TYPE_INVALID"

    # Dimension mismatch rejected
    with pytest.raises(ArtifactValidationError) as exc_dim:
        validate_linear_svm_estimator(
            cat_clf,
            expected_n_features=len(vec.vocabulary_) + 5,
            target_name="kategori",
        )
    assert exc_dim.value.code == "FEATURE_DIMENSION_MISMATCH"

    # Invalid urgency label rejected
    with pytest.raises(ArtifactValidationError) as exc_urg:
        validate_linear_svm_estimator(
            cat_clf,
            expected_n_features=len(vec.vocabulary_),
            target_name="urgensi",
            allowed_classes=frozenset(m.value for m in UrgensiAspirasi),
        )
    assert exc_urg.value.code == "INVALID_CLASS_LABELS"

    # 2. Tampered category checksum -> DEGRADED (urgensi still loads safely)
    bundle_dir = tmp_path / "tamper_case"
    save_artifact_bundle(
        bundle_dir,
        model_version="svm-tamper-v1",
        vectorizer=vec,
        preprocessing_config=cfg,
        category_model=cat_clf,
        priority_model=urg_clf,
    )
    cat_file = bundle_dir / "svm_kategori.joblib"
    cat_file.write_bytes(cat_file.read_bytes() + b"\x00")
    rep_tamper = ArtifactLoader.load(_paths_for_dir(bundle_dir, verify_checksums=True))
    assert rep_tamper.state == ModelLoadState.DEGRADED
    assert rep_tamper.targets["kategori"].loaded is False
    assert rep_tamper.targets["kategori"].error_code == "CHECKSUM_MISMATCH"
    assert rep_tamper.targets["urgensi"].loaded is True

    # 3. Manifest rejecting confidence_score_enabled=True, non-SVM algorithm, & fingerprint tamper
    raw_manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    bad_conf = dict(raw_manifest, confidence_score_enabled=True)
    with pytest.raises(Exception):
        ModelArtifactManifest.model_validate(bad_conf)

    bad_algo = dict(raw_manifest, algorithm="bert_transformer")
    with pytest.raises(Exception):
        ModelArtifactManifest.model_validate(bad_algo)

    bad_fp = json.loads(json.dumps(raw_manifest))
    bad_fp["preprocessing"]["use_stemming"] = not bad_fp["preprocessing"]["use_stemming"]
    with pytest.raises(Exception):
        ModelArtifactManifest.model_validate(bad_fp)

    # 4. Path traversal inside manifest.json -> UNSAFE_ARTIFACT_PATH
    trav_dir = tmp_path / "traversal_case"
    trav_dir.mkdir()
    trav_manifest = json.loads(json.dumps(raw_manifest))
    trav_manifest["vectorizer"]["artifact_file"] = "../outside.joblib"
    (trav_dir / "manifest.json").write_text(json.dumps(trav_manifest), encoding="utf-8")
    rep_trav = ArtifactLoader.load(_paths_for_dir(trav_dir))
    assert rep_trav.state == ModelLoadState.UNAVAILABLE
    assert rep_trav.error_code == "UNSAFE_ARTIFACT_PATH"

    # 5. Fallback loader without manifest.json also enforces strict LinearSVC type validation
    no_man_dir = tmp_path / "no_manifest_case"
    no_man_dir.mkdir()
    joblib.dump(vec, no_man_dir / "tfidf_vectorizer.joblib")
    joblib.dump(log_reg, no_man_dir / "svm_kategori.joblib")  # wrong type
    joblib.dump(urg_clf, no_man_dir / "svm_prioritas.joblib")  # valid LinearSVC
    rep_fb = ArtifactLoader.load(_paths_for_dir(no_man_dir))
    assert rep_fb.manifest_present is False
    assert rep_fb.state == ModelLoadState.DEGRADED
    assert rep_fb.targets["kategori"].error_code == "ESTIMATOR_TYPE_INVALID"
    assert rep_fb.targets["urgensi"].loaded is True


# ===========================================================================
# 4. Graceful Degradation, O-02 Gating, Privacy Logs & Lifespan Integration
# ===========================================================================


@pytest.mark.unit
def test_wave451_graceful_degradation_o02_gating_privacy_logs_and_lifespan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify missing artifacts never block startup, O-02 unit_tujuan stays gated, and logs hide raw text."""
    # 1. Missing artifacts directory -> UNAVAILABLE, predict() returns GAGAL without fallback labels
    empty_dir = tmp_path / "empty_ml"
    empty_dir.mkdir()
    reg = ModelRegistry()
    rep_empty = reg.load(_paths_for_dir(empty_dir))
    assert rep_empty.state == ModelLoadState.UNAVAILABLE
    assert rep_empty.error_code == "ARTIFACT_MISSING"
    assert reg.is_available is False

    fail_out = reg.predict("Judul rahasia", "Isi aspirasi sensitif mahasiswa")
    assert fail_out.status_inferensi == StatusInferensiML.GAGAL
    assert fail_out.kategori_label is None
    assert fail_out.urgensi is None
    assert fail_out.unit_tujuan is None

    # 2. O-02 Gating: unit_tujuan stays disabled by default even if present in bundle
    cfg, vec, cat_clf, urg_clf, unit_clf = _build_ephemeral_smoke_estimators(use_stemming=False)
    full_dir = tmp_path / "full_with_unit"
    save_artifact_bundle(
        full_dir,
        model_version="svm-o02-gate-v1",
        vectorizer=vec,
        preprocessing_config=cfg,
        category_model=cat_clf,
        priority_model=urg_clf,
        target_unit_model=unit_clf,
    )
    reg_gated = ModelRegistry()
    rep_gated = reg_gated.load(_paths_for_dir(full_dir, enable_target_unit=False))
    assert rep_gated.state == ModelLoadState.READY
    assert rep_gated.targets["unit_tujuan"].loaded is False
    assert rep_gated.targets["unit_tujuan"].error_code == "TARGET_DISABLED_OPEN_O02"
    assert reg_gated.predict("tokenalpha lampu", "ruang kelas rusak").unit_tujuan is None

    # Explicitly enabling O-02 flag activates unit_tujuan target cleanly
    reg_enabled = ModelRegistry()
    rep_enabled = reg_enabled.load(_paths_for_dir(full_dir, enable_target_unit=True))
    assert rep_enabled.state == ModelLoadState.READY
    assert rep_enabled.targets["unit_tujuan"].loaded is True
    assert reg_enabled.predict("tokenalpha lampu", "ruang kelas rusak").unit_tujuan == "UNIT_1"

    # 3. Runtime exception inside predict() degrades gracefully & NEVER logs raw aspiration text
    def _boom(*_args, **_kwargs):
        raise RuntimeError("simulated_sklearn_failure")

    assert rep_gated.bundle is not None
    monkeypatch.setattr(rep_gated.bundle.vectorizer, "transform", _boom)
    pipe = LinearSvmPipeline(rep_gated.bundle)

    log_stream = io.StringIO()
    secret_title = "RAHASIA_JUDUL_PELAPOR_ANONIM_W451"
    secret_body = "RAHASIA_ISI_PELAPOR_l200999777@student.ums.ac.id"
    try:
        setup_logging(log_level="INFO", stream=log_stream)
        err_out = pipe.predict(secret_title, secret_body)
    finally:
        setup_logging()

    assert err_out.status_inferensi == StatusInferensiML.GAGAL
    assert err_out.failure_reason == "INFERENCE_EXCEPTION:RuntimeError"
    assert err_out.kategori_label is None
    emitted = log_stream.getvalue()
    assert secret_title not in emitted
    assert "RAHASIA_ISI_PELAPOR" not in emitted
    assert "l200999777" not in emitted

    # 4. FastAPI lifespan loads non-blocking and unloads cleanly on shutdown
    application = create_app()
    with TestClient(application) as client:
        assert default_model_registry.state == ModelLoadState.READY
        # OpenAPI route count matches active API surface (56 paths including /public/aspirations/{statistics,survey}, /dashboard, /reports, /advocacy & /admin/meta/target-units)
        assert len(application.openapi()["paths"]) == 56
        assert client.get("/health").status_code in {200, 503}
    assert default_model_registry.state == ModelLoadState.NOT_LOADED
