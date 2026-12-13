"""Async SQLAlchemy repository for ML prediction persistence and HITL validation history."""

from typing import Optional, Tuple

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.aspirations.models import Aspirasi, Kategori
from app.modules.classification.models import PrediksiML, RiwayatValidasiKlasifikasi
from app.modules.master.models import UnitTujuan


class ClassificationRepository:
    """Data-access helpers for `prediksi_ml`, `riwayat_validasi_klasifikasi`, and category lookup."""

    @staticmethod
    async def get_aspiration_for_classification(
        session: AsyncSession,
        aspiration_id: int,
    ) -> Optional[Aspirasi]:
        stmt = (
            select(Aspirasi)
            .options(
                selectinload(Aspirasi.kategori),
                selectinload(Aspirasi.prediksi_ml_history).selectinload(
                    PrediksiML.prediksi_kategori
                ),
                selectinload(Aspirasi.prediksi_ml_history).selectinload(
                    PrediksiML.prediksi_unit_tujuan_ref
                ),
                selectinload(Aspirasi.riwayat_validasi_klasifikasi).selectinload(
                    RiwayatValidasiKlasifikasi.pengguna
                ),
                selectinload(Aspirasi.riwayat_validasi_klasifikasi).selectinload(
                    RiwayatValidasiKlasifikasi.awal_kategori
                ),
                selectinload(Aspirasi.riwayat_validasi_klasifikasi).selectinload(
                    RiwayatValidasiKlasifikasi.final_kategori
                ),
            )
            .execution_options(populate_existing=True)
            .where(
                Aspirasi.id == aspiration_id,
                Aspirasi.deleted_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_active_category_by_id(
        session: AsyncSession,
        category_id: int,
    ) -> Optional[Kategori]:
        stmt = select(Kategori).where(
            Kategori.id == category_id,
            Kategori.is_active.is_(True),
            Kategori.deleted_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def resolve_active_category_by_label(
        session: AsyncSession,
        raw_label: Optional[str],
    ) -> Optional[Kategori]:
        """Resolve a discrete ML category output against active master categories without inventing labels."""
        if not raw_label:
            return None
        cleaned = raw_label.strip()
        if not cleaned:
            return None

        stmt = select(Kategori).where(
            func.lower(Kategori.nama) == cleaned.lower(),
            Kategori.is_active.is_(True),
            Kategori.deleted_at.is_(None),
        )
        matched = (await session.execute(stmt)).scalar_one_or_none()
        if matched is not None:
            return matched

        if cleaned.isdigit():
            return await ClassificationRepository.get_active_category_by_id(
                session,
                int(cleaned),
            )
        return None

    @staticmethod
    async def get_target_unit_by_id(
        session: AsyncSession,
        unit_id: int,
        *,
        active_only: bool = True,
    ) -> Optional[UnitTujuan]:
        conditions = [UnitTujuan.id == unit_id]
        if active_only:
            conditions.extend(
                [UnitTujuan.is_active.is_(True), UnitTujuan.deleted_at.is_(None)]
            )
        stmt = select(UnitTujuan).where(*conditions)
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def resolve_target_unit_for_ml(
        session: AsyncSession,
        raw_label: Optional[str],
    ) -> Tuple[Optional[UnitTujuan], Optional[str]]:
        """Resolve an ML prediction class strictly by `ml_class_label` (never by ml_class_label=NULL)."""
        if not raw_label:
            return None, None
        cleaned = raw_label.strip()
        if not cleaned:
            return None, None

        stmt = select(UnitTujuan).where(
            UnitTujuan.ml_class_label.is_not(None),
            func.lower(UnitTujuan.ml_class_label) == cleaned.lower(),
        )
        matched = (await session.execute(stmt)).scalar_one_or_none()
        if matched is None:
            return None, "TARGET_UNIT_LABEL_UNRESOLVED"
        if not matched.is_active or matched.deleted_at is not None:
            return None, "TARGET_UNIT_INACTIVE"
        return matched, None

    @staticmethod
    async def resolve_active_target_unit_for_write(
        session: AsyncSession,
        raw_value: Optional[str],
    ) -> Optional[UnitTujuan]:
        """Resolve an active target unit by `kode`, `nama`, or canonical `ml_class_label`."""
        if not raw_value:
            return None
        cleaned = raw_value.strip()
        if not cleaned:
            return None

        lowered = cleaned.lower()
        uppered = cleaned.upper()
        stmt = select(UnitTujuan).where(
            UnitTujuan.is_active.is_(True),
            UnitTujuan.deleted_at.is_(None),
            or_(
                UnitTujuan.kode == uppered,
                func.lower(UnitTujuan.nama) == lowered,
                func.lower(UnitTujuan.ml_class_label) == lowered,
            ),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def resolve_target_unit_for_filter(
        session: AsyncSession,
        raw_value: Optional[str],
    ) -> Optional[UnitTujuan]:
        """Resolve any target unit (active or inactive) for historical filtering."""
        if not raw_value:
            return None
        cleaned = raw_value.strip()
        if not cleaned:
            return None

        lowered = cleaned.lower()
        uppered = cleaned.upper()
        stmt = select(UnitTujuan).where(
            or_(
                UnitTujuan.kode == uppered,
                func.lower(UnitTujuan.nama) == lowered,
                func.lower(UnitTujuan.ml_class_label) == lowered,
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def create_prediction(
        session: AsyncSession,
        prediction: PrediksiML,
    ) -> PrediksiML:
        session.add(prediction)
        await session.flush()
        return prediction

    @staticmethod
    async def create_validation_history(
        session: AsyncSession,
        record: RiwayatValidasiKlasifikasi,
    ) -> RiwayatValidasiKlasifikasi:
        session.add(record)
        await session.flush()
        return record
