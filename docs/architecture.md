# Backend System & Technical Architecture
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

| Properti Dokumen | Nilai |
| :--- | :--- |
| **Versi Dokumen** | `1.2` |
| **Tanggal** | `2026-12-01` |
| **Status Dokumen** | Resmi — Baseline Phase 2.2.0 (Implementasi Aktual `Foundation`–`Phase 2.1` + Rancangan Target Phase 2.2.0) |
| **Pola Arsitektur** | FastAPI Modular Monolith (Asynchronous SQLAlchemy 2.x — terpasang `2.1.6` + MySQL + Redis) |
| **Dokumen Terkait** | [Business Rules](./business-rules.md) · [PRD](./PRD.md) · [Kontrak API Resmi](./api-contract.md) · [Blueprint Historis Awal](../requirement_api.md) · [Walkthrough Pengembangan](./development-walkthrough.md) |

---

## 1. Gambaran Arsitektur Sistem

Backend Sistem Manajemen Aspirasi Mahasiswa DPM UMS dibangun menggunakan pendekatan **Modular Monolith** di atas **FastAPI**. Pola ini dipilih untuk menggabungkan pemisahan batas domain yang tegas (*auth*, *users*, *rbac*, *aspirations*, *classification*, *workflow*, *advocacy*, *dashboard*) dalam satu proses deployment tunggal yang ringan dan siap mengintegrasikan inferensi **Linear SVM + TF-IDF** secara *in-process*.

Pada kondisi aktual saat ini (commit `1568567` — `Foundation` hingga `Phase 2.1`):
- **Lapisan yang Sudah Berjalan (`[Implemented]`):** Fondasi runtime aplikasi (`app/main.py`, `app/core/*`), koneksi MySQL async UTC (`app/models/*` + registrasi eksplisit `app/models/registry.py`), 5 migrasi Alembic untuk 20 tabel ORM, infrastruktur pengujian terisolasi (`pytest.ini`, `test/conftest.py`, `test/db_guard.py`, `66/66` test lulus), seeder awal idempoten, 3 modul fondasi aktif (**`auth`**, **`rbac`**, **`users`**), serta endpoint baca kategori publik (`GET /api/v1/meta/categories`) pada modul **`aspirations`**.
- **Lapisan yang Belum Aktif di Backend (`[Planned]` / `[Target — Tahap 3/4]`):** Evolusi data model master (`super_admin`, `fakultas`, `program_studi`, `lokasi_kejadian`, `unit_tujuan` `PROPOSED`, penyesuaian `aspirasi`), pengajuan & pelacakan 2 faktor pada **`aspirations`**, layanan ML di **`classification`** & **`ml/`**, penyimpanan lampiran privat di **`uploads/`**, serta modul **`workflow`**, **`advocacy`**, dan **`dashboard`**.

---

## 2. Technology Stack dan Runtime Environment

### 2.1 Versi Paket Terverifikasi (`.venv` & `requirements.txt`)

| Lapisan | Teknologi / Paket | Versi Terpasang (`.venv`) | Peran di Sistem | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Runtime & Framework** | Python / FastAPI / Uvicorn | `Python 3.12.10` / `fastapi 0.161.1` / `uvicorn 0.54.0` | ASGI runtime, routing, dependency injection, OpenAPI `3.1.0` | `[Implemented]` |
| **Validasi & Config** | Pydantic / `pydantic-settings` | `pydantic 2.14.1` / `pydantic-settings 2.16.1` | Skema validasi strict & pembacaan `.env` | `[Implemented]` |
| **Database & Migrasi** | MySQL InnoDB / SQLAlchemy 2.x / `asyncmy` / `PyMySQL` / Alembic | `SQLAlchemy 2.1.6` / `asyncmy 0.2.17` / `PyMySQL 1.2.3` / `alembic 1.20.1` | ORM async (`asyncmy`), driver sync (`PyMySQL`), migrasi skema | `[Implemented]` |
| **Keamanan & Auth** | `PyJWT` / `pwdlib[argon2]` (`argon2-cffi`) | `PyJWT 2.15.1` / `pwdlib 0.3.1` / `argon2-cffi 25.1.0` | JWT `HS256` & hashing kata sandi Argon2id | `[Implemented]` |
| **Rate Limiting & Cache** | Redis (`redis.asyncio`) | `redis 8.2.0` | Sliding-window Lua ZSET terdistribusi (atau In-Memory saat `REDIS_URL` kosong) | `[Implemented]` |
| **Machine Learning / NLP** | `scikit-learn` / `joblib` / `PySastrawi` / `numpy` / `pandas` / `nltk` | `scikit-learn 1.9.1` / `joblib 1.6.0` | Dependensi terpasang untuk pipeline TF-IDF + Linear SVM | `[Planned]` *(belum dipakai di `app/`)* |
| **Testing & HTTP Client** | `pytest` / `httpx` | `pytest 9.1.1` / `httpx 0.28.1` | Framework pengujian & async ASGI transport test | `[Implemented]` *(tanpa `pytest-cov`)* |
| **Frontend Partner** | Next.js / React / TypeScript / Tailwind CSS | `next 16.3.6` / `react 19.2.8` / `typescript 5` | Portal publik, dashboard UI, BFF auth proxy, dan route prototipe in-memory | `[Implemented]` *(Auth)* / `[Frontend Prototype]` |

> [!WARNING]
> **Ketidaksinkronan `requirements-lock.txt`:** File [requirements.txt](../requirements.txt) telah mencantumkan `asyncmy>=0.2.17` dan `redis>=5.0.0`, namun [requirements-lock.txt](../requirements-lock.txt) (`59` baris) belum diperbarui sehingga belum mencantumkan `asyncmy` maupun `redis`.

### 2.2 Variabel Konfigurasi Environment (`app/core/config.py` & `.env.example`)
Nilai rahasia tidak didokumentasikan. Seluruh pengaturan dimuat melalui `Settings(BaseSettings)` pada [config.py](../app/core/config.py) dari file `.env`:

| Kelompok | Nama Variabel | Default / Fungsi |
| :--- | :--- | :--- |
| **Identitas & Server** | `PROJECT_NAME`, `ORG_NAME`, `APP_ENV`, `DEBUG`, `APP_HOST`, `APP_PORT` | Identitas sistem, mode runtime (`development`/`production`), host/port ASGI, dan sakelar Swagger (`/docs`, `/redoc`, `/openapi.json` hanya aktif saat `DEBUG=True`). |
| **API Prefix & Docs** | `API_V1_STR`, `DOCS_URL`, `REDOCS_URL`, `OPENAPI_URL` | Prefix utama `/api/v1` dan path dokumentasi interaktif OpenAPI. |
| **Database MySQL** | `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `DATABASE_URL`, `TEST_DATABASE_URL`, `DATABASE_ECHO` | Parameter koneksi MySQL (`db_pengaduan_aspirasi`). `DATABASE_URL` dan opsional `TEST_DATABASE_URL` (khusus DB testing terisolasi berakhiran `_test`/`_pytest`, tidak pernah jatuh balik ke DB dev) otomatis dinormalisasi ke `mysql+asyncmy://` + `charset=utf8mb4`; `sync_database_url` memakai `mysql+pymysql://`. |
| **JWT & Security** | `SECRET_KEY` (alias `JWT_SECRET_KEY`), `ALGORITHM` (alias `JWT_ALGORITHM`), `ACCESS_TOKEN_EXPIRE_MINUTES` (alias `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`) | Kunci penandatangan HS256 dan masa berlaku access token (`60` menit). |
| **Cookie, Session & CSRF** | `ACCESS_COOKIE_NAME`, `REFRESH_COOKIE_NAME`, `CSRF_COOKIE_NAME`, `CSRF_HEADER_NAME`, `COOKIE_DOMAIN`, `ACCESS_COOKIE_PATH`, `REFRESH_COOKIE_PATH`, `CSRF_COOKIE_PATH`, `COOKIE_SAMESITE`, `COOKIE_SECURE`, `REFRESH_TOKEN_EXPIRE_DAYS`, `REMEMBER_REFRESH_TOKEN_EXPIRE_DAYS` | Pengaturan cookie `dpm_ums_session` (`Path=/`), `dpm_ums_refresh` (`Path=/api/v1/auth`), `dpm_ums_csrf` (`Path=/`), `X-CSRF-Token`, flag `SameSite=lax`, `Secure` (otomatis `True` di production/HTTPS/`SameSite=none`), dan TTL `7`/`14` hari. |
| **CORS** | `CORS_ORIGINS` | Daftar origin frontend yang diizinkan (default `http://localhost:3000,http://127.0.0.1:3000`). |
| **Rate Limiting & Proxy** | `RATE_LIMIT_ENABLED`, `RATE_LIMIT`, `RATE_LIMIT_LOGIN`, `RATE_LIMIT_LOGIN_IP`, `LOGIN_ATTEMPT_LIMIT`, `LOGIN_LOCKOUT_TIME`, `REDIS_URL`, `RATE_LIMIT_KEY_PREFIX`, `RATE_LIMIT_REDIS_TIMEOUT_SECONDS`, `RATE_LIMIT_FAIL_OPEN`, `TRUSTED_PROXY_HEADERS` | Pembatas permintaan global (`60/minute`), login 3 dimensi (`5/minute`, `30/minute`, `5/15minute`), endpoint Redis Lua ZSET (`dpm_ums:rl:`, timeout `1.5s`), kebijakan fail-closed, dan kepercayaan header proxy (`False` default). |
| **Health & Logging** | `HEALTHCHECK_DB_TIMEOUT_SECONDS`, `LOG_LEVEL` | Timeout kueri health-check MySQL (`3.0s`) dan level log (`INFO`). |
| **Seeder Awal** | `SEED_COORDINATOR_*`, `SEED_MEMBER_*`, `SEED_STUDENT_*` | Nama, email, NIM, dan kata sandi akun uji untuk CLI `app/models/seed.py` (diblokir di `production`). |
| **Placeholder Belum Aktif `[Planned]`** | `TFIDF_PATH`, `MODEL_CATEGORY_PATH`, `MODEL_PRIORITY_PATH`, `MODEL_TARGET_UNIT_PATH`, `UPLOAD_DIR`, `MAX_UPLOAD_SIZE_MB`, `ALLOWED_EXTENSIONS`, `RATE_LIMIT_PUBLIC_SUBMIT`, `RATE_LIMIT_PUBLIC_TRACK`, `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_FROM` | Didefinisikan di `Settings` untuk modul ML, upload file (`UPLOAD_DIR` dibuat di `lifespan`), rate limit publik, dan email; **belum dikonsumsi** oleh router/service bisnis saat ini. *(Catatan audit: `TFIDF_PATH` & `MODEL_*_PATH` mengarah ke `models/...`, sedangkan folder kosong di repo bernama `ml/` — diselaraskan pada Tahap 4.)* |
| **Target Environment Baru `[Target — Tahap 4]`** | `IP_HASH_SECRET`, `CAPTCHA_ENABLED`, `CAPTCHA_PROVIDER`, `CAPTCHA_SECRET_KEY`, `CAPTCHA_VERIFY_URL`, `CAPTCHA_TIMEOUT_SECONDS` | Belum ada di `config.py`; direncanakan untuk hashing `ip_pengirim_hash` (`HMAC-SHA256`, terpisah dari `SECRET_KEY` JWT) dan verifikasi CAPTCHA Cloudflare Turnstile *server-side*. |

