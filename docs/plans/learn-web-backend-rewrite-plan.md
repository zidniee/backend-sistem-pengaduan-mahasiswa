# Implementation Plan — Pembaruan Ulang Rules (`GEMINI.md`) & Skills Proyek Web dan Backend

## Goal Description

Melakukan analisis ulang menyeluruh dan menuliskan kembali aturan (`GEMINI.md`) serta keahlian alur kerja (`SKILL.md`) untuk **dua repositori aktif DPM UMS** saja (`dataset-generator` dikecualikan sesuai arahan pengguna karena sudah selesai):
1. **Backend** — `D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa` (FastAPI + SQLAlchemy 2.x Async + MySQL 8 + Alembic + Redis + scikit-learn `LinearSVC`/`TfidfVectorizer`).
2. **Web Frontend** — `D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa` (Next.js `16.3.6` + React `19.2.8` + TypeScript `5` + Tailwind CSS `4`).

Hasil analisis ulang terhadap kode aktual (*read-only*, plus verifikasi baseline frontend `17/17` integration test lulus, `tsc --noEmit` lulus, `eslint` lulus) menemukan beberapa celah dan fakta usang pada draf sebelumnya di backend serta sejumlah aturan keamanan/desain penting di frontend yang belum terdokumentasi di `GEMINI.md` maupun `.agents/skills/`.

---

## Ringkasan Temuan Analisis Ulang

### 1. Temuan Baru pada Backend (`backend-sistem-pengaduan-aspirasi-mahasiswa`)
1. **Path & Struktur Modul ML Aktual Berubah (`classification/`):**
   - `app/modules/classification/` tidak lagi rata (`models.py`/`router.py`), melainkan terstruktur dalam sub-paket `api/`, `ml/`, `models/`, `repositories/`, `services/`, `experiments/`, dan `artifacts/`.
   - Artifact operasional **bukan** di `ml/`, melainkan di **`app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib`** dan dataset di `app/modules/classification/artifacts/dataset/dataset_aspirasi_ums_full.csv` (terdaftar di `app/core/config.py`). Menyebut direktori operasional `ml/` di `SKILL.md` lama keliru/usang.
2. **Kategori Kanonis, Unit Kanonis & Probabilitas Terkalibrasi (`1a2b3c4d5e07`):**
   - `app/modules/classification/ml/constants.py` mengunci **9 kategori kanonis**, **4 tingkat urgensi**, dan **13 unit tujuan kanonis**, serta `ML_ENABLE_TARGET_UNIT = True`.
   - `MlPredictionItem` di `classification/api/schemas.py` kini memuat field opsional `prob_kategori`, `prob_urgensi`, `prob_unit_tujuan` (`CalibratedClassifierCV(LinearSVC, method="sigmoid")`) — meski docstring file tersebut masih mencantumkan catatan lama D-09 — sedangkan pemisahan `prediksi_ml` vs HITL `riwayat_validasi_klasifikasi` tetap wajib.
3. **Inventaris OpenAPI & Registry Model:**
   - Endpoint aktif saat ini tepat **52 path unik OpenAPI** across 10 router domain (`advocacy`, `aspirations`, `master`, `dashboard`, `reports`, `workflow`, `classification`, `auth`, `users`, `health`).
   - Jumlah path OpenAPI dikunci pada **3 file test**, bukan 2: `test/test_auth06_integration.py`, `test/test_foundation_stabilization.py`, **dan `test/classification/test_wave451_ml_foundation.py`**.
   - Penambahan tabel/model domain baru wajib terdaftar secara topologis di **`app/models/registry.py`** (`MODEL_MODULES`).
