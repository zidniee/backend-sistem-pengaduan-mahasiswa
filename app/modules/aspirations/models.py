import enum
from datetime import date, datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import INTEGER, TINYINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    MYSQL_TABLE_OPTS,
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    mysql_enum,
)

if TYPE_CHECKING:
    from app.modules.advocacy.models import AudiensiAspirasi, RekomendasiIsu
    from app.modules.classification.models import PrediksiML, RiwayatValidasiKlasifikasi
    from app.modules.master.models import Fakultas, LokasiKejadian, ProgramStudi, UnitTujuan
    from app.modules.users.models import Pengguna
    from app.modules.workflow.models import RiwayatPenugasan, RiwayatStatus


class ModeIdentitas(str, enum.Enum):
    """Reporter identity visibility mode."""

    ANONIM = "anonim"
    TERIDENTIFIKASI = "teridentifikasi"


class StatusVerifikasi(str, enum.Enum):
    """Intake verification lifecycle on Daftar Aspirasi."""

    MENUNGGU_VERIFIKASI = "menunggu_verifikasi"
    BUTUH_INFO = "butuh_info"
    DITERIMA = "diterima"
    DITOLAK = "ditolak"
    DITERUSKAN_KASUS = "diteruskan_kasus"


class StatusAspirasi(str, enum.Enum):
    """Operational handling status lifecycle aligned with MySQL core schema."""

    DITERIMA = "Diterima"
    DITINJAU = "Ditinjau"
    DITINDAKLANJUTI = "Ditindaklanjuti"
    MENUNGGU_TANGGAPAN = "Menunggu Tanggapan"
    SELESAI = "Selesai"
    DITOLAK = "Ditolak"


class UrgensiAspirasi(str, enum.Enum):
    """Aspiration urgency / priority level."""

    RENDAH = "Rendah"
    SEDANG = "Sedang"
    TINGGI = "Tinggi"
    KRITIS = "Kritis"


class TipeLampiran(str, enum.Enum):
    """Classification of uploaded evidence attachments."""

    BUKTI_PELAPOR = "bukti_pelapor"
    BUKTI_PENYELESAIAN = "bukti_penyelesaian"


