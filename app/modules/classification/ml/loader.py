"""Model artifact contract, manifest validation, integrity verification, and safe loader.

Enforces strict Linear SVM (`sklearn.svm.LinearSVC`) + TF-IDF (`TfidfVectorizer`) artifact typing
(supporting calibrated sigmoid wrapping via `CalibratedClassifierCV`), preprocessing fingerprint parity,
optional SHA-256 verification, calibrated probability output without raw `decision_function` scores (D-09),
and graceful non-blocking loading when trained artifacts are unavailable.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import enum
import hashlib
import importlib
import json
from pathlib import Path
import platform
from typing import Any, Dict, List, Literal, Optional, Tuple
import warnings

import joblib
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sklearn.calibration import CalibratedClassifierCV
from sklearn.exceptions import InconsistentVersionWarning
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.multioutput import MultiOutputClassifier
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC

from app.core.config import ROOT_DIR, settings
from app.core.logging import get_logger
from app.modules.classification.ml.constants import (
    CANONICAL_URGENCY_LABELS as _URGENCY_TUPLE,
)
from app.modules.classification.ml.preprocessing import (
    PREPROCESSING_PIPELINE_VERSION,
    PreprocessingConfig,
)

logger = get_logger(__name__)

ARTIFACT_SCHEMA_VERSION = "1.0"
CANONICAL_URGENCY_LABELS = frozenset(_URGENCY_TUPLE)


class ModelLoadState(str, enum.Enum):
    """Operational readiness state of the in-memory Linear SVM + TF-IDF artifact bundle."""

    NOT_LOADED = "not_loaded"
    READY = "ready"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


class ArtifactValidationError(ValueError):
    """Raised internally when a manifest or serialized model artifact fails contract checks."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ===========================================================================
# 1. Versioned Artifact Manifest Schemas (`ml/manifest.json`)
# ===========================================================================


class ManifestPreprocessingSpec(BaseModel):
    """Serialized preprocessing settings embedded inside `manifest.json` for skew prevention."""

    model_config = ConfigDict(extra="forbid")

    version: str = Field(default=PREPROCESSING_PIPELINE_VERSION, min_length=1, max_length=50)
    lowercase: bool = True
    strip_urls_and_emails: bool = True
    remove_digits: bool = True
    remove_stopwords: bool = True
    use_stemming: bool = True
    min_token_length: int = Field(default=2, ge=1, le=20)
    title_repeat: int = Field(default=1, ge=1, le=5)
    config_fingerprint: str = Field(..., min_length=64, max_length=64)

    def to_config(self) -> PreprocessingConfig:
        return PreprocessingConfig(
            version=self.version,
            lowercase=self.lowercase,
            strip_urls_and_emails=self.strip_urls_and_emails,
            remove_digits=self.remove_digits,
            remove_stopwords=self.remove_stopwords,
            use_stemming=self.use_stemming,
            min_token_length=self.min_token_length,
            title_repeat=self.title_repeat,
        )

    @model_validator(mode="after")
    def verify_fingerprint_matches_settings(self) -> "ManifestPreprocessingSpec":
        expected = self.to_config().fingerprint()
        if self.config_fingerprint.lower() != expected:
            raise ValueError(
                "config_fingerprint pada manifest preprocessing tidak cocok dengan parameter preprocessing."
            )
        return self


class ArtifactDependenciesSpec(BaseModel):
    """Recorded library versions used during training for reproducibility audits."""

    model_config = ConfigDict(extra="forbid")

    python_version: str = Field(..., min_length=1, max_length=32)
    scikit_learn_version: str = Field(..., min_length=1, max_length=32)
    joblib_version: str = Field(..., min_length=1, max_length=32)
    numpy_version: str = Field(..., min_length=1, max_length=32)
    scipy_version: str = Field(..., min_length=1, max_length=32)
    pysastrawi_installed: bool = True


class UnifiedPipelineArtifactSpec(BaseModel):
    """Manifest specification for a unified scikit-learn Pipeline (`tfidf` + `MultiOutputClassifier`)."""

    model_config = ConfigDict(extra="forbid")

    artifact_file: str = Field(..., min_length=1, max_length=255)
    sha256: Optional[str] = Field(default=None, min_length=64, max_length=64)
    vocabulary_size: Optional[int] = Field(default=None, ge=1)


class VectorizerArtifactSpec(BaseModel):
    """Manifest specification for the shared TF-IDF vectorizer artifact."""

    model_config = ConfigDict(extra="forbid")

    artifact_file: str = Field(..., min_length=1, max_length=255)
    sha256: Optional[str] = Field(default=None, min_length=64, max_length=64)
    vocabulary_size: Optional[int] = Field(default=None, ge=1)


