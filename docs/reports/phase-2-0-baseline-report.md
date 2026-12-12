# Phase 2.0 — Baseline Testing & Preparation Report
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

| Properti Laporan | Nilai |
| :--- | :--- |
| **Tanggal** | `2026-12-01` |
| **Tahap** | Phase 2.0 — Baseline Testing & Preparation (Audit & Persiapan Saja) |
| **Acuan Dokumentasi** | `docs/PRD.md` (v1.1), `docs/architecture.md` (v1.1), `docs/api-contract.md` (v1.1) |
| **Status Mutasi Kode/DB** | **0 perubahan source code, 0 migrasi baru, 0 mutasi database dev (`db_pengaduan_aspirasi`)** |

---

## A. Repository Condition

### A.1 Kondisi Git Working Tree (Tanpa Perubahan Destruktif)

| Repository | Branch | HEAD Commit | Modified (`M`) | Deleted (`D`) | Untracked (`??`) | Total Entri Belum Di-commit |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Backend** (`backend-sistem-pengaduan-aspirasi-mahasiswa`) | `main` | `8c3df04` | `26` | `0` | `8` | **`34`** |
| **Frontend** (`sistem-pengaduan-aspirasi-mahasiswa`) | `main` | `7f7b75a` | `80` | `11` | `72` | **`163`** |

**Daftar perubahan belum di-commit di Backend (`main @ 8c3df04`):**
- **Modified (`26`):** `.env.example`, `requirements.txt`, `app/main.py`, `app/core/{__init__,config,exceptions,rate_limiter,security}.py`, `app/models/__init__.py`, `app/modules/auth/{__init__,cookies,models,repository,router,schemas,service}.py`, `app/modules/rbac/__init__.py`, `app/modules/users/{__init__,models,repository,router,schemas}.py`, `test/{test_auth_login,test_auth_session,test_database_schema,test_project_foundation}.py`.
- **Untracked (`8`):** `alembic/versions/6532c4c898fc_unique_pengguna_nomor_induk.py`, `alembic/versions/47c83f604605_add_refresh_token_rotation_history.py`, `app/modules/users/service.py`, `docs/` (9 berkas: `PRD.md`, `architecture.md`, `api-contract.md`, `development-walkthrough.md`, `README.md`, `plans/`, `reports/`), `test/{test_user_management,test_auth06_integration,test_auth07_refresh_rotation,test_auth07_hardening}.py`.
- **Frontend (`main @ 7f7b75a`):** Berisi perubahan pra-existing pengembangan UI portal, dashboard prototipe, BFF auth proxy (`/api/v1/auth/*`), `authGuard.ts`, `test/auth-integration.test.mjs`, serta `.env.example`.

### A.2 Struktur Proyek, Environment, Dependensi & Konfigurasi
- **Struktur Backend:** 8 modul di `app/modules/` (`auth`, `users`, `rbac` aktif; `aspirations`, `classification`, `workflow`, `advocacy` berisi `models.py` saja dengan 11 file `.py` 0 byte; `dashboard` 4 file 0 byte), 3 folder kosong di root (`ml/`, `uploads/`, `utils/`), 5 migrasi di `alembic/versions/`, 10 file test di `test/` (`56` test terdeteksi).
- **Konfigurasi Environment Aktif (nilai rahasia tidak ditampilkan):**
  - `APP_ENV=development`, `DEBUG=True`, `DB_HOST=localhost`, `DB_PORT=3306`, `DB_NAME=db_pengaduan_aspirasi`.
  - `REDIS_URL` terkonfigurasi (`redis://127.0.0.1:6379/0`), `RATE_LIMIT_ENABLED=True`, `RATE_LIMIT_FAIL_OPEN=False`.
  - Frontend memiliki `.env.example` dan `.env.local` (dipakai saat `next build`).
