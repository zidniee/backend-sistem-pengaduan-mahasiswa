# Implementation Plan (Revisi v2) — Phase 2.0.1: Foundation Stabilization
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

---

## Goal Description

Menyelesaikan temuan **High** dan **Medium** dari Phase 2.0 (`H-02`, `H-01`, `M-02`) sebelum memasuki Phase 2.1, **dengan tetap mempertahankan `app/models/` sebagai satu-satunya lapisan database/ORM** (tanpa membuat folder baru `app/db/` dan tanpa mengubah satu pun dari 7 berkas `app/modules/*/models.py`):

1. **Pekerjaan A (`H-02`) — Penyelesaian Circular Import di Dalam `app/models/`:** Memisahkan tanggung jawab di dalam `app/models/` menjadi tiga file terpisah:
   - `app/models/base.py`: deklarasi murni `Base`, mixin, dan helper MySQL UTC (0 impor `app.modules.*`).
   - `app/models/registry.py`: registrasi eksplisit `register_all_models()` untuk seluruh 7 modul ORM (dipanggil eksplisit oleh `alembic/env.py` dan `app/main.py`).
   - `app/models/__init__.py`: ekspor paket tanpa *eager import* `app.modules.*.models` di top-level (ekspor re-export simbol model & `Base` memicu `register_all_models()` melalui `__getattr__` sehingga `from app.models import Base` tetap mendaftarkan 20 tabel di `Base.metadata`, sementara impor `from app.models.base import Base` dari modul mana pun tidak pernah memicu circular import).
2. **Pekerjaan B & D (`M-02`) — Infrastruktur Testing Terpusat & Guard Keamanan DB:** Konfigurasi `TEST_DATABASE_URL`, `pytest.ini`, `test/db_guard.py` (5 lapis proteksi anti-dev/prod DB), dan `test/conftest.py`.
3. **Pekerjaan C (`H-01`) — Migrasi Test Lama & Deduplikasi Test Baru:** Migrasi `test_auth_login.py`, `test_auth_session.py`, `test_rbac_authorization.py`, `test_user_management.py`, `test_initial_seeding.py`, `test_database_schema.py`, serta deduplikasi `test_auth06_integration.py`, `test_auth07_refresh_rotation.py`, `test_auth07_hardening.py` ke fixture bersama.
4. **Pekerjaan E — Regression Tests & Eksekusi Penuh:** Menambahkan `test/test_foundation_stabilization.py` (`4` regression test → total `60` backend tests) dan memverifikasi `python -m pytest -v` lulus 100% dengan `db_pengaduan_aspirasi` utuh dan 0 DB testing tertinggal.

---

## User Review Required

> [!IMPORTANT]
> **Perubahan Revisi v2 (Sesuai Masukan Pengguna — Tanpa Membuat Folder `app/db/`):**
> - Karena `app/models/` sejak awal memang berperan sebagai lapisan `db` (`base.py`, `session.py`, `dependencies.py`, `seed.py`), pembuatan paket baru `app/db/` **dibatalkan**.
> - Dua file sementara yang sempat dibuat sebelum revisi (`app/db/__init__.py` dan `app/db/base.py`) akan dihapus bersih, dan `app/models/base.py` serta `app/models/session.py` dikembalikan menjadi definisi kanonik di dalam `app/models/`.
> - **Ke-7 file `app/modules/*/models.py` tidak perlu diubah sama sekali** (`from app.models.base import ...` tetap bekerja 100% tanpa circular import!).

> [!IMPORTANT]
> **Bagaimana Solusi `app/models/` Menghindari Circular Import Sekaligus Menjamin Alembic Mendeteksi Seluruh 20 Model:**
> - **Mengapa dulu circular import terjadi:** Saat `app/modules/aspirations/models.py` menjalankan `from app.models.base import Base`, Python lebih dulu mengeksekusi `app/models/__init__.py`. Karena `app/models/__init__.py` sebelumnya langsung melakukan *eager import* seluruh `app/modules/*/models.py` di level atas, impor `advocacy/models.py` memanggil balik `aspirations/models.py` yang baru setengah jalan → `ImportError`.
> - **Solusi tanpa `app/db/`:**
>   1. `app/models/__init__.py` **tidak** lagi melakukan *eager import* `app.modules.*.models` di top-level. Jadi saat `from app.models.base import Base` dieksekusi oleh `aspirations/models.py` (atau model modul mana pun), `app/models/__init__.py` selesai dimuat tanpa menyentuh `app.modules.*`, lalu `app/models/base.py` dimuat bersih → **0 circular import**.
>   2. `alembic/env.py` dan `app/main.py` memanggil **`register_all_models()`** dari `app/models/registry.py` **secara eksplisit** sebelum membaca `Base.metadata` — sehingga deteksi Alembic dan registrasi relasi SQLAlchemy **tidak bergantung pada lazy magic**.
>   3. Untuk kompatibilitas penuh bagi caller/test yang menulis `from app.models import Base` atau `from app.models import Pengguna, Kategori`, `__getattr__` di `app/models/__init__.py` memanggil `register_all_models()` saat `Base` atau kelas model apa pun diakses dari `app.models`, sehingga `Base.metadata.tables` tetap langsung memuat **seluruh 20 tabel**.

