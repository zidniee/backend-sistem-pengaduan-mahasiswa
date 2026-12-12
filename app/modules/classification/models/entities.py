import enum
from typing import TYPE_CHECKING, Optional

from sqlalchemy import ForeignKey, Index, Numeric, String, Text, text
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


class StatusInferensiML(str, enum.Enum):
    """Outcome status of Linear SVM + TF-IDF inference."""

    BERHASIL = "berhasil"
    GAGAL = "gagal"
    MODE_DEMO = "mode_demo"


class StatusValidasiML(str, enum.Enum):
    """Human-in-the-Loop validation status for ML recommendations."""

    PENDING = "pending"
    APPROVED = "approved"
    CORRECTED = "corrected"


class KeputusanValidasiML(str, enum.Enum):
    """Decision recorded during coordinator classification validation."""

    APPROVED = "approved"
    CORRECTED = "corrected"


class SumberModeML(str, enum.Enum):
    """Origin mode of the recommendation shown to the validator."""

    MODEL = "model"
    DEMONSTRATION = "demonstration"


class PrediksiML(Base, TimestampMixin, SoftDeleteMixin):
    """Append-only Linear SVM + TF-IDF predictions (strictly without confidence scores)."""

    __tablename__ = "prediksi_ml"
    __table_args__ = (
        Index("idx_prediksi_ml_aspirasi_created", "aspirasi_id", "created_at"),
        Index("idx_prediksi_ml_validasi", "status_validasi"),
        Index("idx_prediksi_ml_unit_tujuan", "prediksi_unit_tujuan_id"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    aspirasi_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("aspirasi.id", name="fk_prediksi_ml_aspirasi", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    prediksi_kategori_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("kategori.id", name="fk_prediksi_ml_kategori", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    prediksi_urgensi: Mapped[Optional[UrgensiAspirasi]] = mapped_column(
        mysql_enum(UrgensiAspirasi, name="prediksi_urgensi_enum"),
        nullable=True,
    )
    prediksi_unit_tujuan_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("unit_tujuan.id", name="fk_prediksi_ml_unit_tujuan", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    prediksi_unit_tujuan: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    prob_kategori: Mapped[Optional[float]] = mapped_column(
        Numeric(5, 4, asdecimal=False),
        nullable=True,
    )
    prob_urgensi: Mapped[Optional[float]] = mapped_column(
        Numeric(5, 4, asdecimal=False),
        nullable=True,
    )
    prob_unit_tujuan: Mapped[Optional[float]] = mapped_column(
        Numeric(5, 4, asdecimal=False),
        nullable=True,
    )
    status_inferensi: Mapped[StatusInferensiML] = mapped_column(
        mysql_enum(StatusInferensiML, name="status_inferensi_ml_enum"),
        default=StatusInferensiML.BERHASIL,
        server_default=text("'berhasil'"),
        nullable=False,
    )
    status_validasi: Mapped[StatusValidasiML] = mapped_column(
        mysql_enum(StatusValidasiML, name="status_validasi_ml_enum"),
        default=StatusValidasiML.PENDING,
        server_default=text("'pending'"),
        nullable=False,
    )
    model_version: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    pesan_error_ringkas: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    aspirasi: Mapped["Aspirasi"] = relationship("Aspirasi", back_populates="prediksi_ml_history")
    prediksi_kategori: Mapped[Optional["Kategori"]] = relationship("Kategori")
    prediksi_unit_tujuan_ref: Mapped[Optional["UnitTujuan"]] = relationship("UnitTujuan")


class RiwayatValidasiKlasifikasi(Base, TimestampMixin, SoftDeleteMixin):
    """Append-only audit trail of coordinator approvals, corrections, or manual classifications."""

    __tablename__ = "riwayat_validasi_klasifikasi"
    __table_args__ = (
        Index("idx_validasi_ml_aspirasi", "aspirasi_id", "created_at"),
        Index("idx_validasi_ml_prediksi", "prediksi_ml_id"),
        Index("idx_validasi_ml_awal_unit", "awal_unit_tujuan_id"),
        Index("idx_validasi_ml_final_unit", "final_unit_tujuan_id"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    aspirasi_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("aspirasi.id", name="fk_validasi_ml_aspirasi", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    prediksi_ml_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("prediksi_ml.id", name="fk_validasi_ml_prediksi", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    pengguna_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_validasi_ml_pengguna", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    keputusan: Mapped[KeputusanValidasiML] = mapped_column(
        mysql_enum(KeputusanValidasiML, name="keputusan_validasi_ml_enum"),
        nullable=False,
    )
    sumber_mode: Mapped[SumberModeML] = mapped_column(
        mysql_enum(SumberModeML, name="sumber_mode_ml_enum"),
        default=SumberModeML.MODEL,
        server_default=text("'model'"),
        nullable=False,
    )
    awal_kategori_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("kategori.id", name="fk_validasi_ml_awal_kat", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    awal_urgensi: Mapped[Optional[UrgensiAspirasi]] = mapped_column(
        mysql_enum(UrgensiAspirasi, name="awal_urgensi_ml_enum"),
        nullable=True,
    )
    awal_unit_tujuan_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("unit_tujuan.id", name="fk_validasi_ml_awal_unit", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    awal_unit_tujuan: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    final_kategori_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("kategori.id", name="fk_validasi_ml_final_kat", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    final_urgensi: Mapped[UrgensiAspirasi] = mapped_column(
        mysql_enum(UrgensiAspirasi, name="final_urgensi_ml_enum"),
        nullable=False,
    )
    final_unit_tujuan_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("unit_tujuan.id", name="fk_validasi_ml_final_unit", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    final_unit_tujuan: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    catatan: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    aspirasi: Mapped["Aspirasi"] = relationship(
        "Aspirasi",
        back_populates="riwayat_validasi_klasifikasi",
    )
    prediksi_ml: Mapped[Optional["PrediksiML"]] = relationship("PrediksiML")
    pengguna: Mapped[Optional["Pengguna"]] = relationship(
        "Pengguna",
        back_populates="riwayat_validasi_ml",
    )
    awal_kategori: Mapped[Optional["Kategori"]] = relationship(
        "Kategori",
        foreign_keys=[awal_kategori_id],
    )
    final_kategori: Mapped["Kategori"] = relationship(
        "Kategori",
        foreign_keys=[final_kategori_id],
    )
    awal_unit_tujuan_ref: Mapped[Optional["UnitTujuan"]] = relationship(
        "UnitTujuan",
        foreign_keys=[awal_unit_tujuan_id],
    )
    final_unit_tujuan_ref: Mapped[Optional["UnitTujuan"]] = relationship(
        "UnitTujuan",
        foreign_keys=[final_unit_tujuan_id],
    )