- **Dependensi Terverifikasi:**
  - Backend (`.venv`): `Python 3.12.10`, `fastapi 0.161.1`, `uvicorn 0.54.0`, `pydantic 2.14.1`, `SQLAlchemy 2.1.6`, `asyncmy 0.2.17`, `PyMySQL 1.2.3`, `alembic 1.20.1`, `PyJWT 2.15.1`, `pwdlib 0.3.1`, `argon2-cffi 25.1.0`, `redis 8.2.0`, `scikit-learn 1.9.1`, `joblib 1.6.0`, `pytest 9.1.1`, `httpx 0.28.1` (`pytest-cov` / `coverage` **tidak terpasang**). `requirements-lock.txt` (`59` baris, encoding UTF-16LE) **belum sinkron** (tidak mencantumkan `asyncmy` maupun `redis`).
  - Frontend (`package.json`): `next 16.3.6`, `react 19.2.8`, `react-dom 19.2.8`, `typescript ^5`, `tailwindcss ^4`; scripts: `dev`, `build`, `start`, `lint` (belum ada script `test` di `package.json`, test dijalankan lewat `node --test test/auth-integration.test.mjs`).
- **Konfigurasi Pytest & Alembic:**
  - **Pytest:** Tidak ada `pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini`, maupun `test/conftest.py`.
  - **Alembic:** `alembic.ini` & `alembic/env.py` valid (async engine `mysql+asyncmy://` + `register_mysql_utc_listener`), `alembic heads` → `47c83f604605 (head)` (rantai linear 5 revisi).
- **Kesesuaian dengan Dokumentasi Phase 1 / 1.1:** Implementasi aktual masih konsisten dengan `docs/PRD.md`, `docs/architecture.md`, dan `docs/api-contract.md` (10 path unik / 12 operasi OpenAPI `3.1.0`, 20 tabel ORM, 5 migrasi, 3 role, 12 permission, 15 default grant, `user.manage` = 0 grant), dengan beberapa catatan minor yang sudah tercatat pada Final Audit Phase 1.1 serta 1 temuan baru circular import `app/models/__init__.py` (lihat Bagian G).

---

## B. Backend Baseline

### B.1 Audit Keamanan Isolasi Database Testing (Sebelum Eksekusi)
Pemeriksaan kode seluruh 10 file di `test/` (`56` test via `.\.venv\Scripts\python.exe -m pytest --collect-only -q`) menemukan dua kelompok tegas:

1. **Kelompok Aman Dijalankan (`33` test):** Menggunakan database testing terisolasi yang dibuat & dihapus otomatis (`db_pengaduan_aspirasi_test`, `db_pengaduan_aspirasi_auth07_test`, `db_pengaduan_aspirasi_auth07_p2_test`), atau pure unit test in-memory, atau hanya `SELECT` read-only.
2. **Kelompok TIDAK Aman / Ditahan Sesuai Aturan #6, #7, #8 (`23` test):** Menulis/menghapus data atau menjalankan `run_initial_seed()` **langsung ke `settings.DATABASE_URL` = `db_pengaduan_aspirasi` (database development)**. Sesuai aturan wajib Phase 2.0, ke-23 test ini **tidak dieksekusi**.

### B.2 Perintah & Hasil Eksekusi Backend (33 Test Aman)

**Perintah 1 (Koleksi Read-Only):**
```powershell
.\.venv\Scripts\python.exe -m pytest --collect-only -q
```
- **Hasil:** `56 tests collected in 1.57s`.

**Perintah 2 (Eksekusi 33 Test Terisolasi & Non-Mutatif):**
```powershell
.\.venv\Scripts\python.exe -m pytest -v `
  test/test_project_foundation.py `
  test/test_database_schema.py `
  test/test_initial_seeding.py::test_seeding_blocked_in_production_and_staging `
  test/test_initial_seeding.py::test_seeding_requires_non_empty_strong_env_passwords `
  test/test_auth06_integration.py `
  test/test_auth07_refresh_rotation.py `
  test/test_auth07_hardening.py
