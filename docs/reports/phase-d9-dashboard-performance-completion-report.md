# Stage D.9 Completion Report — Dashboard Performance Optimization

**Status:** **SELESAI & TERVERIFIKASI** (`Backend pytest 159/159 passed`, `Alembic check clean`, `Frontend tsc/lint/91 unit tests clean`, `.next-staging` production build `60/60 routes`, dan `Staging Cross-Process E2E + RBAC + Data Integrity PASS`).

---

## 1. Kondisi Awal & Hasil Diagnostik End-to-End

Pengukuran awal dilakukan dua lapis: **diagnostik *read-only* di Dev** (`localhost:3000` -> `127.0.0.1:8000`, tanpa memodifikasi `db_pengaduan_aspirasi` atau `.env`) untuk mereproduksi latensi yang dirasakan pengguna, dilanjutkan dengan **benchmark *baseline* pada Staging terisolasi** (`localhost:3001` `.next-staging` -> `127.0.0.1:8001` -> MySQL 8.0.30 `127.0.0.1:3307` & Redis 5.0.14 `127.0.0.1:6380`) pada dataset sintetik staging (`180` aspirasi, `180` `prediksi_ml`, `209` `riwayat_status`, agenda & audiensi).

### Kondisi Dev (*Read-Only Baseline*)
- **DB SQL (`db_pengaduan_aspirasi`, 2 baris):** `DashboardService.get_summary()` mengeksekusi **28 query SQL sekuensial** (`23.88 ms`, `sql_sum = 9.67 ms`), `DashboardService.get_team_overview()` mengeksekusi **11 query SQL sekuensial** (`16.63 ms`, `sql_sum = 5.43 ms`), dan `RbacService.resolve_context()` mengeksekusi **2 query** per request.
- **HTTP Dev (`localhost:3000` vs `127.0.0.1:8000`):** Direct FastAPI `/api/v1/health` `p50 = 29.1 ms`, `/api/v1/meta/categories` `p50 = 26.8 ms`; Next.js BFF *dev-mode* menambahkan overhead kompilasi/HMR `next dev` (`p50 = 161.5–488.3 ms`), berbeda jauh dari BFF *production build* (`.next-staging`) yang hanya menambahkan `~4–12 ms`.

### Kondisi Staging *Baseline*
- **Client Auth Waterfall:** `DashboardLayout` sepenuhnya *client-gated* oleh `ProtectedRoute` (`AuthContext` mulai dengan `status: "loading"`). Pada setiap *cold navigation*, halaman anak tidak di-mount hingga `GET /api/v1/auth/me` selesai di client (`+120–1400 ms` delay sebelum fetch data halaman dimulai).
- **Blocking Overview:** `/dashboard` menunggu `Promise.all([fetchDashboardSummary, fetchDashboardTeam])` sekaligus serta meng-import statis seluruh komponen grafik (`AspirationVolumeChart`, `IssueDistributionChart`), panel ML (`MlOverviewPanel`), dan tabel.
- **Over-Fetching & Redundant Requests:**
  - `/dashboard/aspirasi` dan `/dashboard/kasus` memanggil `/api/v1/dashboard/summary` penuh (28 query SQL, `19,080` bytes) hanya untuk 4 angka ringkasan.
  - `/dashboard/aspirasi/[id]`, `/dashboard/kasus`, `/dashboard/kasus/[id]`, `/dashboard/audiensi`, dan `/dashboard/laporan` memanggil `/api/v1/dashboard/team` penuh (11 query SQL) hanya untuk daftar pilihan PIC.
  - `/dashboard/bank-isu` memanggil 4 endpoint `/meta/*` via `fetchPublicMetadataBundle()` meski hanya menggunakan `categories`.
  - `/dashboard/master` menembak 2 request identik `/admin/meta/faculties` secara bersamaan saat mount.
  - Navigasi antar-tab tanpa *session query cache* memicu **33 request API** dalam 8 perpindahan tab beruntun dan memicu `429 RATE_LIMIT_EXCEEDED` (`60 req/menit`) di tab ke-6 (`/dashboard/laporan`).
- **Layout Shift (`CLS`):** Strip KPI `/dashboard/aspirasi` tidak memiliki *skeleton placeholder* (`{summaryCounts && ...}`), menyebabkan **`CLS = 0.2029`** saat data tiba; `/dashboard/kasus` memiliki **`CLS = 0.0519`**.

