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

---

## Subfase 8.3.2 — Integrasi Formulir Pengajuan Aspirasi Publik (`/aspirasi/kirim`)

**Tanggal Selesai:** 2026-12-12  
**Status:** **Selesai & Terverifikasi** (Berhenti pada Stop Gate Subfase 8.3.2 sebelum Subfase 8.3.3)

### 1. Fitur yang Selesai
- **Metadata Publik Dinamis:** `src/app/aspirasi/kirim/page.tsx` memuat 4 domain metadata publik via `fetchPublicMetadataBundle()` (Fakultas, Program Studi *cascading* via `fetchPublicStudyPrograms(fakultasId)`, Lokasi Terdaftar, Kategori Aspirasi) dengan state loading, error (`EmptyErrorState` + retry), dan empty state jujur; **tidak** mengambil maupun menampilkan Unit Tujuan.
- **Tanpa Pemilihan Kategori Manual:** Sesuai `PublicAspirationCreateRequest` (`extra="forbid"`), form tidak merender input `kategori_id` dan menampilkan banner informasi bahwa kategori & Unit Tujuan internal diproses otomatis oleh sistem klasifikasi + validasi Koordinator Komisi I.
- **Tiga Opsi Lokasi Kejadian & Tanggal Opsional:** Radio opsi lokasi saling eksklusif (`none` | `registered` -> `lokasi_id` | `other` -> `lokasi_lainnya` `3–200` char) + input opsional `tanggal_kejadian` (`<= today WIB`).
- **Tiga Mode Identitas:** Pilihan mode eksplisit (Non-Anonim vs Anonim) mendukung Model 1 (Anonim; Email/WA opsional), Model 2 (Non-Anonim Tanpa Login; seluruh field opsional, validasi format & `EMAIL_NIM_MISMATCH` jika diisi), dan Model 3 (Login via `useAuth().user` auto-fill read-only Nama/NIM/Email + opsional Fakultas/Prodi/WA).
- **Cloudflare Turnstile & Upload Biner:** Widget `TurnstileCaptchaField` berbasis `NEXT_PUBLIC_TURNSTILE_SITE_KEY` (*fail-closed* tanpa site key/secret palsu + reset token otomatis tiap gagal/kedaluwarsa) dan upload lampiran biner `FormData` (`requestMultipart()`, ≤ 5 MB, whitelist ekstensi/MIME + validasi *magic bytes*).
- **Konfirmasi One-Time Access Code:** `SubmissionConfirmationCard` menampilkan `kode_pelacakan` + `kode_akses` satu kali **hanya** jika backend mengembalikannya (non-login), tanpa meletakkan `kode_akses` di URL, `localStorage`, `sessionStorage`, atau `console.log`.

### 2. File yang Berubah
- **Backend:** **Tidak ada perubahan kode aplikasi maupun skema DB** (hanya pembaruan `docs/implementation/phase-8.3-progress.md`).
- **Frontend:**
  - `src/app/aspirasi/kirim/page.tsx`
  - `src/config/env.ts`, `.env.example`
  - `src/features/aspirations/components/TurnstileCaptchaField.tsx` *(baru)*
  - `src/features/aspirations/components/SubmissionConfirmationCard.tsx` *(baru)*
  - `src/features/aspirations/utils/submissionValidation.ts` *(baru)*
  - `src/features/aspirations/index.ts`
  - `src/locales/id/pages.json`, `src/locales/en/pages.json`
  - `test/public-aspirations-integration.test.mjs`

### 3. Endpoint Backend & Environment Variable yang Dibutuhkan
- **Endpoint:** `GET /api/v1/meta/{faculties,study-programs,locations,categories}`, `POST /api/v1/public/aspirations` (melalui catch-all BFF `/api/v1/*`), dan `GET /api/v1/auth/me` (via `useAuth()`).
- **Environment Variable Frontend:** `NEXT_PUBLIC_TURNSTILE_SITE_KEY` (wajib diisi site key publik Cloudflare yang valid di `.env.local` untuk verifikasi browser nyata; jangan isi secret key).

### 4. Hasil Pengujian
- **Frontend:**
  - `npx.cmd next typegen`: exit `0` (`Types generated successfully`)
  - `.\node_modules\.bin\tsc.cmd --noEmit --incremental false`: exit `0` (`0` errors)
  - `npm.cmd run lint`: exit `0` (`0` errors, `0` warnings)
  - `node --test test/auth-integration.test.mjs test/master-users-integration.test.mjs test/public-aspirations-integration.test.mjs`: **37 passed, 0 failed, 0 skipped** across **12 suites** (`1819.52ms`).