> [!NOTE]
> **Zero Perubahan Skema DB / Migrasi / API / Frontend:**
> Tidak ada perubahan tabel, kolom, constraint, migrasi Alembic baru, kontrak API (`10` path / `12` operasi), logika bisnis Auth/RBAC/Users, 7 berkas `app/modules/*/models.py`, `.env` lokal, maupun repository frontend.

---

## Proposed Changes

### Component 1 — Pekerjaan A: Penyelesaian Circular Import di Dalam `app/models/` (Tanpa `app/db/`)

```mermaid
flowchart TD
    Base["app/models/base.py (Pure Leaf: Base, Mixins, MYSQL_TABLE_OPTS, mysql_enum, UTC listener — ZERO app.* imports)"]
    ModModels["app/modules/{users,auth,rbac,aspirations,classification,workflow,advocacy}/models.py (TIDAK DIUBAH)"]
    Registry["app/models/registry.py (register_all_models() — registrasi eksplisit 7 modul ORM)"]
    ModelsInit["app/models/__init__.py (Zero eager app.modules.* imports; __getattr__ memicu register_all_models() untuk Base & model exports)"]
    AlembicEnv["alembic/env.py (Eksplisit panggil register_all_models() -> Base.metadata)"]
    MainApp["app/main.py (Eksplisit panggil register_all_models() saat startup)"]

    ModModels --> Base
    Registry --> ModModels
    ModelsInit -. "on access Base / Model" .-> Registry
    AlembicEnv --> Registry
    AlembicEnv --> Base
    MainApp --> Registry
```

#### [DELETE] `app/db/__init__.py` & `app/db/base.py`
- Menghapus file sementara yang sempat dibuat sebelum revisi ini (termasuk folder kosong `app/db/`).

#### [MODIFY] [base.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/base.py)
- Mempertahankan seluruh deklarasi kanonik `MYSQL_TABLE_OPTS`, `mysql_enum()`, `register_mysql_utc_listener()`, `Base(DeclarativeBase)` (dengan `to_dict()` & redaksi `__repr__()`), `TimestampMixin`, dan `SoftDeleteMixin` langsung di `app/models/base.py` (0 impor `app.*`).

#### [MODIFY] [session.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/session.py)
- Mengembalikan impor `from app.models.base import register_mysql_utc_listener`.

#### [KEEP / VERIFY] [registry.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/registry.py)
- Menyediakan `MODEL_MODULES` dan `register_all_models()` yang mengimpor ke-7 modul `app.modules.*.models` dalam urutan topologis (`users`, `auth`, `rbac`, `aspirations`, `classification`, `workflow`, `advocacy`) sehingga seluruh 20 tabel dan relasi string terdaftar pada `app.models.base.Base.metadata`.

#### [MODIFY] [\_\_init\_\_.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/__init__.py)
- Menghapus seluruh *eager import* `from app.modules.*.models import ...` di level atas.
- Menyediakan `if TYPE_CHECKING:` untuk type-checker dan fungsi PEP 562 `__getattr__(name)`:
  - Untuk `Base` atau simbol model/enum domain (`Pengguna`, `Kategori`, `Aspirasi`, `SesiPengguna`, `Role`, dst.): memanggil `register_all_models()` lebih dulu agar `Base.metadata` selalu terisi penuh 20 tabel, lalu mengambil simbol target dan menyimpannya di `globals()`.
  - Untuk simbol non-model (`MYSQL_TABLE_OPTS`, `TimestampMixin`, `SoftDeleteMixin`, `mysql_enum`, `register_mysql_utc_listener`, `engine`, `AsyncSessionLocal`, `get_db`, `DatabaseSession`, `register_all_models`): memuat modul terkait di dalam `app.models.*` secara langsung tanpa memicu siklus impor.
