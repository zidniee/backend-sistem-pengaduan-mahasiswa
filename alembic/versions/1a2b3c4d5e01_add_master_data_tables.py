"""add_master_data_tables

Revision ID: 1a2b3c4d5e01
Revises: 47c83f604605
Create Date: 2026-12-02 22:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = '1a2b3c4d5e01'
down_revision: Union[str, None] = '47c83f604605'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'fakultas',
        sa.Column('id', mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column('kode', sa.String(length=20), nullable=True),
        sa.Column('nama', sa.String(length=150), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('kode', name='uq_fakultas_kode'),
        sa.UniqueConstraint('nama', name='uq_fakultas_nama'),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_unicode_ci',
        mysql_engine='InnoDB',
    )
    op.create_index('idx_fakultas_active', 'fakultas', ['is_active', 'deleted_at'], unique=False)

    op.create_table(
        'program_studi',
        sa.Column('id', mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column('fakultas_id', mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column('kode', sa.String(length=20), nullable=True),
        sa.Column('nama', sa.String(length=150), nullable=False),
        sa.Column('jenjang', sa.String(length=20), server_default=sa.text("''"), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ['fakultas_id'],
            ['fakultas.id'],
            name='fk_prodi_fakultas',
            onupdate='CASCADE',
            ondelete='RESTRICT',
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('kode', name='uq_prodi_kode'),
        sa.UniqueConstraint('fakultas_id', 'nama', 'jenjang', name='uq_prodi_fakultas_nama_jenjang'),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_unicode_ci',
        mysql_engine='InnoDB',
    )
    op.create_index(
        'idx_prodi_fakultas_active',
        'program_studi',
        ['fakultas_id', 'is_active', 'deleted_at'],
        unique=False,
    )

    op.create_table(
        'lokasi_kejadian',
        sa.Column('id', mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column('nama_gedung', sa.String(length=120), nullable=False),
        sa.Column('lantai', sa.String(length=50), server_default=sa.text("''"), nullable=False),
        sa.Column('keterangan', sa.String(length=255), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('nama_gedung', 'lantai', name='uq_lokasi_gedung_lantai'),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_unicode_ci',
        mysql_engine='InnoDB',
    )
    op.create_index(
        'idx_lokasi_active',
        'lokasi_kejadian',
        ['is_active', 'deleted_at', 'nama_gedung'],
        unique=False,
    )


def downgrade() -> None:
    # Reverse dependency order avoids MySQL FK drop errors (3730/1553)
    op.drop_table('lokasi_kejadian')
    op.drop_table('program_studi')
    op.drop_table('fakultas')
