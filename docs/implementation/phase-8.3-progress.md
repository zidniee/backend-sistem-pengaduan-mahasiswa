# Progress Implementasi — Phase 8.3 (Public Aspiration Portal Integration)

Dokumen ini mencatat progres aktual per subfase (8.3.1–8.3.5), hasil verifikasi terukur, serta hash commit pada repositori backend dan frontend.

---

## Subfase 8.3.1 — Backend Public Contract Alignment (GAP-01 & GAP-03) & Frontend Service Layer

**Tanggal Selesai:** 2026-12-12  
**Status:** **Selesai & Terverifikasi** (Berhenti pada Stop Gate Subfase 8.3.1 sebelum lanjut ke Subfase 8.3.2)

### 1. Tujuan Pekerjaan
1. Menindaklanjuti keputusan **GAP-01** agar seluruh field identitas dan kontak pada **Model 2 (Non-Anonim Tanpa Login)** bersifat **opsional** secara menyeluruh di backend validation, schema, service, dokumentasi, dan regression tests.
2. Menindaklanjuti keputusan **GAP-03** dengan menghapus key `unit_tujuan` dari response publik `PublicFeedItemResponse` (`GET /api/v1/public/aspirations`) dan `PublicTrackItemResponse` (`POST /api/v1/public/aspirations/track`), serta menambahkan parameter filter read-only publik yang aman (`search`, `status`, `category_id`, `year`, `page`, `limit`).
3. Membangun konfigurasi endpoint dan service layer terpusat frontend (`src/features/aspirations/`) beserta unit/integration test tanpa mengubah UI halaman terlebih dahulu.
4. Mengamankan perubahan lokal Phase 8.1–8.2 dalam commit baseline terpisah sebelum membuat commit & push khusus Subfase 8.3.1.

### 2. Fitur yang Selesai
- **Backend — GAP-01 (Model 2 Identitas & Kontak Opsional):**
  - `AspirationService._resolve_identity_fields()` kini mengizinkan `nama_pelapor`, `nim_pelapor`, `email_pelapor`, `whatsapp_pelapor`, `fakultas_id`, dan `program_studi_id` bernilai `None`/kosong pada Model 2 (`is_anonymous=False`, tanpa sesi login), sambil tetap memvalidasi format ketika diisi dan memvalidasi kecocokan NIM-email apabila keduanya terisi (`EMAIL_NIM_MISMATCH`).
  - Tampilan daftar internal (`AspirationPrivacyPolicy.project_internal_list_reporter`) aman memproyeksikan pelapor tanpa nama menjadi `"Mahasiswa UMS"`.
- **Backend — GAP-03 (`unit_tujuan` Dihapus dari Response Publik & Filter Aman Publik):**
  - `PublicTrackItemResponse` dan `PublicFeedItemResponse` menghapus field `unit_tujuan` secara permanen (key tidak ada sama sekali pada JSON response).
  - Relasi dan data `unit_tujuan` di database serta seluruh endpoint internal (`/api/v1/dashboard/*`, `/api/v1/admin/meta/target-units`) tetap utuh.
  - `GET /api/v1/public/aspirations` mendukung query `search` (ketat hanya pada `kode_pelacakan` & `judul`, bebas *oracle* PII/isi/unit), `status` (terpetakan ke 6 status publik kanonis + tolak `422` bila invalid), `category_id`, `year` (UTC), `page`, dan `limit`.
- **Frontend — Konfigurasi & Service Layer `src/features/aspirations/`:**
  - Penambahan `API_ENDPOINTS.publicAspirations` dan `API_ENDPOINTS.myAspirations` di `src/config/env.ts` (`API_ENDPOINTS.public` dipertahankan sementara dengan `@deprecated` hingga Subfase 8.3.2–8.3.5).
  - Pembuatan `types.ts`, `publicAspirationService.ts`, `myAspirationService.ts`, dan `index.ts` menggunakan `requestJson()`/`requestMultipart()` (CSRF + single-flight refresh, tanpa `kode_akses` di URL/storage, tanpa `unit_tujuan` pada tipe publik).

### 3. File yang Berubah

#### Backend (`D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa`)
- `app/modules/aspirations/schemas.py`
- `app/modules/aspirations/service.py`
- `app/modules/aspirations/repository.py`
- `app/modules/aspirations/router.py`
- `test/test_phase220_wave42_aspiration_submit_track.py`
- `docs/PRD.md`, `docs/api-contract.md`, `docs/business-rules.md`, `docs/implementation/phase-8.3-progress.md`

#### Frontend (`D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`)
- `src/config/env.ts`
- `src/features/aspirations/types.ts` *(baru)*
- `src/features/aspirations/services/publicAspirationService.ts` *(baru)*
- `src/features/aspirations/services/myAspirationService.ts` *(baru)*
- `src/features/aspirations/index.ts` *(baru)*
- `test/public-aspirations-integration.test.mjs` *(baru)*