- Mempertahankan daftar `__all__` yang 100% kompatibel mundur (ditambah `"register_all_models"`).

#### [MODIFY] [env.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/alembic/env.py)
- Memanggil `from app.models.base import Base, register_mysql_utc_listener` dan `from app.models.registry import register_all_models; register_all_models()` secara eksplisit sebelum `target_metadata = Base.metadata`.

#### [MODIFY] [main.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py)
- Memanggil `register_all_models()` secara eksplisit saat inisialisasi modul/aplikasi agar seluruh mapper & relasi SQLAlchemy selalu terdaftar sejak startup (0 perubahan pada router, middleware, maupun kontrak API).

*(Catatan: **Ke-7 file `app/modules/*/models.py` tidak diubah sama sekali.**)*

---

### Component 2 — Pekerjaan B & D: Konfigurasi `TEST_DATABASE_URL`, `pytest.ini`, Guard Keamanan & `test/conftest.py`

#### [MODIFY] [config.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/config.py)
- Menambahkan field opsional `TEST_DATABASE_URL: Optional[str] = None` beserta `@field_validator("TEST_DATABASE_URL", mode="before")` yang menormalisasi `mysql://` / `mysql+pymysql://` → `mysql+asyncmy://` + `charset=utf8mb4` bila diisi, dan mengembalikan `None` bila kosong (tidak pernah jatuh balik ke `DATABASE_URL`).

#### [MODIFY] [.env.example](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/.env.example)
- Menambahkan contoh terkomentar `TEST_DATABASE_URL` pada blok konfigurasi database (tidak mengubah `.env` lokal).

#### [NEW] `pytest.ini`
- Konfigurasi terpusat (`testpaths = test`, `python_files = test_*.py`, `python_functions = test_*`, `addopts = -ra --strict-markers`, markers: `unit`, `integration`, `security`, `redis`).

#### [NEW] `test/db_guard.py`
- Guard keamanan database testing 5 lapis:
  - `TestDatabaseSafetyError(RuntimeError)` & `TestDatabaseTarget(dataclass)`.
  - `validate_test_database_target(target_url, *, app_env, dev_database_url, dev_db_name)`:
    1. Menolak `app_env` dalam `{"production", "prod", "staging"}`.
    2. Menolak skema non-MySQL, nama DB kosong, atau karakter di luar `^[a-z0-9_]+$`.
    3. Menolak nama DB yang termasuk `{"db_pengaduan_aspirasi", "skripsi", "mysql", "information_schema", "performance_schema", "sys"}`, sama dengan `dev_db_name`, mengandung `"prod"`, atau **tidak** berakhiran `_test` / `_pytest`.
    4. Menolak jika `(host, port, db_name)` identik dengan `dev_database_url`.
  - `resolve_test_database_target()`: memakai `os.getenv("TEST_DATABASE_URL") or settings.TEST_DATABASE_URL`, atau merakit default **`db_pengaduan_aspirasi_pytest`** dari kredensial `settings`, lalu **wajib** meloloskannya ke `validate_test_database_target()`.

#### [NEW] `test/conftest.py`
- **`TestDatabaseContext`:** `target`, `db_name`, `url`, `engine` (`NullPool` + UTC listener), `session_factory`, serta helper `verify_active_connection()`, `run_async()`, `create_app()`, dan `reset_data(seed=True)` (membersihkan seluruh tabel via `reversed(Base.metadata.sorted_tables)` hanya setelah memastikan `SELECT DATABASE() == self.db_name`).
- **`isolated_test_db` (`scope="session", autouse=True`):** Validasi target via `resolve_test_database_target()` → daftarkan `atexit` backup cleanup → `DROP/CREATE DATABASE` terisolasi → `alembic upgrade head` pada `target.async_url` → rebind `db_session_mod.{engine,AsyncSessionLocal}`, `models_mod.{engine,AsyncSessionLocal}`, `deps_mod.AsyncSessionLocal`, `main_mod.engine`, serta `settings.{DATABASE_URL,DB_NAME}` → verifikasi `SELECT DATABASE()` → `run_initial_seed()` → `finally:` pulihkan referensi asli, `dispose()` engine, validasi ulang target, dan `DROP DATABASE IF EXISTS`.
- **`seeded_test_db` (`scope="module"`):** Reset bersih + initial seed deterministik per modul test.
- **`unseeded_test_db` (`scope="function"`):** Reset tabel kosong untuk `test_initial_seeding.py`, memulihkan kondisi ter-seed saat teardown.