---

## 2. Bottleneck & Root Cause

1. **Sequential Query & `selectinload` Fan-Out pada FastAPI:**
   - Setiap request terautentikasi menjalankan **6 query SQL berurutan** sebelum handler berjalan (`SesiPengguna` -> `Pengguna` -> `ProfilPengurus` -> `ProfilMahasiswa` -> `Role` -> `Permission`).
   - `DashboardService.get_summary` menjalankan **28 query sekuensial** termasuk 13 query `selectinload` berulang untuk preview `LIMIT 5`/`LIMIT 10`, `COUNT(id)` duplikat saat `period="all"`, serta pemindaian ulang tabel `aspirasi`/`prediksi_ml` untuk distribusi urgensi.
   - `WorkflowRepository.list_aspirations` memuat kolom `TEXT` besar (`isi`, `hasil_akhir`, dll.) dan `Pengguna.kata_sandi` pada tampilan daftar (`LIMIT 10..100`).
   - `AdvocacyService.get_issue_mapping` menjalankan query `dominant_category` & `dominant_unit` yang mengulang scan agregasi yang sama dengan `get_pemetaan_isu_charts` (`p50 = 290.7 ms`, `p95 = 418.6 ms` di benchmark awal).
2. **AnyIO Stream Overhead pada `BaseHTTPMiddleware`:** Empat middleware kustom (`RateLimitMiddleware`, `MaintenanceModeMiddleware`, `SecurityHeadersMiddleware`, `RequestContextLoggingMiddleware`) mewarisi `BaseHTTPMiddleware` sehingga membungkus setiap response stream dalam task-group & memory stream AnyIO.
3. **Hydration & Fetching Waterfall di Next.js:** Ketiadaan SSR session pre-resolution pada `/dashboard/layout.tsx`, pengikatan fetch KPI utama dengan data tim, *eager bundling* widget di bawah *fold*, serta ketiadaan in-memory cache + deduplikasi metadata/direktori lintas tab.

---

## 3. Perubahan Implementasi (Lintas Repositori, Tanpa Memutus Kontrak)

### A. Backend (`backend-sistem-pengaduan-aspirasi-mahasiswa`)
- **Pure ASGI Middleware (`app/main.py`, `app/core/rate_limiter.py`, `app/core/maintenance.py`):** Konversi keempat middleware dari `BaseHTTPMiddleware` ke pure ASGI (`__call__(scope, receive, send)`), mempertahankan masking `client_ip` pada `/api/v1/public/aspirations*`, header keamanan, `X-Request-ID`, dan *fail-closed* Redis rate limiting.
- **Auth & Live RBAC Query Consolidation (`app/modules/auth/`, `app/modules/users/repository.py`, `app/modules/rbac/repository.py`):**
  - `RbacRepository.get_active_role_permissions`: menggabungkan `Role` + `RolePermission` + `Permission` menjadi **1 query SQL JOIN** (dari 2 query), tetap 100% *live DB*.
  - `SessionRepository.get_session_and_user_by_session_id` + `AuthService.authenticate_access_session`: menggabungkan validasi sesi & lookup `Pengguna` menjadi **1 query JOIN** (dengan `joinedload(profil_pengurus)` khusus `/auth/me` via `CurrentUserWithStaffProfile` dan `joinedload(profil_mahasiswa)` khusus `OptionalCurrentUser`), sambil mempertahankan kompatibilitas *monkeypatch* `UserRepository.get_by_id_with_profile` untuk test regresi.
- **Konsolidasi Query Dashboard & Mode Ringan Backward-Compatible (`app/modules/dashboard/`):**
  - `get_summary_core_aggregates` & `get_ml_summary`: menghapus `COUNT` duplikat ketika periode tidak dibatasi, dan menghitung distribusi urgensi dalam pass agregasi yang sama.
  - Preview list (`get_recent_ml_predictions`, `get_recent_ml_validations`, `get_top_attention_cases`, `get_recent_activities`): mengganti 15+ query `selectinload` menjadi masing-masing **1 query `JOIN` kolom skalar** tanpa memuat kolom `TEXT` `isi`.
  - `get_team_workload_aggregates`: menggabungkan 4 scan kasus operasional menjadi 1 scan `GROUP BY penanggung_jawab_id, status` pada default `period="all"` unfiltered, dan memakai `joinedload(Pengguna.profil_pengurus)`.
  - Menambahkan parameter opsional backward-compatible `view="counts"` pada `GET /api/v1/dashboard/summary` (1 query SQL) dan `view="directory"` pada `GET /api/v1/dashboard/team` (2 query SQL) tanpa membuat endpoint duplikat.
