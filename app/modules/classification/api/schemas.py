"""Pydantic DTOs for Linear SVM + TF-IDF predictions, HITL validation, and re-classification.

Exposes optional calibrated sigmoid probabilities (`CalibratedClassifierCV`) from the final
experiment artifact while excluding uncalibrated raw `decision_function` scores (D-09) and PII.
"""

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.aspirations.models import UrgensiAspirasi
from app.modules.classification.models import KeputusanValidasiML


def _clean_optional_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class ClassificationActorSummary(BaseModel):
    """Minimal validator identity shown in HITL classification audit logs."""

    id: int
    nama: str
    role: str


class MlPredictionItem(BaseModel):
    """Append-only Linear SVM + TF-IDF prediction record with optional calibrated probabilities."""

    id: int
    aspirasi_id: int
    prediksi_kategori_id: Optional[int] = None
    prediksi_kategori_nama: Optional[str] = None
    prediksi_urgensi: Optional[str] = None
    prediksi_unit_tujuan_id: Optional[int] = None
    prediksi_unit_tujuan: Optional[str] = None
    prob_kategori: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    prob_urgensi: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    prob_unit_tujuan: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    status_inferensi: str
    status_validasi: str
    model_version: Optional[str] = None
    pesan_error_ringkas: Optional[str] = None
    created_at: datetime


class ClassificationValidationHistoryItem(BaseModel):
    """Immutable append-only Human-in-the-Loop validation/correction audit record."""

    id: int
    aspirasi_id: int
    prediksi_ml_id: Optional[int] = None
    keputusan: str
    sumber_mode: str
    awal_kategori_id: Optional[int] = None
    awal_kategori_nama: Optional[str] = None
    awal_urgensi: Optional[str] = None
    awal_unit_tujuan_id: Optional[int] = None
    awal_unit_tujuan: Optional[str] = None
    final_kategori_id: int
    final_kategori_nama: Optional[str] = None
    final_urgensi: str
    final_unit_tujuan_id: Optional[int] = None
    final_unit_tujuan: Optional[str] = None
    catatan: Optional[str] = None
    validator: Optional[ClassificationActorSummary] = None
    created_at: datetime


class CurrentClassificationState(BaseModel):
    """Current operational classification stored on `aspirasi`, separate from ML predictions."""

    kategori_id: Optional[int] = None
    kategori_nama: Optional[str] = None
    urgensi: str
    unit_tujuan_id: Optional[int] = None
    unit_tujuan: Optional[str] = None
    is_human_validated: bool
    last_validated_at: Optional[datetime] = None


class MlTargetReadiness(BaseModel):
    """Non-sensitive runtime availability status for an individual ML classification target."""

    enabled: bool
    loaded: bool
    classes_count: int
    calibrated: bool = False
    error_code: Optional[str] = None


class MlModelReadinessSummary(BaseModel):
    """Non-sensitive diagnostic readiness summary of the active ML registry."""

    state: str
    model_version: Optional[str] = None
    manifest_present: bool
    vectorizer_loaded: bool
    error_code: Optional[str] = None
    bundle_format: Optional[str] = None
    preprocessing_mode: Optional[str] = None
    checksum_verified: bool = False
    sklearn_compatible: bool = True
    sklearn_version: Optional[str] = None
    checked_at: Optional[datetime] = None
    warnings: List[str] = Field(default_factory=list)
    targets: Dict[str, MlTargetReadiness] = Field(default_factory=dict)


class ValidateClassificationRequest(BaseModel):
    """Payload for POST /api/v1/dashboard/aspirations/{aspiration_id}/classification/validate.

    Supports:
    - `keputusan='approved'`: approve latest complete successful ML prediction (kategori & urgensi).
    - `keputusan='corrected'`: override ML recommendation OR perform manual classification when
      ML prediction is unavailable or failed.
    """

    model_config = ConfigDict(extra="forbid")

    keputusan: KeputusanValidasiML = Field(
        ...,
        description="Keputusan validasi HITL: 'approved' (setujui prediksi ML) atau 'corrected' (koreksi/manual)",
    )
    final_kategori_id: Optional[int] = Field(
        default=None,
        ge=1,
        description="ID kategori master aktif final (wajib saat keputusan='corrected'; opsional saat 'approved')",
    )
    final_urgensi: Optional[UrgensiAspirasi] = Field(
        default=None,
        description="Tingkat urgensi final (wajib saat keputusan='corrected'; opsional saat 'approved')",
    )
    final_unit_tujuan: Optional[str] = Field(
        default=None,
        max_length=150,
        description="Unit tujuan final (salah satu dari 13 unit tujuan resmi)",
    )
    catatan: Optional[str] = Field(
        default=None,
        max_length=2000,
        description="Catatan atau alasan validasi/koreksi klasifikasi",
    )

    @field_validator("final_unit_tujuan", "catatan")
    @classmethod
    def strip_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def validate_decision_fields(self) -> "ValidateClassificationRequest":
        if self.keputusan == KeputusanValidasiML.CORRECTED:
            if self.final_kategori_id is None:
                raise ValueError(
                    "final_kategori_id wajib diisi untuk keputusan 'corrected' atau penetapan manual."
                )
            if self.final_urgensi is None:
                raise ValueError(
                    "final_urgensi wajib diisi untuk keputusan 'corrected' atau penetapan manual."
                )
        return self


class ClassificationOverviewResponse(BaseModel):
    """Response for GET /api/v1/dashboard/aspirations/{aspiration_id}/classification."""

    aspiration_id: int
    kode_pelacakan: str
    status_verifikasi: str
    status: str
    current_classification: CurrentClassificationState
    prediksi_ml_terbaru: Optional[MlPredictionItem] = None
    riwayat_prediksi_ml: List[MlPredictionItem]
    riwayat_validasi_klasifikasi: List[ClassificationValidationHistoryItem]
    model_readiness: MlModelReadinessSummary


class ValidateClassificationResponse(BaseModel):
    """Response for POST /api/v1/dashboard/aspirations/{aspiration_id}/classification/validate."""

    aspiration_id: int
    kode_pelacakan: str
    current_classification: CurrentClassificationState
    validation: ClassificationValidationHistoryItem
    prediksi_ml_terbaru: Optional[MlPredictionItem] = None
    riwayat_prediksi_ml: List[MlPredictionItem]
    riwayat_validasi_klasifikasi: List[ClassificationValidationHistoryItem]
    message: str


class ReclassifyAspirationResponse(BaseModel):
    """Response for POST /api/v1/dashboard/aspirations/{aspiration_id}/reclassify."""

    aspiration_id: int
    kode_pelacakan: str
    prediction: MlPredictionItem
    prediksi_count: int
    current_classification: CurrentClassificationState
    human_decision_preserved: bool
    riwayat_prediksi_ml: List[MlPredictionItem]
    riwayat_validasi_klasifikasi: List[ClassificationValidationHistoryItem]
    message: str
