"""add_profil_mahasiswa_table

Revision ID: 1a2b3c4d5e03
Revises: 1a2b3c4d5e02
Create Date: 2026-12-02 22:52:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = '1a2b3c4d5e03'
down_revision: Union[str, None] = '1a2b3c4d5e02'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'profil_mahasiswa',
        sa.Column('pengguna_id', mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column('fakultas_id', mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column('program_studi_id', mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column('nomor_whatsapp', sa.String(length=30), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ['pengguna_id'],
            ['pengguna.id'],
            name='fk_profil_mhs_pengguna',
            onupdate='CASCADE',
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['fakultas_id'],
            ['fakultas.id'],
            name='fk_profil_mhs_fakultas',
            onupdate='CASCADE',
            ondelete='RESTRICT',
        ),
        sa.ForeignKeyConstraint(
            ['program_studi_id'],
            ['program_studi.id'],
            name='fk_profil_mhs_prodi',
            onupdate='CASCADE',
            ondelete='RESTRICT',
        ),
        sa.PrimaryKeyConstraint('pengguna_id'),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_unicode_ci',
        mysql_engine='InnoDB',
    )
    op.create_index(
        'idx_profil_mhs_fakultas_prodi',
        'profil_mahasiswa',
        ['fakultas_id', 'program_studi_id'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table('profil_mahasiswa')
