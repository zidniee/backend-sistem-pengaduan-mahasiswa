from dataclasses import dataclass
from typing import Dict, Tuple

from app.modules.rbac.constants import PermissionCode
from app.modules.users.models import PeranPengguna


@dataclass(frozen=True)
class RoleDefinition:
    """Master RBAC role metadata synchronized with database roles table."""

    kode: str
    nama: str
    deskripsi: str
    is_active: bool = True


@dataclass(frozen=True)
class PermissionDefinition:
    """Master RBAC permission metadata synchronized with database permissions table."""

    kode: str
    nama: str
    modul: str
    deskripsi: str
    is_active: bool = True


ROLE_DEFINITIONS: Tuple[RoleDefinition, ...] = (
    RoleDefinition(
        kode=PeranPengguna.KOORDINATOR.value,
        nama="Ketua Komisi I",
        deskripsi=(
            "Koordinator / Ketua Komisi I (Advokasi & Pengawasan) dengan kewenangan penuh "
            "dashboard, verifikasi intake, validasi ML, penugasan PIC, kasus, tim, audiensi, ekspor, "
            "serta pengelolaan master data formulir aspirasi (fakultas, program studi, lokasi kejadian, kategori, unit tujuan)."
        ),
    ),
    RoleDefinition(
        kode=PeranPengguna.ANGGOTA.value,
        nama="Anggota Komisi I",
        deskripsi=(
            "Anggota Komisi I dengan kewenangan terbatas pada pembacaan dan pembaruan progres "
            "kasus yang ditugaskan langsung kepadanya (object-level ownership)."
        ),
    ),
    RoleDefinition(
        kode=PeranPengguna.MAHASISWA.value,
        nama="Mahasiswa UMS",
        deskripsi=(
            "Pengguna mahasiswa pada portal publik aspirasi (pengajuan teridentifikasi, "
            "pelacakan tiket, dan akun pribadi) tanpa akses dashboard internal."
        ),
    ),
    RoleDefinition(
        kode=PeranPengguna.SUPER_ADMIN.value,
        nama="Admin Super",
        deskripsi=(
            "Peran administratif terpisah dari operasional Komisi I dan pengelolaan master data formulir "
            "(memegang user.manage; rincian kewenangan tambahan tetap OPEN sesuai prinsip least privilege)."
        ),
    ),
)

