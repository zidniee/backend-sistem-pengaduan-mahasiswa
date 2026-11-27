import enum
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.modules.users.models import User
    from app.modules.workflow.models import RiwayatStatus


# ===========================================================================
# 1. Enumerations
# ===========================================================================

class StatusAspirasi(str, enum.Enum):
    """Workflow status lifecycle of a student aspiration."""
    MENUNGGU = "MENUNGGU"              # Baru diajukan oleh mahasiswa
    DITINJAU = "DITINJAU"              # Sedang ditinjau oleh Koordinator Komisi
    DITUGASKAN = "DITUGASKAN"          # Sudah didisposisikan kepada Anggota Komisi
    DIPROSES = "DIPROSES"              # Sedang dalam proses advokasi / investigasi
    SELESAI = "SELESAI"                # Aspirasi selesai ditindaklanjuti
    DITOLAK = "DITOLAK"                # Ditolak (misal: aduan tidak valid/duplikat)


class PrioritasAspirasi(str, enum.Enum):
    """Urgency / priority level of an aspiration."""
    RENDAH = "RENDAH"
    SEDANG = "SEDANG"
    TINGGI = "TINGGI"


class StatusValidasiML(str, enum.Enum):
    """Human-in-the-Loop ML recommendation review status."""
    PENDING = "PENDING"                # Belum ditinjau oleh koordinator
    DISETUJUI = "DISETUJUI"            # Koordinator menyetujui rekomendasi ML
    DIKOREKSI = "DIKOREKSI"            # Koordinator mengoreksi rekomendasi ML


class TipeLampiran(str, enum.Enum):
    """Classification of uploaded attachments."""
    BUKTI_ADUAN = "BUKTI_ADUAN"                # Diunggah mahasiswa saat melapor
    BUKTI_PENYELESAIAN = "BUKTI_PENYELESAIAN"  # Diunggah DPM saat menyelesaikan aduan


# ===========================================================================
# 2. Database Models
# ===========================================================================

class Kategori(Base, TimestampMixin):
    """Master table for aspiration categories (e.g. Akademik, Fasilitas, Sarpras)."""
    __tablename__ = "kategori"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nama: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    deskripsi: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Relationships
    aspirasi_list: Mapped[List["Aspirasi"]] = relationship(
        "Aspirasi",
        back_populates="kategori",
        cascade="all, delete-orphan",
    )


class Aspirasi(Base, TimestampMixin):
    """Main student aspiration / complaint table."""
    __tablename__ = "aspirasi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Tracking & Core Information
    kode_tiket: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
        index=True,
        doc="Unique ticket code for tracking (e.g. ASP-202610-0001)",
    )
    judul: Mapped[str] = mapped_column(String(255), nullable=False)
    deskripsi: Mapped[str] = mapped_column(Text, nullable=False)

    # Privacy & Contact Details
    is_anonymous: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        doc="True if student chooses to hide identity from public",
    )
    nama_pelapor_anonim: Mapped[Optional[str]] = mapped_column(
        String(150),
        nullable=True,
        doc="Optional contact name for anonymous submissions",
    )
    email_pelapor: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        doc="Contact email for tracking / notifications",
    )

    # Status, Priority & Target Unit
    status: Mapped[StatusAspirasi] = mapped_column(
        Enum(StatusAspirasi),
        default=StatusAspirasi.MENUNGGU,
        nullable=False,
        index=True,
    )
    prioritas: Mapped[PrioritasAspirasi] = mapped_column(
        Enum(PrioritasAspirasi),
        default=PrioritasAspirasi.SEDANG,
        nullable=False,
        index=True,
    )
    unit_tujuan: Mapped[Optional[str]] = mapped_column(
        String(150),
        nullable=True,
        index=True,
        doc="Target unit/bureau (e.g. BAA, BKA, Sarpras, Fakultas)",
    )

    # Foreign Keys (Users & Category)
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="ID of registered student (nullable for guest/anonymous reports)",
    )
    kategori_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("kategori.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    penanggung_jawab_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="ID of assigned DPM committee member",
    )

    # Machine Learning / HITL (Human-in-the-Loop) Recommendations
    prediksi_kategori: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    prediksi_prioritas: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    prediksi_unit_tujuan: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    skor_kepercayaan_ml: Mapped[Optional[float]] = mapped_column(
        doc="Confidence probability score of ML prediction",
        nullable=True,
    )
    status_rekomendasi: Mapped[StatusValidasiML] = mapped_column(
        Enum(StatusValidasiML),
        default=StatusValidasiML.PENDING,
        nullable=False,
    )

    # Relationships
    kategori: Mapped[Optional["Kategori"]] = relationship(
        "Kategori",
        back_populates="aspirasi_list",
    )
    pelapor: Mapped[Optional["User"]] = relationship(
        "User",
        foreign_keys=[user_id],
        back_populates="aspirasi_pelapor",
    )
    penanggung_jawab: Mapped[Optional["User"]] = relationship(
        "User",
        foreign_keys=[penanggung_jawab_id],
        back_populates="aspirasi_penugasan",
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
    survei_kepuasan: Mapped[Optional["SurveiKepuasan"]] = relationship(
        "SurveiKepuasan",
        back_populates="aspirasi",
        uselist=False,
        cascade="all, delete-orphan",
    )


class Lampiran(Base):
    """File attachments table for student evidence or resolution proof."""
    __tablename__ = "lampiran"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    aspirasi_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("aspirasi.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, doc="Size in bytes")
    tipe_lampiran: Mapped[TipeLampiran] = mapped_column(
        Enum(TipeLampiran),
        default=TipeLampiran.BUKTI_ADUAN,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    aspirasi: Mapped["Aspirasi"] = relationship("Aspirasi", back_populates="lampiran")


class SurveiKepuasan(Base):
    """Satisfaction survey submitted by student after resolution."""
    __tablename__ = "survei_kepuasan"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    aspirasi_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("aspirasi.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    rating: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        doc="Satisfaction rating scale 1 to 5",
    )
    ulasan: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        doc="Feedback, criticism, or suggestions from student",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    aspirasi: Mapped["Aspirasi"] = relationship("Aspirasi", back_populates="survei_kepuasan")