class Kategori(Base, TimestampMixin, SoftDeleteMixin):
    """Master table for aspiration categories and default SLA targets."""

    __tablename__ = "kategori"
    __table_args__ = (
        UniqueConstraint("nama", name="uq_kategori_nama"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    nama: Mapped[str] = mapped_column(String(100), nullable=False)
    deskripsi: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    target_sla_hari: Mapped[int] = mapped_column(
        TINYINT(unsigned=True),
        default=7,
        server_default=text("7"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    aspirasi_list: Mapped[List["Aspirasi"]] = relationship(
        "Aspirasi",
        back_populates="kategori",
    )
    rekomendasi_isu_list: Mapped[List["RekomendasiIsu"]] = relationship(
        "RekomendasiIsu",
        back_populates="kategori",
    )


class Aspirasi(Base, TimestampMixin, SoftDeleteMixin):
    """Main student aspiration & advocacy case table (Option A: single extended entity)."""

    __tablename__ = "aspirasi"
    __table_args__ = (
        UniqueConstraint("kode_pelacakan", name="uq_aspirasi_tiket"),
        UniqueConstraint("nomor_kasus", name="uq_aspirasi_nomor_kasus"),
        CheckConstraint(
            "NOT (lokasi_id IS NOT NULL AND lokasi_lainnya IS NOT NULL)",
            name="chk_aspirasi_lokasi_eksklusif",
        ),
        Index("idx_aspirasi_status", "status"),
        Index("idx_aspirasi_tenggat", "tenggat_sla"),
        Index("idx_aspirasi_created_status", "created_at", "status"),
        Index("idx_aspirasi_pj_status", "penanggung_jawab_id", "status"),
        Index("idx_aspirasi_verif_created", "status_verifikasi", "created_at"),
        Index("idx_aspirasi_publik_created", "is_publik", "deleted_at", "created_at"),
        Index("idx_aspirasi_pelapor_created", "pelapor_id", "deleted_at", "created_at"),
        Index("idx_aspirasi_ip_hash_created", "ip_pengirim_hash", "created_at"),
        Index("idx_aspirasi_kode_akses_exp", "kode_akses_expires_at"),
        Index("idx_aspirasi_lokasi", "lokasi_id"),
        Index("idx_aspirasi_fakultas_prodi", "fakultas_id", "program_studi_id"),
        Index("idx_aspirasi_unit_tujuan", "unit_tujuan_id"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)

    # Identifiers
    kode_pelacakan: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        doc="Public ticket tracking code (e.g. ASP-UMS-2026-0001)",
    )
    nomor_kasus: Mapped[Optional[str]] = mapped_column(
        String(30),
        nullable=True,
        doc="Assigned operational case number after promotion (e.g. KAS-K1-2026-001)",
    )

    # Core Aspiration Content
    judul: Mapped[str] = mapped_column(String(255), nullable=False)
    isi: Mapped[str] = mapped_column(Text, nullable=False)

    # Reporter Privacy & Location Metadata
    mode_identitas: Mapped[ModeIdentitas] = mapped_column(
        mysql_enum(ModeIdentitas, name="mode_identitas_enum"),
        default=ModeIdentitas.ANONIM,
        server_default=text("'anonim'"),
        nullable=False,
    )
    is_rahasia: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("0"),
        nullable=False,
    )
    is_publik: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("0"),
        nullable=False,
    )
    alasan_pembatasan_publik: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    nama_pelapor: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    nim_pelapor: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    email_pelapor: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    whatsapp_pelapor: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    kampus: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    fakultas: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    prodi: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    fakultas_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("fakultas.id", name="fk_aspirasi_fakultas", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    program_studi_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("program_studi.id", name="fk_aspirasi_prodi", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    lokasi_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("lokasi_kejadian.id", name="fk_aspirasi_lokasi", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=True,
    )
    lokasi_lainnya: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    tanggal_kejadian: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # Non-login 2-Factor Access Code & Anti-Spam IP Hash (Phase 2.2.0)
    kode_akses_hash: Mapped[Optional[str]] = mapped_column(CHAR(64), nullable=True)
    kode_akses_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    ip_pengirim_hash: Mapped[Optional[str]] = mapped_column(CHAR(64), nullable=True)

    # Classification & Routing
    kategori_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("kategori.id", name="fk_aspirasi_kategori", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    unit_tujuan_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("unit_tujuan.id", name="fk_aspirasi_unit_tujuan", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    unit_tujuan: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    komisi_pengawal: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    # User Links (Reporter, Assigned PIC, Verifier, Case Promoter)
    pelapor_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_aspirasi_pelapor", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    penanggung_jawab_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_aspirasi_pj", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    diverifikasi_oleh_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_aspirasi_verifikator", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    dipromosikan_oleh_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_aspirasi_promotor", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )

    # Verification & Case Lifecycle States
    status_verifikasi: Mapped[StatusVerifikasi] = mapped_column(
        mysql_enum(StatusVerifikasi, name="status_verifikasi_enum"),
        default=StatusVerifikasi.MENUNGGU_VERIFIKASI,
        server_default=text("'menunggu_verifikasi'"),
        nullable=False,
    )
    status: Mapped[StatusAspirasi] = mapped_column(
        mysql_enum(StatusAspirasi, name="status_aspirasi_enum"),
        default=StatusAspirasi.DITERIMA,
        server_default=text("'Diterima'"),
        nullable=False,
    )
    urgensi: Mapped[UrgensiAspirasi] = mapped_column(
        mysql_enum(UrgensiAspirasi, name="urgensi_aspirasi_enum"),
        default=UrgensiAspirasi.SEDANG,
        server_default=text("'Sedang'"),
        nullable=False,
    )

    catatan_verifikasi: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    alasan_penolakan: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    diverifikasi_pada: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    dipromosikan_pada: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Operational SLA, Escalation & Resolution Tracking
    direspons_pertama_pada: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    tenggat_sla: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    selesai_pada: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    dieskalasi: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("0"),
        nullable=False,
    )
    tujuan_eskalasi: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    catatan_terakhir: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    hasil_akhir: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    kategori: Mapped[Optional["Kategori"]] = relationship("Kategori", back_populates="aspirasi_list")
    fakultas_ref: Mapped[Optional["Fakultas"]] = relationship(
        "Fakultas",
        back_populates="aspirasi_list",
    )
    program_studi_ref: Mapped[Optional["ProgramStudi"]] = relationship(
        "ProgramStudi",
        back_populates="aspirasi_list",
    )
    lokasi: Mapped[Optional["LokasiKejadian"]] = relationship(
        "LokasiKejadian",
        back_populates="aspirasi_list",
    )
    unit_tujuan_ref: Mapped[Optional["UnitTujuan"]] = relationship(
        "UnitTujuan",
        back_populates="aspirasi_list",
    )
    pelapor: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        foreign_keys=[pelapor_id],
        back_populates="aspirasi_dilaporkan",
    )
    penanggung_jawab: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        foreign_keys=[penanggung_jawab_id],
        back_populates="aspirasi_ditangani",
    )
    diverifikasi_oleh: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        foreign_keys=[diverifikasi_oleh_id],
    )
    dipromosikan_oleh: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        foreign_keys=[dipromosikan_oleh_id],
    )
    prediksi_ml_history: Mapped[List["PrediksiML"]] = relationship(
        "PrediksiML",
        back_populates="aspirasi",
        cascade="all, delete-orphan",
        order_by="PrediksiML.id",
    )
    riwayat_validasi_klasifikasi: Mapped[List["RiwayatValidasiKlasifikasi"]] = relationship(
        "RiwayatValidasiKlasifikasi",
        back_populates="aspirasi",
        cascade="all, delete-orphan",
        order_by="RiwayatValidasiKlasifikasi.created_at",
    )
    lampiran: Mapped[List["Lampiran"]] = relationship(
        "Lampiran",
        back_populates="aspirasi",
        cascade="all, delete-orphan",
    )
    riwayat_status: Mapped[List["RiwayatStatus"]] = relationship(
        "RiwayatStatus",
        back_populates="aspirasi",
        cascade="all, delete-orphan",
        order_by="RiwayatStatus.created_at",
    )
    riwayat_penugasan: Mapped[List["RiwayatPenugasan"]] = relationship(
        "RiwayatPenugasan",
        back_populates="aspirasi",
        cascade="all, delete-orphan",
        order_by="RiwayatPenugasan.created_at",
    )
    survei_kepuasan: Mapped[Optional["SurveiKepuasan"]] = relationship(
        "SurveiKepuasan",
        back_populates="aspirasi",
        uselist=False,
        cascade="all, delete-orphan",
    )
    audiensi_links: Mapped[List["AudiensiAspirasi"]] = relationship(
        "AudiensiAspirasi",
        back_populates="aspirasi",
        cascade="all, delete-orphan",
    )

    @property
    def is_anonymous(self) -> bool:
        """Derived boolean view over `mode_identitas` without a redundant DB column."""
        return self.mode_identitas == ModeIdentitas.ANONIM

    @property
    def latest_prediksi_ml(self) -> Optional["PrediksiML"]:
        """Return the latest non-deleted ML prediction row from append-only history."""
        active = [row for row in self.prediksi_ml_history if row.deleted_at is None]
        return active[-1] if active else None