- **Backend:** Tidak ada perubahan kode backend; tidak diperlukan migrasi database.

### 5. Referensi Commit Git & Status Push
- **Backend (`main`, lokal):** Tanpa perubahan kode backend; dokumen progres diperbarui pada commit lokal setelah `3c3e2b8` (Status Push: **`BLOCKED — NO REMOTE CONFIGURED`**).
- **Frontend (`main` → `origin/main`):** **`ade4cdf`** (`ade4cdf165f5cf9f8889d29c82f488289f8d040d`) — **Berhasil Push** (`f305a7b..ade4cdf main -> main`, `HEAD` sinkron dengan `origin/main`).

---

## Subfase 8.3.3 — Pelacakan Dua Faktor, Linimasa Publik & Survei Kepuasan (`/aspirasi/lacak`)

**Tanggal Selesai:** 2026-12-12
**Status:** **Selesai & Terverifikasi** (Berhenti pada Stop Gate Subfase 8.3.3 sebelum Subfase 8.3.4)

### 1. Fitur yang Selesai
- **Verifikasi Dua Faktor Eksplisit (`/aspirasi/lacak`):** Mengganti lookup 1-faktor + `SAMPLE_TICKETS` + auto-fetch saat mount dengan form dua faktor eksplisit (`kode_pelacakan` 4–30 karakter + `kode_akses` rahasia 6–128 karakter bertipe `password`) via `POST /api/v1/public/aspirations/track`. Parameter `?ticket=` hanya melakukan *prefill* input tiket tanpa mengirim permintaan otomatis dan mengabaikan parameter kode akses di URL.
- **Pembersihan Ketat Kode Akses (`finally`):** Baik pada form pelacakan (`page.tsx`) maupun form survei (`SatisfactionSurveyCard`), state `kode_akses` langsung dikosongkan dalam blok `finally` baik saat request berhasil maupun gagal, tidak dipertahankan untuk retry, dan tidak pernah disimpan ke URL, `localStorage`, `sessionStorage`, log, maupun pesan error.
- **6 Status Publik & Tiket Privat:** `publicStatusConfig.ts` memetakan seluruh 6 nilai `status_publik` kanonis backend (`Menunggu Verifikasi`, `Diverifikasi`, `Dalam Penanganan`, `Menunggu Tindak Lanjut`, `Selesai`, `Ditolak`) beserta fallback aman. Tiket privat (`is_publik === false`) tetap ditampilkan penuh setelah verifikasi dua faktor berhasil, dengan badge status visibilitas informasional dan **tanpa** field/label `unit_tujuan`.
- **Penanganan `410 ACCESS_CODE_EXPIRED` & Error Spesifik:** Error `410 ACCESS_CODE_EXPIRED` ditangani terpisah dari `401 ACCESS_CODE_INVALID` (penjelasan kedaluwarsa 30 hari pasca-penyelesaian tanpa auto-retry), bersama pemetaan terstruktur `422`, `429`, dan `503`.
- **Linimasa Publik & Survei Kepuasan (`PublicTimelineList` + `SatisfactionSurveyCard`):** Merender `public_timeline` kronologis (atau empty state bila kosong) serta form rating 1–5 bintang + `ulasan` opsional maks. 2.000 karakter (`POST /api/v1/public/aspirations/{ticketCode}/survey`). Pengguna non-login diminta konfirmasi ulang `kode_akses`; pengguna terautentikasi tidak diasumsikan otomatis sebagai pemilik tiket (`pelapor_id`), dan bila backend mengembalikan `403 FORBIDDEN_ACCESS` maka rating serta ulasan tetap dipertahankan sementara input `kode_akses` 2FA dibuka dan difokuskan tanpa retry otomatis.

### 2. File yang Berubah
- **Backend:** **Tidak ada perubahan kode aplikasi, schema, maupun migrasi DB** (hanya pembaruan `docs/implementation/phase-8.3-progress.md`).
- **Frontend:**
  - `src/app/aspirasi/lacak/page.tsx`
  - `src/features/aspirations/components/PublicTimelineList.tsx` *(baru)*
  - `src/features/aspirations/components/SatisfactionSurveyCard.tsx` *(baru)*
  - `src/features/aspirations/utils/publicStatusConfig.ts` *(baru)*
  - `src/features/aspirations/utils/trackingValidation.ts` *(baru)*
  - `src/features/aspirations/index.ts`
  - `src/locales/id/pages.json`, `src/locales/en/pages.json`
  - `test/public-aspirations-integration.test.mjs`

