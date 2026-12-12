# Readiness Audit & Rencana Implementasi — Phase 8.3 (Public Aspiration Portal Integration)

**Tanggal Audit:** 2026-12-12  
**Repositori Backend:** `D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa`  
**Repositori Frontend:** `D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`  
**Status:** **Read-Only Audit Selesai** — Nol perubahan pada source code aplikasi, skema DB, Alembic migration, `.env`, maupun repository frontend (menunggu persetujuan sebelum implementasi subfase 8.3).

---

## 1. Ringkasan Kondisi Backend

Hasil pemeriksaan langsung terhadap kode aktual (`app/modules/*/router.py`, `schemas.py`, `service.py`, `repository.py`, `attachments.py`, `privacy.py`, `app/core/*`) dan spek OpenAPI (`56` paths, `86` operations; baseline verifikasi sebelumnya `143 passed, 0 failed` pada DB uji terisolasi):

1. **`aspirations` (`app/modules/aspirations/`):**
   - Seluruh alur inti publik dan riwayat akun sudah tersedia dan berstatus `[Implemented]`:
     - `POST /api/v1/public/aspirations`: mendukung `application/json` dan `multipart/form-data` (`attachment` biner tunggal opsional), **3 mode identitas** (*Model 1 Anonim tanpa/dengan login*, *Model 2 Non-Anonim Tanpa Login*, *Model 3 Non-Anonim Dengan Login*), 3 opsi lokasi saling eksklusif (`lokasi_id` / `lokasi_lainnya` / none), `tanggal_kejadian` (`<= hari ini WIB`), `kategori_id = NULL`, `is_publik = false`, verifikasi CAPTCHA Turnstile sebelum tulis DB, penyimpanan file UUID privat di luar webroot, generasi tiket acak non-enumerable `ASP-UMS-YYYY-<8 alnum>`, generasi `kode_akses` 1x (disimpan HMAC-SHA256 pada `kode_akses_hash`, **hanya diterbitkan saat `current_user is None`**), dan pemanggilan ML *post-commit* (`ClassificationService.classify_after_submit()`).
     - `POST /api/v1/public/aspirations/track`: pelacakan 2 faktor via JSON body `{ kode_pelacakan, kode_akses }`, verifikasi *constant-time*, proteksi *brute-force* per-tiket di Redis (`10/15minute`), penegakan kedaluwarsa `selesai_pada + 30 hari` (`410 ACCESS_CODE_EXPIRED`), mengembalikan linimasa publik (`tampil_publik=true`), `survey_submitted`, dan `can_submit_survey` tanpa PII.
     - `POST /api/v1/public/aspirations/{ticketCode}/survey`: survei kepuasan bintang `1..5` + ulasan opsional maksimal `1x` pasca-`Selesai`, terverifikasi lewat sesi akun pemilik (`pelapor_id == current_user.id`) **atau** pasangan `kode_akses` dalam jendela 30 hari.
     - `GET /api/v1/public/aspirations`: daftar terpaginasi `{ data, meta }` khusus aspirasi berstatus kurasi `is_publik = true` tanpa PII, tanpa kontak, dan hanya timeline `tampil_publik = true` (saat ini **hanya menerima query `page` & `limit`**).
     - `GET /api/v1/public/aspirations/statistics`: agregasi publik bebas PII dengan filter `?period=all|YYYY|YYYY-MM` (UTC). Mengelompokkan `lokasi_lainnya` menjadi bucket generik `"Lokasi Lainnya"` dan `kategori_id=NULL` menjadi `"Belum Dikategorikan"`.
     - `GET /api/v1/my/aspirations` & `GET /api/v1/my/aspirations/{aspiration_id}`: riwayat permanen akun terautentikasi (`CurrentUser`, `pelapor_id == user.id`), termasuk kiriman anonim milik akun tersebut.
2. **`classification` (`app/modules/classification/`):**
   - Pipeline `LinearSVC` + `TfidfVectorizer` + `CalibratedClassifierCV` berjalan **setelah `commit()` aspirasi** melalui `ClassificationService.classify_after_submit()`, menyimpan 3 prediksi (`kategori`, `urgensi`, `unit_tujuan`) ke tabel terpisah `prediksi_ml` dengan status validasi awal `pending`.
   - Kegagalan inferensi/model tercatat aman dengan `status_inferensi = 'gagal'` tanpa membatalkan aspirasi (`ml_status = "gagal"`/`"deferred"` pada respons submit).
   - Validasi & re-klasifikasi HITL hanya tersedia di rute internal `/api/v1/dashboard/aspirations/{id}/classification*` dan `/reclassify` (`classification.validate`). Mahasiswa tidak pernah memilih kategori atau Unit Tujuan.
3. **`workflow` (`app/modules/workflow/`):**
   - Antrean verifikasi intake, kurasi publikasi `is_publik`, promosi kasus, penugasan PIC, pembaruan progres (termasuk `tampil_publik` untuk linimasa pelapor), dan unduhan lampiran biner terautentikasi `GET /api/v1/dashboard/attachments/{attachment_id}/download` (BOLA PIC / `koordinator`) sudah lengkap.