---

### Component 3 — Pekerjaan C: Migrasi Test Lama & Deduplikasi Test Baru

#### [MODIFY] 5 File Test Lama + `test_database_schema.py`
- [test_auth_login.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth_login.py), [test_auth_session.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth_session.py), [test_rbac_authorization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_rbac_authorization.py), [test_user_management.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_user_management.py): Menghapus `_run_isolated_db()` yang memakai `settings.DATABASE_URL`; bermigrasi penuh ke fixture `seeded_test_db` (`run_async`, `create_app`) tanpa mengurangi satu pun assertion.
- [test_initial_seeding.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_initial_seeding.py): Memigrasikan `test_initial_seed_argon2id_categories_idempotency_and_preservation` ke `unseeded_test_db` (menguji seeding awal dari DB uji kosong, idempotensi, dan preservasi data non-seed secara terisolasi).
- [test_database_schema.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_database_schema.py): Memigrasikan `test_live_mysql_database_schema_and_utc_session(isolated_test_db)` agar menguji seluruh 20 tabel, `alembic_version`, `InnoDB`, `utf8mb4_unicode_ci`, `CHECK chk_survei_bintang`, dan UTC `+00:00` pada `isolated_test_db` (memastikan `db_name != "db_pengaduan_aspirasi"`).

#### [MODIFY] Refactor 3 File Test Terbaru (Hapus Duplikasi Provisioning)
- [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py), [test_auth07_refresh_rotation.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth07_refresh_rotation.py), [test_auth07_hardening.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth07_hardening.py): Menghapus duplikasi fixture `CREATE/DROP DATABASE` & `alembic upgrade head` lokal dan mengonsumsi `seeded_test_db` dari `test/conftest.py` dengan 100% cakupan dan assertion tetap utuh.

---

### Component 4 — Regression Tests

#### [NEW] `test/test_foundation_stabilization.py`
Menambahkan **`4` regression test**:
1. `test_standalone_model_and_policy_imports_have_no_circular_import`: Memverifikasi dalam subprocess Python bersih bahwa semua 7 `app.modules.*.models`, `app.modules.rbac.policies`, dan `app.main:app` dapat diimpor mandiri tanpa circular import.
2. `test_base_metadata_and_alembic_detect_all_20_models`: Memverifikasi dalam subprocess Python bersih bahwa `from app.models import Base` mendaftarkan 20 tabel di `Base.metadata` dan `python -m alembic check` terhadap `isolated_test_db.url` keluar dengan kode `0`.
3. `test_database_guard_rejects_dev_prod_and_unsafe_targets`: Memverifikasi penolakan target DB tidak aman (`db_pengaduan_aspirasi`, `skripsi`, `production`/`staging`, nama mengandung `prod`, tanpa `_test`/`_pytest`, skema sistem, kecocokan dengan `DATABASE_URL`, karakter invalid) dan penerimaan target uji valid.
4. `test_runtime_sessions_strictly_isolated_from_dev_database`: Memverifikasi `SELECT DATABASE()` pada semua session factory runtime menunjuk DB testing terisolasi dan bukan `db_pengaduan_aspirasi`.

---

## Verification Plan

1. **Verifikasi Standalone Import & Alembic:** Subprocess check untuk seluruh 7 `app.modules.*.models`, `app.modules.rbac.policies`, `from app.models import Base` (20 tabel), `from app.main import app`, dan `alembic check` pada DB testing terisolasi.
2. **Eksekusi Seluruh Test Suite Backend:** `.\.venv\Scripts\python.exe -m pytest -v` → target **`60 passed, 0 failed, 0 skipped, 0 error`** (`56` test awal + `4` regression test).
3. **Verifikasi Keamanan DB Development & Kebersihan Teardown:**
   - Membandingkan snapshot row count seluruh 21 tabel di `db_pengaduan_aspirasi` sebelum vs sesudah `pytest` (harus identik 100%, termasuk `pengguna = 3`, `kategori = 6`, `sesi_pengguna = 170`, `riwayat_refresh_token = 170`, `alembic_version = 47c83f604605`).
   - Memastikan `SHOW DATABASES LIKE 'db_pengaduan_aspirasi%'` hanya menampilkan `['db_pengaduan_aspirasi']` (0 DB uji tertinggal) dan Redis `db0`/`db1` = `0` key.
   - Memastikan tidak ada `app/db/`, tidak ada perubahan pada `app/modules/*/models.py`, tidak ada migration baru, dan tidak ada perubahan pada frontend.
