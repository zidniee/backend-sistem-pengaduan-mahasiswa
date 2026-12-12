# Implementation Plan — Phase 1: Backend Documentation
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

## Goal Description

Menyusun tiga dokumen resmi backend di direktori `docs/` sebagai acuan utama pengembangan **FastAPI Modular Monolith** tahap selanjutnya, berdasarkan hasil [phase-0-repository-audit.md](file:///C:/Users/MSI/.gemini/antigravity-cli/brain/694f6f10-8fdd-437a-9ef0-a89155df4107/phase-0-repository-audit.md), keputusan Phase 0 yang telah disetujui, serta verifikasi langsung terhadap source code aktual backend dan frontend:

1. `docs/PRD.md` — **Product Requirements Document** (kebutuhan bisnis, aktor, aturan bisnis, status realisasi, NFR, keputusan terbuka, acceptance criteria).
2. `docs/architecture.md` — **Backend System & Technical Architecture** (topologi sistem, tech stack, struktur Modular Monolith aktual, 8 modul, lifecycle/middleware/logging, 20 tabel ORM & 5 migrasi Alembic, keamanan AUTH-01–07, integrasi frontend, arsitektur target modul bisnis, testing & deployment).
3. `docs/api-contract.md` — **Official Backend API Contract** (konvensi HTTP/cookie/CSRF/rate-limit/error, detail 12 endpoint aktif `[Implemented]`, pemetaan integrasi & prototipe frontend `[Frontend Prototype]`, dan ringkasan endpoint target `[Planned]`).

### Hasil Verifikasi Ulang Repository Sebelum Menyusun Rencana (2026-12-01)
- **Keberadaan dokumen target:** `docs/PRD.md`, `docs/architecture.md`, dan `docs/api-contract.md` **belum ada** (`exists=False`). `requirement_api.md` dan `docs/README.md` ada dan utuh.
- **Drift dari Audit Phase 0:** **Nol drift** — status Git identik dengan audit Phase 0 (26 file termodifikasi + 8 file/direktori baru belum di-commit sejak commit `8c3df04`).
- **Verifikasi Live OpenAPI (`app.main:app`, in-memory tanpa menyentuh DB/Redis):**
  - OpenAPI `3.1.0`, Title `Sistem Manajemen Aspirasi Mahasiswa DPM UMS`, Version `1.0.0`.
  - Terkonfirmasi **10 path unik** dan **12 operasi aktif**: `/health` (`GET`), `/api/v1/health` (`GET`), `/api/v1/auth/login` (`POST`), `/api/v1/auth/refresh` (`POST`), `/api/v1/auth/me` (`GET`), `/api/v1/auth/logout` (`POST`), `/api/v1/users` (`GET`, `POST`), `/api/v1/users/{user_id}` (`GET`, `PATCH`), `/api/v1/users/{user_id}/role` (`PUT`), `/api/v1/users/{user_id}/status` (`PATCH`).
  - **Temuan baru yang terverifikasi pada OpenAPI:** Skema OpenAPI otomatis dari FastAPI menyertakan `HTTPValidationError` / `ValidationError` untuk `422`, sedangkan runtime `validation_exception_handler` di [exceptions.py](file:///d:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/exceptions.py#L269-L288) mengembalikan amplop kustom `{ "error", "code": "VALIDATION_ERROR", "details": [{ "field", "message", "type" }] }`. Perbedaan ini akan dicatat eksplisit di `docs/api-contract.md`.
- **Verifikasi route prototipe frontend:** Dikonfirmasi 14 file route prototipe Next.js (`12` di `/api/dashboard/*` — termasuk `POST /api/dashboard/aspirations` untuk pencatatan manual koordinator — dan `2` di `/api/public/aspirations*`), 4 BFF proxy `/api/v1/auth/*`, serta 3 legacy route `/api/auth/*` yang sudah dipensiunkan (`503 AUTH_PROVIDER_UNCONFIGURED`).

---

## User Review Required

> [!IMPORTANT]
> **Kepatuhan Ketat Batasan Phase 1 (Documentation-Only):**
> - **Hanya 3 file yang akan dibuat:** `docs/PRD.md`, `docs/architecture.md`, dan `docs/api-contract.md`.
> - **Tidak ada file lain yang diubah:** `requirement_api.md`, `docs/README.md`, seluruh file `.py`, `.ts`, `.tsx`, `.js`, `.env*`, `requirements*.txt`, migrasi Alembic, database, dan frontend **tidak akan disentuh**, serta **tidak ada commit Git** yang dijalankan.
> - **Keamanan & Kejujuran Fakta:** Tidak ada nilai secret/password/token/DSN penuh dari `.env` yang dituliskan; seluruh data contoh ditandai jelas sebagai data fiktif; status test membedakan secara tegas antara koleksi `pytest --collect-only` (`56 tests`) dan laporan eksekusi historis di `docs/reports/` (tidak ada klaim test baru dijalankan di Phase 1).

> [!NOTE]
> **Keputusan Phase 0 yang Dikunci di Seluruh 3 Dokumen:**
> 1. **Label Status Konsisten:** `[Implemented]`, `[Frontend Prototype]`, dan `[Planned]` (satu domain boleh memiliki status berbeda antara lapisan UI dan lapisan API/ORM).
> 2. **RBAC `user.manage`:** Tetap **0 default grant** untuk seluruh role (`koordinator`, `anggota`, `mahasiswa`); pemegang kewenangan dicatat sebagai **Keputusan Terbuka**.
> 3. **Success Response API:** Endpoint aktif menggunakan **payload domain langsung** (`{ user, message }`, `{ items, meta }`, dll.); `ApiResponse`/`PaginatedResponse` di `app/core/response.py` dicatat belum dipakai di endpoint aktif, dan panduan pola untuk endpoint baru dicatat terpisah tanpa mengubah kode saat ini.
> 4. **Kategori & Aturan Bisnis:** 6 kategori pada `app/models/seed.py` didokumentasikan sebagai **kategori awal seeder** (bukan label training ML final sebelum validasi dataset & keputusan resmi); format tiket usulan `ASP-UMS-YYYY-NNNN`; survei kepuasan masuk cakupan sistem; registrasi mandiri adalah pengembangan lanjutan; `anggota` dilarang menutup kasus (`aspiration.resolve`) dan mengoreksi ML (`classification.validate`) berdasarkan `policies.py` (dengan catatan discrepancy terhadap dump historis `skripsi`).
> 5. **Dokumen Historis:** `requirement_api.md` dipertahankan utuh sebagai referensi historis perencanaan awal.

---

## Open Questions

Seluruh keputusan utama Phase 0 telah Anda tetapkan. Hanya satu catatan administratif yang perlu dikonfirmasi bila diinginkan (tidak memblokir Phase 1):
- Karena Section 8 membatasi perubahan **hanya** pada `docs/PRD.md`, `docs/architecture.md`, dan `docs/api-contract.md`, file `docs/README.md` tidak akan dimodifikasi pada Phase 1 (tautan indeks ke tiga dokumen baru bisa ditambahkan terpisah jika Anda mengizinkan di tahap berikutnya).

---

## Proposed Changes

### Batas Tanggung Jawab & Anti-Duplikasi Antar-Dokumen

| Aspek | Pemilik Utama (*Single Source of Truth*) | Referensi dari Dokumen Lain |
| :--- | :--- | :--- |
| Latar belakang, aktor, kebutuhan fungsional, aturan bisnis, KPI/SLA, privasi, NFR, keputusan terbuka | `docs/PRD.md` | Ditautkan dari `architecture.md` dan `api-contract.md` |
| Stack, topologi sistem, struktur folder/modul, layer Modular Monolith, middleware, logging, ERD 20 tabel & migrasi, mekanisme AUTH-01–07, BFF/CORS, testing & deployment | `docs/architecture.md` | Ditautkan dari `PRD.md` dan `api-contract.md` |
| Konvensi HTTP, cookie/CSRF/rate-limit headers, katalog error code, spesifikasi lengkap 12 endpoint aktif, pemetaan 21 route Next.js, ringkasan endpoint target | `docs/api-contract.md` | Ditautkan dari `PRD.md` dan `architecture.md` |

---

### Document 1 — Product Requirements Document

#### [NEW] [PRD.md](file:///d:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/PRD.md)

Menyusun dokumen PRD lengkap dengan metadata versi & tanggal (`v1.0`, `2026-12-01`) dan 8 bagian utama:

1. **Pendahuluan** — latar belakang DPM UMS Komisi I Advokasi & Pengawasan, tujuan produk, ruang lingkup Phase 1 vs lanjutan, tabel istilah/definisi, dan legenda 3 label status (`[Implemented]`, `[Frontend Prototype]`, `[Planned]`) serta relasi terhadap `../requirement_api.md` (historis).
2. **Gambaran Produk** — arsitektur fungsional dua permukaan (Portal Publik Kelembagaan + Dashboard Internal Komisi I), tujuan kelembagaan, dan batasan sistem saat ini (in-memory frontend prototype vs MySQL persisten).
3. **Aktor dan Hak Akses** — profil aktor (`Publik`, `Mahasiswa`, `Anggota Komisi I`, `Ketua Komisi I / Koordinator`), matriks kewenangan tingkat bisnis & 12 kode permission aktual (merujuk `app/modules/rbac/policies.py`), serta penegasan `user.manage` berstatus **0 default grant / Keputusan Terbuka**.
4. **Status Implementasi dan Roadmap** — peta realisasi jujur: Fondasi & `AUTH-01`–`AUTH-07` (`[Implemented]`), layar & API in-memory Next.js (`[Frontend Prototype]`), serta domain bisnis backend yang belum aktif (`[Planned]`), dengan pemisahan tegas antara "model ORM sudah ada" vs "fitur API/service sudah aktif".
5. **Kebutuhan Fungsional** — dirinci per 8 area domain dengan badge status eksplisit:
   - 5.1 Autentikasi & Manajemen Sesi `[Implemented]`
   - 5.2 RBAC & Manajemen Pengguna `[Implemented — Backend Only]`
   - 5.3 Pengajuan Aspirasi Publik, Lampiran & Pelacakan Tiket `[Frontend Prototype / Planned]`
   - 5.4 Klasifikasi Linear SVM + TF-IDF & Human-in-the-Loop `[Planned]` (larangan keras *confidence score* / probabilitas)
   - 5.5 Verifikasi Intake, Manajemen Kasus, Workflow & SLA `[Frontend Prototype / Planned]`
   - 5.6 Manajemen Tim, Penugasan PIC & Kinerja Anggota `[Frontend Prototype / Planned]`
   - 5.7 Advokasi (Audiensi, Bank Isu, Pemetaan Isu, Agenda Parlemen) `[Frontend Prototype / Planned]`
   - 5.8 Dashboard Analitik & Ekspor Laporan PDF/XLSX/CSV `[Frontend Prototype / Planned]`
6. **Aturan Bisnis** — diagram Mermaid **Target Business Workflow** (`flowchart TD` & `stateDiagram-v2`, berlabel `[Target]`), pemodelan Opsi A (`aspirasi` tunggal diperluas `status_verifikasi` + `nomor_kasus`), 6 kategori awal seeder (bukan label ML final), format tiket usulan `ASP-UMS-YYYY-NNNN`, aturan anonimitas (`mode_identitas=anonim`) & kerahasiaan (`is_rahasia`), pembatasan `anggota` (`aspiration.resolve` & `classification.validate` ditolak + catatan discrepancy dump `skripsi`), definisi matematis 9 KPI/SLA, aturan survei kepuasan (cakupan sistem) & registrasi mandiri (fase lanjut).
7. **Non-Functional Requirements (NFR)** — Security, Performance, Reliability, Usability, Auditability, dan Privacy (dipisahkan mana yang sudah ditegakkan `[Implemented]` dan mana yang target `[Planned]`).
8. **Keputusan Terbuka & Acceptance Criteria** — tabel keputusan terbuka (pemegang `user.manage`, validasi label training ML final, mekanisme anti-spam survei anonim, pemakaian `ApiResponse` untuk modul baru, cakupan portal non-aspirasi/kontak) serta kriteria penerimaan per fase.

---

### Document 2 — Backend System & Technical Architecture

#### [NEW] [architecture.md](file:///d:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/architecture.md)

Menyusun dokumen arsitektur teknis lengkap (`v1.0`, `2026-12-01`) dengan 14 bagian terstruktur dan diagram Mermaid valid yang memisahkan kondisi **Aktual** vs **Target**:

1. **Gambaran Arsitektur Sistem** — alasan pemilihan FastAPI Modular Monolith & ringkasan status aktual vs target.
2. **Technology Stack & Runtime Environment** — tabel versi paket terverifikasi di `.venv` (`Python 3.12.10`, `FastAPI 0.161.1`, `SQLAlchemy 2.1.6`, `asyncmy 0.2.17`, `Alembic 1.20.1`, `PyJWT 2.15.1`, `pwdlib 0.3.1`/`argon2-cffi`, `redis 8.2.0`, `scikit-learn 1.9.1`, `Next.js 16.3.6`) serta tabel variabel environment (hanya **nama variabel & fungsi**, tanpa nilai rahasia) + catatan ketidaksinkronan `requirements-lock.txt`.
3. **Topologi Integrasi** — **Mermaid System Context & Component Diagram** (`flowchart LR`) membedakan jalur aktif (`Browser → Next.js Direct/BFF → FastAPI → MySQL + Redis`) dan komponen target (`Private Uploads Storage`, `ML Joblib Artifacts [Target]`).
4. **Struktur Repository Backend** — peta direktori aktual termasuk penandaan file/folder kosong (`ml/`, `uploads/`, `utils/`, file `.py` 0 byte) dan status working tree Git.
5. **Arsitektur Modular Monolith** — tanggung jawab tiap layer (`router`, `schemas`, `service`, `repository`, `models`, `dependencies`), mekanisme anti-circular-import PEP 562 (`__getattr__`), serta **Mermaid Module Dependency Diagram (Aktual)**.
6. **Inventarisasi 8 Modul** — dokumentasi jujur per modul (`auth`, `users`, `rbac`, `aspirations`, `classification`, `workflow`, `advocacy`, `dashboard`) yang memaparkan file aktual setiap modul tanpa memaksakan keseragaman struktur.
7. **Application Lifecycle & Request Flow** — `create_app()`, `lifespan` startup/shutdown, dan **Mermaid Request Lifecycle Diagram (Aktual)**.
8. **Middleware & Exception Handling** — urutan eksekusi 4 middleware (`CORSMiddleware` → `RequestContextLoggingMiddleware` → `SecurityHeadersMiddleware` → `RateLimitMiddleware`), catatan `/api/v1/health` tidak exempt RL, serta 11 `AppException` & 5 global exception handlers.
9. **Structured Logging & Observability** — `JsonFormatter`, `ContextVar` (`request_id`, `user_id`), `SensitiveDataFilter` (pola redaksi), dan health-check MySQL (`SELECT 1` + `@@session.time_zone`).
10. **Database Architecture** — standar `InnoDB`/`utf8mb4_unicode_ci`/UTC `+00:00`, **Mermaid ERD** (dibagi rapi menjadi 2 diagram agar mudah dibaca: *ERD Auth & RBAC [Aktif]* dan *ERD Core Aspirasi, ML, Workflow & Advocacy [Skema Terpasang — Belum Aktif di API]*), inventarisasi 20 tabel (7 aktif runtime + 1 seeder + 12 belum aktif), 17 Enum, 5 migrasi Alembic (`25c9063f2f1b` → `47c83f604605`), dan mekanisme CLI `app/models/seed.py`.
11. **Authentication & Authorization (`AUTH-01`–`AUTH-07`)** — cookie flags, JWT, Argon2id, **Mermaid Authentication Sequence**, **Mermaid Refresh Token Rotation & Reuse Detection Sequence** (InnoDB `FOR UPDATE` canonical lock order), **Mermaid RBAC Authorization Flow**, CSRF double-submit + Origin/Referer, Redis Lua ZSET 3-dimensi fail-closed `503`, dan validasi startup `production`.
12. **Frontend Integration Architecture** — mode Direct Cross-Origin vs Same-Origin BFF Proxy (`bffAuthProxy.ts`), cookie/header forwarding, single-flight silent refresh (`httpClient.ts`), server-side `authGuard.ts`, serta implikasi `TRUSTED_PROXY_HEADERS` dan `X-Forwarded-Proto`.
13. **Target Architecture Modul Bisnis `[Planned / Target]`** — rancangan target integrasi modul `aspirations`, `classification` (+ `ml/` in-process Linear SVM + TF-IDF), `workflow` (state machine + `ensure_case_access`), `advocacy`, dan `dashboard` (agregasi SQL + streaming laporan) dengan diagram target terpisah.
14. **Testing, Deployment & Technical Debt** — peta 10 file test backend (`56 tests` terdeteksi via `--collect-only`, belum dieksekusi di Phase 0/1; 7 file menarget DB dev vs 3 file isolated DB; ketergantungan live Redis `127.0.0.1:6379/1`; tanpa `conftest.py`/`pytest-cov`; E2E tidak di repo), checklist deployment `production`, dan ringkasan temuan teknis aktual.

---

### Document 3 — Official Backend API Contract

#### [NEW] [api-contract.md](file:///d:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/api-contract.md)

Menyusun dokumen kontrak API resmi (`v1.0`, `2026-12-01`) berdasarkan OpenAPI 3.1.0 dan source code aktual:

1. **Konvensi API** — Base URL (Direct `http://localhost:8000` / BFF same-origin), prefix `/api/v1`, HTTP methods, `Content-Type: application/json`, format UTC ISO-8601 (`Z`/`+00:00`), spesifikasi 3 cookie (`dpm_ums_session`, `dpm_ums_refresh`, `dpm_ums_csrf` termasuk `Path`, `HttpOnly`, `SameSite`, `Secure`, `Max-Age`), header `X-CSRF-Token` + `Origin`/`Referer`, header rate-limit (`X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, `Retry-After`), `X-Request-ID`, serta format error standar `{ "error", "code", "details" }` + katalog lengkap seluruh error code aktual.
2. **Response Contract** — penjelasan jujur bahwa 12 endpoint aktif memakai **payload domain langsung**, sementara `ApiResponse` / `PaginatedResponse` di `app/core/response.py` belum digunakan; perbandingan respons `422` runtime vs skema `HTTPValidationError` default OpenAPI; serta kebijakan pemisahan kontrak endpoint lama vs panduan endpoint baru.
3. **Bagian A — Endpoint Aktif `[Implemented]`** — tabel ringkas + spesifikasi detail per endpoint untuk seluruh **12 endpoint aktif pada 10 path unik** (terverifikasi dari OpenAPI 3.1.0 & router):
   - System Health: `GET /health`, `GET /api/v1/health`
   - Authentication: `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `GET /api/v1/auth/me`, `POST /api/v1/auth/logout`
   - User Management: `GET /api/v1/users`, `GET /api/v1/users/{user_id}`, `POST /api/v1/users`, `PATCH /api/v1/users/{user_id}`, `PUT /api/v1/users/{user_id}/role`, `PATCH /api/v1/users/{user_id}/status`
   - Setiap endpoint memuat: Method & Path, Tujuan, Auth, Permission, Request Body / Alias Field, Query/Path Parameters, Headers & Cookies, Success Response aktual, Error Responses & Status Codes, serta **contoh request & response fiktif** (bebas secret).
4. **Bagian B — Integrasi Frontend `[Frontend Prototype]`** — dokumentasi jelas bahwa route Next.js di bawah bukan endpoint FastAPI:
   - 4 BFF auth proxy (`/api/v1/auth/{login,refresh,me,logout}`),
   - 3 legacy auth route yang sudah retired (`503 AUTH_PROVIDER_UNCONFIGURED`),
   - 12 route `/api/dashboard/*` (19 handler; in-memory store; guard `authGuard.ts` & `validateDashboardCsrf` pada 7 route mutasi),
   - 2 route `/api/public/aspirations*`,
   - Tabel pemetaan route frontend saat ini ke rencana endpoint backend FastAPI + catatan gap (mis. `/api/v1/users*` belum dikonsumsi UI, `POST /api/public/aspirations` belum kirim file biner/email/WA).
5. **Bagian C — Endpoint Target `[Planned]`** — tabel ringkas (Method, Path Usulan, Tujuan, Aktor/Permission Target, Status `[Planned]`) untuk: Meta Categories, Public Aspirations & Survey, Aspirations Management & Attachments, Classification HITL, Cases & Workflow, Team Management, Advocacy (Audiences, Issues, Agenda), Dashboard Summary, Reports & Export, serta opsi masa depan (ganti password, registrasi mandiri), dengan penegasan eksplisit bahwa seluruh endpoint Bagian C **belum tersedia di OpenAPI maupun FastAPI**.

---

## Verification Plan

Seluruh verifikasi bersifat **100% read-only** (tidak menjalankan `pytest` yang memutasi DB, tidak menjalankan seeder, dan tidak mengubah file selain 3 dokumen yang diizinkan):

### Automated Read-Only Checks
1. **Validasi keberadaan, ukuran & struktur Markdown:**
   - Memeriksa ketiga file `docs/PRD.md`, `docs/architecture.md`, `docs/api-contract.md` terbentuk bersih dengan heading terurut dan tabel valid.
2. **Validasi tautan relatif (PowerShell / Python read-only script):**
   - Mengekstrak seluruh tautan Markdown relatif `[...](...)` di ketiga dokumen dan memverifikasi setiap target file benar-benar ada di disk.
3. **Validasi sintaks blok Mermaid (Python read-only script):**
   - Mengekstrak seluruh blok ```` ```mermaid ```` pada ketiga file, memeriksa tipe diagram yang didukung (`flowchart`, `sequenceDiagram`, `stateDiagram-v2`, `erDiagram`), keseimbangan tanda kutip/kurung/subgraph, ketiadaan tag HTML di label, dan memastikan diagram target diberi label jelas `[Target]`.
4. **Validasi konsistensi endpoint & label status:**
   - Membandingkan daftar endpoint Bagian A di `docs/api-contract.md` terhadap output in-memory `app.openapi()` (`10` unique paths, `12` operations).
   - Memastikan tidak ada endpoint Bagian C `[Planned]` atau Bagian B `[Frontend Prototype]` yang diberi label `[Implemented]`.
5. **Audit kebocoran secret (read-only regex & `.env` value check):**
   - Memastikan tidak ada nilai password dari `.env`, `SECRET_KEY` asli, token JWT asli, hash Argon2 asli, atau DSN berkredensial di dalam ketiga dokumen.
6. **Audit batasan Git & immutability `requirement_api.md`:**
   ```powershell
   git status --short
   git diff -- requirement_api.md
   ```
   - Memastikan `git diff` pada semua file tracked tidak bertambah dari kondisi pra-Phase 1, `requirement_api.md` dan `docs/README.md` tidak berubah, dan hanya 3 file baru (`docs/PRD.md`, `docs/architecture.md`, `docs/api-contract.md`) yang ditambahkan.

### Manual Verification & Reporting
- Meninjau keterbacaan ketiga dokumen, kecocokan nama class/model/tabel/file terhadap source code aktual, lalu menyajikan **Phase 1 Completion Report** sesuai format Section 10 dan **BERHENTI** pada Checkpoint Section 11 menunggu review pengguna sebelum memasuki Phase 2.
