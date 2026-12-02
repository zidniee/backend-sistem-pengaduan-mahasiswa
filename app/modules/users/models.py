import enum
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, ForeignKey, Index, JSON, String, UniqueConstraint, text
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
    from app.modules.advocacy.models import Audiensi, RekomendasiIsu, RiwayatEkspor
    from app.modules.aspirations.models import Aspirasi
    from app.modules.auth.models import SesiPengguna
    from app.modules.classification.models import RiwayatValidasiKlasifikasi
    from app.modules.master.models import Fakultas, ProgramStudi
    from app.modules.rbac.models import Role
    from app.modules.workflow.models import RiwayatPenugasan, RiwayatStatus


class PeranPengguna(str, enum.Enum):
    """Canonical user roles enforced by backend RBAC."""

    MAHASISWA = "mahasiswa"
    ANGGOTA = "anggota"
    KOORDINATOR = "koordinator"
    SUPER_ADMIN = "super_admin"


ROLE_LABELS: dict[PeranPengguna, str] = {
    PeranPengguna.SUPER_ADMIN: "Admin Super — Pengelola Master Data & Akun",
    PeranPengguna.KOORDINATOR: "Ketua Komisi I — Advokasi & Pengawasan",
    PeranPengguna.ANGGOTA: "Anggota Komisi I — Advokasi & Pengawasan",
    PeranPengguna.MAHASISWA: "Mahasiswa UMS",
}


class KetersediaanPengurus(str, enum.Enum):
    """Operational availability status for Commission I staff."""

    TERSEDIA = "tersedia"
    PADAT = "padat"
    CUTI_SIDANG = "cuti_sidang"


class Pengguna(Base, TimestampMixin, SoftDeleteMixin):
    """Account table for students, Commission I members, and coordinators."""

    __tablename__ = "pengguna"
    __table_args__ = (
        UniqueConstraint("email", name="uq_pengguna_email"),
        UniqueConstraint("nomor_induk", name="uq_pengguna_nomor_induk"),
        Index("idx_pengguna_peran", "peran"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    nama: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(150), nullable=False)
    kata_sandi: Mapped[str] = mapped_column(String(255), nullable=False)
    peran: Mapped[PeranPengguna] = mapped_column(
        mysql_enum(PeranPengguna, name="peran_pengguna_enum"),
        default=PeranPengguna.MAHASISWA,
        server_default=text("'mahasiswa'"),
        nullable=False,
    )
    nomor_induk: Mapped[Optional[str]] = mapped_column(
        String(30),
        nullable=True,
        doc="NIM Mahasiswa atau NIK/NIA Pengurus DPM",
    )
    status_aktif: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    # Relationships
    profil_pengurus: Mapped[Optional["ProfilPengurus"]] = relationship(
        "ProfilPengurus",
        back_populates="pengguna",
        uselist=False,
        cascade="all, delete-orphan",
    )
    profil_mahasiswa: Mapped[Optional["ProfilMahasiswa"]] = relationship(
        "ProfilMahasiswa",
        back_populates="pengguna",
        uselist=False,
        cascade="all, delete-orphan",
    )
    aspirasi_dilaporkan: Mapped[List["Aspirasi"]] = relationship(
        "Aspirasi",
        foreign_keys="Aspirasi.pelapor_id",
        back_populates="pelapor",
    )
    aspirasi_ditangani: Mapped[List["Aspirasi"]] = relationship(
        "Aspirasi",
        foreign_keys="Aspirasi.penanggung_jawab_id",
        back_populates="penanggung_jawab",
    )
    riwayat_status_dibuat: Mapped[List["RiwayatStatus"]] = relationship(
        "RiwayatStatus",
        back_populates="pengguna",
    )
    riwayat_validasi_ml: Mapped[List["RiwayatValidasiKlasifikasi"]] = relationship(
        "RiwayatValidasiKlasifikasi",
        back_populates="pengguna",
    )
    penugasan_diterima: Mapped[List["RiwayatPenugasan"]] = relationship(
        "RiwayatPenugasan",
        foreign_keys="RiwayatPenugasan.pic_baru_id",
        back_populates="pic_baru",
    )
    audiensi_dipimpin: Mapped[List["Audiensi"]] = relationship(
        "Audiensi",
        back_populates="pimpinan",
    )
    rekomendasi_isu_dibuat: Mapped[List["RekomendasiIsu"]] = relationship(
        "RekomendasiIsu",
        back_populates="dibuat_oleh",
    )
    riwayat_ekspor: Mapped[List["RiwayatEkspor"]] = relationship(
        "RiwayatEkspor",
        back_populates="pengguna",
    )
    sesi_list: Mapped[List["SesiPengguna"]] = relationship(
        "SesiPengguna",
        back_populates="pengguna",
        cascade="all, delete-orphan",
    )
    rbac_role: Mapped[Optional["Role"]] = relationship(
        "Role",
        primaryjoin="foreign(Pengguna.peran) == remote(Role.kode)",
        viewonly=True,
        uselist=False,
    )


class ProfilPengurus(Base, TimestampMixin, SoftDeleteMixin):
    """Operational profile and workload capacity for internal DPM staff (1:1 with pengguna)."""

    __tablename__ = "profil_pengurus"
    __table_args__ = (MYSQL_TABLE_OPTS,)

    pengguna_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_profil_pengurus_pengguna", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    )
    komisi: Mapped[str] = mapped_column(
        String(100),
        default="Komisi I (Advokasi & Pengawasan)",
        server_default=text("'Komisi I (Advokasi & Pengawasan)'"),
        nullable=False,
    )
    jabatan: Mapped[str] = mapped_column(String(150), nullable=False)
    fakultas: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    prodi: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    spesialisasi_json: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    ketersediaan: Mapped[KetersediaanPengurus] = mapped_column(
        mysql_enum(KetersediaanPengurus, name="ketersediaan_pengurus_enum"),
        default=KetersediaanPengurus.TERSEDIA,
        server_default=text("'tersedia'"),
        nullable=False,
    )
    kapasitas_maksimal: Mapped[int] = mapped_column(
        TINYINT(unsigned=True),
        default=8,
        server_default=text("8"),
        nullable=False,
    )

    pengguna: Mapped["Pengguna"] = relationship(
        "Pengguna",
        back_populates="profil_pengurus",
    )


class ProfilMahasiswa(Base, TimestampMixin, SoftDeleteMixin):
    """Student identity profile for authenticated aspiration auto-fill (1:1 with pengguna)."""

    __tablename__ = "profil_mahasiswa"
    __table_args__ = (
        Index("idx_profil_mhs_fakultas_prodi", "fakultas_id", "program_studi_id"),
        MYSQL_TABLE_OPTS,
    )

    pengguna_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey(
            "pengguna.id",
            name="fk_profil_mhs_pengguna",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        primary_key=True,
    )
    fakultas_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey(
            "fakultas.id",
            name="fk_profil_mhs_fakultas",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=True,
    )
    program_studi_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey(
            "program_studi.id",
            name="fk_profil_mhs_prodi",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=True,
    )
    nomor_whatsapp: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)

    pengguna: Mapped["Pengguna"] = relationship(
        "Pengguna",
        back_populates="profil_mahasiswa",
    )
    fakultas: Mapped[Optional["Fakultas"]] = relationship(
        "Fakultas",
        back_populates="profil_mahasiswa_list",
    )
    program_studi: Mapped[Optional["ProgramStudi"]] = relationship(
        "ProgramStudi",
        back_populates="profil_mahasiswa_list",
    )