4. **Invarian Keamanan, Intake & Isolasi Role:**
   - Master data formulir (`fakultas`, `program_studi`, `lokasi_kejadian`, `kategori`) dikelola `koordinator` (`master.*.manage`), sedangkan `super_admin` terisolasi dari izin operasional Komisi I dan `UserManagementService._ensure_no_role_escalation` memblokir eskalasi lintas role (`403 FORBIDDEN_ROLE_ESCALATION`).
   - Pengajuan aspirasi memverifikasi CAPTCHA sebelum tulis DB/file, menyimpan upload di luar webroot (`settings.UPLOAD_DIR`), melakukan `commit()` aspirasi **sebelum** `ClassificationService.classify_after_submit()` agar kegagalan ML tidak pernah menggagalkan simpan aspirasi, dan `RequestContextLoggingMiddleware` memasking `client_ip` pada `/api/v1/public/aspirations*`.

### 2. Temuan Baru pada Web Frontend (`sistem-pengaduan-aspirasi-mahasiswa`)
1. **Batas Ganda Mode Aktif vs Prototipe (`src/config/env.ts` & `src/app/api/`):**
   - `/api/v1/auth/*` (`login`, `logout`, `me`, `refresh`) sudah terhubung ke FastAPI (direct via `NEXT_PUBLIC_API_BASE_URL` atau same-origin BFF proxy melalui `src/features/auth/server/bffAuthProxy.ts`).
   - Route `/api/auth/login`, `/api/auth/logout`, dan `/api/auth/me` telah **pensiun (`503 AUTH_PROVIDER_UNCONFIGURED`)** dan wajib `0` caller di `src/`.
   - Route `/api/dashboard/*` dan `/api/public/*` masih handler prototipe berbasis `src/features/dashboard/server/repository.ts`.
2. **Invarian Ketat `test/auth-integration.test.mjs` (`17/17` pass):**
   - `0` pemakaian `localStorage`/`sessionStorage` atau bypass `demoRole` di modul auth klien (`authService.ts`, `httpClient.ts`, `AuthContext.tsx`).
   - `0` HMAC mock auth atau hardcoded demo password di `src/features/`.
   - Seluruh **7+ mutasi Route Handler `/api/dashboard/*`** wajib memanggil `validateDashboardCsrf(request)` + `requireCoordinatorSession()`, dan halaman klien wajib memakai `requestJson()` (`X-CSRF-Token` dari cookie `dpm_ums_csrf` + *single-flight* `POST /api/v1/auth/refresh` hanya saat cookie CSRF ada).
3. **Celah Kontrak Aktif Frontend ↔ Backend (Wajib Diperhatikan Saat Migrasi Fitur):**
   - `BACKEND_PERMISSIONS` di `src/features/auth/permissions.ts` baru memuat `12` permission lama (belum memiliki 4 permission `master.*.manage`), dan `KNOWN_ROLES` belum memasukkan `super_admin`.
   - `src/app/aspirasi/lacak/page.tsx` masih memakai `GET /api/public/aspirations/${ticket}` dengan nomor tiket di URL; kontrak backend aktif menggunakan **`POST /api/v1/public/aspirations/track`** dengan nomor tiket + `kode_akses` di body JSON (tidak pernah di URL).
   - `src/app/aspirasi/kirim/page.tsx` masih memakai `CATEGORY_MAP`/`CAMPUS_MAP` statis; backend menyediakan `/api/v1/meta/*`.
4. **Aturan UI, Bahasa (`i18n`), dan Desain (`globals.css`, `ProtectedRoute.tsx`, `dashboard/types.ts`):**
   - `MlClassificationInfo.confidencePercent` bertanda `@deprecated Do not render confidence percentages in UI` — UI tetap dilarang merender persentase kepercayaan ML.
   - Halaman `/dashboard/*` dipaksa menggunakan Bahasa Indonesia (`getDictionary("id")` di `ProtectedRoute.tsx`), sedangkan halaman publik menggunakan `useI18n()` (`id`/`en`).
   - Pertahankan token 3 lapis `src/app/globals.css` (Royal Navy `#0E2A52` 60%, Cream `#F4EDE0`/Paper `#FAF7F0` 30%, Sovereign Gold `#EEB53C` 10% dengan `--color-yellow-ink`), font di `src/app/layout.tsx`, serta blok auto-generated `AGENTS.md` (`next dev`).

