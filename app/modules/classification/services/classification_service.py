"""Business service for post-submit ML inference, HITL classification validation, and re-classification.

Enforces:
- Strict separation between immutable ML recommendations (`prediksi_ml`) and human decisions
  (`aspirasi` + `riwayat_validasi_klasifikasi`).
- Append-only prediction history so re-classification never overwrites prior predictions.
- Graceful degradation when artifacts are unavailable or inference fails (zero fabricated fallbacks).
- O-01 / O-02 boundaries (dynamic master category lookup; calibrated target-unit inference when artifact enabled).
- Optional calibrated probabilities from `CalibratedClassifierCV` without uncalibrated raw `decision_function` confidence scores (D-09), plus zero logging of raw aspiration text or reporter PII.
"""

import re
from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    ConflictException,
    NotFoundException,
    ServiceUnavailableException,
    ValidationException,
)
from app.core.logging import get_logger
from app.modules.aspirations.models import (
    Aspirasi,
    StatusAspirasi,
    StatusVerifikasi,
)
from app.modules.classification.ml.constants import CANONICAL_TARGET_UNIT_SET
from app.modules.classification.models import (
    KeputusanValidasiML,
    PrediksiML,
    RiwayatValidasiKlasifikasi,
    StatusInferensiML,
    StatusValidasiML,
    SumberModeML,
)
from app.modules.classification.ml.pipeline import ModelRegistry, default_model_registry
from app.modules.classification.ml.predictor import PredictionOutcome
from app.modules.classification.repositories.classification_repository import ClassificationRepository
from app.modules.master.models import UnitTujuan
from app.modules.master.query_helpers import (
    TargetUnitFilterSpec,
    build_target_unit_filter_spec,
)
from app.modules.classification.api.schemas import (
    ClassificationActorSummary,
    ClassificationOverviewResponse,
    ClassificationValidationHistoryItem,
    CurrentClassificationState,
    MlModelReadinessSummary,
    MlPredictionItem,
    MlTargetReadiness,
    ReclassifyAspirationResponse,
    ValidateClassificationRequest,
    ValidateClassificationResponse,
)
from app.modules.rbac.service import AuthorizationContext
from app.modules.users.models import Pengguna

logger = get_logger(__name__)

_SAFE_ERROR_CODE_RE = re.compile(r"[^A-Za-z0-9_.:/\- ]+")


def _sanitize_error_reason(raw_reason: Optional[str]) -> Optional[str]:
    """Normalize failure reason into a short, non-sensitive technical code (max 255 chars)."""
    if not raw_reason:
        return None
    cleaned = _SAFE_ERROR_CODE_RE.sub("_", str(raw_reason).strip()).strip()
    if not cleaned:
        return None
    return cleaned[:255]