- **Slim List Projection & Pemetaan Isu (`app/modules/workflow/repository.py`, `app/modules/reports/repository.py`, `app/modules/advocacy/service.py`):**
  - `WorkflowRepository.list_aspirations`: menambahkan `load_only(...)` kolom ringkas dan `joinedload` ringan untuk `kategori` dan `penanggung_jawab`.
  - `AdvocacyService.get_issue_mapping` + `ReportsRepository.get_pemetaan_isu_metrics`: memakai ulang `precomputed_charts` sehingga menghilangkan query dominan duplikat.

### B. Frontend & BFF (`sistem-pengaduan-aspirasi-mahasiswa`)
- **SSR Auth Pre-Hydration (`src/features/auth/server/serverSession.ts`, `src/app/dashboard/layout.tsx`, `src/features/auth/store/AuthContext.tsx`, `src/features/dashboard/components/CoordinatorShell.tsx`):**
  - `DashboardLayout` (Server Component) memverifikasi cookie `HttpOnly` secara aman ke `INTERNAL_API_BASE_URL/api/v1/auth/me` via `await cookies()`, lalu menginisialisasi `AuthProvider` ter-scope di `/dashboard/*` agar navigasi & halaman anak langsung ter-render tanpa diblokir spinner `/auth/me` (dengan *fallback* aman ke client *single-flight refresh* bila cookie tidak ada atau *access token* kedaluwarsa, serta tetap menjaga rute publik `/` tetap statis prerenderable).
- **Progressive Rendering & Code Splitting (`src/app/dashboard/page.tsx`):**
  - Memisahkan siklus fetch `fetchDashboardSummary` dan `fetchDashboardTeam` (KPI utama & status workflow tampil segera tanpa menunggu workload tim; `TeamMonitoringPanel` punya skeleton & error/retry state terisolasi).
  - Lazy-loading `AspirationVolumeChart`, `IssueDistributionChart`, `AttentionCasesPanel`, `MlOverviewPanel`, `TeamMonitoringPanel`, `RecentActivityFeed`, dan `UpcomingAgendaPanel` menggunakan `next/dynamic` dengan skeleton setinggi panel untuk mencegah layout shift.
- **In-Memory Session Query Cache & Deduplikasi (`src/lib/api/sessionQueryCache.ts`):**
  - Deduplikasi request *in-flight* + *TTL cache* di memori per-tab (`5 menit` untuk metadata publik/internal, `60 detik` untuk direktori tim `view=directory`, `15 detik` untuk `view=counts`), terhubung ke `subscribeAuthSessionInvalidated`, dibersihkan saat `login`/`logout`, serta di-invalidasi otomatis pasca mutasi pada `masterAdminService.ts` dan `workflowService.ts`.
- **Optimasi Sub-Halaman & CLS:**
  - `/dashboard/aspirasi` dan `/dashboard/kasus`: memakai `view: "counts"`/`view: "directory"` + menambahkan 4-card *skeleton strip* (`h-[116px]`) untuk menghilangkan layout shift.
  - `/dashboard/aspirasi/[id]`, `/kasus/[id]`, `/audiensi`, `/laporan`: memakai `view: "directory"`.
  - `/dashboard/bank-isu`: memakai opsi `{ categoriesOnly: true }` pada `fetchPublicMetadataBundle`.
  - `MasterDataWorkspace`: menunda `loadFacultiesForSelect` hingga tab `"study-programs"` aktif untuk menghapus request ganda `/admin/meta/faculties` saat initial load.

---

## 4. Benchmark Sebelum vs Sesudah

### A. Jumlah Query SQL & Waktu Service Staging (`180` rows, MySQL 8.0.30 `127.0.0.1:3307`)