### 4. API Endpoint yang Digunakan atau Diubah
- **Diubah perilakunya (tanpa duplikasi endpoint):**
  - `POST /api/v1/public/aspirations` — Model 2 mengopsionalkan seluruh identitas & kontak pelapor.
  - `POST /api/v1/public/aspirations/track` — field `unit_tujuan` dihapus dari `PublicTrackItemResponse`.
  - `GET /api/v1/public/aspirations` — field `unit_tujuan` dihapus dari `PublicFeedItemResponse`; ditambah parameter `search`, `status`, `category_id`, `year`.
- **Dikonsumsi oleh service layer frontend:**
  - `POST /api/v1/public/aspirations`, `POST /api/v1/public/aspirations/track`, `POST /api/v1/public/aspirations/{ticketCode}/survey`, `GET /api/v1/public/aspirations`, `GET /api/v1/public/aspirations/statistics`, `GET /api/v1/my/aspirations`, `GET /api/v1/my/aspirations/{aspiration_id}`.

### 5. Perubahan Database / Migrasi
- **Tidak ada** perubahan skema database maupun migrasi Alembic baru.
- `alembic current` DB development (`db_pengaduan_aspirasi`) tetap utuh pada `1a2b3c4d5e08`, `alembic heads` pada `1a2b3c4d5e09`, dan `LEFTOVER_PYTEST_DBS: []`.

### 6. Hasil Pengujian
- **Backend Targeted (`test_phase220_wave42_aspiration_submit_track.py` & `test_phase220_wave44_workflow.py`):** **21 passed, 0 failed** (`25.35s`).
- **Backend Full Regression (`pytest -v` pada DB uji terisolasi):** **145 passed, 0 failed, 0 skipped** (`1 warning` bawaan Starlette/httpx, `279.51s`). `OpenAPI paths: 56`.
- **Frontend Checks (`D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`):**
  - `npx.cmd next typegen`: exit `0` (`Types generated successfully`).
  - `.\node_modules\.bin\tsc.cmd --noEmit --incremental false`: exit `0` (`0` errors).
  - `npm.cmd run lint`: exit `0` (`0` errors, `0` warnings).
  - `node --test test/auth-integration.test.mjs test/master-users-integration.test.mjs test/public-aspirations-integration.test.mjs`: **33 passed, 0 failed, 0 skipped** across **11 suites** (`1959.86ms`).

### 7. Temuan atau Kendala
- Repository backend belum memiliki remote GitHub (`git remote -v` kosong), sehingga sesuai konfirmasi pengguna, repository backend di-commit secara lokal (`main`) tanpa push remote.
- Perubahan lokal Phase 8.1–8.2 di kedua repositori terlebih dahulu diamankan dalam commit baseline terpisah (`4ea9fae` di backend dan `85c52cc` di frontend) sebelum commit Subfase 8.3.1 agar remote `origin/main` frontend tetap konsisten dan bebas error kompilasi.

### 8. Referensi Commit Git & Status Push
- **Backend (`main`, commit lokal saja — belum ada remote GitHub):**
  - Baseline Phase 8.2: `4ea9fae`
  - Kode, Test & Kontrak Subfase 8.3.1: `bde00d7` (`bde00d7c1f2091d2b45aa40b2d17392f5ed86645`)
  - Dokumen progres `phase-8.3-progress.md`: dicatat pada commit dokumen penutup Subfase 8.3.1.
- **Frontend (`main` → `origin/main` di `https://github.com/zidniee/sistem-pengaduan-aspirasi-mahasiswa.git`):**
  - Baseline Phase 8.1–8.2: `85c52cc`
  - Subfase 8.3.1: **`f305a7b`** (`f305a7bb0801ae9928876a0fe4b1e7b2709655e6`)
  - **Status Push GitHub (Frontend):** **Berhasil** (`7f7b75a..f305a7b main -> main`; `HEAD` sinkron dengan `origin/main`).

### 9. Acceptance Criteria Subfase 8.3.1
- [x] Seluruh field identitas & kontak Model 2 opsional konsisten di backend validation, schema, service, dokumentasi, dan tests.
- [x] Key `unit_tujuan` dihapus sepenuhnya dari `PublicFeedItemResponse` (`GET /api/v1/public/aspirations`) dan `PublicTrackItemResponse` (`POST /api/v1/public/aspirations/track`), sementara relasi DB & endpoint internal tetap utuh.
- [x] Parameter filter aman (`search`, `status`, `category_id`, `year`, `page`, `limit`) aktif di `GET /api/v1/public/aspirations` tanpa kebocoran PII/data privat.
- [x] Config endpoint & service layer `src/features/aspirations/` (`publicAspirationService.ts`, `myAspirationService.ts`, `types.ts`) siap digunakan untuk UI Subfase 8.3.2–8.3.4 dan teruji penuh.
- [x] Regression test backend (`145 passed`), frontend (`33 passed`), `tsc`, dan ESLint lulus; commit & push frontend selesai.
