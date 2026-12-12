# Implementation Plan — Phase 2.2.0 Stage 3
## Persiapan Perubahan Data Model, Proposal Skema & Rencana Migrasi

---

## Goal Description

Menyusun **rancangan teknis data model, rencana migrasi Alembic bertahap, dan analisis dampak kompatibilitas** untuk **Phase 2.2.0** berbasis bukti audit *read-only* atas implementasi aktual backend (commit `1568567` + 4 dokumen hasil Tahap 2), tanpa menyentuh source code (`app/`), skrip migrasi (`alembic/`), test (`test/`), `.env`, database MySQL, maupun repository frontend.

Setelah rencana ini disetujui, eksekusi Tahap 3 akan menghasilkan tepat **3 dokumen perencanaan terpisah di `docs/`**:
1. `docs/data-model-design-phase-2.2.0.md`
2. `docs/migration-plan-phase-2.2.0.md`
3. `docs/phase-2-2-0-stage3-impact-analysis.md`

Diikuti verifikasi *read-only* menyeluruh dan **Laporan Akhir Tahap 3 (Bagian A–H)** lalu berhenti pada **Approval Gate** sebelum Tahap 4.

---

## Ringkasan Bukti Audit Read-Only (Kondisi Aktual Repositori)

Seluruh temuan berikut diverifikasi langsung dari `app/models/`, `app/modules/*/models.py`, 5 revisi `alembic/versions/`, layanan aktif (`users`, `auth`, `rbac`, `aspirations`, `core`), dan `test/`:

### 1. Perbedaan Nama Tabel Aktual vs Asumsi Prompt (§5A)
| Referensi di Prompt | Nama Tabel Aktual di ORM & Alembic | Modul Sumber | Jumlah Kolom / Relasi |
| :--- | :--- | :--- | :--- |
| `users` | **`pengguna`** | [users/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/models.py#L48-L134) | `10` kolom, `2` UQ (`email`, `nomor_induk`), `1` IDX (`peran`), `SoftDelete` |
| `lampiran_aspirasi` | **`lampiran`** | [aspirations/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py#L299-L330) | `11` kolom, `1` FK (`aspirasi_id` CASCADE), `1` IDX, `SoftDelete` |
| `riwayat_status_aspirasi` | **`riwayat_status`** | [workflow/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/workflow/models.py#L22-L60) | `11` kolom, `2` FK (`aspirasi_id` CASCADE, `pengguna_id` SET NULL), `1` IDX, `SoftDelete` |
| `aspirasi` | `aspirasi` *(sesuai)* | [aspirations/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py#L113-L296) | `38` kolom, `5` FK, `2` UQ (`kode_pelacakan`, `nomor_kasus`), `5` IDX, `SoftDelete` |
| `kategori` | `kategori` *(sesuai)* | [aspirations/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py#L78-L110) | `8` kolom, `1` UQ (`nama`), `is_active`, `SoftDelete` |
| `profil_pengurus` | `profil_pengurus` *(sesuai)* | [users/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/models.py#L136-L173) | `11` kolom, PK=FK `pengguna_id` (CASCADE), `SoftDelete` |
| `prediksi_ml` | `prediksi_ml` *(sesuai)* | [classification/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/models.py#L52-L93) | `11` kolom, `2` FK, `1` UQ (`aspirasi_id`), `1` IDX, **0 kolom confidence** |
| `riwayat_validasi_klasifikasi` | `riwayat_validasi_klasifikasi` *(sesuai)* | [classification/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/models.py#L96-L163) | `15` kolom, `4` FK, `1` IDX, `SoftDelete` |
| `survei_kepuasan` | `survei_kepuasan` *(sesuai)* | [aspirations/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py#L333-L352) | `7` kolom, `1` FK, `1` UQ (`aspirasi_id`), `1` CHECK (`1..5`), `SoftDelete` |

- **Total Inventarisasi Aktual:** Tepat **20 tabel ORM** di `Base.metadata` (`8` aktif digunakan API/seeder: `pengguna`, `profil_pengurus`, `sesi_pengguna`, `riwayat_refresh_token`, `roles`, `permissions`, `role_permissions`, `kategori`; `12` skema siap pakai belum dipakai endpoint), **5 revisi Alembic linear** (`25c9063f2f1b` → `6f2a29f6135a` → `59f289631b3a` → `6532c4c898fc` → `47c83f604605` head), **11 path / 13 operasi OpenAPI aktif**, dan **66/66 test lulus** pada baseline Tahap 2.
- **Catatan Transparansi Koneksi MySQL Live:** Saat audit sesi ini (`2026-12-02`), layanan MySQL lokal (`localhost:3306`) dalam kondisi tidak menyala (`ConnectionRefusedError [WinError 1225]`). Seluruh skema diverifikasi 100% dari source code ORM (`Base.metadata`), seluruh 5 berkas migrasi Alembic, dan dicocokkan dengan bukti inspeksi live `db_pengaduan_aspirasi` pada Tahap 1 (`21` tabel = `20` ORM + `alembic_version = 47c83f604605`, `aspirasi = 0`, `kategori = 6`, `pengguna = 3`, `profil_pengurus = 2`, `roles = 3`, `permissions = 12`, `role_permissions = 15`).
- **Baseline Git Pra-Tahap 3:**
  - Backend: 4 berkas hasil Tahap 2 belum di-commit (` M docs/PRD.md`, ` M docs/api-contract.md`, ` M docs/architecture.md`, `?? docs/business-rules.md`) — wajib dipertahankan utuh tanpa disentuh.
  - Frontend: `163` item lokal — wajib 100% tidak tersentuh.

### 2. Temuan Kritis Kompatibilitas dari Source Code Aktif
1. **Guard Anti-Eskalasi Role pada `UserManagementService._ensure_no_role_escalation()` ([users/service.py:149-163](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/service.py#L149-L163)):**
   - Guard saat ini mewajibkan `target_role_permissions.issubset(actor_ctx.permissions)`.
   - **Dampak Kritikal:** Jika `super_admin` hanya diberi izin tata kelola (`user.manage` + `master.*`) tanpa 11 izin operasional Komisi I (*separation of duties*), maka **`super_admin` akan ditolak `403 FORBIDDEN_ROLE_ESCALATION` saat membuat/menetapkan akun `koordinator` atau `anggota`**!
   - **Rekomendasi untuk Tahap 4:** Tetap menjaga *least privilege* (jangan memberi `super_admin` izin verifikasi/advokasi kasus Komisi I), lalu memperbarui `_ensure_no_role_escalation()` agar mengenali aturan tata kelola bahwa peran `super_admin` pemegang `user.manage` berwenang mengelola peran operasional (`koordinator`, `anggota`, `mahasiswa`, `super_admin`), sementara aktor non-`super_admin` tetap terkunci aturan subset (tidak pernah bisa eskalasi ke `super_admin`).
2. **Celah Redaksi `Base.__repr__()` ([app/models/base.py:47-55](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/base.py#L47-L55)) & `SensitiveDataFilter` ([app/core/logging.py:17-30](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/logging.py#L17-L30)):**
   - `Base.__repr__()` baru menyaring sufiks `("password", "kata_sandi", "token_hash")`. Kolom baru `kode_akses_hash`, `ip_pengirim_hash`, serta `email_pelapor`/`whatsapp_pelapor` belum tersaring bila `repr(aspirasi)` tercatat di exception/log. Wajib diperluas pada Tahap 4.
3. **Asersi Ketat pada Test Suite Eksisting (Harus Diperbarui Terukur di Tahap 4):**
   - [test_database_schema.py:14-40,92](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_database_schema.py#L14-L92): mengunci `EXPECTED_TABLES` tepat `20` tabel dan `PeranPengguna == {"mahasiswa", "anggota", "koordinator"}`, serta mengecek keberadaan kolom `kampus`, `prodi`, `is_rahasia` pada `aspirasi`.
   - [test_foundation_stabilization.py:69](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py#L69): mengunci `len(tables) == 20`.
   - [test_initial_seeding.py:138-139](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_initial_seeding.py#L138-L139): mengunci `user.manage` memiliki `0` grant default pada `role_permissions`.
   - **Strategi Kompatibilitas:** Menerapkan pola **Expand-and-Contract** (tidak menghapus kolom lama `kampus`, `fakultas`, `prodi`, `unit_tujuan`, `is_rahasia` pada gelombang migrasi awal) agar `0` breaking change pada model, query, maupun 13 endpoint OpenAPI aktif.

---

## User Review Required

> [!IMPORTANT]
> **Seluruh item `PROPOSED` dan `OPEN` tetap dipertahankan pada status aslinya** dan **tidak** dinaikkan menjadi `DECIDED` tanpa persetujuan eksplisit Anda. Sebelum saya menyusun 3 berkas rancangan di `docs/`, silakan tinjau poin arsitektural kunci berikut yang akan saya tuangkan sebagai proposal teknis Tahap 3:

1. **Profil Mahasiswa (`profil_mahasiswa` 1:1 Terpisah — `PROPOSED`):**
   - Direkomendasikan membuat tabel 1:1 baru **`profil_mahasiswa`** (`pengguna_id` PK+FK → `pengguna.id`, dengan kolom opsional/nullable `fakultas_id`, `program_studi_id`, `nomor_whatsapp`, `TimestampMixin`, `SoftDeleteMixin`) mengikuti pola `profil_pengurus` yang sudah ada.
   - Alasan: memisahkan tanggung jawab data mahasiswa vs pengurus DPM, menjaga `pengguna` bebas kolom NULL untuk staff/admin, mendukung auto-fill Model 3 tanpa memaksa seluruh field wajib terisi di awal, dan `0` perubahan skema pada `pengguna` / `profil_pengurus`.
2. **Anonimitas Tanpa Kolom Redundan (`mode_identitas` + `pelapor_id` — `PROPOSED`):**
   - `aspirasi` sudah memiliki `mode_identitas ENUM('anonim', 'teridentifikasi')` dan `pelapor_id NULLABLE`. Tidak perlu menambah kolom DB baru `is_anonymous` agar tidak terjadi kontradiksi dua sumber kebenaran; cukup menyediakan `@property is_anonymous` di model ORM dan field boolean `is_anonymous` di skema API.
   - Kombinasi `(mode_identitas, pelapor_id)` membedakan seluruh 3 model secara bersih (termasuk *Anonim Tanpa Login* vs *Anonim Dengan Login*).
   - `server_default` DB `'anonim'` dipertahankan sebagai *privacy-by-default* di lapisan database, sementara service/form menetapkan nilai eksplisit dari input klien (default form: non-anonim).
3. **Penyimpanan Kode Akses Rahasia pada `aspirasi` vs Tabel Terpisah (`PROPOSED`):**
   - Direkomendasikan menyimpan **`kode_akses_hash`** (`VARCHAR(255) NULL` atau `CHAR(64)` untuk `HMAC-SHA256(ACCESS_CODE_HASH_SECRET, code)`) dan **`kode_akses_expires_at`** (`DATETIME(timezone=True) NULL`) langsung pada tabel **`aspirasi`** (kardinalitas 1:0..1, 1 query lookup per tiket tanpa JOIN, pembaruan atomik `selesai_pada + 30 hari` saat penutupan kasus). Trade-off vs tabel terpisah `kode_akses_aspirasi` (jika `O-03` butuh riwayat regenerasi multi-token) akan diuraikan lengkap.
4. **Master Data & Perangkap `UNIQUE` + `NULL` di MySQL 8 (`PROPOSED`):**
   - Tabel baru wajib Tahap 3: **`fakultas`**, **`program_studi`** (`fakultas_id NOT NULL -> fakultas.id`), **`lokasi_kejadian`** (`nama_gedung`, `lantai`, `keterangan`). Master `kampus` tidak dibuat; data operasional dibiarkan kosong.
   - Tabel **`unit_tujuan`** tetap berstatus **`PROPOSED`** dan ditempatkan pada **Migrasi Opsional/Tergerbang (`M-05`)** hingga struktur & kebijakan routing disepakati (`O-02`).
   - Penanganan *edge case* MySQL 8: (a) `UNIQUE` pada kolom nullable (`lantai` pada `lokasi_kejadian`) mengizinkan banyak baris `NULL` — akan dibahas solusi `lantai VARCHAR(50) NOT NULL DEFAULT ''` vs validasi aplikasi; (b) `UNIQUE(nama)` + `SoftDeleteMixin` memblokir nama duplikat dengan baris soft-deleted sehingga penonaktifan operasional direkomendasikan memakai `is_active = false`.
5. **Katalog Permission `super_admin` (`PROPOSED`):**
   - Penambahan role `super_admin` pada `PeranPengguna`, `roles`, dan `role_permissions` dengan matriks permission eksplisit: **`user.manage`** + izin master data granular (`master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage`, dan opsional `master.unit_tujuan.manage` bila `unit_tujuan` disetujui) — **tanpa** izin operasional kasus/advokasi Komisi I (*least privilege* & *separation of duties*).
6. **Rencana 5 Migrasi Alembic Bertahap (Bukan 1 Migrasi Monolitik):**
   - **`M-01`** `add_master_data_tables` (`fakultas`, `program_studi`, `lokasi_kejadian`)
   - **`M-02`** `add_super_admin_role_and_master_permissions` (alter `pengguna.peran` ENUM + idempotent insert `roles`, `permissions`, `role_permissions` dengan guard rollback aman jika masih ada user `super_admin`)
   - **`M-03`** `add_profil_mahasiswa_table` (depends on `M-01`)
   - **`M-04`** `evolve_aspirasi_and_ml_for_phase_2_2_0` (alter `aspirasi.kategori_id NULLABLE`, tambah kolom lokasi/tanggal/fakultas/prodi/kode akses/`is_publik`/`alasan_pembatasan_publik`/`ip_pengirim_hash`, `CHECK` eksklusivitas lokasi, indeks strategis, serta usulan kolom observability retry pada `prediksi_ml` tanpa menyentuh `riwayat_validasi_klasifikasi` dan tanpa kolom confidence)
   - **`M-05` *(Gated / `PROPOSED`)*:** `add_unit_tujuan_master_and_fks` (hanya dijalankan jika `unit_tujuan` & `O-02` disetujui).

---

## Open Questions

> [!WARNING]
> Tidak ada blocker untuk mengeksekusi penulisan **3 dokumen rancangan Tahap 3** (karena seluruh item `PROPOSED`/`OPEN` memang dirancang untuk dianalisis di dalam dokumen tersebut dan diputuskan pada Approval Gate akhir Tahap 3). Namun, bila Anda sudah memiliki preferensi atas salah satu pertanyaan berikut, silakan sampaikan sekarang agar langsung tercermin sebagai opsi utama:
> 1. **Granularitas permission master data `super_admin`:** Apakah Anda lebih memilih **granular per domain** (`master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage`, `master.unit_tujuan.manage`) atau **tunggal ringkas** (`master_data.manage`)? *(Rekomendasi default: granular per domain agar konsisten dengan gaya `aspiration.*` di `PermissionCode`.)*
> 2. **Algoritma hash `kode_akses_hash`:** Apakah Anda lebih memilih **`HMAC-SHA256` (`CHAR(64)`) dengan pepper terpisah `ACCESS_CODE_HASH_SECRET`** (serupa `refresh_token_hash`, tahan CPU DoS untuk token acak ≥128-bit) atau **`Argon2id` (`VARCHAR(255)`)**? *(Rekomendasi default: `HMAC-SHA256` dengan pepper terpisah; kolom dirancang `VARCHAR(255)` atau `CHAR(64)` sesuai pilihan.)*

---

## Proposed Changes

Setelah rencana ini Anda setujui, saya akan membuat tepat **3 berkas dokumentasi perencanaan baru** di direktori `docs/` (tanpa mengubah 4 berkas Tahap 2 maupun berkas kode/migrasi/test/frontend mana pun):

---

### 1. Data Model Design Document

#### [NEW] [data-model-design-phase-2.2.0.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/data-model-design-phase-2.2.0.md)
Struktur dokumen yang akan disusun:
1. **Tujuan, Konvensi Label (`[Implemented]` vs `[Target — Tahap 3/4]`, `DECIDED` / `PROPOSED` / `OPEN`) & Basis Audit.**
2. **Audit Data Model Aktual (`20` Tabel ORM & `5` Revisi Alembic):**
   - Koreksi perbedaan nama tabel (`pengguna`, `lampiran`, `riwayat_status`), tabel inventarisasi lengkap 20 tabel (PK, FK, UQ, IDX, CHECK, Enum, Timestamps, SoftDelete, status aktif/unused), serta rincian kolom untuk 9 tabel prioritas (§5A) + tabel RBAC & Auth.
3. **Rancangan Master Data (`fakultas`, `program_studi`, `lokasi_kejadian`, `kategori`, serta `unit_tujuan` `PROPOSED`):**
   - Tabel spesifikasi lengkap (atribut, tipe MySQL, PK/FK/UQ/IDX, `is_active`, `SoftDeleteMixin`, pengelola RBAC `super_admin`, catatan *zero operational seeding*, penghapusan `kampus`, dan mitigasi `UNIQUE` + `NULL` MySQL 8).
4. **Rancangan Perubahan Tabel `aspirasi` & Strategi Privasi/Anonimitas:**
   - Rincian seluruh kolom baru & perubahan `kategori_id NULLABLE`, strategi *Expand-and-Contract* kolom lama (`kampus`, `fakultas`, `prodi`, `unit_tujuan`), pemetaan 3 model pengiriman melalui `(mode_identitas, pelapor_id)`, jaminan anti-kebocoran PII pada query daftar/detail/dashboard/ekspor, pola penyimpanan & pembatasan akses kontak sukarela anonim, evaluasi objektif `is_rahasia` (`PROPOSED`) vs `is_publik` (`DECIDED`), serta rancangan `CHECK` & indeks baru.
5. **Rancangan Profil Mahasiswa & Auto-Fill (`profil_mahasiswa`):**
   - Perbandingan 3 alternatif (`profil_mahasiswa` terpisah 1:1 vs kolom di `pengguna` vs menggabung ke `profil_pengurus`), spesifikasi lengkap `profil_mahasiswa`, serta alur auto-fill Model 3 & anonim-dengan-login.
6. **Rancangan Role & Permission `super_admin`:**
   - Audit RBAC aktual (`3` role, `12` permission, `15` mapping, `user.manage` = 0 grant), usulan role `super_admin`, matriks permission eksplisit (pemisahan tugas dari `koordinator`/`anggota`), dan analisis temuan `_ensure_no_role_escalation()`.
7. **Analisis Model Machine Learning (`prediksi_ml` & `riwayat_validasi_klasifikasi`):**
   - Verifikasi kesesuaian struktur aktual (Linear SVM + TF-IDF, 3 output diskret, 0 kolom confidence, pemisahan immutable prediksi vs riwayat validasi HITL) serta usulan kolom observability retry (`percobaan_inferensi`, `terakhir_dicoba_pada`, `pesan_error_ringkas` `PROPOSED`) dan tautan opsional `unit_tujuan_id` (`PROPOSED`).
8. **Rancangan Penyimpanan Tiket & Kode Akses Rahasia:**
   - Perbandingan trade-off penyimpanan di `aspirasi` vs tabel terpisah `kode_akses_aspirasi`, strategi hash (`HMAC-SHA256` pepper vs `Argon2id`), siklus `selesai_pada + 30 hari`, serta batasan logging & `Base.__repr__()`.
9. **Diagram ERD Target (Mermaid `erDiagram`):**
   - 2 diagram ERD bersih dan seimbang: (a) Domain Auth, RBAC, Pengguna, Profil Pengurus & Profil Mahasiswa + Master Data; (b) Domain Aspirasi, Lokasi/Master, Kode Akses, Lampiran, ML HITL, Workflow & Survei.

---

### 2. Staged Alembic Migration Plan Document

#### [NEW] [migration-plan-phase-2.2.0.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/migration-plan-phase-2.2.0.md)
Struktur dokumen yang akan disusun:
1. **Prinsip Migrasi Aman & Kondisi Basis Database (`47c83f604605` head, database non-kosong dengan tabel aktif).**
2. **Diagram Ketergantungan Urutan Migrasi (Mermaid `flowchart LR`):** `47c83f604605` → `M-01` → `M-02` → `M-03` → `M-04` → `M-05 (Gated/PROPOSED)`.
3. **Spesifikasi Rinci Setiap Migrasi (`M-01` s.d. `M-05`):**
   - Tujuan, tabel/kolom ditambah/diubah, urutan dependency, dampak FK (`ON UPDATE CASCADE`, `ON DELETE RESTRICT/SET NULL/CASCADE`), dampak data lama (`pengguna`, `roles`, `permissions`, `kategori`, `aspirasi`), strategi nullable/default, risiko kegagalan MySQL (mis. ENUM downgrade, FK index lock, `alembic check` type mismatch), strategi rollback aman (termasuk pre-check `super_admin` sebelum shrink ENUM), dan perintah validasi pasca-migrasi (di DB testing terisolasi lebih dulu).
4. **Strategi Migrasi Data & Non-Seeding Operasional:**
   - Idempotensi data RBAC (`M-02`), nol seeding operasional untuk `fakultas`/`program_studi`/`lokasi_kejadian`, strategi fixture UMS khusus `test/`, serta pemeliharaan `app/models/registry.py` & `app/models/__init__.py`.
5. **Checklist Validasi Pasca-Migrasi (untuk Tahap 4):**
   - `alembic upgrade head`, `alembic downgrade` uji balik pada DB test, `alembic check`, pemeriksaan `INFORMATION_SCHEMA` (`InnoDB`, `utf8mb4_unicode_ci`, FK, UQ, IDX, CHECK), dan eksekusi penuh pytest terisolasi.

---

### 3. Impact & Compatibility Analysis Document

#### [NEW] [phase-2-2-0-stage3-impact-analysis.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/phase-2-2-0-stage3-impact-analysis.md)
Struktur dokumen yang akan disusun:
1. **Matriks Dampak Komprehensif 11 Area:** `Auth`, `Users`, `RBAC`, `Aspirations`, `Classification`, `Workflow`, `Advocacy`, `Dashboard`, `API Aktif (13 operasi)`, `API Target`, dan `Frontend Prototype` — masing-masing memisahkan secara tegas: Implementasi Aktual, Perubahan Dibutuhkan, Dampak ke Modul Berjalan, dan Ketergantungan.
2. **Jaminan Kompatibilitas 13 Operasi OpenAPI Aktif & 66 Test Baseline:**
   - Analisis berkas per berkas dampak ke `test_database_schema.py`, `test_foundation_stabilization.py`, `test_initial_seeding.py`, `test_user_management.py`, `test_rbac_authorization.py`, `test_meta_categories.py`, serta `UserManagementService._ensure_no_role_escalation()` dan `Base.__repr__()`.
3. **Peta Ketergantungan Implementasi Tahap 4 & Risiko Integrasi:**
   - Urutan eksekusi Tahap 4 (Model/Migrasi → RBAC/Users → Master Data CRUD → Public Submit/Track/My Aspirations → ML Pipeline & Retry → Frontend Migration), ditambah mitigasi risiko privasi email UMS pada mode anonim, *race condition* tiket, dan Redis production.
4. **Analisis Mendalam 8 Item `PROPOSED` & `OPEN` (`P-01` s.d. `P-05`, `O-01` s.d. `O-03`):**
   - Setiap item memuat persis 6 sub-poin wajib (§9): (1) Kondisi saat ini, (2) Masalah yang perlu diselesaikan, (3) Alternatif solusi, (4) Rekomendasi, (5) Dampak jika ditunda, dan (6) Apakah keputusan diperlukan sebelum implementasi Tahap 4 — dengan seluruh status tetap `PROPOSED`/`OPEN` tanpa promosi sepihak.

---

## Verification Plan

Setelah 3 dokumen hasil Tahap 3 selesai ditulis (pasca persetujuan rencana ini), seluruh pemeriksaan *read-only* berikut akan dijalankan melalui skrip Python tanpa memutasi kode, migrasi, maupun database:

### Automated Read-Only Checks
1. **Validasi Tautan Relatif & Anchor Markdown:** Seluruh tautan lokal & anchor pada ketiga dokumen baru (`0` broken links, `0` tautan `file:///` di dalam dokumen repo).
2. **Validasi Sintaks Diagram Mermaid:** Seluruh blok Mermaid (`erDiagram`, `flowchart`) menggunakan tipe yang didukung, `0` tag HTML, kutip ganda & blok entitas/subgraph seimbang 100%, serta konsisten terhadap uraian tabel/relasi.
3. **Audit Klaim Aktual & Klasifikasi Keputusan:**
   - Cross-check nama tabel & kolom aktual terhadap `Base.metadata` (`20` tabel, `pengguna`, `lampiran`, `riwayat_status`, `0` kolom confidence di `prediksi_ml`).
   - Pastikan `0` item `PROPOSED`/`OPEN` (`P-01`–`P-05`, `O-01`–`O-03`, `is_rahasia`, `ASP-UMS-YYYY-NNNN`, `unit_tujuan`) berubah status menjadi `DECIDED` secara sepihak.
   - Pastikan `0` kebocoran rahasia `.env`.
4. **Verifikasi Non-Mutasi (`git status --short`):**
   - Backend: hanya 4 berkas Tahap 2 yang sudah ada sebelumnya (utuh tanpa perubahan) + tepat **3 berkas baru** Tahap 3 di `docs/`. `0` perubahan pada `app/`, `alembic/`, `test/`, `.env`.
   - Frontend: tetap tepat `163` item lokal tanpa satu pun perubahan.

### Manual Review & Approval Gate
- Memperbarui [walkthrough.md](file:///C:/Users/MSI/.gemini/antigravity-cli/brain/694f6f10-8fdd-437a-9ef0-a89155df4107/walkthrough.md) dan menyajikan **Laporan Akhir Tahap 3 (Bagian A–H)** lengkap dengan daftar keputusan yang membutuhkan konfirmasi Anda, lalu **berhenti menunggu persetujuan eksplisit** sebelum Tahap 4.