---

## 3. Topologi Integrasi

Diagram berikut menggambarkan jalur komunikasi aktual yang sudah aktif (`[Implemented]`), komponen prototipe sementara pada Next.js (`[Frontend Prototype]`), dan komponen target yang belum aktif (`[Target]`).

```mermaid
flowchart LR
    Browser["Browser Pengguna (Publik / Mahasiswa / Pengurus)"]

    subgraph FE["Frontend Next.js 16 (sistem-pengaduan-aspirasi-mahasiswa)"]
        UI["Client App & AuthContext (httpClient.ts)"]
        BFF["BFF Auth Proxy (/api/v1/auth/*) [Implemented]"]
        Guard["Server authGuard.ts (/api/v1/auth/me) [Implemented]"]
        Proto["Route Prototipe In-Memory (/api/dashboard/*, /api/public/*) [Frontend Prototype]"]
    end

    subgraph BE["Backend FastAPI Modular Monolith (app/main.py)"]
        MW["Middleware Stack (CORS, RequestID, SecurityHeaders, RateLimit)"]
        Health["Health Router (/health, /api/v1/health) [Implemented]"]
        MetaCat["aspirations: /api/v1/meta/categories [Implemented]"]
        AuthMod["Module: auth [Implemented]"]
        UsersMod["Module: users [Implemented]"]
        RbacMod["Module: rbac [Implemented]"]
        FutureMod["Modules: aspirations (intake/track), master-data, classification, workflow, advocacy, dashboard [Target]"]
    end

    subgraph Infra["Infrastructure & Storage"]
        MySQL[("MySQL 8 InnoDB UTC (db_pengaduan_aspirasi) [Implemented]")]
        Redis[("Redis Lua ZSET Rate Limiter [Implemented]")]
        Captcha["Cloudflare Turnstile API [Target]"]
        Files[("Private Storage: uploads/ [Target]")]
        MLJobs[("ML Artifacts: TF-IDF + Linear SVM .joblib [Target]")]
    end

    Browser -- "Mode Direct (NEXT_PUBLIC_API_BASE_URL)" --> MW
    Browser -- "Mode Same-Origin" --> BFF
    Browser -- "Layar Prototipe" --> Proto
    UI --> BFF
    BFF -- "Cookie, CSRF, Origin, XFF" --> MW
    Proto --> Guard
    Guard -- "GET /api/v1/auth/me" --> MW

    MW --> Health
    MW --> MetaCat
    MW --> AuthMod
    MW --> UsersMod
    MW -. "Belum Terdaftar" .- FutureMod

    AuthMod --> RbacMod
    UsersMod --> RbacMod
    MetaCat --> MySQL
    AuthMod --> MySQL
    UsersMod --> MySQL
    RbacMod --> MySQL
    Health --> MySQL
    MW --> Redis

    FutureMod -. "[Target]" .-> MySQL
    FutureMod -. "[Target]" .-> Captcha
    FutureMod -. "[Target]" .-> Files
    FutureMod -. "[Target]" .-> MLJobs
```

---

## 4. Struktur Repository Backend (Kondisi Aktual)

Diagram pohon berikut menggambarkan **struktur direktori dan berkas aktual** yang benar-benar ada di repository saat ini (commit `1568567` + `docs/business-rules.md`):

```text
backend-sistem-pengaduan-aspirasi-mahasiswa/
├── .env                          # Environment aktif lokal (untracked; nilai rahasia tidak didokumentasikan)
├── .env.example                  # Template variabel konfigurasi (termasuk contoh TEST_DATABASE_URL)
├── .gitignore                    # Mengabaikan .env, .venv, *.joblib, uploads/, *.log
├── alembic.ini                   # Konfigurasi CLI Alembic
├── pytest.ini                    # Konfigurasi Pytest terpusat (pythonpath = . test, markers)
├── alembic/
│   ├── README.md
│   ├── env.py                    # Runner migrasi async + register_all_models() + UTC listener
│   ├── script.py.mako
│   └── versions/                 # 5 skrip migrasi (25c9063f2f1b -> 47c83f604605)
├── app/
│   ├── __init__.py               # Kosong (0 byte)
│   ├── main.py                   # Entry point, register_all_models(), & create_app()
│   ├── core/                     # Fondasi bersama: __init__, config, security, logging, rate_limiter, exceptions, response, health
│   ├── models/                   # __init__ (PEP 562), base, registry, dependencies, session, seed.py CLI
│   └── modules/                  # 8 folder modul di bawah app/modules/
│       ├── advocacy/             # models.py + docstring __init__.py (belum ada router/schemas/repository/service)
│       ├── aspirations/          # __init__ (PEP 562), models, schemas, repository, service, router (aktif: GET /api/v1/meta/categories)
│       ├── auth/                 # __init__, cookies, dependencies, models, repository, router, schemas, service
│       ├── classification/       # Modular ML + HITL subpackages: api/, ml/, services/, repositories/, models/, experiments/, artifacts/
│       ├── dashboard/            # __init__.py (PEP 562), schemas, repository, service, router (GET /api/v1/dashboard/{summary,team})
│       ├── rbac/                 # __init__, constants, dependencies, models, policies, repository, service
│       ├── reports/              # __init__ (PEP 562), dependencies, schemas, repository, analytics, exporters, service, router (/api/v1/dashboard/reports/*)
│       ├── users/                # __init__, models, repository, router, schemas, service
│       └── workflow/             # __init__, dependencies, models, transitions, repository, schemas, service, router (intake, manual entry, promote, cases, assign, history, attachment download)
├── docs/                         # business-rules.md, PRD.md, architecture.md, api-contract.md, development-walkthrough.md, README.md, plans/, reports/
├── uploads/                      # Direktori kosong (0 file; dipastikan ada saat startup lifespan)
├── utils/                        # Direktori kosong (0 file)
├── test/                         # conftest.py, db_guard.py + test suites (termasuk subpaket test/classification/ untuk ML, HITL, repository, service, dan API)
├── requirements.txt              # Dependensi runtime & dev terbaru
├── requirements-lock.txt         # Lockfile lama (59 baris; belum tersinkron dengan asyncmy & redis)
└── requirement_api.md            # Blueprint perencanaan awal sistem (arsip historis, tidak diubah)
```

---

## 5. Arsitektur Modular Monolith

### 5.1 Konvensi Lapisan Modul
Pada modul yang telah matang (`auth`, `users`, dan sebagian `rbac`), kode dipisahkan mengikuti lapisan tanggung jawab berikut:

| Lapisan | File Konvensi | Tanggung Jawab | Aturan Batasan |
| :--- | :--- | :--- | :--- |
| **Transport / HTTP** | `router.py` | Definisi route FastAPI, binding `Depends(...)`, validasi CSRF, manipulasi cookie HTTP, status code. | Bebas query SQL mentah dan bebas logika bisnis kompleks. |
| **Kontrak I/O** | `schemas.py` | Skema request & response Pydantic v2 (`ConfigDict`, validator format/kekuatan input, `AliasChoices`). | Tidak mengakses database atau session. |
| **Orkestrasi & Aturan Bisnis** | `service.py` | Logika domain, guard keamanan (anti-enumerasi, anti-eskalasi, anti-lockout), batas transaksi (`commit`), logging audit. | Tidak memanipulasi objek `Request`/`Response` HTTP secara langsung. |
| **Akses Data** | `repository.py` | Query SQLAlchemy 2.x (`2.1.6` terpasang: `select`, `update`, `selectinload`, `with_for_update`), tanpa commit atau logika HTTP. | Dipanggil oleh `service.py` (atau `dependencies.py` melalui service). |
| **Entitas Persisten** | `models.py` | Definisi kelas ORM turunan `Base`, kolom MySQL, constraint, index, relasi antar-tabel, dan Enum Python. | Diimpor ulang di `app/models/__init__.py` untuk registrasi `Base.metadata`. |
| **Injeksi & Transport Helper** | `dependencies.py`, `cookies.py` | FastAPI `Depends` (`CurrentUser`, `require_permissions`, `require_roles`) dan helper cookie/CSRF. | Menjembatani lapisan HTTP ke lapisan `service`. |

### 5.2 Dependensi Lintas-Modul: Circular Import Python vs Circular Dependency Arsitektural

Penelaahan AST terhadap seluruh 18 berkas internal pada modul `auth`, `users`, dan `rbac` menunjukkan perbedaan penting antara mekanika **impor modul Python (*import-time*)** dan **arah ketergantungan arsitektural antar-modul (*module boundary*)** yang berlaku saat ini:

1. **Circular Import Python (Import-Time — Teratasi Penuh di Phase 2.0.1 & Phase 2.1):**
   - Pada level berkas `.py` internal (di luar `__init__.py`), grafik impor membentuk **DAG (*Directed Acyclic Graph*) murni dengan `0` siklus impor**.
   - Siklus impor lama pada `app/models/__init__.py` telah diselesaikan melalui pemisahan `app/models/base.py` (pure leaf, 0 impor `app.*`), `app/models/registry.py` (`register_all_models()` eksplisit dipanggil `alembic/env.py` & `app/main.py`), dan PEP 562 `__getattr__` di `app/models/__init__.py`.
   - `auth/__init__.py`, `rbac/__init__.py`, `users/__init__.py`, dan `aspirations/__init__.py` seluruhnya menerapkan **PEP 562 lazy package exports (`__getattr__` + `_EXPORTS`)**, serta `models.py` memakai blok `if TYPE_CHECKING:` dan relasi string SQLAlchemy. Terverifikasi otomatis pada cold subprocess di `test_foundation_stabilization.py` dan `test_meta_categories.py`.