### 3. Hasil Pengujian
- **Frontend:**
  - `npx.cmd next typegen`: exit `0` (`Types generated successfully`)
  - `npx.cmd tsc --noEmit --incremental false`: exit `0` (`0` errors)
  - `npm.cmd run lint`: exit `0` (`0` errors, `0` warnings)
  - `node --test test\*.test.mjs`: **43 passed, 0 failed, 0 skipped** across **13 suites** (`1906.6829ms`).
- **Backend:** Tidak ada perubahan kode backend maupun migrasi database.

### 4. Referensi Commit Git & Status Push
- **Backend (`main`, lokal):** Dokumen progres diperbarui setelah `4fbc817` (Status Push: **`BLOCKED — NO REMOTE CONFIGURED`**).
- **Frontend (`main` → `origin/main`):** **`e6069e2`** (`e6069e286723d83822f9b71cd698a270891f8f9c`) — **Berhasil Push** (`ade4cdf..e6069e2 main -> main`, `HEAD` sinkron dengan `origin/main`).

---

## Subfase 8.3.4 — Integrasi Tabel Progres Publik & Statistik Publik (`/aspirasi/progres` & `/aspirasi/statistik`)

**Tanggal Selesai:** 2026-12-12
**Status:** **Selesai & Terverifikasi** (Berhenti pada Stop Gate Subfase 8.3.4 sebelum Subfase 8.3.5)

### 1. Hasil Audit Endpoint & Kesesuaian Kontrak
- **Tabel Progres Publik (`GET /api/v1/public/aspirations` + `GET /api/v1/meta/categories`):**
  - Menerima `page` (`>=1`), `limit` (`1..50`), `search` (ketat hanya `kode_pelacakan` & `judul`), `status` (tepat 6 nilai `status_publik`: `Menunggu Verifikasi`, `Diverifikasi`, `Dalam Penanganan`, `Menunggu Tindak Lanjut`, `Selesai`, `Ditolak`), `category_id`, dan `year` (UTC `2000..2100`), dengan response `{ data, meta }` (`total_pages = 0` saat kosong) bebas `unit_tujuan`, fakultas, dan PII.
  - Parameter client-side lama (`sort`, kolom `Unit Sasaran`, dan `Fakultas`) dipensiunkan karena tidak tersedia pada kontrak publik backend.
- **Statistik Publik (`GET /api/v1/public/aspirations/statistics`):**
  - Menerima parameter `period` UTC ketat (`"all"`, `"YYYY"`, atau `"YYYY-MM"`; selain itu mengembalikan `400 INVALID_PERIOD`).
  - Mengembalikan `period`, `summary` (`total_aspirasi`, `menunggu_verifikasi`, `sedang_diproses`, `selesai`, `ditolak`, `tingkat_penyelesaian_persen`, nullable `rata_rata_penyelesaian_hari`, `survei_total_responden`, nullable `survei_rata_rata_bintang`, `survei_status`), `by_category`, `by_status`, `by_location`, serta `monthly_trends`.

### 2. Fitur yang Selesai
- **Utilitas & Visualisasi Bersama (`publicPortalUtils.ts`, `PublicMonthlyTrendsSection.tsx`):** Menyediakan validator pembuat `period` UTC (`buildStatisticsPeriodParam`), 6 opsi status kanonis dari `publicStatusConfig.ts`, formatter lokal null-safe (`formatNullableDays`, `formatNullableStarRating`, `formatPublicNumber`, `formatPublicPercent`) tanpa menghitung ulang formula server, pemetaan error `400`/`422`/`429`/`503`, serta komponen tren bulanan responsif berbasis data server (tanpa dummy chart).
- **Halaman `/aspirasi/progres`:** Mengganti seluruh `getLocalizedAspirationData` & pagination client-side dengan `fetchPublicAspirationsFeed()` + `fetchPublicCategories()`, debounce pencarian `350ms`, `AbortController` + guard anti-race-condition, `DataPagination` server-side, expand linimasa publik (`PublicTimelineList`), state loading/empty/error + tombol coba lagi, serta link `?category_id=` & `/aspirasi/lacak?ticket=`.
- **Halaman `/aspirasi/statistik`:** Mengganti dataset statis `"2026/2027"`, SLA fiktif, dan Kampus 1–4 fiktif dengan `fetchPublicAspirationStatistics(period)` + filter Tahun & Bulan UTC, KPI lengkap termasuk rata-rata lama penyelesaian & skor survei nullable, distribusi status publik (`by_status`), kategori (`by_category`), lokasi terdaftar (`by_location`), tren bulanan UTC (`PublicMonthlyTrendsSection`), serta state loading/empty/error + retry.
- **Kamus i18n ID & EN (`pages.json`):** Diperbarui simetris untuk `aspirasiProgres` dan `aspirasiStatistik`.

