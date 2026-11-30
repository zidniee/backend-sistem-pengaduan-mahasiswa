import asyncio
from sqlalchemy import text

from app.core.config import settings
from app.models import (
    AsyncSessionLocal,
    Base,
    Pengguna,
    PeranPengguna,
    StatusAspirasi,
    StatusVerifikasi,
    UrgensiAspirasi,
    engine,
)

EXPECTED_TABLES = {
    "pengguna",
    "profil_pengurus",
    "kategori",
    "aspirasi",
    "prediksi_ml",
    "riwayat_validasi_klasifikasi",
    "lampiran",
    "riwayat_status",
    "riwayat_penugasan",
    "survei_kepuasan",
    "audiensi",
    "audiensi_aspirasi",
    "rekomendasi_isu",
    "riwayat_ekspor",
    "agenda_parlemen",
    "sesi_pengguna",
    "roles",
    "permissions",
    "role_permissions",
}


def test_orm_metadata_contains_all_expected_tables() -> None:
    """Ensure all 19 expected tables (15 core + sesi_pengguna + 3 RBAC) are registered."""
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES


def test_prediksi_ml_has_no_confidence_columns() -> None:
    """Linear SVM integration strictly forbids fabricated confidence/probability columns."""
    cols = {col.lower() for col in Base.metadata.tables["prediksi_ml"].columns.keys()}
    forbidden_terms = ("confidence", "prob", "skor_kepercayaan", "score")
    assert not any(term in col for col in cols for term in forbidden_terms)
    assert {"prediksi_kategori_id", "prediksi_urgensi", "prediksi_unit_tujuan"}.issubset(cols)


def test_aspirasi_option_a_columns_and_indexes() -> None:
    """Verify Option A operational columns and strategic composite indexes on aspirasi."""
    aspirasi_table = Base.metadata.tables["aspirasi"]
    col_names = set(aspirasi_table.columns.keys())
    required_cols = {
        "kode_pelacakan",
        "nomor_kasus",
        "status_verifikasi",
        "status",
        "urgensi",
        "is_rahasia",
        "kampus",
        "prodi",
        "email_pelapor",
        "whatsapp_pelapor",
        "catatan_verifikasi",
        "alasan_penolakan",
        "diverifikasi_oleh_id",
        "diverifikasi_pada",
        "dipromosikan_oleh_id",
        "dipromosikan_pada",
        "direspons_pertama_pada",
        "dieskalasi",
        "tujuan_eskalasi",
        "catatan_terakhir",
        "hasil_akhir",
    }
    assert required_cols.issubset(col_names)

    index_names = {idx.name for idx in aspirasi_table.indexes}
    assert {
        "idx_aspirasi_status",
        "idx_aspirasi_tenggat",
        "idx_aspirasi_created_status",
        "idx_aspirasi_pj_status",
        "idx_aspirasi_verif_created",
    }.issubset(index_names)


def test_enums_and_sensitive_repr_redaction() -> None:
    """Verify canonical enum values and password redaction in Pengguna.__repr__."""
    assert {r.value for r in PeranPengguna} == {"mahasiswa", "anggota", "koordinator"}
    assert {s.value for s in StatusAspirasi} == {
        "Diterima",
        "Ditinjau",
        "Ditindaklanjuti",
        "Menunggu Tanggapan",
        "Selesai",
        "Ditolak",
    }
    assert {v.value for v in StatusVerifikasi} == {
        "menunggu_verifikasi",
        "butuh_info",
        "diterima",
        "ditolak",
        "diteruskan_kasus",
    }
    assert {u.value for u in UrgensiAspirasi} == {"Rendah", "Sedang", "Tinggi", "Kritis"}

    dummy_user = Pengguna(
        nama="Alif Rahman",
        email="alif@ums.ac.id",
        kata_sandi="secret-argon2-hash",
        peran=PeranPengguna.KOORDINATOR,
    )
    rendered = repr(dummy_user)
    assert "secret-argon2-hash" not in rendered
    assert "kata_sandi" not in rendered


def test_live_mysql_database_schema_and_utc_session() -> None:
    """Integration check against db_pengaduan_aspirasi: tables, InnoDB/utf8mb4, CHECK, UTC."""

    async def _verify() -> None:
        try:
            async with AsyncSessionLocal() as session:
                db_name = (await session.execute(text("SELECT DATABASE()"))).scalar_one()
                tz = (await session.execute(text("SELECT @@session.time_zone"))).scalar_one()

                assert db_name == settings.DB_NAME == "db_pengaduan_aspirasi"
                assert tz == "+00:00"

                tables_res = await session.execute(
                    text(
                        """
                        SELECT TABLE_NAME, ENGINE, TABLE_COLLATION
                        FROM information_schema.TABLES
                        WHERE TABLE_SCHEMA = :schema
                        """
                    ),
                    {"schema": settings.DB_NAME},
                )
                table_rows = {row[0]: (row[1], row[2]) for row in tables_res.fetchall()}

                assert EXPECTED_TABLES.issubset(table_rows.keys())
                assert "alembic_version" in table_rows

                for table_name in EXPECTED_TABLES:
                    db_engine, collation = table_rows[table_name]
                    assert db_engine == "InnoDB"
                    assert collation == "utf8mb4_unicode_ci"

                chk_res = await session.execute(
                    text(
                        """
                        SELECT CONSTRAINT_NAME
                        FROM information_schema.TABLE_CONSTRAINTS
                        WHERE TABLE_SCHEMA = :schema
                          AND TABLE_NAME = 'survei_kepuasan'
                          AND CONSTRAINT_TYPE = 'CHECK'
                        """
                    ),
                    {"schema": settings.DB_NAME},
                )
                checks = {row[0] for row in chk_res.fetchall()}
                assert "chk_survei_bintang" in checks
        finally:
            await engine.dispose()

    asyncio.run(_verify())
