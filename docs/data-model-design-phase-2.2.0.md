# Data Model Design — Phase 2.2.0
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

| Atribut Dokumen | Keterangan |
| :--- | :--- |
| **Versi** | `1.0` (Phase 2.2.0 — Tahap 3: Persiapan Perubahan Data Model & Proposal Skema) |
| **Tanggal** | 2026-12-02 |
| **Status Dokumen** | Proposal Teknis Tahap 3 — Menunggu Persetujuan Eksplisit Sebelum Migrasi & Implementasi Tahap 4 |
| **Dokumen Acuan** | [Business Rules](./business-rules.md) · [PRD](./PRD.md) · [Architecture](./architecture.md) · [API Contract](./api-contract.md) |
| **Dokumen Pendamping Tahap 3** | [Migration Plan](./migration-plan-phase-2.2.0.md) · [Impact Analysis](./phase-2-2-0-stage3-impact-analysis.md) |
| **Basis Audit Aktual** | Commit `1568567` (`20` tabel ORM pada `Base.metadata`, `5` revisi Alembic linear `47c83f604605`, `11` path / `13` operasi OpenAPI aktif, `66/66` test baseline lulus) |

---

> [!NOTE]
> **Pembaruan Status Implementasi Aktual (Pasca-Migrasi `1a2b3c4d5e09` & Phase 8.6.1–8.6.3):**
> Dokumen ini mempertahankan rancangan historis Tahap 2/3 sebagai arsip desain. Pada implementasi aktual terkini, keputusan `O-01` (9 kategori kanonis, revisi `1a2b3c4d5e07`), `O-02` (tabel master `unit_tujuan` + 13 unit kanonis + FK `unit_tujuan_id`, revisi `1a2b3c4d5e09`), kolom `prob_kategori`/`prob_urgensi`/`prob_unit_tujuan` pada `prediksi_ml` (`1a2b3c4d5e07`), serta hubungan 1:N `prediksi_ml` (`1a2b3c4d5e06`) sudah terimplementasi aktif. Artefak model ML dan `manifest.json` berada pada `app/modules/classification/artifacts/` (bukan direktori `ml/` kosong).

## 1. Tujuan, Konvensi Status & Catatan Audit

Dokumen ini merumuskan rancangan evolusi data model backend (SQLAlchemy 2.x async + MySQL 8 InnoDB `utf8mb4_unicode_ci`) agar seluruh aturan bisnis **Phase 2.2.0** pada [business-rules.md](./business-rules.md) dapat diimplementasikan secara aman tanpa merusak fondasi yang sudah aktif.

### 1.1 Konvensi Label Dokumen
- **Status Implementasi:**
  - **`[Implemented]`:** Sudah ada di source code model SQLAlchemy (`app/modules/*/models.py`) dan migrasi Alembic hingga revisi `47c83f604605`.
  - **`[Target — Tahap 3/4]`:** Rancangan tabel, kolom, relasi, constraint, atau indeks yang **belum** ada di ORM maupun database saat ini dan baru akan diimplementasikan setelah persetujuan Tahap 3.
- **Klasifikasi Keputusan Bisnis & Teknis:**
  - **`DECIDED`:** Keputusan bisnis yang sudah dikunci pemilik proyek pada Tahap 2 (`D-01` s.d. `D-11`).
  - **`PROPOSED`:** Rekomendasi teknis/skema Tahap 3 (`P-01` s.d. `P-05` beserta opsi turunannya) yang **tetap** berstatus usulan sampai disetujui eksplisit oleh pemilik proyek.
  - **`OPEN`:** Item terbuka (`O-01` s.d. `O-03`) yang sengaja belum dibekukan dan tidak boleh diasumsikan sepihak.

> [!NOTE]
> **Catatan Transparansi Audit Koneksi MySQL Live (`2026-12-02`):**
> Saat sesi audit Tahap 3 dijalankan, layanan MySQL lokal (`localhost:3306`) sedang tidak aktif (`ConnectionRefusedError [WinError 1225]`). Seluruh fakta kondisi aktual pada dokumen ini diverifikasi 100% secara deterministik dari 7 berkas ORM `app/modules/*/models.py` (`Base.metadata`), seluruh 5 skrip migrasi Alembic (`25c9063f2f1b` s.d. `47c83f604605`), [app/models/base.py](../app/models/base.py), [app/models/seed.py](../app/models/seed.py), serta dicocokkan terhadap bukti inspeksi live `db_pengaduan_aspirasi` pada Tahap 1 (`21` tabel = `20` ORM + `alembic_version = 47c83f604605`, `aspirasi = 0`, `kategori = 6`, `pengguna = 3`, `profil_pengurus = 2`, `roles = 3`, `permissions = 12`, `role_permissions = 15`).

---

## 2. Audit Data Model Aktual `[Implemented]`

### 2.1 Temuan Perbedaan Nama Tabel Aktual vs Istilah Umum
Pemeriksaan langsung terhadap `__tablename__` di seluruh `app/modules/*/models.py` dan skrip migrasi [25c9063f2f1b_initial_schema.py](../alembic/versions/25c9063f2f1b_initial_schema.py) mengonfirmasi tiga perbedaan penamaan penting:

