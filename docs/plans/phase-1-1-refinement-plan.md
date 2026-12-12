# Implementation Plan — Phase 1.1: Documentation Refinement
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

---

## Goal Description

Menyempurnakan tiga dokumen resmi backend hasil Phase 1 berdasarkan temuan review dan verifikasi langsung terhadap source code aktual, skema OpenAPI `3.1.0`, dan dokumen pendukung (`docs/development-walkthrough.md`, laporan audit Phase 0 & AUTH-06/AUTH-07), **tanpa mengubah source code backend maupun frontend, database, migrasi Alembic, model ORM, konfigurasi, maupun kontrak API aktual**.

Ruang lingkup file yang akan diperbarui (hanya 3 file):
1. `docs/PRD.md`
2. `docs/architecture.md`
3. `docs/api-contract.md`

---

## User Review Required

> [!IMPORTANT]
> **Batasan Non-Mutasi Ketat:** Selama Phase 1.1, tidak ada satu pun file source code (`.py`, `.ts`, `.tsx`), migrasi Alembic, model ORM, konfigurasi `.env*`, test suite, `requirement_api.md`, `docs/README.md`, maupun repository frontend yang diubah. Tidak ada eksekusi test mutatif ke database atau Redis.

> [!NOTE]
> **Verifikasi Perilaku `Authorization: Bearer` + Cookie Valid (`Needs Verification` pada Test Runtime):**
> Hasil audit seluruh file di `app/` memastikan tidak ada satu pun middleware, dependency, atau service yang membaca header `Authorization` (semua endpoint terproteksi hanya membaca `request.cookies.get(settings.ACCESS_COOKIE_NAME)` di `app/modules/auth/dependencies.py:17`).
> - **Bearer sendiri (tanpa cookie):** Ditolak `401 UNAUTHENTICATED` — terverifikasi pada source code **dan** tercakup pada 3 file test (`test_auth_session.py`, `test_rbac_authorization.py`, `test_auth06_integration.py`).
> - **Bearer bersamaan dengan cookie valid:** Header `Authorization` diabaikan dan autentikasi tetap diproses dari cookie `dpm_ums_session` — terverifikasi secara **statis di source code**, namun belum ada test case otomatis yang khusus menguji kombinasi ini pada `test/`. Pada `docs/api-contract.md` dan laporan akhir Phase 1.1, verifikasi runtime uji otomatis kombinasi ini akan ditandai jujur sebagai **`Needs Verification`**.

> [!NOTE]
> **Temuan Fakta AST Dependensi `auth`, `users`, dan `rbac` (Dasar Revisi Task 2):**
> Pemeriksaan AST pada seluruh 18 file internal di `app/modules/{auth,users,rbac}/` membuktikan:
> - **Tingkat File (Python Import Graph):** **0 siklus (*acyclic DAG*)**. Risiko *Python circular import* pada tingkat paket (`__init__.py`) telah diselesaikan sepenuhnya melalui **PEP 562 lazy exports (`__getattr__`)** dan blok `if TYPE_CHECKING:`.
> - **Tingkat Modul (Arsitektural / Bounded Context):** **Ketergantungan dua arah (*architectural circular dependency*) tetap ada saat ini** pada ketiga pasangan modul (`auth ↔ users`, `auth ↔ rbac`, `users ↔ rbac`), yang akan didokumentasikan secara transparan pada `docs/architecture.md` §5.2 sesuai kondisi aktual tanpa melakukan refactoring kode.

---

## Proposed Changes

Seluruh revisi dibagi berdasarkan dokumen target (Task 1–3) diikuti penyelarasan lintas-dokumen (Task 4).

---

### Component 1 — Task 1: Revisi `docs/PRD.md`

#### [MODIFY] [PRD.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/PRD.md)

1. **Perbarui Metadata & Kotak Konvensi Status (atas dokumen):**
   - Naikkan versi dokumen ke `1.1` (Phase 1.1 Refinement) dengan keterangan status baseline yang tetap selaras.
   - Tambahkan definisi label **`Needs Verification`** (untuk perilaku/uji yang tidak dapat diverifikasi langsung) serta aturan **pemisahan eksplisit status dua dimensi (`Backend: [...]` vs `Frontend: [...]`)** agar tidak ada lagi label gabungan ambigu `[Frontend Prototype / Planned]`.

