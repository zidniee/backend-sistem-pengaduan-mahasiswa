# Laporan Tahap 1 — Audit Implementasi Aktual (Phase 2.2.0)
## Business Rules, Data Model & API Contract Finalization

**Tanggal:** 2026-12-01  
**Tahap:** Tahap 1 — Audit Implementasi Aktual (*Read-Only*)  
**Commit Basis Backend:** `1568567` (`git status` backend bersih `0` perubahan; frontend `163` perubahan lokal dipertahankan utuh)  
**Status:** **`COMPLETED WITH OPEN ISSUES`**

---

### A. Ringkasan

Audit *read-only* penuh telah dilaksanakan terhadap implementasi aktual backend, skema database MySQL (`db_pengaduan_aspirasi`), 5 revisi Alembic, konfigurasi Redis & rate limiting, logging & keamanan, kontrak frontend Next.js, serta seluruh test suite (`66` test) untuk memetakan kesenjangan terhadap aturan bisnis pada **Revisi Implementation Plan Phase 2.2.0** (`DECIDED`, `PROPOSED`, `OPEN`).

**Temuan Inti Audit:**
1. **Fondasi yang Sudah Kokoh & Wajib Dipertahankan:** Autentikasi HttpOnly Cookie + rotasi refresh token + reuse detection (`AUTH-01` s.d. `AUTH-07`), RBAC live DB (`3` role, `12` permission, `15` mapping), Redis Lua ZSET sliding-window rate limiter dengan fail-closed `503` saat Redis unreachable, CSRF double-submit + Origin check, global exception handlers (`{ error, code, details }`), `GET /api/v1/meta/categories` (Phase 2.1), pemisahan `prediksi_ml` (tanpa kolom confidence) vs `riwayat_validasi_klasifikasi`, serta infrastruktur pytest terisolasi (`db_pengaduan_aspirasi_pytest`).
2. **Kesenjangan Kritis terhadap Aturan `DECIDED`:**
   - **Form tanpa kategori & ML fallback (§3.1, §7.3):** `aspirasi.kategori_id` saat ini `NOT NULL` ([aspirations/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py#L168-L172)), sehingga aspirasi tidak dapat disimpan tanpa kategori saat ML belum berjalan atau mengalami kegagalan (*graceful degradation*).
   - **Kode akses rahasia untuk pelacakan tanpa login (§4.2):** Model `Aspirasi` **belum memiliki** kolom hash kode akses (`kode_akses_hash`), mekanisme verifikasi dua faktor (`kode_pelacakan` + kode akses), maupun redaksi log khusus untuk `kode_akses` / `access_code` di `SensitiveDataFilter` ([logging.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/logging.py#L17-L30)).
   - **Master Fakultas & Program Studi (§5):** Belum ada tabel master `fakultas` maupun `program_studi`; baik `aspirasi` maupun `profil_pengurus` saat ini hanya menyimpan string bebas `VARCHAR(100)`. Daftar resmi program studi per fakultas UMS belum tersedia di kedua repository (`OPEN`).
   - **Lokasi Kejadian 3 Pilihan (§6):** Model `Aspirasi` saat ini hanya memiliki kolom `kampus VARCHAR(100)` — **belum memiliki** tabel master `lokasi_kejadian` (`nama_gedung`, `lantai`), kolom `lokasi_id`, maupun `lokasi_lainnya`. Daftar resmi gedung & lantai UMS belum tersedia di kedua repository (`OPEN`).
   - **Mode Anonim vs Identitas & Relasi Akun (§3.2, §4.1):** Di `Aspirasi`, `pelapor_id` (nullable FK ke `pengguna.id`) dan `mode_identitas` (`anonim` / `teridentifikasi`) sudah terpisah di level kolom DB, **tetapi** `docs/PRD.md:253` sebelumnya mendokumentasikan `pelapor_id` dihapus saat anonim — ini bertentangan dengan aturan `DECIDED` §4.1 (*Login + Anonim: `user_id` terisi, `is_anonymous = true`*) dan harus diluruskan pada Tahap 2!
   - **Redis Production Config & IP Mentah di Log (§8.2, §8.3):** `validate_security_config()` ([security.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/security.py#L158-L164)) tidak menolak startup `APP_ENV=production` ketika `REDIS_URL` kosong (diam-diam jatuh ke `InMemorySlidingWindowStore`), dan `RequestContextLoggingMiddleware` ([main.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py#L64-L78)) masih mencatat `client_ip` mentah pada log JSON setiap request.
3. **Kabar Baik untuk Kompatibilitas Data:** Tabel `aspirasi`, `lampiran`, `riwayat_status`, `prediksi_ml`, dan `survei_kepuasan` pada `db_pengaduan_aspirasi` saat ini berisi **`0` baris**, sehingga tidak ada risiko kerusakan data historis saat merencanakan perubahan skema pada Tahap 3.

Tidak ada satu pun file source code, dokumentasi, migrasi, maupun data database yang diubah pada Tahap 1 ini.

---

### B. File yang Diperiksa

#### 1. Backend — Core, Entrypoint, Konfigurasi & Database
- [app/main.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py) — factory `create_app()`, middleware order, `RequestContextLoggingMiddleware`, `_build_api_v1_router()`.
- [app/core/config.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/config.py) & [.env.example](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/.env.example) — env DB, upload, ML paths, rate limit, Redis, seed accounts (`SEED_STUDENT_EMAIL=l200230118@student.ums.ac.id`).
- [app/core/security.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/security.py) — Argon2id, JWT, `constant_time_compare`, `validate_security_config()`.
- [app/core/rate_limiter.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/rate_limiter.py) — `RedisRateLimitStore` (Lua ZSET), `InMemorySlidingWindowStore`, `RateLimitMiddleware`, `rate_limit()`, `login_rate_limit()`, `extract_client_ip()`.
- [app/core/logging.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/logging.py) — `SensitiveDataFilter`, `JsonFormatter`, `_STRUCTURED_RECORD_FIELDS`.
- [app/core/exceptions.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/exceptions.py), [app/core/response.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/response.py), [app/core/health.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/health.py).
- [app/models/base.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/base.py), [app/models/registry.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/registry.py), [app/models/__init__.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/__init__.py), [app/models/seed.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/seed.py).
- `alembic/versions/` (5 revisi linear: `25c9063f2f1b` → `6f2a29f6135a` → `59f289631b3a` → `6532c4c898fc` → `47c83f604605`) & [alembic/env.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/alembic/env.py).

#### 2. Backend — 8 Modul Domain
- `app/modules/aspirations/`: [models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py), [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/schemas.py), [repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/repository.py), [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/service.py), [router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/router.py), [__init__.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/__init__.py).
- `app/modules/classification/`: [models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/models.py) (serta pemeriksaan berkas 0 byte `repository.py`, `router.py`, `schemas.py`, `__init__.py` dan folder kosong `ml/`).
- `app/modules/workflow/`: [models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/workflow/models.py) (serta berkas 0 byte lainnya).
- `app/modules/auth/`: [cookies.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/auth/cookies.py), [dependencies.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/auth/dependencies.py), [router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/auth/router.py), [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/auth/schemas.py).
- `app/modules/rbac/`: [policies.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/rbac/policies.py), [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/rbac/service.py).
- `app/modules/users/`: [models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/models.py), [repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/repository.py), [router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/router.py), [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/schemas.py), [__init__.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/__init__.py).
- `app/modules/advocacy/` & `app/modules/dashboard/` (inventarisasi ukuran berkas).

#### 3. Dokumentasi, Test Suite & Frontend
- Dokumentasi backend: [docs/PRD.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/PRD.md), [docs/architecture.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/architecture.md), [docs/api-contract.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/api-contract.md), [requirements.txt](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/requirements.txt).
- Test suite (`12` berkas, `66` test): [test/conftest.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/conftest.py), [test/db_guard.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/db_guard.py), [test/test_database_schema.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_database_schema.py), [test/test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py), [test/test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py), [test/test_meta_categories.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_meta_categories.py).
- Frontend Next.js (`sistem-pengaduan-aspirasi-mahasiswa`): [src/config/env.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/config/env.ts), [src/app/aspirasi/kirim/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/kirim/page.tsx), [src/app/aspirasi/lacak/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/lacak/page.tsx), [src/app/api/public/aspirations/route.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/api/public/aspirations/route.ts), [src/app/api/public/aspirations/[ticket]/route.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/api/public/aspirations/%5Bticket%5D/route.ts), [src/locales/id/pages.json](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/locales/id/pages.json), [src/features/dashboard/utils/workflow.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/utils/workflow.ts).

---

### C. File yang Diubah

**Tidak ada** (`0` file kode, `0` file dokumentasi `docs/`, `0` file migrasi, `0` file frontend diubah).  
*(Hanya laporan audit ini yang ditulis ke direktori artifact percakapan.)*

---

### D. Hasil Pengujian

Pada Tahap 1 hanya dijalankan pemeriksaan *read-only* (tanpa mutasi DB):

| Pemeriksaan | Perintah | Hasil Aktual |
| :--- | :--- | :--- |
| **Inventarisasi Test Suite** | `.\.venv\Scripts\python.exe -m pytest --collect-only -q` | **`66 tests collected`** dalam `2.22s` (`1` warning upstream Starlette `httpx2`). *(Hasil eksekusi penuh terakhir pada commit `1568567`: `66/66 PASSED`.)* |
| **Status Live MySQL (`db_pengaduan_aspirasi`)** | Query `SELECT COUNT(*)` & `alembic_version` (read-only) | `tables_count = 21` (`20` ORM + `alembic_version`), `alembic_version = 47c83f604605`, `aspirasi = 0`, `kategori = 6`, `pengguna = 3`. |
| **Status Git Backend & Frontend** | `git status --short` & `git log -n 3 --oneline` | Backend: bersih (`0` uncommitted changes, HEAD `1568567`). Frontend: `163` item lokal tetap utuh tanpa perubahan. |

---

### E. Dampak

#### 1. Implementasi yang Sudah Sesuai (Dipertahankan)
- **Auth & RBAC:** HttpOnly Cookie + refresh rotation + reuse detection + CSRF double-submit + RBAC live DB (`mahasiswa` sudah punya `aspiration.create`, `anggota` terbatas `case.view_own` + `aspiration.update`, `koordinator` punya akses penuh Komisi I kecuali `user.manage` yang 0 default grant).
- **Pemisahan Prediksi ML vs Validasi Petugas (§7.2):** Tabel `prediksi_ml` (terpisah & *immutable*, **tanpa kolom confidence score**, sudah punya `status_inferensi` termasuk `'gagal'` & `status_validasi = 'pending'|'approved'|'corrected'`) dan `riwayat_validasi_klasifikasi` (snapshot `awal_*` vs `final_*`) **sudah sesuai konsep §7.2**.
- **Rate Limiter & Fail-Closed Redis (§8.1, §8.3):** `RateLimitMiddleware` global (`60/minute`) dan helper `rate_limit()` dengan `RedisRateLimitStore` Lua ZSET sudah ada, berlaku bagi semua request (login maupun tanpa login), anti-spoof `X-Forwarded-For` (`TRUSTED_PROXY_HEADERS=False`), dan otomatis **fail-closed `503`** saat Redis configured tetapi down. Konfigurasi `RATE_LIMIT_PUBLIC_SUBMIT="5/15minute"` & `RATE_LIMIT_PUBLIC_TRACK="30/minute"` sudah tersedia di `config.py`.
- **Format Error & Metadata Kategori:** Global exception handlers `{ error, code, details }` sudah konsisten; `GET /api/v1/meta/categories` (Phase 2.1) sudah aktif dan modular.
- **Format Email Mahasiswa Seed:** `.env.example:83` sudah memakai pola `l200230118@student.ums.ac.id` (selaras §3.2.A).

#### 2. Dampak Potensial Jika Perubahan Direncanakan pada Tahap 2–4
- **Dampak Database (Tahap 3 — Belum Diterapkan):**
  - `aspirasi.kategori_id`: perlu diubah `NOT NULL` → `NULLABLE` (karena form tanpa kategori + *graceful degradation* ML).
  - `aspirasi`: perlu penambahan kolom untuk (a) kode akses ter-hash (`kode_akses_hash`, opsional `kode_akses_expires_at`), (b) lokasi 3 pilihan (`lokasi_id` FK nullable + `lokasi_lainnya` nullable), (c) relasi master pelapor (`fakultas_id` FK nullable + `program_studi_id` FK nullable), (d) bila disetujui `PROPOSED`: `ip_pengirim_hash` (`CHAR(64) NULL` + index) dan/atau kontrol visibilitas publik (`is_publik`, `alasan_pembatasan_publik`).
  - Tabel master baru potensial: `fakultas`, `program_studi`, `lokasi_kejadian` (dan evaluasi apakah `unit_tujuan` & `kampus` juga menjadi tabel master).
  - Dampak ke `test_database_schema.py` (`EXPECTED_TABLES` 20 tabel) dan `test_foundation_stabilization.py` (`len(tables) == 20`): keduanya harus diperbarui secara terukur pada Tahap 3–4 (tanpa menghapus test lama!).
- **Dampak API Contract (Tahap 2 & 4):**
  - **0 dampak pemutus** terhadap 13 operasi aktif saat ini (`/health`, `/api/v1/health`, `/api/v1/meta/categories`, `/api/v1/auth/*`, `/api/v1/users*`).
  - Kontrak target `POST /api/v1/public/aspirations` berubah signifikan dibanding prototipe Next.js: menghapus input `categoryIndex`/`kategori_id` dari mahasiswa, menambah validasi ketat `is_anonymous=false` (`nim@student.ums.ac.id`, NIM, nama, fakultas, prodi, WA), mendukung 3 pilihan lokasi, mengembalikan `kode_akses` plaintext **satu kali saja** saat `201 Created` untuk pengajuan tanpa login (`user_id IS NULL`), dan tidak pernah mengembalikannya lagi di endpoint lain.
  - Kontrak target pelacakan tanpa akun berubah dari `GET /api/v1/public/aspirations/{ticket}` (1 faktor) menjadi mekanisme verifikasi **2 faktor** (nomor tiket + kode akses rahasia — disarankan via `POST /api/v1/public/aspirations/track` agar kode akses tidak bocor ke URL query string / access logs / browser history!).
- **Dampak Frontend (Belum Diubah — Dicatat untuk Integrasi Nanti):**
  - Form `/aspirasi/kirim` ([page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/kirim/page.tsx)) saat ini masih memiliki dropdown `categoryIndex`, input teks bebas `prodi`, dropdown `campusIndex` (bukan 3 pilihan lokasi gedung/lantai), validasi email generik (bukan khusus `@student.ums.ac.id`), serta mengirim JSON tanpa `email`, `whatsapp`, maupun file biner.
  - Halaman `/aspirasi/lacak` ([lacak/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/lacak/page.tsx)) saat ini hanya menerima 1 input (`ticket`) tanpa input kode akses rahasia.
  - `src/config/env.ts` masih mengarahkan `API_ENDPOINTS.public.*` ke route prototipe Next.js `/api/public/*` (bukan `/api/v1/*`).
- **Dampak Autentikasi, RBAC & Logging:**
  - Auth & RBAC eksisting **tidak perlu diubah arsitekturnya**; hanya perlu helper opsional resolusi `CurrentUser` (dengan guard CSRF) pada endpoint pengajuan publik agar kondisi `Login + Tidak Anonim` dan `Login + Anonim` (`user_id` terisi, `is_anonymous=true`) bekerja akurat.
  - `SensitiveDataFilter` di [logging.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/logging.py#L17-L45) perlu diperluas untuk meredaksi `access_code`, `kode_akses`, `kode_akses_hash`, serta mengevaluasi penghapusan/hashing `client_ip` mentah di log JSON.
  - `validate_security_config()` di [security.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/security.py#L158-L164) perlu dievaluasi agar mewajibkan `REDIS_URL` pada mode `production`.

---

### F. Temuan dan Risiko

#### 1. Matriks Kesenjangan Implementasi Aktual vs Aturan Bisnis Phase 2.2.0

| ID | Klasifikasi | Area | Kondisi Aktual di Source Code / Docs | Kesenjangan & Perubahan Dibutuhkan |
| :---: | :---: | :--- | :--- | :--- |
| **GAP-01** | `DECIDED` | Input tanpa kategori & ML fallback (§3.1, §7.3) | `aspirasi.kategori_id` adalah `NOT NULL` ([aspirations/models.py:168-172](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py#L168-L172)). | Wajib diubah menjadi `NULLABLE` (Tahap 3) agar aspirasi tersimpan tanpa pilihan kategori mahasiswa dan tetap aman saat ML gagal. |
| **GAP-02** | `DECIDED` | Pemisahan `user_id` & `is_anonymous` (§4.1) | Kolom DB sudah punya `pelapor_id` (nullable) & `mode_identitas`, **tetapi** `docs/PRD.md:253` masih menyebut `pelapor_id` tidak disimpan saat anonim; belum ada kolom boolean eksplisit atau konvensi tunggal (`is_anonymous` vs `mode_identitas`). | Luruskan dokumentasi di Tahap 2 agar `Login + Anonim` tetap mengisi `pelapor_id` namun memblokir bocornya identitas di semua serializer/API/ekspor/dashboard. |
| **GAP-03** | `DECIDED` | Kontak sukarela saat anonim (§3.2.B) | `docs/PRD.md:253` & draf sebelumnya melarang penyimpanan email/WA saat anonim. | Luruskan di Tahap 2: pada `is_anonymous=true`, kontak opsional dan **boleh disimpan** bila diisi sukarela, dengan pembatasan akses ketat berdasarkan kewenangan. |
| **GAP-04** | `DECIDED` | Validasi email UMS `nim@student.ums.ac.id` (§3.2.A) | Belum ada endpoint/validator pengajuan aspirasi; frontend `kirim/page.tsx:159` baru mengecek regex email generik (`/^[^\s@]+@[^\s@]+\.[^\s@]+$/`). | Definisikan aturan validasi email `nim@student.ums.ac.id` (serta kecocokan dengan NIM yang diinput) di Tahap 2 & terapkan di backend Tahap 4. |
| **GAP-05** | `DECIDED` | Pelacakan tanpa login: Tiket + Kode Akses (§4.2) | Tabel `aspirasi` belum punya kolom `kode_akses_hash` (dan opsional `kode_akses_expires_at`); `docs/api-contract.md:643` masih mendesain `GET /public/aspirations/{ticketCode}` 1 faktor; `logging.py:17-30` belum meredaksi `kode_akses`/`access_code`. | Rancang kontrak verifikasi 2 faktor (disarankan `POST /api/v1/public/aspirations/track` dengan body `{ kode_pelacakan, kode_akses }` + rate limit percobaan) di Tahap 2, tambah kolom hash di Tahap 3, dan tambah redaksi log di Tahap 4. |
| **GAP-06** | `DECIDED` / `PROPOSED` | Master Fakultas & Program Studi (§5) | `aspirasi.fakultas`, `aspirasi.prodi`, `profil_pengurus.fakultas`, `profil_pengurus.prodi` hanya `VARCHAR(100)`. Tidak ada tabel master `fakultas` / `program_studi` di DB atau modul `users`. Frontend hanya punya 12 nama fakultas di `locales/id/pages.json`; `prodi` masih input teks bebas. | Rencanakan tabel master `fakultas` & `program_studi` (relasi FK) di Tahap 2–3; **jangan mengarang daftar prodi** — tunggu data resmi UMS (`OPEN`). |
| **GAP-07** | `DECIDED` / `OPEN` | Lokasi Kejadian 3 Pilihan (§6) | `aspirasi` hanya punya `kampus VARCHAR(100)`. Tidak ada tabel `lokasi_kejadian`, kolom `lokasi_id`, maupun `lokasi_lainnya`. Frontend hanya memakai 5 opsi kampus statis dan menyebut contoh gedung secara acak di seed demo (bukan daftar resmi). | Rencanakan master `lokasi_kejadian` + kolom `lokasi_id` & `lokasi_lainnya` dengan aturan mutual-exclusivity di Tahap 2–3; daftar gedung & lantai resmi UMS berstatus `OPEN`. |
| **GAP-08** | `DECIDED` / `PROPOSED` | Pipeline ML & Ketidakcocokan Path Config (§7) | `prediksi_ml` & `riwayat_validasi_klasifikasi` sudah ada di ORM, tetapi `app/modules/classification/` (`repository/router/schemas`) masih 0 byte, folder `ml/` kosong (`0` `.joblib`), dan [config.py:174-177](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/config.py#L174-L177) menunjuk `models/*.joblib` (bukan `ml/*.joblib`). | Selaraskan path konfigurasi artefak ML & rancang mekanisme retry/pemrosesan ulang pada `prediksi_ml` (`status_inferensi='gagal'`) tanpa mengarang hasil fallback. |
| **GAP-09** | `PROPOSED` | Redis wajib di production & IP mentah di log (§8.1–§8.3) | (a) [security.py:158-163](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/security.py#L158-L163) tidak fail-fast jika `REDIS_URL` kosong saat `APP_ENV=production`; (b) [main.py:64,78](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py#L64-L78) & [logging.py:52](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/logging.py#L52) mencatat `client_ip` mentah di log JSON; (c) rate limit saat ini murni berbasis IP (dapat dilewati bila penyerang mengganti IP sumber nyata tanpa lapisan tambahan). | Dokumentasikan celah ini di Tahap 2; evaluasi kewajiban `REDIS_URL` pada mode production, penyamaran/penghapusan IP mentah di log, serta strategi `ip_pengirim_hash` / anti-duplikasi. |
| **GAP-10** | Dokumentasi | Sinkronisasi status Phase 2.1 di `docs/` | `docs/PRD.md`, `docs/architecture.md`, dan `docs/api-contract.md` (v1.1) masih mencatat `10` path / `12` operasi dan `GET /api/v1/meta/categories` sebagai `[Planned]`, padahal sudah `[Implemented]` pada Phase 2.1 (`11` path / `13` operasi, `66/66` test lulus). | Disinkronkan sekaligus pada Tahap 2. |
| **GAP-11** | `DECIDED` *(Baru dari L128–L129)* | Peran **`super_admin`** untuk pengelolaan master data | Enum `PeranPengguna` ([users/models.py:25-30](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/models.py#L25-L30)) dan `ROLE_DEFINITIONS` ([rbac/policies.py:29-54](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/rbac/policies.py#L29-L54)) saat ini hanya memuat **3 role** (`mahasiswa`, `anggota`, `koordinator`) dan `user.manage` berstatus 0 default grant. | Dokumentasikan peran **`super_admin`** di Tahap 2 sebagai pengelola eksklusif master data (`fakultas`, `program_studi`, `lokasi_kejadian`, `kategori`, `unit_tujuan`) & `user.manage`; rencanakan perubahan enum/RBAC secara terkontrol pada Tahap 3. |
| **GAP-12** | `DECIDED` *(Baru dari L131)* | Auto-fill identitas mahasiswa yang sudah login | Tabel `pengguna` ([users/models.py:48-79](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/models.py#L48-L79)) baru menyimpan `nama`, `email`, dan `nomor_induk` — **belum menyimpan** `fakultas_id`, `program_studi_id`, dan `nomor_whatsapp` untuk akun mahasiswa (kolom `fakultas`/`prodi` saat ini hanya ada di `profil_pengurus`). | Dokumentasikan kebutuhan profil identitas mahasiswa pada Tahap 2 & rancang penyimpanannya (`profil_mahasiswa` atau kolom terkait pada akun mahasiswa) di Tahap 3 agar mahasiswa login tidak perlu mengisi ulang identitas saat melapor. |

#### 2. Status Resolusi Isu `OPEN` Pasca Arahan Pengguna (`L128`–`L136`)

| ID | Topik | Status Terbaru | Keputusan / Status Hasil Konfirmasi Pengguna |
| :---: | :--- | :---: | :--- |
| **`OPEN-A`** | **Master Data Gedung & Lantai (`lokasi_kejadian`)** | **`DECIDED` (Mekanisme) · `OPEN` (Data Isi)** | Dibuat tabel master **`lokasi_kejadian`** yang dikelola langsung oleh **`super_admin`** agar dapat ditambah/diubah/dinonaktifkan sendiri tanpa ubah kode; isi resmi dimasukkan Admin Super. |
| **`OPEN-B`** | **Master Data Fakultas & Program Studi** | **`DECIDED` (Mekanisme) · `OPEN` (Data Isi)** | Dibuat tabel master **`fakultas`** & **`program_studi`** (relasi FK) yang dikelola **khusus `super_admin`** (bukan `koordinator`, `anggota`, maupun `mahasiswa`). |
| **`OPEN-C`** | **Kategori & Integrasi ML (`OPEN-02`)** | **`DECIDED` (Urutan) · `OPEN` (Dataset Final)** | Mahasiswa tidak memilih kategori; integrasi pipeline ML diprioritaskan dulu (dengan *graceful degradation* / kategori kosong dulu saat belum ditraining), sementara kesesuaian daftar kategori & training final menyusul bersama pengelolaan master oleh `super_admin`. |
| **`OPEN-D`** | **Auto-Fill Akun Login vs Tanpa Login** | **`DECIDED`** | Mahasiswa yang **login** tidak perlu mengisi ulang identitas karena diwakilkan dari data pendaftaran/profil akunnya (termasuk relasi permanen `pelapor_id` baik anonim maupun non-anonim). Pengiriman tanpa login tetap didukung dengan tiket + kode akses rahasia. |
| **`OPEN-E`** | **Retensi Nomor Tiket & Masa Berlaku Kode Akses** | **`DECIDED`** | Nomor tiket **tidak dihapus** sampai aspirasi selesai (tetap diarsipkan). Kode akses rahasia bagi pelapor tanpa login tetap aktif minimal hingga aspirasi `Selesai`. Untuk pengguna yang sudah login, riwayat aspirasi selalu tersimpan permanen di akunnya. |
| **`OPEN-F`** | **Penyelarasan `kampus`, `tanggal_kejadian`, CAPTCHA & Visibilitas Publik** | **`DECIDED`** | Master **`kampus` dihapus** (diwakilkan oleh `lokasi_kejadian`); **`tanggal_kejadian` opsional** (jika kosong mengacu waktu masuk aduan `created_at`); **CAPTCHA** tetap disertakan; **aspirasi dipublikasikan vs ditutup (`is_publik`)** demi keamanan/kerahasiaan tetap berlaku. |
| **`OPEN-G`** | **Akses Kontak Sukarela Pelapor Anonim** | **`DECIDED`** | Email/WhatsApp sukarela pelapor anonim dapat diakses oleh **Ketua Komisi (`koordinator`) maupun Anggota Komisi (`anggota` PIC kasus terkait)** untuk konfirmasi tindak lanjut; tetap tertutup dari publik & ekspor standar. |
| **`OPEN-H`** | **Standar Logging & IP Hash** | **`DECIDED` (Standar Log) · `PROPOSED` (Retensi 30 Hari)** | Logging wajib mengikuti standar keamanan/privasi (redaksi `kode_akses`, `captcha_token`, kontak, isi rahasia; tidak membocorkan IP mentah sensitif di log aplikasi); `ip_pengirim_hash` (`HMAC-SHA256`, rekomendasi awal 30 hari) hanya untuk anti-spam. |
| **`OPEN-I`** | **Publikasi Aduan & Larangan Ekspos Kode Akses** | **`DECIDED`** | **Kode akses tidak pernah dipublikasikan.** Publikasi aduan (`/aspirasi/progres`) hanya menampilkan aspirasi yang diizinkan publik (`is_publik = True`, bukan yang ditutup demi keamanan/kerahasiaan) dan berfokus pada **tindakan yang telah dilakukan Komisi I (*workflow tracking*)**. *(Sisa `OPEN-01` terarah ke `super_admin`; `OPEN-04` survei dapat memakai tiket+kode akses / akun login; `OPEN-05` portal non-aspirasi tetap `OPEN`.)* |

---

### G. Status

**`COMPLETED` *(Tahap 1 Selesai — Seluruh Arahan Pengguna Tercatat; Siap Persetujuan Rencana Tahap 2)***

- Audit Tahap 1 telah selesai 100% tanpa mutasi kode/docs/database.
- Rencana eksekusi **Tahap 2 — Finalisasi Business Rules dan Dokumentasi** telah diperbarui pada [phase-2-2-0-business-rules-plan.md](file:///C:/Users/MSI/.gemini/antigravity-cli/brain/694f6f10-8fdd-437a-9ef0-a89155df4107/phase-2-2-0-business-rules-plan.md) untuk mendapatkan persetujuan Anda sebelum saya memperbarui berkas di `docs/`.