| Istilah Umum / Referensi Prompt | Nama Tabel Aktual di DB & ORM | Modul Sumber | Catatan |
| :--- | :--- | :--- | :--- |
| `users` | **`pengguna`** | [app/modules/users/models.py](../app/modules/users/models.py#L48-L134) | Tabel akun seluruh peran (`mahasiswa`, `anggota`, `koordinator`). |
| `lampiran_aspirasi` | **`lampiran`** | [app/modules/aspirations/models.py](../app/modules/aspirations/models.py#L299-L330) | Metadata file bukti pelapor & bukti penyelesaian (di luar webroot). |
| `riwayat_status_aspirasi` | **`riwayat_status`** | [app/modules/workflow/models.py](../app/modules/workflow/models.py#L22-L60) | Linimasa status publik (`tampil_publik=True`) & catatan internal. |

Seluruh spesifikasi target, FK, dan rencana migrasi pada Tahap 3 mengacu mutlak pada **nama tabel aktual** di atas (`pengguna`, `lampiran`, `riwayat_status`), tanpa mengganti nama tabel yang sudah stabil.

### 2.2 Inventarisasi Lengkap 20 Tabel ORM Aktual (`Base.metadata`)
Seluruh 20 tabel menggunakan engine `InnoDB`, charset `utf8mb4`, collation `utf8mb4_unicode_ci`, dan session timezone UTC `+00:00` ([app/models/base.py](../app/models/base.py#L9-L35)):

| No | Tabel Aktual | Modul ORM | PK | Kolom | FK | Unique | Index | CHECK | Timestamps | Soft Delete | Pemakaian API |
| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | `pengguna` | `users` | `id` | 10 | 0 | 2 | 1 | 0 | Ya | Ya | Aktif (`auth`, `users`) |
| 2 | `profil_pengurus` | `users` | `pengguna_id` | 11 | 1 | 0 | 0 | 0 | Ya | Ya | Aktif (`auth`, `users`) |
| 3 | `sesi_pengguna` | `auth` | `id` | 14 | 1 | 2 | 2 | 0 | Ya | Tidak | Aktif (`auth`) |
| 4 | `riwayat_refresh_token` | `auth` | `id` | 8 | 1 | 1 | 1 | 0 | Ya | Tidak | Aktif (`auth`) |
| 5 | `roles` | `rbac` | `id` | 7 | 0 | 1 | 0 | 0 | Ya | Tidak | Aktif (`rbac`) |
| 6 | `permissions` | `rbac` | `id` | 8 | 0 | 1 | 1 | 0 | Ya | Tidak | Aktif (`rbac`) |
| 7 | `role_permissions` | `rbac` | `id` | 5 | 2 | 1 | 2 | 0 | Ya | Tidak | Aktif (`rbac`) |
| 8 | `kategori` | `aspirations` | `id` | 8 | 0 | 1 | 0 | 0 | Ya | Ya | Aktif (`GET /meta/categories`) |
| 9 | `aspirasi` | `aspirations` | `id` | 38 | 5 | 2 | 5 | 0 | Ya | Ya | Skema siap (0 baris) |
| 10 | `lampiran` | `aspirations` | `id` | 11 | 1 | 0 | 1 | 0 | Ya | Ya | Skema siap (0 baris) |
| 11 | `survei_kepuasan` | `aspirations` | `id` | 7 | 1 | 1 | 0 | 1 | Ya | Ya | Skema siap (0 baris) |
| 12 | `prediksi_ml` | `classification` | `id` | 11 | 2 | 1 | 1 | 0 | Ya | Ya | Skema siap (0 baris) |
| 13 | `riwayat_validasi_klasifikasi` | `classification` | `id` | 15 | 4 | 0 | 1 | 0 | Ya | Ya | Skema siap (0 baris) |
| 14 | `riwayat_status` | `workflow` | `id` | 11 | 2 | 0 | 1 | 0 | Ya | Ya | Skema siap (0 baris) |
| 15 | `riwayat_penugasan` | `workflow` | `id` | 10 | 4 | 0 | 1 | 0 | Ya | Ya | Skema siap (0 baris) |
| 16 | `audiensi` | `advocacy` | `id` | 13 | 1 | 0 | 2 | 0 | Ya | Ya | Skema siap (0 baris) |
| 17 | `audiensi_aspirasi` | `advocacy` | `(audiensi_id, aspirasi_id)` | 3 | 2 | 0 | 0 | 0 | `created_at` | Tidak | Skema siap (0 baris) |
| 18 | `rekomendasi_isu` | `advocacy` | `id` | 13 | 2 | 1 | 0 | 0 | Ya | Ya | Skema siap (0 baris) |
| 19 | `riwayat_ekspor` | `advocacy` *(dipakai `reports`)* | `id` | 17 | 1 | 0 | 3 | 0 | `created_at` | Tidak | Aktif (`Storage Key` & `expires_at` via `1a2b3c4d5e08`) |
| 20 | `agenda_parlemen` | `advocacy` | `id` | 11 | 0 | 0 | 1 | 0 | Ya | Ya | Skema siap (0 baris) |

### 2.3 Rincian Audit 9 Tabel Prioritas & Relasi RBAC `[Implemented]`

1. **`pengguna`** ([users/models.py:48-134](../app/modules/users/models.py#L48-L134)):
   - Kolom: `id INT UNSIGNED PK AI`, `nama VARCHAR(150) NOT NULL`, `email VARCHAR(150) NOT NULL`, `kata_sandi VARCHAR(255) NOT NULL` (Argon2id), `peran ENUM('mahasiswa','anggota','koordinator') NOT NULL DEFAULT 'mahasiswa'`, `nomor_induk VARCHAR(30) NULL`, `status_aktif BOOLEAN NOT NULL DEFAULT 1`, `created_at`, `updated_at`, `deleted_at`.
   - Constraint & Index: `uq_pengguna_email (email)`, `uq_pengguna_nomor_induk (nomor_induk)` (ditambah revisi `6532c4c898fc`), `idx_pengguna_peran (peran)`.
   - Relasi RBAC: `Pengguna.rbac_role` mengikat `foreign(Pengguna.peran) == remote(Role.kode)` secara **logis view-only** (tanpa FK fisik SQL), sehingga perubahan ENUM `peran` wajib selalu sinkron dengan tabel `roles`.
   - **Kesenjangan:** Belum mendukung peran `super_admin` (`GAP-11`) dan belum menyimpan fakultas/prodi/WhatsApp mahasiswa untuk auto-fill (`GAP-12`).
2. **`profil_pengurus`** ([users/models.py:136-173](../app/modules/users/models.py#L136-L173)):
   - Kolom: `pengguna_id INT UNSIGNED PK FK -> pengguna.id (CASCADE/CASCADE)`, `komisi VARCHAR(100) NOT NULL DEFAULT 'Komisi I (Advokasi & Pengawasan)'`, `jabatan VARCHAR(150) NOT NULL`, `fakultas VARCHAR(100) NULL`, `prodi VARCHAR(100) NULL`, `spesialisasi_json JSON NULL`, `ketersediaan ENUM('tersedia','padat','cuti_sidang') NOT NULL DEFAULT 'tersedia'`, `kapasitas_maksimal TINYINT UNSIGNED NOT NULL DEFAULT 8`, `created_at`, `updated_at`, `deleted_at`.
   - **Catatan:** Khusus staf internal DPM (`koordinator` dan `anggota`, ditegakkan oleh `_STAFF_ROLES` di [users/service.py:44,197](../app/modules/users/service.py#L44)). Mahasiswa dan `super_admin` tidak boleh dicampur ke tabel ini.
3. **`kategori`** ([aspirations/models.py:78-110](../app/modules/aspirations/models.py#L78-L110)):
   - Kolom: `id INT UNSIGNED PK AI`, `nama VARCHAR(100) NOT NULL`, `deskripsi TEXT NULL`, `target_sla_hari TINYINT UNSIGNED NOT NULL DEFAULT 7`, `is_active BOOLEAN NOT NULL DEFAULT 1`, `created_at`, `updated_at`, `deleted_at`.
   - Constraint: `uq_kategori_nama (nama)`.
   - Sudah dikonsumsi endpoint aktif `GET /api/v1/meta/categories` (filter `is_active=True AND deleted_at IS NULL`, urut `id ASC`).
4. **`aspirasi`** ([aspirations/models.py:113-296](../app/modules/aspirations/models.py#L113-L296)):
   - Identifikasi: `id INT UNSIGNED PK AI`, `kode_pelacakan VARCHAR(30) NOT NULL (uq_aspirasi_tiket)`, `nomor_kasus VARCHAR(30) NULL (uq_aspirasi_nomor_kasus)`.
   - Konten: `judul VARCHAR(255) NOT NULL`, `isi TEXT NOT NULL`.
   - Privasi & pelapor saat ini: `mode_identitas ENUM('anonim','teridentifikasi') NOT NULL DEFAULT 'anonim'`, `is_rahasia BOOLEAN NOT NULL DEFAULT 0`, `nama_pelapor VARCHAR(150) NULL`, `nim_pelapor VARCHAR(30) NULL`, `email_pelapor VARCHAR(150) NULL`, `whatsapp_pelapor VARCHAR(30) NULL`, `kampus VARCHAR(100) NULL`, `fakultas VARCHAR(100) NULL`, `prodi VARCHAR(100) NULL`.
   - Klasifikasi & routing: `kategori_id INT UNSIGNED NOT NULL (fk_aspirasi_kategori -> kategori.id RESTRICT/CASCADE)`, `unit_tujuan VARCHAR(150) NULL`, `komisi_pengawal VARCHAR(100) NULL`.
   - Tautan pengguna (4 FK ke `pengguna.id`, semua `NULLABLE`, `SET NULL/CASCADE`): `pelapor_id`, `penanggung_jawab_id`, `diverifikasi_oleh_id`, `dipromosikan_oleh_id`.
   - Lifecycle (2-Enum Opsi A): `status_verifikasi ENUM('menunggu_verifikasi','butuh_info','diterima','ditolak','diteruskan_kasus') NOT NULL DEFAULT 'menunggu_verifikasi'`, `status ENUM('Diterima','Ditinjau','Ditindaklanjuti','Menunggu Tanggapan','Selesai','Ditolak') NOT NULL DEFAULT 'Diterima'`, `urgensi ENUM('Rendah','Sedang','Tinggi','Kritis') NOT NULL DEFAULT 'Sedang'`.
   - Operasional & audit: `catatan_verifikasi`, `alasan_penolakan`, `diverifikasi_pada`, `dipromosikan_pada`, `direspons_pertama_pada`, `tenggat_sla`, `selesai_pada`, `dieskalasi BOOLEAN DEFAULT 0`, `tujuan_eskalasi`, `catatan_terakhir`, `hasil_akhir`, `created_at`, `updated_at`, `deleted_at`.
   - Index eksisting (5): `idx_aspirasi_status`, `idx_aspirasi_tenggat`, `idx_aspirasi_created_status`, `idx_aspirasi_pj_status`, `idx_aspirasi_verif_created`.
   - **Kesenjangan kritis:** `kategori_id` masih `NOT NULL`; belum ada `lokasi_id`, `lokasi_lainnya`, `tanggal_kejadian`, `fakultas_id`, `program_studi_id`, `kode_akses_hash`, `kode_akses_expires_at`, `is_publik`, `alasan_pembatasan_publik`, `ip_pengirim_hash`.
5. **`lampiran`** ([aspirations/models.py:299-330](../app/modules/aspirations/models.py#L299-L330)):
   - Kolom: `id`, `aspirasi_id (FK CASCADE/CASCADE)`, `nama_file VARCHAR(255)`, `storage_key VARCHAR(500)`, `url_file VARCHAR(500) NULL`, `mime_type VARCHAR(100)`, `ukuran_kb INT UNSIGNED`, `tipe_lampiran ENUM('bukti_pelapor','bukti_penyelesaian') DEFAULT 'bukti_pelapor'`, timestamps, soft delete. Index: `idx_lampiran_aspirasi`.
   - **Evaluasi:** **Sudah memadai (`0` perubahan skema dibutuhkan pada Tahap 3)**. `url_file` tetap dibiarkan `NULL` agar berkas hanya dapat diunduh melalui endpoint privat terautentikasi.
6. **`riwayat_status`** ([workflow/models.py:22-60](../app/modules/workflow/models.py#L22-L60)):
   - Kolom: `id`, `aspirasi_id (FK CASCADE/CASCADE)`, `pengguna_id (FK SET NULL/CASCADE)`, `status ENUM(StatusAspirasi)`, `status_verifikasi VARCHAR(40) NULL`, `aksi_label VARCHAR(100) NULL`, `catatan_publik TEXT NOT NULL`, `tampil_publik BOOLEAN NOT NULL DEFAULT 1`, timestamps, soft delete. Index: `idx_riwayat_waktu (aspirasi_id, created_at)`.
   - **Evaluasi:** **Sudah memadai (`0` perubahan skema dibutuhkan pada Tahap 3)**. Kolom `tampil_publik` sudah mendukung langsung penyaringan *workflow tracking* pada publikasi aduan (`is_publik = true`) dan pelacakan terverifikasi.
7. **`prediksi_ml`** ([classification/models.py:52-93](../app/modules/classification/models.py#L52-L93)):
   - Kolom: `id`, `aspirasi_id (UQ, FK CASCADE/CASCADE)`, `prediksi_kategori_id (NULL, FK RESTRICT/CASCADE)`, `prediksi_urgensi (NULL, ENUM)`, `prediksi_unit_tujuan VARCHAR(150) NULL`, `status_inferensi ENUM('berhasil','gagal','mode_demo') DEFAULT 'berhasil'`, `status_validasi ENUM('pending','approved','corrected') DEFAULT 'pending'`, `model_version VARCHAR(50) NULL`, timestamps, soft delete. Index: `idx_prediksi_ml_validasi`.
   - **Terverifikasi:** **0 kolom confidence/probabilitas**. Sangat selaras dengan `D-09`. Hanya diusulkan kolom observability retry opsional (`PROPOSED`, lihat §7).
8. **`riwayat_validasi_klasifikasi`** ([classification/models.py:96-163](../app/modules/classification/models.py#L96-L163)):
   - Kolom: `id`, `aspirasi_id (FK CASCADE)`, `pengguna_id (NULL FK SET NULL)`, `keputusan ENUM('approved','corrected')`, `sumber_mode ENUM('model','demonstration') DEFAULT 'model'`, `awal_kategori_id (NULL FK RESTRICT)`, `awal_urgensi (NULL ENUM)`, `awal_unit_tujuan (NULL VARCHAR(150))`, `final_kategori_id (NOT NULL FK RESTRICT)`, `final_urgensi (NOT NULL ENUM)`, `final_unit_tujuan (NOT NULL VARCHAR(150))`, `catatan TEXT NULL`, timestamps, soft delete. Index: `idx_validasi_ml_aspirasi`.
   - **Evaluasi:** **Sudah memadai untuk alur HITL** (`awal_*` nullable memungkinkan validasi manual bahkan ketika inferensi ML sebelumnya gagal). Hanya dipertimbangkan FK opsional `awal_unit_tujuan_id`/`final_unit_tujuan_id` bila master `unit_tujuan` (`PROPOSED`) disetujui kelak.
9. **`survei_kepuasan`** ([aspirations/models.py:333-352](../app/modules/aspirations/models.py#L333-L352)):
   - Kolom: `id`, `aspirasi_id (UQ `uq_survei_aspirasi`, FK CASCADE/CASCADE)`, `skor_bintang TINYINT UNSIGNED NOT NULL`, `ulasan TEXT NULL`, timestamps, soft delete. Constraint: `CHECK (skor_bintang BETWEEN 1 AND 5)` (`chk_survei_bintang`).
   - **Evaluasi:** **Sudah memadai (`0` perubahan skema dibutuhkan pada Tahap 3)**. `uq_survei_aspirasi` sudah menjamin survei maksimal 1x per aspirasi, sementara verifikasi pelapor (`OPEN-04` RESOLVED) ditegakkan pada lapisan service via sesi akun atau verifikasi `kode_pelacakan` + `kode_akses`.
10. **RBAC Aktual (`roles`, `permissions`, `role_permissions`)** ([rbac/models.py](../app/modules/rbac/models.py), [rbac/policies.py](../app/modules/rbac/policies.py)):
    - `3` role (`koordinator`, `anggota`, `mahasiswa`), `12` permission (`aspiration.*`, `case.view_own`, `classification.validate`, `dashboard.view`, `advocacy.manage`, `report.export`, `user.manage`), dan `15` mapping (`koordinator`: 11, `anggota`: 3, `mahasiswa`: 1, **`user.manage`: 0 grant**).

---

## 3. Rancangan Master Data `[Target — Tahap 3/4]`

Sesuai pembaruan keputusan tata kelola master data pada [business-rules.md](./business-rules.md#5-tata-kelola-master-data-formulir--kedudukan-super_admin):
- Pengelolaan 4 master data formulir (`fakultas`, `program_studi`, `lokasi_kejadian`, `kategori`) menjadi tanggung jawab **Ketua Komisi I (`koordinator`)** berbasis permission RBAC granular (`master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage`), bukan pemeriksaan nama role semata. Anggota Komisi I (`anggota`), Mahasiswa (`mahasiswa`), dan `super_admin` tidak otomatis memiliki izin kelola master data formulir.
- Master **`kampus` tidak dibuat** karena telah diwakilkan oleh `lokasi_kejadian`.
- Data awal operasional untuk `fakultas`, `program_studi`, dan `lokasi_kejadian` **dibiarkan kosong** pada saat migrasi (tidak ada seeding data operasional UMS yang dikarang); data uji realistis hanya disisipkan sebagai fixture pada database testing terisolasi (`db_pengaduan_aspirasi_pytest`).
- Penonaktifan item master yang tidak lagi ditawarkan di formulir baru **wajib mengutamakan `is_active = false`**; `SoftDeleteMixin` (`deleted_at`) disediakan untuk pengarsipan administratif tanpa merusak integritas FK historis (`ON DELETE RESTRICT`).

> [!NOTE]
> **Perangkap Teknis MySQL 8 (`UNIQUE` + `SoftDelete` & `UNIQUE` + `NULL`):**
> 1. Pada MySQL 8, `UNIQUE(nama)` juga berlaku untuk baris dengan `deleted_at IS NOT NULL`. Bila Ketua Komisi I (`koordinator`) ingin menonaktifkan data tanpa memblokir nama untuk diaktifkan kembali, gunakan `is_active = false` atau sediakan aksi *restore/reactivate* pada endpoint admin (bukan `INSERT` duplikat).
> 2. Pada MySQL 8, kolom `NULL` dalam `UNIQUE(a, b)` dianggap saling berbeda (`NULL != NULL`), sehingga `(Gedung J, NULL)` dapat masuk berkali-kali. Karena itu pada `lokasi_kejadian`, kolom `lantai` dirancang sebagai `VARCHAR(50) NOT NULL DEFAULT ''` (string kosong merepresentasikan seluruh gedung / tanpa lantai spesifik) agar `uq_lokasi_gedung_lantai (nama_gedung, lantai)` benar-benar mencegah duplikasi di level database.

### 3.1 Tabel `fakultas` `[Implemented — Gelombang 4.1]` (`DECIDED`)
- **Tujuan:** Menyimpan daftar resmi fakultas asal pelapor mahasiswa (bukan lokasi kejadian). Opsional diisi saat pengiriman aspirasi dan dapat tersimpan pada `profil_mahasiswa`.
- **Pengelola RBAC:** Ketua Komisi I (`koordinator` via `master.fakultas.manage`).

| Kolom | Tipe MySQL | Nullable | Default | Keterangan & Constraint |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `INT UNSIGNED` | `NO` | `AUTO_INCREMENT` | `PRIMARY KEY` |
| `kode` | `VARCHAR(20)` | `YES` | `NULL` | Singkatan resmi fakultas (opsional, mis. `FKI`, `FH`); `UNIQUE uq_fakultas_kode` |
| `nama` | `VARCHAR(150)` | `NO` | — | Nama resmi fakultas; `UNIQUE uq_fakultas_nama` |
| `is_active` | `BOOLEAN` | `NO` | `1` | Pengendali tampil pada dropdown publik |
| `created_at` | `DATETIME` | `NO` | `CURRENT_TIMESTAMP` | `TimestampMixin` (UTC) |
| `updated_at` | `DATETIME` | `NO` | `CURRENT_TIMESTAMP` | `TimestampMixin` (UTC, `onupdate`) |
| `deleted_at` | `DATETIME` | `YES` | `NULL` | `SoftDeleteMixin` |

- **Relasi:** Induk `1:N` ke `program_studi.fakultas_id`, `aspirasi.fakultas_id`, dan `profil_mahasiswa.fakultas_id`.
- **Index:** `idx_fakultas_active (is_active, deleted_at)`.

### 3.2 Tabel `program_studi` `[Implemented — Gelombang 4.1]` (`DECIDED`)
- **Tujuan:** Menyimpan daftar dinamis program studi asal pelapor yang selalu terikat ke tepat satu `fakultas` (mendukung *cascading dropdown* `?fakultas_id=`).
- **Pengelola RBAC:** Ketua Komisi I (`koordinator` via `master.prodi.manage`).

| Kolom | Tipe MySQL | Nullable | Default | Keterangan & Constraint |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `INT UNSIGNED` | `NO` | `AUTO_INCREMENT` | `PRIMARY KEY` |
| `fakultas_id` | `INT UNSIGNED` | `NO` | — | `FK fk_prodi_fakultas -> fakultas.id (ON DELETE RESTRICT, ON UPDATE CASCADE)` |
| `kode` | `VARCHAR(20)` | `YES` | `NULL` | Kode prodi opsional; `UNIQUE uq_prodi_kode` |
| `nama` | `VARCHAR(150)` | `NO` | — | Nama resmi prodi |
| `jenjang` | `VARCHAR(20)` | `NO` | `''` | Jenjang opsional (mis. `S1`, `D3`, `Profesi`, `S2`; default `''` untuk menghindari celah `UNIQUE + NULL`) |
| `is_active` | `BOOLEAN` | `NO` | `1` | Pengendali tampil pada dropdown publik |
| `created_at` | `DATETIME` | `NO` | `CURRENT_TIMESTAMP` | `TimestampMixin` |
| `updated_at` | `DATETIME` | `NO` | `CURRENT_TIMESTAMP` | `TimestampMixin` |
| `deleted_at` | `DATETIME` | `YES` | `NULL` | `SoftDeleteMixin` |

- **Unique Constraint:** `uq_prodi_fakultas_nama_jenjang (fakultas_id, nama, jenjang)` — mengizinkan nama prodi sama pada jenjang berbeda (mis. `S1 Ilmu Hukum` vs `S2 Ilmu Hukum`) sambil mencegah duplikasi identik dalam fakultas yang sama.
- **Relasi:** Anak `N:1` dari `fakultas`; induk `1:N` ke `aspirasi.program_studi_id` dan `profil_mahasiswa.program_studi_id`.
- **Index:** `idx_prodi_fakultas_active (fakultas_id, is_active, deleted_at)`.

### 3.3 Tabel `lokasi_kejadian` `[Implemented — Gelombang 4.1]` (`DECIDED`)
- **Tujuan:** Menyimpan daftar lokasi terdaftar berupa nama gedung dan lantai sebagai opsi ke-1 dari 3 pilihan lokasi kejadian (menggantikan master `kampus` yang dihapus).
- **Pengelola RBAC:** Ketua Komisi I (`koordinator` via `master.lokasi.manage`).

| Kolom | Tipe MySQL | Nullable | Default | Keterangan & Constraint |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `INT UNSIGNED` | `NO` | `AUTO_INCREMENT` | `PRIMARY KEY` |
| `nama_gedung` | `VARCHAR(120)` | `NO` | — | Nama gedung/fasilitas resmi yang diinput Ketua Komisi I |
| `lantai` | `VARCHAR(50)` | `NO` | `''` | Lantai (mis. `Lantai 1`, `Lantai 2`, atau `''` bila berlaku untuk seluruh gedung/area) |
| `keterangan` | `VARCHAR(255)` | `YES` | `NULL` | Deskripsi/patokan singkat opsional (mis. area/zona) |
| `is_active` | `BOOLEAN` | `NO` | `1` | Pengendali tampil pada dropdown publik |
| `created_at` | `DATETIME` | `NO` | `CURRENT_TIMESTAMP` | `TimestampMixin` |
| `updated_at` | `DATETIME` | `NO` | `CURRENT_TIMESTAMP` | `TimestampMixin` |
| `deleted_at` | `DATETIME` | `YES` | `NULL` | `SoftDeleteMixin` |

- **Unique Constraint:** `uq_lokasi_gedung_lantai (nama_gedung, lantai)`.
- **Relasi:** Induk `1:N` ke `aspirasi.lokasi_id`.
- **Index:** `idx_lokasi_active (is_active, deleted_at, nama_gedung)`.

### 3.4 Tabel `kategori` `[Implemented — Dipertahankan Tanpa Recreate]` (`DECIDED` Struktur · `OPEN` Daftar Final `O-01`)
- **Tujuan:** Master kategori aspirasi & target SLA default. Digunakan oleh `GET /api/v1/meta/categories` (`[Implemented]`), `aspirasi.kategori_id`, `prediksi_ml.prediksi_kategori_id`, `riwayat_validasi_klasifikasi`, dan `rekomendasi_isu`.
- **Perubahan Skema:** **Tidak membuat ulang tabel** dan tidak merusak struktur kolom aktual. Hanya diusulkan penambahan opsional indeks `idx_kategori_active (is_active, deleted_at)` bila diperlukan di masa depan.
- **Pengelola RBAC:** Ketua Komisi I (`koordinator` via `master.kategori.manage`). Daftar isi final tetap **`OPEN`** (`O-01`) sampai model ML ditentukan & dilatih.

### 3.5 Tabel `unit_tujuan` `[Target — PROPOSED / Gated]` (`PROPOSED` Skema · `OPEN` Daftar Isi `O-02`)
- **Status:** Tetap **`PROPOSED`** (belum menjadi `DECIDED`) dan **ditahan pada Migrasi Tergerbang `M-05`** sampai struktur unit tujuan dan kebijakan routing ML/Komisi I disepakati pemilik proyek.
- **Tujuan:** Menormalisasi unit/biro tujuan UMS yang saat ini tersimpan sebagai string bebas `VARCHAR(150)` di `aspirasi.unit_tujuan`, `prediksi_ml.prediksi_unit_tujuan`, `riwayat_validasi_klasifikasi`, `audiensi`, dan `rekomendasi_isu`.
- **Pengelola RBAC:** *Belum ditetapkan (`OPEN` — diselaraskan bersama `M-05` bila `O-02` diputuskan).*

| Kolom *(PROPOSED)* | Tipe MySQL | Nullable | Default | Keterangan & Constraint |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `INT UNSIGNED` | `NO` | `AUTO_INCREMENT` | `PRIMARY KEY` |
| `kode` | `VARCHAR(30)` | `YES` | `NULL` | Kode singkat biro/unit; `UNIQUE uq_unit_tujuan_kode` |
| `nama` | `VARCHAR(150)` | `NO` | — | Nama resmi biro/unit tujuan; `UNIQUE uq_unit_tujuan_nama` |
| `deskripsi` | `TEXT` | `YES` | `NULL` | Cakupan kewenangan unit tujuan |
| `is_active` | `BOOLEAN` | `NO` | `1` | Pengendali aktif/nonaktif |
| `created_at`, `updated_at`, `deleted_at` | `DATETIME` | `NO`/`YES` | UTC / `NULL` | `TimestampMixin` + `SoftDeleteMixin` |

- **Index:** `idx_unit_tujuan_active (is_active, deleted_at)`.

---

## 4. Rancangan Perubahan Tabel `aspirasi` & Strategi Privasi `[Target — Tahap 3/4]`

### 4.1 Perubahan & Penambahan Kolom pada Tabel `aspirasi`
Seluruh perubahan menerapkan prinsip **Expand-and-Contract** (non-destruktif terhadap kolom lama yang masih diuji di baseline test) dan `0` kolom redundan:

| Aksi | Kolom | Tipe MySQL Target | Nullable | Default | Status Keputusan | Alasan Bisnis & Teknis |
| :---: | :--- | :--- | :---: | :--- | :---: | :--- |
| **ALTER** | `kategori_id` | `INT UNSIGNED` | **`YES`** *(ubah dari `NO`)* | `NULL` | `DECIDED` (proses) · `PROPOSED` (DDL) | Mahasiswa tidak memilih kategori (`D-01`); aspirasi wajib tetap tersimpan saat ML belum ada atau gagal (`D-09`). FK `fk_aspirasi_kategori -> kategori.id (RESTRICT/CASCADE)` dipertahankan. |
| **ADD** | `lokasi_id` | `INT UNSIGNED` | `YES` | `NULL` | `DECIDED` (3 pilihan) · `PROPOSED` (kolom) | Opsi 1 lokasi terdaftar; `FK fk_aspirasi_lokasi -> lokasi_kejadian.id (RESTRICT/CASCADE)`. |
| **ADD** | `lokasi_lainnya` | `VARCHAR(200)` | `YES` | `NULL` | `DECIDED` (3 pilihan) · `PROPOSED` (kolom) | Opsi 2 teks bebas lokasi (`min=3`, `max=200`); `NULL` untuk Opsi 1 & Opsi 3. |
| **ADD** | `tanggal_kejadian` | `DATE` | `YES` | `NULL` | `DECIDED` | Opsional diisi mahasiswa (`<= hari ini`); bila `NULL`, acuan tanggal adalah `DATE(created_at)`. |
| **ADD** | `fakultas_id` | `INT UNSIGNED` | `YES` | `NULL` | `DECIDED` (opsional/master) · `PROPOSED` (FK) | Fakultas asal pelapor (bukan lokasi); `FK fk_aspirasi_fakultas -> fakultas.id (RESTRICT/CASCADE)`. |
| **ADD** | `program_studi_id` | `INT UNSIGNED` | `YES` | `NULL` | `DECIDED` (opsional/master) · `PROPOSED` (FK) | Prodi asal pelapor; `FK fk_aspirasi_prodi -> program_studi.id (RESTRICT/CASCADE)`. Bila keduanya diisi, service wajib memverifikasi `program_studi.fakultas_id == fakultas_id`. |
| **ADD** | `kode_akses_hash` | `CHAR(64)` *(alt: `VARCHAR(255)`)* | `YES` | `NULL` | `DECIDED` (hash) · `PROPOSED` (kolom & algo) | Hash `HMAC-SHA256(ACCESS_CODE_HASH_SECRET, code)` khusus pengiriman tanpa login (`pelapor_id IS NULL`); `NULL` untuk pengiriman dengan login. Lihat analisis §8. |
| **ADD** | `kode_akses_expires_at` | `DATETIME` | `YES` | `NULL` | `DECIDED` (`Selesai + 30 hari`) · `PROPOSED` (kolom) | `NULL` selama aspirasi belum `Selesai` (kode aktif penuh); diset atomik `selesai_pada + 30 hari` saat `status -> Selesai`; di-reset `NULL` bila koordinator melakukan *re-open*. |
| **ADD** | `is_publik` | `BOOLEAN` | `NO` | `0` (`False`) | `DECIDED` | Pengendali utama publikasi aduan (*privacy by default*). Hanya `is_publik = 1` yang boleh tampil di portal publik (`/aspirasi/progres`). |
| **ADD** | `alasan_pembatasan_publik` | `VARCHAR(255)` | `YES` | `NULL` | `PROPOSED` | Mencatat alasan kurasi mengapa aspirasi tidak dipublikasikan (`is_publik = 0`), mis. keamanan/kerahasiaan. |
| **ADD** | `ip_pengirim_hash` | `CHAR(64)` | `YES` | `NULL` | `DECIDED` (retensi 30h) · `PROPOSED` (kolom) | `HMAC-SHA256(IP_HASH_SECRET, client_ip)` tanpa IP mentah; di-`SET NULL` otomatis oleh *cleanup job* setelah 30 hari. |
| **KEEP (Deprecated)** | `kampus`, `fakultas`, `prodi`, `unit_tujuan` | Eksisting (`VARCHAR`) | `YES` | `NULL` | `PROPOSED` (Expand-and-Contract) | **Tidak di-DROP pada fase ini** agar `0` regresi pada `test_database_schema.py` & model eksisting. `kampus` tidak ditulis lagi oleh API baru; `fakultas`/`prodi` string dapat dibiarkan `NULL` (atau snapshot nama opsional bila dibutuhkan pelaporan), sementara `unit_tujuan` tetap dipakai sampai `M-05` (`unit_tujuan_id`) disetujui. |
| **KEEP (Evaluate)** | `is_rahasia` | `BOOLEAN` | `NO` | `0` (`False`) | **`PROPOSED`** | Sudah ada di migrasi awal `25c9063f2f1b`. Lihat evaluasi mendalam §4.4. |

**Constraint & Indeks Baru pada `aspirasi` (`[Target — Tahap 3/4]`):**
- **CHECK Constraint (`PROPOSED`):**
  - `chk_aspirasi_lokasi_eksklusif`: `NOT (lokasi_id IS NOT NULL AND lokasi_lainnya IS NOT NULL)` — menegakkan aturan 3 pilihan lokasi yang saling eksklusif di level MySQL 8.
- **Indeks Baru (`PROPOSED`):**
  1. `idx_aspirasi_publik_created (is_publik, deleted_at, created_at)` — mempercepat `GET /api/v1/public/aspirations` tanpa *full table scan*.
  2. `idx_aspirasi_pelapor_created (pelapor_id, deleted_at, created_at)` — mempercepat `GET /api/v1/my/aspirations`.
  3. `idx_aspirasi_ip_hash_created (ip_pengirim_hash, created_at)` — mempercepat korelasi anti-spam dan *cleanup job* 30 hari (`WHERE ip_pengirim_hash IS NOT NULL AND created_at < NOW() - INTERVAL 30 DAY`).
  4. `idx_aspirasi_kode_akses_exp (kode_akses_expires_at)` — mendukung audit/pembersihan kode akses kedaluwarsa.
  5. `idx_aspirasi_lokasi (lokasi_id)` & `idx_aspirasi_fakultas_prodi (fakultas_id, program_studi_id)` — mendukung FK lookup & agregasi pemetaan isu.

### 4.2 Pemisahan `mode_identitas` vs `pelapor_id` (Tanpa Kolom Redundan `is_anonymous`)
Audit memastikan tabel `aspirasi` sudah memiliki `pelapor_id` (`NULLABLE`) dan `mode_identitas ENUM('anonim', 'teridentifikasi') NOT NULL DEFAULT 'anonim'`.

- **Rekomendasi (`PROPOSED`):** **Pertahankan `mode_identitas` sebagai satu-satunya sumber kebenaran di database** — **jangan** menambah kolom boolean DB `is_anonymous` karena dua kolom untuk semantik yang sama rentan tidak sinkron (*dual-source-of-truth bug*). Pada lapisan ORM SQLAlchemy disediakan `@property is_anonymous -> bool` (`return self.mode_identitas == ModeIdentitas.ANONIM`) dan pada lapisan API tetap menggunakan field `is_anonymous: bool`.
- **Pertahanan *Privacy-by-Default*:** `server_default="'anonim'"` di DB aman untuk dipertahankan sebagai fail-safe privasi, sedangkan Pydantic schema & service selalu menetapkan nilai eksplisit dari payload klien (default formulir: non-anonim / `is_anonymous = False`).

**Matriks Pemetaan Tepat 3 Model Pengiriman (`DECIDED`):**

| Model Pengiriman | `mode_identitas` | `pelapor_id` | `nama/nim/fakultas_id/prodi_id` | `email_pelapor` & `whatsapp_pelapor` | `kode_akses_hash` |
| :--- | :---: | :---: | :--- | :--- | :---: |
| **Model 1a — Anonim Tanpa Login** | `'anonim'` | `NULL` | `NULL` | **Opsional** (boleh isi sukarela / boleh `NULL`) | **Terisi** (aktif s.d. `Selesai + 30h`) |
| **Model 1b — Anonim Dengan Login** | `'anonim'` | **`user.id`** | `NULL` *(identitas tidak disalin ke kolom pelapor)* | **Opsional** (boleh isi sukarela / boleh `NULL`) | `NULL` *(riwayat permanen via akun)* |
| **Model 2 — Non-Anonim Tanpa Login** | `'teridentifikasi'` | `NULL` | Nama & NIM **Wajib**; Fakultas & Prodi **Opsional** | Email (`nim@student.ums.ac.id` cocok NIM) & WA **Wajib** | **Terisi** (aktif s.d. `Selesai + 30h`) |
| **Model 3 — Non-Anonim Dengan Login** | `'teridentifikasi'` | **`user.id`** | **Auto-fill** dari `pengguna` + `profil_mahasiswa` (Fakultas & Prodi opsional) | **Auto-fill** dari `pengguna.email` + `profil_mahasiswa.nomor_whatsapp` | `NULL` *(riwayat permanen via akun)* |

### 4.3 Jaminan Anti-Kebocoran Identitas & Akses Kontak Sukarela Anonim (`DECIDED`)
Karena email mahasiswa UMS memuat NIM (`nim@student.ums.ac.id`), arsitektur query dan serialisasi di Tahap 4 wajib menerapkan pertahanan berlapis (*defense-in-depth*):
1. **Model 1b (Anonim Dengan Login):** Saat submit, service **tidak menyalin** `user.nama`, `user.nomor_induk`, maupun `profil_mahasiswa` ke kolom `aspirasi.*_pelapor` (kolom tersebut dibiarkan `NULL`), dan query penanganan internal **tidak boleh** melakukan `JOIN pengguna ON aspirasi.pelapor_id` untuk baris dengan `mode_identitas = 'anonim'`. `pelapor_id` hanya digunakan pada query `WHERE pelapor_id = current_user.id` untuk halaman riwayat pemilik akun sendiri (`/api/v1/my/aspirations`).
2. **Pemisahan Proyeksi Kolom per Kanal (Explicit Column Projection / DTO):**
   - **Portal Publik (`/api/v1/public/aspirations`) & Pelacakan 2 Faktor:** Query SQL **tidak memilih** (`SELECT` eksplisit tanpa) kolom `pelapor_id`, `nama_pelapor`, `nim_pelapor`, `email_pelapor`, `whatsapp_pelapor`, `kode_akses_hash`, `ip_pengirim_hash`.
   - **Daftar Intake & Dashboard Agregat (`/api/v1/dashboard/aspirations`, `/summary`, `/issues`):** Untuk baris `mode_identitas = 'anonim'`, DTO daftar memaksa seluruh identitas dan kontak menjadi `null` / `"Anonim"` serta mengecualikan `email_pelapor` & `whatsapp_pelapor` dari filter pencarian teks (`search`) agar tidak dapat dieksploitasi melalui *search oracle attack* (mencari NIM di kotak search lalu melihat apakah baris anonim muncul!).
   - **Detail Penanganan Kasus Internal:** Kontak sukarela (`email_pelapor`, `whatsapp_pelapor`) pada baris anonim **hanya** diserialisasi pada sub-objek khusus `kontak_tindak_lanjut_terbatas` apabila aktor adalah `koordinator` (`aspiration.view`) atau `anggota` yang lolos `ensure_case_access` (PIC kasus terkait), dan **tidak pernah** masuk ke ekspor laporan `standar-kelembagaan` maupun log JSON.
   - **Redaksi Model & Log:** `Base.__repr__()` di [app/models/base.py](../app/models/base.py#L49) dan `SensitiveDataFilter` di [app/core/logging.py](../app/core/logging.py#L17-L30) wajib diperluas pada Tahap 4 agar meredaksi `_hash`, `kode_akses`, `access_code`, `captcha_token`, `email_pelapor`, dan `whatsapp_pelapor`.

### 4.4 Evaluasi `is_rahasia` (`PROPOSED`) vs `is_publik` (`DECIDED`)
Kolom `aspirasi.is_rahasia` (`BOOLEAN NOT NULL DEFAULT 0`) sudah ada pada migrasi awal `25c9063f2f1b` dan diperiksa oleh [test_database_schema.py:61](../test/test_database_schema.py#L61). Sesuai aturan Tahap 2–3, status `is_rahasia` **tetap `PROPOSED`** (bukan `DECIDED`):

| Dimensi Evaluasi | `is_publik` (`DECIDED`) | `is_rahasia` (`PROPOSED`) |
| :--- | :--- | :--- |
| **Makna Bisnis** | Izin eksplisit tampil di halaman publik `/aspirasi/progres` (*workflow tracking* eksternal). | Penanda sensitivitas internal tingkat tinggi (mis. laporan PPKS, ancaman keamanan, intimidasi) yang melarang pembukaan detail narasi di ekspor laporan standar maupun ringkasan luas. |
| **Default** | `false` (*privacy by default*). | `false`. |
| **Risiko Tumpang Tindih** | Jika tidak dibedakan jelas, pengurus bisa bingung antara `is_publik = false` dan `is_rahasia = true`, atau terjadi kontradiksi tak sah (`is_publik = true` sekaligus `is_rahasia = true`). | — |
| **Opsi Keputusan Tahap 3** | **Opsi A (Rekomendasi):** Pertahankan kolom `is_rahasia` di DB (tanpa `DROP COLUMN`), namun **nonaktifkan dari kontrak API publik & formulir**; gunakan `is_publik = false` + `alasan_pembatasan_publik` sebagai pengendali tunggal pada Tahap 4 (mengurangi kompleksitas UX & risiko kontradiksi). **Opsi B:** Aktifkan keduanya dengan aturan invarian keras `is_rahasia = true => is_publik = false` (khusus kebutuhan sensor ekspor `standar-kelembagaan`). |

---

## 5. Rancangan Profil Mahasiswa & Auto-Fill `[Target — Tahap 3/4]`

### 5.1 Evaluasi Tiga Alternatif Arsitektur Penyimpanan
Audit terhadap `pengguna` dan `profil_pengurus` ([users/models.py](../app/modules/users/models.py#L48-L173)) menunjukkan arsitektur eksisting telah memakai pola **tabel ekstensi 1:1 berbasis peran** (`profil_pengurus` dengan PK=FK `pengguna_id`).

| Alternatif | Kelebihan | Kekurangan / Risiko | Penilaian |
| :--- | :--- | :--- | :---: |
| **Opsi 1: Tabel 1:1 Terpisah `profil_mahasiswa`** *(PK=FK `pengguna_id`)* | 100% simetris dengan pola `profil_pengurus`; nol kolom NULL tambahan pada `pengguna` untuk `super_admin`/`koordinator`/`anggota`; tidak mencampur data operasional DPM (`komisi`, `kapasitas_maksimal`) dengan atribut mahasiswa; nol breaking change pada `pengguna` & API `/users*`. | Membutuhkan 1 `LEFT JOIN` / `selectinload(Pengguna.profil_mahasiswa)` saat autentikasi atau auto-fill mahasiswa. | **DIREKOMENDASIKAN (`PROPOSED`)** |
| **Opsi 2: Tambah Kolom Langsung di `pengguna`** (`fakultas_id`, `program_studi_id`, `nomor_whatsapp`) | Tanpa JOIN tambahan saat membaca profil pengguna. | Memperlebar tabel akun inti dengan kolom spesifik mahasiswa yang selalu `NULL` bagi `super_admin`/pengurus; melanggar pemisahan tanggung jawab yang sudah dicontohkan oleh `profil_pengurus`; berisiko membuat dua sumber data `fakultas`/`prodi` terhadap `profil_pengurus`. | Tidak direkomendasikan |
| **Opsi 3: Menggabung ke `profil_pengurus`** | Tidak menambah tabel baru. | **Melanggar prinsip desain (§5D):** mencampur profil pengurus DPM (memiliki `komisi NOT NULL`, `jabatan NOT NULL`, `ketersediaan`, `kapasitas_maksimal`) dengan akun mahasiswa biasa; merusak guard `_STAFF_ROLES` dan asersi `test_initial_seeding.py:127`. | Ditolak |

### 5.2 Spesifikasi Tabel `profil_mahasiswa` `[Target — Tahap 3/4]` (`PROPOSED`)

| Kolom | Tipe MySQL | Nullable | Default | Keterangan & Constraint |
| :--- | :--- | :---: | :--- | :--- |
| `pengguna_id` | `INT UNSIGNED` | `NO` | — | `PRIMARY KEY` & `FK fk_profil_mhs_pengguna -> pengguna.id (ON DELETE CASCADE, ON UPDATE CASCADE)` |
| `fakultas_id` | `INT UNSIGNED` | `YES` | `NULL` | Opsional; `FK fk_profil_mhs_fakultas -> fakultas.id (ON DELETE RESTRICT, ON UPDATE CASCADE)` |
| `program_studi_id` | `INT UNSIGNED` | `YES` | `NULL` | Opsional; `FK fk_profil_mhs_prodi -> program_studi.id (ON DELETE RESTRICT, ON UPDATE CASCADE)`. Bila keduanya diisi wajib konsisten (`program_studi.fakultas_id == fakultas_id`). |
| `nomor_whatsapp` | `VARCHAR(30)` | `YES` | `NULL` | Opsional pada profil; bila terisi otomatis dipakai untuk auto-fill Model 3. |
| `created_at`, `updated_at`, `deleted_at` | `DATETIME` | `NO`/`YES` | UTC / `NULL` | `TimestampMixin` + `SoftDeleteMixin` (simetris dengan `profil_pengurus`). |

- **Index:** `idx_profil_mhs_fakultas_prodi (fakultas_id, program_studi_id)`.
- **Mekanisme Auto-Fill & Pengiriman Dengan Login:**
  - **Model 3 (Non-Anonim Dengan Login):** `nama_pelapor <- pengguna.nama`, `nim_pelapor <- pengguna.nomor_induk`, `email_pelapor <- pengguna.email`, `fakultas_id <- profil_mahasiswa.fakultas_id` (opsional), `program_studi_id <- profil_mahasiswa.program_studi_id` (opsional), `whatsapp_pelapor <- profil_mahasiswa.nomor_whatsapp` (jika `nomor_whatsapp` di profil masih `NULL`, klien boleh mengirimnya pada payload submit dan opsional menyimpannya ke `profil_mahasiswa` agar pengiriman berikutnya langsung auto-fill).
  - **Model 1b (Anonim Dengan Login):** `pelapor_id = pengguna.id` tetap disimpan untuk riwayat permanen akun, **tetapi** service tidak melakukan auto-fill dari `pengguna`/`profil_mahasiswa` ke kolom `aspirasi.*_pelapor`. Kontak hanya terisi apabila pelapor secara eksplisit mengisi kolom sukarela Email/WhatsApp di form anonim.
  - **Kompatibilitas Akun Lama:** Akun mahasiswa hasil seed (`Dimas Pratama`) tidak wajib langsung memiliki baris `profil_mahasiswa` (relasi bersifat `1:0..1` opsional).

---

## 6. Rancangan Role & Permission Master Data Formulir dan `super_admin` `[Implemented — Gelombang 4.1 & 4.3]`

### 6.1 Pembaruan Pemisahan Tugas RBAC (`DECIDED` Master Data → Ketua Komisi I · `OPEN` Rincian Tambahan `super_admin`)
- **Keputusan Pengelola Master Data Formulir (`DECIDED`):** Pengelolaan 4 master data formulir (`fakultas`, `program_studi`, `lokasi_kejadian`, `kategori`) menjadi tanggung jawab **Ketua Komisi I (`koordinator`)** dan ditegakkan melalui 4 permission granular (`master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage`).
- **Kedudukan `super_admin` (`DECIDED` pemisahan · `OPEN` rincian tugas tambahan):** Peran ke-4 **`super_admin`** (*Admin Super*) tetap dipertahankan sebagai peran terpisah (memegang default `user.manage`), **tidak** menjadi pengelola otomatis master data formulir, dan **tidak** diberi permission operasional Komisi I. Rincian tugas tambahan `super_admin` tetap `OPEN`.

### 6.2 Perbandingan Granularitas Permission Master Data

| Opsi Granularitas | Daftar Permission Baru | Kelebihan | Kekurangan | Status |
| :--- | :--- | :--- | :--- | :---: |
| **Opsi A: Granular per Domain Master** | `master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage` *(+ `master.unit_tujuan.manage` pada `M-05` jika disetujui)* | Konsisten dengan pola `PermissionCode` eksisting (`aspiration.view`, `aspiration.verify`, dst.); ditegakkan berbasis permission (bukan nama role); siap untuk delegasi fine-grained dan audit per domain; mematuhi *least privilege*. | Menambah 4 baris di `permissions` & `role_permissions`. | **DITERAPKAN (`DECIDED` pada Gelombang 4.3)** |
| **Opsi B: Tunggal Ringkas** | `master_data.manage` | Sederhana (1 baris permission saja) untuk seluruh endpoint `/api/v1/admin/meta/*`. | Tidak dapat memisahkan hak kelola antar-master data di masa depan tanpa migrasi ulang permission. | Alternatif |

### 6.3 Matriks Role-Permission Lengkap (Pasca Pengalihan Gelombang 4.3)

| Permission Code | Modul | `super_admin` | `koordinator` (Ketua Komisi I) | `anggota` | `mahasiswa` |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `user.manage` | `users` | **Ya** | Tidak | Tidak | Tidak |
| `master.fakultas.manage` | `master` | Tidak | **Ya** | Tidak | Tidak |
| `master.prodi.manage` | `master` | Tidak | **Ya** | Tidak | Tidak |
| `master.lokasi.manage` | `master` | Tidak | **Ya** | Tidak | Tidak |
| `master.kategori.manage` | `master` | Tidak | **Ya** | Tidak | Tidak |
| `master.unit_tujuan.manage` *(Gated `M-05` / `OPEN`)* | `master` | *OPEN* | *OPEN* | Tidak | Tidak |
| `aspiration.create` | `aspirations` | Tidak | Ya | Ya | Ya |
| `aspiration.view`, `aspiration.verify` | `aspirations` | Tidak | Ya | Tidak | Tidak |
| `aspiration.assign`, `aspiration.resolve` | `workflow` | Tidak | Ya | Tidak | Tidak |
| `case.view_own`, `aspiration.update` | `workflow` | Tidak | Ya | Ya *(BOLA PIC)* | Tidak |
| `classification.validate` | `classification` | Tidak | Ya | Tidak | Tidak |
| `dashboard.view` | `dashboard` | Tidak | Ya | Tidak | Tidak |
| `advocacy.manage`, `report.export` | `advocacy` | Tidak | Ya | Tidak | Tidak |

> [!CAUTION]
> **Temuan Arsitektural Kritis pada `UserManagementService._ensure_no_role_escalation()` ([users/service.py:149-163](../app/modules/users/service.py#L149-L163)):**
> Karena `super_admin` sengaja **tidak** diberi 11 izin operasional Komisi I (*separation of duties*), aturan eksisting `target_role_permissions.issubset(actor_ctx.permissions)` akan **menolak (`403 FORBIDDEN_ROLE_ESCALATION`) saat `super_admin` membuat atau mengubah role akun `koordinator`/`anggota`**.
> - **Solusi Rancangan (diterapkan di Tahap 4, bukan sekarang):** Pertahankan *separation of duties* (jangan membengkakkan permission `super_admin`), dan perbarui `_ensure_no_role_escalation()` agar mengenali aturan eksplisit: aktor dengan role `super_admin` yang memegang `user.manage` berwenang menetapkan seluruh role kanonik (`super_admin`, `koordinator`, `anggota`, `mahasiswa`), sedangkan aktor non-`super_admin` (bila suatu saat diberi `user.manage`) tetap terkunci ketat oleh `target_role_permissions.issubset(actor_ctx.permissions)` sehingga mustahil melakukan eskalasi ke `super_admin`.

---

## 7. Analisis Data Model Machine Learning `[Implemented + Evaluasi Target]`

### 7.1 Verifikasi Kecukupan Struktur Aktual (`prediksi_ml` & `riwayat_validasi_klasifikasi`)
Audit kode pada [app/modules/classification/models.py](../app/modules/classification/models.py) memastikan fondasi skema ML sudah sangat kuat:
1. **Linear SVM + TF-IDF Terkalibrasi & 3 Output Klasifikasi (`D-09` Diperbarui):** `prediksi_ml` menyimpan `prediksi_kategori_id`, `prediksi_urgensi`, `prediksi_unit_tujuan`, serta 3 kolom probabilitas terkalibrasi nullable (`prob_kategori`, `prob_urgensi`, `prob_unit_tujuan` `DECIMAL(5,4)` dari `CalibratedClassifierCV(LinearSVC, method='sigmoid')`, ditambah lewat revisi `1a2b3c4d5e07`), `status_inferensi`, `status_validasi`, `model_version`, dan `pesan_error_ringkas`. Tidak ada skor `decision_function` mentah.
2. **Pemisahan Prediksi Awal vs Validasi Petugas (HITL):**
   - `prediksi_ml` (1:1 per `aspirasi_id`, `uq_prediksi_ml_aspirasi`) menyimpan hasil inferensi model secara terpisah dari keputusan operasional di `aspirasi`.
   - `riwayat_validasi_klasifikasi` (`1:N` per `aspirasi_id`) mencatat audit trail lengkap (`keputusan = approved|corrected`, `awal_*` vs `final_*`, `pengguna_id`, `catatan`) tanpa pernah menghapus atau menimpa riwayat koreksi sebelumnya.
3. **Dukungan Kegagalan Inferensi (*Graceful Degradation*):** `prediksi_kategori_id`, `prediksi_urgensi`, dan `prediksi_unit_tujuan` sudah `NULLABLE`, dan `StatusInferensiML.GAGAL = 'gagal'` sudah tersedia, sehingga aspirasi tersimpan dulu tanpa fallback karangan.

### 7.2 Usulan Penyempurnaan Minimal untuk Pemrosesan Ulang (*Retry*) (`PROPOSED`)
Saat ini `prediksi_ml` belum mencatat berapa kali pemrosesan ulang dijalankan maupun ringkasan teknis kegagalannya (mis. artefak `.joblib` belum tersedia). Diusulkan penambahan **3 kolom observability ringan** pada `prediksi_ml` di `M-04` (`PROPOSED`, tetap tanpa kolom confidence):

| Kolom Usulan (`prediksi_ml`) | Tipe MySQL | Nullable | Default | Tujuan |
| :--- | :--- | :---: | :--- | :--- |
| `percobaan_inferensi` | `TINYINT UNSIGNED` | `NO` | `1` | Menghitung total percobaan inferensi awal + *retry* (membantu pembatasan retry & monitoring). |
| `terakhir_dicoba_pada` | `DATETIME` | `YES` | `NULL` | Waktu UTC percobaan inferensi terakhir. |
| `pesan_error_ringkas` | `VARCHAR(255)` | `YES` | `NULL` | Kode/alasan teknis singkat tersanitasi saat `status_inferensi = 'gagal'` (mis. `MODEL_ARTIFACT_NOT_FOUND`), dilarang memuat teks aspirasi atau PII. |

*(Catatan: Tautan FK `prediksi_unit_tujuan_id` pada `prediksi_ml` dan `awal_unit_tujuan_id` / `final_unit_tujuan_id` pada `riwayat_validasi_klasifikasi` tetap berstatus **`PROPOSED`** dan ditahan di `M-05` hingga master `unit_tujuan` disetujui.)*

---

## 8. Rancangan Penyimpanan Tiket & Kode Akses Rahasia `[Target — Tahap 3/4]`

### 8.1 Nomor Tiket (`kode_pelacakan`)
- **Keunikan & Arsip Permanen (`DECIDED`):** Kolom `aspirasi.kode_pelacakan VARCHAR(30) NOT NULL` dengan `uq_aspirasi_tiket` sudah `[Implemented]` dan dipertahankan permanen sebagai arsip (tidak dihapus saat maupun sesudah `Selesai`).
- **Format & Mekanisme Pembangkitan (`PROPOSED` — `P-01`):** Usulan `ASP-UMS-YYYY-NNNN` tetap `PROPOSED`. Untuk menghindari *race condition* pada pembangkitan sekuensial tanpa bergantung pada `MAX(id)+1` yang rawan bentrok konkuren, Tahap 4 dapat menggunakan: (a) tabel/baris counter tahunan dengan `SELECT ... FOR UPDATE`, atau (b) pembangkitan dengan retry pada `IntegrityError` (`uq_aspirasi_tiket`), atau (c) sufiks acak tak mudah ditebak (mis. `ASP-UMS-2026-8F4K2Q`).

### 8.2 Evaluasi Penyimpanan Kode Akses: Kolom pada `aspirasi` vs Tabel Terpisah (`PROPOSED`)

| Kriteria | Opsi A: Kolom `kode_akses_hash` & `kode_akses_expires_at` pada `aspirasi` | Opsi B: Tabel Terpisah `kode_akses_aspirasi` (`1:N` ke `aspirasi`) |
| :--- | :--- | :--- |
| **Kardinalitas Saat Ini** | Tepat `1:0..1` (0 untuk akun login, 1 untuk tanpa login). | Dirancang untuk `1:N` (banyak token aktif/riwayat rotasi per aspirasi). |
| **Kompleksitas Query Pelacakan** | **1 query langsung** via `uq_aspirasi_tiket` (`kode_pelacakan`), 0 JOIN tambahan. | Membutuhkan 1 JOIN tambahan pada setiap permintaan pelacakan. |
| **Sinkronisasi `Selesai + 30 hari`** | **Atomik dalam 1 `UPDATE aspirasi`** bersama penetapan `selesai_pada`. | Membutuhkan `UPDATE` lintas 2 tabel saat penutupan/re-open kasus. |
| **Kesiapan jika `O-03` (Kirim Ulang) Disetujui** | Regenerasi cukup menimpa `kode_akses_hash` baru (otomatis merevokasi kode lama) + mencatat event non-sensitif di `riwayat_status` (`tampil_publik=False`). | Menyimpan histori kode lama yang pernah dicabut di tabel terpisah. |
| **Keputusan Rekomendasi** | **DIREKOMENDASIKAN (`PROPOSED`)** — paling selaras dengan kompleksitas aktual, nol over-engineering, tetap bersih diekspansi bila `O-03` kelak membutuhkan audit multi-token. | Alternatif bila `O-03` mewajibkan histori multi-token atau kode delegasi ganda. |

### 8.3 Evaluasi Algoritma Hash Kode Akses (`PROPOSED`)
Kode akses yang diterbitkan sistem bukan kata sandi buatan manusia, melainkan **token acak kriptografis berentropi tinggi** (`>= 128-bit`, mis. `secrets.token_urlsafe(18)` / 144-bit atau format Base32 aman terbaca 20–24 karakter).

| Kriteria | Opsi A: `HMAC-SHA256` dengan `ACCESS_CODE_HASH_SECRET` Terpisah *(Preferensi Awal Pengguna)* | Opsi B: `Argon2id` (`app.core.security.hash_password`) |
| :--- | :--- | :--- |
| **Keamanan Kriptografis** | **Sangat kuat** untuk token acak `>= 128-bit` (tahan *offline rainbow/precomputation* karena memakai server-side pepper terpisah dari `SECRET_KEY` JWT dan `IP_HASH_SECRET`). Selaras dengan pola `refresh_token_hash` pada [auth/repository.py](../app/modules/auth/repository.py). | Sangat kuat (salt acak + *memory-hard*), dirancang khusus untuk password berentropi rendah. |
| **Ketahanan CPU DoS pada Endpoint Publik** | **Unggul:** verifikasi mikrodetik + *constant-time* `hmac.compare_digest` sehingga kebanjiran percobaan salah pada endpoint publik tidak menghabiskan CPU/RAM worker FastAPI. | **Risiko CPU/RAM lebih tinggi** jika endpoint publik diserang secara masif sebelum batas rate limit (perlu rate limit sangat ketat). |
| **Tipe Kolom MySQL** | `CHAR(64)` (hex digest tepat 64 karakter; atau `VARCHAR(255)` bila ingin fleksibilitas *algorithm agility* tanpa migrasi ulang). | `VARCHAR(255)` (output Argon2id ~97 karakter). |
| **Rekomendasi (`PROPOSED`)** | **DIREKOMENDASIKAN:** Gunakan **`HMAC-SHA256(ACCESS_CODE_HASH_SECRET, normalized_code)`** dengan verifikasi `constant_time_compare` + rate limit per IP & per tiket. Kolom diusulkan `CHAR(64)` *(atau `VARCHAR(255)` bila Anda ingin mendukung migrasi algoritma tanpa DDL di masa depan)*. | Alternatif bila ingin seragam 100% dengan hasher password. |

- **Siklus Masa Berlaku (`DECIDED`):**
  - Saat submit tanpa login: `kode_akses_hash` diisi, `kode_akses_expires_at = NULL` (berlaku penuh selama penanganan berlangsung).
  - Saat `koordinator` menutup kasus (`status -> Selesai`): `selesai_pada = NOW_UTC` dan `kode_akses_expires_at = selesai_pada + INTERVAL 30 DAY`.
  - Saat `koordinator` membuka kembali kasus (`Selesai -> Ditindaklanjuti`): `kode_akses_expires_at` dikembalikan ke `NULL` agar pelapor kembali dapat memantau proses hingga penutupan final berikutnya.
  - Setelah `NOW_UTC > kode_akses_expires_at`: endpoint pelacakan & survei menolak (`410 ACCESS_CODE_EXPIRED`), sementara baris `aspirasi` dan `kode_pelacakan` **tetap tersimpan sebagai arsip permanen**.

---

## 9. Diagram ERD Target `[Target — Tahap 3/4]`

*(Catatan: Untuk kejelasan visual, ERD target dipisah menjadi dua domain yang saling terhubung melalui `PENGGUNA`, `FAKULTAS`, `PROGRAM_STUDI`, `LOKASI_KEJADIAN`, `KATEGORI`, dan `ASPIRASI`. Entitas bertanda target belum dimigrasi ke database saat ini.)*

### 9.1 ERD A — Pengguna, Profil Pengurus, Profil Mahasiswa, RBAC & Master Data `[Target — Tahap 3/4]`

```mermaid
erDiagram
    PENGGUNA ||--o| PROFIL_PENGURUS : "memiliki profil staf 1:1 (koordinator/anggota)"
    PENGGUNA ||--o| PROFIL_MAHASISWA : "memiliki profil auto-fill 1:1 [Target]"
    PENGGUNA ||--o{ SESI_PENGGUNA : "memiliki sesi aktif"
    SESI_PENGGUNA ||--o{ RIWAYAT_REFRESH_TOKEN : "mencatat rotasi refresh"
    ROLES ||--o{ ROLE_PERMISSIONS : "memetakan izin"
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : "diberikan ke peran"
    FAKULTAS ||--o{ PROGRAM_STUDI : "membawahi prodi [Target]"
    FAKULTAS ||--o{ PROFIL_MAHASISWA : "asal fakultas opsional [Target]"
    PROGRAM_STUDI ||--o{ PROFIL_MAHASISWA : "asal prodi opsional [Target]"

    PENGGUNA {
        int id PK
        string nama
        string email UK
        string kata_sandi
        enum peran "mahasiswa|anggota|koordinator|super_admin[Target]"
        string nomor_induk UK
        bool status_aktif
        datetime deleted_at
    }
    PROFIL_PENGURUS {
        int pengguna_id PK,FK
        string komisi
        string jabatan
        string fakultas
        string prodi
        json spesialisasi_json
        enum ketersediaan
        int kapasitas_maksimal
    }
    PROFIL_MAHASISWA {
        int pengguna_id PK,FK
        int fakultas_id FK
        int program_studi_id FK
        string nomor_whatsapp
        datetime deleted_at
    }
    ROLES {
        int id PK
        string kode UK
        string nama
        bool is_active
    }
    PERMISSIONS {
        int id PK
        string kode UK
        string nama
        string modul
        bool is_active
    }
    ROLE_PERMISSIONS {
        int id PK
        int role_id FK
        int permission_id FK
    }
    SESI_PENGGUNA {
        int id PK
        string session_id UK
        int pengguna_id FK
        string refresh_token_hash UK
        int token_generation
        datetime expires_at
        datetime revoked_at
    }
    RIWAYAT_REFRESH_TOKEN {
        int id PK
        int sesi_id FK
        string token_hash UK
        int generation
    }
    FAKULTAS {
        int id PK
        string kode UK
        string nama UK
        bool is_active
        datetime deleted_at
    }
    PROGRAM_STUDI {
        int id PK
        int fakultas_id FK
        string kode UK
        string nama
        string jenjang
        bool is_active
        datetime deleted_at
    }
    LOKASI_KEJADIAN {
        int id PK
        string nama_gedung
        string lantai
        string keterangan
        bool is_active
        datetime deleted_at
    }
    UNIT_TUJUAN {
        int id PK
        string kode UK
        string nama UK
        bool is_active
        datetime deleted_at
    }
```

*(Catatan: `Pengguna.peran` terikat secara logis ke `Role.kode` via relasi ORM view-only; `UNIT_TUJUAN` berstatus `PROPOSED` / Gated `M-05`.)*

### 9.2 ERD B — Aspirasi, Master Referensi, Kode Akses, Lampiran, ML HITL, Workflow & Survei `[Target — Tahap 3/4]`

```mermaid
erDiagram
    KATEGORI ||--o{ ASPIRASI : "mengkategorikan (nullable[Target])"
    LOKASI_KEJADIAN ||--o{ ASPIRASI : "lokasi terdaftar opsional [Target]"
    FAKULTAS ||--o{ ASPIRASI : "asal fakultas pelapor opsional [Target]"
    PROGRAM_STUDI ||--o{ ASPIRASI : "asal prodi pelapor opsional [Target]"
    UNIT_TUJUAN ||--o{ ASPIRASI : "routing unit [PROPOSED M-05]"
    PENGGUNA ||--o{ ASPIRASI : "pelapor, PJ, verifikator, promotor"
    ASPIRASI ||--o| PREDIKSI_ML : "memiliki prediksi awal 1:1"
    KATEGORI ||--o{ PREDIKSI_ML : "prediksi kategori"
    ASPIRASI ||--o{ RIWAYAT_VALIDASI_KLASIFIKASI : "diaudit HITL 1:N"
    KATEGORI ||--o{ RIWAYAT_VALIDASI_KLASIFIKASI : "kategori awal dan final"
    ASPIRASI ||--o{ LAMPIRAN : "memiliki lampiran bukti 1:N"
    ASPIRASI ||--o{ RIWAYAT_STATUS : "mencatat linimasa publik dan internal 1:N"
    ASPIRASI ||--o{ RIWAYAT_PENUGASAN : "mencatat riwayat PIC 1:N"
    ASPIRASI ||--o| SURVEI_KEPUASAN : "dinilai pelapor 1:1 pasca Selesai"

    KATEGORI {
        int id PK
        string nama UK
        int target_sla_hari
        bool is_active
    }
    LOKASI_KEJADIAN {
        int id PK
        string nama_gedung
        string lantai
        bool is_active
    }
    FAKULTAS {
        int id PK
        string nama UK
        bool is_active
    }
    PROGRAM_STUDI {
        int id PK
        int fakultas_id FK
        string nama
        string jenjang
        bool is_active
    }
    UNIT_TUJUAN {
        int id PK
        string nama UK
        bool is_active
    }
    PENGGUNA {
        int id PK
        string email UK
        enum peran
    }
    ASPIRASI {
        int id PK
        string kode_pelacakan UK
        string nomor_kasus UK
        string judul
        text isi
        enum mode_identitas
        int pelapor_id FK
        int kategori_id FK "NULLABLE [Target]"
        int lokasi_id FK "NULLABLE [Target]"
        string lokasi_lainnya "NULLABLE [Target]"
        date tanggal_kejadian "NULLABLE [Target]"
        int fakultas_id FK "NULLABLE [Target]"
        int program_studi_id FK "NULLABLE [Target]"
        string kode_akses_hash "CHAR(64) NULL [Target]"
        datetime kode_akses_expires_at "NULL [Target]"
        bool is_publik "DEFAULT 0 [Target]"
        string alasan_pembatasan_publik "NULL [PROPOSED]"
        bool is_rahasia "DEFAULT 0 [PROPOSED]"
        string ip_pengirim_hash "CHAR(64) NULL [Target]"
        enum status_verifikasi
        enum status
        enum urgensi
        datetime selesai_pada
    }
    PREDIKSI_ML {
        int id PK
        int aspirasi_id UK,FK
        int prediksi_kategori_id FK
        enum prediksi_urgensi
        string prediksi_unit_tujuan
        enum status_inferensi
        enum status_validasi
        int percobaan_inferensi "Target [PROPOSED]"
        datetime terakhir_dicoba_pada "Target [PROPOSED]"
        string pesan_error_ringkas "Target [PROPOSED]"
    }
    RIWAYAT_VALIDASI_KLASIFIKASI {
        int id PK
        int aspirasi_id FK
        int pengguna_id FK
        enum keputusan
        int awal_kategori_id FK
        int final_kategori_id FK
        string final_unit_tujuan
    }
    LAMPIRAN {
        int id PK
        int aspirasi_id FK
        string nama_file
        string storage_key
        enum tipe_lampiran
    }
    RIWAYAT_STATUS {
        int id PK
        int aspirasi_id FK
        int pengguna_id FK
        enum status
        bool tampil_publik
    }
    RIWAYAT_PENUGASAN {
        int id PK
        int aspirasi_id FK
        int pic_baru_id FK
    }
    SURVEI_KEPUASAN {
        int id PK
        int aspirasi_id UK,FK
        int skor_bintang
    }
```

---

## 10. Ringkasan Perubahan Model SQLAlchemy & Keputusan yang Dipakai

### 10.1 Dampak terhadap Berkas Model SQLAlchemy (Baru Akan Dieksekusi di Tahap 4)
1. **Modul baru / penempatan model master data (`PROPOSED`):**
   - Penempatan `Fakultas`, `ProgramStudi`, `LokasiKejadian` (serta opsional `UnitTujuan`) pada modul khusus `app/modules/master/models.py` (diregistrasi lebih dulu pada `MODEL_MODULES` di [app/models/registry.py](../app/models/registry.py) sebelum `users` dan `aspirations`) **atau** di `app/modules/aspirations/models.py`. Penempatan di `app/modules/master/` direkomendasikan karena master data bersifat *cross-domain* (digunakan oleh `users`/`profil_mahasiswa`, `aspirations`, `classification`, dan `advocacy`) dan mencegah ketergantungan melingkar `users -> aspirations`.
2. **`app/modules/users/models.py`:** Menambah `SUPER_ADMIN = "super_admin"` pada `PeranPengguna` & `ROLE_LABELS`; menambah model 1:1 `ProfilMahasiswa` dan relasi `Pengguna.profil_mahasiswa`.
3. **`app/modules/aspirations/models.py`:** Mengubah `kategori_id` menjadi `Mapped[Optional[int]]` (`nullable=True`), `kategori: Mapped[Optional["Kategori"]]`; menambah kolom target & relasi `lokasi`, `fakultas_ref`, `program_studi_ref`, `@property is_anonymous`, `CHECK`, dan indeks baru.
4. **`app/modules/classification/models.py`:** Menambah 3 kolom observability retry (`PROPOSED`) pada `PrediksiML` tanpa menyentuh `RiwayatValidasiKlasifikasi` dan tanpa menambahkan kolom confidence.
5. **`app/models/base.py` & `app/models/__init__.py`:** Memperluas `sensitive_suffixes` pada `Base.__repr__()` dan menambahkan lazy export PEP 562 untuk model baru.

### 10.2 Daftar Asumsi & Status Keputusan
- **Keputusan `DECIDED` yang Ditegakkan Mutlak:** `D-01` s.d. `D-11` ([business-rules.md](./business-rules.md)) beserta pembaruan Gelombang 4.3 — termasuk 3 model pengiriman, Email & WA opsional pada anonim, mahasiswa tidak memilih kategori, `is_publik` default `false`, **Ketua Komisi I (`koordinator`) sebagai pengelola 4 master data formulir via permission granular `master.*.manage`** (dengan `super_admin` terpisah dan tidak otomatis mengelola master data formulir), tanpa master `kampus`, tanpa seeding operasional UMS, kode akses aktif `selesai_pada + 30 hari`, dan `ip_pengirim_hash` retensi 30 hari.
- **Keputusan `PROPOSED` & `OPEN` yang Sengaja Tidak Dinaikkan:** `P-01` s.d. `P-05`, `O-01` s.d. `O-03`, granularitas permission `master.*.manage`, algoritma hash `HMAC-SHA256` dengan `ACCESS_CODE_HASH_SECRET`, penempatan kolom kode akses pada `aspirasi`, tabel `profil_mahasiswa`, evaluasi `is_rahasia`, dan migrasi tergerbang `M-05` (`unit_tujuan`). Seluruhnya dibahas dengan alternatif dan risikonya pada [phase-2-2-0-stage3-impact-analysis.md](./phase-2-2-0-stage3-impact-analysis.md).