---

## User Review Required

> [!IMPORTANT]
> Perubahan hanya akan menyentuh file aturan (`GEMINI.md`) dan skill (`.agents/skills/*/SKILL.md`) di **backend** dan **web frontend**. Tidak ada perubahan pada source code aplikasi (`app/`, `src/`), migrasi DB, test, `.env`, database MySQL, `AGENTS.md`/`CLAUDE.md`, maupun `dataset-generator`.

1. **Penulisan Ulang Backend (`GEMINI.md` & `.agents/skills/dpm-ums-backend-workflow/SKILL.md`):**
   - Mengganti bagian yang usang (`ml/` -> `app/modules/classification/artifacts/`) serta menambahkan invarian nyata yang belum tercatat (registry model `app/models/registry.py`, isolasi `super_admin`, 3 file test penahan jumlah OpenAPI paths, post-commit ML isolation, IP masking & append-only audit logs).
2. **Pembuatan Baru Web Frontend (`GEMINI.md` & `.agents/skills/dpm-ums-frontend-integration/SKILL.md`):**
   - Menambahkan guardrail permanen (`GEMINI.md`) yang kompatibel berdampingan dengan `AGENTS.md` / `CLAUDE.md` serta 9 skill UI yang sudah ada (`banner-design`, `brand`, `design`, `design-system`, `design-taste-frontend`, `modern-web-guidance`, `slides`, `ui-styling`, `ui-ux-pro-max`, `impeccable`), plus skill integrasi FastAPI & verifikasi (`npm run lint`, `npx tsc --noEmit`, `node --test test/auth-integration.test.mjs`).

---

## Open Questions

> [!NOTE]
> Tidak ada blocker kritis untuk menulis file aturan dan skill. Namun ada **1 hal klarifikasi ringan** jika Anda ingin menyesuaikan aturan tampilan ML di frontend/backend:
> - Backend kini menyimpan `prob_kategori`/`prob_urgensi`/`prob_unit_tujuan` pada `prediksi_ml` untuk kebutuhan kalibrasi/riset, sementara frontend `dashboard/types.ts` masih menandai `confidencePercent` sebagai `@deprecated Do not render confidence percentages in UI`. Dalam rancangan `GEMINI.md` di bawah, saya mempertahankan aturan bahwa **UI tidak menampilkan persentase confidence ML** dan **backend tetap memisahkan prediksi ML dari validasi manusia (HITL)**. Beri tahu jika Anda ingin mengubah kebijakan tampilan probabilitas tersebut di frontend.

---

## Proposed Changes

### Component 1: Backend (`D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa`)

#### [MODIFY] [GEMINI.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/GEMINI.md)
Ditulis ulang agar mencakup guardrail keselamatan DB/Git/privasi/AsyncSession yang ada sekaligus invarian arsitektur & RBAC/ML aktual (~3.4 KB, batas 24 KB):