```

| Metrik | Jumlah | Keterangan |
| :--- | :---: | :--- |
| **Total Test Terdeteksi di Repo** | **56** | 10 file di `test/` |
| **Dieksekusi (Aman / Terisolasi)** | **33** | 100% lulus dalam `31.57s` |
| **Passed** | **33** | `test_project_foundation.py` (6), `test_database_schema.py` (5), `test_initial_seeding.py` guard (2), `test_auth06_integration.py` (11), `test_auth07_refresh_rotation.py` (4), `test_auth07_hardening.py` (5) |
| **Failed** | **0** | — |
| **Skipped** | **0** | — |
| **Error** | **0** | — |
| **Warnings** | **1** | `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.` |
| **Tidak Dijalankan (Ditahan Demi Keamanan DB Dev)** | **23** | Lihat rincian §B.3 di bawah |

### B.3 Pengujian Backend yang Tidak Dapat Dilakukan & Alasannya (`23` Test)

| File / Test | Jumlah | Alasan Tidak Dijalankan (Aturan #6, #7, #8) |
| :--- | :---: | :--- |
| `test/test_initial_seeding.py::test_initial_seed_argon2id_categories_idempotency_and_preservation` | **1** | Memanggil `run_initial_seed()` langsung terhadap `AsyncSessionLocal` (`db_pengaduan_aspirasi` dev DB) — melanggar Aturan #6 & #7. |
| `test/test_auth_login.py` | **6** | `_run_isolated_db()` tetap terikat ke `settings.DATABASE_URL` (`db_pengaduan_aspirasi`), melakukan `INSERT`/`DELETE` pada `pengguna` & `sesi_pengguna` di DB dev. |
| `test/test_auth_session.py` | **5** | Menggunakan `settings.DATABASE_URL` (`db_pengaduan_aspirasi`), membuat/menghapus `pengguna` & mengubah `peran`/`sesi_pengguna` di DB dev. |
| `test/test_rbac_authorization.py` | **6** | Menggunakan `settings.DATABASE_URL` (`db_pengaduan_aspirasi`), memutasi sementara `pengguna`, `roles`, `permissions`, `role_permissions` di DB dev. |
| `test/test_user_management.py` | **5** | Menggunakan `settings.DATABASE_URL` (`db_pengaduan_aspirasi`), membuat/mengubah/menghapus `pengguna`, `profil_pengurus`, `sesi_pengguna`, dan `role_permissions` di DB dev. |

*(Catatan: Seluruh skenario fungsional login, session, logout, CSRF, RBAC semua peran, dan lifecycle user management + multi-session revocation tetap terverifikasi secara runtime pada baseline ini melalui **`test/test_auth06_integration.py` (`11/11 passed`)** yang memakai DB terisolasi `db_pengaduan_aspirasi_test`.)*

---

## C. Frontend Baseline

Seluruh pengujian dijalankan di `D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa` tanpa mengubah source code maupun desain UI:

| Pemeriksaan | Perintah | Exit Code | Hasil Aktual |
| :--- | :--- | :---: | :--- |
| **Unit / Contract Tests** | `node --test test/auth-integration.test.mjs` | `0` | **`17` passed, `0` failed, `0` skipped, `0` cancelled** (`6` suites, `15.36s`) — mencakup AUTH-05 config/adapter/CSRF/zero-localStorage, AUTH-06 BFF proxy/`authGuard`/legacy logout+login `503`, AUTH07-01 silent refresh single-flight & reuse fail-closed, AUTH07-03 dashboard CSRF 7 route & 6 halaman, AUTH07-04 legacy `/api/auth/me` `503`. |
| **TypeScript Type Check** | `npx tsc --noEmit` | `0` | **Lulus (`0` error)**. |
| **Linting** | `npm run lint` (`eslint`) | `0` | **Lulus (`0` error, `0` warning)** *(catatan: durasi ~2 menit pada Windows)*. |
| **Production Build** | `npm run build` (`next build`) | `0` | **Lulus (`Next.js 16.3.6 Turbopack`)** — kompilasi `44s`, TypeScript `1.74s`, **`65/65`** halaman/route statis & dinamis terbangun bersih. |

---

## D. API Contract Verification (`docs/api-contract.md`)

| Area Kontrak | Status Verifikasi | Bukti Pengujian / Audit Aktual | Celah / Catatan |
| :--- | :---: | :--- | :--- |
| **Login & Logout** | **Sesuai** | `test_auth06_integration.py` (3 test auth login/negative/logout) **PASSED** — email/NIM, cookie `HttpOnly` tanpa token di body JSON, idempoten logout + clear cookies. | `LoginRequest` tidak memakai `extra="forbid"` (sesuai kontrak, namun berbeda dari skema `users`). |
| **Session & Refresh Token** | **Sesuai** | `test_auth06_integration.py` (3 test session/cookie/DB expiry) + `test_auth07_refresh_rotation.py` (**4/4 PASSED**) — rotasi atomik `FOR UPDATE`, concurrent serialization, reuse detection cabut *token family*, TTL dibatasi `sesi.expires_at`. | — |
| **CSRF Protection** | **Sesuai** | `test_auth06_integration.py` + `test_auth07_refresh_rotation.py` + frontend `auth-integration.test.mjs` suite 3 & 6 **PASSED** — `Origin`/`Referer` + double-submit `X-CSRF-Token`. | — |
| **Authorization & Permission** | **Sesuai** | `test_auth06_integration.py` (RBAC all roles + User Management lifecycle) **PASSED** — evaluasi live DB fail-closed, anti-eskalasi, anti-lockout, `user.manage` = `0` default grant. | Belum ada test case otomatis untuk kombinasi pengiriman **`Authorization: Bearer` bersamaan dengan cookie `dpm_ums_session` valid** (baru diverifikasi statis di `app/modules/auth/dependencies.py`). |
| **Error Response** | **Sesuai** | `test_project_foundation.py` (`test_centralized_error_responses_*`) + `test_auth06_integration.py` + `test_auth07_hardening.py` **PASSED** — envelope `{ error, code, details }` tanpa kebocoran SQL/traceback/secret, `429` + `Retry-After`, `503 SERVICE_UNAVAILABLE` Redis fail-closed. | Minor doc: link `rate_limiter.py#L330-L334` di `api-contract.md` §2.2 menunjuk `RedisRateLimitStore`, bukan blok catch middleware `L709-L716`. |
| **Health Check** | **Sesuai** | `test_project_foundation.py` (`test_health_check_live_db_*`) + `test_auth07_hardening.py` (`test_redis_store_live_instance_*`) **PASSED** — `200 healthy` (`timezone: "+00:00"`), `503 unhealthy` (DB down), `/health` exempt global rate limit, `/api/v1/health` ikut `RateLimitMiddleware`. | — |
| **Integrasi Next.js BFF** | **Sesuai (Contract Test)** | `test/auth-integration.test.mjs` (**17/17 PASSED**) — `bffAuthProxy.ts` meneruskan `Cookie`, `Origin`, `Referer`, `X-CSRF-Token`, `Set-Cookie`, `Retry-After`, `X-RateLimit-*`, `X-Request-ID`; `authGuard.ts` fail-closed ke `/api/v1/auth/me`; 3 legacy `/api/auth/*` retired `503`. | Pengujian live dual-server browser E2E (`uvicorn` + `next start` + CDP) **tidak dijalankan** di Phase 2.0 (skrip E2E tidak berada di repository Git). |