4. **`auth` (`app/modules/auth/`):**
   - Autentikasi Cookie `HttpOnly` (`dpm_ums_session`, `dpm_ums_refresh`) + CSRF double-submit (`dpm_ums_csrf` / `X-CSRF-Token`).
   - `OptionalCurrentUser` pada `POST /api/v1/public/aspirations` & `POST .../survey` bersifat **fail-closed**: jika cookie `dpm_ums_session` ada namun kedaluwarsa/tidak valid, backend mengembalikan `401` (bukan menurunkan status ke guest secara diam-diam).
   - `AuthUserResponse` (`GET /api/v1/auth/me`) mengembalikan `id`, `nama`, `email`, `role`, `role_label`, `nomor_induk`, `status_aktif`, `komisi`, `jabatan`, `fakultas` (nama string), `prodi` (nama string), `permissions`. Belum menyertakan `fakultas_id`, `program_studi_id`, atau `nomor_whatsapp` secara eksplisit di respons `/auth/me`.
5. **`master` (`app/modules/master/`):**
   - Pasca-remediasi `AUD-82-01`, jalur publik `/api/v1/meta/*` menyediakan tepat **4 domain formulir publik**: `faculties`, `study-programs` (`?fakultas_id=`), `locations`, dan `categories` *(catatan: categories ada di master/aspirations, bukan dipilih mahasiswa saat submit).*
   - Daftar `unit_tujuan` telah dipindahkan ke jalur internal terautentikasi `GET /api/v1/dashboard/meta/target-units` (`require_any_permission` 7 izin operasional) dan tidak terekspos ke publik.
6. **`dashboard` (`app/modules/dashboard/`):**
   - Terkunci RBAC (`dashboard.view`) untuk `GET /api/v1/dashboard/summary` dan `/team`, terpisah penuh dari konsumsi publik.

---

## 2. Ringkasan Kondisi Frontend

Hasil audit langsung terhadap halaman publik, Route Handler, komponen, konfigurasi, dan service di `D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`:

1. **Infrastruktur Siap Pakai (Phase 8.1 & 8.2):**
   - Catch-all same-origin BFF proxy `src/app/api/v1/[...path]/route.ts` (`proxyToBackendCatchAll`) telah mendukung JSON, `multipart/form-data` streaming (tanpa merusak *boundary*), binary download, dan penerusan `Cookie`, `Origin`, `Referer`, `X-CSRF-Token`, `Set-Cookie`, serta `Retry-After`.
   - `src/features/auth/services/httpClient.ts` telah menyediakan `requestJson()`, `requestMultipart()`, `requestBlob()`, injeksi otomatis `X-CSRF-Token` pada mutasi bila cookie CSRF tersedia, serta *single-flight silent refresh* yang sudah memiliki daftar pengecualian `NON_SESSION_401_CODES` (`ACCESS_CODE_INVALID`, `SURVEY_AUTH_REQUIRED`, `CAPTCHA_INVALID`) dan `isPublicNonSessionEndpoint()`.
   - `src/features/master/services/metadataService.ts` sudah menyediakan `fetchPublicMetadataBundle()` untuk 4 domain metadata publik (`/api/v1/meta/faculties`, `study-programs`, `locations`, `categories`).
2. **Halaman Publik Aspirasi yang Masih Prototipe / Mock:**
   - `/aspirasi/kirim` ([kirim/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/kirim/page.tsx)):
     - Masih memanggil `fetch(apiUrl(API_ENDPOINTS.public.aspirations))` (`/api/public/aspirations`) memakai JSON.
     - Masih merender dropdown kategori (`categoryIndex`) dan kampus statis (`campusIndex`) yang bertentangan dengan aturan bisnis (`mahasiswa` tidak memilih kategori; master `kampus` diganti 3 opsi `lokasi_kejadian`).
     - Masih memaksa seluruh field non-anonim termasuk `prodi` wajib (`!formData.prodi.trim()`), menggunakan daftar `k.faculties` statis (bukan `/api/v1/meta/faculties` & `study-programs`), belum punya input `tanggal_kejadian`, belum punya widget Cloudflare Turnstile (`captcha_token`), hanya mengirim metadata file (bukan `FormData` biner), dan belum mendukung auto-fill akun login (Model 3) maupun tampilan satu kali `kode_akses` pada layar sukses.
   - `/aspirasi/lacak` ([lacak/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/lacak/page.tsx)):
     - Masih memanggil `GET /api/public/aspirations/${ticket}` dengan `?ticket=...` 1 faktor + fallback data statis `getLocalizedAspirationData(locale)`.
     - Belum memiliki input `kode_akses`, belum memanggil `POST /api/v1/public/aspirations/track`, masih menampilkan tombol `SAMPLE_TICKETS` fiktif, masih merender 4 tahap timeline hardcoded statis alih-alih array `public_timeline` dari backend, dan belum memiliki UI survei kepuasan (`POST /api/v1/public/aspirations/{ticketCode}/survey`).
   - `/aspirasi/progres` ([progres/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/progres/page.tsx)):
     - 100% statis dari `getLocalizedAspirationData(locale)` dengan pagination client-side `paginateItems()`.
   - `/aspirasi/statistik` ([statistik/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/statistik/page.tsx)):
     - 100% statis dari `getLocalizedAspirationData(locale)`, memakai pilihan periode hardcoded `"2026/2027"` / `"2025/2026"` dan metrik SLA statis.
   - `/aspirasi` ([aspirasi/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/page.tsx)), Homepage `/` ([page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/page.tsx)) (`AspirationMonitoringSection`), dan Global Search di [Navbar.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/landing/components/navbar/Navbar.tsx):
     - Semuanya masih membaca `getLocalizedAspirationData(locale)`.
   - `/aspirasi/alur` ([alur/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/alur/page.tsx)):
     - Halaman informasional statis SOP & FAQ (perlu tinjauan teks i18n bila masih menyebut pilih kategori manual atau lacak 1 faktor tanpa kode akses).
   - **Portal Riwayat Mahasiswa Login (`/api/v1/my/aspirations`):**
     - Belum ada halaman frontend khusus riwayat aspirasi milik mahasiswa yang sedang login, maupun integrasi UI survei dari riwayat akun.

