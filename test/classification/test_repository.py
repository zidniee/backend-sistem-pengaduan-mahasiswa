"""Integration tests for `ClassificationRepository` database queries and persistence."""

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Aspirasi, PrediksiML, RiwayatValidasiKlasifikasi, StatusInferensiML, UrgensiAspirasi
from app.modules.classification.repositories.classification_repository import ClassificationRepository
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")


@pytest.mark.integration
def test_classification_repository_category_resolution_and_prediction_lookup(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Repository resolves active canonical categories case-insensitively and loads aspiration relations."""

    async def _run(session: AsyncSession) -> None:
        async with session.begin():
            matched = await ClassificationRepository.resolve_active_category_by_label(
                session,
                "  teknologi informasi & jaringan ",
            )
            assert matched is not None
            assert matched.nama == "Teknologi Informasi & Jaringan"

            legacy = await ClassificationRepository.resolve_active_category_by_label(
                session,
                "Fasilitas Kampus",
            )
            assert legacy is None

            asp = Aspirasi(
                kode_pelacakan="ASP-REPO-TEST-01",
                judul="Uji repository klasifikasi",
                isi="Pengujian akses repository prediksi dan riwayat validasi di database terisolasi.",
            )
            session.add(asp)
            await session.flush()

            pred = PrediksiML(
                aspirasi_id=asp.id,
                prediksi_kategori_id=matched.id,
                prediksi_urgensi=UrgensiAspirasi.SEDANG,
                prediksi_unit_tujuan="Direktorat Sistem dan Teknologi Informasi",
                prob_kategori=0.9123,
                prob_urgensi=0.7011,
                prob_unit_tujuan=0.8845,
                status_inferensi=StatusInferensiML.BERHASIL,
                model_version="repo-test-v1",
            )
            await ClassificationRepository.create_prediction(session, pred)

            loaded = await ClassificationRepository.get_aspiration_for_classification(session, asp.id)
            assert loaded is not None
            assert len(loaded.prediksi_ml_history) == 1
            assert loaded.prediksi_ml_history[0].prob_kategori == pytest.approx(0.9123, abs=1e-4)

    async def _cleanup(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(RiwayatValidasiKlasifikasi))
            await session.execute(delete(PrediksiML))
            await session.execute(delete(Aspirasi))

    try:
        isolated_test_db.run_sync(_run)
    finally:
        isolated_test_db.run_sync(_cleanup)
