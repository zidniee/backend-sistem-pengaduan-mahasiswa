"""Model artifact contract, manifest validation, integrity verification, and safe loader.

Enforces strict Linear SVM (`sklearn.svm.LinearSVC`) + TF-IDF (`TfidfVectorizer`) artifact typing,
preprocessing fingerprint parity, optional SHA-256 verification, zero confidence score contract,
and graceful non-blocking loading when trained artifacts are not yet available (`O-01`/`O-02` OPEN).
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import enum
import hashlib
import importlib
import json
from pathlib import Path
import platform
from typing import Any, Dict, List, Literal, Optional

import joblib
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.svm import LinearSVC

from app.core.config import ROOT_DIR, settings
from app.core.logging import get_logger
from app.modules.aspirations.models import UrgensiAspirasi
from app.modules.classification.preprocessing import (
    PREPROCESSING_PIPELINE_VERSION,
    PreprocessingConfig,
)

logger = get_logger(__name__)

ARTIFACT_SCHEMA_VERSION = "1.0"
CANONICAL_URGENCY_LABELS = frozenset(member.value for member in UrgensiAspirasi)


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
        if self.enabled:
            if not self.artifact_file or not self.artifact_file.strip():
                raise ValueError("Target aktif wajib menyertakan artifact_file.")
            if len(self.classes) < 2:
                raise ValueError("Target aktif LinearSVC minimal memiliki 2 kelas diskret.")
        return self


class TargetBundleSpec(BaseModel):
    """Explicit target heads: kategori, urgensi, and gated optional unit_tujuan (O-02 OPEN)."""

    model_config = ConfigDict(extra="forbid")

    kategori: TargetArtifactSpec = Field(default_factory=TargetArtifactSpec)
    urgensi: TargetArtifactSpec = Field(default_factory=TargetArtifactSpec)
    unit_tujuan: TargetArtifactSpec = Field(
        default_factory=lambda: TargetArtifactSpec(
            enabled=False,
            notes="Gated until O-02 (daftar resmi unit tujuan & aturan routing) is decided.",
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
    """Canonical manifest schema for a Linear SVM + TF-IDF artifact bundle (`ml/manifest.json`)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = ARTIFACT_SCHEMA_VERSION
    model_version: str = Field(..., min_length=1, max_length=50)
    algorithm: Literal["linear_svm_tfidf"] = "linear_svm_tfidf"
    confidence_score_enabled: Literal[False] = False
    trained_at: datetime
    preprocessing: ManifestPreprocessingSpec
    dependencies: ArtifactDependenciesSpec
    vectorizer: VectorizerArtifactSpec
    targets: TargetBundleSpec

    @field_validator("model_version")
    @classmethod
    def clean_model_version(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("model_version tidak boleh kosong.")
        return cleaned


# ===========================================================================
# 2. Runtime Paths, Checksums, Type Validators & Bundle Structures
# ===========================================================================


@dataclass(frozen=True)
class ArtifactPaths:
    """Resolved filesystem paths for ML manifest and serialized `.joblib` artifacts."""

    artifacts_dir: Path
    manifest_path: Path
    tfidf_path: Path
    category_model_path: Path
    priority_model_path: Path
    target_unit_model_path: Path
    enable_target_unit: bool = False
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
    error_code: Optional[str] = None
    error_detail: Optional[str] = None


@dataclass(frozen=True)
class LoadedArtifactBundle:
    """Validated in-memory Linear SVM + TF-IDF objects ready for discrete inference."""

    model_version: str
    preprocessing_config: PreprocessingConfig
    vectorizer: TfidfVectorizer
    category_model: Optional[LinearSVC] = None
    priority_model: Optional[LinearSVC] = None
    target_unit_model: Optional[LinearSVC] = None
    manifest: Optional[ModelArtifactManifest] = None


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


def _load_joblib_with_integrity(
    file_path: Path,
    *,
    expected_sha256: Optional[str],
    verify_checksums: bool,
) -> Any:
    if not file_path.is_file():
        raise ArtifactValidationError(
            "ARTIFACT_MISSING",
            f"File artifact tidak ditemukan: {file_path.name}",
        )
    if verify_checksums and expected_sha256:
        actual = compute_file_sha256(file_path)
        if actual.lower() != expected_sha256.lower():
            raise ArtifactValidationError(
                "CHECKSUM_MISMATCH",
                f"Checksum SHA-256 artifact '{file_path.name}' tidak cocok dengan manifest.",
            )
    try:
        return joblib.load(file_path)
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
        return cls._load_without_manifest(resolved_paths)

    @classmethod
    def _load_from_manifest(cls, paths: ArtifactPaths) -> ArtifactLoadReport:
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
            )

        base_dir = paths.manifest_path.parent
        try:
            vec_path = _resolve_manifest_relative_file(base_dir, manifest.vectorizer.artifact_file)
            vec_obj = _load_joblib_with_integrity(
                vec_path,
                expected_sha256=manifest.vectorizer.sha256,
                verify_checksums=paths.verify_checksums,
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
        for target_name, spec, allowed_labels, runtime_allowed in target_specs:
            if not runtime_allowed:
                target_statuses[target_name] = TargetLoadStatus(
                    target=target_name,
                    enabled=False,
                    loaded=False,
                    error_code="TARGET_DISABLED_OPEN_O02",
                    error_detail="Target unit_tujuan dinonaktifkan hingga keputusan O-02 ditetapkan.",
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
        )

    @classmethod
    def _load_without_manifest(cls, paths: ArtifactPaths) -> ArtifactLoadReport:
        """Fallback loader when `.joblib` files exist without `manifest.json` (strictly validated)."""
        if not paths.tfidf_path.is_file():
            return ArtifactLoadReport(
                state=ModelLoadState.UNAVAILABLE,
                model_version=None,
                manifest_present=False,
                vectorizer_loaded=False,
                error_code="ARTIFACT_MISSING",
                error_detail="Artefak TF-IDF / manifest belum tersedia pada direktori model.",
            )

        try:
            vec_obj = _load_joblib_with_integrity(
                paths.tfidf_path,
                expected_sha256=None,
                verify_checksums=False,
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
        )

    @staticmethod
    def _finalize_report(
        *,
        model_version: str,
        manifest_present: bool,
        manifest: Optional[ModelArtifactManifest],
        preprocessing_config: PreprocessingConfig,
        vectorizer: TfidfVectorizer,
        loaded_models: Dict[str, Optional[LinearSVC]],
        target_statuses: Dict[str, TargetLoadStatus],
    ) -> ArtifactLoadReport:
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
            )

        bundle = LoadedArtifactBundle(
            model_version=model_version,
            preprocessing_config=preprocessing_config,
            vectorizer=vectorizer,
            category_model=loaded_models["kategori"],
            priority_model=loaded_models["urgensi"],
            target_unit_model=loaded_models["unit_tujuan"],
            manifest=manifest,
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
        )


