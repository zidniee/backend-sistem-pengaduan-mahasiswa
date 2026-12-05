# Impact & Compatibility Analysis — Phase 2.2.0 Stage 3
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

| Atribut Dokumen | Keterangan |
| :--- | :--- |
| **Versi** | `1.0` (Phase 2.2.0 — Tahap 3: Analisis Dampak, Kompatibilitas & Keputusan `PROPOSED`/`OPEN`) |
| **Tanggal** | 2026-12-02 |
| **Status Dokumen** | Analisis Teknis Tahap 3 — Read-Only, Tanpa Perubahan Kode/DB/API Aktif |
| **Dokumen Acuan** | [Business Rules](./business-rules.md) · [Data Model Design](./data-model-design-phase-2.2.0.md) · [Migration Plan](./migration-plan-phase-2.2.0.md) · [API Contract](./api-contract.md) |
| **Baseline Kompatibilitas** | Commit `1568567` · `11` path / `13` operasi OpenAPI aktif · `20` tabel ORM · `66/66` test lulus |

---

## 1. Matriks Dampak terhadap Modul, API & Frontend

Matriks berikut membedakan secara tegas kondisi **`[Implemented]`** (aktual berjalan di source code saat ini) terhadap rancangan **`[Target — Tahap 3/4]`** (belum diimplementasikan):