---

## 3. Inventaris Endpoint yang Tersedia (OpenAPI & Kode Aktual)

| Method | Path | Auth / Permission | CSRF | Rate Limit | Catatan Kontrak Aktual |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `GET` | `/api/v1/meta/faculties` | Publik | Tidak | Global `60/minute` | `{ faculties: [{ id, kode, nama }] }` (aktif, non-deleted) |
| `GET` | `/api/v1/meta/study-programs` | Publik | Tidak | Global `60/minute` | Query opsional `?fakultas_id=`; `{ study_programs: [{ id, fakultas_id, kode, nama, jenjang }] }` |
| `GET` | `/api/v1/meta/locations` | Publik | Tidak | Global `60/minute` | `{ locations: [{ id, nama_gedung, lantai, keterangan }] }` |
| `GET` | `/api/v1/meta/categories` | Publik | Tidak | Global `60/minute` | `{ categories: [...] }` *(untuk filter/statistik publik, **bukan** input kirim aspirasi)* |
| `POST` | `/api/v1/public/aspirations` | `OptionalCurrentUser` (fail-closed jika cookie invalid/expired) | **`require_csrf`** (`Origin`/`Referer` + double-submit bila ada cookie auth) | `5/15minute` (`public_submit`) + Global | Terima JSON atau `multipart/form-data` (`attachment` ≤ 5 MB: jpg/jpeg/png/webp/pdf + magic bytes). Return `201`: `kode_pelacakan`, `kode_akses` (1x khusus guest), `kode_akses_notice`, `ml_status`, dll. |
| `POST` | `/api/v1/public/aspirations/track` | Publik (2-Faktor: Tiket + Kode Akses di JSON body) | Tidak | `30/minute` IP + `10/15minute` per-tiket Redis | Return `200`: `{ item, public_timeline, survey_submitted, can_submit_survey }`. Error: `401 ACCESS_CODE_INVALID`, `410 ACCESS_CODE_EXPIRED`, `429`. |
| `POST` | `/api/v1/public/aspirations/{ticketCode}/survey` | `OptionalCurrentUser` (sesi pemilik **atau** `kode_akses` di body) | **`require_csrf`** | `30/minute` (`public_track`) + `10/15minute` per-tiket | Status wajib `Selesai`, maksimal 1x (`409 SURVEY_ALREADY_SUBMITTED` / `SURVEY_NOT_ELIGIBLE`). |
| `GET` | `/api/v1/public/aspirations` | Publik | Tidak | Global `60/minute` | Query **`page`**, **`limit`** (`1..50`). Hanya `is_publik=true`, return `{ data: PublicFeedItemResponse[], meta: PaginationMeta }`. |
| `GET` | `/api/v1/public/aspirations/statistics` | Publik | Tidak | Global `60/minute` | Query `?period=all|YYYY|YYYY-MM`. Return `{ period, summary, by_category, by_status, by_location, monthly_trends }`. |
| `GET` | `/api/v1/my/aspirations` | `CurrentUser` (cookie HttpOnly) | Tidak | Global `60/minute` | Query `page`, `limit` (`1..50`). Return `{ data: MyAspirationSummaryResponse[], meta }`. |
| `GET` | `/api/v1/my/aspirations/{aspiration_id}` | `CurrentUser` (`pelapor_id == user.id`) | Tidak | Global `60/minute` | Return `MyAspirationDetailResponse` (404 bila bukan milik user). |
| `GET` | `/api/v1/auth/me` | `CurrentUser` | Tidak | Global `60/minute` | Profil user (`id`, `nama`, `email`, `role`, `nomor_induk`, `fakultas`, `prodi`, `permissions`). |

---

## 4. Matriks Integrasi Fitur

