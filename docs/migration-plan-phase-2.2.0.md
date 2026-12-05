# Staged Alembic Migration Plan — Phase 2.2.0
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

| Atribut Dokumen | Keterangan |
| :--- | :--- |
| **Versi** | `1.0` (Phase 2.2.0 — Tahap 3: Rencana Migrasi Bertahap Alembic) |
| **Tanggal** | 2026-12-02 |
| **Status Dokumen** | Rancangan Awal Tahap 3 (`PROPOSED`) — **Belum Ada File Migrasi Dibuat/Dijalankan** |
| **Dokumen Acuan** | [Business Rules](./business-rules.md) · [Data Model Design](./data-model-design-phase-2.2.0.md) · [Impact Analysis](./phase-2-2-0-stage3-impact-analysis.md) |
| **Head Alembic Aktual** | `47c83f604605` ([47c83f604605_add_refresh_token_rotation_history.py](../alembic/versions/47c83f604605_add_refresh_token_rotation_history.py)) |

---

## 1. Prinsip Migrasi Aman & Kondisi Basis Database

### 1.1 Fakta Basis Database Saat Ini (`[Implemented]`)
Rencana migrasi **tidak mengasumsikan database kosong**. Kondisi aktual berdasarkan 5 revisi Alembic linear (`25c9063f2f1b` → `6f2a29f6135a` → `59f289631b3a` → `6532c4c898fc` → `47c83f604605`) dan audit Tahap 1 pada `db_pengaduan_aspirasi`:
- **Tabel aktif yang sudah berisi data operasional/seed:**
  - `pengguna` (`3` akun seed: `koordinator`, `anggota`, `mahasiswa`), `profil_pengurus` (`2` baris), `kategori` (`6` baris awal), `roles` (`3` baris), `permissions` (`12` baris), `role_permissions` (`15` baris).