2. **Revisi §3.2 — Matriks Permission & Role (Kebijakan Akses Target Modul Bisnis):**
   - Ubah judul §3.2 dari `Matriks Permission & Role Aktual di Database [Implemented]` menjadi:
     `### 3.2 Matriks Permission & Role (Skema & Engine RBAC [Implemented] — Kebijakan Akses Target Modul Bisnis [Planned])`.
   - Tambahkan catatan penjelas bahwa:
     - Data `3` role, `12` permission, `15` mapping pada database (`roles`, `permissions`, `role_permissions`) dan layanan evaluasi `RbacService` sudah **`[Implemented]`**.
     - Untuk **11 permission modul bisnis** (`aspiration.*`, `case.view_own`, `classification.validate`, `dashboard.view`, `advocacy.manage`, `report.export`), baris pada matriks merepresentasikan **kebijakan akses target (`[Planned]` pada penegakan endpoint bisnis)** karena endpoint bisnis terkait belum aktif di FastAPI.
     - Hanya **`user.manage`** yang saat ini sudah terpasang pada endpoint aktif (`/api/v1/users*`), dengan **0 default grant** (OPEN-01).
   - Tambahkan kolom **`Status Penegakan Endpoint`** pada tabel §3.2 agar status setiap permission terbaca seketika.

3. **Revisi §5 (Kebutuhan Fungsional) — Pemisahan Tegas Status Frontend vs Backend:**
   - Hapus seluruh label gabungan `[Frontend Prototype / Planned]` dan `[Frontend Prototype] / [Planned]` pada subjudul `5.3`, `5.5`, `5.6`, `5.7`, `5.8` serta pada seluruh item `FR-*`.
   - Terapkan format pemisahan seragam pada setiap subbagian dan setiap FR, contoh:
     - **§5.1 Autentikasi & Sesi:** `FR-AUTH-01` s.d. `FR-AUTH-05` → `Backend: [Implemented]` · `Frontend: [Implemented]`; `FR-AUTH-06` → `Backend: [Planned]` · `Frontend: [Planned]` *(halaman `/register` saat ini berupa gate penolakan client-side)*.
     - **§5.2 RBAC & Manajemen Pengguna:** `FR-RBAC-01`, `FR-RBAC-02` → `Backend: [Implemented]` · `Frontend: [Implemented]` *(client & BFF guard berbasis permission; penegakan BOLA kasus di endpoint backend masih `[Planned]`)*. `FR-USER-01` → `Backend: [Implemented]` · `Frontend: [Planned]`. `FR-USER-02` → `Backend: [Planned]` *(kebijakan grant OPEN-01)* · `Frontend: [Planned]`.
     - **§5.3 Pengajuan Aspirasi, Lampiran & Pelacakan:**
       - `FR-ASP-01`, `FR-ASP-02` → `Backend: [Planned]` · `Frontend: [Frontend Prototype]` *(route in-memory Next.js tanpa upload biner/MySQL)*.
       - `FR-ASP-03` → `Backend: [Planned]` · `Frontend: [Frontend Prototype]` *(halaman UI statis TypeScript, belum ada API)*.
       - `FR-ASP-04`, `FR-ASP-05` → `Backend: [Planned]` · `Frontend: [Planned]`.
     - **§5.4 Klasifikasi Linear SVM + TF-IDF & HITL:**
       - `FR-ML-01`, `FR-ML-02`, `FR-ML-03` → `Backend: [Planned]` · `Frontend: N/A (Layanan Backend)`.
       - `FR-ML-04` → `Backend: [Planned]` · `Frontend: [Frontend Prototype]` *(aksi `validate_classification` in-memory di UI)*.
     - **§5.5 Verifikasi Intake, Kasus, Workflow & SLA:**
       - `FR-WF-01`, `FR-WF-02`, `FR-WF-03` → `Backend: [Planned]` · `Frontend: [Frontend Prototype]`.
       - `FR-WF-04` *(unduhan biner lampiran privat)* → **`Backend: [Planned]` · `Frontend: [Planned]`** *(koreksi akurasi: frontend prototype saat ini tidak memiliki endpoint unduhan biner)*.
     - **§5.6 Manajemen Tim, Penugasan PIC & Kinerja:** `FR-TEAM-01`, `FR-TEAM-02` → `Backend: [Planned]` · `Frontend: [Frontend Prototype]`.
     - **§5.7 Advokasi, Audiensi, Bank Isu & Agenda:** `FR-ADV-01`, `FR-ADV-02` → `Backend: [Planned]` · `Frontend: [Frontend Prototype]`; `FR-ADV-03` (`agenda_parlemen`) → `Backend: [Planned]` · `Frontend: [Frontend Prototype]` *(widget UI statis TypeScript)*.
     - **§5.8 Dashboard Analitik & Ekspor Laporan:** `FR-DASH-01`, `FR-REP-01` → `Backend: [Planned]` · `Frontend: [Frontend Prototype]`.