| Operasi | Sebelum (Waktu / Query / SQL Sum) | Sesudah (Waktu / Query / SQL Sum) | Perubahan |
| :--- | :--- | :--- | :--- |
| `DashboardService.get_summary` (`view=full`) | `89.63 ms` / **28** query / `44.22 ms` | `41.24 ms` / **14** query / `19.60 ms` | **-54.0%** latency, **-50%** query |
| `DashboardService.get_summary` (`view=counts`) | *(memakai full summary 28 query)* | `10.51 ms` / **1** query / `4.04 ms` | **-88.3%** latency, **-96%** query |
| `DashboardService.get_team_overview` (`view=full`) | `60.62 ms` / **11** query / `19.48 ms` | `34.72 ms` / **5** query / `9.62 ms` | **-42.7%** latency, **-55%** query |
| `DashboardService.get_team_overview` (`view=directory`) | *(memakai full team 11 query)* | `9.01 ms` / **2** query / `3.91 ms` | **-85.1%** latency, **-82%** query |
| `WorkflowRepository.list_aspirations` (`cases_only, limit=100`) | `16.15 ms` / **4** query / `6.07 ms` | `11.30 ms` / **2** query / `2.65 ms` | **-30.0%** latency, **-50%** query |

### B. Latensi API Direct (FastAPI `8001`) & Next.js BFF (`3001`) di Staging (`8` run/endpoint)

| Endpoint | Direct p50 / p95 (Sebelum -> Sesudah) | BFF p50 / p95 (Sebelum -> Sesudah) | Ukuran Payload |
| :--- | :--- | :--- | :--- |
| `GET /api/v1/auth/me` | `27.1 / 40.8 ms` -> **`6.7 / 10.8 ms`** | `37.2 / 40.1 ms` -> **`11.2 / 12.4 ms`** | `685 B` |
| `GET /api/v1/dashboard/summary?period=all&range=6` | `62.3 / 70.6 ms` -> **`34.8 / 67.0 ms`** | `86.9 / 381.8 ms` -> **`40.1 / 54.5 ms`** | `19,080 B` |
| `GET /api/v1/dashboard/summary?period=all&view=counts` | **`12.0 / 14.6 ms`** *(mode baru)* | **`16.5 / 16.8 ms`** *(mode baru)* | `2,563 B` (**-86.6%**) |
| `GET /api/v1/dashboard/team?period=all` | `37.2 / 43.9 ms` -> **`14.2 / 15.2 ms`** | `34.1 / 39.3 ms` -> **`18.4 / 20.1 ms`** | `6,587 B` |
| `GET /api/v1/dashboard/team?period=all&view=directory` | **`9.0 / 9.3 ms`** *(mode baru)* | **`13.6 / 14.7 ms`** *(mode baru)* | `2,142 B` (**-67.5%**) |
| `GET /api/v1/dashboard/aspirations?page=1&limit=10` | `17.6 / 21.3 ms` -> **`9.2 / 10.4 ms`** | `24.3 / 26.4 ms` -> **`13.7 / 14.0 ms`** | `7,435 B` |
| `GET /api/v1/dashboard/cases?page=1&limit=10` | `21.0 / 23.7 ms` -> **`9.9 / 10.8 ms`** | `40.1 / 47.5 ms` -> **`15.9 / 20.9 ms`** | `8,020 B` |
| `GET /api/v1/dashboard/cases?page=1&limit=100` | `31.6 / 34.2 ms` -> **`20.7 / 21.8 ms`** | `33.5 / 39.5 ms` -> **`17.9 / 18.7 ms`** | `53,851 B` |
| `GET /api/v1/dashboard/issues?page=1&limit=10&include_mapping=true` | `29.8 / 31.8 ms` -> **`15.1 / 18.2 ms`** | `34.1 / 36.2 ms` -> **`19.6 / 21.8 ms`** | `2,607 B` |
| `GET /api/v1/dashboard/issues/mapping?preset_periode=all&period=all` | `290.7 / 418.6 ms` -> **`35.7 / 45.2 ms`** | `148.5 / 282.0 ms` -> **`50.5 / 56.0 ms`** | `30,277 B` |
| `GET /api/v1/dashboard/audiences?page=1&limit=10` | `36.9 / 96.1 ms` -> **`17.3 / 21.4 ms`** | `45.1 / 113.2 ms` -> **`24.0 / 32.3 ms`** | `2,058 B` |
| `GET /api/v1/dashboard/reports/rekap-aspirasi/preview` | `62.8 / 65.2 ms` -> **`49.3 / 56.7 ms`** | `156.8 / 188.1 ms` -> **`44.8 / 48.5 ms`** | `15,116 B` |
| `GET /api/v1/dashboard/reports/history?page=1&limit=20` | `49.4 / 81.7 ms` -> **`8.6 / 9.0 ms`** | `48.8 / 77.6 ms` -> **`12.5 / 13.5 ms`** | `1,910 B` |

