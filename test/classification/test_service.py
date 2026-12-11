"""Integration tests for `ClassificationService` orchestration and target-unit validation."""

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationException
from app.models import Aspirasi, PrediksiML, RiwayatValidasiKlasifikasi, StatusInferensiML
from app.modules.classification.ml.pipeline import ModelRegistry
from app.modules.classification.services.classification_service import ClassificationService
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")


@pytest.mark.integration
def test_classification_service_classify_after_submit_and_target_unit_guard(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Service persists 3-head prediction + calibrated probs and rejects invalid unit_tujuan."""
    # 1. Target unit canonical validation
    canonical = ClassificationService.validate_target_unit_value("direktorat keuangan")
    assert canonical == "Direktorat Keuangan"
    with pytest.raises(ValidationException) as exc_unit:
        ClassificationService.validate_target_unit_value("Unit Tidak Resmi")
    assert exc_unit.value.code == "INVALID_TARGET_UNIT"

    # 2. classify_after_submit with isolated ModelRegistry
    registry = ModelRegistry()
    registry.load_from_settings()

    async def _create_and_classify(session: AsyncSession) -> None:
        async with session.begin():
            asp = Aspirasi(
                kode_pelacakan="ASP-SVC-TEST-01",
                judul="Banding UKT dan keringanan biaya semester",
                isi="Mahasiswa mengajukan keringanan dan cicilan pembayaran UKT karena kondisi ekonomi.",
            )
            session.add(asp)
            await session.flush()
            asp_id = asp.id

        pred = await ClassificationService.classify_after_submit(
            session,
            aspiration_id=asp_id,
            judul="Banding UKT dan keringanan biaya semester",
            isi="Mahasiswa mengajukan keringanan dan cicilan pembayaran UKT karena kondisi ekonomi.",
            registry=registry,
        )
        assert pred.status_inferensi == StatusInferensiML.BERHASIL
        assert pred.prediksi_kategori_id is not None
        assert pred.prediksi_urgensi is not None
        assert pred.prediksi_unit_tujuan == "Direktorat Keuangan"
        assert pred.prob_kategori is not None and 0.0 <= pred.prob_kategori <= 1.0
        assert pred.prob_urgensi is not None and 0.0 <= pred.prob_urgensi <= 1.0
        assert pred.prob_unit_tujuan is not None and 0.0 <= pred.prob_unit_tujuan <= 1.0

    async def _cleanup(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(RiwayatValidasiKlasifikasi))
            await session.execute(delete(PrediksiML))
            await session.execute(delete(Aspirasi))

    try:
        isolated_test_db.run_sync(_create_and_classify)
    finally:
        registry.unload()
        isolated_test_db.run_sync(_cleanup)