class Lampiran(Base, TimestampMixin, SoftDeleteMixin):
    """Protected file attachment metadata for student evidence and resolution proof."""

    __tablename__ = "lampiran"
    __table_args__ = (
        Index("idx_lampiran_aspirasi", "aspirasi_id"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    aspirasi_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("aspirasi.id", name="fk_lampiran_aspirasi", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    nama_file: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        doc="Private filesystem/object key outside webroot",
    )
    url_file: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    ukuran_kb: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False)
    tipe_lampiran: Mapped[TipeLampiran] = mapped_column(
        mysql_enum(TipeLampiran, name="tipe_lampiran_enum"),
        default=TipeLampiran.BUKTI_PELAPOR,
        server_default=text("'bukti_pelapor'"),
        nullable=False,
    )

    aspirasi: Mapped["Aspirasi"] = relationship("Aspirasi", back_populates="lampiran")


class SurveiKepuasan(Base, TimestampMixin, SoftDeleteMixin):
    """Student satisfaction survey submitted once after an aspiration is Selesai."""

    __tablename__ = "survei_kepuasan"
    __table_args__ = (
        UniqueConstraint("aspirasi_id", name="uq_survei_aspirasi"),
        CheckConstraint("skor_bintang BETWEEN 1 AND 5", name="chk_survei_bintang"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    aspirasi_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("aspirasi.id", name="fk_survei_aspirasi", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    skor_bintang: Mapped[int] = mapped_column(TINYINT(unsigned=True), nullable=False)
    ulasan: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    aspirasi: Mapped["Aspirasi"] = relationship("Aspirasi", back_populates="survei_kepuasan")
