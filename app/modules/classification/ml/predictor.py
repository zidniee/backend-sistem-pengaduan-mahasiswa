"""Pure inference helpers for 3-head Linear SVM + TF-IDF classification.

Extracts discrete class labels and optional calibrated probabilities exclusively
from `CalibratedClassifierCV.predict_proba()` (never converts raw `decision_function`
margins into percentages).
"""

from dataclasses import dataclass
from typing import Any, Optional

from sklearn.calibration import CalibratedClassifierCV

from app.modules.aspirations.models import UrgensiAspirasi
from app.modules.classification.models import StatusInferensiML


@dataclass(frozen=True)
class PredictionOutcome:
    """Discrete Linear SVM + TF-IDF prediction result with optional calibrated probabilities."""

    status_inferensi: StatusInferensiML
    kategori_label: Optional[str] = None
    urgensi: Optional[UrgensiAspirasi] = None
    unit_tujuan: Optional[str] = None
    prob_kategori: Optional[float] = None
    prob_urgensi: Optional[float] = None
    prob_unit_tujuan: Optional[float] = None
    model_version: Optional[str] = None
    preprocessed_token_count: int = 0
    failure_reason: Optional[str] = None


def parse_canonical_urgency(raw_label: Any) -> Optional[UrgensiAspirasi]:
    """Map predicted urgency string to canonical `UrgensiAspirasi` enum."""
    cleaned = str(raw_label).strip()
    for member in UrgensiAspirasi:
        if member.value.lower() == cleaned.lower():
            return member
    return None


def extract_calibrated_probability(
    estimator: Any,
    features: Any,
    predicted_label: str,
) -> Optional[float]:
    """Return calibrated probability for `predicted_label` only if estimator is `CalibratedClassifierCV`."""
    if not isinstance(estimator, CalibratedClassifierCV) or not hasattr(estimator, "predict_proba"):
        return None
    proba_row = estimator.predict_proba(features)[0]
    classes = [str(c).strip() for c in getattr(estimator, "classes_", ())]
    if predicted_label not in classes:
        return None
    idx = classes.index(predicted_label)
    prob = max(0.0, min(1.0, float(proba_row[idx])))
    return round(prob, 4)


def predict_single_head(estimator: Any, features: Any) -> tuple[Optional[str], Optional[float]]:
    """Run discrete prediction and calibrated probability extraction for one estimator head."""
    raw_pred = estimator.predict(features)[0]
    label_str = str(raw_pred).strip()
    if not label_str:
        return None, None
    prob = extract_calibrated_probability(estimator, features, label_str)
    return label_str, prob