2. **Circular Dependency Arsitektural (Module-Level — Kondisi Aktual):**
   - Secara arsitektural pada batas paket modul (`auth`, `users`, `rbac`), **ketergantungan dua arah tetap ada saat ini** di ketiga pasangan modul karena masing-masing modul mengimpor langsung submodul milik modul lain:
     - **`auth` ↔ `users`:** `auth/service.py` & `auth/dependencies.py` bergantung pada `users/repository.py` (`UserRepository`) dan `users/models.py` (`Pengguna`, `PeranPengguna`, `ROLE_LABELS`); sebaliknya `users/service.py` bergantung pada `auth/repository.py` (`SessionRepository.revoke_all_for_user` untuk pencabutan sesi massal saat ubah role/deaktivasi) dan `users/router.py` bergantung pada `auth/cookies.py` (`require_csrf`).
     - **`auth` ↔ `rbac`:** `auth/service.py` bergantung pada `rbac/repository.py` (`RbacRepository.get_active_role_permissions` untuk mengisi `permissions` pada `/login`, `/refresh`, `/me`); sebaliknya `rbac/dependencies.py` bergantung pada `auth/dependencies.py` (`CurrentUser`).
     - **`users` ↔ `rbac`:** `users/router.py`, `users/service.py`, dan `users/repository.py` bergantung pada `rbac` (`require_permissions`, `AuthorizationContext`, `PermissionCode`, `RbacRepository`, `Role`, `Permission`, `RolePermission`); sebaliknya `rbac/dependencies.py`, `rbac/service.py`, dan `rbac/policies.py` bergantung pada `users/models.py` (`Pengguna`, `PeranPengguna`).

3. **Diagram Arah Dependensi Aktual Berbasis File & Lapisan:**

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

*(Catatan modul bisnis ORM saja: `classification/models.py`, `advocacy/models.py` mengimpor `UrgensiAspirasi` dan `workflow/models.py` mengimpor `StatusAspirasi` dari `aspirations/models.py`, sementara `app/models/seed.py` mengimpor `Kategori` dari `aspirations/models.py`. Selain itu, `users/repository.py` juga mengimpor `app.modules.rbac.models` dan `auth/models.py`/`users/models.py` memakai `TYPE_CHECKING` lintas-modul.)*

---

## 6. Inventarisasi 8 Modul

Tabel berikut mencatat **kondisi aktual setiap file** di bawah `app/modules/` (tidak memaksakan keseragaman struktur yang belum ada):

| Modul | Status | File Tersedia & Isinya (Aktual) | File Kosong / Tidak Ada |
| :--- | :--- | :--- | :--- |
| **`auth`** | **`[Implemented]`** | `__init__.py` (PEP 562), `models.py` (`SesiPengguna`, `RiwayatRefreshToken`), `repository.py` (`SessionRepository`, `hash_refresh_token`, `ensure_utc_datetime`), `schemas.py` (6 model Pydantic), `service.py` (`AuthService`), `cookies.py` (`set_auth_cookies`, `clear_auth_cookies`, `validate_csrf_for_state_change`, `require_csrf`), `dependencies.py` (`get_current_user`, `CurrentUser`), `router.py` (4 endpoint `/auth/*`). | — |
| **`users`** | **`[Implemented]`** | `__init__.py` (PEP 562), `models.py` (`Pengguna`, `ProfilPengurus`, `PeranPengguna`, `KetersediaanPengurus`, `ROLE_LABELS`), `repository.py` (`UserRepository`), `schemas.py` (`StaffProfileInput`/`Response`, `ManagedUserResponse`, `CreateUserRequest`, `UpdateUserProfileRequest`, `UpdateUserRoleRequest`, `UpdateUserStatusRequest`, 3 response wrapper), `service.py` (`UserManagementService`), `router.py` (6 endpoint `/users*`). | `dependencies.py` *(menggunakan `require_permissions` dari `rbac` & `require_csrf` dari `auth` langsung di `router.py`)* |
| **`rbac`** | **`[Implemented]`** | `__init__.py` (PEP 562), `constants.py` (`PermissionCode`, `normalize_permission_code`), `policies.py` (`ROLE_DEFINITIONS`, `PERMISSION_DEFINITIONS`, `DEFAULT_ROLE_PERMISSION_MATRIX`), `models.py` (`Role`, `Permission`, `RolePermission`), `repository.py` (`RbacRepository`), `service.py` (`AuthorizationContext`, `RbacService`), `dependencies.py` (`get_authorization_context`, `Authorization`, `require_permissions`, `require_any_permission`, `require_roles`). | `router.py`, `schemas.py` *(memang tidak diperlukan karena otorisasi bekerja sebagai library & guard lintas-modul)* |
| **`aspirations`** | **`[Sebagian — /meta/categories Implemented]`** | `__init__.py` (PEP 562), `models.py` (`Kategori`, `Aspirasi`, `Lampiran`, `SurveiKepuasan`, 5 Enum), `schemas.py` (`CategoryResponse`, `CategoryListResponse`), `repository.py` (`CategoryRepository`), `service.py` (`CategoryService`), `router.py` (`meta_router`: `GET /api/v1/meta/categories` + `router`). | Endpoint pengajuan publik, pelacakan 2 faktor, lampiran privat, publikasi `is_publik`, & verifikasi intake (`[Planned]`) |
| **`classification`** | **`[Implemented]`** | Terstruktur menjadi subpaket modular: `__init__.py` (PEP 562 lazy runtime exports), `api/` (`router.py` 3 endpoint HITL/reclassify, `schemas.py`), `ml/` (`constants.py`, `preprocessing.py`, `loader.py` validasi artefak & manifest, `predictor.py`, `pipeline.py` `LinearSvmPipeline` & `ModelRegistry`), `services/` (`classification_service.py`), `repositories/` (`classification_repository.py`), `models/` (`entities.py`: `PrediksiML` + `prob_*`, `RiwayatValidasiKlasifikasi`, 4 Enum), `experiments/` (`dataset.py`, `experiments.py`, `exporter.py` — offline-only, tidak diimpor saat runtime FastAPI), dan `artifacts/` (`model_result/pipeline_aspirasi_ums.joblib` + `dataset/dataset_aspirasi_ums_full.csv`). | — |
| **`workflow`** | **`[Implemented]`** | `__init__.py` (PEP 562), `dependencies.py` (guard RBAC/CSRF workflow), `models.py` (`RiwayatStatus`, `RiwayatPenugasan`), `transitions.py` (`VerificationAction`, `ALLOWED_VERIFICATION_SOURCES`, `ALLOWED_PROMOTION_SOURCES`, `ALLOWED_CASE_STATUS_TRANSITIONS`, `compute_sla_deadline`), `repository.py` (`WorkflowRepository`: query intake, cases, SLA/overdue, lampiran, & `lock_aspiration_for_update` `SELECT ... FOR UPDATE`), `schemas.py` (`DashboardManualAspirationCreateRequest`, `CaseTimelineEventItem`, DTO workflow), `service.py` (`WorkflowService`: intake, manual create + ML hook, promote anti-race `FOR UPDATE`, assign PIC, progress, timeline, & safe file download), `router.py` (`intake_router`, `cases_router`, `attachments_router`). *(Berintegrasi langsung dengan `aspirations.models`/`service`/`privacy`, `classification.services`, dan `rbac.service.ensure_case_access`.)* | — |
| **`advocacy`** | **`[Implemented]`** | `__init__.py` (PEP 562), `models.py` (`Audiensi`, `AudiensiAspirasi`, `RekomendasiIsu`, `RiwayatEkspor`, `AgendaParlemen`, 6 Enum), `dependencies.py` (`AdvocacyManageAuth`: `advocacy.manage` + `CsrfProtection`), `schemas.py` (`Audience*`, `Issue*`, `IssueMappingResponse`, `Agenda*`), `repository.py` (`AdvocacyRepository`: CRUD + pivot `audiensi_aspirasi`, cek kode unik `rekomendasi_isu`, klaster domain bebas PII), `service.py` (`AdvocacyService`: validasi 13 unit resmi, kategori aktif, `waktu_label` WIB, serta delegasi pemetaan isu ke `ReportsService`/`ReportsRepository`), `router.py` (`audiences_router`, `issues_router`, `agendas_router`). | — |
| **`dashboard`** | **`[Implemented]`** | `__init__.py` (PEP 562), `schemas.py` (`DashboardSummaryResponse`, `DashboardTeamResponse`, DTO metrik KPI, alur 5 tahap, tren, distribusi, & kinerja anggota), `repository.py` (`DashboardRepository`: agregasi SQL terparameter `COUNT`/`AVG`/`SUM(CASE WHEN ...)` aman `ONLY_FULL_GROUP_BY`, SLA breach, & utilisasi PIC aktif), `service.py` (`DashboardService`: validasi periode/rentang UTC, filter dimensi, perhitungan KPI matematis, & proyeksi bebas PII), `router.py` (`GET /api/v1/dashboard/summary` & `GET /api/v1/dashboard/team` berizin `dashboard.view`). | `models.py` *(tidak diperlukan — mengagregasi tabel `aspirasi`, `kategori`, `prediksi_ml`, `riwayat_status`, `riwayat_penugasan`, `pengguna`, `profil_pengurus`, `survei_kepuasan`, dan `agenda_parlemen`)* |
| **`reports`** | **`[Implemented]`** | `__init__.py` (PEP 562), `dependencies.py` (`report.export` + CSRF), `schemas.py` (`ResolvedReportContext`, DTO pratinjau KPI/grafik/tabel & riwayat ekspor), `repository.py` (`ReportsRepository`: agregasi SQL, trend dinamis hari/minggu/bulan, batched fetch, & audit `RiwayatEkspor`), `analytics.py` (`AnalyticsCore`: 5 jenis laporan & masking PII/`is_rahasia`), `exporters.py` (`fpdf2`, `openpyxl write_only=True`, CSV `sanitize_csv_cell`, PDF Unicode fallback, private `UPLOAD_DIR/reports`), `service.py` (`ReportsService`), `router.py` (`5` endpoint `/api/v1/dashboard/reports/*`). | `models.py` *(tidak duplikat — memakai `RiwayatEkspor` dari `app/modules/advocacy/models.py` + migrasi `1a2b3c4d5e08`)* |

#### Tanggung Jawab Subdirektori Modul `classification`
- **`api/`**: Layer transport HTTP (`router.py` untuk endpoint HITL/overview/reclassify dan `schemas.py` untuk kontrak request/response Pydantic).
- **`ml/`**: Engine inferensi runtime Linear SVM + TF-IDF (`constants.py` label kanonik, `preprocessing.py`, `loader.py` pemuatan & validasi artefak `.joblib`/manifest, `predictor.py` inferensi 3 kepala & ekstraksi probabilitas terkalibrasi, `pipeline.py` `ModelRegistry`).
- **`services/`**: Orkestrasi logika bisnis klasifikasi, fallback status inferensi `'gagal'`, dan validasi/koreksi Human-in-the-Loop (`ClassificationService`).
- **`repositories/`**: Akses database async ke tabel `prediksi_ml`, `riwayat_validasi_klasifikasi`, `kategori`, dan `aspirasi` (`ClassificationRepository`).
- **`models/`**: Entitas ORM dan enum SQLAlchemy untuk domain klasifikasi (`PrediksiML`, `RiwayatValidasiKlasifikasi`).
- **`experiments/`**: Kebutuhan eksperimen, persiapan dataset, evaluasi offline, dan ekspor artefak (`dataset.py`, `experiments.py`, `exporter.py`) — terisolasi penuh dari runtime aplikasi FastAPI.
- **`artifacts/`**: Penyimpanan artefak model final terlatih (`model_result/pipeline_aspirasi_ums.joblib`) dan dataset eksperimen (`dataset/dataset_aspirasi_ums_full.csv`).

