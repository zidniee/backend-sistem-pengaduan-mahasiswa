import asyncio
from sqlalchemy import text

from app.models import (
    Aspirasi,
    Base,
    Pengguna,
    PeranPengguna,
    ProfilMahasiswa,
    StatusAspirasi,
    StatusVerifikasi,
    UrgensiAspirasi,
)
from db_guard import TestDatabaseContext

EXPECTED_TABLES = {
    "fakultas",
    "program_studi",
    "lokasi_kejadian",
    "unit_tujuan",
    "pengguna",
    "profil_pengurus",
    "profil_mahasiswa",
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
    "riwayat_refresh_token",
    "roles",
    "permissions",
    "role_permissions",
}


def test_orm_metadata_contains_all_expected_tables() -> None:
    """Ensure all 25 expected tables are registered on Base.metadata."""
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES


def test_prediksi_ml_calibrated_probability_columns_and_no_uncalibrated_scores() -> None:
    """prediksi_ml stores calibrated `prob_*` columns (nullable) without uncalibrated confidence/score fields."""
    cols = {col.lower() for col in Base.metadata.tables["prediksi_ml"].columns.keys()}
    forbidden_terms = ("confidence", "skor_kepercayaan", "score")
    assert not any(term in col for col in cols for term in forbidden_terms)
    assert {
        "prediksi_kategori_id",
        "prediksi_urgensi",
        "prediksi_unit_tujuan",
        "prob_kategori",
        "prob_urgensi",
        "prob_unit_tujuan",
    }.issubset(cols)
    for prob_col in ("prob_kategori", "prob_urgensi", "prob_unit_tujuan"):
        assert Base.metadata.tables["prediksi_ml"].columns[prob_col].nullable is True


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
        "is_publik",
        "alasan_pembatasan_publik",
        "kampus",
        "prodi",
        "fakultas_id",
        "program_studi_id",
        "lokasi_id",
        "lokasi_lainnya",
        "tanggal_kejadian",
        "kode_akses_hash",
        "kode_akses_expires_at",
        "ip_pengirim_hash",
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
    assert aspirasi_table.columns["kategori_id"].nullable is True

    index_names = {idx.name for idx in aspirasi_table.indexes}
    assert {
        "idx_aspirasi_status",
        "idx_aspirasi_tenggat",
        "idx_aspirasi_created_status",
        "idx_aspirasi_pj_status",
        "idx_aspirasi_verif_created",
        "idx_aspirasi_publik_created",
        "idx_aspirasi_pelapor_created",
        "idx_aspirasi_ip_hash_created",
        "idx_aspirasi_kode_akses_exp",
        "idx_aspirasi_lokasi",
        "idx_aspirasi_fakultas_prodi",
    }.issubset(index_names)


def test_enums_and_sensitive_repr_redaction() -> None:
    """Verify canonical enum values and sensitive attribute redaction in ORM __repr__."""
    assert {r.value for r in PeranPengguna} == {
        "mahasiswa",
        "anggota",
        "koordinator",
        "super_admin",
    }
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

    from app.models import RiwayatRefreshToken

    dummy_rt = RiwayatRefreshToken(sesi_id=1, token_hash="raw-sha256-secret-digest", generation=1)
    rt_rendered = repr(dummy_rt)
    assert "raw-sha256-secret-digest" not in rt_rendered
    assert "token_hash" not in rt_rendered

    dummy_asp = Aspirasi(
        kode_pelacakan="ASP-TEST-0001",
        judul="Contoh Judul Aspirasi",
        isi="Contoh isi aspirasi pengujian.",
        email_pelapor="l200230001@student.ums.ac.id",
        whatsapp_pelapor="081234567890",
        kode_akses_hash="a" * 64,
        ip_pengirim_hash="b" * 64,
    )
    asp_rendered = repr(dummy_asp)
    for leaked in (
        "l200230001@student.ums.ac.id",
        "081234567890",
        "a" * 64,
        "b" * 64,
        "kode_akses_hash",
        "ip_pengirim_hash",
        "email_pelapor",
        "whatsapp_pelapor",
    ):
        assert leaked not in asp_rendered

    dummy_mhs = ProfilMahasiswa(pengguna_id=1, nomor_whatsapp="089999999999")
    mhs_rendered = repr(dummy_mhs)
    assert "089999999999" not in mhs_rendered
    assert "nomor_whatsapp" not in mhs_rendered


def test_live_mysql_database_schema_and_utc_session(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Integration check against isolated test DB: 20 tables, InnoDB/utf8mb4, CHECK, UTC."""

    async def _verify() -> None:
        async with isolated_test_db.session_factory() as session:
            db_name = (await session.execute(text("SELECT DATABASE()"))).scalar_one()
            tz = (await session.execute(text("SELECT @@session.time_zone"))).scalar_one()

            assert db_name == isolated_test_db.db_name
            assert db_name != "db_pengaduan_aspirasi"
            assert tz == "+00:00"

            tables_res = await session.execute(
                text(
                    """
                    SELECT TABLE_NAME, ENGINE, TABLE_COLLATION
                    FROM information_schema.TABLES
                    WHERE TABLE_SCHEMA = :schema
                    """
                ),
                {"schema": isolated_test_db.db_name},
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
                {"schema": isolated_test_db.db_name},
            )
            checks = {row[0] for row in chk_res.fetchall()}
            assert "chk_survei_bintang" in checks

    asyncio.run(_verify())
