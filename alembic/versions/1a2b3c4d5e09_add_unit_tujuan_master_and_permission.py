"""add_unit_tujuan_master_and_permission

Revision ID: 1a2b3c4d5e09
Revises: 1a2b3c4d5e08
Create Date: 2026-12-12 11:25:00.000000

Creates the `unit_tujuan` master data table decoupled from frozen ML model class labels
(`ml_class_label`), adds nullable relational `unit_tujuan_id` foreign keys across `aspirasi`,
`audiensi`, `rekomendasi_isu`, `prediksi_ml`, and `riwayat_validasi_klasifikasi` while keeping
existing string columns intact as immutable historical snapshots, seeds the verified 13 ML
canonical target units, backfills relational links without mutating historical snapshots, and
grants `master.unit_tujuan.manage` exclusively to `koordinator` (Ketua Komisi I).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = "1a2b3c4d5e09"
down_revision: Union[str, None] = "1a2b3c4d5e08"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PERM_KODE = "master.unit_tujuan.manage"
_KOORDINATOR_DESC_NEW = (
    "Koordinator / Ketua Komisi I (Advokasi & Pengawasan) dengan kewenangan penuh "
    "dashboard, verifikasi intake, validasi ML, penugasan PIC, kasus, tim, audiensi, ekspor, "
    "serta pengelolaan master data formulir aspirasi (fakultas, program studi, lokasi kejadian, kategori, unit tujuan)."
)
_KOORDINATOR_DESC_OLD = (
    "Koordinator / Ketua Komisi I (Advokasi & Pengawasan) dengan kewenangan penuh "
    "dashboard, verifikasi intake, validasi ML, penugasan PIC, kasus, tim, audiensi, ekspor, "
    "serta pengelolaan master data formulir aspirasi (fakultas, program studi, lokasi kejadian, kategori)."
)

# Exact 13 classes verified against pipeline_aspirasi_ums.joblib Estimator[2].classes_
# and app/modules/classification/ml/constants.py::CANONICAL_TARGET_UNITS.
_CANONICAL_UNIT_SEEDS: tuple[tuple[str, str], ...] = (
    ("DIR_AKADEMIK_ADMISI", "Direktorat Akademik dan Admisi"),
    ("DIR_ASET_SARPRAS", "Direktorat Aset, Sarana, dan Prasarana"),
    ("DIR_KEMAHASISWAAN", "Direktorat Kemahasiswaan dan Pengembangan Talenta Inovasi"),
    ("DIR_KEUANGAN", "Direktorat Keuangan"),
    ("DIR_PASCASARJANA", "Direktorat Pascasarjana"),
    ("DIR_REPUTASI_UI", "Direktorat Reputasi, Kemitraan, dan Urusan Internasional"),
    ("DIR_RISET_KI", "Direktorat Riset, Pengabdian kepada Masyarakat, Publikasi, dan Sentra KI"),
    ("DIR_STI", "Direktorat Sistem dan Teknologi Informasi"),
    ("LEMBAGA_MK_BAHASA", "Lembaga Pengembangan Mata Kuliah dan Layanan Bahasa"),
    ("LEMBAGA_PIP", "Lembaga Pengembangan Pendidikan dan Inovasi Pembelajaran"),
    ("LEMBAGA_PPA", "Lembaga Pengembangan Persyarikatan, Pengkaderan, dan Alumni"),
    ("LEMBAGA_PAIK", "Lembaga Pengembangan Pondok, Al-Islam, dan Kemuhammadiyahan"),
    ("SATGAS_PPKPT", "Satgas PPKPT"),
)


def upgrade() -> None:
    op.create_table(
        "unit_tujuan",
        sa.Column("id", mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("kode", sa.String(length=30), nullable=False),
        sa.Column("nama", sa.String(length=150), nullable=False),
        sa.Column("deskripsi", sa.String(length=255), nullable=True),
        sa.Column("ml_class_label", sa.String(length=150), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kode", name="uq_unit_tujuan_kode"),
        sa.UniqueConstraint("nama", name="uq_unit_tujuan_nama"),
        sa.UniqueConstraint("ml_class_label", name="uq_unit_tujuan_ml_class"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "idx_unit_tujuan_active",
        "unit_tujuan",
        ["is_active", "deleted_at", "nama"],
        unique=False,
    )

    op.add_column("aspirasi", sa.Column("unit_tujuan_id", mysql.INTEGER(unsigned=True), nullable=True))
    op.create_index("idx_aspirasi_unit_tujuan", "aspirasi", ["unit_tujuan_id"], unique=False)
    op.create_foreign_key(
        "fk_aspirasi_unit_tujuan",
        "aspirasi",
        "unit_tujuan",
        ["unit_tujuan_id"],
        ["id"],
        onupdate="CASCADE",
        ondelete="RESTRICT",
    )

    op.add_column("audiensi", sa.Column("unit_tujuan_id", mysql.INTEGER(unsigned=True), nullable=True))
    op.create_index("idx_audiensi_unit_tujuan_ref", "audiensi", ["unit_tujuan_id"], unique=False)
    op.create_foreign_key(
        "fk_audiensi_unit_tujuan",
        "audiensi",
        "unit_tujuan",
        ["unit_tujuan_id"],
        ["id"],
        onupdate="CASCADE",
        ondelete="RESTRICT",
    )

    op.add_column(
        "rekomendasi_isu",
        sa.Column("unit_tujuan_id", mysql.INTEGER(unsigned=True), nullable=True),
    )
    op.create_index(
        "idx_rekomendasi_unit_tujuan_ref",
        "rekomendasi_isu",
        ["unit_tujuan_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_rekomendasi_unit_tujuan",
        "rekomendasi_isu",
        "unit_tujuan",
        ["unit_tujuan_id"],
        ["id"],
        onupdate="CASCADE",
        ondelete="RESTRICT",
    )

    op.add_column(
        "prediksi_ml",
        sa.Column("prediksi_unit_tujuan_id", mysql.INTEGER(unsigned=True), nullable=True),
    )
    op.create_index(
        "idx_prediksi_ml_unit_tujuan",
        "prediksi_ml",
        ["prediksi_unit_tujuan_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_prediksi_ml_unit_tujuan",
        "prediksi_ml",
        "unit_tujuan",
        ["prediksi_unit_tujuan_id"],
        ["id"],
        onupdate="CASCADE",
        ondelete="RESTRICT",
    )

    op.add_column(
        "riwayat_validasi_klasifikasi",
        sa.Column("awal_unit_tujuan_id", mysql.INTEGER(unsigned=True), nullable=True),
    )
    op.add_column(
        "riwayat_validasi_klasifikasi",
        sa.Column("final_unit_tujuan_id", mysql.INTEGER(unsigned=True), nullable=True),
    )
    op.create_index(
        "idx_validasi_ml_awal_unit",
        "riwayat_validasi_klasifikasi",
        ["awal_unit_tujuan_id"],
        unique=False,
    )
    op.create_index(
        "idx_validasi_ml_final_unit",
        "riwayat_validasi_klasifikasi",
        ["final_unit_tujuan_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_validasi_ml_awal_unit",
        "riwayat_validasi_klasifikasi",
        "unit_tujuan",
        ["awal_unit_tujuan_id"],
        ["id"],
        onupdate="CASCADE",
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_validasi_ml_final_unit",
        "riwayat_validasi_klasifikasi",
        "unit_tujuan",
        ["final_unit_tujuan_id"],
        ["id"],
        onupdate="CASCADE",
        ondelete="RESTRICT",
    )

    bind = op.get_bind()

    unit_tbl = sa.table(
        "unit_tujuan",
        sa.column("id", mysql.INTEGER(unsigned=True)),
        sa.column("kode", sa.String),
        sa.column("nama", sa.String),
        sa.column("ml_class_label", sa.String),
        sa.column("is_active", sa.Boolean),
    )
    existing_kodes = {
        row[0] for row in bind.execute(sa.select(unit_tbl.c.kode)).fetchall()
    }
    for kode, nama in _CANONICAL_UNIT_SEEDS:
        if kode not in existing_kodes:
            bind.execute(
                sa.insert(unit_tbl).values(
                    kode=kode,
                    nama=nama,
                    ml_class_label=nama,
                    is_active=True,
                )
            )

    bind.execute(
        sa.text(
            "UPDATE aspirasi a "
            "JOIN unit_tujuan u ON (a.unit_tujuan = u.ml_class_label OR a.unit_tujuan = u.nama) "
            "SET a.unit_tujuan_id = u.id "
            "WHERE a.unit_tujuan IS NOT NULL AND a.unit_tujuan_id IS NULL"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE audiensi au "
            "JOIN unit_tujuan u ON (au.unit_tujuan = u.ml_class_label OR au.unit_tujuan = u.nama) "
            "SET au.unit_tujuan_id = u.id "
            "WHERE au.unit_tujuan IS NOT NULL AND au.unit_tujuan_id IS NULL"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE rekomendasi_isu r "
            "JOIN unit_tujuan u ON (r.unit_tujuan = u.ml_class_label OR r.unit_tujuan = u.nama) "
            "SET r.unit_tujuan_id = u.id "
            "WHERE r.unit_tujuan IS NOT NULL AND r.unit_tujuan_id IS NULL"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE prediksi_ml p "
            "JOIN unit_tujuan u ON p.prediksi_unit_tujuan = u.ml_class_label "
            "SET p.prediksi_unit_tujuan_id = u.id "
            "WHERE p.prediksi_unit_tujuan IS NOT NULL AND p.prediksi_unit_tujuan_id IS NULL"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE riwayat_validasi_klasifikasi v "
            "JOIN unit_tujuan u ON (v.awal_unit_tujuan = u.ml_class_label OR v.awal_unit_tujuan = u.nama) "
            "SET v.awal_unit_tujuan_id = u.id "
            "WHERE v.awal_unit_tujuan IS NOT NULL AND v.awal_unit_tujuan_id IS NULL"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE riwayat_validasi_klasifikasi v "
            "JOIN unit_tujuan u ON (v.final_unit_tujuan = u.ml_class_label OR v.final_unit_tujuan = u.nama) "
            "SET v.final_unit_tujuan_id = u.id "
            "WHERE v.final_unit_tujuan IS NOT NULL AND v.final_unit_tujuan_id IS NULL"
        )
    )

    roles_tbl = sa.table(
        "roles",
        sa.column("id", mysql.INTEGER(unsigned=True)),
        sa.column("kode", sa.String),
        sa.column("deskripsi", sa.Text),
    )
    perms_tbl = sa.table(
        "permissions",
        sa.column("id", mysql.INTEGER(unsigned=True)),
        sa.column("kode", sa.String),
        sa.column("nama", sa.String),
        sa.column("modul", sa.String),
        sa.column("deskripsi", sa.Text),
        sa.column("is_active", sa.Boolean),
    )
    role_perms_tbl = sa.table(
        "role_permissions",
        sa.column("role_id", mysql.INTEGER(unsigned=True)),
        sa.column("permission_id", mysql.INTEGER(unsigned=True)),
    )

    perm_id = bind.execute(
        sa.select(perms_tbl.c.id).where(perms_tbl.c.kode == _PERM_KODE)
    ).scalar_one_or_none()
    if perm_id is None:
        bind.execute(
            sa.insert(perms_tbl).values(
                kode=_PERM_KODE,
                nama="Kelola Master Unit Tujuan",
                modul="master",
                deskripsi=(
                    "Menambah, memperbarui, dan menonaktifkan data master unit tujuan "
                    "operasional tanpa mengubah kelas model ML."
                ),
                is_active=True,
            )
        )
        perm_id = bind.execute(
            sa.select(perms_tbl.c.id).where(perms_tbl.c.kode == _PERM_KODE)
        ).scalar_one()

    koord_id = bind.execute(
        sa.select(roles_tbl.c.id).where(roles_tbl.c.kode == "koordinator")
    ).scalar_one_or_none()
    if koord_id is not None:
        exists_pair = bind.execute(
            sa.select(role_perms_tbl.c.role_id).where(
                role_perms_tbl.c.role_id == koord_id,
                role_perms_tbl.c.permission_id == perm_id,
            )
        ).scalar_one_or_none()
        if exists_pair is None:
            bind.execute(
                sa.insert(role_perms_tbl).values(
                    role_id=koord_id,
                    permission_id=perm_id,
                )
            )
        bind.execute(
            sa.update(roles_tbl)
            .where(roles_tbl.c.id == koord_id)
            .values(deskripsi=_KOORDINATOR_DESC_NEW)
        )


def downgrade() -> None:
    bind = op.get_bind()
    roles_tbl = sa.table(
        "roles",
        sa.column("id", mysql.INTEGER(unsigned=True)),
        sa.column("kode", sa.String),
        sa.column("deskripsi", sa.Text),
    )
    perms_tbl = sa.table(
        "permissions",
        sa.column("id", mysql.INTEGER(unsigned=True)),
        sa.column("kode", sa.String),
    )
    role_perms_tbl = sa.table(
        "role_permissions",
        sa.column("role_id", mysql.INTEGER(unsigned=True)),
        sa.column("permission_id", mysql.INTEGER(unsigned=True)),
    )

    perm_id = bind.execute(
        sa.select(perms_tbl.c.id).where(perms_tbl.c.kode == _PERM_KODE)
    ).scalar_one_or_none()
    if perm_id is not None:
        bind.execute(
            sa.delete(role_perms_tbl).where(role_perms_tbl.c.permission_id == perm_id)
        )
        bind.execute(
            sa.delete(perms_tbl).where(perms_tbl.c.id == perm_id)
        )

    bind.execute(
        sa.update(roles_tbl)
        .where(roles_tbl.c.kode == "koordinator")
        .values(deskripsi=_KOORDINATOR_DESC_OLD)
    )

    op.drop_constraint("fk_validasi_ml_final_unit", "riwayat_validasi_klasifikasi", type_="foreignkey")
    op.drop_constraint("fk_validasi_ml_awal_unit", "riwayat_validasi_klasifikasi", type_="foreignkey")
    op.drop_index("idx_validasi_ml_final_unit", table_name="riwayat_validasi_klasifikasi")
    op.drop_index("idx_validasi_ml_awal_unit", table_name="riwayat_validasi_klasifikasi")
    op.drop_column("riwayat_validasi_klasifikasi", "final_unit_tujuan_id")
    op.drop_column("riwayat_validasi_klasifikasi", "awal_unit_tujuan_id")

    op.drop_constraint("fk_prediksi_ml_unit_tujuan", "prediksi_ml", type_="foreignkey")
    op.drop_index("idx_prediksi_ml_unit_tujuan", table_name="prediksi_ml")
    op.drop_column("prediksi_ml", "prediksi_unit_tujuan_id")

    op.drop_constraint("fk_rekomendasi_unit_tujuan", "rekomendasi_isu", type_="foreignkey")
    op.drop_index("idx_rekomendasi_unit_tujuan_ref", table_name="rekomendasi_isu")
    op.drop_column("rekomendasi_isu", "unit_tujuan_id")

    op.drop_constraint("fk_audiensi_unit_tujuan", "audiensi", type_="foreignkey")
    op.drop_index("idx_audiensi_unit_tujuan_ref", table_name="audiensi")
    op.drop_column("audiensi", "unit_tujuan_id")

    op.drop_constraint("fk_aspirasi_unit_tujuan", "aspirasi", type_="foreignkey")
    op.drop_index("idx_aspirasi_unit_tujuan", table_name="aspirasi")
    op.drop_column("aspirasi", "unit_tujuan_id")

    op.drop_index("idx_unit_tujuan_active", table_name="unit_tujuan")
    op.drop_table("unit_tujuan")
