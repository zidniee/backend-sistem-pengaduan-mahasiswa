"""add_report_export_storage_and_expiry

Revision ID: 1a2b3c4d5e08
Revises: 1a2b3c4d5e07
Create Date: 2026-12-11 17:42:00.000000

Adds nullable private storage key (`storage_key`) and retention expiration
(`expires_at`) plus supporting query indexes to `riwayat_ekspor`.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "1a2b3c4d5e08"
down_revision: Union[str, None] = "1a2b3c4d5e07"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "riwayat_ekspor",
        sa.Column("storage_key", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "riwayat_ekspor",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "idx_ekspor_pengguna_created",
        "riwayat_ekspor",
        ["pengguna_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "idx_ekspor_expires",
        "riwayat_ekspor",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_constraint("fk_ekspor_pengguna", "riwayat_ekspor", type_="foreignkey")
    op.drop_index("idx_ekspor_expires", table_name="riwayat_ekspor")
    op.drop_index("idx_ekspor_pengguna_created", table_name="riwayat_ekspor")
    op.create_foreign_key(
        "fk_ekspor_pengguna",
        "riwayat_ekspor",
        "pengguna",
        ["pengguna_id"],
        ["id"],
        onupdate="CASCADE",
        ondelete="SET NULL",
    )
    op.drop_column("riwayat_ekspor", "expires_at")
    op.drop_column("riwayat_ekspor", "storage_key")