- **Dev Read-Only Re-check:** FastAPI `/health` `p50 = 29.1 ms -> 9.5 ms`, `/api/v1/meta/categories` `p50 = 26.8 ms -> 5.1 ms` (`-81.0%`).

### C. Pengukuran Browser Chromium CDP (`http://localhost:3001`, Staging)

| Skenario / Halaman | LCP (Sebelum -> Sesudah) | CLS (Sebelum -> Sesudah) | KPI Ready (Sebelum -> Sesudah) | Page Settled (Sebelum -> Sesudah) | API Req / JS Transfer |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Warm** `/dashboard` | `328.0 -> 108.0 ms` | `0.0000 -> 0.0000` | — | `1712.7 -> 1026.8 ms` | `3 -> 3` |
| **Warm** `/dashboard/aspirasi` | `260.0 -> 184.0 ms` | `0.2029 -> 0.0325` | — | `1109.3 -> 611.3 ms` | `4 -> 4` |
| **Warm** `/dashboard/kasus` | `284.0 -> 84.0 ms` | `0.0519 -> 0.0218` | — | `1024.2 -> 509.0 ms` | `5 -> 5` |
| **Warm** `/dashboard/laporan` | `432.0 -> 88.0 ms` | `0.0000 -> 0.0000` | — | `1357.4 -> 600.7 ms` | `9 -> 9` |
| **Cold** `/dashboard` *(catatan 1)* | `220.0 -> 1012.0 ms` | `0.0000 -> 0.0000` | `318.4 -> 1251.0 ms` | `745.2 -> 1961.0 ms` | `3 -> 3` \| JS `582 -> 473 KB` |
| **Cold** `/dashboard/aspirasi` | `156.0 -> 152.0 ms` | **`0.2029 -> 0.0325`** | `99.3 -> 98.2 ms` | `741.8 -> 677.9 ms` | `4 -> 4` \| JS `573 -> 473 KB` |
| **Cold** `/dashboard/aspirasi/1` | `3224.0 -> 412.0 ms` | `0.0002 -> 0.0002` | `3176.4 -> 356.1 ms` | **`3606.3 -> 751.9 ms`** | `6 -> 6` \| JS `589 -> 486 KB` |
| **Cold** `/dashboard/kasus` | `240.0 -> 144.0 ms` | **`0.0519 -> 0.0218`** | `173.7 -> 83.9 ms` | `781.6 -> 1913.7 ms` | `5 -> 5` \| JS `582 -> 476 KB` |
| **Cold** `/dashboard/audiensi` | `200.0 -> 132.0 ms` | `0.0000 -> 0.0000` | `132.3 -> 74.5 ms` | **`3377.6 -> 616.6 ms`** | `4 -> 4` \| JS `527 -> 480 KB` |
| **Cold** `/dashboard/bank-isu` | **`1660.0 -> 108.0 ms`** | `0.0503 -> 0.0503` | **`1548.2 -> 69.0 ms`** | **`2998.6 -> 603.8 ms`** | **`7 -> 4`** \| JS `573 -> 475 KB` |
| **Cold** `/dashboard/pemetaan-isu` | `788.0 -> 104.0 ms` | `0.0000 -> 0.0000` | `583.9 -> 60.7 ms` | **`1544.5 -> 607.8 ms`** | `7 -> 7` \| JS `573 -> 477 KB` |
| **Cold** `/dashboard/kinerja` | `1012.0 -> 256.0 ms` | `0.0006 -> 0.0006` | `911.4 -> 214.4 ms` | **`1622.7 -> 750.6 ms`** | `3 -> 3` \| JS `573 -> 458 KB` |
| **Cold** `/dashboard/laporan` | `672.0 -> 308.0 ms` | `0.0000 -> 0.0000` | `415.9 -> 251.5 ms` | **`1496.7 -> 790.1 ms`** | `9 -> 9` \| JS `573 -> 480 KB` |
| **Cold** `/dashboard/live-board` | `564.0 -> 104.0 ms` | `0.0005 -> 0.0005` | `463.4 -> 55.1 ms` | **`1251.1 -> 602.7 ms`** | `3 -> 3` \| JS `573 -> 453 KB` |
| **Cold** `/dashboard/master` | `896.0 -> 136.0 ms` | `0.0022 -> 0.0022` | `700.9 -> 72.6 ms` | **`1332.7 -> 587.1 ms`** | **`3 -> 2`** *(0 dup)* \| JS `574 -> 461 KB` |
| **Client Nav (Tour 8 Tab)** | — | — | — | — | **Total API: `33 -> 17` (`-48.5%`)**, **`0` error `429`** *(sebelumnya 5x `429`)* |
| **Post-Login -> `/dashboard`** | — | — | — | `1451 -> 1467 ms` *(parallel SSR)* | `4 -> 4` \| `0` dup |