| Fitur | Backend Endpoint | Frontend Existing | Status Integrasi | Gap |
| :--- | :--- | :--- | :---: | :--- |
| Dropdown Metadata Formulir (Fakultas, Prodi, Lokasi) | `GET /api/v1/meta/faculties`, `/study-programs`, `/locations` | `fetchPublicMetadataBundle()` sudah ada; `kirim/page.tsx` belum memakainya | **PARTIAL** | `kirim/page.tsx` masih memakai `k.faculties`, `k.campuses`, `k.categories` statis; belum memakai `metadataService`. |
| Pengajuan Aspirasi (3 Mode + Multipart + CAPTCHA) | `POST /api/v1/public/aspirations` | `POST /api/public/aspirations` di `kirim/page.tsx` | **PROTOTYPE** | Skema request berbeda total; belum multipart, belum 3 opsi lokasi + `tanggal_kejadian`, belum Turnstile CAPTCHA, belum auto-fill login & display 1x `kode_akses`. |
| Konfirmasi Pengajuan & Kode Akses Rahasia | Response `201` (`kode_pelacakan`, `kode_akses`) | Layar konfirmasi `kirim/page.tsx` | **PROTOTYPE** | Hanya menampilkan `submittedTicket`; belum menampilkan `kode_akses` 1x dengan tombol salin + peringatan masa berlaku 30 hari, serta belum mendukung alur pelapor login tanpa `kode_akses`. |
| Pelacakan Aspirasi 2-Faktor (Guest) | `POST /api/v1/public/aspirations/track` | `GET /api/public/aspirations/[ticket]` di `lacak/page.tsx` | **PROTOTYPE** | Masih 1-faktor lewat URL query & fallback mock data; belum input `kode_akses`, belum tangani `401`/`410`/`429`, belum render `public_timeline` dinamis. |
| Survei Kepuasan Pasca-Selesai | `POST /api/v1/public/aspirations/{ticketCode}/survey` | Belum ada UI maupun service | **NOT IMPLEMENTED (FE)** | Perlu komponen survei bintang 1–5 + ulasan di halaman `/aspirasi/lacak` (mode 2FA) dan detail `/my/aspirations` (mode login) saat `can_submit_survey = true`. |
| Publikasi Aduan (`/aspirasi/progres`) | `GET /api/v1/public/aspirations` | `getLocalizedAspirationData()` di `progres/page.tsx` | **PROTOTYPE** | Halaman masih mock client-side; filter `search`, `status`, `kategori`, `year`, `sort` di UI belum didukung parameter query backend (backend hanya terima `page` & `limit`). |
| Statistik Publik (`/aspirasi/statistik` & Hub/Homepage) | `GET /api/v1/public/aspirations/statistics` | `getLocalizedAspirationData()` di `statistik/page.tsx`, `aspirasi/page.tsx`, `src/app/page.tsx` | **PROTOTYPE** | Opsi filter periode hardcoded (`2026/2027`), metrik SLA statis, dan data homepage/hub belum membaca agregat backend nyata (`summary`, `by_category`, `by_status`, `by_location`, `monthly_trends`). |
| Riwayat Aspirasi Pengguna Login | `GET /api/v1/my/aspirations` & `/{id}` | Belum ada halaman atau service frontend | **NOT IMPLEMENTED (FE)** | Perlu service + halaman riwayat permanen mahasiswa terautentikasi (termasuk aspirasi anonim milik sendiri & akses detail/survei) serta tautan navigasi bagi pengguna yang login. |
| Klasifikasi ML + HITL + Workflow Komisi I | `/api/v1/dashboard/aspirations*`, `/classification*` | Masih Phase 8.4 (out of scope Phase 8.3) | **OUT OF SCOPE (8.4)** | Tidak diubah pada Phase 8.3; pastikan submit publik tetap masuk antrean intake dengan `kategori_id=NULL` & `ml_status` post-commit. |

---

## 5. Daftar Prototype API & Mock State yang Harus Dipensiunkan

| Aset Prototipe Frontend | Pemanggil Saat Ini | Rencana Pensiun / Tindakan Phase 8.3 |
| :--- | :--- | :--- |
| `src/app/api/public/aspirations/route.ts` | `src/app/aspirasi/kirim/page.tsx` | Pensiunkan dengan `503 PROTOTYPE_ROUTE_RETIRED` (pola yang sama dengan `/api/auth/*` yang dipensiunkan) atau hapus setelah seluruh caller berpindah ke `/api/v1/public/aspirations`. Disarankan return `503` (zero caller test) agar aman dari regresi tidak sengaja. |
| `src/app/api/public/aspirations/[ticket]/route.ts` | `src/app/aspirasi/lacak/page.tsx` | Pensiunkan (`503 PROTOTYPE_ROUTE_RETIRED`) setelah `/aspirasi/lacak` beralih ke `POST /api/v1/public/aspirations/track`. |
| `API_ENDPOINTS.public.aspirations` & `aspirationByTicket` (`src/config/env.ts`) | `kirim/page.tsx`, `lacak/page.tsx` | Ganti/pindahkan ke grup `API_ENDPOINTS.publicAspirations` & `API_ENDPOINTS.myAspirations` yang mengarah ke `/api/v1/public/aspirations*` dan `/api/v1/my/aspirations*`. |
| `getLocalizedAspirationData()` (`src/i18n/localizedData.ts` -> `src/data`) | `src/app/page.tsx`, `aspirasi/page.tsx`, `lacak/page.tsx`, `progres/page.tsx`, `statistik/page.tsx`, `Navbar.tsx` | Putuskan ketergantungan seluruh halaman `/aspirasi/*` dari mock `getLocalizedAspirationData`; untuk `src/app/page.tsx` (`AspirationMonitoringSection`) & `Navbar.tsx`, migrasikan sumber aspirasi publik ke API nyata dengan fallback graceful/empty state jujur (tanpa tiket fiktif). |
| *(Catatan Ketergantungan Silang Phase 8.4)* `src/features/dashboard/server/repository.ts` (`submitAspirationRecord`, `getCoordinatorStore`) | `src/app/api/dashboard/*` (11 route dashboard) | **JANGAN dihapus** pada Phase 8.3 karena masih dipakai oleh `/api/dashboard/*` hingga Phase 8.4–8.5! Cukup putuskan pemanggilnya dari `/api/public/*`. |

---

## 6. Gap Backend dan Frontend (Temuan Penting untuk Keputusan)