PERMISSION_DEFINITIONS: Tuple[PermissionDefinition, ...] = (
    PermissionDefinition(
        kode=PermissionCode.ASPIRATION_CREATE.value,
        nama="Ajukan Aspirasi",
        modul="aspirations",
        deskripsi="Mengajukan aspirasi sebagai pengguna terautentikasi (requirement_api.md §8.2, §12.2).",
    ),
    PermissionDefinition(
        kode=PermissionCode.ASPIRATION_VIEW.value,
        nama="Lihat Semua Aspirasi Intake",
        modul="aspirations",
        deskripsi="Melihat daftar dan detail seluruh aspirasi masuk Komisi I (khusus koordinator).",
    ),
    PermissionDefinition(
        kode=PermissionCode.ASPIRATION_VERIFY.value,
        nama="Verifikasi Aspirasi",
        modul="aspirations",
        deskripsi="Melakukan verifikasi accept, request_info, atau reject pada intake aspirasi.",
    ),
    PermissionDefinition(
        kode=PermissionCode.ASPIRATION_ASSIGN.value,
        nama="Promosi & Penugasan Kasus",
        modul="workflow",
        deskripsi="Mempromosikan aspirasi ke kasus operasional serta menetapkan/mengalihkan PIC.",
    ),
    PermissionDefinition(
        kode=PermissionCode.CASE_VIEW_OWN.value,
        nama="Lihat Kasus Ditugaskan",
        modul="workflow",
        deskripsi="Melihat daftar/detail kasus dan unduhan lampiran terkait sesuai batas kepemilikan PIC.",
    ),
    PermissionDefinition(
        kode=PermissionCode.ASPIRATION_UPDATE.value,
        nama="Perbarui Progres Kasus",
        modul="workflow",
        deskripsi="Memperbarui progres dan catatan tindak lanjut kasus (anggota terbatas pada kasus miliknya).",
    ),
    PermissionDefinition(
        kode=PermissionCode.ASPIRATION_RESOLVE.value,
        nama="Tutup, Eskalasi & Ubah Prioritas Kasus",
        modul="workflow",
        deskripsi="Menutup kasus Selesai, mengubah prioritas, dan menetapkan eskalasi (least privilege: koordinator).",
    ),
    PermissionDefinition(
        kode=PermissionCode.CLASSIFICATION_VALIDATE.value,
        nama="Validasi & Koreksi Klasifikasi ML",
        modul="classification",
        deskripsi="Menyetujui atau mengoreksi 3 output Linear SVM pada alur Human-in-the-Loop.",
    ),
    PermissionDefinition(
        kode=PermissionCode.DASHBOARD_VIEW.value,
        nama="Akses Dashboard & Monitoring Tim",
        modul="dashboard",
        deskripsi="Melihat ringkasan KPI dashboard, Live Board, dan kinerja anggota Komisi I.",
    ),
    PermissionDefinition(
        kode=PermissionCode.ADVOCACY_MANAGE.value,
        nama="Kelola Audiensi & Bank Isu",
        modul="advocacy",
        deskripsi="Mengelola log audiensi kampus dan rekomendasi Bank Isu Komisi I.",
    ),
    PermissionDefinition(
        kode=PermissionCode.REPORT_EXPORT.value,
        nama="Ekspor & Riwayat Laporan",
        modul="advocacy",
        deskripsi="Mempratinjau, mengunduh laporan PDF/XLSX/CSV, dan melihat riwayat ekspor.",
    ),
    PermissionDefinition(
        kode=PermissionCode.USER_MANAGE.value,
        nama="Kelola Akun Pengguna",
        modul="users",
        deskripsi=(
            "Mengelola akun pengguna dan penugasan peran secara terkontrol "
            "(diberikan eksklusif kepada super_admin; nol grant default bagi koordinator/anggota/mahasiswa)."
        ),
    ),
    PermissionDefinition(
        kode=PermissionCode.MASTER_FAKULTAS_MANAGE.value,
        nama="Kelola Master Fakultas",
        modul="master",
        deskripsi="Menambah, memperbarui, dan menonaktifkan data master fakultas asal pelapor.",
    ),
    PermissionDefinition(
        kode=PermissionCode.MASTER_PRODI_MANAGE.value,
        nama="Kelola Master Program Studi",
        modul="master",
        deskripsi="Menambah, memperbarui, dan menonaktifkan data master program studi per fakultas.",
    ),
    PermissionDefinition(
        kode=PermissionCode.MASTER_LOKASI_MANAGE.value,
        nama="Kelola Master Lokasi Kejadian",
        modul="master",
        deskripsi="Menambah, memperbarui, dan menonaktifkan data master lokasi kejadian (gedung dan lantai).",
    ),
    PermissionDefinition(
        kode=PermissionCode.MASTER_KATEGORI_MANAGE.value,
        nama="Kelola Master Kategori Aspirasi",
        modul="master",
        deskripsi="Menambah, memperbarui, dan menonaktifkan data master kategori aspirasi serta target SLA.",
    ),
    PermissionDefinition(
        kode=PermissionCode.MASTER_UNIT_TUJUAN_MANAGE.value,
        nama="Kelola Master Unit Tujuan",
        modul="master",
        deskripsi="Menambah, memperbarui, dan menonaktifkan data master unit tujuan operasional tanpa mengubah kelas model ML.",
    ),
)

DEFAULT_ROLE_PERMISSION_MATRIX: Dict[str, Tuple[PermissionCode, ...]] = {
    PeranPengguna.SUPER_ADMIN.value: (
        PermissionCode.USER_MANAGE,
    ),
    PeranPengguna.KOORDINATOR.value: (
        PermissionCode.ASPIRATION_CREATE,
        PermissionCode.ASPIRATION_VIEW,
        PermissionCode.ASPIRATION_VERIFY,
        PermissionCode.ASPIRATION_ASSIGN,
        PermissionCode.CASE_VIEW_OWN,
        PermissionCode.ASPIRATION_UPDATE,
        PermissionCode.ASPIRATION_RESOLVE,
        PermissionCode.CLASSIFICATION_VALIDATE,
        PermissionCode.DASHBOARD_VIEW,
        PermissionCode.ADVOCACY_MANAGE,
        PermissionCode.REPORT_EXPORT,
        PermissionCode.MASTER_FAKULTAS_MANAGE,
        PermissionCode.MASTER_PRODI_MANAGE,
        PermissionCode.MASTER_LOKASI_MANAGE,
        PermissionCode.MASTER_KATEGORI_MANAGE,
        PermissionCode.MASTER_UNIT_TUJUAN_MANAGE,
    ),
    PeranPengguna.ANGGOTA.value: (
        PermissionCode.ASPIRATION_CREATE,
        PermissionCode.CASE_VIEW_OWN,
        PermissionCode.ASPIRATION_UPDATE,
    ),
    PeranPengguna.MAHASISWA.value: (
        PermissionCode.ASPIRATION_CREATE,
    ),
}
