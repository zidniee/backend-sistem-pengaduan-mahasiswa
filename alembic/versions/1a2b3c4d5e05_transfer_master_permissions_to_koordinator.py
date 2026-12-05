"""transfer_master_permissions_to_koordinator

Revision ID: 1a2b3c4d5e05
Revises: 1a2b3c4d5e04
Create Date: 2026-12-03 20:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = '1a2b3c4d5e05'
down_revision: Union[str, None] = '1a2b3c4d5e04'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FORM_MASTER_PERMISSION_CODES = (
    'master.fakultas.manage',
    'master.prodi.manage',
    'master.lokasi.manage',
    'master.kategori.manage',
)

_KOORDINATOR_DESC_NEW = (
    'Koordinator / Ketua Komisi I (Advokasi & Pengawasan) dengan kewenangan penuh '
    'dashboard, verifikasi intake, validasi ML, penugasan PIC, kasus, tim, audiensi, ekspor, '
    'serta pengelolaan master data formulir aspirasi (fakultas, program studi, lokasi kejadian, kategori).'
)
_KOORDINATOR_DESC_OLD = (
    'Koordinator / Ketua Komisi I (Advokasi & Pengawasan) dengan kewenangan penuh '
    'dashboard, verifikasi intake, validasi ML, penugasan PIC, kasus, tim, audiensi, dan ekspor.'
)
_SUPER_ADMIN_DESC_NEW = (
    'Peran administratif terpisah dari operasional Komisi I dan pengelolaan master data formulir '
    '(memegang user.manage; rincian kewenangan tambahan tetap OPEN sesuai prinsip least privilege).'
)
_SUPER_ADMIN_DESC_OLD = (
    'Pengelola eksklusif master data (fakultas, program studi, lokasi kejadian, kategori) '
    'dan manajemen akun pengguna dengan pemisahan tugas dari operasional Komisi I.'
)


def _transfer_master_permissions(
    *,
    from_role_kode: str,
    to_role_kode: str,
    koordinator_desc: str,
    super_admin_desc: str,
) -> None:
    bind = op.get_bind()
    roles_tbl = sa.table(
        'roles',
        sa.column('id', mysql.INTEGER(unsigned=True)),
        sa.column('kode', sa.String),
        sa.column('deskripsi', sa.Text),
    )
    perms_tbl = sa.table(
        'permissions',
        sa.column('id', mysql.INTEGER(unsigned=True)),
        sa.column('kode', sa.String),
    )
    role_perms_tbl = sa.table(
        'role_permissions',
        sa.column('role_id', mysql.INTEGER(unsigned=True)),
        sa.column('permission_id', mysql.INTEGER(unsigned=True)),
    )

    roles_by_kode = {
        row[0]: row[1]
        for row in bind.execute(sa.select(roles_tbl.c.kode, roles_tbl.c.id)).fetchall()
    }
    perms_by_kode = {
        row[0]: row[1]
        for row in bind.execute(
            sa.select(perms_tbl.c.kode, perms_tbl.c.id).where(
                perms_tbl.c.kode.in_(_FORM_MASTER_PERMISSION_CODES)
            )
        ).fetchall()
    }
    perm_ids = list(perms_by_kode.values())

    from_role_id = roles_by_kode.get(from_role_kode)
    to_role_id = roles_by_kode.get(to_role_kode)

    if from_role_id is not None and perm_ids:
        bind.execute(
            sa.delete(role_perms_tbl).where(
                role_perms_tbl.c.role_id == from_role_id,
                role_perms_tbl.c.permission_id.in_(perm_ids),
            )
        )

    if to_role_id is not None and perm_ids:
        existing_pairs = {
            (row[0], row[1])
            for row in bind.execute(
                sa.select(role_perms_tbl.c.role_id, role_perms_tbl.c.permission_id).where(
                    role_perms_tbl.c.role_id == to_role_id,
                    role_perms_tbl.c.permission_id.in_(perm_ids),
                )
            ).fetchall()
        }
        new_rows = [
            {'role_id': to_role_id, 'permission_id': pid}
            for pid in perm_ids
            if (to_role_id, pid) not in existing_pairs
        ]
        if new_rows:
            op.bulk_insert(role_perms_tbl, new_rows)

    if 'koordinator' in roles_by_kode:
        bind.execute(
            sa.update(roles_tbl)
            .where(roles_tbl.c.kode == 'koordinator')
            .values(deskripsi=koordinator_desc)
        )
    if 'super_admin' in roles_by_kode:
        bind.execute(
            sa.update(roles_tbl)
            .where(roles_tbl.c.kode == 'super_admin')
            .values(deskripsi=super_admin_desc)
        )


def upgrade() -> None:
    _transfer_master_permissions(
        from_role_kode='super_admin',
        to_role_kode='koordinator',
        koordinator_desc=_KOORDINATOR_DESC_NEW,
        super_admin_desc=_SUPER_ADMIN_DESC_NEW,
    )


def downgrade() -> None:
    _transfer_master_permissions(
        from_role_kode='koordinator',
        to_role_kode='super_admin',
        koordinator_desc=_KOORDINATOR_DESC_OLD,
        super_admin_desc=_SUPER_ADMIN_DESC_OLD,
    )