4. **Revisi §6 (Aturan Bisnis), §7 (NFR), dan §8.2 (Acceptance Criteria):**
   - Pastikan **§6.1** (Workflow), **§6.5** (Klasifikasi ML & HITL), dan **§6.8** (Definisi Matematis KPI & SLA) secara eksplisit bertanda **`Backend: [Planned]`** (dan khusus §6.8 dipisahkan `Backend: [Planned] · Frontend: [Frontend Prototype]`).
   - Pada §7 (NFR), pisahkan status komponen yang sudah berjalan vs yang masih rencana/prototipe (serta perbaiki typo `gracefull` → `graceful` dan cantumkan `SQLAlchemy 2.x` konsisten).
   - Pada §8.2 (Tahap 1), pertahankan catatan jujur bahwa `56` test terverifikasi lewat `pytest --collect-only` tanpa eksekusi runtime selama fase dokumentasi (catatan lulus `56/56` merujuk laporan historis `docs/reports/`, eksekusi runtime baru berstatus `Needs Verification`).
   - Pertahankan 100% seluruh kebutuhan produk & keputusan bisnis yang telah disepakati (OPEN-01..OPEN-05, 6 kategori awal bukan label training final, tiket `ASP-UMS-YYYY-NNNN`, Opsi A, survei kepuasan in-scope, registrasi mandiri fase lanjutan, larangan confidence score, pembatasan `anggota`).

---

### Component 2 — Task 2: Revisi `docs/architecture.md`

#### [MODIFY] [architecture.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/architecture.md)

1. **Penyeragaman Istilah Versi `SQLAlchemy 2.x` + Versi Aktual Environment:**
   - Ubah baris 9 (`Asynchronous SQLAlchemy 2.0`) → `Asynchronous SQLAlchemy 2.x (terpasang: SQLAlchemy 2.1.6)`.
   - Ubah baris 168 (`Query SQLAlchemy 2.0`) → `Query SQLAlchemy 2.x (terpasang: SQLAlchemy 2.1.6)`.
   - Pastikan §2.1 tetap menampilkan versi aktual `.venv`: `SQLAlchemy 2.1.6` (keluarga `SQLAlchemy 2.x`).

2. **Revisi §4 — Struktur Repository Backend (Murni Kondisi Aktual):**
   - Hapus label `[Target]` / spekulasi target dari pohon direktori §4 agar 100% menggambarkan isi aktual repository saat ini:
     - `ml/` → `# Direktori kosong (0 file)`
     - `uploads/` → `# Direktori kosong (0 file; dipastikan ada saat startup lifespan)`
     - `utils/` → `# Direktori kosong (0 file)`
     - Rinci file aktual `docs/` (termasuk `PRD.md`, `architecture.md`, `api-contract.md`, `development-walkthrough.md`, `README.md`, `reports/`) dan file aktual per folder di `app/modules/` (menyebutkan secara jujur file `.py` yang masih 0 byte).

