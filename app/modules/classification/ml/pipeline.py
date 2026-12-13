"""Runtime ML pipeline runner and thread-safe lifecycle registry for FastAPI."""

from datetime import datetime, timezone
import threading
from typing import Any, Dict, Optional, Tuple

from app.core.logging import get_logger
from app.modules.aspirations.models import UrgensiAspirasi
from app.modules.classification.ml.loader import (
    ArtifactLoader,
    ArtifactLoadReport,
    ArtifactPaths,
    LoadedArtifactBundle,
    ModelLoadState,
)
from app.modules.classification.ml.predictor import (
    PredictionOutcome,
    parse_canonical_urgency,
    predict_single_head,
)
from app.modules.classification.ml.preprocessing import (
    IndonesianTextPreprocessor,
    anonymize_text,
    preprocess_raw_experiment_text,
)
from app.modules.classification.models import StatusInferensiML

logger = get_logger(__name__)


class LinearSvmPipeline:
    """In-memory Linear SVM + TF-IDF inference runner using artifact-matched preprocessing."""

    def __init__(self, bundle: LoadedArtifactBundle) -> None:
        self.bundle = bundle
        self.preprocessor = IndonesianTextPreprocessor(bundle.preprocessing_config)

    def _prepare_inference_text(self, judul: Optional[str], isi: Optional[str]) -> tuple[str, int]:
        # Scrub inline student PII (NIM, email, phone/WA, URL, long IDs) in-memory before vectorization
        if self.bundle.preprocessing_mode == "experiment_raw":
            return preprocess_raw_experiment_text(
                judul,
                isi,
                title_repeat=self.bundle.preprocessing_config.title_repeat,
                anonymize_pii=True,
            )

        anon_j = anonymize_text(judul)
        anon_i = anonymize_text(isi)
        cleaned = self.preprocessor.preprocess_aspiration(anon_j.text, anon_i.text)
        tokens = cleaned.split() if cleaned else []
        return cleaned, len(tokens)

    def predict(self, judul: Optional[str], isi: Optional[str]) -> PredictionOutcome:
        """Run 3-head TF-IDF + LinearSVC inference; never logs raw aspiration text."""
        prepared_text, token_count = self._prepare_inference_text(judul, isi)
        if not prepared_text or token_count == 0:
            return PredictionOutcome(
                status_inferensi=StatusInferensiML.GAGAL,
                model_version=self.bundle.model_version,
                preprocessed_token_count=0,
                failure_reason="EMPTY_PREPROCESSED_TEXT",
            )

        try:
            features = self.bundle.vectorizer.transform([prepared_text])

            predicted_category: Optional[str] = None
            prob_category: Optional[float] = None
            if self.bundle.category_model is not None:
                predicted_category, prob_category = predict_single_head(
                    self.bundle.category_model,
                    features,
                )

            predicted_urgency: Optional[UrgensiAspirasi] = None
            prob_urgency: Optional[float] = None
            if self.bundle.priority_model is not None:
                raw_urg_label, prob_urg = predict_single_head(
                    self.bundle.priority_model,
                    features,
                )
                if raw_urg_label is not None:
                    predicted_urgency = parse_canonical_urgency(raw_urg_label)
                    if predicted_urgency is not None:
                        prob_urgency = prob_urg

            predicted_unit: Optional[str] = None
            prob_unit: Optional[float] = None
            if self.bundle.target_unit_model is not None:
                predicted_unit, prob_unit = predict_single_head(
                    self.bundle.target_unit_model,
                    features,
                )

            if (
                predicted_category is None
                and predicted_urgency is None
                and predicted_unit is None
            ):
                return PredictionOutcome(
                    status_inferensi=StatusInferensiML.GAGAL,
                    model_version=self.bundle.model_version,
                    preprocessed_token_count=token_count,
                    failure_reason="NO_DISCRETE_PREDICTION_PRODUCED",
                )

            return PredictionOutcome(
                status_inferensi=StatusInferensiML.BERHASIL,
                kategori_label=predicted_category,
                urgensi=predicted_urgency,
                unit_tujuan=predicted_unit,
                prob_kategori=prob_category,
                prob_urgensi=prob_urgency,
                prob_unit_tujuan=prob_unit,
                model_version=self.bundle.model_version,
                preprocessed_token_count=token_count,
                failure_reason=None,
            )
        except Exception as exc:
            logger.warning(
                "Linear SVM inference failed gracefully (model_version=%s, error=%s)",
                self.bundle.model_version,
                type(exc).__name__,
            )
            return PredictionOutcome(
                status_inferensi=StatusInferensiML.GAGAL,
                model_version=self.bundle.model_version,
                preprocessed_token_count=token_count,
                failure_reason=f"INFERENCE_EXCEPTION:{type(exc).__name__}",
            )