---

## 7. Application Lifecycle dan Request Flow

### 7.1 `create_app()` dan `lifespan` (`app/main.py`)
1. **`create_app()`:** Membuat instance `FastAPI` (`version="1.0.0"`), mengaktifkan `/docs`, `/redoc`, dan `/openapi.json` hanya bila `settings.DEBUG` bernilai `True`.
2. **Startup (`lifespan`):**
   - Memanggil `setup_logging()` untuk mengikat `JsonFormatter` + `SensitiveDataFilter` ke root logger.
   - Memanggil `validate_security_config()` (fail-fast dengan `RuntimeError` di `APP_ENV=production` jika konfigurasi keamanan tidak memenuhi syarat).
   - Memanggil `default_rate_limiter.configure_from_settings()` untuk menyelaraskan store aktif (`RedisRateLimitStore` vs `InMemorySlidingWindowStore`) dengan `settings.REDIS_URL`.
   - Memastikan direktori `settings.UPLOAD_DIR` (`uploads/`) dan `uploads/reports/` tersedia.
   - Memanggil `default_model_registry.load_from_settings()` untuk memuat satu kali artifact `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib` (`TfidfVectorizer` + `MultiOutputClassifier(CalibratedClassifierCV(LinearSVC))`) saat startup aplikasi dan `default_model_registry.unload()` saat shutdown.
3. **Router Mounting:** Memanggil `register_all_models()` pada inisialisasi modul, lalu memasang `root_health_router` (`/health`) serta `_build_api_v1_router()` berprefix `/api/v1` yang memuat `v1_health_router`, `aspirations_router`, `master_router`, `dashboard_router`, `reports_router`, `workflow_router`, `classification_router`, `auth_router`, dan `users_router` (`45` path unik).
4. **Shutdown (`lifespan`):** Menutup koneksi pool Redis via `await default_rate_limiter.aclose()` dan engine SQLAlchemy via `await engine.dispose()`.

### 7.2 Alur Permintaan HTTP (*Request Lifecycle*)

```mermaid
flowchart TD
    Req["Incoming HTTP Request"] --> CORS["CORSMiddleware (Outermost: Preflight & Origin Check)"]
    CORS --> ReqLog["RequestContextLoggingMiddleware (Validasi/Generate X-Request-ID, Catat Latensi & IP)"]
    ReqLog --> SecHdr["SecurityHeadersMiddleware (X-Content-Type-Options, X-Frame-Options, Referrer-Policy)"]
    SecHdr --> RL["RateLimitMiddleware (global:client_ip; Skip OPTIONS & /health, /docs, /redoc, /openapi.json)"]

    RL -- "Redis Error & Fail-Closed" --> E503["503 SERVICE_UNAVAILABLE (error_response)"]
    RL -- "Kuota Terlampaui" --> E429["429 RATE_LIMIT_EXCEEDED + Retry-After"]
    RL -- "Lolos" --> Deps["FastAPI Route Dependencies (login_rate_limit / rate_limit / get_db / CurrentUser / require_permissions / require_csrf)"]

    Deps -- "Validasi Gagal / Auth / RBAC / CSRF" --> ExcH["Global Exception Handlers (AppException / RequestValidationError / StarletteHTTP / SQLAlchemy / Exception)"]
    Deps -- "Valid" --> Handler["Route Handler -> Service -> Repository -> MySQL"]
    Handler -- "AppException / DB Error" --> ExcH
    Handler -- "Sukses" --> Resp["JSONResponse + Set-Cookie (jika auth) + X-RateLimit-* + X-Request-ID"]
    ExcH --> RespErr["JSONResponse {error, code, details}"]
```

---

## 8. Middleware dan Exception Handling

### 8.1 Urutan Eksekusi Middleware (`app/main.py`)
Starlette/FastAPI mendaftarkan middleware dari dalam ke luar (*innermost-to-outermost*). Pada `create_app()`, urutan pendaftarannya menghasilkan alur masuk (*outermost → innermost*) sebagai berikut:
1. **`CORSMiddleware`** (terluar): Menangani preflight `OPTIONS` lebih dulu dengan `allow_origins=settings.CORS_ORIGINS`, `allow_credentials=("*" not in settings.CORS_ORIGINS)`, metode `GET, POST, PUT, PATCH, DELETE, OPTIONS`, `allow_headers=["*"]`, dan `expose_headers=["X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset", "Retry-After"]`.
2. **`RequestContextLoggingMiddleware`**: Membaca `X-Request-ID` bila cocok dengan regex `^[A-Za-z0-9._-]{1,64}$` atau membuat UUID hex baru, mengikat `request_id_ctx` dan `user_id_ctx`, mengukur `latency_ms`, memasang header response `X-Request-ID`, serta menulis log `Request completed` atau `Unhandled request failure`.
3. **`SecurityHeadersMiddleware`**: Menambahkan header defensif default pada setiap respons: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, dan `Referrer-Policy: strict-origin-when-cross-origin`.
4. **`RateLimitMiddleware`** (terdalam sebelum routing): Mengevaluasi bucket `global:{client_ip}` memakai `settings.RATE_LIMIT` (`60/minute`), menyisipkan header `X-RateLimit-Limit`, `X-RateLimit-Remaining`, dan `X-RateLimit-Reset` pada respons. Mengecualikan metode `OPTIONS` dan path `("/health", "/docs", "/redoc", "/openapi.json")`. *(Catatan: `/api/v1/health` tidak masuk `exempt_paths` sehingga tetap terkena kuota global dan bergantung pada ketersediaan store Redis saat `REDIS_URL` terisi.)*

### 8.2 Hirarki Exception & Global Exception Handlers (`app/core/exceptions.py`)
Kecuali respons kesiapan khusus pada endpoint Health ketika basis data bermasalah (lihat §9), seluruh kesalahan (`4xx`/`5xx`) dari endpoint, `RateLimitMiddleware`, dan exception tak terduga dipetakan menjadi envelope JSON seragam `{ "error": "...", "code": "...", "details": ... }` melalui `error_response()`:

- **Hirarki `AppException`:** `BadRequestException` (`400`), `UnauthorizedException` (`401`), `ForbiddenException` (`403`), `NotFoundException` (`404`), `ConflictException` (`409`), `ValidationException` (`422`), `RateLimitExceededException` (`429` + header `Retry-After`), `FileUploadException` (`400` default, fleksibel `413`/`415` — `[Planned]`), `MLModelInferenceException` (`500` — `[Planned]`), `DatabaseOperationException` (`500` — belum dipanggil eksplisit), `ServiceUnavailableException` (`503`).
- **5 Global Handler (`register_exception_handlers`):**
  1. `AppException` → memakai `exc.status_code`, `exc.code`, `exc.message`, `exc.details`, `exc.headers`.
  2. `RequestValidationError` → HTTP `422`, `code: "VALIDATION_ERROR"`, `details` berupa list `[{"field", "message", "type"}]`.
  3. `StarletteHTTPException` → memetakan status HTTP ke kode default (`ROUTE_NOT_FOUND`, `METHOD_NOT_ALLOWED`, dll.) tanpa membocorkan detail mentah Starlette untuk 404/405.
  4. `SQLAlchemyError` → `IntegrityError` dipetakan ke `409 DATABASE_CONFLICT` (`details: None`); error lain menjadi `500 DATABASE_ERROR` (`details: None`), mencatat log server tanpa membocorkan SQL atau nama constraint ke klien.
  5. `Exception` → `500 INTERNAL_SERVER_ERROR` (`details: None`), mencatat log `CRITICAL` lengkap dengan traceback hanya di server log.

---

## 9. Structured Logging dan Observability

- **Formatter JSON (`app/core/logging.py`):** `JsonFormatter` menghasilkan 1 baris JSON per log dengan field `timestamp` (UTC ISO-8601 berakhiran `Z`), `level`, `logger`, `message`, ditambah `request_id`, `user_id` (diisi saat `get_current_user` sukses), serta field terstruktur opsional (`method`, `path`, `status_code`, `latency_ms`, `client_ip`).
- **Sanitasi & Redaksi Otomatis (`SensitiveDataFilter` + `redact_text` + `redact_value`):**
  - Menyensor atribut/dict key yang mengandung term sensitif (`password`, `kata_sandi`, `secret`, `token`, `authorization`, `cookie`, `set-cookie`, `jwt`, `whatsapp`, `isi_rahasia`, `api_key`, `credential`) menjadi `[REDACTED]`.
  - Menyaring pola teks inline: header `Bearer ...`, pasangan kunci-nilai sensitif (`password`, `secret`, `token`, `api_key`, dll.), kredensial pada DSN `mysql://` (disamarkan sebelum `@host`), token JWT `eyJ...`, serta hash `$argon2...` dan `$2a$/$2b$/$2y$`.
  - Pada `RedisRateLimitStore`, target URL disanitasi via `_safe_redis_target()` agar username/password `REDIS_URL` tidak muncul pada log `RATE_LIMIT_REDIS_ERROR`.
- **Health Check (`app/core/health.py`):** `GET /health` dan `GET /api/v1/health` menjalankan query nyata `SELECT 1` dan `SELECT @@session.time_zone` ke MySQL dengan `asyncio.wait_for(..., timeout=3.0)` dan mengembalikan `JSONResponse` khusus readiness (`200 healthy` dengan `timezone: "+00:00"`, atau HTTP `503` dengan payload `{ "status": "unhealthy", "service", "environment", "timestamp", "checks": { "database": { "status": "down", "error": "..." } } }` tanpa membocorkan detail DB/DSN). Berbeda dari `/health` yang exempt, `/api/v1/health` melewati `RateLimitMiddleware` sehingga kegagalan Redis pada `/api/v1/health` memicu respons global `error_response()` `503 SERVICE_UNAVAILABLE`.

---

## 10. Database Architecture