3. **Revisi §5.2 — Dependensi `auth`, `users`, dan `rbac` (Circular Import Python vs Circular Dependency Arsitektural):**
   - Pisahkan pembahasan menjadi 3 sub-poin tegas:
     1. **Circular Import Python (Import-Time — Teratasi):** Jelaskan bahwa 18 file internal di `auth`, `users`, `rbac` membentuk **DAG murni (0 siklus impor antar-file)**, sedangkan potensi *circular import* pada batas paket (`__init__.py`) telah dihilangkan lewat **PEP 562 lazy exports (`__getattr__`)** pada `auth/__init__.py`, `rbac/__init__.py`, `users/__init__.py` serta `if TYPE_CHECKING:` pada `models.py`.
     2. **Circular Dependency Arsitektural (Module-Level — Kondisi Aktual):** Jelaskan secara transparan bahwa pada level batas modul, **ketergantungan dua arah tetap terjadi saat ini** di antara ketiga modul:
        - **`auth` ↔ `users`:** `auth/service.py` & `auth/dependencies.py` → `users/repository.py` & `users/models.py`; sebaliknya `users/service.py` → `auth/repository.py` (`SessionRepository.revoke_all_for_user`) dan `users/router.py` → `auth/cookies.py` (`require_csrf`).
        - **`auth` ↔ `rbac`:** `auth/service.py` → `rbac/repository.py` (`RbacRepository.get_active_role_permissions`); sebaliknya `rbac/dependencies.py` → `auth/dependencies.py` (`CurrentUser`).
        - **`users` ↔ `rbac`:** `users/router.py`, `users/service.py`, `users/repository.py` → `rbac/{dependencies,service,constants,repository,models}.py`; sebaliknya `rbac/{dependencies,service,policies}.py` → `users/models.py` (`Pengguna`, `PeranPengguna`).
     3. **Tabel & Diagram Arah Dependensi Aktual Berbasis File/Lapisan:**
        Ganti diagram kasar §5.2 dengan diagram Mermaid berbasis file aktual yang memperlihatkan **DAG searah tingkat file** sekaligus batas modul (`subgraph`) tempat ketergantungan dua arah arsitektural terjadi:

```mermaid
flowchart LR
    subgraph Entry["Entry Point & Seeder"]
        Main["app/main.py"]
        Seed["app/models/seed.py"]
    end

    subgraph ModUsers["Module: users"]
        URouter["users/router.py"]
        UService["users/service.py"]
        URepo["users/repository.py"]
        UModels["users/models.py (Pengguna, PeranPengguna)"]
    end

    subgraph ModRbac["Module: rbac"]
        RDeps["rbac/dependencies.py"]
        RService["rbac/service.py"]
        RPolicies["rbac/policies.py"]
        RRepo["rbac/repository.py"]
        RModels["rbac/models.py (Role, Permission)"]
    end

    subgraph ModAuth["Module: auth"]
        ARouter["auth/router.py"]
        ADeps["auth/dependencies.py (CurrentUser)"]
        AService["auth/service.py"]
        ACookies["auth/cookies.py (require_csrf)"]
        ARepo["auth/repository.py (SessionRepository)"]
        AModels["auth/models.py (SesiPengguna)"]
    end

    Main --> ARouter
    Main --> URouter

    URouter --> UService
    URouter --> ACookies
    URouter --> RDeps

    UService --> URepo
    UService --> ARepo
    UService --> RRepo
    UService --> RService

    URepo --> UModels
    URepo --> RModels

    RDeps --> ADeps
    RDeps --> RService
    RDeps --> UModels
    RService --> RRepo
    RService --> UModels
    RPolicies --> UModels
    RRepo --> RModels

    ARouter --> ADeps
    ARouter --> AService
    ARouter --> ACookies
    ADeps --> AService
    ADeps --> UModels
    AService --> ARepo
    AService --> URepo
    AService --> UModels
    AService --> RRepo
    ARepo --> AModels

    Seed --> UModels
    Seed --> RModels
    Seed --> RPolicies
```

   - Cantumkan juga catatan ringkas dependensi enum antar-model bisnis (`classification/models.py`, `workflow/models.py`, `advocacy/models.py` → `aspirations/models.py` untuk `UrgensiAspirasi` & `StatusAspirasi`, serta `seed.py` → `aspirations/models.py` untuk `Kategori`), dan tambahkan catatan pada §14.3 (Technical Debt) terkait coupling dua arah tingkat modul `auth`/`users`/`rbac`.

