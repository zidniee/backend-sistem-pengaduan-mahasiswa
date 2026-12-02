"""add_super_admin_role_and_master_permissions

Revision ID: 1a2b3c4d5e02
Revises: 1a2b3c4d5e01
Create Date: 2026-12-02 22:51:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = '1a2b3c4d5e02'
down_revision: Union[str, None] = '1a2b3c4d5e01'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_MASTER_PERMISSIONS = (
    {
        'kode': 'master.fakultas.manage',
        'nama': 'Kelola Master Fakultas',
        'modul': 'master',
        'deskripsi': 'Menambah, memperbarui, dan menonaktifkan data master fakultas asal pelapor.',
        'is_active': True,
    },
    {
        'kode': 'master.prodi.manage',
        'nama': 'Kelola Master Program Studi',
        'modul': 'master',
        'deskripsi': 'Menambah, memperbarui, dan menonaktifkan data master program studi per fakultas.',
        'is_active': True,
    },
    {
        'kode': 'master.lokasi.manage',
        'nama': 'Kelola Master Lokasi Kejadian',
        'modul': 'master',
        'deskripsi': 'Menambah, memperbarui, dan menonaktifkan data master lokasi kejadian (gedung dan lantai).',
        'is_active': True,
    },
    {
        'kode': 'master.kategori.manage',
        'nama': 'Kelola Master Kategori Aspirasi',
        'modul': 'master',
        'deskripsi': 'Menambah, memperbarui, dan menonaktifkan data master kategori aspirasi serta target SLA.',
        'is_active': True,
    },
)

_SUPER_ADMIN_PERMISSION_CODES = (
    'user.manage',
    'master.fakultas.manage',
    'master.prodi.manage',
    'master.lokasi.manage',
    'master.kategori.manage',
)


def upgrade() -> None:
    # Append 'super_admin' at the end of the MySQL ENUM for fast metadata-only ALTER in InnoDB
    op.alter_column(
        'pengguna',
        'peran',
        existing_type=sa.Enum('mahasiswa', 'anggota', 'koordinator', name='peran_pengguna_enum'),
        type_=sa.Enum(
            'mahasiswa',
            'anggota',
            'koordinator',
            'super_admin',
            name='peran_pengguna_enum',
        ),
        existing_nullable=False,
        nullable=False,
        existing_server_default=sa.text("'mahasiswa'"),
        server_default=sa.text("'mahasiswa'"),
    )

    bind = op.get_bind()
    roles_tbl = sa.table(
        'roles',
        sa.column('id', mysql.INTEGER(unsigned=True)),
        sa.column('kode', sa.String),
        sa.column('nama', sa.String),
        sa.column('deskripsi', sa.Text),
        sa.column('is_active', sa.Boolean),
    )
    perms_tbl = sa.table(
        'permissions',
        sa.column('id', mysql.INTEGER(unsigned=True)),
        sa.column('kode', sa.String),
        sa.column('nama', sa.String),
        sa.column('modul', sa.String),
        sa.column('deskripsi', sa.Text),
        sa.column('is_active', sa.Boolean),
    )
    role_perms_tbl = sa.table(
        'role_permissions',
        sa.column('role_id', mysql.INTEGER(unsigned=True)),
        sa.column('permission_id', mysql.INTEGER(unsigned=True)),
    )

    existing_roles = {
        row[0]: row[1]
        for row in bind.execute(sa.select(roles_tbl.c.kode, roles_tbl.c.id)).fetchall()
    }
    if 'super_admin' not in existing_roles:
        bind.execute(
            sa.insert(roles_tbl).values(
                kode='super_admin',
                nama='Admin Super',
                deskripsi=(
                    'Pengelola eksklusif master data (fakultas, program studi, lokasi kejadian, kategori) '
                    'dan manajemen akun pengguna dengan pemisahan tugas dari operasional Komisi I.'
                ),
                is_active=True,
            )
        )
        existing_roles = {
            row[0]: row[1]
            for row in bind.execute(sa.select(roles_tbl.c.kode, roles_tbl.c.id)).fetchall()
        }

    existing_perms = {
        row[0]: row[1]
        for row in bind.execute(sa.select(perms_tbl.c.kode, perms_tbl.c.id)).fetchall()
    }
    to_insert_perms = [
        spec for spec in _NEW_MASTER_PERMISSIONS if spec['kode'] not in existing_perms
    ]
    if to_insert_perms:
        op.bulk_insert(perms_tbl, to_insert_perms)
        existing_perms = {
            row[0]: row[1]
            for row in bind.execute(sa.select(perms_tbl.c.kode, perms_tbl.c.id)).fetchall()
        }

    if 'user.manage' in existing_perms:
        bind.execute(
            sa.update(perms_tbl)
            .where(perms_tbl.c.kode == 'user.manage')
            .values(
                deskripsi=(
                    'Mengelola akun pengguna dan penugasan peran secara terkontrol '
                    '(diberikan eksklusif kepada super_admin; nol grant default bagi koordinator/anggota/mahasiswa).'
                )
            )
        )

    super_admin_role_id = existing_roles['super_admin']
    existing_pairs = {
        (row[0], row[1])
        for row in bind.execute(
            sa.select(role_perms_tbl.c.role_id, role_perms_tbl.c.permission_id)
        ).fetchall()
    }
    new_mappings = [
        {'role_id': super_admin_role_id, 'permission_id': existing_perms[perm_code]}
        for perm_code in _SUPER_ADMIN_PERMISSION_CODES
        if perm_code in existing_perms
        and (super_admin_role_id, existing_perms[perm_code]) not in existing_pairs
    ]
    if new_mappings:
        op.bulk_insert(role_perms_tbl, new_mappings)


def downgrade() -> None:
    bind = op.get_bind()

    # Guard against corrupting or failing silently if super_admin accounts already exist
    super_admin_count = int(
        bind.execute(
            sa.text("SELECT COUNT(*) FROM pengguna WHERE peran = 'super_admin'")
        ).scalar_one()
        or 0
    )
    if super_admin_count > 0:
        raise RuntimeError(
            f"Rollback diblokir: masih terdapat {super_admin_count} akun dengan peran 'super_admin'. "
            "Ubah atau nonaktifkan akun tersebut terlebih dahulu sebelum menurunkan migrasi."
        )

    super_admin_role_id = bind.execute(
        sa.text("SELECT id FROM roles WHERE kode = 'super_admin'")
    ).scalar_one_or_none()
    if super_admin_role_id is not None:
        bind.execute(
            sa.text("DELETE FROM role_permissions WHERE role_id = :role_id"),
            {'role_id': super_admin_role_id},
        )

    master_codes = tuple(spec['kode'] for spec in _NEW_MASTER_PERMISSIONS)
    bind.execute(
        sa.text(
            "DELETE FROM role_permissions WHERE permission_id IN "
            "(SELECT id FROM permissions WHERE kode IN :codes)"
        ).bindparams(sa.bindparam('codes', expanding=True)),
        {'codes': list(master_codes)},
    )
    bind.execute(
        sa.text("DELETE FROM permissions WHERE kode IN :codes").bindparams(
            sa.bindparam('codes', expanding=True)
        ),
        {'codes': list(master_codes)},
    )
    bind.execute(sa.text("DELETE FROM roles WHERE kode = 'super_admin'"))

    op.alter_column(
        'pengguna',
        'peran',
        existing_type=sa.Enum(
            'mahasiswa',
            'anggota',
            'koordinator',
            'super_admin',
            name='peran_pengguna_enum',
        ),
        type_=sa.Enum('mahasiswa', 'anggota', 'koordinator', name='peran_pengguna_enum'),
        existing_nullable=False,
        nullable=False,
        existing_server_default=sa.text("'mahasiswa'"),
        server_default=sa.text("'mahasiswa'"),
    )
