"""evolve_classification_history_and_nullable_unit

Revision ID: 1a2b3c4d5e06
Revises: 1a2b3c4d5e05
Create Date: 2026-12-05 10:16:00.000000

Enables append-only ML prediction history on `prediksi_ml` (replacing the 1:1 unique constraint
with a non-unique composite index so re-classification never overwrites prior predictions),
records sanitized technical failure codes (`pesan_error_ringkas`), allows `final_unit_tujuan`
to be NULL while O-02 remains OPEN, and optionally links `riwayat_validasi_klasifikasi`
to the reviewed `prediksi_ml.id`.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = '1a2b3c4d5e06'
down_revision: Union[str, None] = '1a2b3c4d5e05'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create FK-backing composite index BEFORE dropping uq_prediksi_ml_aspirasi (MySQL error 1553 guard)
    op.create_index(
        'idx_prediksi_ml_aspirasi_created',
        'prediksi_ml',
        ['aspirasi_id', 'created_at'],
        unique=False,
    )
    op.drop_constraint('uq_prediksi_ml_aspirasi', 'prediksi_ml', type_='unique')
    op.add_column(
        'prediksi_ml',
        sa.Column('pesan_error_ringkas', sa.String(length=255), nullable=True),
    )

    # 2. Allow NULL final_unit_tujuan while O-02 is OPEN and trace validation to reviewed prediksi_ml row
    op.alter_column(
        'riwayat_validasi_klasifikasi',
        'final_unit_tujuan',
        existing_type=sa.String(length=150),
        nullable=True,
    )
    op.add_column(
        'riwayat_validasi_klasifikasi',
        sa.Column('prediksi_ml_id', mysql.INTEGER(unsigned=True), nullable=True),
    )
    op.create_index(
        'idx_validasi_ml_prediksi',
        'riwayat_validasi_klasifikasi',
        ['prediksi_ml_id'],
        unique=False,
    )
    op.create_foreign_key(
        'fk_validasi_ml_prediksi',
        'riwayat_validasi_klasifikasi',
        'prediksi_ml',
        ['prediksi_ml_id'],
        ['id'],
        onupdate='CASCADE',
        ondelete='SET NULL',
    )


def downgrade() -> None:
    bind = op.get_bind()
    null_unit_count = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM riwayat_validasi_klasifikasi "
            "WHERE final_unit_tujuan IS NULL"
        )
    ).scalar()
    if null_unit_count and int(null_unit_count) > 0:
        raise RuntimeError(
            "Downgrade diblokir: masih terdapat baris riwayat_validasi_klasifikasi dengan "
            "final_unit_tujuan NULL."
        )

    dup_pred_count = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM ("
            "  SELECT aspirasi_id FROM prediksi_ml GROUP BY aspirasi_id HAVING COUNT(*) > 1"
            ") AS dup"
        )
    ).scalar()
    if dup_pred_count and int(dup_pred_count) > 0:
        raise RuntimeError(
            "Downgrade diblokir: masih terdapat aspirasi dengan lebih dari satu riwayat prediksi_ml."
        )

    op.drop_constraint(
        'fk_validasi_ml_prediksi',
        'riwayat_validasi_klasifikasi',
        type_='foreignkey',
    )
    op.drop_index('idx_validasi_ml_prediksi', table_name='riwayat_validasi_klasifikasi')
    op.drop_column('riwayat_validasi_klasifikasi', 'prediksi_ml_id')
    op.alter_column(
        'riwayat_validasi_klasifikasi',
        'final_unit_tujuan',
        existing_type=sa.String(length=150),
        nullable=False,
    )

    op.drop_column('prediksi_ml', 'pesan_error_ringkas')
    op.create_unique_constraint('uq_prediksi_ml_aspirasi', 'prediksi_ml', ['aspirasi_id'])
    op.drop_index('idx_prediksi_ml_aspirasi_created', table_name='prediksi_ml')