- **Tabel skema siap pakai (`0` baris pada baseline):** `aspirasi`, `lampiran`, `survei_kepuasan`, `prediksi_ml`, `riwayat_validasi_klasifikasi`, `riwayat_status`, `riwayat_penugasan`, `audiensi`, `audiensi_aspirasi`, `rekomendasi_isu`, `riwayat_ekspor`, `agenda_parlemen`.
- **Konfigurasi Alembic Aktual ([alembic/env.py](../alembic/env.py#L49-L85)):**
  - Memanggil `register_all_models()` dari [app/models/registry.py](../app/models/registry.py) sehingga setiap modul baru (mis. `app/modules/master/models.py`) **wajib** didaftarkan pada `MODEL_MODULES` sebelum menjalankan `alembic revision` / `alembic check`.
  - Menggunakan `compare_type=True` dan listener UTC `+00:00` (`register_mysql_utc_listener`), sehingga tipe kolom dan `server_default` pada skrip migrasi wajib cocok persis dengan model ORM agar `alembic check` lulus tanpa drift.

### 1.2 Prinsip Utama Migrasi Bertahap
1. **Expand-and-Contract (Non-Destruktif):** Tidak ada perintah `DROP TABLE` maupun `DROP COLUMN` terhadap kolom lama (`aspirasi.kampus`, `fakultas`, `prodi`, `unit_tujuan`, `is_rahasia`) pada gelombang migrasi Phase 2.2.0 agar `0` regresi terhadap 13 operasi OpenAPI aktif dan test baseline.
2. **Pecah Menjadi Migrasi Kecil & Atomik:** Menghindari 1 migrasi monolitik yang mencampur pembuatan tabel master, alter ENUM `pengguna`, data-migration RBAC, dan alter 10+ kolom `aspirasi` sekaligus (mengingat di MySQL 8 setiap pernyataan DDL memicu **implicit commit**, sehingga kegagalan di tengah skrip besar meninggalkan skema setengah jalan!).
3. **Nol Seeding Data Operasional UMS (`DECIDED`):** Tabel `fakultas`, `program_studi`, dan `lokasi_kejadian` dibuat dalam kondisi **kosong** untuk diisi langsung oleh **Ketua Komisi I (`koordinator`)** melalui fitur master data. Migrasi data hanya dijalankan untuk metadata sistem RBAC (`roles`, `permissions`, `role_permissions`) secara idempoten.
4. **Uji Wajib pada Database Testing Terisolasi Lebih Dulu:** Setiap skrip migrasi pada Tahap 4 wajib diuji `upgrade head` → `alembic check` → `downgrade` → `upgrade head` pada `db_pengaduan_aspirasi_pytest` (dijaga `test/db_guard.py`) sebelum pernah menyentuh `db_pengaduan_aspirasi`.

---

## 2. Evaluasi Kritis Urutan & Dependensi Migrasi (`M-01` s.d. `M-05`)

> [!IMPORTANT]
> **Hasil Evaluasi Kritis Rencana 5 Migrasi (`M-01` s.d. `M-05` — Tetap `PROPOSED`):**
> Berdasarkan struktur aktual ORM dan aturan MySQL 8, pemecahan menjadi **4 migrasi inti (`M-01`–`M-04`) + 1 migrasi tergerbang opsional (`M-05`)** merupakan urutan paling aman:
> 1. **Mengapa `M-01` mendahului `M-02`, `M-03`, `M-04`:** `M-01` adalah DDL murni (membuat 3 tabel baru tanpa menyentuh tabel aktif mana pun), sehingga memiliki risiko kegagalan dan penguncian paling rendah sekaligus menyiapkan target FK bagi `M-03` (`profil_mahasiswa`) dan `M-04` (`aspirasi`) serta domain bagi permission `master.*` di `M-02`.
> 2. **Mengapa `master.unit_tujuan.manage` dipindahkan keluar dari `M-02` ke `M-05`:** Pada evaluasi kritis struktur RBAC, memasukkan `master.unit_tujuan.manage` di `M-02` sementara tabel `unit_tujuan` masih berstatus `PROPOSED` akan menciptakan *orphan permission* tanpa fitur/tabel. Oleh sebab itu, `M-02` hanya mendaftarkan 4 permission master aktif (`fakultas`, `prodi`, `lokasi`, `kategori`), sedangkan `master.unit_tujuan.manage` digabung atomik ke dalam **`M-05` (Gated)**.
> 3. **Evaluasi Pemisahan `M-04` (`aspirasi` vs `prediksi_ml`):** Karena MySQL 8 melakukan *implicit commit* per DDL, menambahkan 3 kolom opsional `prediksi_ml` di akhir `M-04` tetap berisiko rendah (tabel `prediksi_ml` kosong dan 0 FK baru). Namun, jika saat Tahap 4 pemilik proyek memutuskan menunda kolom observability retry `prediksi_ml`, kolom tersebut dapat dilepas bersih menjadi migrasi terpisah **`M-04b`** tanpa mengubah `M-04` (`aspirasi`).
> 4. **Evaluasi `M-05` (`unit_tujuan`):** Tetap ditahan (*gated*) dan **tidak** dibuat file migrasinya di gelombang awal Tahap 4 sampai struktur `unit_tujuan` (`P-03`) & daftar routing (`O-02`) disepakati.

```mermaid
flowchart LR
    H["Head Aktual: 47c83f604605 (20 Tabel)"] --> M1["M-01: add_master_data_tables (fakultas, program_studi, lokasi_kejadian)"]
    M1 --> M2["M-02: add_super_admin_role_and_master_permissions (pengguna ENUM + RBAC)"]
    M2 --> M3["M-03: add_profil_mahasiswa_table (1:1 pengguna + FK master)"]
    M3 --> M4["M-04: evolve_aspirasi_and_ml_for_phase_2_2_0 (aspirasi)"]
    M4 --> M4b["M-04b (1a2b3c4d5e05): transfer_master_permissions_to_koordinator (RBAC data migration)"]
    M4b -. "Gated / PROPOSED (Menunggu P-03 & O-02)" .-> M5["M-05: add_unit_tujuan_master_and_fks (unit_tujuan + FK opsional)"]
```

---

## 3. Spesifikasi Rinci Setiap Migrasi `[Target — PROPOSED]`

### 3.1 Migrasi `M-01` — `add_master_data_tables`
- **Tujuan:** Menyediakan 3 tabel master data dinamis (`fakultas`, `program_studi`, `lokasi_kejadian`) untuk diisi & dikelola oleh Ketua Komisi I (`koordinator`) melalui permission `master.*.manage`.
- **Down Revision:** `47c83f604605` *(head aktual)*.
- **Tabel Dibuat:**
  1. `fakultas`: `id INT UNSIGNED PK AI`, `kode VARCHAR(20) NULL (uq_fakultas_kode)`, `nama VARCHAR(150) NOT NULL (uq_fakultas_nama)`, `is_active BOOLEAN DEFAULT 1`, `created_at`, `updated_at`, `deleted_at`; `idx_fakultas_active (is_active, deleted_at)`.
  2. `program_studi`: `id INT UNSIGNED PK AI`, `fakultas_id INT UNSIGNED NOT NULL (fk_prodi_fakultas -> fakultas.id RESTRICT/CASCADE)`, `kode VARCHAR(20) NULL (uq_prodi_kode)`, `nama VARCHAR(150) NOT NULL`, `jenjang VARCHAR(20) NOT NULL DEFAULT ''`, `is_active BOOLEAN DEFAULT 1`, `created_at`, `updated_at`, `deleted_at`; `uq_prodi_fakultas_nama_jenjang (fakultas_id, nama, jenjang)`; `idx_prodi_fakultas_active (fakultas_id, is_active, deleted_at)`.
  3. `lokasi_kejadian`: `id INT UNSIGNED PK AI`, `nama_gedung VARCHAR(120) NOT NULL`, `lantai VARCHAR(50) NOT NULL DEFAULT ''`, `keterangan VARCHAR(255) NULL`, `is_active BOOLEAN DEFAULT 1`, `created_at`, `updated_at`, `deleted_at`; `uq_lokasi_gedung_lantai (nama_gedung, lantai)`; `idx_lokasi_active (is_active, deleted_at, nama_gedung)`.
- **Kolom Dihapus/Diubah:** Tidak ada.
- **Urutan Dependency Internal:** Buat `fakultas` terlebih dahulu sebelum `program_studi` (karena FK `fk_prodi_fakultas`). `lokasi_kejadian` independen.
- **Dampak FK & Data Lama:** `0` dampak terhadap 20 tabel aktif dan seluruh data lama (`pengguna`, `kategori`, `roles`, dll.). Tidak menyisipkan data operasional (tabel mulai kosong).
- **Strategi Nullable/Default:** `jenjang` dan `lantai` memakai `NOT NULL DEFAULT ''` agar `UNIQUE` MySQL 8 efektif mencegah duplikasi baris tanpa celah `NULL != NULL`; `kode` dan `keterangan` nullable; `is_active` default `1`.
- **Risiko Kegagalan:** Sangat rendah (pure `CREATE TABLE`). Risiko utama hanya tabrakan nama constraint/tabel jika pernah ada tabel manual liar di DB target.
- **Strategi Rollback (`downgrade`):** Hapus dalam urutan terbalik untuk menghindari MySQL Error 3730/1553: `op.drop_table('lokasi_kejadian')` → `op.drop_table('program_studi')` → `op.drop_table('fakultas')`.
- **Validasi Setelah Migrasi:** Verifikasi keberadaan 3 tabel (`InnoDB`, `utf8mb4_unicode_ci`), FK `fk_prodi_fakultas`, 4 unique constraints, 3 indexes, dan `0` baris pada ketiga tabel.

---

### 3.2 Migrasi `M-02` — `add_super_admin_role_and_master_permissions`
- **Tujuan:** Menambahkan peran ke-4 `super_admin` pada ENUM `pengguna.peran` dan mendaftarkan metadata RBAC (`roles`, `permissions`, `role_permissions`) secara idempoten dengan pemisahan tugas bersih dari Komisi I (`D-08`, `D-11`).
- **Down Revision:** `M-01`.
- **Tabel Diubah:**
  1. `pengguna` (DDL): `ALTER COLUMN peran` dari `ENUM('mahasiswa', 'anggota', 'koordinator')` menjadi `ENUM('mahasiswa', 'anggota', 'koordinator', 'super_admin')` (`NOT NULL`, `server_default=text("'mahasiswa'")`).
     - **Optimasi MySQL 8:** Nilai `'super_admin'` **wajib ditambahkan di posisi paling akhir** daftar ENUM agar InnoDB mengeksekusinya sebagai perubahan metadata cepat tanpa *table rebuild*.
  2. `roles` (Data Migration Idempoten): Insert baris `kode='super_admin'`, `nama='Admin Super'`, `is_active=True` bila belum ada.
  3. `permissions` (Data Migration Idempoten): Insert 4 permission granular master data bila belum ada (`PROPOSED` preferensi awal pengguna):
     - `master.fakultas.manage` (modul `master`)
     - `master.prodi.manage` (modul `master`)
     - `master.lokasi.manage` (modul `master`)
     - `master.kategori.manage` (modul `master`)
     *(Catatan: `user.manage` sudah ada sejak revisi `59f289631b3a` sehingga tidak dibuat ulang; deskripsinya boleh diperbarui tanpa mengubah `kode` atau `id`. Permission `master.unit_tujuan.manage` ditahan di `M-05`.)*
  4. `role_permissions` (Data Migration Idempoten): Insert tepat **5 mapping** untuk `super_admin`: `user.manage` + 4 permission `master.*.manage` (jika pasangan `(role_id, permission_id)` belum ada).
- **Kolom Dihapus:** Tidak ada.
- **Urutan Dependency:** Membutuhkan tabel `pengguna`, `roles`, `permissions`, `role_permissions` yang sudah ada sejak revisi `59f289631b3a`.
- **Dampak FK & Data Lama:**
  - `3` akun lama di `pengguna`, `3` role lama, `12` permission lama, dan `15` mapping lama (`koordinator`, `anggota`, `mahasiswa`) **100% tidak berubah**.
  - `user.manage` kini terpetakan eksklusif ke `super_admin` (bukan ke `koordinator`/`anggota`/`mahasiswa`).
  - Tidak otomatis membuat akun `super_admin` dengan password hardcoded di migrasi! Akun `super_admin` dibuat melalui CLI/seeder ber-env di dev/test atau skrip bootstrap terproteksi di production.
- **Strategi Nullable/Default:** `pengguna.peran` tetap `NOT NULL DEFAULT 'mahasiswa'` (aman bagi registrasi mahasiswa).
- **Risiko Kegagalan & Mitigasi:**
  1. *Duplicate entry* pada `roles`/`permissions`/`role_permissions` jika DB pernah di-seed sebagian → **Mitigasi:** selalu lakukan `SELECT` cek keberadaan sebelum `INSERT` (jangan `bulk_insert` buta).
  2. *Rollback gagal/korupsi data* jika sudah ada baris `pengguna` dengan `peran = 'super_admin'` saat `downgrade()` mencoba mempersempit ENUM → **Mitigasi wajib:** `downgrade()` harus menjalankan `SELECT COUNT(*) FROM pengguna WHERE peran = 'super_admin'`; jika `> 0`, **gagalkan downgrade secara eksplisit (`raise RuntimeError(...)`)** agar administrator terlebih dahulu menonaktifkan/mengubah peran akun tersebut secara sadar.
- **Strategi Rollback (`downgrade`):**
  1. Pre-check `COUNT(*) FROM pengguna WHERE peran = 'super_admin' == 0` (jika `> 0`, abort!).
  2. Hapus mapping `role_permissions` milik `role.kode = 'super_admin'` saja.
  3. Hapus 4 permission `master.{fakultas,prodi,lokasi,kategori}.manage` dari `permissions`.
  4. Hapus baris `kode = 'super_admin'` dari `roles`.
  5. Kembalikan `pengguna.peran` ke `ENUM('mahasiswa', 'anggota', 'koordinator') NOT NULL DEFAULT 'mahasiswa'`.
- **Validasi Setelah Migrasi:** Cek `SHOW COLUMNS FROM pengguna LIKE 'peran'`, pastikan `roles = 4`, `permissions = 16`, `role_permissions = 20`, dan seluruh endpoint `/api/v1/auth/*` & `/api/v1/users*` tetap berfungsi normal. *(Catatan Gelombang 4.3: pemindahan 4 grant `master.*.manage` dari `super_admin` ke `koordinator` diterapkan secara inkremental & reversibel oleh migrasi `1a2b3c4d5e05_transfer_master_permissions_to_koordinator.py` sehingga setelah head terbaru: `super_admin` memegang `1` permission `user.manage`, `koordinator` memegang `15` permission = `11` operasional + `4` `master.*.manage`, `anggota` tetap `3`, dan `mahasiswa` tetap `1`.)*

---

### 3.3 Migrasi `M-03` — `add_profil_mahasiswa_table`
- **Tujuan:** Menambahkan tabel profil 1:1 `profil_mahasiswa` untuk mendukung **auto-fill identitas** pada Model 3 (*Non-Anonim Dengan Login*) tanpa mencampur data mahasiswa ke `profil_pengurus` atau memperlebar `pengguna` (`D-02`, `GAP-12`).
- **Down Revision:** `M-02` *(bergantung secara FK pada `M-01`: `fakultas`, `program_studi` dan pada `pengguna`)*.
- **Tabel Dibuat:** `profil_mahasiswa`:
  - `pengguna_id INT UNSIGNED PK FK fk_profil_mhs_pengguna -> pengguna.id (ON DELETE CASCADE, ON UPDATE CASCADE)`
  - `fakultas_id INT UNSIGNED NULL FK fk_profil_mhs_fakultas -> fakultas.id (ON DELETE RESTRICT, ON UPDATE CASCADE)`
  - `program_studi_id INT UNSIGNED NULL FK fk_profil_mhs_prodi -> program_studi.id (ON DELETE RESTRICT, ON UPDATE CASCADE)`
  - `nomor_whatsapp VARCHAR(30) NULL`
  - `created_at`, `updated_at`, `deleted_at`
  - Index: `idx_profil_mhs_fakultas_prodi (fakultas_id, program_studi_id)`
- **Kolom Dihapus/Diubah:** Tidak ada perubahan pada `pengguna` maupun `profil_pengurus`.
- **Dampak FK & Data Lama:** `0` dampak pada `pengguna` dan `profil_pengurus` lama. Akun mahasiswa seed (`Dimas Pratama`) tetap sah tanpa wajib memiliki baris di `profil_mahasiswa` (relasi opsional `1:0..1`).
- **Strategi Nullable/Default:** Seluruh atribut data (`fakultas_id`, `program_studi_id`, `nomor_whatsapp`) `NULLABLE` agar tidak memaksa mahasiswa mengisi seluruh profil saat pendaftaran awal.
- **Risiko Kegagalan:** Sangat rendah (pure `CREATE TABLE`). Pastikan `M-01` telah sukses agar target FK `fakultas.id` dan `program_studi.id` tersedia.
- **Strategi Rollback (`downgrade`):** `op.drop_table('profil_mahasiswa')` (langsung drop tabel aman dari Error 1553).
- **Validasi Setelah Migrasi:** Pastikan `profil_mahasiswa` memiliki PK `pengguna_id`, 3 FK (`CASCADE` ke `pengguna`, `RESTRICT` ke `fakultas` & `program_studi`), 1 index komposit, dan `0` perubahan pada `profil_pengurus`.

---

### 3.4 Migrasi `M-04` — `evolve_aspirasi_and_ml_for_phase_2_2_0`
- **Tujuan:** Mengevolusi tabel `aspirasi` agar mendukung formulir tanpa pilihan kategori (`kategori_id NULLABLE`), 3 pilihan lokasi kejadian, tanggal kejadian opsional, asal fakultas/prodi pelapor, kode akses 2 faktor (`Selesai + 30 hari`), visibilitas publik `is_publik`, `ip_pengirim_hash` (retensi 30 hari), serta observability *retry* ringan pada `prediksi_ml` (`PROPOSED`).
- **Down Revision:** `M-03` *(bergantung secara FK pada `M-01`: `fakultas`, `program_studi`, `lokasi_kejadian`)*.
- **Tabel Diubah:**
  1. **`aspirasi` (ALTER + ADD + CHECK + INDEX):**
     - **ALTER:** `kategori_id` diubah dari `INT UNSIGNED NOT NULL` → **`INT UNSIGNED NULL`** (tetap mempertahankan `fk_aspirasi_kategori -> kategori.id RESTRICT/CASCADE`).
     - **ADD Columns (10 kolom baru):**
       - `lokasi_id INT UNSIGNED NULL` + `FK fk_aspirasi_lokasi -> lokasi_kejadian.id (ON DELETE RESTRICT, ON UPDATE CASCADE)`
       - `lokasi_lainnya VARCHAR(200) NULL`
       - `tanggal_kejadian DATE NULL`
       - `fakultas_id INT UNSIGNED NULL` + `FK fk_aspirasi_fakultas -> fakultas.id (ON DELETE RESTRICT, ON UPDATE CASCADE)`
       - `program_studi_id INT UNSIGNED NULL` + `FK fk_aspirasi_prodi -> program_studi.id (ON DELETE RESTRICT, ON UPDATE CASCADE)`
       - `kode_akses_hash CHAR(64) NULL` *(atau `VARCHAR(255) NULL` sesuai konfirmasi final `P-03`)*
       - `kode_akses_expires_at DATETIME NULL`
       - `is_publik BOOLEAN NOT NULL server_default=text("0")`
       - `alasan_pembatasan_publik VARCHAR(255) NULL`
       - `ip_pengirim_hash CHAR(64) NULL`
     - **ADD CHECK Constraint (`PROPOSED`):**
       - `chk_aspirasi_lokasi_eksklusif`: `NOT (lokasi_id IS NOT NULL AND lokasi_lainnya IS NOT NULL)`
     - **ADD Indexes (6 indeks baru):**
       - `idx_aspirasi_publik_created (is_publik, deleted_at, created_at)`
       - `idx_aspirasi_pelapor_created (pelapor_id, deleted_at, created_at)`
       - `idx_aspirasi_ip_hash_created (ip_pengirim_hash, created_at)`
       - `idx_aspirasi_kode_akses_exp (kode_akses_expires_at)`
       - `idx_aspirasi_lokasi (lokasi_id)`
       - `idx_aspirasi_fakultas_prodi (fakultas_id, program_studi_id)`
  2. **`prediksi_ml` (ADD 3 kolom observability retry — `PROPOSED`, dapat dipisah ke `M-04b` bila ditunda):**
     - `percobaan_inferensi TINYINT UNSIGNED NOT NULL server_default=text("1")`
     - `terakhir_dicoba_pada DATETIME NULL`
     - `pesan_error_ringkas VARCHAR(255) NULL`
- **Kolom Dihapus:** **Tidak ada** (`kampus`, `fakultas`, `prodi`, `unit_tujuan`, `is_rahasia` dipertahankan dulu sesuai *Expand-and-Contract*).
- **Dampak FK & Data Lama:**
  - Pada baseline saat ini `aspirasi = 0` baris dan `prediksi_ml = 0` baris sehingga DDL berlangsung instan.
  - Apabila suatu environment sudah memiliki baris lama pada `aspirasi`: seluruh kolom baru berstatus `NULLABLE` kecuali `is_publik` yang memakai `server_default=0` (*privacy by default* — baris lama otomatis tertutup dari portal publik sampai dikurasi!), sehingga 100% aman bagi data lama.
- **Risiko Kegagalan & Mitigasi MySQL 8:**
  1. **Implicit commit DDL MySQL:** Jika pernyataan ke-5 gagal, 4 perubahan sebelumnya sudah ter-commit. **Mitigasi:** uji tuntas pada `db_pengaduan_aspirasi_pytest` dan satukan operasi per tabel dengan `op.batch_alter_table` / urutan DDL deterministik.
  2. **Rollback `kategori_id NULL -> NOT NULL` gagal bila ada baris `kategori_id IS NULL`:** **Mitigasi wajib:** `downgrade()` harus mengecek `SELECT COUNT(*) FROM aspirasi WHERE kategori_id IS NULL`; jika `> 0`, abort dengan error eksplisit (jangan pernah mengarang kategori dummy saat rollback!).
  3. **MySQL Error 1553 / 1091 saat drop kolom ber-FK atau CHECK constraint:** **Mitigasi wajib:** pada `downgrade()`, ikuti urutan ketat:
     1. Pre-check `COUNT(*) FROM aspirasi WHERE kategori_id IS NULL == 0`.
     2. Drop 3 kolom observability pada `prediksi_ml`.
     3. Drop **3 Foreign Key** terlebih dahulu (`fk_aspirasi_lokasi`, `fk_aspirasi_fakultas`, `fk_aspirasi_prodi`).
     4. Drop **CHECK constraint** (`op.drop_constraint('chk_aspirasi_lokasi_eksklusif', 'aspirasi', type_='check')`).
     5. Drop **6 indeks baru** pada `aspirasi`.
     6. Drop **10 kolom baru** pada `aspirasi`.
     7. Kembalikan `aspirasi.kategori_id` ke `INT UNSIGNED NOT NULL`.
  4. **Drift tipe di `alembic check` (`compare_type=True`):** Pastikan tipe `CHAR(64)` vs `String(64)` dan `DateTime(timezone=True)` ditulis identik di ORM dan migrasi (di MySQL, `DateTime(timezone=True)` dipetakan ke `DATETIME` sehingga verifikasi `alembic check` wajib lolos dengan exit code `0`).
- **Validasi Setelah Migrasi:** Uji INSERT `aspirasi` dengan `kategori_id = NULL` (harus sukses), uji INSERT dengan `lokasi_id` dan `lokasi_lainnya` terisi bersamaan (harus ditolak MySQL `Check constraint 'chk_aspirasi_lokasi_eksklusif' is violated`), uji default `is_publik = 0`, dan pastikan `prediksi_ml` tetap memiliki `0` kolom confidence.

---

### 3.5 Migrasi `M-05` *(Gated / `PROPOSED`)* — `add_unit_tujuan_master_and_fks`
- **Status:** **DITAHAN (*GATED*)** — **hanya** dibuat dan dijalankan apabila pemilik proyek menyetujui normalisasi `unit_tujuan` (`P-03`) dan menyepakati kebijakan routing unit tujuan (`O-02`).
- **Tujuan:** Membuat tabel master `unit_tujuan`, mendaftarkan permission `master.unit_tujuan.manage` (pemegang role ditetapkan bersama keputusan `O-02`), serta menambahkan kolom FK nullable bertahap (`Expand-and-Contract`) di tabel operasional dan ML.
- **Down Revision:** `1a2b3c4d5e05` *(head pasca Gelombang 4.3)*.
- **Tabel Dibuat & Diubah:**
  1. `CREATE TABLE unit_tujuan` (`id`, `kode UK NULL`, `nama UK NOT NULL`, `deskripsi TEXT NULL`, `is_active BOOL DEFAULT 1`, `TimestampMixin`, `SoftDeleteMixin`, `idx_unit_tujuan_active`).
  2. Data migration idempoten RBAC: tambah `master.unit_tujuan.manage` ke `permissions` dan petakan sesuai keputusan pengelola `O-02` di `role_permissions`.
  3. Tambah kolom FK `NULLABLE` (`ON DELETE RESTRICT, ON UPDATE CASCADE`):
     - `aspirasi.unit_tujuan_id` + `idx_aspirasi_unit_tujuan`
     - `prediksi_ml.prediksi_unit_tujuan_id`
     - `riwayat_validasi_klasifikasi.awal_unit_tujuan_id` & `final_unit_tujuan_id`
     *(Kolom string lama `unit_tujuan`, `prediksi_unit_tujuan`, `awal_unit_tujuan`, `final_unit_tujuan` tetap dipertahankan sementara untuk kompatibilitas mundur.)*
- **Strategi Rollback (`downgrade`):** Drop 4 FK & indeks pada tabel anak → drop 4 kolom FK → hapus mapping & permission `master.unit_tujuan.manage` → `op.drop_table('unit_tujuan')`.

---

## 4. Strategi Migrasi Data, Non-Seeding & Pembaruan Registry

| Komponen | Kebijakan Tahap 4 (Saat Implementasi Disetujui) |
| :--- | :--- |
| **Data Master Operasional (`fakultas`, `program_studi`, `lokasi_kejadian`)** | **0 baris di migrasi dan `seed.py` operasional** (`DECIDED`). Ketua Komisi I (`koordinator`) mengisi data resmi melalui API/dashboard master data. |
| **Data Fixture Pengujian (`test/`)** | Fixture pytest terisolasi (`db_pengaduan_aspirasi_pytest`) diperbolehkan menyisipkan data realistis UMS sementara untuk menguji cascading prodi, 3 pilihan lokasi, dan auto-fill profil mahasiswa. |
| **Data RBAC (`roles`, `permissions`, `role_permissions`)** | Disisipkan idempoten oleh `M-02` (agar environment production yang tidak boleh menjalankan `seed.py` tetap memiliki role `super_admin` & permission lengkap pasca `alembic upgrade head`, identik dengan pola `59f289631b3a`) dan disinkronkan pada [app/modules/rbac/policies.py](../app/modules/rbac/policies.py) & [app/models/seed.py](../app/models/seed.py). |
| **Bootstrap Akun `super_admin`** | Di lingkungan dev/test: opsional via `SEED_SUPER_ADMIN_*` di `.env` (dengan syarat panjang password ≥ 8 & blokir production). Di lingkungan production: dibuat lewat skrip CLI admin terproteksi interaktif, **bukan** lewat migrasi Alembic. |
| **Registrasi Model ORM (`app/models/registry.py`)** | Tambahkan modul baru (mis. `"app.modules.master.models"`) di posisi teratas `MODEL_MODULES` (sebelum `users` dan `aspirations`) agar seluruh relasi FK & string-based `relationship()` teregistrasi bebas circular import (teruji via `test_standalone_model_and_policy_imports_have_no_circular_import`). |

---

## 5. Ringkasan Risiko & Mitigasi Migrasi

| ID | Risiko | Dampak | Mitigasi Wajib |
| :---: | :--- | :---: | :--- |
| **R-MIG-01** | Kegagalan di tengah DDL MySQL 8 (implicit commit meninggalkan skema parsial) | Tinggi | Pecah menjadi 4 migrasi kecil (`M-01`–`M-04`); wajib dry-run `upgrade` + `downgrade` + `upgrade` di `db_pengaduan_aspirasi_pytest` sebelum DB dev/prod; backup `mysqldump` wajib sebelum menjalankan di DB non-test. |
| **R-MIG-02** | Error 1553 MySQL saat `downgrade()` menghapus indeks yang menopang FK | Sedang | Drop seluruh FK constraint lebih dulu sebelum drop CHECK constraint, indeks, dan kolom (`M-04`, `M-05`). |
| **R-MIG-03** | Korupsi data saat `downgrade()` `M-02` (shrink ENUM `peran`) atau `M-04` (`kategori_id` kembali `NOT NULL`) | Tinggi | Pasang pre-check guard `COUNT(*) == 0` di awal `downgrade()`; gagalkan eksplisit (`RuntimeError`) bila sudah ada baris `super_admin` atau `kategori_id IS NULL`. |
| **R-MIG-04** | Drift tipe antara ORM SQLAlchemy dan DDL Alembic (`alembic check` gagal) | Sedang | Samakan persis `CHAR(64)` / `VARCHAR`, `INTEGER(unsigned=True)`, `TINYINT(unsigned=True)`, dan `server_default=sa.text(...)`; jalankan `python -m alembic check` di CI & suite pytest. |
| **R-MIG-05** | Test baseline `test_database_schema.py`, `test_foundation_stabilization.py`, `test_initial_seeding.py` gagal karena jumlah tabel (`20 -> 24`) & grant `user.manage` berubah | Sedang | Perbarui asersi tabel/role/grant secara terukur pada Tahap 4 bersamaan dengan penambahan test baru tanpa menghapus cakupan keamanan test lama. |

---

## 6. Checklist Validasi Pasca-Migrasi (Untuk Eksekusi Tahap 4)

Saat Tahap 4 disetujui dan dijalankan terhadap database testing terisolasi (`db_pengaduan_aspirasi_pytest`) terlebih dahulu:
1. [ ] `alembic heads` menunjukkan tepat 1 linear head tanpa cabang ganda (*multiple heads*).
2. [ ] `alembic upgrade head` berhasil bersih dari baseline `47c83f604605` (dan juga dari database kosong `base -> head`).
3. [ ] `alembic check` mengembalikan exit code `0` (`No new upgrade operations detected`).
4. [ ] Uji rollback bertahap `alembic downgrade 47c83f604605` berhasil bersih (`0` error MySQL 1553/3730), lalu `alembic upgrade head` kembali bersih.
5. [ ] Uji negatif rollback: guard menolak `downgrade` `M-02` saat ada user `super_admin`, dan menolak `downgrade` `M-04` saat ada aspirasi `kategori_id IS NULL`.
6. [ ] Verifikasi `INFORMATION_SCHEMA`: seluruh tabel baru memakai `InnoDB` & `utf8mb4_unicode_ci`, semua FK (`RESTRICT`/`CASCADE`), `UNIQUE`, `INDEX`, dan `CHECK chk_aspirasi_lokasi_eksklusif` aktif di MySQL 8.
7. [ ] Verifikasi non-seeding: tabel `fakultas`, `program_studi`, `lokasi_kejadian` berisi `0` baris pasca migrasi; `roles = 4`, `permissions = 16`, `role_permissions = 20`; 3 role lama & 15 mapping lama tetap utuh.
8. [ ] Eksekusi penuh `pytest -v` pada `db_pengaduan_aspirasi_pytest`: seluruh baseline test + test migrasi/skema baru lulus 100%, serta `db_pengaduan_aspirasi` dev tetap `0` mutasi selama testing.