### GAP-01 — Aturan Opsionalitas Identitas pada Mode Non-Anonim Tanpa Login (KLARIFIKASI WAJIB)
- **Fakta Aktual Backend & Dokumentasi (`DECIDED`):**
  - `docs/business-rules.md` §3.2 (`DECIDED`) dan `AspirationService._resolve_identity_fields` (`app/modules/aspirations/service.py:317-420`) menetapkan:
    - **Model 1 (`is_anonymous = true`):** Semua identitas tidak tampil (`NULL`), sedangkan `email_pelapor` & `whatsapp_pelapor` **opsional**.
    - **Model 2 (`is_anonymous = false`, tanpa login):** `nama_pelapor` (min 2 karakter), `nim_pelapor`, `email_pelapor` (wajib `<nim>@student.ums.ac.id` dan local-part cocok dengan `nim_pelapor`), dan `whatsapp_pelapor` berstatus **WAJIB**; hanya `fakultas_id` dan `program_studi_id` yang opsional.
    - **Model 3 (`is_anonymous = false`, dengan login):** Identitas diambil otomatis dari akun (`pelapor_id`), sementara `fakultas_id`, `program_studi_id`, dan `whatsapp_pelapor` opsional.
- **Pertanyaan / Inkonsistensi terhadap Prompt §4:** Prompt §4 menyebut *"Semua data identitas dan kontak bersifat opsional: Nama lengkap, NIM, Fakultas, Program studi, Email mahasiswa UMS, WhatsApp"*.
- **Dampak & Rekomendasi:** Mengikuti aturan `DECIDED` dan guardrail *"Jangan mengubah kebijakan keamanan/business rules yang sudah ada tanpa analisis dampak"*, secara default Phase 8.3 mempertahankan validasi backend **3 mode** saat ini (di `kirim/page.tsx`: perbaiki bug prototipe yang sebelumnya memaksa `prodi` wajib, jadikan `fakultas_id` & `program_studi_id` **opsional**, dan pada mode anonim seluruh kontak opsional). Jika Anda memang menghendaki perubahan kebijakan **Model 2** agar `nama`/`nim`/`email`/`whatsapp` juga boleh dikosongkan saat non-anonim tanpa login, keputusan tersebut harus disetujui eksplisit terlebih dahulu sebelum mengubah `AspirationService._resolve_identity_fields`.

### GAP-02 — Cloudflare Turnstile CAPTCHA (`CAPTCHA_ENABLED=True` di Backend vs Ketiadaan Widget Frontend)
- Backend mewajibkan `captcha_token` sebelum penyimpanan DB (`CAPTCHA_REQUIRED` `400` jika kosong, `CAPTCHA_INVALID` `422` jika ditolak Cloudflare siteverify, `CAPTCHA_UNAVAILABLE` `503` jika secret tidak ada / Cloudflare gagal).
- Frontend belum memiliki `NEXT_PUBLIC_TURNSTILE_SITE_KEY`, script/komponen Turnstile (termasuk handling CSP / script loader atau state non-aktif pada test lokal saat `CAPTCHA_ENABLED=false`), maupun penaganan ulang token (Turnstile token bersifat sekali pakai dan harus di-reset setiap gagal submit!).
- **Penting untuk Pengembangan Lokal:** Apabila developer menjalankan backend lokal dengan `CAPTCHA_ENABLED=true` tanpa secret/sitekey, semua submit akan mengembalikan `503 CAPTCHA_UNAVAILABLE`. Perlu dokumentasi/env `NEXT_PUBLIC_TURNSTILE_SITE_KEY` (opsional pada dev bila `CAPTCHA_ENABLED=false`, wajib di staging/production).

### GAP-03 — Gap Endpoint `GET /api/v1/public/aspirations` vs Kontrol Filter `/aspirasi/progres`
- Frontend `/aspirasi/progres` saat ini menampilkan toolbar: Search teks, Filter Status, Filter Kategori, Filter Tahun, dan Sort (`newest`, `progress`, `code`).
- Backend `GET /api/v1/public/aspirations` saat ini **hanya** menerima `?page=&limit=` (`max 50`), tanpa filter `search`, `status`, `kategori_id`, `year`, maupun `sort`, serta `PublicFeedItemResponse` tidak mengirim `fakultas` (demi privasi).
- **Opsi Desain (Pilih sebelum 8.3.3):**
  - *Opsi A (Zero Backend Change):* Sesuaikan `/aspirasi/progres` dengan kontrak backend saat ini (`page` & `limit` server-side) dan hapus filter non-didukung agar tidak terjadi *misleading client-side filter* antarhalaman pagination.
  - *Opsi B (Minimal Backend Query Enhancement):* Tambahkan query filter `search` (strictly `kode_pelacakan`/`judul` — **bukan** isi/identitas), `status`, `kategori_id`, dan `year` pada `GET /api/v1/public/aspirations` secara aman tanpa membocorkan PII atau baris `is_publik=false`.

### GAP-04 — Auto-Fill Model 3 & Akses Akun `mahasiswa` di Frontend
- `AuthUserResponse` (`/api/v1/auth/me`) saat ini hanya mengembalikan string `fakultas` dan `prodi`, bukan `fakultas_id`, `program_studi_id`, atau `nomor_whatsapp` dari `profil_mahasiswa`. Namun di backend (`AspirationService._resolve_identity_fields`), saat user terautentikasi mengirim non-anonim, backend otomatis membaca `current_user.nama`, `current_user.nomor_induk`, `current_user.email`, dan `current_user.profil_mahasiswa`.
- Pada frontend, jika mahasiswa login di `/aspirasi/kirim`, form sebaiknya menampilkan ringkasan identitas terautentikasi (Nama, NIM, Email, Fakultas/Prodi sebagai *read-only* / pre-filled info dengan opsi tetap mengizinkan mode "Kirim sebagai Anonim" sesuai Model 1b!).