class ModelRegistry:
    """Thread-safe runtime registry managing lifecycle loading/unloading of ML artifacts."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._report: ArtifactLoadReport = ArtifactLoadReport(
            state=ModelLoadState.NOT_LOADED,
            model_version=None,
            manifest_present=False,
            vectorizer_loaded=False,
        )
        self._pipeline: Optional[LinearSvmPipeline] = None
        self._checked_at: Optional[datetime] = None

    @property
    def state(self) -> ModelLoadState:
        with self._lock:
            return self._report.state

    @property
    def report(self) -> ArtifactLoadReport:
        with self._lock:
            return self._report

    @property
    def is_available(self) -> bool:
        with self._lock:
            return self._pipeline is not None and self._report.state in {
                ModelLoadState.READY,
                ModelLoadState.DEGRADED,
            }

    def load(self, paths: Optional[ArtifactPaths] = None) -> ArtifactLoadReport:
        """Load and validate artifacts into memory without blocking application startup."""
        report = ArtifactLoader.load(paths)
        pipeline = LinearSvmPipeline(report.bundle) if report.bundle is not None else None
        checked_at = datetime.now(timezone.utc)
        with self._lock:
            self._report = report
            self._pipeline = pipeline
            self._checked_at = checked_at

        if report.state == ModelLoadState.READY:
            logger.info(
                "ML classification artifacts loaded (state=%s, model_version=%s, manifest=%s)",
                report.state.value,
                report.model_version,
                report.manifest_present,
            )
        elif report.state == ModelLoadState.DEGRADED:
            logger.warning(
                "ML classification artifacts partially loaded (state=%s, model_version=%s, code=%s)",
                report.state.value,
                report.model_version,
                report.error_code,
            )
        else:
            logger.info(
                "ML classification artifacts unavailable; graceful degradation active (code=%s)",
                report.error_code,
            )
        return report

    def load_from_settings(self) -> ArtifactLoadReport:
        """Load artifacts using current `app.core.config.settings`."""
        return self.load(ArtifactPaths.from_settings())

    def unload(self) -> None:
        """Clear in-memory model references cleanly during shutdown or reload."""
        with self._lock:
            self._pipeline = None
            self._checked_at = datetime.now(timezone.utc)
            self._report = ArtifactLoadReport(
                state=ModelLoadState.NOT_LOADED,
                model_version=None,
                manifest_present=False,
                vectorizer_loaded=False,
            )

    def predict(self, judul: Optional[str], isi: Optional[str]) -> PredictionOutcome:
        """Run discrete inference using active bundle or degrade gracefully when unavailable."""
        with self._lock:
            pipeline = self._pipeline
            current_report = self._report
        if pipeline is None:
            return PredictionOutcome(
                status_inferensi=StatusInferensiML.GAGAL,
                model_version=current_report.model_version,
                preprocessed_token_count=0,
                failure_reason=current_report.error_code or "MODEL_UNAVAILABLE",
            )
        return pipeline.predict(judul, isi)

    def allowed_target_units(self) -> Tuple[str, ...]:
        """Return loaded target unit classes if available on active bundle."""
        with self._lock:
            if self._pipeline is None:
                return ()
            return self._pipeline.bundle.target_unit_classes

    def status_snapshot(self) -> Dict[str, Any]:
        """Return non-sensitive diagnostic readiness summary of loaded ML artifacts."""
        with self._lock:
            rep = self._report
            return {
                "state": rep.state.value,
                "model_version": rep.model_version,
                "manifest_present": rep.manifest_present,
                "vectorizer_loaded": rep.vectorizer_loaded,
                "error_code": rep.error_code,
                "bundle_format": rep.bundle_format,
                "preprocessing_mode": rep.preprocessing_mode,
                "checksum_verified": bool(rep.checksum_verified),
                "sklearn_compatible": bool(rep.sklearn_compatible),
                "sklearn_version": rep.sklearn_version,
                "checked_at": self._checked_at,
                "warnings": list(rep.warnings),
                "targets": {
                    name: {
                        "enabled": st.enabled,
                        "loaded": st.loaded,
                        "classes_count": st.classes_count,
                        "calibrated": st.calibrated,
                        "error_code": st.error_code,
                    }
                    for name, st in rep.targets.items()
                },
            }


default_model_registry = ModelRegistry()