### 3. File yang Berubah
- **Backend:** **Tidak ada perubahan kode aplikasi, schema, maupun migrasi DB** (hanya pembaruan `docs/implementation/phase-8.3-progress.md`).
- **Frontend:**
  - `src/app/aspirasi/progres/page.tsx`
  - `src/app/aspirasi/statistik/page.tsx`
  - `src/features/aspirations/components/PublicMonthlyTrendsSection.tsx` *(baru)*
  - `src/features/aspirations/utils/publicPortalUtils.ts` *(baru)*
  - `src/features/aspirations/index.ts`
  - `src/locales/id/pages.json`, `src/locales/en/pages.json`
  - `test/public-aspirations-integration.test.mjs`

### 4. Hasil Pengujian
- **Frontend:**
  - `npx.cmd next typegen`: exit `0` (`Types generated successfully`)
  - `npx.cmd tsc --noEmit --incremental false`: exit `0` (`0` errors)
  - `npm.cmd run lint`: exit `0` (`0` errors, `0` warnings)
  - `node --test test\*.test.mjs`: **48 passed, 0 failed, 0 skipped** across **14 suites** (`8190.7011ms`).
- **Backend:** Tidak ada perubahan kode backend maupun migrasi database.

### 5. Referensi Commit Git & Status Push
- **Backend (`main`, lokal):** Dokumen progres diperbarui setelah `73fdff5` (Status Push: **`BLOCKED — NO REMOTE CONFIGURED`**).
- **Frontend (`main` → `origin/main`):** **`5252ec5`** (`5252ec5eca3f761e3d935c4a28fddc07abdf113f`) — **Berhasil Push** (`e6069e2..5252ec5 main -> main`, `HEAD` sinkron dengan `origin/main`).

---

## Subfase 8.3.5 — Final Public API Migration, Account History (`/aspirasi/riwayat`) & Legacy Retirement

**Tanggal Selesai:** 2026-12-12
**Status:** **Selesai & Terverifikasi** (Stop Gate Phase 8.3.5 tercapai)

### 1. Hasil Audit Route, Mock & Dependensi
- **Dipensiunkan & Dihapus (0 pemanggil tersisa):**
  - `src/app/api/public/aspirations/route.ts` & `src/app/api/public/aspirations/[ticket]/route.ts` (`/api/public/*` digantikan penuh oleh `/api/v1/public/aspirations*`).
  - `API_ENDPOINTS.public` pada `src/config/env.ts`.
  - `src/features/landing/data/aspirations.data.ts`, `src/features/landing/types/aspiration.types.ts`, getter aspirasi dummy pada `src/features/landing/data/index.ts`, `getLocalizedAspirationData()` pada `src/i18n/localizedData.ts`, dan `ASPIRATION_STATUS_CONFIG` pada `src/features/landing/utils/statusConfig.ts` (tetap mempertahankan `LAW_STATUS_CONFIG`).
  - Indexing tiket fiktif dari `Navbar.tsx`.
- **Sengaja Dipertahankan (di luar cakupan Phase 8.3.5):**
  - Route internal `/api/dashboard/*` (11 route) & `src/features/dashboard/server/repository.ts` masih dipakai modul dashboard operasional (target fase 8.4/8.5).
  - Route retired `/api/auth/{login,logout,me}` (`503 AUTH_PROVIDER_UNCONFIGURED`) dipertahankan sesuai kontrak retirement Phase 8.1.

### 2. Fitur & Perbaikan yang Selesai
- **Backend — Penghapusan `unit_tujuan` pada `/api/v1/my/aspirations*` (Opsi B):**
  - Menghapus `unit_tujuan` dari `MyAspirationSummaryResponse` dan `MyAspirationDetailResponse` (`app/modules/aspirations/schemas.py`) serta dari proyeksi `AspirationService.list_my_aspirations()` & `get_my_aspiration_detail()` (`service.py`), sementara kolom/relasi DB serta workflow internal tetap utuh. Kontrak pada `docs/api-contract.md` dan regression test (`test_phase220_wave42_aspiration_submit_track.py`) diperbarui.