### GAP-05 — Publikasi Sumber Mock Homepage (`src/app/page.tsx`) & `Navbar.tsx`
- Homepage `AspirationMonitoringSection` dan pencarian cepat `Navbar.tsx` masih memanggil `getLocalizedAspirationData(locale)` yang berisi tiket & angka fiktif (`ASP-UMS-2026-0412`, `184` total). Mengganti `/aspirasi/*` saja tanpa menyelaraskan `AspirationMonitoringSection` dan `Navbar.tsx` akan menyisakan inkonsistensi angka antara `/` vs `/aspirasi/statistik` vs `/aspirasi/progres`.

### GAP-06 — Konten UI `/aspirasi/alur` & Kamus i18n
- Beberapa teks/terjemahan di `src/locales/` dan `/aspirasi/kirim` masih merujuk konsep lama (memilih kategori secara manual oleh pelapor, memilih "Kampus", dan melacak hanya dengan kode tiket tanpa kode akses). Perlu pembaruan label ID & EN agar konsisten dengan ML *auto-categorization* + pelacakan 2 faktor.

---

## 7. Risiko Keamanan dan Privasi

1. **Perlindungan CSRF saat User Terautentikasi Mengirim dari Halaman Publik (`REQUIRE_CSRF`):**
   - `POST /api/v1/public/aspirations` dan `POST /api/v1/public/aspirations/{ticketCode}/survey` memasang `Depends(require_csrf)`. Jika user memiliki cookie sesi/CSRF aktif di browser, backend **mewajibkan** header `X-CSRF-Token` dan asal `Origin`/`Referer` yang diizinkan, serta `OptionalCurrentUser` akan membalas `401` apabila access cookie kedaluwarsa.
   - **Mitigasi wajib:** Klien publik WAJIB memakai `requestMultipart()` / `requestJson()` (bukan `fetch()` mentah!) karena helper tersebut sudah otomatis melampirkan `credentials: "include"`, `X-CSRF-Token` saat cookie CSRF ada, serta *single-flight refresh* bila cookie sesi kedaluwarsa (tetapi **tidak** me-refresh bila `CAPTCHA_INVALID`, `ACCESS_CODE_INVALID`, atau `SURVEY_AUTH_REQUIRED`). Catatan tambahan: `requestMultipart()` memanggil `runWithSilentRefresh`, pastikan `isPublicNonSessionEndpoint()` **tidak** memblokir refresh ketika `POST /api/v1/public/aspirations` atau `.../survey` menerima `401 TOKEN_EXPIRED` (saat ini `isPublicNonSessionEndpoint` memang hanya mengembalikan `true` untuk `GET /api/v1/public/aspirations`, `/track`, dan `/statistics`, sehingga `POST /public/aspirations` & `/survey` aman!).
2. **Larangan `kode_akses` di URL, Cache, maupun Log:**
   - `/aspirasi/lacak` saat ini menggunakan `router.replace('/aspirasi/lacak?ticket=...')`. Query `?ticket=` diperbolehkan **hanya** untuk `kode_pelacakan` sebagai prefill input nomor tiket. **`kode_akses` tidak boleh pernah diletakkan pada URL query/path, `localStorage`, `sessionStorage`, maupun dikirim dalam GET request.**
   - `kode_akses` pada konfirmasi submit (`kirim/page.tsx`) hanya tersimpan di React state sementara layar konfirmasi, dengan peringatan agar pelapor mencatatnya sebelum menutup halaman.
3. **Pencegahan Enumeration & Brute-Force Pelacakan:**
   - Backend membatasi `public_track` (`30/minute` IP + `10/15minute` per-tiket Redis). Jangan pernah melakukan *auto-submit* tracking saat halaman dibuka hanya bermodal `?ticket=` tanpa `kode_akses` (mencegah percobaan gagal sia-sia atau kebocoran UX).
   - Tampilkan pesan error `401 ACCESS_CODE_INVALID`, `410 ACCESS_CODE_EXPIRED`, dan `429 RATE_LIMIT_EXCEEDED` (`Retry-After`) apa adanya tanpa menebak apakah tiket ada atau tidak.
4. **Validasi & Akses Lampiran Biner:**
   - Validasi client-side di `kirim/page.tsx` harus konsisten dengan backend: opsional, maks. `5 MB`, tipe `JPG/JPEG/PNG/WEBP/PDF` (`accept=".jpg,.jpeg,.png,.webp,.pdf,image/jpeg,image/png,image/webp,application/pdf"`), dan **wajib** menangani `413 PAYLOAD_TOO_LARGE` dan `415 UNSUPPORTED_MEDIA_TYPE` (magic bytes tidak cocok) dari server.
   - Jangan menambahkan endpoint unduh lampiran publik pada Phase 8.3: unduhan lampiran hanya tersedia untuk internal Komisi I (`GET /api/v1/dashboard/attachments/{attachment_id}/download` dengan BOLA PIC). Pelapor di `/my/aspirations` dan `/lacak` hanya melihat `lampiran_count` sesuai skema backend saat ini.