def save_artifact_bundle(
    output_dir: Path,
    *,
    model_version: str,
    vectorizer: TfidfVectorizer,
    preprocessing_config: Optional[PreprocessingConfig] = None,
    category_model: Optional[LinearSVC] = None,
    priority_model: Optional[LinearSVC] = None,
    target_unit_model: Optional[LinearSVC] = None,
    trained_at: Optional[datetime] = None,
) -> ModelArtifactManifest:
    """Validate and serialize a Linear SVM + TF-IDF bundle with SHA-256 checksums and `manifest.json`.

    Pure serialization utility for official training scripts and isolated unit tests.
    """
    validated_vec = validate_tfidf_vectorizer(vectorizer)
    vocab_size = len(validated_vec.vocabulary_)

    if category_model is not None:
        validate_linear_svm_estimator(
            category_model,
            expected_n_features=vocab_size,
            target_name="kategori",
        )
    if priority_model is not None:
        validate_linear_svm_estimator(
            priority_model,
            expected_n_features=vocab_size,
            target_name="urgensi",
            allowed_classes=CANONICAL_URGENCY_LABELS,
        )
    if target_unit_model is not None:
        validate_linear_svm_estimator(
            target_unit_model,
            expected_n_features=vocab_size,
            target_name="unit_tujuan",
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    vec_filename = "tfidf_vectorizer.joblib"
    vec_path = output_dir / vec_filename
    joblib.dump(validated_vec, vec_path, compress=3)
    vec_sha = compute_file_sha256(vec_path)

    def _dump_target(
        est: Optional[LinearSVC],
        filename: str,
        disabled_note: Optional[str] = None,
    ) -> TargetArtifactSpec:
        if est is None:
            return TargetArtifactSpec(enabled=False, notes=disabled_note)
        path = output_dir / filename
        joblib.dump(est, path, compress=3)
        return TargetArtifactSpec(
            enabled=True,
            artifact_file=filename,
            sha256=compute_file_sha256(path),
            classes=[str(c) for c in est.classes_],
        )

    prep_cfg = preprocessing_config or PreprocessingConfig()
    prep_spec = ManifestPreprocessingSpec(
        **prep_cfg.to_dict(),
        config_fingerprint=prep_cfg.fingerprint(),
    )

    manifest = ModelArtifactManifest(
        schema_version=ARTIFACT_SCHEMA_VERSION,
        model_version=model_version,
        algorithm="linear_svm_tfidf",
        confidence_score_enabled=False,
        trained_at=trained_at or datetime.now(timezone.utc),
        preprocessing=prep_spec,
        dependencies=collect_runtime_dependencies(),
        vectorizer=VectorizerArtifactSpec(
            artifact_file=vec_filename,
            sha256=vec_sha,
            vocabulary_size=vocab_size,
        ),
        targets=TargetBundleSpec(
            kategori=_dump_target(
                category_model,
                "svm_kategori.joblib",
                disabled_note="Kategori belum dilatih (O-01 OPEN).",
            ),
            urgensi=_dump_target(
                priority_model,
                "svm_prioritas.joblib",
                disabled_note="Urgensi belum dilatih.",
            ),
            unit_tujuan=_dump_target(
                target_unit_model,
                "svm_unit_tujuan.joblib",
                disabled_note="Unit tujuan ditahan hingga O-02 ditetapkan.",
            ),
        ),
    )

    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(
        manifest.model_dump_json(indent=2),
        encoding="utf-8",
    )
    return manifest