- **Frontend — Halaman Riwayat Aspirasi Mahasiswa (`/aspirasi/riwayat`):**
  - Halaman baru `src/app/aspirasi/riwayat/page.tsx` berbasis `useAuth()`, `fetchMyAspirations()`, dan `fetchMyAspirationDetail()` dengan pagination server-side (`DataPagination`), penanganan sesi kedaluwarsa (`mapMyAspirationApiError`), tampilan rincian & `PublicTimelineList`, serta penggunaan ulang `SatisfactionSurveyCard` (`isAuthenticated={true}`) tanpa `unit_tujuan`.
  - Penambahan tautan navigasi dari dropdown Aspirasi (`nav.data.ts`), hub `/aspirasi`, dan `SubmissionConfirmationCard` khusus pengiriman saat login (`!hasAccessCode`).
- **Frontend — Migrasi Sisa Mock Publik (`/aspirasi`, Beranda `/`, `Navbar`):**
  - `src/app/aspirasi/page.tsx` dan `AspirationMonitoringSection.tsx` (beserta `AspirationCategoryBreakdown.tsx` & `AspirationLedgerTable.tsx` di Beranda `/`) dimigrasikan ke `fetchPublicAspirationStatistics("all")` + `fetchPublicAspirationsFeed()` + `getPublicStatusMeta()`, bebas `unit_tujuan`, `targetUnit`, `faculty`, dan angka dummy.

### 3. File yang Dibuat, Diubah, dan Dihapus
- **Backend (`D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa`):**
  - `app/modules/aspirations/schemas.py`
  - `app/modules/aspirations/service.py`
  - `docs/api-contract.md`
  - `docs/implementation/phase-8.3-progress.md`
  - `test/test_phase220_wave42_aspiration_submit_track.py`
- **Frontend (`D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`):**
  - **Dibuat:** `src/app/aspirasi/riwayat/page.tsx`
  - **Dihapus:** `src/app/api/public/aspirations/route.ts`, `src/app/api/public/aspirations/[ticket]/route.ts`, `src/features/landing/data/aspirations.data.ts`, `src/features/landing/types/aspiration.types.ts`
  - **Diubah:** `src/app/page.tsx`, `src/app/aspirasi/page.tsx`, `src/config/env.ts`, `src/features/aspirations/{index.ts,types.ts,components/SubmissionConfirmationCard.tsx,utils/publicPortalUtils.ts}`, `src/features/dashboard/utils/workflow.ts`, `src/features/landing/components/aspiration/{AspirationMonitoringSection,AspirationCategoryBreakdown,AspirationLedgerTable}.tsx`, `src/features/landing/components/navbar/{Navbar,nav.data}.tsx|.ts`, `src/features/landing/{data/index.ts,types/index.ts,utils/statusConfig.ts}`, `src/i18n/localizedData.ts`, `src/locales/{id,en}/{common,home,pages}.json`, `test/{master-users-integration,public-aspirations-integration}.test.mjs`

### 4. Hasil Pengujian
- **Frontend:**
  - `npx.cmd next typegen`: exit `0` (`Types generated successfully`)
  - `npx.cmd tsc --noEmit --incremental false`: exit `0` (`0` errors)
  - `npm.cmd run lint`: exit `0` (`0` errors, `0` warnings)
  - `node --test test\*.test.mjs`: **52 passed, 0 failed, 0 skipped** across **15 suites** (`2350.3847ms`).
- **Backend (`pytest` pada DB uji terisolasi):**
  - `.\.venv\Scripts\pytest.exe -q`: **145 passed, 0 failed, 0 skipped** (`1 warning` bawaan Starlette/httpx, `250.19s`).
  - `.\.venv\Scripts\alembic.exe check`: exit `0` (`No new upgrade operations detected.`), `LEFTOVER_PYTEST_DBS: []`.

### 5. Referensi Commit Git & Status Push
- **Frontend (`main` → `origin/main`):** **`27eb4f5`** (`27eb4f5307c2d5d9462951d7b6c618c877f94047`) — **Berhasil Push** (`5252ec5..27eb4f5 main -> main`, `HEAD` sinkron dengan `origin/main`).
- **Backend (`main`, lokal saja):** Commit lokal setelah `7519979` (Status Push: **`BLOCKED — NO REMOTE CONFIGURED`**).

### 6. Catatan Gap & Risiko Terbuka
- Repository backend belum memiliki remote GitHub sehingga perubahan backend (`Opsi B` + dokumentasi) hanya di-commit secara lokal pada branch `main`.
- Route prototype internal `/api/dashboard/*` (11 route) dan `repository.ts` masih aktif untuk halaman dashboard operasional yang dijadwalkan untuk fase integrasi dashboard berikutnya.
