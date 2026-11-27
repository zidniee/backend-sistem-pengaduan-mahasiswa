from datetime import date
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, Date, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.mysql import INTEGER
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    MYSQL_TABLE_OPTS,
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    mysql_enum,
)
from app.modules.aspirations.models import StatusAspirasi

if TYPE_CHECKING:
    from app.modules.aspirations.models import Aspirasi
    from app.modules.users.models import Pengguna


class RiwayatStatus(Base, TimestampMixin, SoftDeleteMixin):
    """Status timeline for public tracking and internal case progress history."""

    __tablename__ = "riwayat_status"
    __table_args__ = (
        Index("idx_riwayat_waktu", "aspirasi_id", "created_at"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    aspirasi_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("aspirasi.id", name="fk_riwayat_aspirasi", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    pengguna_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_riwayat_pengguna", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    status: Mapped[StatusAspirasi] = mapped_column(
        mysql_enum(StatusAspirasi, name="riwayat_status_enum"),
        nullable=False,
    )
    status_verifikasi: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    aksi_label: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    catatan_publik: Mapped[str] = mapped_column(Text, nullable=False)
    tampil_publik: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    aspirasi: Mapped["Aspirasi"] = relationship("Aspirasi", back_populates="riwayat_status")
    pengguna: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        back_populates="riwayat_status_dibuat",
    )


class RiwayatPenugasan(Base, TimestampMixin, SoftDeleteMixin):
    """Audit trail for initial PIC assignments and reassignments."""

    __tablename__ = "riwayat_penugasan"
    __table_args__ = (
        Index("idx_penugasan_aspirasi", "aspirasi_id", "created_at"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    aspirasi_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("aspirasi.id", name="fk_penugasan_aspirasi", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    pic_sebelumnya_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_penugasan_pic_lama", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    pic_baru_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_penugasan_pic_baru", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    ditugaskan_oleh_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_penugasan_pemberi", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    tenggat_tugas: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    catatan: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    aspirasi: Mapped["Aspirasi"] = relationship("Aspirasi", back_populates="riwayat_penugasan")
    pic_sebelumnya: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        foreign_keys=[pic_sebelumnya_id],
    )
    pic_baru: Mapped["Pengguna"] = relationship(
        "Pengguna",
        foreign_keys=[pic_baru_id],
        back_populates="penugasan_diterima",
    )
    ditugaskan_oleh: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        foreign_keys=[ditugaskan_oleh_id],
    )
