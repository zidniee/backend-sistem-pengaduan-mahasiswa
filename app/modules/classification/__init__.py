"""Machine Learning classification domain package (Linear SVM + TF-IDF) with PEP 562 lazy runtime exports."""

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.modules.classification.api.router import router as classification_router
    from app.modules.classification.ml.constants import (
        CANONICAL_CATEGORIES,
        CANONICAL_CATEGORY_NAMES,
        CANONICAL_TARGET_UNITS,
        CANONICAL_TARGET_UNIT_SET,
        CANONICAL_URGENCY_LABELS,
    )
    from app.modules.classification.ml.loader import (
        ArtifactLoader,
        ArtifactLoadReport,
        ArtifactPaths,
        LoadedArtifactBundle,
        ModelArtifactManifest,
        ModelLoadState,
    )
    from app.modules.classification.ml.pipeline import (
        LinearSvmPipeline,
        ModelRegistry,
        default_model_registry,
    )
    from app.modules.classification.ml.predictor import PredictionOutcome
    from app.modules.classification.ml.preprocessing import (
        IndonesianTextPreprocessor,
        PreprocessingConfig,
        combine_aspiration_text,
    )
    from app.modules.classification.models import (
        KeputusanValidasiML,
        PrediksiML,
        RiwayatValidasiKlasifikasi,
        StatusInferensiML,
        StatusValidasiML,
        SumberModeML,
    )
    from app.modules.classification.repositories.classification_repository import (
        ClassificationRepository,
    )
    from app.modules.classification.services.classification_service import (
        ClassificationService,
    )

_EXPORTS: dict[str, tuple[str, str]] = {
    "StatusInferensiML": ("app.modules.classification.models", "StatusInferensiML"),
    "StatusValidasiML": ("app.modules.classification.models", "StatusValidasiML"),
    "KeputusanValidasiML": ("app.modules.classification.models", "KeputusanValidasiML"),
    "SumberModeML": ("app.modules.classification.models", "SumberModeML"),
    "PrediksiML": ("app.modules.classification.models", "PrediksiML"),
    "RiwayatValidasiKlasifikasi": ("app.modules.classification.models", "RiwayatValidasiKlasifikasi"),
    "CANONICAL_CATEGORIES": ("app.modules.classification.ml.constants", "CANONICAL_CATEGORIES"),
    "CANONICAL_CATEGORY_NAMES": ("app.modules.classification.ml.constants", "CANONICAL_CATEGORY_NAMES"),
    "CANONICAL_URGENCY_LABELS": ("app.modules.classification.ml.constants", "CANONICAL_URGENCY_LABELS"),
    "CANONICAL_TARGET_UNITS": ("app.modules.classification.ml.constants", "CANONICAL_TARGET_UNITS"),
    "CANONICAL_TARGET_UNIT_SET": ("app.modules.classification.ml.constants", "CANONICAL_TARGET_UNIT_SET"),
    "PreprocessingConfig": ("app.modules.classification.ml.preprocessing", "PreprocessingConfig"),
    "IndonesianTextPreprocessor": ("app.modules.classification.ml.preprocessing", "IndonesianTextPreprocessor"),
    "combine_aspiration_text": ("app.modules.classification.ml.preprocessing", "combine_aspiration_text"),
    "ModelLoadState": ("app.modules.classification.ml.loader", "ModelLoadState"),
    "ModelArtifactManifest": ("app.modules.classification.ml.loader", "ModelArtifactManifest"),
    "ArtifactPaths": ("app.modules.classification.ml.loader", "ArtifactPaths"),
    "LoadedArtifactBundle": ("app.modules.classification.ml.loader", "LoadedArtifactBundle"),
    "ArtifactLoadReport": ("app.modules.classification.ml.loader", "ArtifactLoadReport"),
    "ArtifactLoader": ("app.modules.classification.ml.loader", "ArtifactLoader"),
    "PredictionOutcome": ("app.modules.classification.ml.predictor", "PredictionOutcome"),
    "LinearSvmPipeline": ("app.modules.classification.ml.pipeline", "LinearSvmPipeline"),
    "ModelRegistry": ("app.modules.classification.ml.pipeline", "ModelRegistry"),
    "default_model_registry": ("app.modules.classification.ml.pipeline", "default_model_registry"),
    "ClassificationRepository": (
        "app.modules.classification.repositories.classification_repository",
        "ClassificationRepository",
    ),
    "ClassificationService": (
        "app.modules.classification.services.classification_service",
        "ClassificationService",
    ),
    "classification_router": ("app.modules.classification.api.router", "router"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_path, attr_name = target
    value = getattr(import_module(module_path), attr_name)
    globals()[name] = value
    return value