4. **Pelabelan `[Target]` pada Diagram Arsitektur Modul Bisnis & Penyelarasan Cross-Doc:**
   - **§3 (Topologi Integrasi):** Pastikan setiap node & edge modul bisnis belum aktif berlabel `[Target]`.
   - **§8.2 & §9 (Exception Handling & Health Check):** Tambahkan catatan penyelarasan bahwa endpoint Health (`GET /health`, `GET /api/v1/health`) merupakan pengecualian dari envelope global `error_response()` saat DB gagal/timeout (`503` payload `{status: "unhealthy", checks: ...}` dari `app/core/health.py`), sedangkan kegagalan Redis rate limiter pada `/api/v1/health` tetap memakai `error_response()` `503 SERVICE_UNAVAILABLE`.
   - **§10.2 B (ERD Domain Bisnis):** Pertegas judul diagram dengan label `[Target — Skema DB Terpasang, Belum Digunakan di API]`.
   - **§11.1 (Cookie & Access JWT):** Selaraskan penjelasan `Authorization: Bearer` (ditolak `401 UNAUTHENTICATED` saat dikirim sendiri; diabaikan saat dikirim bersama cookie valid; kombinasi belum memiliki test otomatis -> `Needs Verification`).
   - **§11.4 (RBAC Flow Diagram):** Beri label eksplisit pada cabang `ensure_case_access` (`[Helper Implemented — Endpoint Kasus Target]`) agar tidak disalahartikan sudah terpasang di endpoint kasus aktif.
   - **§13 (Target Architecture Modul Bisnis):** Ubah header menjadi `## 13. Target Architecture Modul Bisnis [Target]` dan sematkan label `[Target]` secara eksplisit pada seluruh node modul bisnis (`aspirations`, `ml/`, `classification`, `workflow`, `advocacy`, `dashboard & Reports`) pada diagram Mermaid §13.
   - **§14.1:** Rapikan link relatif `[docs/reports/](../docs/reports/)` menjadi `[docs/reports/](./reports/)` dan perjelas status pengujian terkini.

---

### Component 3 — Task 3: Revisi `docs/api-contract.md`

#### [MODIFY] [api-contract.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/api-contract.md)

1. **Revisi §1.2 — Pemisahan Metode Endpoint Aktif vs CORS Preflight `OPTIONS`:**
   - Pisahkan baris metode HTTP menjadi dua poin tegas:
     - **HTTP Methods Endpoint Aktif (OpenAPI `3.1.0`):** `GET`, `POST`, `PUT`, `PATCH` (digunakan oleh `12` operasi aktif pada `10` path unik; belum ada endpoint aktif dengan metode `DELETE`).
     - **CORS Preflight (`OPTIONS`):** Ditangani pada lapisan middleware oleh `CORSMiddleware` (`app/main.py:145-158`, dikecualikan dari `RateLimitMiddleware`), **bukan** metode handler endpoint bisnis. Daftar `allow_methods` pada `CORSMiddleware` sendiri mencakup `GET, POST, PUT, PATCH, DELETE, OPTIONS`.

2. **Revisi §1.3 — Verifikasi Perilaku `Authorization: Bearer` (Standalone vs Bersama Cookie):**
   - Ganti kalimat tunggal lama dengan tabel/penjelasan dua skenario yang terverifikasi:
     - **Skenario 1 — `Authorization: Bearer <token>` dikirim sendiri (tanpa cookie `dpm_ums_session`):** `get_current_user()` (`app/modules/auth/dependencies.py:17`) tidak membaca header `Authorization`, sehingga token bernilai `None` dan ditolak dengan **`401 UNAUTHENTICATED`**. *(Terverifikasi di source code & tercakup pada `test_auth_session.py`, `test_rbac_authorization.py`, `test_auth06_integration.py`.)*
     - **Skenario 2 — `Authorization: Bearer <token>` dikirim bersamaan dengan cookie `dpm_ums_session` yang valid:** Header `Authorization` **diabaikan sepenuhnya** (tidak digunakan untuk autentikasi, tidak menimpa identitas cookie, dan tidak menyebabkan penolakan `401`); autentikasi diproses murni dari cookie `dpm_ums_session`. *(Terverifikasi secara statis melalui audit seluruh `app/`; nilai `Bearer ...` tetap disensor bila muncul di log oleh `SensitiveDataFilter`. Verifikasi uji runtime otomatis pada `test/` untuk kombinasi ini belum tersedia → **`Needs Verification`**.)*

