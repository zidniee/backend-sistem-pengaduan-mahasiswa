import enum
from datetime import date, datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.mysql import INTEGER
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    MYSQL_TABLE_OPTS,
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    mysql_enum,
)
from app.modules.aspirations.models import UrgensiAspirasi

if TYPE_CHECKING:
    from app.modules.aspirations.models import Aspirasi, Kategori
    from app.modules.master.models import UnitTujuan
    from app.modules.users.models import Pengguna


class StatusAudiensi(str, enum.Enum):
    """Status of institutional campus audience meetings."""

    TERJADWAL = "Terjadwal"
    TERLAKSANA = "Terlaksana"
    MENUNGGU_TINDAK_LANJUT = "Menunggu Tindak Lanjut"


class StatusRekomendasiIsu(str, enum.Enum):
    """Lifecycle status of strategic issue bank recommendations."""

    KAJIAN = "Kajian"
    DIAJUKAN_KE_REKTORAT = "Diajukan ke Rektorat"
    DITINDAKLANJUTI = "Ditindaklanjuti"
    SELESAI = "Selesai"


class FormatEkspor(str, enum.Enum):
    """Supported institutional report export formats."""

    PDF = "pdf"
    XLSX = "xlsx"
    CSV = "csv"


class ModePrivasiEkspor(str, enum.Enum):
    """Privacy redaction level applied to exported reports."""

    STANDAR_KELEMBAGAAN = "standar-kelembagaan"
    AUDIT_INTERNAL = "audit-internal"


class StatusEkspor(str, enum.Enum):
    """Outcome of a report export audit entry."""

    BERHASIL = "Berhasil"
    GAGAL = "Gagal"


class StatusAgendaParlemen(str, enum.Enum):
    """Status of scheduled DPM parliament agendas."""

    TERJADWAL = "Terjadwal"
    BERLANGSUNG = "Berlangsung"
    SELESAI = "Selesai"
    DIBATALKAN = "Dibatalkan"