---

## E. Database Readiness

### E.1 Kondisi Infrastruktur Live (Verifikasi Read-Only)
- **MySQL Server:** Terhubung & aktif — versi **`MySQL 8.0.30`** (memverifikasi asumsi `MySQL 8` dari audit sebelumnya).
- **Database Development (`db_pengaduan_aspirasi`):**
  - Revisi Alembic: **`47c83f604605`** (sinkron dengan `alembic heads`).
  - Jumlah tabel: **`21`** (`20` tabel ORM + `alembic_version`), seluruhnya `InnoDB`, `utf8mb4_unicode_ci`, `CHECK` `chk_survei_bintang` aktif, sesi SQLAlchemy UTC `+00:00` terverifikasi oleh `test_live_mysql_database_schema_and_utc_session`.
  - Isi tabel `kategori` saat ini: **6 baris aktif** (`id 1..6`, `is_active=1`, `deleted_at=None`) sesuai `DEFAULT_CATEGORIES` di `app/models/seed.py`.
  - Pasca pengujian baseline: hanya `['db_pengaduan_aspirasi']` yang ada (ketiga DB uji sementara telah dihapus bersih saat teardown), `pengguna = 3`, `kategori = 6`, `alembic_version = 47c83f604605` (100% utuh).
- **Redis Server:** Terhubung & aktif — versi **`Redis 8.12.0`** pada `127.0.0.1:6379`, `db0_keys=0`, `db1_keys=0` (sebelum maupun sesudah pengujian).

### E.2 Kesiapan Konfigurasi Database Testing & Migrasi
- **Alembic Migration Chain:** Teruji secara nyata via `alembic upgrade head` pada 3 database uji terisolasi bersih (`test_auth06_integration.py`, `test_auth07_refresh_rotation.py`, `test_auth07_hardening.py`) — **seluruh 5 migrasi berjalan sukses dari kosong ke head**.
- **Celah Isolasi Testing Database (Temuan High):**
  - Belum tersedia konfigurasi `TEST_DATABASE_URL`, `pytest.ini`, maupun `test/conftest.py` bersama.
  - 5 file test awal (`23` test) masih memutasi `settings.DATABASE_URL` (`db_pengaduan_aspirasi`), sedangkan 3 file test terbaru menduplikasi ~100 baris boilerplate `CREATE DATABASE` / `alembic upgrade head` / monkeypatch factory / `DROP DATABASE`.