3. **Revisi §2.2 & §3.1 — Penyelarasan Error Response Global dengan Health HTTP `503`:**
   - Di **§2.2**, perjelas bahwa `error_response()` (`{ "error", "code", "details" }`) berlaku untuk seluruh exception handler global dan `RateLimitMiddleware`, **dengan satu pengecualian khusus yang terverifikasi**: endpoint Health (`GET /health` dan `GET /api/v1/health` di `app/core/health.py:55-68`) mengembalikan HTTP `503` menggunakan **skema readiness khusus** `{ "status": "unhealthy", "service", "environment", "timestamp", "checks": { "database": { "status": "down", "error": "..." } } }` ketika ping MySQL gagal/timeout.
   - Di **§3.1**, tambahkan tabel perbandingan eksplisit dan contoh kedua payload `503` untuk `/api/v1/health`:
     1. **`503` DB Down/Timeout (`/health` & `/api/v1/health`):** Format readiness khusus `app/core/health.py` (`status: "unhealthy"`).
     2. **`503` Redis Rate Limiter Down/Timeout (`/api/v1/health` saja):** Format global `error_response()` (`code: "SERVICE_UNAVAILABLE"`, `error: "Layanan pembatasan permintaan sementara tidak tersedia."`, `details: null`), karena `/api/v1/health` tidak masuk `exempt_paths` `RateLimitMiddleware`.

4. **Revisi §2.3 — Pemisahan Error Codes Aktif vs Error/Helper yang Baru Disiapkan (`[Planned]`):**
   - Pecah §2.3 menjadi dua subbagian tegas berdasarkan audit AST `app/`:
     - **§2.3.1 Katalog Error Codes yang Dihasilkan Endpoint Aktif, Middleware & Global Handlers (`[Implemented]`):** Hanya memuat kode yang benar-benar dapat dikembalikan oleh 12 endpoint aktif & middleware runtime (`INVALID_ROLE_FILTER`, `INVALID_STATUS_FILTER`, `BAD_REQUEST`, `UNAUTHENTICATED`, `INVALID_CREDENTIALS`, `TOKEN_EXPIRED`, `INVALID_TOKEN`, `SESSION_REVOKED`, `REFRESH_TOKEN_INVALID`, `REFRESH_TOKEN_REVOKED`, `REFRESH_TOKEN_EXPIRED`, `ACCOUNT_INACTIVE`, `CSRF_VALIDATION_FAILED`, `FORBIDDEN_PERMISSION`, `FORBIDDEN_ROLE_ESCALATION`, `ROUTE_NOT_FOUND`, `USER_NOT_FOUND`, `ROLE_NOT_FOUND`, `METHOD_NOT_ALLOWED`, `DATABASE_CONFLICT`, `EMAIL_ALREADY_EXISTS`, `NIM_ALREADY_EXISTS`, `CANNOT_DEACTIVATE_SELF`, `CANNOT_DEMOTE_SELF`, `LAST_ADMIN_PROTECTED`, `VALIDATION_ERROR`, `INVALID_STAFF_PROFILE`, `RATE_LIMIT_EXCEEDED`, `DATABASE_ERROR`, `INTERNAL_SERVER_ERROR`, `SERVICE_UNAVAILABLE` *[khusus Redis rate limiter fail-closed]*), ditambah catatan silang ke format khusus Health `503` DB down.
     - **§2.3.2 Exception Classes, Error Codes & Response Helpers yang Baru Disiapkan di Fondasi/RBAC (Belum Dipicu oleh 12 Endpoint Aktif — `[Planned]`):**
       - `FORBIDDEN_ROLE` (`RbacService.ensure_roles()` / `require_roles()` — diuji via route test dinamis, belum dipasang pada 12 endpoint aktif).
       - `FORBIDDEN_CASE_OWNER` (`RbacService.ensure_case_access()` — helper siap & teruji unit/integrasi, menunggu endpoint kasus `[Planned]`).
       - `FileUploadException` (`FILE_UPLOAD_ERROR`, HTTP `400`/`413`/`415`).
       - `MLModelInferenceException` (`ML_INFERENCE_ERROR`, HTTP `500`).
       - `DatabaseOperationException` (belum pernah di-raise eksplisit; `DATABASE_ERROR` aktif berasal dari `sqlalchemy_exception_handler`).
       - Kode fallback `_HTTP_STATUS_CODE_MAP` / default base exception yang belum dipicu oleh 12 endpoint aktif: `NOT_FOUND`, `CONFLICT`, `PAYLOAD_TOO_LARGE` (`413`), `UNSUPPORTED_MEDIA_TYPE` (`415`), `HTTP_ERROR`.
       - Response wrapper helpers di `app/core/response.py`: `ApiResponse`, `PaginatedResponse`, `success_response()`, `paginated_response()`.