class Audiensi(Base, TimestampMixin, SoftDeleteMixin):
    """Institutional campus audience / hearing log."""

    __tablename__ = "audiensi"
    __table_args__ = (
        Index("idx_audiensi_tanggal", "tanggal"),
        Index("idx_audiensi_status", "status"),
        Index("idx_audiensi_unit_tujuan_ref", "unit_tujuan_id"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    judul: Mapped[str] = mapped_column(String(255), nullable=False)
    tanggal: Mapped[date] = mapped_column(Date, nullable=False)
    waktu_label: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    lokasi: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    unit_tujuan_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("unit_tujuan.id", name="fk_audiensi_unit_tujuan", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    unit_tujuan: Mapped[str] = mapped_column(String(150), nullable=False)
    pimpinan_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_audiensi_pimpinan", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    status: Mapped[StatusAudiensi] = mapped_column(
        mysql_enum(StatusAudiensi, name="status_audiensi_enum"),
        default=StatusAudiensi.TERJADWAL,
        server_default=text("'Terjadwal'"),
        nullable=False,
    )
    ringkasan: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    hasil: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    pimpinan: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        back_populates="audiensi_dipimpin",
    )
    unit_tujuan_ref: Mapped[Optional["UnitTujuan"]] = relationship(
        "UnitTujuan",
        back_populates="audiensi_list",
    )
    aspirasi_links: Mapped[List["AudiensiAspirasi"]] = relationship(
        "AudiensiAspirasi",
        back_populates="audiensi",
        cascade="all, delete-orphan",
    )


class AudiensiAspirasi(Base):
    """Many-to-many pivot table linking campus audiences with related aspirations."""

    __tablename__ = "audiensi_aspirasi"
    __table_args__ = (MYSQL_TABLE_OPTS,)

    audiensi_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("audiensi.id", name="fk_piv_aud_audiensi", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    )
    aspirasi_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("aspirasi.id", name="fk_piv_aud_aspirasi", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    audiensi: Mapped["Audiensi"] = relationship("Audiensi", back_populates="aspirasi_links")
    aspirasi: Mapped["Aspirasi"] = relationship("Aspirasi", back_populates="audiensi_links")


class RekomendasiIsu(Base, TimestampMixin, SoftDeleteMixin):
    """Strategic issue bank and policy recommendations compiled by Commission I."""

    __tablename__ = "rekomendasi_isu"
    __table_args__ = (
        UniqueConstraint("kode", name="uq_rekomendasi_kode"),
        Index("idx_rekomendasi_unit_tujuan_ref", "unit_tujuan_id"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    kode: Mapped[str] = mapped_column(String(30), nullable=False)
    judul: Mapped[str] = mapped_column(String(255), nullable=False)
    kategori_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("kategori.id", name="fk_rekomendasi_kategori", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    cakupan_kampus: Mapped[str] = mapped_column(String(150), nullable=False)
    unit_tujuan_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("unit_tujuan.id", name="fk_rekomendasi_unit_tujuan", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    unit_tujuan: Mapped[str] = mapped_column(String(150), nullable=False)
    urgensi: Mapped[UrgensiAspirasi] = mapped_column(
        mysql_enum(UrgensiAspirasi, name="urgensi_rekomendasi_enum"),
        default=UrgensiAspirasi.SEDANG,
        server_default=text("'Sedang'"),
        nullable=False,
    )
    status: Mapped[StatusRekomendasiIsu] = mapped_column(
        mysql_enum(StatusRekomendasiIsu, name="status_rekomendasi_enum"),
        default=StatusRekomendasiIsu.KAJIAN,
        server_default=text("'Kajian'"),
        nullable=False,
    )
    isi_rekomendasi: Mapped[str] = mapped_column(Text, nullable=False)
    dibuat_oleh_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_rekomendasi_pembuat", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )

    kategori: Mapped["Kategori"] = relationship(
        "Kategori",
        back_populates="rekomendasi_isu_list",
    )
    dibuat_oleh: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        back_populates="rekomendasi_isu_dibuat",
    )
    unit_tujuan_ref: Mapped[Optional["UnitTujuan"]] = relationship(
        "UnitTujuan",
        back_populates="rekomendasi_isu_list",
    )


class RiwayatEkspor(Base):
    """Immutable audit trail for PDF/XLSX/CSV institutional report downloads."""

    __tablename__ = "riwayat_ekspor"
    __table_args__ = (
        Index("idx_ekspor_created", "created_at"),
        Index("idx_ekspor_pengguna_created", "pengguna_id", "created_at"),
        Index("idx_ekspor_expires", "expires_at"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    nomor_dokumen: Mapped[str] = mapped_column(String(60), nullable=False)
    pengguna_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_ekspor_pengguna", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    jenis_laporan: Mapped[str] = mapped_column(String(50), nullable=False)
    format: Mapped[FormatEkspor] = mapped_column(
        mysql_enum(FormatEkspor, name="format_ekspor_enum"),
        nullable=False,
    )
    mode_privasi: Mapped[ModePrivasiEkspor] = mapped_column(
        mysql_enum(ModePrivasiEkspor, name="mode_privasi_ekspor_enum"),
        nullable=False,
    )
    label_periode: Mapped[str] = mapped_column(String(100), nullable=False)
    preset_periode: Mapped[str] = mapped_column(String(30), nullable=False)
    tanggal_mulai: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    tanggal_selesai: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    ringkasan_filter: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    jumlah_record: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    nama_file: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[StatusEkspor] = mapped_column(
        mysql_enum(StatusEkspor, name="status_ekspor_enum"),
        default=StatusEkspor.BERHASIL,
        server_default=text("'Berhasil'"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    pengguna: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        back_populates="riwayat_ekspor",
    )


class AgendaParlemen(Base, TimestampMixin, SoftDeleteMixin):
    """Parliament meeting, hearing, and legislative schedule for dashboard & portal."""

    __tablename__ = "agenda_parlemen"
    __table_args__ = (
        Index("idx_agenda_tanggal", "tanggal"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    judul: Mapped[str] = mapped_column(String(255), nullable=False)
    jenis: Mapped[str] = mapped_column(String(80), nullable=False)
    tanggal: Mapped[date] = mapped_column(Date, nullable=False)
    waktu_label: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    lokasi: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    penyelenggara: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    status: Mapped[StatusAgendaParlemen] = mapped_column(
        mysql_enum(StatusAgendaParlemen, name="status_agenda_parlemen_enum"),
        default=StatusAgendaParlemen.TERJADWAL,
        server_default=text("'Terjadwal'"),
        nullable=False,
    )