### 10.1 Standar Engine, Waktu UTC & Mixin (`app/models/base.py`, `session.py`)
- **Engine & Collation:** Seluruh 20 tabel memakai `InnoDB`, `mysql_charset='utf8mb4'`, `mysql_collate='utf8mb4_unicode_ci'`.
- **Pool Async:** `pool_size=20`, `max_overflow=30`, `pool_pre_ping=True`, `pool_recycle=3600`.
- **Kebijakan Waktu UTC:** Event listener `register_mysql_utc_listener()` mengeksekusi `SET time_zone = '+00:00'` pada setiap koneksi DBAPI MySQL (baik di runtime `app/models/session.py` maupun di runner migrasi `alembic/env.py`). Seluruh kolom tanggal-waktu memakai `DateTime(timezone=True)`.
- **Mixin & Redaksi:** `TimestampMixin` (`created_at`, `updated_at`), `SoftDeleteMixin` (`deleted_at`), dan `Base.__repr__()` yang menyaring kolom berakhiran `password`, `kata_sandi`, atau `token_hash`.

### 10.2 Entity-Relationship Diagram (ERD)
Untuk menjaga keterbacaan, ERD dibagi menjadi dua diagram sesuai status pemakaiannya saat ini.

#### A. ERD Domain Authentication, Users & RBAC `[Implemented — Aktif Digunakan]`

```mermaid
erDiagram
    PENGGUNA ||--o| PROFIL_PENGURUS : "memiliki profil pengurus"
    PENGGUNA ||--o{ SESI_PENGGUNA : "membuka sesi"
    SESI_PENGGUNA ||--o{ RIWAYAT_REFRESH_TOKEN : "mencatat generasi token"
    ROLES ||--o{ ROLE_PERMISSIONS : "memiliki mapping"
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : "dipetakan pada"

    PENGGUNA {
        int id PK
        string nama
        string email UK
        string kata_sandi
        enum peran
        string nomor_induk UK
        bool status_aktif
        datetime deleted_at
    }
    PROFIL_PENGURUS {
        int pengguna_id PK,FK
        string komisi
        string jabatan
        string fakultas
        string prodi
        json spesialisasi_json
        enum ketersediaan
        int kapasitas_maksimal
    }
    SESI_PENGGUNA {
        int id PK
        string session_id UK
        int pengguna_id FK
        string refresh_token_hash UK
        int token_generation
        bool remember_me
        datetime expires_at
        datetime revoked_at
        string revoked_reason
    }
    RIWAYAT_REFRESH_TOKEN {
        int id PK
        int sesi_id FK
        string token_hash UK
        int generation
        datetime rotated_at
        datetime revoked_at
    }
    ROLES {
        int id PK
        string kode UK
        string nama
        bool is_active
    }
    PERMISSIONS {
        int id PK
        string kode UK
        string nama
        string modul
        bool is_active
    }
    ROLE_PERMISSIONS {
        int id PK
        int role_id FK
        int permission_id FK
    }
```

*(Catatan: Relasi ORM `Pengguna.rbac_role` mengikat `Pengguna.peran == Role.kode` sebagai relasi view-only logis tanpa foreign key SQL fisik.)*

#### B. ERD Domain Aspirasi, ML HITL, Workflow & Advokasi `[Target — Skema DB Terpasang, Belum Digunakan di API]`

```mermaid
erDiagram
    KATEGORI ||--o{ ASPIRASI : "mengkategorikan"
    PENGGUNA ||--o{ ASPIRASI : "pelapor, PJ, verifikator, promotor"
    ASPIRASI ||--o| PREDIKSI_ML : "memiliki prediksi awal"
    KATEGORI ||--o{ PREDIKSI_ML : "prediksi kategori"
    ASPIRASI ||--o{ RIWAYAT_VALIDASI_KLASIFIKASI : "diaudit klasifikasinya"
    PENGGUNA ||--o{ RIWAYAT_VALIDASI_KLASIFIKASI : "memvalidasi"
    KATEGORI ||--o{ RIWAYAT_VALIDASI_KLASIFIKASI : "kategori awal dan final"
    ASPIRASI ||--o{ LAMPIRAN : "melampirkan bukti"
    ASPIRASI ||--o{ RIWAYAT_STATUS : "mencatat linimasa"
    PENGGUNA ||--o{ RIWAYAT_STATUS : "mengubah status"
    ASPIRASI ||--o{ RIWAYAT_PENUGASAN : "mencatat penugasan PIC"
    PENGGUNA ||--o{ RIWAYAT_PENUGASAN : "PIC lama, baru, pemberi"
    ASPIRASI ||--o| SURVEI_KEPUASAN : "dinilai pelapor"
    AUDIENSI ||--o{ AUDIENSI_ASPIRASI : "tautan audiensi"
    ASPIRASI ||--o{ AUDIENSI_ASPIRASI : "dibahas pada audiensi"
    PENGGUNA ||--o{ AUDIENSI : "memimpin audiensi"
    KATEGORI ||--o{ REKOMENDASI_ISU : "mengelompokkan isu"
    PENGGUNA ||--o{ REKOMENDASI_ISU : "menyusun rekomendasi"
    PENGGUNA ||--o{ RIWAYAT_EKSPOR : "mengunduh laporan"

    KATEGORI {
        int id PK
        string nama UK
        int target_sla_hari
        bool is_active
    }
    ASPIRASI {
        int id PK
        string kode_pelacakan UK
        string nomor_kasus UK
        int kategori_id FK
        int pelapor_id FK
        int penanggung_jawab_id FK
        enum mode_identitas
        bool is_rahasia
        enum status_verifikasi
        enum status
        enum urgensi
        datetime tenggat_sla
        datetime selesai_pada
    }
    PREDIKSI_ML {
        int id PK
        int aspirasi_id UK,FK
        int prediksi_kategori_id FK
        enum prediksi_urgensi
        string prediksi_unit_tujuan
        enum status_inferensi
        enum status_validasi
    }
    RIWAYAT_VALIDASI_KLASIFIKASI {
        int id PK
        int aspirasi_id FK
        int pengguna_id FK
        int awal_kategori_id FK
        int final_kategori_id FK
        enum keputusan
    }
    LAMPIRAN {
        int id PK
        int aspirasi_id FK
        string nama_file
        string storage_key
        enum tipe_lampiran
    }
    RIWAYAT_STATUS {
        int id PK
        int aspirasi_id FK
        int pengguna_id FK
        enum status
        bool tampil_publik
    }
    RIWAYAT_PENUGASAN {
        int id PK
        int aspirasi_id FK
        int pic_sebelumnya_id FK
        int pic_baru_id FK
        int ditugaskan_oleh_id FK
    }
    SURVEI_KEPUASAN {
        int id PK
        int aspirasi_id UK,FK
        int skor_bintang
    }
    AUDIENSI {
        int id PK
        string judul
        date tanggal
        int pimpinan_id FK
        enum status
    }
    AUDIENSI_ASPIRASI {
        int audiensi_id PK,FK
        int aspirasi_id PK,FK
    }
    REKOMENDASI_ISU {
        int id PK
        string kode UK
        int kategori_id FK
        int dibuat_oleh_id FK
        enum status
    }
    RIWAYAT_EKSPOR {
        int id PK
        string nomor_dokumen
        int pengguna_id FK
        enum format
        enum mode_privasi
    }
    AGENDA_PARLEMEN {
        int id PK
        string judul
        date tanggal
        enum status
    }
```

### 10.3 Ringkasan Inventarisasi 20 Tabel & Status Pemakaian

| Status Pemakaian | Jumlah | Daftar Tabel | Keterangan |
| :--- | :---: | :--- | :--- |
| **Aktif Digunakan di API & Seeder** | **8** | `pengguna`, `profil_pengurus`, `sesi_pengguna`, `riwayat_refresh_token`, `roles`, `permissions`, `role_permissions`, `kategori` | Dikelola langsung oleh modul `auth`, `users`, `rbac`, `aspirations` (`GET /api/v1/meta/categories`), dan `seed.py`. |
| **Belum Digunakan di Kode Aplikasi** | **12** | `aspirasi`, `lampiran`, `survei_kepuasan`, `prediksi_ml`, `riwayat_validasi_klasifikasi`, `riwayat_status`, `riwayat_penugasan`, `audiensi`, `audiensi_aspirasi`, `rekomendasi_isu`, `riwayat_ekspor`, `agenda_parlemen` | Sudah memiliki model ORM dan tabel migrasi MySQL, menunggu implementasi modul Tahap 3–4. |

### 10.4 Riwayat Migrasi Alembic (5 Revisi Linear)

| Urutan | Revision | Down Revision | File Skrip | Ringkasan |
| :---: | :--- | :--- | :--- | :--- |
| 1 | `25c9063f2f1b` | `None` | [25c9063f2f1b_initial_schema.py](../alembic/versions/25c9063f2f1b_initial_schema.py) | Membuat 15 tabel inti domain aspirasi, pengguna, ML, workflow, advokasi. |
| 2 | `6f2a29f6135a` | `25c9063f2f1b` | [6f2a29f6135a_add_sesi_pengguna.py](../alembic/versions/6f2a29f6135a_add_sesi_pengguna.py) | Menambah tabel `sesi_pengguna`. |
| 3 | `59f289631b3a` | `6f2a29f6135a` | [59f289631b3a_add_rbac_tables.py](../alembic/versions/59f289631b3a_add_rbac_tables.py) | Menambah `roles`, `permissions`, `role_permissions` + seed awal 3 role, 12 permission, 15 mapping (`user.manage` tanpa grant). |
| 4 | `6532c4c898fc` | `59f289631b3a` | [6532c4c898fc_unique_pengguna_nomor_induk.py](../alembic/versions/6532c4c898fc_unique_pengguna_nomor_induk.py) | Mengubah index `nomor_induk` menjadi `UniqueConstraint('uq_pengguna_nomor_induk')`. |
| 5 | `47c83f604605` *(head)* | `6532c4c898fc` | [47c83f604605_add_refresh_token_rotation_history.py](../alembic/versions/47c83f604605_add_refresh_token_rotation_history.py) | Menambah `riwayat_refresh_token` serta kolom `token_generation`, `last_rotated_at`, `revoked_reason` pada `sesi_pengguna` + backfill. |

### 10.5 Seeder Awal Idempoten (`app/models/seed.py`)
Dijalankan manual via `python -m app.models.seed` pada lingkungan `{"development", "test", "testing"}` (menolak keras `production` dan environment lainnya). Mengisi secara idempoten tanpa menimpa record atau hash password yang sudah ada: 3 role RBAC, 12 permission, 15 mapping default, 6 kategori awal, 3 akun pengujian (dari variabel `.env` `SEED_*` minimal 8 karakter, di-hash Argon2id), serta 2 baris `ProfilPengurus` untuk koordinator dan anggota.

### 10.6 Rancangan Evolusi Data Model (`[Target — Tahap 3, Belum Dimigrasi]`)