5. **Revisi Detail Endpoint Bagian A (§3.1–§3.3) — Kesesuaian Penuh dengan OpenAPI `3.1.0` & Source Code:**
   - Pertahankan seluruh payload aktual tanpa mengubah kontrak implementasi.
   - Lengkapi daftar status code `500` (`DATABASE_ERROR`) pada `POST /api/v1/auth/refresh` dan `POST /api/v1/auth/logout`.
   - Perjelas perilaku CSRF pada `POST /api/v1/auth/refresh` bila tidak ada cookie auth sama sekali (`validate_csrf_for_state_change` lewat jika tidak ada `Origin`/`Referer` asing dan tidak ada cookie auth, lalu `AuthService.refresh_access_session(db, None)` mengembalikan `401 REFRESH_TOKEN_INVALID` + `clear_auth_cookies`).
   - Lengkapi array `permissions` contoh response `POST /api/v1/auth/refresh` agar konsisten 11 permission `koordinator` dengan contoh `POST /api/v1/auth/login`.
   - Tambahkan konvensi label `Needs Verification` pada kotak catatan awal `docs/api-contract.md` agar seragam dengan `docs/PRD.md` dan `docs/architecture.md`.

---

### Component 4 — Task 4: Cross-Document Consistency Audit

Memastikan keselarasan 100% di antara `docs/PRD.md`, `docs/architecture.md`, dan `docs/api-contract.md` pada seluruh 9 dimensi wajib:

| Dimensi | Nilai Kanonik Terverifikasi (Acuan Tunggal) |
| :--- | :--- |
| **Modul & Folder** | `8` modul di `app/modules/` (`auth`, `users`, `rbac` aktif; `aspirations`, `classification`, `workflow`, `advocacy` model ORM saja; `dashboard` kosong 0 byte); `3` direktori kosong di root (`ml/`, `uploads/`, `utils/`). |
| **Endpoint Aktif** | `10` path unik, `12` operasi aktif OpenAPI `3.1.0` (`2` health, `4` auth, `6` users); metode endpoint aktif `GET`, `POST`, `PUT`, `PATCH` (terpisah dari CORS preflight `OPTIONS`). |
| **Tabel & Migrasi** | `20` tabel ORM (`7` aktif API & seeder, `1` seeder saja `kategori`, `12` belum dipakai kode aplikasi); `5` migrasi Alembic linear (`25c9063f2f1b` → `47c83f604605` head). |
| **SQLAlchemy** | Istilah seragam **`SQLAlchemy 2.x`** dengan versi environment terpasang **`SQLAlchemy 2.1.6`**. |
| **Role & Permission** | `3` role (`koordinator`, `anggota`, `mahasiswa`), `12` permission, `15` mapping default (`koordinator`=11, `anggota`=3, `mahasiswa`=1, `user.manage`=0 default grant). Penegakan di 11 permission bisnis adalah kebijakan target `[Planned]`. |
| **Konvensi Status** | `[Implemented]`, `[Frontend Prototype]`, `[Planned]`, `[Target]` (diagram/rancangan), `Needs Verification`; status `Backend` dan `Frontend` dipisahkan tegas. |
| **Success & Error Response** | Success: payload domain langsung (`ApiResponse`/`PaginatedResponse` belum dipakai, OPEN-03). Error: global `{ error, code, details }` **kecuali** Health `503` DB down (`{ status: "unhealthy", ..., checks: { database: ... } }`); `/api/v1/health` Redis down memakai global `503 SERVICE_UNAVAILABLE`. |
| **Auth, Refresh, CSRF, Rate Limit** | Cookie `HttpOnly` eksklusif (`Bearer` standalone → `401`, `Bearer` + cookie valid → diabaikan / uji kombinasi `Needs Verification`), refresh rotation + `FOR UPDATE` + reuse detection, CSRF double-submit + Origin/Referer, Redis Lua ZSET 3 dimensi login + fail-closed `503`. |
| **ML, Workflow, Dashboard & FE** | Linear SVM + TF-IDF 3 rekomendasi diskret tanpa confidence score, 6 kategori seeder bukan label training final (OPEN-02), Opsi A `aspirasi`, tiket usulan `ASP-UMS-YYYY-NNNN`, `anggota` dilarang `aspiration.resolve`/`classification.validate`, 21 route Next.js (`4` BFF auth proxy `[Implemented]`, `3` legacy auth `503`, `2` public & `12` dashboard `[Frontend Prototype]`). |