5. **Privasi `unit_tujuan` & Data Publik:**
   - Pada formulir pengajuan (`kirim/page.tsx`), **tidak ada** input `unit_tujuan` maupun `kategori_id`.
   - Di `/aspirasi/progres` dan `AspirationMonitoringSection`, data bersumber eksklusif dari `GET /api/v1/public/aspirations` (`is_publik = true` saja) dan `GET /api/v1/public/aspirations/statistics` (agregat aman bebas PII).
   - Catatan penting: `PublicTrackItemResponse` dan `PublicFeedItemResponse` memang mengembalikan `unit_tujuan` hasil proses internal setelah di-resolve/kurasi; namun daftar master seluruh `unit_tujuan` tetap terisolasi hanya untuk pengguna internal berizin (`GET /api/v1/dashboard/meta/target-units`) dan tidak boleh diakses dari halaman publik.
6. **Validasi Batas Timeout BFF Proxy & Upload:**
   - `bffAuthProxy.ts` memiliki `DEFAULT_PROXY_TIMEOUT_MS = 30_000` dan meneruskan stream `multipart/form-data` secara aman untuk file ≤ 5 MB. Pastikan uji integrasi memverifikasi `requestMultipart("/api/v1/public/aspirations", formData)` melalui `proxyToBackendCatchAll`.

---

## 8. Rekomendasi Urutan Implementasi (Subfase Kecil)

Implementasi disarankan dipecah menjadi 5 subfase inkremental yang dapat diuji secara terisolasi:

1. **Subfase 8.3.1 — Kontrak Types, Konfigurasi & Service Layer Terpusat (Fondasi Tanpa Ubah UI)**
   - Tambahkan endpoint & types TypeScript di `src/config/env.ts` + modul baru `src/features/aspirations/` (`types.ts`, `services/publicAspirationService.ts`, `services/myAspirationService.ts`, `index.ts`).
   - Bungkus panggilan `POST /api/v1/public/aspirations` (`requestMultipart` / `requestJson`), `POST /api/v1/public/aspirations/track`, `POST /api/v1/public/aspirations/{ticketCode}/survey`, `GET /api/v1/public/aspirations`, `GET /api/v1/public/aspirations/statistics`, serta `GET /api/v1/my/aspirations*`.
   - Siapkan unit/integration tests pada service & mapping error/payload sebelum menyentuh UI.

2. **Subfase 8.3.2 — Integrasi Formulir Pengajuan (`src/app/aspirasi/kirim/page.tsx`) & Komponen Turnstile**
   - Integrasikan `fetchPublicMetadataBundle()` (Fakultas, Prodi *cascading* `?fakultas_id=`, dan Lokasi Terdaftar — tanpa memilih Kategori & tanpa Unit Tujuan).
   - Implementasikan 3 opsi Lokasi Kejadian (Terdaftar / Lokasi Lainnya `3-200` char / Tanpa Lokasi) + `tanggal_kejadian` opsional (`<= hari ini`).
   - Implementasikan **3 Mode Identitas** berbasis `useAuth()` (`Model 1 Anonim`, `Model 2 Non-Anonim Guest`, `Model 3 Non-Anonim Login Auto-Fill`), termasuk perbaikan bug validasi `prodi` wajib.
   - Integrasikan widget Cloudflare Turnstile (komponen reusable yang menghormati `NEXT_PUBLIC_TURNSTILE_SITE_KEY` & auto-reset token saat gagal) + upload biner `FormData` + layar konfirmasi 1x `kode_akses` (khusus pengiriman tanpa login) & tombol navigasi sesuai status login.

3. **Subfase 8.3.3 — Integrasi Pelacakan 2-Faktor & Survei Kepuasan (`src/app/aspirasi/lacak/page.tsx`)**
   - Ubah pencarian menjadi form 2-faktor (`kode_pelacakan` + `kode_akses` password/masked input via `POST /api/v1/public/aspirations/track`, tanpa meletakkan `kode_akses` di URL dan tanpa `SAMPLE_TICKETS` / fallback mock).
   - Render dinamis `public_timeline` (`tampil_publik=true`), `progress_percent`, `status_publik`, serta error terstruktur `401` / `410` / `429`.
   - Tambahkan widget/form Survei Kepuasan (`skor_bintang` 1–5 + `ulasan`) saat `can_submit_survey = true`, mengirim `POST /api/v1/public/aspirations/{ticketCode}/survey` menggunakan `kode_akses` dari sesi pelacakan di memory state.

4. **Subfase 8.3.4 — Integrasi Publikasi Progres, Statistik Publik, Hub & Homepage + Portal Riwayat Mahasiswa (`/my/aspirations`)**
   - Sambungkan `/aspirasi/progres` ke `GET /api/v1/public/aspirations` (dengan `DataPagination` adapter `{ data, meta }` — menunggu keputusan **Opsi A vs Opsi B** pada GAP-03 terkait query filter).
   - Sambungkan `/aspirasi/statistik`, `/aspirasi/page.tsx`, dan `src/app/page.tsx` (`AspirationMonitoringSection`) ke `GET /api/v1/public/aspirations/statistics?period=...` dan `GET /api/v1/public/aspirations`, serta bersihkan `getLocalizedAspirationData` dari global search index `Navbar.tsx`.
   - Tambahkan halaman riwayat permanen mahasiswa terautentikasi (mis. `/aspirasi/riwayat`) menggunakan `/api/v1/my/aspirations` & `/{id}` beserta aksi survei kepuasan terautentikasi (menggunakan CSRF + sesi akun) dan tautan navigasi bagi pengguna `mahasiswa`.