class TargetArtifactSpec(BaseModel):
    """Manifest specification for an individual LinearSVC classification head."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    artifact_file: Optional[str] = Field(default=None, max_length=255)
    sha256: Optional[str] = Field(default=None, min_length=64, max_length=64)
    classes: List[str] = Field(default_factory=list)
    notes: Optional[str] = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def validate_enabled_requirements(self) -> "TargetArtifactSpec":
        if self.enabled and len(self.classes) < 2:
            raise ValueError("Target aktif LinearSVC minimal memiliki 2 kelas diskret.")
        return self


class TargetBundleSpec(BaseModel):
    """Explicit target heads: kategori, urgensi, and unit_tujuan."""

    model_config = ConfigDict(extra="forbid")

    kategori: TargetArtifactSpec = Field(default_factory=TargetArtifactSpec)
    urgensi: TargetArtifactSpec = Field(default_factory=TargetArtifactSpec)
    unit_tujuan: TargetArtifactSpec = Field(
        default_factory=lambda: TargetArtifactSpec(
            enabled=False,
            notes="Target unit_tujuan belum diaktifkan pada bundle ini.",
        )
    )

    @model_validator(mode="after")
    def validate_canonical_urgency_classes(self) -> "TargetBundleSpec":
        if self.urgensi.enabled:
            invalid = [c for c in self.urgensi.classes if c not in CANONICAL_URGENCY_LABELS]
            if invalid:
                raise ValueError(
                    f"Kelas urgensi pada manifest tidak valid: {invalid}. "
                    f"Harus subset dari {sorted(CANONICAL_URGENCY_LABELS)}."
                )
        return self


class ModelArtifactManifest(BaseModel):
    """Canonical manifest schema for a Linear SVM + TF-IDF artifact bundle (`artifacts/manifest.json`)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = ARTIFACT_SCHEMA_VERSION
    bundle_format: Literal["split_artifacts", "unified_pipeline"] = "split_artifacts"
    model_version: str = Field(..., min_length=1, max_length=50)
    algorithm: Literal["linear_svm_tfidf"] = "linear_svm_tfidf"
    confidence_score_enabled: Literal[False] = False
    preprocessing_mode: Literal["sastrawi_v1", "experiment_raw"] = "sastrawi_v1"
    trained_at: datetime
    preprocessing: ManifestPreprocessingSpec
    dependencies: ArtifactDependenciesSpec
    compatible_sklearn_versions: List[str] = Field(default_factory=list)
    pipeline: Optional[UnifiedPipelineArtifactSpec] = None
    vectorizer: Optional[VectorizerArtifactSpec] = None
    targets: TargetBundleSpec

    @field_validator("model_version")
    @classmethod
    def clean_model_version(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("model_version tidak boleh kosong.")
        return cleaned

    @model_validator(mode="after")
    def validate_bundle_layout(self) -> "ModelArtifactManifest":
        if self.bundle_format == "unified_pipeline":
            if self.pipeline is None:
                raise ValueError("Manifest unified_pipeline wajib menyertakan bagian 'pipeline'.")
        else:
            if self.vectorizer is None:
                raise ValueError("Manifest split_artifacts wajib menyertakan bagian 'vectorizer'.")
            for target_name in ("kategori", "urgensi", "unit_tujuan"):
                spec: TargetArtifactSpec = getattr(self.targets, target_name)
                if spec.enabled and (not spec.artifact_file or not spec.artifact_file.strip()):
                    raise ValueError(
                        f"Target aktif '{target_name}' pada split_artifacts wajib menyertakan artifact_file."
                    )
        return self


# ===========================================================================
# 2. Runtime Paths, Checksums, Type Validators & Bundle Structures
# ===========================================================================


@dataclass(frozen=True)
class ArtifactPaths:
    """Resolved filesystem paths for ML manifest, unified pipeline, and split `.joblib` artifacts."""

    artifacts_dir: Path
    manifest_path: Path
    tfidf_path: Path
    category_model_path: Path
    priority_model_path: Path
    target_unit_model_path: Path
    pipeline_path: Optional[Path] = None
    enable_target_unit: bool = True
    verify_checksums: bool = True

    @classmethod
    def from_settings(cls) -> "ArtifactPaths":
        def _resolve(raw: str) -> Path:
            p = Path(raw)
            return p if p.is_absolute() else (ROOT_DIR / p)

        return cls(
            artifacts_dir=Path(settings.ML_ARTIFACTS_DIR),
            manifest_path=_resolve(settings.ML_MANIFEST_PATH),
            tfidf_path=_resolve(settings.TFIDF_PATH),
            category_model_path=_resolve(settings.MODEL_CATEGORY_PATH),
            priority_model_path=_resolve(settings.MODEL_PRIORITY_PATH),
            target_unit_model_path=_resolve(settings.MODEL_TARGET_UNIT_PATH),
            pipeline_path=_resolve(settings.ML_PIPELINE_PATH) if settings.ML_PIPELINE_PATH else None,
            enable_target_unit=bool(settings.ML_ENABLE_TARGET_UNIT),
            verify_checksums=bool(settings.ML_VERIFY_CHECKSUMS),
        )


@dataclass(frozen=True)
class TargetLoadStatus:
    """Per-target diagnostic status recorded during artifact loading."""

    target: str
    enabled: bool
    loaded: bool
    classes_count: int = 0
    calibrated: bool = False
    error_code: Optional[str] = None
    error_detail: Optional[str] = None


@dataclass(frozen=True)
class LoadedArtifactBundle:
    """Validated in-memory Linear SVM + TF-IDF objects ready for discrete & calibrated inference."""

    model_version: str
    preprocessing_config: PreprocessingConfig
    vectorizer: TfidfVectorizer
    category_model: Optional[Any] = None
    priority_model: Optional[Any] = None
    target_unit_model: Optional[Any] = None
    manifest: Optional[ModelArtifactManifest] = None
    preprocessing_mode: Literal["sastrawi_v1", "experiment_raw"] = "sastrawi_v1"
    category_classes: Tuple[str, ...] = ()
    urgency_classes: Tuple[str, ...] = ()
    target_unit_classes: Tuple[str, ...] = ()
    calibrated_targets: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ArtifactLoadReport:
    """Structured outcome returned by `ArtifactLoader.load()` without crashing app startup."""

    state: ModelLoadState
    model_version: Optional[str]
    manifest_present: bool
    vectorizer_loaded: bool
    targets: Dict[str, TargetLoadStatus] = field(default_factory=dict)
    error_code: Optional[str] = None
    error_detail: Optional[str] = None
    bundle: Optional[LoadedArtifactBundle] = None
    bundle_format: Optional[str] = None
    preprocessing_mode: Optional[str] = None
    checksum_verified: bool = False
    sklearn_compatible: bool = True
    sklearn_version: Optional[str] = None
    warnings: Tuple[str, ...] = ()


def collect_runtime_dependencies() -> ArtifactDependenciesSpec:
    """Inspect active Python/ML library versions for manifest recording & compatibility checks."""
    def _ver(mod_name: str) -> str:
        try:
            mod = importlib.import_module(mod_name)
            return str(getattr(mod, "__version__", "installed"))
        except ImportError:
            return "not-installed"

    return ArtifactDependenciesSpec(
        python_version=platform.python_version(),
        scikit_learn_version=_ver("sklearn"),
        joblib_version=_ver("joblib"),
        numpy_version=_ver("numpy"),
        scipy_version=_ver("scipy"),
        pysastrawi_installed=_ver("Sastrawi") != "not-installed",
    )


def compute_file_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest of an artifact file in streaming chunks."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_manifest_relative_file(base_dir: Path, artifact_file: str) -> Path:
    """Resolve a manifest-referenced file strictly inside `base_dir` (anti path-traversal)."""
    candidate = Path(artifact_file)
    if candidate.is_absolute():
        raise ArtifactValidationError(
            "UNSAFE_ARTIFACT_PATH",
            f"Path artifact '{artifact_file}' pada manifest tidak boleh absolut.",
        )
    resolved_base = base_dir.resolve()
    resolved_target = (resolved_base / candidate).resolve()
    try:
        resolved_target.relative_to(resolved_base)
    except ValueError as exc:
        raise ArtifactValidationError(
            "UNSAFE_ARTIFACT_PATH",
            f"Path artifact '{artifact_file}' keluar dari direktori artifact yang diizinkan.",
        ) from exc
    return resolved_target


def _check_sklearn_compatibility(manifest: ModelArtifactManifest) -> None:
    """Verify runtime scikit-learn version matches manifest compatibility constraints when declared."""
    if not manifest.compatible_sklearn_versions:
        return
    runtime_ver = collect_runtime_dependencies().scikit_learn_version
    for pattern in manifest.compatible_sklearn_versions:
        pat = pattern.strip()
        if not pat:
            continue
        if pat.endswith(".*"):
            prefix = pat[:-1]  # keep trailing dot, e.g., "1.9."
            if runtime_ver.startswith(prefix):
                return
        elif runtime_ver == pat:
            return
    raise ArtifactValidationError(
        "SKLEARN_VERSION_INCOMPATIBLE",
        (
            f"Versi scikit-learn runtime '{runtime_ver}' tidak cocok dengan daftar kompatibilitas manifest "
            f"{manifest.compatible_sklearn_versions}."
        ),
    )


def _load_joblib_with_integrity(
    file_path: Path,
    *,
    expected_sha256: Optional[str],
    verify_checksums: bool,
    require_checksum_when_verifying: bool = False,
    warnings_sink: Optional[List[str]] = None,
) -> Any:
    if not file_path.is_file():
        raise ArtifactValidationError(
            "ARTIFACT_MISSING",
            f"File artifact tidak ditemukan: {file_path.name}",
        )
    if verify_checksums:
        if not expected_sha256:
            if require_checksum_when_verifying:
                raise ArtifactValidationError(
                    "CHECKSUM_MISSING",
                    f"Checksum SHA-256 untuk artifact '{file_path.name}' wajib tercantum pada manifest.",
                )
        else:
            actual = compute_file_sha256(file_path)
            if actual.lower() != expected_sha256.lower():
                raise ArtifactValidationError(
                    "CHECKSUM_MISMATCH",
                    f"Checksum SHA-256 artifact '{file_path.name}' tidak cocok dengan manifest.",
                )
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", InconsistentVersionWarning)
            loaded = joblib.load(file_path)
        version_warnings = [
            str(w.message) for w in caught if issubclass(w.category, InconsistentVersionWarning)
        ]
        if version_warnings:
            if warnings_sink is not None and "SKLEARN_INCONSISTENT_VERSION_WARNING" not in warnings_sink:
                warnings_sink.append("SKLEARN_INCONSISTENT_VERSION_WARNING")
            logger.warning(
                "Sklearn version mismatch detected while loading '%s' (count=%d); verify compatibility.",
                file_path.name,
                len(version_warnings),
            )
        return loaded
    except Exception as exc:
        raise ArtifactValidationError(
            "ARTIFACT_DESERIALIZATION_ERROR",
            f"Gagal memuat artifact joblib '{file_path.name}': {type(exc).__name__}",
        ) from exc


def validate_tfidf_vectorizer(obj: Any) -> TfidfVectorizer:
    """Ensure loaded vectorizer is a fitted `sklearn.feature_extraction.text.TfidfVectorizer`."""
    if not isinstance(obj, TfidfVectorizer):
        raise ArtifactValidationError(
            "ESTIMATOR_TYPE_INVALID",
            f"Vectorizer wajib bertipe TfidfVectorizer, ditemukan {type(obj).__name__}.",
        )
    vocab = getattr(obj, "vocabulary_", None)
    idf = getattr(obj, "idf_", None)
    if not isinstance(vocab, dict) or len(vocab) == 0 or idf is None:
        raise ArtifactValidationError(
            "ESTIMATOR_NOT_FITTED",
            "TfidfVectorizer belum melalui proses fit (vocabulary_ atau idf_ kosong).",
        )
    return obj


def validate_linear_svm_estimator(
    obj: Any,
    *,
    expected_n_features: int,
    target_name: str,
    expected_classes: Optional[List[str]] = None,
    allowed_classes: Optional[frozenset[str]] = None,
) -> LinearSVC:
    """Ensure loaded classifier is a fitted `LinearSVC` matching TF-IDF feature dimensions."""
    if not isinstance(obj, LinearSVC):
        raise ArtifactValidationError(
            "ESTIMATOR_TYPE_INVALID",
            f"Model target '{target_name}' wajib bertipe LinearSVC, ditemukan {type(obj).__name__}.",
        )
    classes = getattr(obj, "classes_", None)
    coef = getattr(obj, "coef_", None)
    n_features_in = getattr(obj, "n_features_in_", None)
    if classes is None or coef is None or n_features_in is None or len(classes) < 2:
        raise ArtifactValidationError(
            "ESTIMATOR_NOT_FITTED",
            f"Model LinearSVC untuk target '{target_name}' belum terlatih secara lengkap.",
        )
    if int(n_features_in) != int(expected_n_features):
        raise ArtifactValidationError(
            "FEATURE_DIMENSION_MISMATCH",
            (
                f"Dimensi fitur LinearSVC '{target_name}' ({n_features_in}) tidak cocok "
                f"dengan ukuran vocabulary TF-IDF ({expected_n_features})."
            ),
        )

    fitted_class_set = {str(c) for c in classes}
    if allowed_classes is not None:
        invalid_labels = sorted(fitted_class_set - set(allowed_classes))
        if invalid_labels:
            raise ArtifactValidationError(
                "INVALID_CLASS_LABELS",
                f"Label kelas pada model '{target_name}' tidak valid: {invalid_labels}.",
            )
    if expected_classes is not None and fitted_class_set != set(expected_classes):
        raise ArtifactValidationError(
            "MANIFEST_CLASSES_MISMATCH",
            f"Daftar kelas pada model '{target_name}' tidak sesuai dengan manifest.",
        )
    return obj


def validate_linear_svm_head(
    obj: Any,
    *,
    expected_n_features: int,
    target_name: str,
    expected_classes: Optional[List[str]] = None,
    allowed_classes: Optional[frozenset[str]] = None,
) -> tuple[Any, bool]:
    """Validate either a fitted `LinearSVC` or `CalibratedClassifierCV(estimator=LinearSVC)`.

    Returns `(validated_estimator, is_calibrated)`.
    """
    if isinstance(obj, LinearSVC):
        est = validate_linear_svm_estimator(
            obj,
            expected_n_features=expected_n_features,
            target_name=target_name,
            expected_classes=expected_classes,
            allowed_classes=allowed_classes,
        )
        return est, False

    if not isinstance(obj, CalibratedClassifierCV):
        raise ArtifactValidationError(
            "ESTIMATOR_TYPE_INVALID",
            f"Model target '{target_name}' wajib bertipe LinearSVC atau CalibratedClassifierCV(LinearSVC), ditemukan {type(obj).__name__}.",
        )

    base_est = getattr(obj, "estimator", None)
    if not isinstance(base_est, LinearSVC):
        raise ArtifactValidationError(
            "ESTIMATOR_TYPE_INVALID",
            f"Base estimator pada CalibratedClassifierCV '{target_name}' wajib LinearSVC, ditemukan {type(base_est).__name__}.",
        )

    classes = getattr(obj, "classes_", None)
    cal_clfs = getattr(obj, "calibrated_classifiers_", None)
    n_features_in = getattr(obj, "n_features_in_", None)
    if classes is None or not cal_clfs or n_features_in is None or len(classes) < 2:
        raise ArtifactValidationError(
            "ESTIMATOR_NOT_FITTED",
            f"Model CalibratedClassifierCV(LinearSVC) untuk target '{target_name}' belum terlatih lengkap.",
        )
    if int(n_features_in) != int(expected_n_features):
        raise ArtifactValidationError(
            "FEATURE_DIMENSION_MISMATCH",
            (
                f"Dimensi fitur model '{target_name}' ({n_features_in}) tidak cocok "
                f"dengan ukuran vocabulary TF-IDF ({expected_n_features})."
            ),
        )

    fitted_class_set = {str(c) for c in classes}
    if allowed_classes is not None:
        invalid_labels = sorted(fitted_class_set - set(allowed_classes))
        if invalid_labels:
            raise ArtifactValidationError(
                "INVALID_CLASS_LABELS",
                f"Label kelas pada model '{target_name}' tidak valid: {invalid_labels}.",
            )
    if expected_classes is not None and fitted_class_set != set(expected_classes):
        raise ArtifactValidationError(
            "MANIFEST_CLASSES_MISMATCH",
            f"Daftar kelas pada model '{target_name}' tidak sesuai dengan manifest.",
        )
    return obj, True


# ===========================================================================
# 3. Artifact Loader & Bundle Persistence Utility
# ===========================================================================


class ArtifactLoader:
    """Safe, non-blocking loader for versioned Linear SVM + TF-IDF artifact bundles."""

    @classmethod
    def load(cls, paths: Optional[ArtifactPaths] = None) -> ArtifactLoadReport:
        resolved_paths = paths or ArtifactPaths.from_settings()
        if resolved_paths.manifest_path.is_file():
            return cls._load_from_manifest(resolved_paths)
        if resolved_paths.pipeline_path is not None and resolved_paths.pipeline_path.is_file():
            return cls._load_unified_pipeline(resolved_paths)
        return cls._load_without_manifest(resolved_paths)

    @classmethod
    def _load_unified_pipeline(cls, paths: ArtifactPaths) -> ArtifactLoadReport:
        """Load unified `Pipeline([('tfidf', TfidfVectorizer), ('clf', MultiOutputClassifier(...))])`."""
        assert paths.pipeline_path is not None
        pipeline_path = paths.pipeline_path
        model_version = f"pipeline-{pipeline_path.stem}"
        runtime_sklearn = collect_runtime_dependencies().scikit_learn_version
        warnings_list: List[str] = ["UNMANIFESTED_PIPELINE_CHECKSUM_SKIPPED"]
        try:
            raw_obj = _load_joblib_with_integrity(
                pipeline_path,
                expected_sha256=None,
                verify_checksums=False,
                warnings_sink=warnings_list,
            )
            if not isinstance(raw_obj, Pipeline):
                raise ArtifactValidationError(
                    "PIPELINE_TYPE_INVALID",
                    f"Artifact wajib bertipe sklearn.pipeline.Pipeline, ditemukan {type(raw_obj).__name__}.",
                )
            if "tfidf" not in raw_obj.named_steps or "clf" not in raw_obj.named_steps:
                raise ArtifactValidationError(
                    "PIPELINE_STEPS_INVALID",
                    "Pipeline wajib memiliki step 'tfidf' dan 'clf'.",
                )
            vectorizer = validate_tfidf_vectorizer(raw_obj.named_steps["tfidf"])
            vocab_size = len(vectorizer.vocabulary_)

            clf = raw_obj.named_steps["clf"]
            estimators = getattr(clf, "estimators_", None)
            if not isinstance(clf, MultiOutputClassifier) or not estimators or len(estimators) != 3:
                raise ArtifactValidationError(
                    "PIPELINE_CLF_INVALID",
                    "Step 'clf' wajib berupa MultiOutputClassifier yang sudah fit dengan 3 estimator target.",
                )
        except ArtifactValidationError as exc:
            return ArtifactLoadReport(
                state=ModelLoadState.UNAVAILABLE,
                model_version=model_version,
                manifest_present=False,
                vectorizer_loaded=False,
                error_code=exc.code,
                error_detail=exc.message,
                bundle_format="unversioned_unified",
                preprocessing_mode="experiment_raw",
                checksum_verified=False,
                sklearn_compatible=True,
                sklearn_version=runtime_sklearn,
                warnings=tuple(warnings_list),
            )

        target_statuses: Dict[str, TargetLoadStatus] = {}
        loaded_models: Dict[str, Optional[Any]] = {
            "kategori": None,
            "urgensi": None,
            "unit_tujuan": None,
        }
        calibrated_targets: List[str] = []

        specs = (
            ("kategori", estimators[0], None, True),
            ("urgensi", estimators[1], CANONICAL_URGENCY_LABELS, True),
            ("unit_tujuan", estimators[2], None, paths.enable_target_unit),
        )
        for target_name, raw_est, allowed_labels, runtime_allowed in specs:
            if not runtime_allowed:
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=False,
                    loaded=False,
                    error_code="TARGET_DISABLED_OPEN_O02",
                    error_detail="Target unit_tujuan dinonaktifkan oleh konfigurasi runtime.",
                )
                continue
            try:
                est, is_cal = validate_linear_svm_head(
                    raw_est,
                    expected_n_features=vocab_size,
                    target_name=target_name,
                    allowed_classes=allowed_labels,
                )
                loaded_models[target_name] = est
                if is_cal:
                    calibrated_targets.append(target_name)
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=True,
                    loaded=True,
                    classes_count=len(est.classes_),
                    calibrated=is_cal,
                )
            except ArtifactValidationError as exc:
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=True,
                    loaded=False,
                    error_code=exc.code,
                    error_detail=exc.message,
                )

        # Match exact raw training preprocessing used when fitting TfidfVectorizer in experiment
        raw_prep_cfg = PreprocessingConfig(
            version="experiment-tfidf-raw-v1",
            lowercase=True,
            strip_urls_and_emails=False,
            remove_digits=False,
            remove_stopwords=False,
            use_stemming=False,
            min_token_length=2,
            title_repeat=1,
        )
        return cls._finalize_report(
            model_version=model_version,
            manifest_present=False,
            manifest=None,
            preprocessing_config=raw_prep_cfg,
            vectorizer=vectorizer,
            loaded_models=loaded_models,
            target_statuses=target_statuses,
            preprocessing_mode="experiment_raw",
            calibrated_targets=tuple(calibrated_targets),
            bundle_format="unversioned_unified",
            checksum_verified=False,
            sklearn_compatible="SKLEARN_INCONSISTENT_VERSION_WARNING" not in warnings_list,
            sklearn_version=runtime_sklearn,
            warnings=tuple(warnings_list),
        )

    @classmethod
    def _load_from_manifest(cls, paths: ArtifactPaths) -> ArtifactLoadReport:
        runtime_sklearn = collect_runtime_dependencies().scikit_learn_version
        try:
            raw_json = json.loads(paths.manifest_path.read_text(encoding="utf-8"))
            manifest = ModelArtifactManifest.model_validate(raw_json)
        except Exception as exc:
            return ArtifactLoadReport(
                state=ModelLoadState.UNAVAILABLE,
                model_version=None,
                manifest_present=True,
                vectorizer_loaded=False,
                error_code="MANIFEST_INVALID",
                error_detail=f"Manifest artifact tidak valid: {type(exc).__name__}",
                sklearn_compatible=False,
                sklearn_version=runtime_sklearn,
                warnings=("MANIFEST_INVALID",),
            )

        if manifest.bundle_format == "unified_pipeline":
            return cls._load_unified_pipeline_from_manifest(paths, manifest)

        assert manifest.vectorizer is not None
        base_dir = paths.manifest_path.parent
        warnings_list: List[str] = []
        if not paths.verify_checksums:
            warnings_list.append("CHECKSUM_VERIFICATION_DISABLED")
        try:
            _check_sklearn_compatibility(manifest)
            vec_path = _resolve_manifest_relative_file(base_dir, manifest.vectorizer.artifact_file)
            vec_obj = _load_joblib_with_integrity(
                vec_path,
                expected_sha256=manifest.vectorizer.sha256,
                verify_checksums=paths.verify_checksums,
                require_checksum_when_verifying=True,
                warnings_sink=warnings_list,
            )
            vectorizer = validate_tfidf_vectorizer(vec_obj)
            vocab_size = len(vectorizer.vocabulary_)
            if (
                manifest.vectorizer.vocabulary_size is not None
                and vocab_size != manifest.vectorizer.vocabulary_size
            ):
                raise ArtifactValidationError(
                    "VOCABULARY_SIZE_MISMATCH",
                    "Ukuran vocabulary TF-IDF tidak cocok dengan manifest.",
                )
        except ArtifactValidationError as exc:
            return ArtifactLoadReport(
                state=ModelLoadState.UNAVAILABLE,
                model_version=manifest.model_version,
                manifest_present=True,
                vectorizer_loaded=False,
                error_code=exc.code,
                error_detail=exc.message,
                bundle_format=manifest.bundle_format,
                preprocessing_mode=manifest.preprocessing_mode,
                checksum_verified=False,
                sklearn_compatible=exc.code != "SKLEARN_VERSION_INCOMPATIBLE",
                sklearn_version=runtime_sklearn,
                warnings=tuple(warnings_list),
            )

        target_statuses: Dict[str, TargetLoadStatus] = {}
        loaded_models: Dict[str, Optional[LinearSVC]] = {
            "kategori": None,
            "urgensi": None,
            "unit_tujuan": None,
        }

        target_specs = (
            ("kategori", manifest.targets.kategori, None, True),
            ("urgensi", manifest.targets.urgensi, CANONICAL_URGENCY_LABELS, True),
            ("unit_tujuan", manifest.targets.unit_tujuan, None, paths.enable_target_unit),
        )
        all_targets_verified = paths.verify_checksums
        for target_name, spec, allowed_labels, runtime_allowed in target_specs:
            if not runtime_allowed:
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=False,
                    loaded=False,
                    error_code="TARGET_DISABLED_OPEN_O02",
                    error_detail="Target unit_tujuan dinonaktifkan oleh konfigurasi runtime.",
                )
                continue
            if not spec.enabled or not spec.artifact_file:
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=False,
                    loaded=False,
                    error_code="TARGET_DISABLED",
                    error_detail=f"Target '{target_name}' belum diaktifkan pada manifest.",
                )
                continue
            try:
                model_path = _resolve_manifest_relative_file(base_dir, spec.artifact_file)
                raw_est = _load_joblib_with_integrity(
                    model_path,
                    expected_sha256=spec.sha256,
                    verify_checksums=paths.verify_checksums,
                    require_checksum_when_verifying=True,
                    warnings_sink=warnings_list,
                )
                est = validate_linear_svm_estimator(
                    raw_est,
                    expected_n_features=vocab_size,
                    target_name=target_name,
                    expected_classes=spec.classes,
                    allowed_classes=allowed_labels,
                )
                loaded_models[target_name] = est
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=True,
                    loaded=True,
                    classes_count=len(est.classes_),
                )
            except ArtifactValidationError as exc:
                all_targets_verified = False
                warnings_list.append(f"TARGET_FAILED:{target_name}:{exc.code}")
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=True,
                    loaded=False,
                    error_code=exc.code,
                    error_detail=exc.message,
                )

        return cls._finalize_report(
            model_version=manifest.model_version,
            manifest_present=True,
            manifest=manifest,
            preprocessing_config=manifest.preprocessing.to_config(),
            vectorizer=vectorizer,
            loaded_models=loaded_models,
            target_statuses=target_statuses,
            preprocessing_mode=manifest.preprocessing_mode,
            bundle_format=manifest.bundle_format,
            checksum_verified=bool(all_targets_verified),
            sklearn_compatible="SKLEARN_INCONSISTENT_VERSION_WARNING" not in warnings_list,
            sklearn_version=runtime_sklearn,
            warnings=tuple(warnings_list),
        )

    @classmethod
    def _load_unified_pipeline_from_manifest(
        cls,
        paths: ArtifactPaths,
        manifest: ModelArtifactManifest,
    ) -> ArtifactLoadReport:
        assert manifest.pipeline is not None
        base_dir = paths.manifest_path.parent
        runtime_sklearn = collect_runtime_dependencies().scikit_learn_version
        warnings_list: List[str] = []
        if not paths.verify_checksums:
            warnings_list.append("CHECKSUM_VERIFICATION_DISABLED")
        try:
            _check_sklearn_compatibility(manifest)
            pipeline_path = _resolve_manifest_relative_file(
                base_dir,
                manifest.pipeline.artifact_file,
            )
            raw_obj = _load_joblib_with_integrity(
                pipeline_path,
                expected_sha256=manifest.pipeline.sha256,
                verify_checksums=paths.verify_checksums,
                require_checksum_when_verifying=True,
                warnings_sink=warnings_list,
            )
            if not isinstance(raw_obj, Pipeline):
                raise ArtifactValidationError(
                    "PIPELINE_TYPE_INVALID",
                    f"Artifact wajib bertipe sklearn.pipeline.Pipeline, ditemukan {type(raw_obj).__name__}.",
                )
            if "tfidf" not in raw_obj.named_steps or "clf" not in raw_obj.named_steps:
                raise ArtifactValidationError(
                    "PIPELINE_STEPS_INVALID",
                    "Pipeline wajib memiliki step 'tfidf' dan 'clf'.",
                )
            vectorizer = validate_tfidf_vectorizer(raw_obj.named_steps["tfidf"])
            vocab_size = len(vectorizer.vocabulary_)
            if (
                manifest.pipeline.vocabulary_size is not None
                and vocab_size != manifest.pipeline.vocabulary_size
            ):
                raise ArtifactValidationError(
                    "VOCABULARY_SIZE_MISMATCH",
                    "Ukuran vocabulary TF-IDF pada unified pipeline tidak cocok dengan manifest.",
                )

            clf = raw_obj.named_steps["clf"]
            estimators = getattr(clf, "estimators_", None)
            if not isinstance(clf, MultiOutputClassifier) or not estimators or len(estimators) != 3:
                raise ArtifactValidationError(
                    "PIPELINE_CLF_INVALID",
                    "Step 'clf' wajib berupa MultiOutputClassifier yang sudah fit dengan 3 estimator target.",
                )
        except ArtifactValidationError as exc:
            return ArtifactLoadReport(
                state=ModelLoadState.UNAVAILABLE,
                model_version=manifest.model_version,
                manifest_present=True,
                vectorizer_loaded=False,
                error_code=exc.code,
                error_detail=exc.message,
                bundle_format=manifest.bundle_format,
                preprocessing_mode=manifest.preprocessing_mode,
                checksum_verified=False,
                sklearn_compatible=exc.code != "SKLEARN_VERSION_INCOMPATIBLE",
                sklearn_version=runtime_sklearn,
                warnings=tuple(warnings_list),
            )

        target_statuses: Dict[str, TargetLoadStatus] = {}
        loaded_models: Dict[str, Optional[Any]] = {
            "kategori": None,
            "urgensi": None,
            "unit_tujuan": None,
        }
        calibrated_targets: List[str] = []

        specs = (
            ("kategori", estimators[0], manifest.targets.kategori, None, True),
            ("urgensi", estimators[1], manifest.targets.urgensi, CANONICAL_URGENCY_LABELS, True),
            ("unit_tujuan", estimators[2], manifest.targets.unit_tujuan, None, paths.enable_target_unit),
        )
        for target_name, raw_est, spec, allowed_labels, runtime_allowed in specs:
            if not runtime_allowed:
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=False,
                    loaded=False,
                    error_code="TARGET_DISABLED_OPEN_O02",
                    error_detail="Target unit_tujuan dinonaktifkan oleh konfigurasi runtime.",
                )
                continue
            if not spec.enabled:
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=False,
                    loaded=False,
                    error_code="TARGET_DISABLED",
                    error_detail=f"Target '{target_name}' belum diaktifkan pada manifest.",
                )
                continue
            try:
                est, is_cal = validate_linear_svm_head(
                    raw_est,
                    expected_n_features=vocab_size,
                    target_name=target_name,
                    expected_classes=spec.classes,
                    allowed_classes=allowed_labels,
                )
                loaded_models[target_name] = est
                if is_cal:
                    calibrated_targets.append(target_name)
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=True,
                    loaded=True,
                    classes_count=len(est.classes_),
                    calibrated=is_cal,
                )
            except ArtifactValidationError as exc:
                warnings_list.append(f"TARGET_FAILED:{target_name}:{exc.code}")
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=True,
                    loaded=False,
                    error_code=exc.code,
                    error_detail=exc.message,
                )

        return cls._finalize_report(
            model_version=manifest.model_version,
            manifest_present=True,
            manifest=manifest,
            preprocessing_config=manifest.preprocessing.to_config(),
            vectorizer=vectorizer,
            loaded_models=loaded_models,
            target_statuses=target_statuses,
            preprocessing_mode=manifest.preprocessing_mode,
            calibrated_targets=tuple(calibrated_targets),
            bundle_format=manifest.bundle_format,
            checksum_verified=bool(paths.verify_checksums),
            sklearn_compatible="SKLEARN_INCONSISTENT_VERSION_WARNING" not in warnings_list,
            sklearn_version=runtime_sklearn,
            warnings=tuple(warnings_list),
        )

    @classmethod
    def _load_without_manifest(cls, paths: ArtifactPaths) -> ArtifactLoadReport:
        """Fallback loader when `.joblib` files exist without `manifest.json` (strictly validated)."""
        runtime_sklearn = collect_runtime_dependencies().scikit_learn_version
        if not paths.tfidf_path.is_file():
            return ArtifactLoadReport(
                state=ModelLoadState.UNAVAILABLE,
                model_version=None,
                manifest_present=False,
                vectorizer_loaded=False,
                error_code="ARTIFACT_MISSING",
                error_detail="Artefak TF-IDF / manifest belum tersedia pada direktori model.",
                sklearn_compatible=True,
                sklearn_version=runtime_sklearn,
            )

        warnings_list: List[str] = ["UNMANIFESTED_CHECKSUM_SKIPPED"]
        try:
            vec_obj = _load_joblib_with_integrity(
                paths.tfidf_path,
                expected_sha256=None,
                verify_checksums=False,
                warnings_sink=warnings_list,
            )
            vectorizer = validate_tfidf_vectorizer(vec_obj)
            vocab_size = len(vectorizer.vocabulary_)
        except ArtifactValidationError as exc:
            return ArtifactLoadReport(
                state=ModelLoadState.UNAVAILABLE,
                model_version=None,
                manifest_present=False,
                vectorizer_loaded=False,
                error_code=exc.code,
                error_detail=exc.message,
                bundle_format="split_artifacts",
                sklearn_compatible=True,
                sklearn_version=runtime_sklearn,
                warnings=tuple(warnings_list),
            )

        target_statuses: Dict[str, TargetLoadStatus] = {}
        loaded_models: Dict[str, Optional[LinearSVC]] = {
            "kategori": None,
            "urgensi": None,
            "unit_tujuan": None,
        }

        fallback_targets = (
            ("kategori", paths.category_model_path, None, True),
            ("urgensi", paths.priority_model_path, CANONICAL_URGENCY_LABELS, True),
            ("unit_tujuan", paths.target_unit_model_path, None, paths.enable_target_unit),
        )
        for target_name, model_path, allowed_labels, runtime_allowed in fallback_targets:
            if not runtime_allowed:
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=False,
                    loaded=False,
                    error_code="TARGET_DISABLED_OPEN_O02",
                    error_detail="Target unit_tujuan dinonaktifkan hingga keputusan O-02 ditetapkan.",
                )
                continue
            if not model_path.is_file():
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=False,
                    loaded=False,
                    error_code="ARTIFACT_MISSING",
                    error_detail=f"File model '{model_path.name}' belum tersedia.",
                )
                continue
            try:
                raw_est = _load_joblib_with_integrity(
                    model_path,
                    expected_sha256=None,
                    verify_checksums=False,
                )
                est = validate_linear_svm_estimator(
                    raw_est,
                    expected_n_features=vocab_size,
                    target_name=target_name,
                    allowed_classes=allowed_labels,
                )
                loaded_models[target_name] = est
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=True,
                    loaded=True,
                    classes_count=len(est.classes_),
                )
            except ArtifactValidationError as exc:
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=True,
                    loaded=False,
                    error_code=exc.code,
                    error_detail=exc.message,
                )

        return cls._finalize_report(
            model_version="unversioned-local",
            manifest_present=False,
            manifest=None,
            preprocessing_config=PreprocessingConfig(),
            vectorizer=vectorizer,
            loaded_models=loaded_models,
            target_statuses=target_statuses,
            bundle_format="split_artifacts",
            checksum_verified=False,
            sklearn_compatible="SKLEARN_INCONSISTENT_VERSION_WARNING" not in warnings_list,
            sklearn_version=runtime_sklearn,
            warnings=tuple(warnings_list),
        )

    @staticmethod
    def _finalize_report(
        *,
        model_version: str,
        manifest_present: bool,
        manifest: Optional[ModelArtifactManifest],
        preprocessing_config: PreprocessingConfig,
        vectorizer: TfidfVectorizer,
        loaded_models: Dict[str, Optional[Any]],
        target_statuses: Dict[str, TargetLoadStatus],
        preprocessing_mode: Literal["sastrawi_v1", "experiment_raw"] = "sastrawi_v1",
        calibrated_targets: Tuple[str, ...] = (),
        bundle_format: Optional[str] = None,
        checksum_verified: bool = False,
        sklearn_compatible: bool = True,
        sklearn_version: Optional[str] = None,
        warnings: Tuple[str, ...] = (),
    ) -> ArtifactLoadReport:
        resolved_sklearn = sklearn_version or collect_runtime_dependencies().scikit_learn_version
        loaded_count = sum(1 for est in loaded_models.values() if est is not None)
        if loaded_count == 0:
            return ArtifactLoadReport(
                state=ModelLoadState.UNAVAILABLE,
                model_version=model_version,
                manifest_present=manifest_present,
                vectorizer_loaded=True,
                targets=target_statuses,
                error_code="NO_ACTIVE_CLASSIFIER",
                error_detail="Tidak ada model LinearSVC target yang berhasil dimuat.",
                bundle=None,
                bundle_format=bundle_format,
                preprocessing_mode=preprocessing_mode,
                checksum_verified=checksum_verified,
                sklearn_compatible=sklearn_compatible,
                sklearn_version=resolved_sklearn,
                warnings=warnings,
            )

        def _extract_classes(est: Optional[Any]) -> Tuple[str, ...]:
            if est is None or getattr(est, "classes_", None) is None:
                return ()
            return tuple(str(c) for c in est.classes_)

        bundle = LoadedArtifactBundle(
            model_version=model_version,
            preprocessing_config=preprocessing_config,
            vectorizer=vectorizer,
            category_model=loaded_models["kategori"],
            priority_model=loaded_models["urgensi"],
            target_unit_model=loaded_models["unit_tujuan"],
            manifest=manifest,
            preprocessing_mode=preprocessing_mode,
            category_classes=_extract_classes(loaded_models["kategori"]),
            urgency_classes=_extract_classes(loaded_models["urgensi"]),
            target_unit_classes=_extract_classes(loaded_models["unit_tujuan"]),
            calibrated_targets=calibrated_targets,
        )

        # Core targets (kategori + urgensi) both loaded & no enabled target failed -> READY; else DEGRADED
        any_enabled_failed = any(
            st.enabled and not st.loaded for st in target_statuses.values()
        )
        core_both_loaded = (
            loaded_models["kategori"] is not None and loaded_models["urgensi"] is not None
        )
        state = (
            ModelLoadState.READY
            if (core_both_loaded and not any_enabled_failed)
            else ModelLoadState.DEGRADED
        )
        return ArtifactLoadReport(
            state=state,
            model_version=model_version,
            manifest_present=manifest_present,
            vectorizer_loaded=True,
            targets=target_statuses,
            error_code=None if state == ModelLoadState.READY else "PARTIAL_ARTIFACT_LOAD",
            error_detail=(
                None
                if state == ModelLoadState.READY
                else "Sebagian target klasifikasi belum tersedia atau gagal dimuat."
            ),
            bundle=bundle,
            bundle_format=bundle_format,
            preprocessing_mode=preprocessing_mode,
            checksum_verified=checksum_verified,
            sklearn_compatible=sklearn_compatible,
            sklearn_version=resolved_sklearn,
            warnings=warnings,
        )
