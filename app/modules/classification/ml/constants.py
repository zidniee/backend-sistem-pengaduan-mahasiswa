"""Canonical ML classification labels aligned with the final experiment dataset and artifact."""

from typing import Tuple

from app.modules.aspirations.models import UrgensiAspirasi

# Exact 9 aspiration categories from `ml/dataset/dataset_aspirasi_ums_full.csv`
# and `ml/model_result/pipeline_aspirasi_ums.joblib` (Estimator 0).
CANONICAL_CATEGORIES: Tuple[Tuple[str, str, int], ...] = (
    (
        "AIK, Pesantren, & Perkaderan",
        "Pembinaan Al-Islam dan Kemuhammadiyahan, kegiatan pesantren mahasiswa, mentoring, dan perkaderan.",
        5,
    ),
    (
        "Akademik & Pembelajaran",
        "Perkuliahan, KRS, jadwal kuliah/ujian, transkrip nilai, bimbingan skripsi, dan layanan akademik.",
        3,
    ),
    (
        "Fasilitas & Infrastruktur Kampus",
        "Kerusakan ruang kuliah, AC, proyektor, listrik, sanitasi, aksesibilitas, dan prasarana kampus.",
        5,
    ),
    (
        "Kekerasan, Perundungan, & Diskriminasi",
        "Laporan kekerasan seksual, perundungan, diskriminasi, intimidasi, dan pelanggaran etika kampus.",
        2,
    ),
    (
        "Kemahasiswaan, Beasiswa, & Talenta",
        "Organisasi kemahasiswaan, perizinan kegiatan, kompetisi mahasiswa, beasiswa, dan pengembangan minat bakat.",
        5,
    ),
    (
        "Keuangan & Biaya Pendidikan",
        "UKT/SPP, keringanan biaya kuliah, cicilan pembayaran, refund administrasi, dan layanan keuangan.",
        7,
    ),
    (
        "Riset, Pengabdian (KKN), & Publikasi",
        "Kuliah Kerja Nyata (KKN), penelitian mahasiswa, hibah riset, publikasi ilmiah, dan hak kekayaan intelektual.",
        5,
    ),
    (
        "Teknologi Informasi & Jaringan",
        "Gangguan Wi-Fi kampus, portal SIA/MyKRS, LMS, SSO, email institusi, dan infrastruktur jaringan digital.",
        3,
    ),
    (
        "Urusan Internasional & Kemitraan",
        "Program pertukaran mahasiswa, kemitraan internasional, layanan mahasiswa asing, dan kerja sama eksternal.",
        5,
    ),
)

CANONICAL_CATEGORY_NAMES: Tuple[str, ...] = tuple(item[0] for item in CANONICAL_CATEGORIES)

# Exact 4 urgency levels matching `UrgensiAspirasi` enum.
CANONICAL_URGENCY_LABELS: Tuple[str, ...] = tuple(member.value for member in UrgensiAspirasi)

CANONICAL_TARGET_UNIT_SPECS: Tuple[Tuple[str, str], ...] = (
    ("DIR_AKADEMIK_ADMISI", "Direktorat Akademik dan Admisi"),
    ("DIR_ASET_SARPRAS", "Direktorat Aset, Sarana, dan Prasarana"),
    ("DIR_KEMAHASISWAAN", "Direktorat Kemahasiswaan dan Pengembangan Talenta Inovasi"),
    ("DIR_KEUANGAN", "Direktorat Keuangan"),
    ("DIR_PASCASARJANA", "Direktorat Pascasarjana"),
    ("DIR_REPUTASI_UI", "Direktorat Reputasi, Kemitraan, dan Urusan Internasional"),
    ("DIR_RISET_KI", "Direktorat Riset, Pengabdian kepada Masyarakat, Publikasi, dan Sentra KI"),
    ("DIR_STI", "Direktorat Sistem dan Teknologi Informasi"),
    ("LEMBAGA_MK_BAHASA", "Lembaga Pengembangan Mata Kuliah dan Layanan Bahasa"),
    ("LEMBAGA_PIP", "Lembaga Pengembangan Pendidikan dan Inovasi Pembelajaran"),
    ("LEMBAGA_PPA", "Lembaga Pengembangan Persyarikatan, Pengkaderan, dan Alumni"),
    ("LEMBAGA_PAIK", "Lembaga Pengembangan Pondok, Al-Islam, dan Kemuhammadiyahan"),
    ("SATGAS_PPKPT", "Satgas PPKPT"),
)

# Exact 13 target units from `ml/dataset/dataset_aspirasi_ums_full.csv`
# and `ml/model_result/pipeline_aspirasi_ums.joblib` (Estimator 2).
CANONICAL_TARGET_UNITS: Tuple[str, ...] = tuple(
    nama for _kode, nama in CANONICAL_TARGET_UNIT_SPECS
)

CANONICAL_TARGET_UNIT_SET: frozenset[str] = frozenset(CANONICAL_TARGET_UNITS)