| Area / Modul | Implementasi Aktual | Perubahan Dibutuhkan `[Target — Tahap 4]` | Dampak terhadap Modul Berjalan | Ketergantungan Antarperubahan |
| :--- | :--- | :--- | :--- | :--- |
| **1. `auth`** | **`[Implemented]`** — Login, refresh rotation + reuse detection, `/me`, logout (`4` endpoint aktif, HttpOnly cookie + CSRF). `AuthService.serialize_user()` membaca `profil_pengurus`. | Tambah helper dependency opsional `OptionalCurrentUser` (dengan verifikasi CSRF bila cookie sesi hadir) untuk `POST /api/v1/public/aspirations` (Model 1b & Model 3); opsional muat `profil_mahasiswa` di `AuthService.serialize_user()` agar `fakultas`/`prodi` terisi untuk akun mahasiswa. | **0 breaking change** terhadap 4 endpoint `/api/v1/auth/*` dan kontrak `AuthUserResponse`. | Bergantung pada `M-03` (`profil_mahasiswa`) dan `M-02` (`super_admin` di `ROLE_LABELS`). |
| **2. `users`** | **`[Implemented]`** — `6` endpoint `/api/v1/users*` dilindungi `user.manage` + CSRF; `PeranPengguna` 3 role; `_STAFF_ROLES = {koordinator, anggota}`; `_ensure_no_role_escalation()` memakai subset murni. | Tambah `PeranPengguna.SUPER_ADMIN`, `ROLE_LABELS`, model `ProfilMahasiswa`; perbarui `_ensure_no_role_escalation()` agar `super_admin` (`user.manage`) bisa mengelola role `koordinator`/`anggota` tanpa diberi izin operasional Komisi I; pertahankan `_STAFF_ROLES` agar `super_admin` & `mahasiswa` tidak diberi `profil_pengurus`. | **Dampak kritis terdeteksi:** tanpa pembaruan `_ensure_no_role_escalation()`, `super_admin` akan gagal `403` saat membuat `koordinator`/`anggota`. Kontrak 6 endpoint `/api/v1/users*` tetap kompatibel penuh. | Bergantung pada `M-02` & `M-03`. |
| **3. `rbac`** | **`[Implemented]`** — `4` role, `16` permission, `20` mapping live DB (`super_admin` ← `user.manage`; `koordinator` ← `11` operasional + `4` `master.{fakultas,prodi,lokasi,kategori}.manage`; `anggota` ← `3`; `mahasiswa` ← `1`); `RbacService` fail-closed & `ensure_case_access` (BOLA PIC). | Pemindahan 4 grant `master.*.manage` dari `super_admin` ke `koordinator` via migrasi data `1a2b3c4d5e05` + penegakan berbasis permission (`require_permissions(...)`) di router master data. `super_admin` tetap terpisah (tanpa izin operasional Komisi I dan tanpa otomatis mengelola master data formulir). | `anggota` (3 izin) dan `mahasiswa` (1 izin) tidak berubah; `koordinator` mengelola master data formulir berdasarkan permission granular. `RbacService` & `RbacRepository` tidak perlu ubah arsitektur. | Bergantung pada `1a2b3c4d5e02` & `1a2b3c4d5e05` (dan `M-05` bila `unit_tujuan` disetujui). |
| **4. `aspirations` & `master`** | **`[Implemented — 4.1 s.d. 4.3]`** — Model master (`app/modules/master/models.py`), `Aspirasi` (`kategori_id NULLABLE`, 3 model submit, track 2FA, `/my/aspirations`, feed publik `is_publik`), public meta read (`/meta/*`), serta CRUD master data formulir (`/admin/meta/*`) untuk Ketua Komisi I (`master.*.manage`). | Melanjutkan gelombang berikutnya (survei terverifikasi, intake/workflow Komisi I, integrasi ML). | **0 breaking change** terhadap `GET /api/v1/meta/categories` (`CategoryRepository.list_active()` & `CategoryListResponse` tidak berubah). | Bergantung pada `M-01`–`M-04`, `1a2b3c4d5e05`, dan `core`. |
| **5. `classification`** | **`[Implemented]` skema saja** — ORM `PrediksiML` (0 kolom confidence) & `RiwayatValidasiKlasifikasi` ada; `repository/router/schemas` masih 0 byte; folder `ml/` kosong; `config.py` menunjuk `models/*.joblib`. | Tambah 3 kolom observability retry (`PROPOSED`) di `PrediksiML`; selaraskan path `config.py` (`ml/*.joblib`); bangun layanan inferensi Linear SVM + TF-IDF dengan *graceful degradation* (`status_inferensi='gagal'`), validasi HITL, dan endpoint *retry* reklasifikasi. | Tidak memengaruhi modul aktif (belum ada endpoint classification aktif). | Bergantung pada `M-04` (dan `M-05` bila `unit_tujuan_id` disetujui) serta `aspirations` submit pipeline. |
| **6. `workflow`** | **`[Implemented]` skema saja** — ORM `RiwayatStatus` (`tampil_publik`) & `RiwayatPenugasan` ada; berkas lain 0 byte. | Implementasi transisi 2-enum DB (`StatusVerifikasi` + `StatusAspirasi`); saat status berubah ke `Selesai`, wajib set atomik `selesai_pada = NOW_UTC` & `kode_akses_expires_at = selesai_pada + 30 hari` (reset `NULL` saat *re-open*); pastikan `tampil_publik=true` bersih dari PII/kontak. | **0 perubahan skema** pada `riwayat_status` dan `riwayat_penugasan`. | Bergantung pada `M-04` (`kode_akses_expires_at`, `is_publik`) dan `aspirations`. |
| **7. `advocacy`** | **`[Implemented]` skema saja** — ORM `Audiensi`, `AudiensiAspirasi`, `RekomendasiIsu`, `RiwayatEkspor`, `AgendaParlemen` ada; belum ada router/service. | Gunakan `fakultas_id`/`program_studi_id`/`lokasi_id` (bukan `kampus`) untuk pemetaan isu agregat; pastikan ekspor `standar-kelembagaan` menyensor penuh identitas & kontak sukarela mode anonim (serta evaluasi `is_rahasia` bila diaktifkan). | **0 perubahan skema** pada 5 tabel `advocacy` pada gelombang awal Phase 2.2.0. | Bergantung pada `aspirations` & `workflow` (fase lanjutan pasca Phase 2.2). |
| **8. `dashboard`** | **`[Planned]`** — Berkas `router/schemas/service` 0 byte. | Agregasi KPI dari `aspirasi`, `prediksi_ml`, `riwayat_status`, `profil_pengurus`; dilarang mengekspos PII atau kontak sukarela anonim pada ringkasan/list. | Tidak memengaruhi modul aktif. | Bergantung pada `aspirations`, `classification`, `workflow`. |
| **9. API Aktif (`13` operasi / `11` path)** | **`[Implemented]`** — `/health`, `/api/v1/health`, `4` `/auth/*`, `6` `/users*`, `GET /api/v1/meta/categories`. | **0 breaking change** pada seluruh 13 operasi aktif. Satu-satunya perluasan kompatibel ke belakang: parameter filter `role=super_admin` otomatis diterima di `GET /api/v1/users` & `POST/PUT /api/v1/users*` setelah `PeranPengguna.SUPER_ADMIN` ditambahkan. | **100% backward-compatible** bagi BFF Next.js `/api/v1/auth/*` dan konsumen `/api/v1/meta/categories`. | Terjaga oleh pola *Expand-and-Contract* dan regression tests. |
| **10. API Target (`Bagian C` api-contract.md)** | **`[Planned]`** — Terdokumentasi di [api-contract.md §5](./api-contract.md#5-bagian-c--endpoint-target-planned--kontrak-finalisasi-phase-220). | Implementasi bertahap: publik & admin master meta (`/meta/*`, `/admin/meta/*`), `POST /public/aspirations`, `POST /public/aspirations/track` (`PROPOSED`), `GET /my/aspirations`, `GET /public/aspirations` (`is_publik=true`), survei terverifikasi, dan endpoint dashboard intake/reclassify. | Mengikuti konvensi seragam: payload domain langsung `snake_case` (`OPEN-03` RESOLVED) dan error `{ error, code, details }`. | Bergantung pada penyelesaian `M-01`–`M-04` dan persetujuan `P-01`–`P-05`. |
| **11. Frontend Prototype (`sistem-pengaduan-aspirasi-mahasiswa`)** | **`[Frontend Prototype]`** — Form `/aspirasi/kirim` masih kirim `categoryIndex` & `campusIndex` tanpa CAPTCHA/upload biner; `/aspirasi/lacak` 1 faktor; `/aspirasi/progres` data statis; belum ada UI `/users` & panel master data formulir Ketua Komisi I. | **(Di luar cakupan backend Gelombang 4.3; dicatat untuk fase integrasi frontend):** hapus dropdown kategori & kampus di form kirim, tampilkan 3 model identitas (mode anonim hanya tampilkan Email & WA opsional), tambah 3 pilihan lokasi + tanggal opsional + widget Cloudflare Turnstile + upload `multipart/form-data`, ubah lacak ke 2 faktor (`POST .../track`), tampilkan kode akses 1x dengan peringatan 30 hari, tambah halaman riwayat akun `/my/aspirations` dan panel manajemen master data formulir untuk Ketua Komisi I (`koordinator`). | **0 perubahan frontend pada Gelombang 4.3.** Kontrak BFF Auth proxy `/api/v1/auth/*` tetap 100% kompatibel. | Integrasi frontend bergantung pada selesainya endpoint backend terkait. |

---

## 2. Jaminan Kompatibilitas 13 Operasi Aktif & 66 Baseline Test

### 2.1 Audit Dampak File-per-File pada Test Suite Eksisting (`test/`)
Perubahan skema Tahap 4 **tidak boleh** menghapus cakupan keamanan pada 66 test baseline, namun **3 berkas test** memiliki asersi jumlah/daftar eksplisit yang terdampak langsung oleh penambahan tabel dan role baru:

| Berkas Test Aktual | Asersi Spesifik yang Terdampak di Tahap 4 | Strategi Pemeliharaan Aman di Tahap 4 |
| :--- | :--- | :--- |
| [test/test_database_schema.py](../test/test_database_schema.py#L14-L93) | (1) `EXPECTED_TABLES` mengunci tepat `20` tabel; (2) baris `92` mengunci `PeranPengguna == {"mahasiswa", "anggota", "koordinator"}`; (3) baris `61-63` memeriksa keberadaan kolom `is_rahasia`, `kampus`, `prodi`. | (1) Perluas `EXPECTED_TABLES` (`20 -> 24`, atau `25` bila `M-05` aktif) + tambah asersi FK/CHECK baru; (2) tambah `"super_admin"` ke asersi `PeranPengguna`; (3) kolom `is_rahasia`, `kampus`, `prodi` **tetap lulus** berkat strategi *Expand-and-Contract*; tambah uji redaksi `Base.__repr__()` untuk `kode_akses_hash` & `ip_pengirim_hash`. |
| [test/test_foundation_stabilization.py](../test/test_foundation_stabilization.py#L33-L77) | (1) Baris `69` mengunci `len(tables) == 20`; (2) baris `44` mengunci `len(app.openapi()['paths']) == 11`. | (1) Perbarui hitungan tabel metadata sesuai migrasi baru + tambahkan standalone import check untuk `app.modules.master.models` agar jaminan bebas circular import tetap berlaku; (2) perbarui ekspektasi jumlah path OpenAPI setiap kali router baru didaftarkan. |
| [test/test_initial_seeding.py](../test/test_initial_seeding.py#L130-L140) | Baris `138-139` mengunci `user.manage` memiliki **`0` grant** pada `role_permissions`. | Perbarui asersi menjadi: `user.manage` **hanya** diberikan kepada `super_admin` dan **tetap `0` grant** untuk `koordinator`, `anggota`, serta `mahasiswa`. Pastikan tabel `fakultas`, `program_studi`, `lokasi_kejadian` tetap `0` baris pasca `run_initial_seed()`. |
| [test/test_user_management.py](../test/test_user_management.py) | Helper `_temporary_user_manage_grant("koordinator")` menguji guard anti-eskalasi, anti-self-demote, dan `LAST_ADMIN_PROTECTED`. | Pertahankan seluruh test lama tetap lulus (aktor non-`super_admin` tetap tunduk pada subset rule), dan tambahkan test baru bahwa `super_admin` dapat membuat/mengelola `koordinator` & `anggota`, sementara `koordinator` tetap ditolak eskalasi ke `super_admin`. |
| [test/test_rbac_authorization.py](../test/test_rbac_authorization.py), [test/test_meta_categories.py](../test/test_meta_categories.py), `test_auth*` | Menguji auth cookie, refresh rotation, RBAC live DB, dan `GET /api/v1/meta/categories`. | **0 regresi** karena 13 operasi aktif, `roles` lama, dan tabel `kategori` tidak mengalami perubahan yang memutus kontrak. |

### 2.2 Penguatan Keamanan Core yang Wajib Menyertai Tahap 4
1. **[app/models/base.py](../app/models/base.py#L49):** Perluas `sensitive_suffixes` pada `Base.__repr__()` dari `("password", "kata_sandi", "token_hash")` agar juga menyaring `_hash`, `kode_akses`, `email_pelapor`, dan `whatsapp_pelapor`.
2. **[app/core/logging.py](../app/core/logging.py#L17-L53):** Perluas `_SENSITIVE_KEY_TERMS` dengan `"kode_akses"`, `"access_code"`, `"captcha_token"`, `"email_pelapor"`, `"ip_pengirim_hash"`, serta pastikan endpoint aspirasi publik tidak membocorkan `client_ip` mentah atau identitas anonim ke JSON logs.
3. **[app/core/config.py](../app/core/config.py) & [app/core/security.py](../app/core/security.py#L121-L167):** Tambahkan konfigurasi `ACCESS_CODE_HASH_SECRET`, `IP_HASH_SECRET`, `CAPTCHA_PROVIDER`, `CAPTCHA_SECRET_KEY`, serta hardening `validate_security_config()` untuk `APP_ENV=production` (`P-05`).

---

## 3. Peta Ketergantungan Implementasi Tahap 4 & Risiko Integrasi

### 3.1 Urutan Implementasi Aman Tahap 4 `[Target]`

```mermaid
flowchart TD
    S0["Persetujuan Eksplisit Tahap 3 + Keputusan Item Kritis P-01..P-05"] --> S1["Gelombang 4.1: Model ORM (master, profil_mahasiswa, aspirasi, super_admin) + Migrasi M-01..M-04 + Update Registry & Test Skema"]
    S1 --> S2["Gelombang 4.2: Pembaruan RBAC Policies, _ensure_no_role_escalation(), Redaksi Base.__repr__() & SensitiveDataFilter"]
    S2 --> S3["Gelombang 4.3: API Metadata Publik (/meta/*) & CRUD Master Data Formulir Ketua Komisi I (/admin/meta/* via master.*.manage)"]
    S3 --> S4["Gelombang 4.4: Core Security (CaptchaVerifier Turnstile, HMAC Kode Akses & IP Hash, Redis Prod Hardening)"]
    S4 --> S5["Gelombang 4.5: Pengajuan 3 Model (POST /public/aspirations), Pelacakan 2 Faktor, Riwayat /my/aspirations & Publikasi is_publik"]
    S5 --> S6["Gelombang 4.6: Pipeline Integrasi ML (Linear SVM + Graceful Degradation + Retry) & Workflow Intake/Penutupan Selesai+30h"]
    S6 -. "Opsional jika P-03/O-02 Disetujui" .-> S7["Gelombang 4.7: Migrasi Gated M-05 (unit_tujuan) + Integrasi Frontend"]
```

### 3.2 Matriks Risiko Integrasi Lintas-Komponen

| ID | Risiko Integrasi | Dampak | Mitigasi Teknis |
| :---: | :--- | :---: | :--- |
| **R-INT-01** | **Search Oracle & Kebocoran NIM via Email Mode Anonim:** Karena email UMS berpola `nim@student.ums.ac.id`, mengikutsertakan `email_pelapor` pada pencarian daftar aspirasi akan membocorkan NIM pelapor anonim. | **Kritis** | Kecualikan baris `mode_identitas = 'anonim'` dari pencarian pada `email_pelapor`/`whatsapp_pelapor`/`nama_pelapor`/`nim_pelapor`; pisahkan kontak sukarela hanya pada DTO detail terbatas untuk `koordinator` & `anggota` PIC terkait. |
| **R-INT-02** | **Deadlock Role Provisioning `super_admin`:** `_ensure_no_role_escalation()` menolak `super_admin` membuat `koordinator` bila guard subset tidak disesuaikan. | **Tinggi** | Terapkan aturan delegasi tata kelola eksplisit untuk `super_admin` (`user.manage`) sambil tetap menjaga *separation of duties* & mencegah non-`super_admin` melakukan eskalasi. |
| **R-INT-03** | **Race Condition Nomor Tiket Konkuren:** Dua request publik bersamaan menghasilkan nomor tiket sama bila memakai pola naive `SELECT COUNT(*) + 1`. | **Sedang** | Gunakan mekanisme anti-race (`SELECT ... FOR UPDATE` pada counter tahunan atau retry berbasis `uq_aspirasi_tiket` / sufiks acak; lihat analisis `P-01`). |
| **R-INT-04** | **Divergensi Prototipe Frontend vs Backend:** Frontend saat ini mengirim `categoryIndex` & `campusIndex` tanpa CAPTCHA dan melacak 1 faktor. | **Sedang** | Backend menjadi *single source of truth* (menolak input kategori di `POST /public/aspirations`); sediakan dokumen kontrak API v1.2 yang jelas untuk fase migrasi frontend terpisah. |
| **R-INT-05** | **Fallback Diam-Diam ke In-Memory Rate Limiter di Production:** `REDIS_URL` kosong pada `APP_ENV=production` saat ini tidak ditolak saat startup ([security.py:158-163](../app/core/security.py#L158-L163)). | **Tinggi** | Hardening `validate_security_config()` pada Tahap 4 (`P-05`) agar wajib fail-fast jika `REDIS_URL` kosong di production. |
| **R-INT-06** | **Ketidakcocokan Path Artefak ML:** `config.py` menunjuk `models/*.joblib` sedangkan folder proyek adalah `ml/`. | **Sedang** | Selaraskan default `config.py` ke `ml/*.joblib` pada Tahap 4 (`P-05`) + graceful degradation `status_inferensi='gagal'` bila file belum ada. |

---

## 4. Analisis Mendalam Keputusan `PROPOSED` & `OPEN`

> [!IMPORTANT]
> **Seluruh 8 item berikut (`P-01` s.d. `P-05` dan `O-01` s.d. `O-03`) tetap dipertahankan pada status aslinya (`PROPOSED` / `OPEN`)** mengacu [business-rules.md §11](./business-rules.md#11-daftar-item-yang-masih-berstatus-proposed-dan-open). Tidak ada satu pun status yang dinaikkan secara sepihak menjadi `DECIDED`.

---

### `P-01` — Format Nomor Tiket dan Mekanisme Pembentukannya *(Status: `PROPOSED`)*
1. **Kondisi saat ini:** Keunikan (`uq_aspirasi_tiket`) dan arsip permanen nomor tiket sudah `DECIDED` (`D-06`), dan kolom `aspirasi.kode_pelacakan VARCHAR(30) NOT NULL` sudah `[Implemented]`. Namun format persis `ASP-UMS-YYYY-NNNN` dan cara pembangkitannya masih `PROPOSED`.
2. **Masalah yang perlu diselesaikan:** Format sekuensial murni (`0001`, `0002`, ...) berisiko *race condition* pada transaksi konkuren dan memungkinkan enumerasi volume/nomor tiket (walau akses detail tetap terlindungi kode akses 2 faktor).
3. **Alternatif solusi:**
   - **Alt 1 (`ASP-UMS-YYYY-NNNN` Sekuensial + Counter Terkunci):** Format akrab bagi pengguna/DPM; membutuhkan baris counter tahunan (`SELECT ... FOR UPDATE`) atau retry loop atas `IntegrityError` `uq_aspirasi_tiket`.
   - **Alt 2 (`ASP-UMS-YYYY-XXXXXX` Alfanumerik Acak 6–8 Karakter Base32 tanpa huruf ambigu `0/O/1/I`):** Bebas bottleneck lock counter, anti-enumerasi volume, mudah dibaca manusia, dan tetap muat jauh di bawah `VARCHAR(30)`.
   - **Alt 3 (Hybrid `ASP-UMS-YYYY-NNNN-XX`):** Sekuensial plus 2 karakter acak verifikasi.
4. **Rekomendasi:** Pertahankan panjang kolom `VARCHAR(30)` (sudah cocok untuk ketiga alternatif tanpa perubahan DDL). Secara operasional direkomendasikan **Alt 2** (paling bebas *race condition* dan anti-enumerasi) atau **Alt 1** (bila sekretariat DPM mewajibkan nomor urut tahunan) dengan counter terkunci/retry.
5. **Dampak jika keputusan ditunda:** Skema database (`VARCHAR(30) UNIQUE`) tidak terhambat, tetapi generator tiket di service `POST /api/v1/public/aspirations` belum bisa dibekukan format outputnya.
6. **Diperlukan sebelum implementasi Tahap 4?** **Ya (sebelum Gelombang 4.5 — endpoint submit publik)**; *tidak menghalangi Gelombang 4.1–4.3 (migrasi skema & master data)*.

---

### `P-02` — Penggunaan `is_rahasia` Terpisah dari `is_publik` *(Status: `PROPOSED`)*
1. **Kondisi saat ini:** `is_publik` (default `false`) sudah `DECIDED` sebagai pengendali utama publikasi halaman publik (`D-07`). Di sisi lain, kolom `aspirasi.is_rahasia BOOLEAN NOT NULL DEFAULT 0` sudah ada di migrasi awal `25c9063f2f1b` dan diuji di `test_database_schema.py:61`. `alasan_pembatasan_publik` diusulkan sebagai teks opsional pendamping `is_publik = false`.
2. **Masalah yang perlu diselesaikan:** Potensi tumpang tindih semantik dan kontradiksi status (`is_publik = true` sekaligus `is_rahasia = true`) bila keduanya diekspos tanpa definisi batas yang jelas.
3. **Alternatif solusi:**
   - **Alt 1 (Sederhana — `is_publik` Tunggal di API):** Tetap simpan kolom `is_rahasia` di DB tanpa `DROP COLUMN` (kompatibilitas migrasi awal), namun **tidak dipakai** di kontrak API baru; seluruh kontrol publikasi & penutupan aduan cukup memakai `is_publik` + `alasan_pembatasan_publik`.
   - **Alt 2 (Dua Dimensi Terpisah dengan Invarian Keras):** `is_publik` mengatur tampil/tidaknya di portal publik, sedangkan `is_rahasia` menandai kasus sensitif internal (PPKS/intimidasi) untuk penyensoran narasi pada ekspor `standar-kelembagaan`, dengan aturan keras `is_rahasia = true => is_publik = false` (ditolak `422` bila mencoba mempublikasikan aspirasi rahasia).
4. **Rekomendasi:** **Alt 1** untuk Phase 2.2.0 agar antarmuka kurasi Komisi I sederhana dan bebas kontradiksi; jika pada modul Laporan/Ekspor nanti dibutuhkan penanda sensor ekstra untuk kasus sensitif internal, kolom `is_rahasia` sudah tersedia di DB dan siap diaktifkan sesuai Alt 2.
5. **Dampak jika keputusan ditunda:** Skema `M-04` tetap aman (karena `is_rahasia` tidak dihapus dan `is_publik` + `alasan_pembatasan_publik` tetap ditambahkan), tetapi kontrak PATCH intake/visibilitas perlu tahu apakah menerima field `is_rahasia` atau tidak.
6. **Diperlukan sebelum implementasi Tahap 4?** **Ya (sebelum Gelombang 4.5–4.6 — endpoint submit/visibilitas)**; *tidak menghalangi migrasi `M-01`–`M-04`*.

---

### `P-03` — Rancangan Master Data, Profil Mahasiswa, Perubahan `aspirasi`, RBAC Master Data & Hash Kode Akses *(Status: `PROPOSED` untuk detail lanjutan · `DECIDED` pengelola master formulir = Ketua Komisi I)*
1. **Kondisi saat ini:** Kebutuhan bisnis master data dinamis formulir oleh **Ketua Komisi I (`koordinator`)**, auto-fill login, 3 model pengiriman, pelacakan 2 faktor `Selesai + 30 hari`, dan tanpa pilihan kategori sudah `DECIDED`. Detail normalisasi `unit_tujuan` dan rincian tugas tambahan `super_admin` masih `PROPOSED`/`OPEN`.
2. **Masalah yang perlu diselesaikan:** Mengunci spesifikasi DDL dan RBAC sebelum membuat file migrasi Alembic dan mengubah model SQLAlchemy pada Tahap 4.
3. **Alternatif solusi:**
   - **Sub-keputusan 1 — Profil Mahasiswa:** (a) Tabel 1:1 terpisah `profil_mahasiswa` *(diterapkan di Gelombang 4.1)* vs (b) tambah kolom langsung di `pengguna`.
   - **Sub-keputusan 2 — Granularitas Permission Master Data Formulir:** (a) **Granular per domain** (`master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage` pada `koordinator`, + `master.unit_tujuan.manage` di `M-05` jika disetujui) *(diterapkan berbasis permission di Gelombang 4.3)* vs (b) **Tunggal ringkas** (`master_data.manage`).
   - **Sub-keputusan 3 — Penyimpanan & Hash Kode Akses:** (a) Kolom `kode_akses_hash` + `kode_akses_expires_at` pada `aspirasi` dengan **`HMAC-SHA256` menggunakan `ACCESS_CODE_HASH_SECRET` terpisah** (`CHAR(64)`) *(diterapkan di Gelombang 4.1–4.2)* vs (b) `Argon2id` (`VARCHAR(255)`) vs (c) tabel terpisah `kode_akses_aspirasi`.
   - **Sub-keputusan 4 — `mode_identitas` vs kolom `is_anonymous`:** (a) Pertahankan `mode_identitas` saja di DB + `@property is_anonymous` di ORM *(diterapkan di Gelombang 4.1)* vs (b) tambah kolom boolean `is_anonymous` di DB.
   - **Sub-keputusan 5 — Master `unit_tujuan`:** (a) Tahan di migrasi tergerbang **`M-05`** sampai `O-02` siap *(direkomendasikan)* vs (b) buat tabel `unit_tujuan` kosong sejak `M-01`.
4. **Rekomendasi:** Paket **`M-01` s.d. `M-04`** + migrasi data RBAC `1a2b3c4d5e05` (transfer 4 permission master formulir ke `koordinator`, `super_admin` tetap terpisah dengan `user.manage` dan tugas tambahan `OPEN`) telah selaras, dan **tahan `M-05` (`unit_tujuan`)** sampai `O-02` matang.
5. **Dampak jika keputusan ditunda:** Pembuatan skrip migrasi Alembic dan pembaruan model SQLAlchemy pada Gelombang 4.1 **tidak dapat dimulai** karena struktur tabel dan permission belum dikunci.
6. **Diperlukan sebelum implementasi Tahap 4?** **Ya — WAJIB dikonfirmasi sebelum Gelombang 4.1 (Migrasi & Model ORM)** *(kecuali Sub-keputusan 5 `unit_tujuan` yang dapat ditunda pada `M-05`)*.

---

### `P-04` — Endpoint Pelacakan Tanpa Login Menggunakan Metode `POST` *(Status: `PROPOSED`)*
1. **Kondisi saat ini:** Pelacakan 2 faktor (Nomor Tiket + Kode Akses Rahasia) tanpa ekspos kode akses di URL/log sudah `DECIDED` (`D-05`), sedangkan bentuk endpoint `POST /api/v1/public/aspirations/track` masih `PROPOSED` (prototipe frontend sebelumnya memakai `GET /api/public/aspirations/[ticket]`).
2. **Masalah yang perlu diselesaikan:** Menempatkan kode akses rahasia di path atau query string `GET` melanggar standar keamanan (tercatat di browser history, Referer header, dan access log proxy/Nginx).
3. **Alternatif solusi:**
   - **Alt 1 (`POST /api/v1/public/aspirations/track` dengan JSON body `{ kode_pelacakan, kode_akses }`):** Standar OWASP, nol kebocoran URL/history/access log, ramah rate limit per IP & per tiket.
   - **Alt 2 (`GET /api/v1/public/aspirations/{ticketCode}` dengan custom header `X-Access-Code`):** Tetap semantik `GET`, tetapi memicu CORS preflight `OPTIONS` pada setiap request browser dan tetap berisiko bila reverse proxy mencatat header kustom.
4. **Rekomendasi:** **Alt 1 (`POST /api/v1/public/aspirations/track`)** — paling aman, sederhana bagi frontend fetch, dan nol risiko kebocoran URL/log.
5. **Dampak jika keputusan ditunda:** Tidak memengaruhi desain skema/migrasi DB, namun menghambat implementasi endpoint pelacakan pada Gelombang 4.5 dan migrasi halaman `/aspirasi/lacak`.
6. **Diperlukan sebelum implementasi Tahap 4?** **Ya (sebelum Gelombang 4.5 — endpoint pelacakan)**; *tidak menghalangi migrasi DB `M-01`–`M-04`*.

---

### `P-05` — Hardening `REDIS_URL` Production, Path Artefak ML & Mekanisme Retry *(Status: `PROPOSED`)*
1. **Kondisi saat ini:** (a) [security.py:158-163](../app/core/security.py#L158-L163) tidak menolak `REDIS_URL` kosong pada `APP_ENV=production`; (b) [config.py:174-177](../app/core/config.py#L174-L177) menunjuk `models/*.joblib` padahal direktori proyek adalah `ml/`; (c) modul `classification` belum mengimplementasikan strategi eksekusi & endpoint *retry* (`POST /api/v1/dashboard/aspirations/{id}/reclassify`).
2. **Masalah yang perlu diselesaikan:** Mencegah silent downgrade ke In-Memory rate limiter di multi-worker production, mencegah kegagalan muat artefak ML karena salah path, serta menentukan cara eksekusi inferensi (sinkron ber-timeout pendek vs background task) + *retry* manual/terjadwal.
3. **Alternatif solusi:**
   - **Redis Production:** Wajib `REDIS_URL` non-kosong di `APP_ENV=production` *(rekomendasi)* vs tetap warning saja.
   - **Path ML:** Ubah default `config.py` ke `ml/*.joblib` *(rekomendasi)* vs membuat folder duplikat `models/`.
   - **Eksekusi & Retry ML:** (a) Jalankan inferensi Linear SVM in-process (mikrodetik–milidetik untuk TF-IDF + LinearSVC) setelah commit DB + *graceful degradation* `status_inferensi='gagal'` + endpoint manual `POST .../reclassify` *(rekomendasi — tanpa broker Celery/RQ tambahan)* vs (b) antrean worker eksternal penuh (Celery/ARQ).
4. **Rekomendasi:** Wajibkan `REDIS_URL` di `APP_ENV=production`, selaraskan default path ke `ml/*.joblib`, dan gunakan inferensi in-process pasca-commit dengan *graceful degradation* + endpoint manual `reclassify` (didukung 3 kolom observability `prediksi_ml`).
5. **Dampak jika keputusan ditunda:** Migrasi DB tetap bisa berjalan (kolom retry opsional di `M-04` bisa dipisah), tetapi celah hardening production dan desain pipeline ML di Gelombang 4.4–4.6 belum final.
6. **Diperlukan sebelum implementasi Tahap 4?** **Sebagian:** tidak menghalangi `M-01`–`M-03`, namun **diperlukan sebelum Gelombang 4.4 & 4.6** (security hardening & modul `classification`).

---

### `O-01` — Daftar Final Kategori & Dataset Training ML (`OPEN-02`) *(Status: `OPEN`)*
1. **Kondisi saat ini:** Tabel `kategori` saat ini memuat 6 baris seed awal (`Fasilitas Kampus`, `Finansial & UKT`, `Akademik & KRS`, `Keamanan Kampus`, `Kebijakan Ormawa`, `Layanan Daring & SIA`). Pemilik proyek belum menentukan daftar kategori final maupun melatih model Linear SVM.
2. **Masalah yang perlu diselesaikan:** Diperlukan korpus teks aspirasi mahasiswa UMS berlabel untuk menetapkan kelas kategori final dan melatih artefak `tfidf_vectorizer.joblib` & `svm_kategori.joblib`.
3. **Alternatif solusi:** (a) Bangun pipeline integrasi ML & CRUD master `kategori` (Ketua Komisi I / `master.kategori.manage`) lebih dulu dengan *graceful degradation* (`kategori_id = NULL`, `status_inferensi = 'gagal'`), lalu latih & pasang artefak `.joblib` setelah dataset final siap *(sesuai arahan pemilik proyek)*; vs (b) tunda seluruh implementasi backend sampai dataset training selesai.
4. **Rekomendasi:** Terapkan **Alt (a)** — bangun kontrak, skema `kategori_id NULLABLE`, CRUD master `kategori` oleh Ketua Komisi I (`koordinator`), dan kerangka pipeline ML lebih dulu tanpa mengarang dataset/label final.
5. **Dampak jika keputusan ditunda:** **Tidak menghambat Tahap 3 maupun Tahap 4.** Saat model `.joblib` belum tersedia, aspirasi tetap tersimpan aman (`kategori_id = NULL`, `prediksi_ml.status_inferensi = 'gagal'`) dan dapat diklasifikasikan manual atau di-*retry* setelah model dilatih.
6. **Diperlukan sebelum implementasi Tahap 4?** **Tidak** — dapat diselesaikan setelah pipeline backend aktif.

---

### `O-02` — Daftar Final Unit Tujuan UMS *(Status: `OPEN`)*
1. **Kondisi saat ini:** Kolom `aspirasi.unit_tujuan` dan `prediksi_ml.prediksi_unit_tujuan` bertipe `VARCHAR(150) NULL`. Daftar resmi unit/biro tujuan UMS dan kebijakan routing-nya belum dibuat oleh pemilik proyek.
2. **Masalah yang perlu diselesaikan:** Menentukan daftar baku unit/biro tujuan UMS (mis. BAA, BAU, BMA, BI, Fakultas, dst.) agar konsisten antara master data, model ML `svm_unit_tujuan.joblib`, dan tindak lanjut audiensi.
3. **Alternatif solusi:** (a) Gunakan kolom `VARCHAR(150)` eksisting selama Tahap 4 awal dan tahan normalisasi tabel `unit_tujuan` di migrasi tergerbang **`M-05`**; vs (b) buat tabel `unit_tujuan` kosong sejak `M-01` untuk diisi setelah kebijakan routing ditetapkan.
4. **Rekomendasi:** **Alt (a)** — tahan `unit_tujuan` di `M-05` agar tidak menambah relasi FK dan permission yang belum memiliki kebijakan routing final, sambil tetap mempertahankan status `PROPOSED` untuk `unit_tujuan` dan `OPEN` untuk isinya.
5. **Dampak jika keputusan ditunda:** **Tidak menghambat migrasi `M-01`–`M-04` maupun fitur submit/track publik.** Kolom string `unit_tujuan` tetap siap dipakai sementara oleh koordinator saat validasi HITL.
6. **Diperlukan sebelum implementasi Tahap 4?** **Tidak** — cukup diselesaikan sebelum mengaktifkan `M-05` dan melatih model `svm_unit_tujuan.joblib`.

---

### `O-03` — Kebijakan Pemulihan / Kirim Ulang Kode Akses Rahasia *(Status: `OPEN`)*
1. **Kondisi saat ini:** Pelapor tanpa login menerima kode akses plaintext 1x saat submit (`201 Created`) yang aktif hingga `selesai_pada + 30 hari`. Belum diputuskan apakah sistem menyediakan fitur kirim ulang / regenerasi kode akses bila pelapor lupa menyimpannya.
2. **Masalah yang perlu diselesaikan:** Pelapor tanpa login (khususnya Model 2 yang wajib punya email, atau Model 1 yang mengisi email sukarela) berisiko kehilangan akses lacak jika gagal menyalin kode akses saat submit.
3. **Alternatif solusi:**
   - **Alt 1 (Tanpa Pemulihan di Fase Awal):** Pelapor diminta menyalin/mengunduh bukti tiket + kode akses saat `201 Created`; bila hilang, pelacakan hanya bisa lewat konfirmasi manual Sekretariat/Komisi I atau halaman publik (jika `is_publik = true`).
   - **Alt 2 (Regenerasi via Email Terdaftar — Fase Lanjut):** Endpoint `POST /api/v1/public/aspirations/recover-access-code` dengan `{ kode_pelacakan, email_pelapor }` + CAPTCHA + rate limit ketat; jika cocok dan belum lewat `Selesai + 30 hari`, generate kode akses baru, timpa `kode_akses_hash`, dan kirim kode baru via SMTP (`MAIL_*` di `config.py`) dengan respons generik anti-enumerasi.
4. **Rekomendasi:** Terapkan **Alt 1** terlebih dahulu pada Tahap 4 (mengingat konfigurasi SMTP production `MAIL_*` belum aktif) dan jadikan **Alt 2** sebagai peningkatan opsional fase berikutnya. Desain kolom `kode_akses_hash` pada `aspirasi` sudah mendukung rotasi/penimpaan hash bila Alt 2 dipilih kelak.
5. **Dampak jika keputusan ditunda:** **Tidak menghambat Tahap 3 maupun Tahap 4.** Risiko UX lupa kode akses dimitigasi di UI dengan tombol *Salin Kode* dan peringatan tegas sebelum menutup modal sukses.
6. **Diperlukan sebelum implementasi Tahap 4?** **Tidak** — dapat diputuskan secara independen setelah SMTP operasional disiapkan.