```markdown
---
description: Guardrail wajib, keamanan, privasi, RBAC, dan invarian arsitektur backend Sistem Pengaduan & Aspirasi Mahasiswa DPM UMS.
---

# Project Rules — Backend DPM UMS

## 1. Keselamatan Database, Lingkungan & Repositori Terkait
- **Dilarang keras** memodifikasi database development (`db_pengaduan_aspirasi`), production, `.env` lokal, `dataset-generator`, maupun repository frontend (`D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa`) saat mengerjakan tugas backend.
- Seluruh pengujian DB wajib berjalan melalui `TestDatabaseContext` (`test/db_guard.py`) pada database pengujian terisolasi (`db_pengaduan_aspirasi_pytest` / `test_db_pengaduan_*`), dan memastikan `LEFTOVER_PYTEST_DBS` bersih setelah test selesai.
- Jangan melakukan `git commit`, `git reset`, `git clean`, atau `git checkout` destruktif tanpa instruksi eksplisit pengguna. Pertahankan seluruh perubahan lokal yang belum di-commit.

## 2. Tata Kelola Dokumentasi, Kontrak & Keputusan Bisnis
- Jangan membuat ulang dokumen PRD, arsitektur, ERD, atau audit ketika acuan resmi di `docs/` (`business-rules.md`, `PRD.md`, `architecture.md`, `api-contract.md`, dan dokumen Phase 2.2.0) sudah tersedia; lakukan pemeriksaan terarah sesuai cakupan tugas.
- Jika pengguna menempelkan rencana tahap lama untuk melanjutkan pekerjaan, **periksa lebih dulu** `git status --short` dan isi aktual `app/` serta `test/` sebelum menyusun rencana atau menulis kode.
- **Disiplin Status & Master Kanonis:** Gunakan keputusan `DECIDED` sebagai aturan implementasi. Jangan mempromosikan `PROPOSED`/`OPEN` (seperti `is_rahasia` atau kebijakan pemulihan kode akses) menjadi `DECIDED`, jangan mengarang data operasional UMS fiktif (fakultas/prodi/lokasi), dan jangan mengubah 9 kategori / 13 unit kanonis pada `app/modules/classification/ml/constants.py` secara sepihak.

## 3. Keamanan, RBAC, Privasi & Integritas Audit
- **Privasi, Kode Akses & Log:** Jangan pernah mencatat teks mentah `judul`/`isi` aspirasi anonim, PII pelapor (`nama`, `nim`, `email`, `whatsapp`), `kode_akses`, `captcha_token`, atau secret ke log/respons publik. Jangan mengembalikan `kode_akses` plaintext setelah respons pembuatan awal atau meletakkannya di URL. `RequestContextLoggingMiddleware` wajib tetap memasking `client_ip` pada `/api/v1/public/aspirations*`.
- **RBAC Granular & Isolasi `super_admin`:** Seluruh endpoint `/dashboard/*` dan `/admin/meta/*` wajib menegakkan permission DB via `require_permissions(...)` (`PermissionCode`), bukan cek nama role. Mutasi terautentikasi wajib memakai `require_csrf`. Master data formulir dikelola melalui `master.*.manage` (`koordinator`); jangan memberikan izin operasional/workflow/advokasi Komisi I kepada `super_admin` dan pertahankan guard `_ensure_no_role_escalation` di `app/modules/users/service.py`.
- **Riwayat Append-Only:** Jangan melakukan hard delete terhadap `riwayat_status`, `riwayat_validasi_klasifikasi`, maupun `riwayat_ekspor`, atau terhadap master data yang sudah direferensikan aspirasi.

## 4. Pipeline Intake, ML & Async SQLAlchemy
- **Commit Sebelum ML:** Alur submit wajib memverifikasi CAPTCHA lebih dulu, lalu me-persist + `commit()` aspirasi sebelum memanggil `ClassificationService.classify_after_submit()` agar kegagalan inferensi `LinearSVC` + `TfidfVectorizer` tidak pernah menggagalkan penyimpanan aspirasi. Pertahankan pemisahan hasil prediksi `prediksi_ml` dari keputusan validasi manusia (`riwayat_validasi_klasifikasi`).
- **Async SQLAlchemy Session:** Hindari `await session.expire_all()` setelah `commit()` karena dapat memicu `MissingGreenlet` pada relasi/atribut aktor. Simpan ID skalar sebelum `commit()` dan gunakan `.execution_options(populate_existing=True)` pada query reload.
```

#### [MODIFY] [SKILL.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/.agents/skills/dpm-ums-backend-workflow/SKILL.md)
Ditulis ulang agar akurat terhadap struktur aktual modul (`classification/ml/`, `classification/artifacts/`, `app/models/registry.py`) dan seluruh 3 file test inventaris OpenAPI (~3.9 KB):

```markdown
---
name: dpm-ums-backend-workflow
description: >-
  Checklist dan prosedur teknis untuk mengimplementasikan fitur, model & migrasi
  Alembic, pipeline ML Linear SVM + TF-IDF, dan verifikasi regresi pada backend
  FastAPI + MySQL 8 Modular Monolith DPM UMS.
---

# DPM UMS Backend Implementation & Verification Workflow

Gunakan skill ini setiap kali menambah atau mengubah modul, model SQLAlchemy,
endpoint API, migrasi Alembic, atau komponen ML di `app/` dan `test/`.

## 1. Pemeriksaan Pra-Eksekusi (Terarah)
1. Cek state aktual dengan `git status --short` dan daftar revisi di `alembic/versions/` agar tidak mengulang tahap yang sudah selesai.
2. Untuk perubahan router/API: periksa `app/main.py` (`_build_api_v1_router`) dan hitung **unique OpenAPI URL paths** (bukan jumlah method HTTP).
3. Di PowerShell 5.1, gunakan `.\.venv\Scripts\python.exe` secara langsung; jangan memakai `&&` / `||` atau utilitas POSIX (`grep`, `head`, `rm -rf`).

## 2. Pola Teknis Penting di Repo Ini

### A. Registry Model & Migrasi Alembic MySQL 8
- Setiap modul baru yang memiliki model ORM wajib didaftarkan dalam urutan topologi di `app/models/registry.py` (`MODEL_MODULES`) agar `Base.metadata` dan `alembic check` akurat.
- Sebelum menjalankan `op.drop_constraint(..., type_='unique')` pada kolom yang direferensikan Foreign Key, **buat lebih dulu** indeks non-unik pengganti (`op.create_index(...)`) untuk mencegah MySQL `ERROR 1553`.
- Lengkapi `downgrade()` dengan guard `COUNT(*)` jika perubahan mengubah kolom `NOT NULL -> NULL` atau melonggarkan `UNIQUE` menjadi `1:N`.
- Wajib verifikasi round-trip (`upgrade` & `downgrade`) pada DB test terisolasi dan pastikan `.\.venv\Scripts\python.exe -m alembic check` bebas drift tanpa menyentuh `db_pengaduan_aspirasi`.

### B. Query MySQL `ONLY_FULL_GROUP_BY`, Upload & Async Reload
- Pada agregasi analitik (`reports`, `dashboard`, `advocacy`), hindari kolom non-agregat di luar `GROUP BY`; pisahkan query agregasi terkelompok lalu gabungkan di Python bila perlu menjaga seluruh item detail.
- Simpan file upload/ekspor hanya di bawah `settings.UPLOAD_DIR` (`uploads/`, `uploads/reports/`) di luar webroot dengan sanitasi path dan bersihkan file sementara jika transaksi DB gagal.
- Gunakan `.execution_options(populate_existing=True)` saat mengambil ulang entitas setelah `await session.commit()` alih-alih `session.expire_all()`.

### C. Pipeline & Pengujian ML (`LinearSVC` + `TfidfVectorizer`)
- Gunakan satu sumber preprocessing (`IndonesianTextPreprocessor` di `app/modules/classification/ml/preprocessing.py`). Perhatikan bahwa `PySastrawi` melakukan stemming sebelum filter stopword pasca-stemming (mis. `"perbaikan"` -> `"baik"` terhapus sebagai stopword).
- Artifact produksi dimuat saat startup melalui `ArtifactLoader` dari `app/modules/classification/artifacts/` (`model_result/pipeline_aspirasi_ums.joblib`, `dataset/dataset_aspirasi_ums_full.csv`), bukan folder terpisah.
- Semua fixture dataset / `.joblib` untuk pengujian **harus** ditulis di `tmp_path` pytest — jangan menimpa artifact operasional di `app/modules/classification/artifacts/`.

## 3. Sinkronisasi Test Inventaris & Verifikasi Akhir
Setiap kali menambah, mengubah, atau menghapus endpoint FastAPI atau tabel skema:
1. Perbarui `expected_paths` di `test/test_auth06_integration.py` (memastikan seluruh rute `/dashboard/*` dan `/admin/meta/*` memakai dependency RBAC + `require_csrf` pada mutasi).
2. Perbarui statement import dan `assert len(app.openapi()['paths']) == <jumlah>` di `test/test_foundation_stabilization.py` (serta `test/test_database_schema.py` jika mengubah daftar tabel/enum).
3. Perbarui `assert len(application.openapi()["paths"]) == <jumlah>` di `test/classification/test_wave451_ml_foundation.py`.
4. Jalankan validasi:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest <file_test_terkait> -v
   .\.venv\Scripts\python.exe -m pytest -v
   .\.venv\Scripts\python.exe -m alembic check
   .\.venv\Scripts\python.exe -c "from app.main import app; print('OpenAPI paths:', len(app.openapi()['paths']))"
   ```
5. Verifikasi akhir: database dev tetap pada revisi awalnya (`LEFTOVER_PYTEST_DBS = []`), `.env` dan frontend tidak berubah.
```

---

### Component 2: Web Frontend (`D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa`)

#### [NEW] [GEMINI.md](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/GEMINI.md)
Aturan always-on baru (~3.2 KB, jauh di bawah batas 24 KB) yang berdampingan aman dengan `AGENTS.md`, `CLAUDE.md`, dan 9 skill UI di `.agents/skills/`:

```markdown
---
description: Guardrail wajib keamanan Next.js 16 BFF, CSRF, RBAC, sistem desain DPM UMS, dan kontrak integrasi backend untuk frontend Portal & Dashboard DPM UMS.
---

# Project Rules — Frontend DPM UMS

## 1. Kompatibilitas Next.js 16 & Keselamatan Workspace
- Tetap patuhi `AGENTS.md` / `CLAUDE.md`: sebelum menulis atau mengubah fitur yang menyentuh App Router, Route Handler, `cookies()`, atau `headers()` pada Next.js `16.3.6`, periksa panduan terkait di `node_modules/next/dist/docs/`. Jangan menghapus blok `<!-- BEGIN:nextjs-agent-rules -->` di `AGENTS.md` karena dihasilkan ulang oleh `next dev`.
- Jangan melakukan `git commit`, `git reset`, `git clean`, atau `git checkout` destruktif tanpa instruksi eksplisit pengguna. Pertahankan seluruh perubahan lokal yang belum di-commit.
- Saat mengerjakan frontend, dilarang memodifikasi repository backend (`D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa`), database MySQL backend, maupun `.env.local` kecuali diminta eksplisit.

## 2. Keamanan Auth, BFF Proxy, CSRF & Batas Secret
- **Zero Client Token Storage & Mock Bypass:** Dilarang menyimpan token sesi/refresh di `localStorage`/`sessionStorage`, memalsukan array `permissions` di `mapBackendUserToFrontendUser()`, atau menyisipkan HMAC mock auth / hardcoded demo credentials di `src/features/`.
- **Batas Server vs Client Env:** Secret server (`DPM_SESSION_SECRET`, `INTERNAL_API_BASE_URL`, `INTERNAL_API_KEY`) hanya boleh dibaca lewat `src/config/serverEnv.ts` — dilarang keras mengimpornya dari komponen `"use client"`. Jangan menyimpan secret di `NEXT_PUBLIC_*` dan akses `process.env.NEXT_PUBLIC_*` secara eksplisit per properti (`src/config/env.ts`).
- **Route Pensiun & CSRF Double-Submit:** Endpoint prototipe `/api/auth/login`, `/api/auth/logout`, dan `/api/auth/me` sudah dinonaktifkan (`503 AUTH_PROVIDER_UNCONFIGURED`) dan harus tetap memiliki `0` caller di `src/`. Semua mutasi `/api/dashboard/*` wajib memanggil `validateDashboardCsrf(request)` + `requireCoordinatorSession()` (`src/features/dashboard/server/authGuard.ts`), dan mutasi dari klien wajib memakai `requestJson()` (`src/features/auth/services/httpClient.ts`) agar header `X-CSRF-Token` dan *single-flight* `/api/v1/auth/refresh` berjalan konsisten.

## 3. RBAC, Pelacakan Aman, ML UI, i18n & Desain
- **RBAC Fail-Closed:** Otorisasi `/dashboard/*` di `ProtectedRoute.tsx` dan `src/features/auth/permissions.ts` wajib memeriksa `user.permissions` berbasis backend secara *fail-closed*; jangan mengganti cek permission dengan asumsi role klien.
- **Privasi Pelacakan & ML UI:** Jangan memindahkan `kode_akses` ke query/path URL saat bermigrasi ke `POST /api/v1/public/aspirations/track`. Jangan me-render `confidencePercent` ML di UI (`@deprecated` di `src/features/dashboard/types.ts`).
- **i18n & Sistem Desain Institusional:** Halaman internal `/dashboard/*` mengunci kamus Bahasa Indonesia (`getDictionary("id")` di `ProtectedRoute.tsx`), sedangkan halaman publik menggunakan `useI18n()` (`src/i18n/`). Pertahankan palet 3 lapis di `src/app/globals.css` (Royal Navy `#0E2A52`, Paper/Cream `#FAF7F0`/`#F4EDE0`, Sovereign Gold `#EEB53C` + `--color-yellow-ink`) dan 4 font Google pada `src/app/layout.tsx`.
```

#### [NEW] [SKILL.md](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/.agents/skills/dpm-ums-frontend-integration/SKILL.md)
Skill prosedural on-demand untuk integrasi endpoint FastAPI `/api/v1/*`, sinkronisasi permission/tracking/meta, dan verifikasi (~3.3 KB):

```markdown
---
name: dpm-ums-frontend-integration
description: >-
  Checklist integrasi endpoint FastAPI (/api/v1/*) ke Next.js 16 App Router (BFF
  proxy, cookie HttpOnly, CSRF double-submit, sinkronisasi RBAC permissions dan
  kontrak aspirasi/dashboard), serta verifikasi eslint, tsc, dan integration test
  pada frontend DPM UMS.
---

# DPM UMS Frontend Integration & Verification Workflow

Gunakan skill ini saat menyambungkan halaman publik atau dashboard dari handler
prototipe (`/api/public/*`, `/api/dashboard/*`) ke backend FastAPI (`/api/v1/*`),
mengubah alur auth/RBAC/CSRF, atau memverifikasi perubahan kode di `src/`.

## 1. Pemeriksaan Pra-Eksekusi
1. Baca dokumentasi Next.js relevan di `node_modules/next/dist/docs/` sebelum mengubah Route Handler, `cookies()`, atau `headers()`.
2. Periksa `src/config/env.ts` (`API_ENDPOINTS`, `apiUrl`) untuk memetakan endpoint yang sudah memakai `/api/v1/*` vs yang masih mengarah ke prototipe `/api/dashboard/*` atau `/api/public/*`.
3. Saat bermigrasi dari handler prototipe ke backend, perhatikan celah kontrak yang masih perlu diselaraskan:
   - **RBAC:** `src/features/auth/permissions.ts` (`BACKEND_PERMISSIONS` & `KNOWN_ROLES`) perlu disinkronkan dengan 16 `PermissionCode` backend (`master.*.manage`) dan peran `super_admin`.
   - **Master Data & Intake:** Ganti `CATEGORY_MAP`/`CAMPUS_MAP` statis pada `src/app/aspirasi/kirim/page.tsx` dengan `GET /api/v1/meta/*` dan dukung 3 mode identitas, `multipart/form-data`, `captcha_token`, serta tampilan satu kali `kode_akses`.
   - **Pelacakan:** Ganti `GET /api/public/aspirations/${ticket}` di `src/app/aspirasi/lacak/page.tsx` dengan `POST /api/v1/public/aspirations/track` (mengirim tiket + `kode_akses` di body JSON, bukan URL).

## 2. Pola Integrasi & Keamanan
1. **Same-Origin BFF Proxy:** Untuk proxy `/api/v1/*`, ikuti `src/features/auth/server/bffAuthProxy.ts` (`proxyToBackendAuth`): teruskan `cookie`, `origin`, `referer`, `x-csrf-token`, `x-forwarded-for`, salin seluruh `Set-Cookie` melalui `getSetCookie()`, teruskan header rate-limit (`Retry-After`, `X-RateLimit-*`, `X-Request-ID`), dan set `Cache-Control: no-store`.
2. **Client HTTP & Single-Flight Refresh:** Gunakan `requestJson()` di `src/features/auth/services/httpClient.ts` agar header double-submit `X-CSRF-Token` (cookie `dpm_ums_csrf`) terpasang otomatis pada mutasi dan `401` ter-deduplikasi ke satu `POST /api/v1/auth/refresh`.
3. **Pelestarian Skill UI:** Untuk pekerjaan visual/komponen UI murni, rujuk skill UI yang sudah terpasang di `.agents/skills/` (`design-system`, `ui-styling`, `impeccable`, `ui-ux-pro-max`) tanpa menimpa token `src/app/globals.css`.

## 3. Verifikasi Akhir (PowerShell 5.1)
Pastikan seluruh pemeriksaan berikut lulus tanpa mengubah `.env.local` atau menambah caller ke rute `/api/auth/*` yang sudah pensiun:
```powershell
npm run lint
npx tsc --noEmit
node --test test/auth-integration.test.mjs
```
Jika mengubah alur auth, `permissions.ts`, `authGuard.ts`, `httpClient.ts`, atau Route Handler BFF, tambahkan/perbarui skenario uji di `test/auth-integration.test.mjs` menggunakan helper `loadTsModule`.
```

---

## Verification Plan

Setelah rencana ini disetujui dan keempat file di atas ditulis/diperbarui:

### Automated Checks (Read-Only Non-Mutating)
1. **Validasi Batas Ukuran & Frontmatter:** Verifikasi seluruh file `GEMINI.md` berukuran jauh di bawah batas `24 KB` dan seluruh `SKILL.md` memiliki frontmatter YAML `name` + `description` yang valid.
2. **Validasi Non-Mutasi Repositori & Lingkungan:**
   - Backend: `git -C "D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa" status --short` (memastikan hanya `GEMINI.md` dan `.agents/skills/dpm-ums-backend-workflow/SKILL.md` yang berubah dari aksi tahap ini; source `app/`, `test/`, `alembic/`, `.env`, `docs/` tidak tersentuh).
   - Frontend: `git -C "D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa" status --short` (memastikan hanya `GEMINI.md` dan `.agents/skills/dpm-ums-frontend-integration/SKILL.md` yang bertambah di luar 163 perubahan lokal yang ada sebelumnya).
   - Dataset Generator: pastikan `0` perubahan pada `D:\Skripsi\website\dataset-generator`.
3. **Verifikasi Frontend Eksisting Tetap Utuh:**
   ```powershell
   Set-Location "D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa"
   npm run lint
   npx tsc --noEmit
   node --test test/auth-integration.test.mjs
   ```

### Manual Verification
- Meninjau isi akhir `GEMINI.md` dan `SKILL.md` pada kedua proyek agar tidak ada fakta usang, nama file/simbol keliru, atau instruksi yang bertentangan dengan `AGENTS.md`/`CLAUDE.md` maupun `docs/` resmi.