> [!IMPORTANT]
> Seluruh tabel dan kolom berikut merupakan **rancangan target hasil finalisasi Phase 2.2.0** ([business-rules.md](./business-rules.md)) dan **belum ada pada database/migrasi Alembic saat ini** (`20` tabel aktual pada revisi `47c83f604605`). Perubahan skema baru akan disiapkan dan diverifikasi pada **Tahap 3** sebelum migrasi dijalankan.

1. **Tabel Master Baru (Dikelola Ketua Komisi I `koordinator` via `master.*.manage` — Data Awal Operasional Dibiarkan Kosong):**
   - **`fakultas`** (`DECIDED` mekanisme · `PROPOSED` skema): `id`, `nama` (`UNIQUE`), `kode?`, `is_active`, timestamps/soft-delete.
   - **`program_studi`** (`DECIDED` mekanisme · `PROPOSED` skema): `id`, `fakultas_id` (`FK -> fakultas.id NOT NULL`), `nama`, `jenjang?`, `is_active`, timestamps/soft-delete.
   - **`lokasi_kejadian`** (`DECIDED` mekanisme 3 pilihan · `PROPOSED` skema): `id`, `nama_gedung`, `lantai`, `is_active`, timestamps/soft-delete *(menggantikan kebutuhan master `kampus` yang dihapus)*.
   - **`unit_tujuan`** (`DECIDED` — Phase 8.2.1 / revisi `1a2b3c4d5e09` & remediasi `AUD-82-01`): `id`, `kode` (`UNIQUE` non-reuse), `nama` (`UNIQUE` non-reuse), `deskripsi?`, `ml_class_label?` (`UNIQUE`, *frozen* ke 13 kelas canonical ML; unit baru non-ML bernilai `NULL`), `is_active`, timestamps/soft-delete; terhubung via FK opsional `unit_tujuan_id` pada `aspirasi`, `audiensi`, `rekomendasi_isu`, `prediksi_ml` (`prediksi_unit_tujuan_id`), dan `riwayat_validasi_klasifikasi` (`awal_unit_tujuan_id`, `final_unit_tujuan_id`) dengan kolom string tetap berfungsi sebagai *historical snapshot*. Daftar baca operasional tersedia eksklusif via `GET /api/v1/dashboard/meta/target-units` (`require_any_permission` atas izin operasional terkait), terpisah dari 4 endpoint metadata publik `/api/v1/meta/*`.
2. **Perubahan Kolom Target pada Tabel `aspirasi` (`PROPOSED` Skema Tahap 3):**
   - `kategori_id`: diubah menjadi **`NULLABLE`** (mahasiswa tidak memilih kategori + *graceful degradation* ML).
   - `lokasi_id` (`FK -> lokasi_kejadian.id NULL`) & `lokasi_lainnya` (`VARCHAR(200) NULL`): 3 pilihan lokasi yang saling eksklusif.
   - `tanggal_kejadian` (`DATE NULL`): opsional; bila kosong mengacu `created_at`.
   - `fakultas_id` (`FK -> fakultas.id NULL`) & `program_studi_id` (`FK -> program_studi.id NULL`): asal pelapor opsional.
   - `kode_akses_hash` (`VARCHAR(255) NULL`) & `kode_akses_expires_at` (`DATETIME NULL`): pelacakan 2 faktor tanpa login, aktif hingga `selesai_pada + 30 hari`.
   - `is_publik` (`BOOLEAN NOT NULL DEFAULT 0`, indexed) & opsional `alasan_pembatasan_publik` (`VARCHAR(255) NULL`): pengendali utama publikasi (`DECIDED`); kolom eksisting `is_rahasia` dievaluasi redundansi vs pembedaan internalnya pada Tahap 3 (`PROPOSED`).
   - `ip_pengirim_hash` (`CHAR(64) NULL`, indexed `(ip_pengirim_hash, created_at)`): `HMAC-SHA256`, retensi **30 hari** lalu di-null-kan berkala oleh *cleanup job*.
3. **Profil Identitas Mahasiswa & Peran `super_admin` (`PROPOSED` Skema Tahap 3):**
   - Penyimpanan atribut identitas mahasiswa (`fakultas_id`, `program_studi_id`, `nomor_whatsapp`) pada akun/profil mahasiswa untuk mendukung **auto-fill** pada Model 3 (*Non-Anonim Dengan Login*).
   - Penambahan role ke-4 **`super_admin`** pada `PeranPengguna`, `roles`, dan `role_permissions` (memegang hak `user.manage` dengan pemisahan tugas dari operasional Komisi I; tidak otomatis menjadi pengelola master data formulir aspirasi dan rincian tugas tambahannya tetap `OPEN`), sementara 5 permission granular master data formulir (`master.{fakultas,prodi,lokasi,kategori,unit_tujuan}.manage`) diberikan eksklusif kepada **Ketua Komisi I (`koordinator`)** (`17` permission aktif total).

---

## 11. Authentication dan Authorization (`AUTH-01` s.d. `AUTH-07`)

### 11.1 Ringkasan Desain Keamanan
- **Password Hashing (`security.py`):** `Argon2id` melalui `pwdlib.PasswordHash((Argon2Hasher(),))` dengan salt acak unik. Saat login, akun tidak ditemukan tetap menjalankan verifikasi terhadap `_DUMMY_ARGON2_HASH` untuk menormalkan waktu respons (anti-timing-enumeration), dan verifikasi password dijalankan sebelum pemeriksaan `status_aktif`.
- **Cookie & Access JWT:** Token akses JWT (`HS256`, `sub`, `sid`, `role`, `iat`, `exp`, `jti`) disimpan di cookie `dpm_ums_session` (`HttpOnly`, `Path=/`, `SameSite=lax`). Refresh token acak (`secrets.token_urlsafe(48)`) disimpan sebagai SHA-256 hex digest di MySQL dan dikirim via cookie `dpm_ums_refresh` (`HttpOnly`, `Path=/api/v1/auth`). `get_current_user` hanya membaca cookie `dpm_ums_session`: header `Authorization: Bearer` **tidak digunakan** (jika dikirim sendiri tanpa cookie → ditolak `401 UNAUTHENTICATED`; jika dikirim bersamaan dengan cookie valid → header `Authorization` diabaikan dan autentikasi tetap memakai cookie; uji runtime kombinasi bersama cookie berstatus `Needs Verification`).
- **CSRF Double-Submit + Origin Check (`cookies.py`):** Cookie `dpm_ums_csrf` (`HttpOnly=False`, `Path=/`) dibaca oleh client JS lalu dikirim ulang via header `X-CSRF-Token`, dibandingkan secara *constant-time* (`hmac.compare_digest`), disertai validasi header `Origin` (atau `Referer`) terhadap `CORS_ORIGINS ∪ {request_origin}`.

### 11.2 Authentication & Login Rate Limit Sequence `[Implemented]`

```mermaid
sequenceDiagram
    actor User as Pengguna
    participant RL as login_rate_limit()
    participant Router as auth/router.py
    participant Service as AuthService
    participant DB as MySQL (pengguna & sesi_pengguna)

    User->>Router: POST /api/v1/auth/login {identifier, password, rememberMe}
    Router->>RL: Cek (ip, id_hash) 5/m -> (ip) 30/m -> peek (id_hash) 5/15m
    alt Batas Terlampaui / Redis Gangguan
        RL-->>User: 429 RATE_LIMIT_EXCEEDED atau 503 SERVICE_UNAVAILABLE
    else Lolos Rate Limit
        Router->>Service: authenticate_login()
        Service->>DB: Query Pengguna non-deleted by email/nomor_induk
        alt User Tidak Ada / Password Salah
            Service->>Service: verify_password(..., _DUMMY_ARGON2_HASH / user.kata_sandi)
            Service-->>Router: UnauthorizedException (401 INVALID_CREDENTIALS)
            Router->>RL: record_login_failure() catat bucket (id_hash)
            Router-->>User: 401 INVALID_CREDENTIALS
        else Akun Nonaktif
            Service-->>Router: ForbiddenException (403 ACCOUNT_INACTIVE)
            Router->>RL: record_login_failure()
            Router-->>User: 403 ACCOUNT_INACTIVE
        else Valid & Aktif
            Service->>DB: INSERT sesi_pengguna + riwayat_refresh_token (gen=1) + resolve permissions
            Service-->>Router: LoginCookieIssueResult
            Router->>RL: clear_login_rate_limits()
            Router-->>User: 200 OK {user, message} + 3 Set-Cookie (access, refresh, csrf)
        end
    end
```

### 11.3 Refresh Token Rotation & Reuse Detection Sequence `[Implemented]`

```mermaid
sequenceDiagram
    actor Client as Browser / httpClient.ts
    participant Router as POST /api/v1/auth/refresh
    participant Service as AuthService
    participant Repo as SessionRepository
    participant DB as MySQL InnoDB

    Client->>Router: POST /api/v1/auth/refresh + Cookie dpm_ums_refresh + X-CSRF-Token
    Router->>Router: rate_limit("auth_refresh") & validate_csrf_for_state_change()
    Router->>Service: refresh_access_session(raw_refresh_token)
    Service->>Repo: get_history_and_lock_session_by_token_hash(sha256)
    Repo->>DB: SELECT sesi_pengguna FOR UPDATE (induk dulu) -> SELECT riwayat_refresh_token FOR UPDATE

    alt Sesi Tidak Ditemukan / Sudah Revoked / Expired
        Service-->>Router: 401 REFRESH_TOKEN_INVALID / REVOKED / EXPIRED
        Router-->>Client: 401 + clear_auth_cookies()
    else Token Pernah Dirotasi atau Generasi Tidak Cocok (Reuse Detected)
        Service->>Repo: revoke_session_family(sesi.id, reason="REFRESH_TOKEN_REUSE")
        Repo->>DB: UPDATE sesi_pengguna & riwayat_refresh_token SET revoked_at=NOW_UTC
        Service-->>Router: 401 REFRESH_TOKEN_REVOKED (Log aman REFRESH_TOKEN_REUSE_DETECTED)
        Router-->>Client: 401 + clear_auth_cookies()
    else Token Generasi Aktif Valid
        Service->>Repo: rotate_refresh_token() (gen+1, rotated_at lama, tambah row baru; expires_at TETAP)
        Service->>DB: COMMIT
        Router-->>Client: 200 OK {user, message} + 3 Set-Cookie baru (Max-Age <= sisa expires_at)
    end
```

### 11.4 RBAC Authorization Flow `[Implemented]`

