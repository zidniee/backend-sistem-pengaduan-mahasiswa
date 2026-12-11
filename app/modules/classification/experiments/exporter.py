"""Offline artifact bundle serializer (`save_artifact_bundle`) for training experiments."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.svm import LinearSVC

from app.modules.classification.ml.constants import (
    CANONICAL_URGENCY_LABELS as _URGENCY_TUPLE,
)
from app.modules.classification.ml.loader import (
    ARTIFACT_SCHEMA_VERSION,
    ManifestPreprocessingSpec,
    ModelArtifactManifest,
    TargetArtifactSpec,
    TargetBundleSpec,
    VectorizerArtifactSpec,
    collect_runtime_dependencies,
    compute_file_sha256,
    validate_linear_svm_estimator,
    validate_tfidf_vectorizer,
)
from app.modules.classification.ml.preprocessing import PreprocessingConfig

CANONICAL_URGENCY_LABELS = frozenset(_URGENCY_TUPLE)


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