5. **Subfase 8.3.5 — Pensiun Prototype Routes, Pembaruan i18n, Security Checks & Regresi Penuh**
   - Pensiunkan `/api/public/aspirations` dan `/api/public/aspirations/[ticket]` (`503 PROTOTYPE_ROUTE_RETIRED`), hapus `API_ENDPOINTS.public`, perbarui teks i18n (`id` & `en` termasuk `/aspirasi/alur`), tambahkan suite integrasi Phase 8.3 (submit multipart, 2FA tracking, survey, statistics, zero `kode_akses` di URL, zero prototype callers), serta jalankan `next typegen`, `tsc --noEmit`, `npm run lint`, `node --test`, dan verifikasi `backend` pytest bila ada perubahan kontrak.

---

## 9. Daftar File yang Kemungkinan Terdampak

### Frontend (`D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`)
- **Konfigurasi & Environment:** `src/config/env.ts`, `.env.example` (tambahan `NEXT_PUBLIC_TURNSTILE_SITE_KEY` opsional/terdokumentasi).
- **Modul Baru `src/features/aspirations/`:**
  - `src/features/aspirations/types.ts`
  - `src/features/aspirations/services/publicAspirationService.ts`
  - `src/features/aspirations/services/myAspirationService.ts`
  - `src/features/aspirations/components/TurnstileCaptchaField.tsx` (atau widget CAPTCHA reusable)
  - `src/features/aspirations/components/SatisfactionSurveyCard.tsx`
  - `src/features/aspirations/index.ts`
- **Halaman Publik & Portal Mahasiswa:**
  - `src/app/aspirasi/kirim/page.tsx`
  - `src/app/aspirasi/lacak/page.tsx`
  - `src/app/aspirasi/progres/page.tsx`
  - `src/app/aspirasi/statistik/page.tsx`
  - `src/app/aspirasi/page.tsx`
  - `src/app/aspirasi/alur/page.tsx` (penyesuaian informasi teks alur)
  - `src/app/aspirasi/riwayat/page.tsx` *(baru — riwayat permanen mahasiswa login)*
  - `src/app/page.tsx` (`AspirationMonitoringSection` live summary/feed)
- **Komponen Landing & i18n:**
  - `src/features/landing/components/aspiration/AspirationMonitoringSection.tsx`, `AspirationCategoryBreakdown.tsx`, `AspirationLedgerTable.tsx`
  - `src/features/landing/components/navbar/Navbar.tsx` (hapus tiket fiktif dari index pencarian & tambah link riwayat bila relevan)
  - `src/locales/id/*` dan `src/locales/en/*` (teks form 3 mode, 3 opsi lokasi, `kode_akses`, 2FA tracking, survei, statistik)
- **Prototype API Retirement & Test:**
  - `src/app/api/public/aspirations/route.ts`
  - `src/app/api/public/aspirations/[ticket]/route.ts`
  - `test/public-aspirations-integration.test.mjs` *(baru)*

### Backend (`D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa`)
- **Tidak ada perubahan skema/migrasi DB.**
- **Opsional (Hanya jika Opsi B pada GAP-03 atau relaksasi GAP-01 disetujui eksplisit):**
  - `app/modules/aspirations/router.py`, `repository.py`, `service.py` (penambahan query filter aman pada `GET /api/v1/public/aspirations`), serta `docs/api-contract.md` dan `test/test_phase220_wave42_public_aspirations.py`.

---

## 10. Acceptance Criteria Phase 8.3

1. Mahasiswa tanpa login maupun dengan login dapat mengirim aspirasi melalui `POST /api/v1/public/aspirations` (melalui `requestMultipart` / `requestJson` + BFF `/api/v1/*`) dengan 3 mode identitas, 3 pilihan lokasi kejadian, tanggal opsional, lampiran ≤ 5 MB, dan verifikasi CAPTCHA server-side; **tidak ada** input kategori maupun Unit Tujuan pada form publik.
2. Pengajuan tanpa login menampilkan `kode_pelacakan` dan `kode_akses` rahasia tepat **satu kali** di layar konfirmasi beserta peringatan retensi 30 hari pasca-`Selesai`; pengajuan dengan login tidak menerbitkan `kode_akses` dan tersimpan pada riwayat akun (`/api/v1/my/aspirations`).
3. Pelacakan di `/aspirasi/lacak` wajib menggunakan 2 faktor (`kode_pelacakan` + `kode_akses`) via `POST /api/v1/public/aspirations/track`, menampilkan `public_timeline` nyata dari backend, menangani `401`/`410`/`429` dengan aman, serta **tidak pernah** menyimpan atau menempatkan `kode_akses` di URL, `localStorage`, atau `sessionStorage`.
4. Survei kepuasan (`POST /api/v1/public/aspirations/{ticketCode}/survey`) hanya muncul bila `can_submit_survey = true`, hanya dapat dikirim satu kali untuk status `Selesai`, dan bekerja baik untuk mode 2FA maupun mode sesi akun login + CSRF.
5. `/aspirasi/progres`, `/aspirasi/statistik`, `/aspirasi`, dan `AspirationMonitoringSection` di homepage membaca data nyata backend (`GET /api/v1/public/aspirations` & `/statistics`), bebas dari data aspirasi fiktif maupun PII, serta nol pemanggilan aktif ke `/api/public/*`.
6. Seluruh prototype route `/api/public/*` dipensiunkan (`503 PROTOTYPE_ROUTE_RETIRED` dengan `0` caller di `src/`), sedangkan `/api/dashboard/*` tetap utuh hingga Phase 8.4.
7. `next typegen`, `tsc --noEmit`, `npm run lint`, dan seluruh test integrasi frontend + regression test backend (`pytest`) lulus dengan `0` kegagalan.
