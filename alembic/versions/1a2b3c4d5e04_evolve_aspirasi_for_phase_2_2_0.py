"""evolve_aspirasi_for_phase_2_2_0

Revision ID: 1a2b3c4d5e04
Revises: 1a2b3c4d5e03
Create Date: 2026-12-02 22:53:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = '1a2b3c4d5e04'
down_revision: Union[str, None] = '1a2b3c4d5e03'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Allow saving aspirations without manual student category choice & during ML graceful degradation
    op.alter_column(
        'aspirasi',
        'kategori_id',
        existing_type=mysql.INTEGER(unsigned=True),
        nullable=True,
    )

    # Add Phase 2.2.0 visibility, master reference, location, date, 2FA access code, and IP hash columns
    op.add_column(
        'aspirasi',
        sa.Column('is_publik', sa.Boolean(), server_default=sa.text('0'), nullable=False),
    )
    op.add_column(
        'aspirasi',
        sa.Column('alasan_pembatasan_publik', sa.String(length=255), nullable=True),
    )
    op.add_column(
        'aspirasi',
        sa.Column('fakultas_id', mysql.INTEGER(unsigned=True), nullable=True),
    )
    op.add_column(
        'aspirasi',
        sa.Column('program_studi_id', mysql.INTEGER(unsigned=True), nullable=True),
    )
    op.add_column(
        'aspirasi',
        sa.Column('lokasi_id', mysql.INTEGER(unsigned=True), nullable=True),
    )
    op.add_column(
        'aspirasi',
        sa.Column('lokasi_lainnya', sa.String(length=200), nullable=True),
    )
    op.add_column(
        'aspirasi',
        sa.Column('tanggal_kejadian', sa.Date(), nullable=True),
    )
    op.add_column(
        'aspirasi',
        sa.Column('kode_akses_hash', sa.CHAR(length=64), nullable=True),
    )
    op.add_column(
        'aspirasi',
        sa.Column('kode_akses_expires_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        'aspirasi',
        sa.Column('ip_pengirim_hash', sa.CHAR(length=64), nullable=True),
    )

    # Foreign keys to master data (ON DELETE RESTRICT preserves historical aspiration integrity)
    op.create_foreign_key(
        'fk_aspirasi_fakultas',
        'aspirasi',
        'fakultas',
        ['fakultas_id'],
        ['id'],
        onupdate='CASCADE',
        ondelete='RESTRICT',
    )
    op.create_foreign_key(
        'fk_aspirasi_prodi',
        'aspirasi',
        'program_studi',
        ['program_studi_id'],
        ['id'],
        onupdate='CASCADE',
        ondelete='RESTRICT',
    )
    # ON UPDATE RESTRICT on surrogate PK lets MySQL 8 enforce chk_aspirasi_lokasi_eksklusif (avoids Error 3823)
    op.create_foreign_key(
        'fk_aspirasi_lokasi',
        'aspirasi',
        'lokasi_kejadian',
        ['lokasi_id'],
        ['id'],
        onupdate='RESTRICT',
        ondelete='RESTRICT',
    )

    # Enforce 3-option location mutual exclusivity at MySQL 8 level
    op.create_check_constraint(
        'chk_aspirasi_lokasi_eksklusif',
        'aspirasi',
        'NOT (lokasi_id IS NOT NULL AND lokasi_lainnya IS NOT NULL)',
    )

    # Strategic indexes for public feed, account history, anti-spam cleanup, expiry, and aggregation
    op.create_index(
        'idx_aspirasi_publik_created',
        'aspirasi',
        ['is_publik', 'deleted_at', 'created_at'],
        unique=False,
    )
    op.create_index(
        'idx_aspirasi_pelapor_created',
        'aspirasi',
        ['pelapor_id', 'deleted_at', 'created_at'],
        unique=False,
    )
    op.create_index(
        'idx_aspirasi_ip_hash_created',
        'aspirasi',
        ['ip_pengirim_hash', 'created_at'],
        unique=False,
    )
    op.create_index(
        'idx_aspirasi_kode_akses_exp',
        'aspirasi',
        ['kode_akses_expires_at'],
        unique=False,
    )
    op.create_index('idx_aspirasi_lokasi', 'aspirasi', ['lokasi_id'], unique=False)
    op.create_index(
        'idx_aspirasi_fakultas_prodi',
        'aspirasi',
        ['fakultas_id', 'program_studi_id'],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()

    # Guard against failing cryptically or fabricating categories if NULL kategori_id rows exist
    null_kategori_count = int(
        bind.execute(
            sa.text("SELECT COUNT(*) FROM aspirasi WHERE kategori_id IS NULL")
        ).scalar_one()
        or 0
    )
    if null_kategori_count > 0:
        raise RuntimeError(
            f"Rollback diblokir: masih terdapat {null_kategori_count} baris aspirasi dengan kategori_id NULL. "
            "Tetapkan kategori secara sah terlebih dahulu sebelum mengembalikan NOT NULL."
        )

    # Strict MySQL 8 drop order: FKs -> CHECK -> Indexes -> Columns -> restore NOT NULL
    op.drop_constraint('fk_aspirasi_lokasi', 'aspirasi', type_='foreignkey')
    op.drop_constraint('fk_aspirasi_prodi', 'aspirasi', type_='foreignkey')
    op.drop_constraint('fk_aspirasi_fakultas', 'aspirasi', type_='foreignkey')

    op.execute(sa.text("ALTER TABLE aspirasi DROP CHECK chk_aspirasi_lokasi_eksklusif"))

    op.drop_index('idx_aspirasi_fakultas_prodi', table_name='aspirasi')
    op.drop_index('idx_aspirasi_lokasi', table_name='aspirasi')
    op.drop_index('idx_aspirasi_kode_akses_exp', table_name='aspirasi')
    op.drop_index('idx_aspirasi_ip_hash_created', table_name='aspirasi')
    # Rebind fk_aspirasi_pelapor cleanly so MySQL 8 does not raise Error 1553 dropping composite index
    op.drop_constraint('fk_aspirasi_pelapor', 'aspirasi', type_='foreignkey')
    op.drop_index('idx_aspirasi_pelapor_created', table_name='aspirasi')
    op.create_foreign_key(
        'fk_aspirasi_pelapor',
        'aspirasi',
        'pengguna',
        ['pelapor_id'],
        ['id'],
        onupdate='CASCADE',
        ondelete='SET NULL',
    )
    op.drop_index('idx_aspirasi_publik_created', table_name='aspirasi')

    op.drop_column('aspirasi', 'ip_pengirim_hash')
    op.drop_column('aspirasi', 'kode_akses_expires_at')
    op.drop_column('aspirasi', 'kode_akses_hash')
    op.drop_column('aspirasi', 'tanggal_kejadian')
    op.drop_column('aspirasi', 'lokasi_lainnya')
    op.drop_column('aspirasi', 'lokasi_id')
    op.drop_column('aspirasi', 'program_studi_id')
    op.drop_column('aspirasi', 'fakultas_id')
    op.drop_column('aspirasi', 'alasan_pembatasan_publik')
    op.drop_column('aspirasi', 'is_publik')

    op.alter_column(
        'aspirasi',
        'kategori_id',
        existing_type=mysql.INTEGER(unsigned=True),
        nullable=False,
    )