---

## Verification Plan (Task 5 — Read-Only Validation)

Setelah seluruh revisi selesai diterapkan pada ketiga dokumen, jalankan validasi read-only berikut tanpa menyentuh source code, frontend, atau database:

### Automated Read-Only Checks
1. **Validasi Tautan Relatif & Anchor Markdown:** Skrip Python read-only memeriksa setiap link `[text](target)` di `docs/PRD.md`, `docs/architecture.md`, dan `docs/api-contract.md` (termasuk path file & heading anchor `#...`, memastikan 0 broken link dan 0 `file:///` link di dalam dokumen repo).
2. **Validasi Sintaks Blok Mermaid:** Skrip Python read-only memverifikasi seluruh blok ` ```mermaid ` pada ketiga dokumen:
   - Hanya memakai tipe diagram yang didukung (`flowchart TD/LR`, `sequenceDiagram`, `stateDiagram-v2`, `erDiagram`).
   - Tidak mengandung HTML tag, kurung/kutip seimbang, blok `subgraph`/`end`, `alt`/`end`, dan entitas `erDiagram` seimbang.
   - Setiap diagram arsitektur modul bisnis belum aktif memiliki label `[Target]`.
3. **Pemeriksaan Konsistensi Lintas-Dokumen & Kepatuhan Task 1–4:**
   - Memastikan 0 kemunculan label gabungan `[Frontend Prototype / Planned]` atau `[Frontend Prototype] / [Planned]` di `docs/PRD.md`.
   - Memastikan 0 kemunculan `SQLAlchemy 2.0` di ketiga dokumen (`SQLAlchemy 2.x` + `2.1.6`).
   - Memastikan seluruh 12 operasi dari live `app.openapi()` cocok dengan Bagian A `docs/api-contract.md`.
   - Memastikan 0 kebocoran nilai rahasia `.env`.
4. **Verifikasi Zero Source Code / Frontend / DB Mutation:**
   - Menjalankan `git status --short` dan `git diff --name-only` pada repository backend serta `git status --short` pada repository frontend (dibandingkan terhadap snapshot sebelum Phase 1.1) untuk membuktikan **hanya** `docs/PRD.md`, `docs/architecture.md`, dan `docs/api-contract.md` yang berubah.

### Manual Verification & Deliverables
- Menyusun laporan akhir Phase 1.1 sesuai format yang diminta:
  1. Ringkasan pekerjaan.
  2. File yang diperbarui.
  3. Temuan review yang sudah diperbaiki.
  4. Temuan yang masih terbuka (termasuk item `Needs Verification` dan keputusan terbuka OPEN-01 s.d. OPEN-05).
  5. Hasil validasi dokumentasi.
  6. Konfirmasi bahwa source code tidak berubah.
- Memperbarui walkthrough artifact bila diperlukan.
- **STOP setelah Phase 1.1 selesai** — tidak melanjutkan ke Phase 2 sebelum mendapat persetujuan eksplisit dari pengguna.