```mermaid
flowchart TD
    Req["Protected Endpoint Request"] --> DepAuth["get_current_user (CurrentUser)"]
    DepAuth --> CookieCheck{"Cookie dpm_ums_session Ada & Valid?"}
    CookieCheck -- "Tidak / Expired / Tampered" --> R401["401 UNAUTHENTICATED / TOKEN_EXPIRED / INVALID_TOKEN"]
    CookieCheck -- "Ya" --> SesiCheck{"sesi_pengguna Aktif, Tidak Revoked, Belum Expired?"}
    SesiCheck -- "Tidak" --> R401S["401 SESSION_REVOKED"]
    SesiCheck -- "Ya" --> UserCheck{"Pengguna Ada, deleted_at IS NULL, status_aktif = True?"}
    UserCheck -- "Tidak Aktif" --> R403I["403 ACCOUNT_INACTIVE"]
    UserCheck -- "Tidak Ada / Deleted" --> R401U["401 UNAUTHENTICATED"]
    UserCheck -- "Aktif" --> RbacLoad["RbacRepository.get_active_role_permissions(user.peran)"]
    RbacLoad --> RoleActive{"Role Ada & is_active = True serta Punya Permission?"}
    RoleActive -- "Tidak (Fail-Closed)" --> R403P["403 FORBIDDEN_PERMISSION / FORBIDDEN_ROLE"]
    RoleActive -- "Ya" --> Ownership{"Butuh Cek Kepemilikan Kasus? (ensure_case_access [Helper Siap / Endpoint Kasus Target])"}
    Ownership -- "Anggota bukan PIC [Target]" --> R403O["403 FORBIDDEN_CASE_OWNER"]
    Ownership -- "Lolos / Bukan Kasus" --> Allow["Eksekusi Handler"]
```

### 11.5 Rate Limiting Terdistribusi & Validasi Startup Production
- **Dual-Store (`app/core/rate_limiter.py`):** Jika `REDIS_URL` terisi, `RedisRateLimitStore` mengeksekusi skrip Lua `ZSET` atomik (`ZREMRANGEBYSCORE`, `ZCARD`, `ZADD`, `PEXPIRE`) dengan isolasi client per *event loop*. Jika Redis tidak terjangkau/timeout/error Lua, sistem **fail-closed HTTP `503 SERVICE_UNAVAILABLE`** tanpa *auto-fallback* ke memori (`RATE_LIMIT_FAIL_OPEN=True` dilarang di `production`). Jika `REDIS_URL` kosong, sistem memakai `InMemorySlidingWindowStore`.
- **Login 3 Dimensi (`login_rate_limit`):** Mengamankan `identifier` dengan keyed HMAC-SHA256 (`hash_rate_limit_identifier()`) sehingga tanpa PII di Redis key: `(ip, id_hash)` `5/minute`, `(ip)` `30/minute`, dan `(id_hash)` `5/15minute` (di-increment saat 401/403, di-clear saat login 200).
- **Production Security Validation (`validate_security_config`):** Memblokir startup `APP_ENV=production` bila `SECRET_KEY` lemah/placeholder/`< 32` karakter, `DEBUG=True`, `COOKIE_SECURE=False`, `COOKIE_DOMAIN` tidak valid, `CORS_ORIGINS` kosong/wildcard/HTTP/localhost, `RATE_LIMIT_ENABLED=False`, `RATE_LIMIT_FAIL_OPEN=True`, atau `REDIS_URL` berskema tidak valid. *(Temuan audit Tahap 1 — `PROPOSED` hardening Tahap 4: saat ini `validate_security_config()` belum menolak `REDIS_URL` kosong di production, sehingga akan diperkuat agar Redis wajib terkonfigurasi di mode production dan tidak diam-diam turun ke `InMemorySlidingWindowStore`.)*

---

## 12. Frontend Integration

### 12.1 Dual Mode: Direct Cross-Origin vs Same-Origin BFF Proxy
- **Konfigurasi (`src/config/env.ts` & `serverEnv.ts`):** `apiUrl("/api/v1/...")` memanggil `${NEXT_PUBLIC_API_BASE_URL}/api/v1/...` secara langsung apabila `NEXT_PUBLIC_API_BASE_URL` disetel (mis. `http://localhost:8000`), atau jatuh balik ke same-origin Next.js BFF route handler `/api/v1/auth/*` bila kosong. Route non-`/api/v1/*` (`/api/dashboard/*`, `/api/public/*`) tetap same-origin di Next.js sampai bermigrasi.
- **BFF Auth Proxy (`src/features/auth/server/bffAuthProxy.ts`):** Meneruskan permintaan ke `${INTERNAL_API_BASE_URL}/api/v1/auth/*` dengan meneruskan header `cookie`, `origin`, `referer`, `user-agent`, `accept`, `accept-language`, `x-csrf-token`, `x-forwarded-for`, serta menyalin seluruh `set-cookie` (multi-cookie) dan `retry-after`, `x-ratelimit-*`, `x-request-id`, `cache-control: no-store`.
- **Silent Refresh Single-Flight (`httpClient.ts`):** Saat panggilan JSON mendapat `401` (kecuali `/auth/{login,refresh,logout}`) dan cookie `dpm_ums_csrf` tersedia, `refreshAuthSession()` menggabungkan panggilan konkuren menjadi 1 `POST /api/v1/auth/refresh` lalu mengulang request asli 1 kali dengan token CSRF baru.
- **Server `authGuard.ts`:** Route `/api/dashboard/*` prototipe memvalidasi cookie browser langsung ke `${INTERNAL_API_BASE_URL}/api/v1/auth/me` dan menegakkan `validateDashboardCsrf()` pada 7 handler mutasi.
- **Catatan Deployment Reverse Proxy:** Bila menjalankan mode same-origin BFF proxy di production, pastikan `TRUSTED_PROXY_HEADERS=True` hanya di balik reverse proxy tepercaya agar `extract_client_ip()` membaca IP klien asli dari `X-Forwarded-For` (bukan menghitung seluruh user di satu bucket `127.0.0.1`). Selain itu, `set_auth_cookies()` memeriksa `request.url.scheme == "https"` (tidak membaca `X-Forwarded-Proto`), yang aman di `APP_ENV=production` karena `is_prod` selalu memaksa `Secure=True`.

---

## 13. Target Architecture Modul Bisnis `[Target]`

> [!NOTE]
> Seluruh modul bisnis di bawah (`master-data`, `aspirations` intake/tracking, `ml/`, `classification`, `workflow`, `advocacy`, `dashboard`) beserta interaksinya berstatus **`[Target]`** (baru `GET /api/v1/meta/categories` di `aspirations` yang sudah `[Implemented]`).

```mermaid
flowchart TD
    subgraph TargetModules["Target Modul Bisnis Backend [Target - Belum Diimplementasikan]"]
        Master["Master Data Formulir [Implemented 4.3] (CRUD Fakultas, Prodi, Lokasi Kejadian, Kategori oleh Ketua Komisi I via master.*.manage)"]
        Asp["aspirations [Target] (3 Model Submit, Turnstile CAPTCHA, Private Upload, 2-Factor Track, is_publik Workflow Tracking, Survey)"]
        ML["ml/ [Target] (Lifespan Loader: TF-IDF + 3 LinearSVC .joblib, Graceful Degradation + Retry)"]
        Classif["classification [Target] (HITL Approval & Correction Audit)"]
        Wf["workflow [Target] (State Machine, SLA Timer, PIC Assignment History, Case Ownership)"]
        Adv["advocacy [Target] (Audiences, Issue Bank, Aggregate Issue Mapping, Agenda)"]
        Dash["dashboard & Reports [Target] (SQL KPI Aggregation, PDF/XLSX/CSV Streaming, Privacy Modes)"]
    end

    Asp -. "[Target]" .-> Master
    Asp -. "[Target]" .-> ML
    Asp -. "[Target]" .-> Wf
    Classif -. "[Target]" .-> Asp
    Classif -. "[Target]" .-> ML
    Wf -. "[Target -> Helper Implemented]" .-> RBAC["rbac.ensure_case_access() [Implemented]"]
    Dash -. "[Target]" .-> Asp
    Dash -. "[Target]" .-> Wf
    Dash -. "[Target]" .-> Classif
    Dash -. "[Target]" .-> Adv
```

Rancangan target untuk modul yang belum aktif (selaras [business-rules.md](./business-rules.md)):
1. **Master Data Formulir (`[Implemented — Gelombang 4.3]`):** Manajemen CRUD atas `fakultas`, `program_studi`, `lokasi_kejadian`, dan `kategori` oleh **Ketua Komisi I (`koordinator`)** berbasis permission granular (`master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage`), dengan *public read-only* pada `/api/v1/meta/*` dan proteksi *soft-delete/nonaktif* bagi data yang direferensikan. Data awal operasional dibiarkan kosong untuk diisi Ketua Komisi I. Peran `super_admin` tetap terpisah (memegang `user.manage`, tidak otomatis mengelola master data formulir maupun operasional Komisi I; rincian tugas tambahannya tetap `OPEN`), dan `unit_tujuan` tetap ditunda (`OPEN` `O-02`).
2. **`aspirations` — Intake, Lampiran, Pelacakan 2 Faktor & Publikasi (`[Planned]`):** Menerima 3 model pengajuan (Anonim: Email & WA opsional; Non-Anonim Tanpa Login: wajib Nama, NIM, Email `nim@student.ums.ac.id` cocok NIM, WA; Non-Anonim Dengan Login: auto-fill profil akun) **tanpa input kategori mahasiswa**, verifikasi **Cloudflare Turnstile** (`CaptchaVerifier`), validasi 3 pilihan lokasi & `tanggal_kejadian` opsional, upload biner ≤ 5 MB (*magic bytes* + UUID privat di `UPLOAD_DIR`), penyimpanan `ip_pengirim_hash` (`HMAC-SHA256`, retensi 30 hari), pelacakan 2 faktor (`POST /api/v1/public/aspirations/track` `PROPOSED` memakai Nomor Tiket + Kode Akses hash aktif hingga `Selesai + 30 hari`), riwayat permanen akun login (`GET /api/v1/my/aspirations`), publikasi *workflow tracking* khusus `is_publik = true` (nol kode akses/PII), dan survei pasca-`Selesai`.
3. **`classification` + `artifacts/` (`[Implemented — MVP]`):** Menjalankan inferensi in-process `LinearSVC` + `TfidfVectorizer` (`pipeline_aspirasi_ums.joblib`) via `ArtifactLoader` + `manifest.json` (`ML_VERIFY_CHECKSUMS=True`) di `lifespan` tanpa memblokir startup, memprediksi 3 target (`kategori`, `urgensi`, `unit_tujuan`) beserta probabilitas terkalibrasi (`CalibratedClassifierCV`) tanpa skor `decision_function` mentah, menjalankan anonimisasi teks bebas *in-memory* sebelum inferensi, mencatat `status_inferensi='gagal'` bila gagal tanpa fallback karangan + mekanisme *retry* reklasifikasi, serta audit HITL di `riwayat_validasi_klasifikasi`.
4. **`workflow` (`[Planned]`):** Menegakkan mesin transisi status kasus 2-enum DB, mengisi otomatis `direspons_pertama_pada`, `tenggat_sla`, `selesai_pada` (dan `kode_akses_expires_at = selesai_pada + 30 hari`), mencatat penugasan PIC di `riwayat_penugasan`, dan memanggil `RbacService.ensure_case_access()` (termasuk batas akses kontak sukarela anonim bagi `koordinator` & `anggota` PIC terkait).
5. **`advocacy` (`[Implemented]`):** Mengelola log audiensi kampus + sinkronisasi idempoten M:N `audiensi_aspirasi` (`/api/v1/dashboard/audiences*`), Bank Isu `rekomendasi_isu` & Pemetaan Isu agregat bebas PII (`/api/v1/dashboard/issues*` + `/issues/mapping` memakai ulang query `ReportsRepository`), serta pengelolaan Agenda Parlemen internal (`/api/v1/dashboard/agendas*`; endpoint publik `/api/v1/agendas` tetap di backlog opsional `OPEN-05`).
6. **`dashboard` & `reports` (`[Implemented]`):** Modul `dashboard` mengagregasi KPI, tren, distribusi, dan kinerja tim langsung di SQL (`COUNT`/`AVG`/`SUM(CASE WHEN ...)`); sedangkan modul `reports` menyediakan pratinjau analytics terpadu (`AnalyticsCore` + `ResolvedReportContext`) untuk 5 jenis laporan kelembagaan dan ekspor asinkron (`asyncio.to_thread`) file privat UUID **PDF (`fpdf2` + sanitasi Unicode)**, **XLSX (`openpyxl write_only=True`)**, serta **CSV** dengan mitigasi CSV formula injection, retensi TTL 24 jam (`410`), pembatasan `audit-internal`, dan audit `riwayat_ekspor`.