*(Catatan 1: Pada Cold Nav `/dashboard` run akhir langsung setelah start proses `next start`, hit pertama ke SSR dinamis mengalami warmup `TTFB = 418.2 ms` — pada run hangat kedua immediately `TTFB = 25.2 ms` & `LCP = 108.0 ms` — sementara di seluruh sub-rute lainnya penurunan Cold LCP/Ready/JS terlihat konsisten.)*

---

## 5. Hasil Verification & Regression Testing

- **Backend `pytest -q` (DB uji terisolasi via `TestDatabaseContext`):** **159 passed, 0 failed** (`846.26s`), `LEFTOVER_PYTEST_DBS` = `[]` (bersih).
- **Backend Schema Drift (`alembic check` pada `.env.staging.migrator.local`):** **0 drift** (`No new upgrade operations detected.`).
- **Frontend `npx tsc --noEmit`:** **0 error**.
- **Frontend `npm run lint` (`eslint`):** **0 error, 0 warning**.
- **Frontend `node --test test/*.test.mjs`:** **91 / 91 passed** di **27** test suites (`0` failed, `0` skipped).
- **Frontend Staging Build & Bundle Security Scan:** `next build` (`.next-staging`) sukses **60 / 60 routes** dengan `0` kebocoran `localhost:8000` maupun `127.0.0.1:8001` pada `.next-staging/static/**/*.js`.
- **Staging Cross-Process E2E, RBAC & Data Integrity (`http://localhost:3001` -> `http://127.0.0.1:8001` -> MySQL `3307` -> Redis `6380`):** `PASS` (kesetaraan nilai `summary?view=full` vs `view=counts`, kesetaraan `team?view=full` vs `view=directory`, kesetaraan `issues/mapping.summary.total_isu`, zero kebocoran PII/kode akses anonim, penolakan unauthenticated `401`, penolakan `koordinator` pada `GET /api/v1/users` `403`).

---

## 6. Trade-off & Rekomendasi Lanjutan

1. **Trade-off `AuthProvider` Root vs SSR `/dashboard/layout.tsx`:** Root `AuthProvider` di `src/app/layout.tsx` sengaja dipertahankan agar halaman publik (`/`, `/aspirasi/kirim`, `/login`) tetap ter-prerender statis (`○ Static`). Konsekuensinya, pada *hard reload* penuh `/dashboard/*`, root `AuthProvider` masih mengirim `GET /api/v1/auth/me` di latar belakang secara paralel; namun berkat SSR `initialUser` pada `DashboardLayout`, komponen halaman anak tidak lagi diblokir menunggu `/auth/me` (`0 ms` auth waterfall blocking).
2. **Trade-off Session Query Cache In-Memory:** Metadata master (`5 menit`) dan direktori tim (`60 detik`) di-cache per-tab dan otomatis di-invalidasi saat mutasi dilakukan dari tab tersebut atau saat sesi berubah/logout. Perubahan oleh admin lain di tab berbeda akan ter-refresh otomatis setelah TTL berakhir atau *hard reload*.
3. **Rekomendasi Produksi (External DB):** Karena latensi RTT ke DB eksternal/cloud (misal TiDB Cloud) berdampak linear terhadap jumlah query sekuensial, pemangkasan jumlah query per endpoint yang telah diterapkan (`28 -> 14`/`1` dan `11 -> 5`/`2`) adalah faktor penghematan terbesar di produksi; disarankan menjalankan koneksi SQL dengan *connection pooling* persisten dan *placement* region server aplikasi dekat region DB/Redis.