class ClassificationService:
    """Service orchestrating ML prediction recording, HITL validation, and re-classification."""

    # -----------------------------------------------------------------------
    # Shared Serialization Helpers (also reused by WorkflowService)
    # -----------------------------------------------------------------------

    @staticmethod
    def serialize_actor(user: Optional[Pengguna]) -> Optional[ClassificationActorSummary]:
        if user is None:
            return None
        return ClassificationActorSummary(
            id=user.id,
            nama=user.nama,
            role=user.peran.value if hasattr(user.peran, "value") else str(user.peran),
        )

    @staticmethod
    def serialize_prediction(row: PrediksiML) -> MlPredictionItem:
        return MlPredictionItem(
            id=row.id,
            aspirasi_id=row.aspirasi_id,
            prediksi_kategori_id=row.prediksi_kategori_id,
            prediksi_kategori_nama=(
                row.prediksi_kategori.nama if row.prediksi_kategori is not None else None
            ),
            prediksi_urgensi=row.prediksi_urgensi.value if row.prediksi_urgensi is not None else None,
            prediksi_unit_tujuan_id=row.prediksi_unit_tujuan_id,
            prediksi_unit_tujuan=row.prediksi_unit_tujuan,
            prob_kategori=float(row.prob_kategori) if row.prob_kategori is not None else None,
            prob_urgensi=float(row.prob_urgensi) if row.prob_urgensi is not None else None,
            prob_unit_tujuan=(
                float(row.prob_unit_tujuan) if row.prob_unit_tujuan is not None else None
            ),
            status_inferensi=row.status_inferensi.value,
            status_validasi=row.status_validasi.value,
            model_version=row.model_version,
            pesan_error_ringkas=row.pesan_error_ringkas,
            created_at=row.created_at,
        )

    @classmethod
    def serialize_prediction_history(cls, rows: List[PrediksiML]) -> List[MlPredictionItem]:
        active = [r for r in rows if r.deleted_at is None]
        active.sort(key=lambda r: (r.created_at, r.id))
        return [cls.serialize_prediction(r) for r in active]

    @classmethod
    def serialize_validation(
        cls,
        row: RiwayatValidasiKlasifikasi,
    ) -> ClassificationValidationHistoryItem:
        return ClassificationValidationHistoryItem(
            id=row.id,
            aspirasi_id=row.aspirasi_id,
            prediksi_ml_id=row.prediksi_ml_id,
            keputusan=row.keputusan.value,
            sumber_mode=row.sumber_mode.value,
            awal_kategori_id=row.awal_kategori_id,
            awal_kategori_nama=row.awal_kategori.nama if row.awal_kategori is not None else None,
            awal_urgensi=row.awal_urgensi.value if row.awal_urgensi is not None else None,
            awal_unit_tujuan_id=row.awal_unit_tujuan_id,
            awal_unit_tujuan=row.awal_unit_tujuan,
            final_kategori_id=row.final_kategori_id,
            final_kategori_nama=row.final_kategori.nama if row.final_kategori is not None else None,
            final_urgensi=row.final_urgensi.value,
            final_unit_tujuan_id=row.final_unit_tujuan_id,
            final_unit_tujuan=row.final_unit_tujuan,
            catatan=row.catatan,
            validator=cls.serialize_actor(row.pengguna),
            created_at=row.created_at,
        )

    @classmethod
    def serialize_validation_history(
        cls,
        rows: List[RiwayatValidasiKlasifikasi],
    ) -> List[ClassificationValidationHistoryItem]:
        active = [r for r in rows if r.deleted_at is None]
        active.sort(key=lambda r: (r.created_at, r.id))
        return [cls.serialize_validation(r) for r in active]

    @staticmethod
    def build_current_classification_state(aspiration: Aspirasi) -> CurrentClassificationState:
        active_validations = [
            r for r in (aspiration.riwayat_validasi_klasifikasi or []) if r.deleted_at is None
        ]
        active_validations.sort(key=lambda r: (r.created_at, r.id))
        last_validated_at = active_validations[-1].created_at if active_validations else None
        return CurrentClassificationState(
            kategori_id=aspiration.kategori_id,
            kategori_nama=aspiration.kategori.nama if aspiration.kategori is not None else None,
            urgensi=aspiration.urgensi.value,
            unit_tujuan_id=aspiration.unit_tujuan_id,
            unit_tujuan=aspiration.unit_tujuan,
            is_human_validated=len(active_validations) > 0,
            last_validated_at=last_validated_at,
        )

    @staticmethod
    def build_model_readiness(registry: ModelRegistry) -> MlModelReadinessSummary:
        snap = registry.status_snapshot()
        raw_targets = snap.get("targets") or {}
        targets = {
            name: MlTargetReadiness(
                enabled=bool(t.get("enabled", False)),
                loaded=bool(t.get("loaded", False)),
                classes_count=int(t.get("classes_count", 0)),
                calibrated=bool(t.get("calibrated", False)),
                error_code=t.get("error_code"),
            )
            for name, t in raw_targets.items()
        }
        return MlModelReadinessSummary(
            state=str(snap.get("state", "not_loaded")),
            model_version=snap.get("model_version"),
            manifest_present=bool(snap.get("manifest_present", False)),
            vectorizer_loaded=bool(snap.get("vectorizer_loaded", False)),
            error_code=snap.get("error_code"),
            bundle_format=snap.get("bundle_format"),
            preprocessing_mode=snap.get("preprocessing_mode"),
            checksum_verified=bool(snap.get("checksum_verified", False)),
            sklearn_compatible=bool(snap.get("sklearn_compatible", True)),
            sklearn_version=snap.get("sklearn_version"),
            checked_at=snap.get("checked_at"),
            warnings=list(snap.get("warnings") or []),
            targets=targets,
        )

    # -----------------------------------------------------------------------
    # Internal Prediction Construction Helper (Shared by Submit & Reclassify)
    # -----------------------------------------------------------------------

    @staticmethod
    async def _build_prediction_row(
        session: AsyncSession,
        *,
        aspiration_id: int,
        outcome: PredictionOutcome,
    ) -> PrediksiML:
        """Map a `PredictionOutcome` to an immutable `PrediksiML` ORM row."""
        if outcome.status_inferensi != StatusInferensiML.BERHASIL:
            return PrediksiML(
                aspirasi_id=aspiration_id,
                prediksi_kategori_id=None,
                prediksi_urgensi=None,
                prediksi_unit_tujuan=None,
                prob_kategori=None,
                prob_urgensi=None,
                prob_unit_tujuan=None,
                status_inferensi=StatusInferensiML.GAGAL,
                status_validasi=StatusValidasiML.PENDING,
                model_version=outcome.model_version,
                pesan_error_ringkas=_sanitize_error_reason(
                    outcome.failure_reason or "MODEL_INFERENCE_FAILED"
                ),
            )

        resolved_category_id: Optional[int] = None
        category_unmapped = False
        if outcome.kategori_label is not None:
            matched_cat = await ClassificationRepository.resolve_active_category_by_label(
                session,
                outcome.kategori_label,
            )
            if matched_cat is not None:
                resolved_category_id = matched_cat.id
            else:
                category_unmapped = True

        resolved_urgency = outcome.urgensi
        unit_enabled = bool(settings.ML_ENABLE_TARGET_UNIT)
        raw_unit_label = (
            outcome.unit_tujuan.strip()
            if (unit_enabled and outcome.unit_tujuan and outcome.unit_tujuan.strip())
            else None
        )
        resolved_unit_id: Optional[int] = None
        unit_error_marker: Optional[str] = None
        if raw_unit_label is not None:
            matched_unit, unit_error_marker = await ClassificationRepository.resolve_target_unit_for_ml(
                session,
                raw_unit_label,
            )
            if matched_unit is not None:
                resolved_unit_id = matched_unit.id

        prob_kategori = outcome.prob_kategori if resolved_category_id is not None else None
        prob_urgensi = outcome.prob_urgensi if resolved_urgency is not None else None
        prob_unit_tujuan = outcome.prob_unit_tujuan if raw_unit_label is not None else None

        error_markers: list[str] = []
        if category_unmapped:
            error_markers.append("CATEGORY_LABEL_UNMAPPED")
        if unit_error_marker:
            error_markers.append(unit_error_marker)

        if resolved_category_id is None and resolved_urgency is None and raw_unit_label is None:
            return PrediksiML(
                aspirasi_id=aspiration_id,
                prediksi_kategori_id=None,
                prediksi_urgensi=None,
                prediksi_unit_tujuan_id=None,
                prediksi_unit_tujuan=None,
                prob_kategori=None,
                prob_urgensi=None,
                prob_unit_tujuan=None,
                status_inferensi=StatusInferensiML.GAGAL,
                status_validasi=StatusValidasiML.PENDING,
                model_version=outcome.model_version,
                pesan_error_ringkas=(
                    "|".join(error_markers) if error_markers else "NO_DISCRETE_PREDICTION_PRODUCED"
                ),
            )

        return PrediksiML(
            aspirasi_id=aspiration_id,
            prediksi_kategori_id=resolved_category_id,
            prediksi_urgensi=resolved_urgency,
            prediksi_unit_tujuan_id=resolved_unit_id,
            prediksi_unit_tujuan=raw_unit_label,
            prob_kategori=prob_kategori,
            prob_urgensi=prob_urgensi,
            prob_unit_tujuan=prob_unit_tujuan,
            status_inferensi=StatusInferensiML.BERHASIL,
            status_validasi=StatusValidasiML.PENDING,
            model_version=outcome.model_version,
            pesan_error_ringkas="|".join(error_markers) if error_markers else None,
        )

    # -----------------------------------------------------------------------
    # 1. Post-Submit Non-Blocking ML Inference Persistence
    # -----------------------------------------------------------------------

    @classmethod
    async def classify_after_submit(
        cls,
        session: AsyncSession,
        *,
        aspiration_id: int,
        judul: Optional[str],
        isi: Optional[str],
        registry: Optional[ModelRegistry] = None,
    ) -> PrediksiML:
        """Run Linear SVM + TF-IDF inference after aspiration commit and persist to `prediksi_ml`.

        Runs in its own isolated DB commit; NEVER modifies `aspirasi` columns and NEVER logs
        raw aspiration text or reporter PII.
        """
        active_registry = registry or default_model_registry
        outcome = active_registry.predict(judul, isi)
        prediction_row = await cls._build_prediction_row(
            session,
            aspiration_id=aspiration_id,
            outcome=outcome,
        )
        await ClassificationRepository.create_prediction(session, prediction_row)
        await session.commit()

        logger.info(
            "Post-submit ML prediction recorded (aspiration_id=%d, prediction_id=%d, "
            "status_inferensi=%s, model_version=%s, error_code=%s)",
            aspiration_id,
            prediction_row.id,
            prediction_row.status_inferensi.value,
            prediction_row.model_version,
            prediction_row.pesan_error_ringkas,
        )
        return prediction_row

    # -----------------------------------------------------------------------
    # 2. Classification Inspection (Koordinator — classification.validate)
    # -----------------------------------------------------------------------

    @classmethod
    async def get_aspiration_classification(
        cls,
        session: AsyncSession,
        *,
        aspiration_id: int,
        registry: Optional[ModelRegistry] = None,
    ) -> ClassificationOverviewResponse:
        aspiration = await ClassificationRepository.get_aspiration_for_classification(
            session,
            aspiration_id,
        )
        if aspiration is None:
            raise NotFoundException(
                message="Aspirasi tidak ditemukan.",
                code="ASPIRATION_NOT_FOUND",
            )

        active_registry = registry or default_model_registry
        pred_history = cls.serialize_prediction_history(aspiration.prediksi_ml_history)
        val_history = cls.serialize_validation_history(aspiration.riwayat_validasi_klasifikasi)
        latest_pred = pred_history[-1] if pred_history else None

        return ClassificationOverviewResponse(
            aspiration_id=aspiration.id,
            kode_pelacakan=aspiration.kode_pelacakan,
            status_verifikasi=aspiration.status_verifikasi.value,
            status=aspiration.status.value,
            current_classification=cls.build_current_classification_state(aspiration),
            prediksi_ml_terbaru=latest_pred,
            riwayat_prediksi_ml=pred_history,
            riwayat_validasi_klasifikasi=val_history,
            model_readiness=cls.build_model_readiness(active_registry),
        )

    # -----------------------------------------------------------------------
    # 3. Human-in-the-Loop Validation / Correction / Manual Classification
    # -----------------------------------------------------------------------

    @staticmethod
    def resolve_allowed_target_units(registry: Optional[ModelRegistry] = None) -> frozenset[str]:
        active_registry = registry or default_model_registry
        loaded_units = active_registry.allowed_target_units()
        if loaded_units:
            return CANONICAL_TARGET_UNIT_SET | frozenset(loaded_units)
        return CANONICAL_TARGET_UNIT_SET

    @classmethod
    def validate_target_unit_value(
        cls,
        raw_unit: Optional[str],
        *,
        registry: Optional[ModelRegistry] = None,
    ) -> Optional[str]:
        if raw_unit is None:
            return None
        cleaned = raw_unit.strip()
        if not cleaned:
            return None
        allowed = cls.resolve_allowed_target_units(registry)
        lookup = {u.lower(): u for u in allowed}
        canonical = lookup.get(cleaned.lower())
        if canonical is None:
            raise ValidationException(
                message="Unit tujuan tidak valid atau tidak terdaftar dalam daftar unit resmi.",
                code="INVALID_TARGET_UNIT",
            )
        return canonical

    @classmethod
    async def resolve_active_target_unit(
        cls,
        session: AsyncSession,
        raw_unit: Optional[str],
    ) -> Optional[UnitTujuan]:
        """Resolve active DB target unit (`kode`, `nama`, or `ml_class_label`) for operational writes."""
        if raw_unit is None:
            return None
        cleaned = raw_unit.strip()
        if not cleaned:
            return None
        unit = await ClassificationRepository.resolve_active_target_unit_for_write(
            session,
            cleaned,
        )
        if unit is None:
            raise ValidationException(
                message="Unit tujuan tidak valid, tidak terdaftar, atau sedang nonaktif.",
                code="INVALID_TARGET_UNIT",
            )
        return unit

    @classmethod
    async def resolve_filter_target_unit(
        cls,
        session: AsyncSession,
        raw_unit: Optional[str],
    ) -> Optional[UnitTujuan]:
        """Resolve any DB target unit (active or inactive) for historical read filtering."""
        if raw_unit is None:
            return None
        cleaned = raw_unit.strip()
        if not cleaned or cleaned.lower() == "all":
            return None
        unit = await ClassificationRepository.resolve_target_unit_for_filter(
            session,
            cleaned,
        )
        if unit is None:
            raise ValidationException(
                message="Unit tujuan filter tidak dikenal.",
                code="INVALID_TARGET_UNIT",
            )
        return unit

    @classmethod
    async def resolve_filter_target_unit_spec(
        cls,
        session: AsyncSession,
        raw_unit: Optional[str],
    ) -> Optional[TargetUnitFilterSpec]:
        """Resolve filter target unit into `TargetUnitFilterSpec` (with legacy snapshot support)."""
        unit = await cls.resolve_filter_target_unit(session, raw_unit)
        if unit is None:
            return None
        return build_target_unit_filter_spec(unit, raw_unit)

    @classmethod
    async def validate_classification(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        aspiration_id: int,
        payload: ValidateClassificationRequest,
        registry: Optional[ModelRegistry] = None,
    ) -> ValidateClassificationResponse:
        aspiration = await ClassificationRepository.get_aspiration_for_classification(
            session,
            aspiration_id,
        )
        if aspiration is None:
            raise NotFoundException(
                message="Aspirasi tidak ditemukan.",
                code="ASPIRATION_NOT_FOUND",
            )

        if (
            aspiration.status_verifikasi == StatusVerifikasi.DITOLAK
            or aspiration.status == StatusAspirasi.DITOLAK
        ):
            raise ConflictException(
                message="Klasifikasi tidak dapat divalidasi pada aspirasi yang sudah ditolak.",
                code="ASPIRATION_ALREADY_REJECTED",
            )

        if payload.final_unit_tujuan is not None and not settings.ML_ENABLE_TARGET_UNIT:
            raise ValidationException(
                message=(
                    "Target klasifikasi unit_tujuan sedang dinonaktifkan oleh konfigurasi runtime."
                ),
                code="TARGET_UNIT_DISABLED",
            )

        latest_pred = aspiration.latest_prediksi_ml
        selected_unit: Optional[UnitTujuan] = None
        if settings.ML_ENABLE_TARGET_UNIT and payload.final_unit_tujuan is not None:
            selected_unit = await cls.resolve_active_target_unit(
                session,
                payload.final_unit_tujuan,
            )

        final_unit_tujuan_id: Optional[int] = None
        final_unit_tujuan: Optional[str] = None

        if payload.keputusan == KeputusanValidasiML.APPROVED:
            if (
                latest_pred is None
                or latest_pred.status_inferensi != StatusInferensiML.BERHASIL
                or latest_pred.prediksi_kategori_id is None
                or latest_pred.prediksi_urgensi is None
            ):
                raise ConflictException(
                    message=(
                        "Belum ada prediksi ML yang lengkap dan berhasil untuk disetujui. "
                        "Gunakan keputusan 'corrected' untuk penetapan klasifikasi manual."
                    ),
                    code="NO_VALID_ML_PREDICTION_TO_APPROVE",
                )

            pred_unit_row: Optional[UnitTujuan] = None
            if settings.ML_ENABLE_TARGET_UNIT:
                if latest_pred.prediksi_unit_tujuan_id is not None:
                    pred_unit_row = await ClassificationRepository.get_target_unit_by_id(
                        session,
                        latest_pred.prediksi_unit_tujuan_id,
                        active_only=True,
                    )
                    if pred_unit_row is None:
                        raise ConflictException(
                            message=(
                                "Unit tujuan hasil prediksi ML saat ini nonaktif atau telah diarsipkan. "
                                "Gunakan keputusan 'corrected' untuk memilih unit tujuan aktif."
                            ),
                            code="PREDICTED_TARGET_UNIT_INACTIVE",
                        )
                elif latest_pred.prediksi_unit_tujuan is not None:
                    is_inactive_marker = "TARGET_UNIT_INACTIVE" in (
                        latest_pred.pesan_error_ringkas or ""
                    )
                    raise ConflictException(
                        message=(
                            "Unit tujuan hasil prediksi ML saat ini nonaktif atau telah diarsipkan. "
                            "Gunakan keputusan 'corrected' untuk memilih unit tujuan aktif."
                            if is_inactive_marker
                            else "Label unit tujuan hasil prediksi ML belum terpetakan ke unit aktif. "
                            "Gunakan keputusan 'corrected' untuk memilih unit tujuan aktif."
                        ),
                        code=(
                            "PREDICTED_TARGET_UNIT_INACTIVE"
                            if is_inactive_marker
                            else "PREDICTED_TARGET_UNIT_UNRESOLVED"
                        ),
                    )

            if (
                (
                    payload.final_kategori_id is not None
                    and payload.final_kategori_id != latest_pred.prediksi_kategori_id
                )
                or (
                    payload.final_urgensi is not None
                    and payload.final_urgensi != latest_pred.prediksi_urgensi
                )
                or (
                    settings.ML_ENABLE_TARGET_UNIT
                    and selected_unit is not None
                    and pred_unit_row is not None
                    and selected_unit.id != pred_unit_row.id
                )
            ):
                raise ValidationException(
                    message=(
                        "Nilai final berbeda dari hasil prediksi ML terbaru. "
                        "Gunakan keputusan 'corrected' untuk mengoreksi prediksi."
                    ),
                    code="CLASSIFICATION_APPROVAL_MISMATCH",
                )

            final_kategori_id = latest_pred.prediksi_kategori_id
            final_urgensi = latest_pred.prediksi_urgensi
            if settings.ML_ENABLE_TARGET_UNIT and pred_unit_row is not None:
                final_unit_tujuan_id = pred_unit_row.id
                final_unit_tujuan = pred_unit_row.nama

            active_cat = await ClassificationRepository.get_active_category_by_id(
                session,
                final_kategori_id,
            )
            if active_cat is None:
                raise ConflictException(
                    message=(
                        "Kategori hasil prediksi ML sudah tidak aktif. "
                        "Gunakan keputusan 'corrected' untuk memilih kategori aktif."
                    ),
                    code="PREDICTED_CATEGORY_INACTIVE",
                )
        else:
            # KeputusanValidasiML.CORRECTED (correction over ML OR manual classification when ML failed/absent)
            assert payload.final_kategori_id is not None
            assert payload.final_urgensi is not None
            active_cat = await ClassificationRepository.get_active_category_by_id(
                session,
                payload.final_kategori_id,
            )
            if active_cat is None:
                raise NotFoundException(
                    message="Kategori aspirasi tidak ditemukan atau tidak aktif.",
                    code="CATEGORY_NOT_FOUND",
                )
            final_kategori_id = active_cat.id
            final_urgensi = payload.final_urgensi
            if settings.ML_ENABLE_TARGET_UNIT:
                if selected_unit is not None:
                    final_unit_tujuan_id = selected_unit.id
                    final_unit_tujuan = selected_unit.nama
                elif aspiration.unit_tujuan_id is not None:
                    existing_unit = await ClassificationRepository.get_target_unit_by_id(
                        session,
                        aspiration.unit_tujuan_id,
                        active_only=True,
                    )
                    if existing_unit is not None:
                        final_unit_tujuan_id = existing_unit.id
                        final_unit_tujuan = existing_unit.nama
                elif latest_pred is not None and latest_pred.prediksi_unit_tujuan_id is not None:
                    pred_active = await ClassificationRepository.get_target_unit_by_id(
                        session,
                        latest_pred.prediksi_unit_tujuan_id,
                        active_only=True,
                    )
                    if pred_active is not None:
                        final_unit_tujuan_id = pred_active.id
                        final_unit_tujuan = pred_active.nama

        # 1. Append immutable HITL audit trail (never deletes or overwrites prior predictions)
        validation_row = RiwayatValidasiKlasifikasi(
            aspirasi_id=aspiration.id,
            prediksi_ml_id=latest_pred.id if latest_pred is not None else None,
            pengguna_id=actor_ctx.user.id,
            keputusan=payload.keputusan,
            sumber_mode=SumberModeML.MODEL,
            awal_kategori_id=latest_pred.prediksi_kategori_id if latest_pred is not None else None,
            awal_urgensi=latest_pred.prediksi_urgensi if latest_pred is not None else None,
            awal_unit_tujuan_id=(
                latest_pred.prediksi_unit_tujuan_id if latest_pred is not None else None
            ),
            awal_unit_tujuan=latest_pred.prediksi_unit_tujuan if latest_pred is not None else None,
            final_kategori_id=final_kategori_id,
            final_urgensi=final_urgensi,
            final_unit_tujuan_id=final_unit_tujuan_id,
            final_unit_tujuan=final_unit_tujuan,
            catatan=payload.catatan,
        )
        await ClassificationRepository.create_validation_history(session, validation_row)

        # 2. Apply human decision to operational aspiration columns (separate from prediksi_ml outputs)
        aspiration.kategori_id = final_kategori_id
        aspiration.urgensi = final_urgensi
        if settings.ML_ENABLE_TARGET_UNIT:
            aspiration.unit_tujuan_id = final_unit_tujuan_id
            aspiration.unit_tujuan = final_unit_tujuan

        # 3. Mark HITL review status on the latest prediction only (never mutate predicted targets/history)
        if latest_pred is not None:
            latest_pred.status_validasi = (
                StatusValidasiML.APPROVED
                if payload.keputusan == KeputusanValidasiML.APPROVED
                else StatusValidasiML.CORRECTED
            )

        validation_id = validation_row.id
        actor_id = actor_ctx.user.id
        latest_pred_id = latest_pred.id if latest_pred is not None else None
        await session.commit()

        reloaded = await ClassificationRepository.get_aspiration_for_classification(
            session,
            aspiration_id,
        )
        assert reloaded is not None

        pred_history = cls.serialize_prediction_history(reloaded.prediksi_ml_history)
        val_history = cls.serialize_validation_history(reloaded.riwayat_validasi_klasifikasi)
        created_validation = next(
            (item for item in val_history if item.id == validation_id),
            val_history[-1],
        )

        logger.info(
            "HITL classification validated (aspiration_id=%d, actor_id=%d, validation_id=%d, "
            "prediksi_ml_id=%s, keputusan=%s, final_kategori_id=%d, final_urgensi=%s)",
            aspiration_id,
            actor_id,
            validation_id,
            latest_pred_id,
            payload.keputusan.value,
            final_kategori_id,
            final_urgensi.value,
        )

        msg = (
            "Hasil prediksi ML berhasil disetujui."
            if payload.keputusan == KeputusanValidasiML.APPROVED
            else "Klasifikasi aspirasi berhasil ditetapkan dan dicatat pada riwayat validasi."
        )
        return ValidateClassificationResponse(
            aspiration_id=reloaded.id,
            kode_pelacakan=reloaded.kode_pelacakan,
            current_classification=cls.build_current_classification_state(reloaded),
            validation=created_validation,
            prediksi_ml_terbaru=pred_history[-1] if pred_history else None,
            riwayat_prediksi_ml=pred_history,
            riwayat_validasi_klasifikasi=val_history,
            message=msg,
        )

    # -----------------------------------------------------------------------
    # 4. Re-classification (Append-Only; Preserves Human Decisions & History)
    # -----------------------------------------------------------------------

    @classmethod
    async def reclassify_aspiration(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        aspiration_id: int,
        registry: Optional[ModelRegistry] = None,
    ) -> ReclassifyAspirationResponse:
        aspiration = await ClassificationRepository.get_aspiration_for_classification(
            session,
            aspiration_id,
        )
        if aspiration is None:
            raise NotFoundException(
                message="Aspirasi tidak ditemukan.",
                code="ASPIRATION_NOT_FOUND",
            )

        active_registry = registry or default_model_registry
        if not active_registry.is_available:
            raise ServiceUnavailableException(
                message=(
                    "Model klasifikasi ML belum tersedia atau belum dimuat. "
                    "Gunakan penetapan klasifikasi manual atau muat artifact model terlebih dahulu."
                ),
                code="ML_MODEL_UNAVAILABLE",
            )

        had_human_validation = any(
            r.deleted_at is None for r in (aspiration.riwayat_validasi_klasifikasi or [])
        )

        outcome = active_registry.predict(aspiration.judul, aspiration.isi)
        prediction_row = await cls._build_prediction_row(
            session,
            aspiration_id=aspiration.id,
            outcome=outcome,
        )
        await ClassificationRepository.create_prediction(session, prediction_row)

        # Explicitly DO NOT modify `aspiration.kategori_id`, `aspiration.urgensi`,
        # `aspiration.unit_tujuan`, prior `prediksi_ml` rows, or `riwayat_validasi_klasifikasi`.
        new_pred_id = prediction_row.id
        actor_id = actor_ctx.user.id
        await session.commit()

        reloaded = await ClassificationRepository.get_aspiration_for_classification(
            session,
            aspiration_id,
        )
        assert reloaded is not None

        pred_history = cls.serialize_prediction_history(reloaded.prediksi_ml_history)
        val_history = cls.serialize_validation_history(reloaded.riwayat_validasi_klasifikasi)
        new_pred_item = next(
            (item for item in pred_history if item.id == new_pred_id),
            pred_history[-1],
        )

        logger.info(
            "Aspiration reclassified (aspiration_id=%d, actor_id=%d, prediction_id=%d, "
            "status_inferensi=%s, model_version=%s, human_decision_preserved=%s)",
            aspiration_id,
            actor_id,
            new_pred_id,
            new_pred_item.status_inferensi,
            new_pred_item.model_version,
            had_human_validation,
        )

        if new_pred_item.status_inferensi == StatusInferensiML.BERHASIL.value:
            msg = (
                "Re-klasifikasi ML berhasil dicatat sebagai prediksi baru; keputusan klasifikasi "
                "manusia sebelumnya tetap dipertahankan."
                if had_human_validation
                else "Re-klasifikasi ML berhasil dicatat sebagai prediksi baru menunggu validasi."
            )
        else:
            msg = (
                "Re-klasifikasi ML selesai dengan status gagal dan tetap dicatat pada riwayat "
                "prediksi tanpa mengubah keputusan sebelumnya."
            )

        return ReclassifyAspirationResponse(
            aspiration_id=reloaded.id,
            kode_pelacakan=reloaded.kode_pelacakan,
            prediction=new_pred_item,
            prediksi_count=len(pred_history),
            current_classification=cls.build_current_classification_state(reloaded),
            human_decision_preserved=had_human_validation,
            riwayat_prediksi_ml=pred_history,
            riwayat_validasi_klasifikasi=val_history,
            message=msg,
        )