---

## 14. Testing dan Deployment

### 14.1 Kondisi Test Suite Saat Ini (`test/`)
> [!NOTE]
> Pasca **Phase 2.0.1 (Foundation Stabilization)** dan **Phase 2.1 (Metadata & Categories)**, seluruh test backend telah terisolasi penuh pada database testing sementara `db_pengaduan_aspirasi_pytest` dengan guard 5 lapis (`test/db_guard.py`) dan fixture terpusat (`test/conftest.py`, `pytest.ini`). Eksekusi penuh terakhir (`.\.venv\Scripts\python.exe -m pytest -v`) terverifikasi **`66 passed, 0 failed, 0 skipped, 0 errors`** dalam `42.68s` dengan **`0` mutasi** pada `db_pengaduan_aspirasi`, `0` DB uji tertinggal, dan `0` key Redis tersisa.

| Kelompok Test | File | Jumlah | Karakteristik & Isolasi |
| :--- | :--- | :---: | :--- |
| **Foundation, Schema, Seeding & Stabilisasi** | `test_project_foundation.py` (6), `test_database_schema.py` (5), `test_initial_seeding.py` (3), `test_foundation_stabilization.py` (4) | **18** | Menggunakan fixture terpusat `isolated_test_db` / `unseeded_test_db` (`test/conftest.py`); memverifikasi nol circular import, `alembic check` 0 drift, dan guard 5 lapis anti-dev/prod DB. |
| **Auth, RBAC & User Management** | `test_auth_login.py` (6), `test_auth_session.py` (5), `test_rbac_authorization.py` (6), `test_user_management.py` (5) | **22** | Bermigrasi penuh ke `seeded_test_db` (0 koneksi ke DB dev `db_pengaduan_aspirasi`). |
| **AUTH-06 & AUTH-07 Integration/Hardening** | `test_auth06_integration.py` (11), `test_auth07_refresh_rotation.py` (4), `test_auth07_hardening.py` (5) | **20** | Menggunakan `seeded_test_db` bersama; mencakup uji race condition konkuren, route inventory (`11` path), mock Redis, dan live Redis DB `1` (plus isolasi prefix `dpm_ums:pytest_rl:`). |
| **Phase 2.1 — Metadata & Categories** | `test_meta_categories.py` | **6** | Menguji `GET /api/v1/meta/categories` (aktif/nonaktif/soft-delete/kosong, akses publik, `405`, redaksi `500 DATABASE_ERROR`, dan standalone import). |

### 14.2 Health Check & Production Environment Checklist
- **Endpoint Probe:** Gunakan `GET /health` untuk *liveness/readiness probe* load balancer karena dikecualikan dari `RateLimitMiddleware` (memeriksa konektivitas MySQL nyata + timezone `+00:00` tanpa terkena rate limit global).
- **Checklist Deployment `APP_ENV=production` (Ditegakkan oleh `validate_security_config()`):**
  1. `APP_ENV=production` dan `DEBUG=False` (menonaktifkan `/docs`, `/redoc`, `/openapi.json`).
  2. `SECRET_KEY`, `ACCESS_CODE_HASH_SECRET`, dan `IP_HASH_SECRET` masing-masing acak kriptografis minimal 32 karakter, bukan placeholder, serta berbeda satu sama lain (`[Implemented]` fail-fast pada `validate_security_config()`).
  3. `COOKIE_SECURE=True` (atau dibiarkan `None`, otomatis `True` di production) dan `COOKIE_DOMAIN` domain publik resmi yang valid (tanpa skema, port, spasi, wildcard, atau IP).
  4. `CORS_ORIGINS` berisi origin HTTPS resmi frontend saja (tanpa `*`, HTTP, atau `localhost`).
  5. `RATE_LIMIT_ENABLED=True`, `RATE_LIMIT_FAIL_OPEN=False`, dan `REDIS_URL` valid & **wajib non-kosong** (`redis://`, `rediss://`, atau `unix://`) menunjuk instance Redis aktif (`[Implemented]` pada `validate_security_config()`).
  6. Konfigurasi Cloudflare Turnstile: `CAPTCHA_ENABLED=True` wajib aktif dan `CAPTCHA_SECRET_KEY` (mendukung backward-compatible alias `TURNSTILE_SECRET_KEY`) wajib terisi secret produksi valid (`[Implemented]`).
  7. Konfigurasi database `DATABASE_URL` non-kosong dan tidak menunjuk database `_test` / `_pytest`.
  8. Jika dijalankan di balik reverse proxy / Next.js BFF yang meneruskan `X-Forwarded-For`, atur `TRUSTED_PROXY_HEADERS=True` hanya bila proxy tepercaya mengontrol header tersebut.
  9. Pastikan migrasi Alembic telah berada pada revisi terbaru (`alembic upgrade head`) dan **jangan** menjalankan `app/models/seed.py` di production.

---

## 15. Batasan Komisi I MVP & Kesiapan Ekspansi Arsitektur DPM UMS

1. **MVP Saat Ini (Komisi I + Super Admin):**
   - Seluruh modul operasional (`aspirations`, `classification`, `workflow`, `dashboard`, `advocacy`, `reports`) beroperasi untuk lingkup **Komisi I (Advokasi & Pengawasan)** (`koordinator` + `anggota`), sementara `super_admin` terisolasi pada modul `users` (`user.manage`) dan halaman akun pribadi (`/dashboard/akun`).
   - Penjaga ruang lingkup terpusat (`MVP_OPERATIONAL_COMMISSION_CODE`, `MVP_OPERATIONAL_COMMISSION_LABEL`, `is_commission_in_mvp_scope` di `app/modules/rbac/constants.py`) menolak penugasan PIC kasus / pimpinan audiensi / direktori tim bagi staf yang `ProfilPengurus.komisi`-nya berada di luar Komisi I, dan mengisi `Aspirasi.komisi_pengawal` secara konsisten.
2. **Ekspansi Struktural Pasca-MVP (`ORGANIZATIONAL_EXPANSION_ROADMAP`):**
   - Tanpa mengubah ulang arsitektur Modular Monolith, skema sudah menyediakan fondasi ekspansi ke **Ketua DPM, Sekretaris Jenderal, Komisi I–IV** melalui: (a) atribut `ProfilPengurus.komisi` & `Aspirasi.komisi_pengawal`, (b) model RBAC dinamis `roles` + `permissions` + `role_permissions` di database, dan (c) pemisahan `AuthorizationContext` berbasis permission granular di lapisan dependensi HTTP dan repository query.
   - Penambahan ruang kerja, halaman, atau peran untuk Komisi II–IV maupun Pimpinan DPM dilakukan bertahap setelah fase MVP Komisi I selesai dan disetujui.

### 14.3 Ringkasan Technical Debt Aktual
1. **`requirements-lock.txt` belum disinkronkan** dengan `requirements.txt` (`asyncmy` & `redis` belum tercatat di lockfile; peringatan upstream `StarletteDeprecationWarning: httpx2`).
2. **Validasi `REDIS_URL` kosong pada mode `production`:** `validate_security_config()` belum menolak startup saat `REDIS_URL` kosong di production (temuan audit `GAP-09`).
3. **Perluasan `SensitiveDataFilter` & kebijakan IP log:** Belum meredaksi `kode_akses`/`access_code`/`captcha_token`/`email_pelapor`, dan `RequestContextLoggingMiddleware` masih menulis `client_ip` mentah di log JSON (dijadwalkan di Tahap 4).
4. **Lokasi Artefak ML & `manifest.json` (Terselesaikan):** Artefak dan `manifest.json` ditempatkan terpadu pada `app/modules/classification/artifacts/` (dikonfigurasi via `ML_ARTIFACTS_DIR`, `ML_PIPELINE_PATH`, dan `ML_MANIFEST_PATH` di `app/core/config.py`).
5. **Perbedaan serialisasi `profil_pengurus`:** `AuthService.serialize_user()` belum menyaring `profil_pengurus` untuk user non-staff atau `deleted_at IS NOT NULL` seperti `UserManagementService._serialize_user()`.
6. **Helper response tidak terpakai & `/api/v1/health`:** `ApiResponse`/`PaginatedResponse` di `app/core/response.py` tidak dipakai (keputusan `OPEN-03` RESOLVED memakai payload domain langsung), dan `/api/v1/health` tidak dikecualikan dari `RateLimitMiddleware`.
7. **Coupling dua arah tingkat modul (`auth ↔ users ↔ rbac`)** pada impor tipe lintas modul.
8. **Sinkronisasi Versi `scikit-learn` (`1.9.1`):** Artifact aktif `pipeline_aspirasi_ums.joblib` berjalan bersih pada `scikit-learn 1.9.1` di environment target (`0` `InconsistentVersionWarning`) dengan verifikasi SHA-256 melalui `manifest.json`.