---

## F. Phase 2.1 Readiness — Metadata & Kategori Aspirasi

| Pertanyaan Pemeriksaan | Status | Bukti & Analisis Aktual |
| :--- | :---: | :--- |
| **1. Apakah model kategori sudah tersedia?** | **Sudah Tersedia** | Kelas `Kategori(Base, TimestampMixin, SoftDeleteMixin)` di [app/modules/aspirations/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py#L78-L110): `id` (`INT UNSIGNED AI`), `nama` (`VARCHAR(100)`, `uq_kategori_nama`), `deskripsi` (`TEXT NULL`), `target_sla_hari` (`TINYINT UNSIGNED DEFAULT 7`), `is_active` (`BOOLEAN DEFAULT 1`), `created_at`, `updated_at`, `deleted_at`, serta relasi `aspirasi_list` dan `rekomendasi_isu_list`. |
| **2. Apakah kategori sudah memiliki migration?** | **Sudah Tersedia** | Dibuat pada migrasi awal [25c9063f2f1b_initial_schema.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/alembic/versions/25c9063f2f1b_initial_schema.py#L41-L55) dan sudah terpasang beserta 6 baris awal di `db_pengaduan_aspirasi`. |
| **3. Apakah endpoint kategori sudah tersedia?** | **Belum Tersedia** | Seluruh file API di `app/modules/aspirations/` (`__init__.py`, `router.py`, `schemas.py`, `repository.py`) masih **`0` byte** dan `service.py` belum ada. `GET /api/v1/meta/categories` belum terdaftar di `app/main.py` maupun OpenAPI `3.1.0`. |
| **4. Apakah kategori dapat dikelola melalui mekanisme yang direncanakan?** | **Parsial / Perlu Keputusan** | Pada `PRD.md` (`FR-ASP-05`), `api-contract.md` (§5.1), dan `requirement_api.md` (§12), baru direncanakan endpoint baca publik **`GET /api/v1/meta/categories`** (bukan CRUD manajemen kategori) dan seeding awal via CLI `app/models/seed.py`. Belum ada endpoint CRUD kategori, belum ada permission RBAC khusus manajemen kategori di `PermissionCode`, dan belum ada tabel DB untuk daftar **`targetUnits`** maupun **`campuses`** (saat ini masih hardcoded di frontend `CATEGORY_MAP`/`CAMPUS_MAP` & `CampusKey`). Selain itu, **OPEN-02** (6 kategori DB vs 7 indeks dropdown frontend `0..6`) dan **OPEN-03** (success response envelope modul baru) belum dikunci. |
| **5. Apakah ada ketergantungan terhadap modul lain?** | **Ya (2 Jenis Kritis/Tinggi)** | **(a) 5 Foreign Key DB (`ON DELETE RESTRICT, ON UPDATE CASCADE`):** `aspirasi.kategori_id`, `prediksi_ml.prediksi_kategori_id`, `riwayat_validasi_klasifikasi.awal_kategori_id`, `riwayat_validasi_klasifikasi.final_kategori_id`, dan `rekomendasi_isu.kategori_id` mengunci integritas `kategori.id` (penonaktifan harus memakai `is_active`/`deleted_at`, bukan hard-delete).<br>**(b) Circular Import di `app/models/__init__.py`:** Pengujian read-only `.\.venv\Scripts\python.exe -c "from app.modules.aspirations.models import Kategori"` **GAGAL dengan `ImportError` (circular import)** karena `aspirations/models.py:19` mengimpor `app.models.base` → memicu `app/models/__init__.py:11` mengimpor `advocacy/models.py` → mengimpor `UrgensiAspirasi` dari `aspirations/models.py` yang belum selesai diinisialisasi! (Hal serupa terjadi pada `from app.modules.rbac.policies import ...`.) |

---

## G. Findings

### Critical
- *Tidak ditemukan temuan Critical yang merusak fondasi/autentikasi aktif saat ini.*

### High

| ID | Judul Temuan | Bukti & Dampak |
| :--- | :--- | :--- |
| **H-01** | **23 dari 56 Test Backend Masih Menargetkan & Memutasi Database Development (`db_pengaduan_aspirasi`)** | `test_auth_login.py` (6), `test_auth_session.py` (5), `test_rbac_authorization.py` (6), `test_user_management.py` (5), dan `test_initial_seeding.py::test_initial_seed_*` (1) menggunakan `settings.DATABASE_URL` langsung. Menjalankan `pytest` penuh tanpa isolasi akan memodifikasi database dev secara langsung. |
| **H-02** | **Import-Time Circular Import pada `app/models/__init__.py` Mematahkan Impor Mandiri `app.modules.aspirations.models`** | Terbukti langsung: `python -c "from app.modules.aspirations.models import Kategori"` melempar `ImportError: cannot import name 'UrgensiAspirasi' from partially initialized module 'app.modules.aspirations.models'` (demikian pula `from app.modules.rbac.policies import ...` melempar `ImportError` pada `KetersediaanPengurus`). Akan langsung mengganggu modul/unit test Phase 2.1 bila `app.models` tidak diimpor lebih dulu. |
| **H-03** | **Keputusan Kontrak Pra-Phase 2.1 Belum Dikunci (`OPEN-03`, Sumber `campuses`/`targetUnits`, Cakupan CRUD Kategori & `OPEN-02`)** | Sebelum menulis `GET /api/v1/meta/categories`, perlu keputusan eksplisit: (1) format success response envelope (**OPEN-03**: payload domain langsung vs `ApiResponse`), (2) sumber data & struktur field `campuses` dan `targetUnits` (konstanta terpusat backend vs tabel baru), (3) pemetaan 6 kategori DB vs 7 opsi dropdown frontend (`categoryIndex 0..6`, **OPEN-02**), dan (4) apakah Phase 2.1 hanya read-only atau termasuk endpoint CRUD kategori + permission RBAC-nya. |

### Medium

| ID | Judul Temuan | Bukti & Dampak |
| :--- | :--- | :--- |
| **M-01** | **Perubahan Besar Belum Di-commit di Kedua Repository** | Backend memiliki `26 M + 8 ??` sejak `8c3df04`; Frontend memiliki `80 M + 11 D + 72 ??` sejak `7f7b75a`. Memulai Phase 2.1 di atas working tree besar tanpa commit checkpoint meningkatkan risiko kehilangan atau tercampurnya diff. |
| **M-02** | **Belum Ada Infrastruktur Pytest Terpusat (`pytest.ini`, `test/conftest.py`, `pytest-cov`)** | Boilerplate provisioning DB terisolasi terduplikasi di 3 file test, tidak ada konfigurasi Pytest/coverage, dan tidak ada `TEST_DATABASE_URL` terpisah. |
| **M-03** | **`requirements-lock.txt` Out-of-Sync & Warning `starlette.testclient` (`httpx2`)** | `requirements-lock.txt` (`59` baris, UTF-16LE) tidak memuat `asyncmy` dan `redis` yang wajib di runtime; pytest memunculkan `StarletteDeprecationWarning` (`httpx` → `httpx2`). |
| **M-04** | **Celah Pengujian Kontrak & Validasi Production** | Belum ada test otomatis kombinasi `Authorization: Bearer` + cookie valid; `validate_security_config()` di [security.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/security.py#L158-L163) tidak menolak `REDIS_URL` kosong di `production`; skrip E2E dual-server tidak tersimpan di repository Git. |

### Low

| ID | Judul Temuan | Bukti & Dampak |
| :--- | :--- | :--- |
| **L-01** | **Sisa 7 Temuan Minor Dokumentasi dari Final Audit Phase 1.1** | Checklist `validate_security_config()` §14.2, path `src/app/(public)/*` di `PRD.md` §4, hitungan `19` vs `17` handler dashboard di `api-contract.md` §4.1, link `rate_limiter.py#L330-L334`, 3 edge AST di `architecture.md` §5.2, variasi tag status, dan penyederhanaan panah §3. *(Catatan: `MySQL 8` telah terkonfirmasi `8.0.30`.)* |
| **L-02** | **Inkonsistensi Kecil Teknis Fondasi** | `LoginRequest` tanpa `extra="forbid"`, `AuthService.serialize_user()` tidak memfilter `profil_pengurus` non-staff/soft-deleted, `/api/v1/health` tidak exempt dari `RateLimitMiddleware`, serta `TFIDF_PATH`/`MODEL_*_PATH` menunjuk `models/` padahal folder kosong bernama `ml/`. |
| **L-03** | **Durasi `npm run lint` Relatif Lama (~2 Menit) & `.codex/**` Belum Diabaikan** | `eslint` lulus bersih namun memakan waktu ~2 menit pada Windows; `eslint.config.mjs` mengabaikan `.agents/**` tetapi belum mencantumkan `.codex/**`. |

---

## H. Recommendation

Rekomendasi urutan langkah yang aman sebelum memulai implementasi kode **Phase 2.1**:

1. **Checkpoint Git Baseline (Disarankan Kuat):** Simpan perubahan AUTH-03 s.d. AUTH-07 + Dokumentasi Phase 1.1 ke commit/branch bersih di backend (dan bila relevan di frontend) agar diff Phase 2.1 terisolasi rapi.
2. **Kunci Keputusan Desain Pra-Phase 2.1 (`H-03`):**
   - Putuskan **OPEN-03** (disarankan tetap **payload domain langsung** agar konsisten dengan 12 endpoint aktif & `httpClient.ts` frontend).
   - Tetapkan kontrak `GET /api/v1/meta/categories` (hanya `categories` dari tabel `kategori` + daftar kanonik `target_units` & `campuses` dari konstanta backend, atau apakah perlu tabel baru) serta sinkronisasi 6 kategori DB dengan dropdown frontend (`categoryIndex 0..6`, **OPEN-02**).
   - Tegaskan cakupan Phase 2.1: apakah fokus pada **read-only master metadata & kategori (`GET /api/v1/meta/categories`)** terlebih dahulu, atau juga mencakup endpoint CRUD kategori administratif (dan jika ya, tetapkan permission RBAC-nya).
3. **Selesaikan 2 Hygiene Fondasi Sebelum/Pada Awal Phase 2.1 (`H-01`, `H-02`, `M-02`):**
   - Perbaiki *import-time circular import* di `app/models/__init__.py` (mis. menerapkan lazy exports PEP 562 atau memisahkan registrasi `Base.metadata` sehingga `from app.modules.aspirations.models import Kategori` selalu berhasil tanpa bergantung urutan import).
   - Sediakan `pytest.ini` + `test/conftest.py` dengan fixture database uji terisolasi terpusat (serta migrasikan 5 file test lama dari `db_pengaduan_aspirasi`) agar seluruh `56/56` test dan seluruh test Phase 2+ selalu aman dijalankan terhadap DB khusus testing.
4. **Perapian Pendukung (Opsional / Paralel):** Tutup 7 temuan minor dokumentasi Phase 1.1, sinkronkan `requirements-lock.txt`, dan tambahkan 1 test case untuk kombinasi `Authorization: Bearer` + cookie valid.

---

## I. Change Summary

- **File yang berubah di repository (Backend & Frontend):** **Tidak ada (`0` file source, test, konfigurasi, maupun dokumentasi repository yang diubah).** *(Catatan: `npm run build` di frontend hanya memperbarui direktori build cache `.next/` yang tercantum di `.gitignore`; laporan ini ditulis di direktori artifact percakapan.)*
- **File yang tidak berubah:** Seluruh `app/**`, `alembic/**`, `test/**`, `docs/**`, `.env`, `.env.example`, `requirements*.txt`, `requirement_api.md`, serta seluruh source code, test, dan konfigurasi pada repository frontend (`sistem-pengaduan-aspirasi-mahasiswa`).
- **Apakah ada perubahan database:** **Tidak.** Database development `db_pengaduan_aspirasi` tidak dimodifikasi (`alembic_version = 47c83f604605`, `pengguna = 3`, `kategori = 6`). Tiga database uji sementara yang dibuat otomatis oleh suite terisolasi telah dihapus bersih saat teardown, dan Redis (`db0`, `db1`) terkonfirmasi bersih (`0` key).
- **Apakah ada migration baru:** **Tidak.**
- **Apakah ada perubahan frontend:** **Tidak.** (`git status` frontend identik sebelum dan sesudah pemeriksaan: `80 M`, `11 D`, `72 ??`, `0` berkas source termodifikasi.)

---

*Phase 2.0 selesai. Pekerjaan dihentikan di sini; belum ada implementasi Phase 2.1 maupun perbaikan temuan yang dilakukan tanpa persetujuan eksplisit.*
