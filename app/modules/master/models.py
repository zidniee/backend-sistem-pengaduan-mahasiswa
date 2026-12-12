from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.mysql import INTEGER
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    MYSQL_TABLE_OPTS,
    Base,
    SoftDeleteMixin,
    TimestampMixin,
)

if TYPE_CHECKING:
    from app.modules.advocacy.models import Audiensi, RekomendasiIsu
    from app.modules.aspirations.models import Aspirasi
    from app.modules.users.models import ProfilMahasiswa


class Fakultas(Base, TimestampMixin, SoftDeleteMixin):
    """Master table for student origin faculties (managed by Ketua Komisi I via master.fakultas.manage)."""

    __tablename__ = "fakultas"
    __table_args__ = (
        UniqueConstraint("kode", name="uq_fakultas_kode"),
        UniqueConstraint("nama", name="uq_fakultas_nama"),
        Index("idx_fakultas_active", "is_active", "deleted_at"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    kode: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    nama: Mapped[str] = mapped_column(String(150), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    program_studi_list: Mapped[List["ProgramStudi"]] = relationship(
        "ProgramStudi",
        back_populates="fakultas",
    )
    profil_mahasiswa_list: Mapped[List["ProfilMahasiswa"]] = relationship(
        "ProfilMahasiswa",
        back_populates="fakultas",
    )
    aspirasi_list: Mapped[List["Aspirasi"]] = relationship(
        "Aspirasi",
        back_populates="fakultas_ref",
    )


class ProgramStudi(Base, TimestampMixin, SoftDeleteMixin):
    """Master table for study programs linked to a parent faculty (managed via master.prodi.manage)."""

    __tablename__ = "program_studi"
    __table_args__ = (
        UniqueConstraint("kode", name="uq_prodi_kode"),
        UniqueConstraint("fakultas_id", "nama", "jenjang", name="uq_prodi_fakultas_nama_jenjang"),
        Index("idx_prodi_fakultas_active", "fakultas_id", "is_active", "deleted_at"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    fakultas_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("fakultas.id", name="fk_prodi_fakultas", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    kode: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    nama: Mapped[str] = mapped_column(String(150), nullable=False)
    jenjang: Mapped[str] = mapped_column(
        String(20),
        default="",
        server_default=text("''"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    fakultas: Mapped["Fakultas"] = relationship(
        "Fakultas",
        back_populates="program_studi_list",
    )
    profil_mahasiswa_list: Mapped[List["ProfilMahasiswa"]] = relationship(
        "ProfilMahasiswa",
        back_populates="program_studi",
    )
    aspirasi_list: Mapped[List["Aspirasi"]] = relationship(
        "Aspirasi",
        back_populates="program_studi_ref",
    )


class LokasiKejadian(Base, TimestampMixin, SoftDeleteMixin):
    """Master table for registered incident locations (building & floor, managed via master.lokasi.manage)."""

    __tablename__ = "lokasi_kejadian"
    __table_args__ = (
        UniqueConstraint("nama_gedung", "lantai", name="uq_lokasi_gedung_lantai"),
        Index("idx_lokasi_active", "is_active", "deleted_at", "nama_gedung"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    nama_gedung: Mapped[str] = mapped_column(String(120), nullable=False)
    lantai: Mapped[str] = mapped_column(
        String(50),
        default="",
        server_default=text("''"),
        nullable=False,
    )
    keterangan: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    aspirasi_list: Mapped[List["Aspirasi"]] = relationship(
        "Aspirasi",
        back_populates="lokasi",
    )


class UnitTujuan(Base, TimestampMixin, SoftDeleteMixin):
    """Master table for operational destination units, decoupled from frozen ML class labels."""

    __tablename__ = "unit_tujuan"
    __table_args__ = (
        UniqueConstraint("kode", name="uq_unit_tujuan_kode"),
        UniqueConstraint("nama", name="uq_unit_tujuan_nama"),
        UniqueConstraint("ml_class_label", name="uq_unit_tujuan_ml_class"),
        Index("idx_unit_tujuan_active", "is_active", "deleted_at", "nama"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    kode: Mapped[str] = mapped_column(String(30), nullable=False)
    nama: Mapped[str] = mapped_column(String(150), nullable=False)
    deskripsi: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    ml_class_label: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    aspirasi_list: Mapped[List["Aspirasi"]] = relationship(
        "Aspirasi",
        back_populates="unit_tujuan_ref",
    )
    audiensi_list: Mapped[List["Audiensi"]] = relationship(
        "Audiensi",
        back_populates="unit_tujuan_ref",
    )
    rekomendasi_isu_list: Mapped[List["RekomendasiIsu"]] = relationship(
        "RekomendasiIsu",
        back_populates="unit_tujuan_ref",
    )
