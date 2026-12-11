"""sync_ml_categories_and_calibrated_probs

Revision ID: 1a2b3c4d5e07
Revises: 1a2b3c4d5e06
Create Date: 2026-12-10 16:45:00.000000

Adds nullable calibrated probability columns (`prob_kategori`, `prob_urgensi`,
`prob_unit_tujuan`) to `prediksi_ml` for `CalibratedClassifierCV(LinearSVC)` outputs,
and when the database already contains seeded categories, deactivates the 6 legacy
seed categories and ensures the 9 canonical experiment categories are active.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "1a2b3c4d5e07"
down_revision: Union[str, None] = "1a2b3c4d5e06"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_LEGACY_CATEGORY_NAMES = (
    "Fasilitas Kampus",
    "Finansial & UKT",
    "Akademik & KRS",
    "Keamanan Kampus",
    "Kebijakan Ormawa",
    "Layanan Daring & SIA",
)

_CANONICAL_CATEGORIES = (
    (
        "AIK, Pesantren, & Perkaderan",
        "Pembinaan Al-Islam dan Kemuhammadiyahan, kegiatan pesantren mahasiswa, mentoring, dan perkaderan.",
        5,
    ),
    (
        "Akademik & Pembelajaran",
        "Perkuliahan, KRS, jadwal kuliah/ujian, transkrip nilai, bimbingan skripsi, dan layanan akademik.",
        3,
    ),
    (
        "Fasilitas & Infrastruktur Kampus",
        "Kerusakan ruang kuliah, AC, proyektor, listrik, sanitasi, aksesibilitas, dan prasarana kampus.",
        5,
    ),
    (
        "Kekerasan, Perundungan, & Diskriminasi",
        "Laporan kekerasan seksual, perundungan, diskriminasi, intimidasi, dan pelanggaran etika kampus.",
        2,
    ),
    (
        "Kemahasiswaan, Beasiswa, & Talenta",
        "Organisasi kemahasiswaan, perizinan kegiatan, kompetisi mahasiswa, beasiswa, dan pengembangan minat bakat.",
        5,
    ),
    (
        "Keuangan & Biaya Pendidikan",
        "UKT/SPP, keringanan biaya kuliah, cicilan pembayaran, refund administrasi, dan layanan keuangan.",
        7,
    ),
    (
        "Riset, Pengabdian (KKN), & Publikasi",
        "Kuliah Kerja Nyata (KKN), penelitian mahasiswa, hibah riset, publikasi ilmiah, dan hak kekayaan intelektual.",
        5,
    ),
    (
        "Teknologi Informasi & Jaringan",
        "Gangguan Wi-Fi kampus, portal SIA/MyKRS, LMS, SSO, email institusi, dan infrastruktur jaringan digital.",
        3,
    ),
    (
        "Urusan Internasional & Kemitraan",
        "Program pertukaran mahasiswa, kemitraan internasional, layanan mahasiswa asing, dan kerja sama eksternal.",
        5,
    ),
)


def upgrade() -> None:
    op.add_column(
        "prediksi_ml",
        sa.Column("prob_kategori", sa.Numeric(precision=5, scale=4), nullable=True),
    )
    op.add_column(
        "prediksi_ml",
        sa.Column("prob_urgensi", sa.Numeric(precision=5, scale=4), nullable=True),
    )
    op.add_column(
        "prediksi_ml",
        sa.Column("prob_unit_tujuan", sa.Numeric(precision=5, scale=4), nullable=True),
    )

    # On already-seeded databases, deactivate legacy 6 seed categories and upsert the 9 ML categories.
    # On fresh unseeded databases (0 rows), keep `kategori` empty so `seed.py` / test fixtures control seeding.
    bind = op.get_bind()
    existing_count = bind.execute(sa.text("SELECT COUNT(*) FROM kategori")).scalar() or 0
    if int(existing_count) > 0:
        for legacy_name in _LEGACY_CATEGORY_NAMES:
            bind.execute(
                sa.text(
                    "UPDATE kategori SET is_active = 0, updated_at = UTC_TIMESTAMP() "
                    "WHERE nama = :nama"
                ),
                {"nama": legacy_name},
            )
        for nama, deskripsi, sla in _CANONICAL_CATEGORIES:
            found_id = bind.execute(
                sa.text("SELECT id FROM kategori WHERE nama = :nama"),
                {"nama": nama},
            ).scalar()
            if found_id is not None:
                bind.execute(
                    sa.text(
                        "UPDATE kategori SET is_active = 1, deleted_at = NULL, "
                        "updated_at = UTC_TIMESTAMP() WHERE id = :id"
                    ),
                    {"id": found_id},
                )
            else:
                bind.execute(
                    sa.text(
                        "INSERT INTO kategori (nama, deskripsi, target_sla_hari, is_active, created_at, updated_at) "
                        "VALUES (:nama, :deskripsi, :sla, 1, UTC_TIMESTAMP(), UTC_TIMESTAMP())"
                    ),
                    {"nama": nama, "deskripsi": deskripsi, "sla": sla},
                )


def downgrade() -> None:
    op.drop_column("prediksi_ml", "prob_unit_tujuan")
    op.drop_column("prediksi_ml", "prob_urgensi")
    op.drop_column("prediksi_ml", "prob_kategori")
