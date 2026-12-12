# Laporan Phase 2.0.1 — Foundation Stabilization
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

**Tanggal:** 2026-12-01  
**Status Fase:** **SELESAI & TERVERIFIKASI** (`H-02`, `H-01`, `M-02` terselesaikan sepenuhnya; berhenti sebelum Phase 2.1)  
**Cakupan:** Stabilisasi fondasi backend saja — **0** perubahan frontend, **0** perubahan UI, **0** perubahan kontrak API, **0** perubahan skema DB/migrasi Alembic, **0** perubahan pada 7 berkas `app/modules/*/models.py`.

---

## A. Circular Import Resolution (`H-02`)

### Akar Masalah Sebelumnya
Saat modul mana pun mengimpor `from app.models.base import Base` (mis. `from app.modules.aspirations.models import Kategori`), Python lebih dulu mengeksekusi `app/models/__init__.py`. Sebelumnya, `app/models/__init__.py` melakukan *eager import* atas seluruh 7 berkas `app/modules/*/models.py` di level atas, sehingga `advocacy/models.py` mengimpor `UrgensiAspirasi` dari `aspirations/models.py` yang baru setengah terinisialisasi (dan hal serupa terjadi pada `users/models.py` saat mengimpor `app.modules.rbac.policies`) → `ImportError`.

### Pendekatan yang Dipilih (Tanpa Folder `app/db/`)
Sesuai arsitektur proyek yang sudah menempatkan `app/models/` sebagai lapisan database/ORM, tanggung jawab di dalam `app/models/` dipisahkan secara bersih tanpa membuat paket `app/db/` dan tanpa menyentuh satu pun berkas `app/modules/*/models.py`:

1. **[base.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/base.py):** Tetap menjadi *pure leaf module* yang mendeklarasikan `Base(DeclarativeBase)`, `TimestampMixin`, `SoftDeleteMixin`, `MYSQL_TABLE_OPTS`, `mysql_enum()`, dan `register_mysql_utc_listener()` dengan **0** impor ke `app.*`.
2. **[registry.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/registry.py)** *(baru)*: Mendefinisikan `MODEL_MODULES` dan `register_all_models()` untuk mendaftarkan seluruh 7 modul ORM (`users`, `auth`, `rbac`, `aspirations`, `classification`, `workflow`, `advocacy`) dalam urutan topologis eksplisit ke `Base.metadata`.
3. **[__init__.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/__init__.py):** Menghapus seluruh *eager import* `app.modules.*.models` di level atas dan menggunakan PEP 562 `__getattr__` yang memisahkan:
   - `_DIRECT_EXPORTS` (`TimestampMixin`, `SoftDeleteMixin`, `MYSQL_TABLE_OPTS`, `mysql_enum`, `register_mysql_utc_listener`, `register_all_models`, `engine`, `AsyncSessionLocal`, `get_db`, `DatabaseSession`) — dimuat langsung tanpa menyentuh `app.modules.*`.
   - `_REGISTERED_MODEL_EXPORTS` (`Base` + seluruh 20 kelas ORM & enum domain) — memanggil `register_all_models()` lebih dulu sebelum mengembalikan simbol sehingga `from app.models import Base` tetap langsung mendaftarkan seluruh 20 tabel di `Base.metadata`.
4. **[env.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/alembic/env.py) & [main.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py):** Keduanya memanggil `register_all_models()` secara eksplisit sebelum membaca `Base.metadata` / memulai aplikasi sehingga deteksi Alembic dan mapper relasi SQLAlchemy tidak bergantung pada *lazy import* semata.

### Verifikasi Kriteria Penerimaan `H-02`
Terverifikasi otomatis pada subprocess Python terpisah (*cold import*) melalui [test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py):
- `from app.modules.aspirations.models import Kategori` → **PASS**
- `from app.modules.rbac.policies import PermissionCode, DEFAULT_ROLE_PERMISSION_MATRIX` → **PASS**
- Seluruh 7 modul model (`users`, `auth`, `rbac`, `aspirations`, `classification`, `workflow`, `advocacy`) dapat diimpor secara mandiri → **PASS**
- `from app.models import Base` mendaftarkan tepat **20 tabel** di `Base.metadata` → **PASS**
- `python -m alembic check` pada DB testing terisolasi keluar dengan kode **`0`** (0 schema drift, semua 20 model terdeteksi Alembic) → **PASS**
- `from app.main import app` berjalan bersih tanpa circular import (`10` path / `12` operasi OpenAPI) → **PASS**

---

## B. Testing Infrastructure (`M-02`)

Infrastruktur pengujian terpusat dan terisolasi telah dibangun pada komponen berikut:

1. **[config.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/config.py) & [.env.example](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/.env.example):**
   - Menambahkan field opsional `TEST_DATABASE_URL: Optional[str] = None` dengan normalisasi driver (`mysql://` / `mysql+pymysql://` → `mysql+asyncmy://` + `charset=utf8mb4`). Tidak pernah jatuh balik ke `DATABASE_URL` development.
   - Menambahkan dokumentasi contoh terkomentar `# TEST_DATABASE_URL=...` di `.env.example` tanpa menyentuh `.env` lokal.
2. **[pytest.ini](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/pytest.ini)** *(baru)*:
   - Mengonfigurasi `pythonpath = . test`, `testpaths = test`, `addopts = -ra --strict-markers`, dan 4 marker resmi (`unit`, `integration`, `security`, `redis`).
   - Penambahan `pythonpath = . test` menghindari benturan namespace dengan modul stdlib Python `test`.
3. **[db_guard.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/db_guard.py)** *(baru)*:
   - Guard keamanan database 5 lapis (`TestDatabaseSafetyError`, `TestDatabaseTarget`, `validate_test_database_target()`, `resolve_test_database_target()`, `TestDatabaseContext`):
     1. Menolak `APP_ENV` dalam `{"production", "prod", "staging"}`.
     2. Menolak skema non-MySQL, hostname/nama DB kosong, atau nama di luar `^[a-z0-9_]{3,64}$`.
     3. Menolak daftar terlarang (`db_pengaduan_aspirasi`, `skripsi`, `mysql`, `information_schema`, `performance_schema`, `sys`), nama mengandung `"prod"`, serta mewajibkan akhiran `_test` atau `_pytest`.
     4. Menolak jika `(host, port, db_name)` identik dengan `DATABASE_URL` atau `DB_NAME` development (termasuk normalisasi alias loopback `localhost` / `127.0.0.1` / `::1`).
     5. Menyediakan default aman terisolasi `db_pengaduan_aspirasi_pytest` apabila `TEST_DATABASE_URL` belum disetel.
4. **[conftest.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/conftest.py)** *(baru)*:
   - **`isolated_test_db` (`scope="session", autouse=True`):** Validasi target → registrasi `atexit` backup hook → `DROP/CREATE DATABASE` uji → `alembic upgrade head` pada `target.async_url` → rebind `db_session_mod.{engine,AsyncSessionLocal}`, `models_mod.{engine,AsyncSessionLocal}`, `deps_mod.AsyncSessionLocal`, `main_mod.engine`, serta `settings.{DATABASE_URL,DB_NAME}` → isolasi `settings.RATE_LIMIT_KEY_PREFIX = "dpm_ums:pytest_rl:"` → verifikasi `SELECT DATABASE()` → `run_initial_seed()` → `finally:` reset rate limiter test prefix, `dispose()` engine, pulihkan seluruh referensi & settings asli, validasi ulang target, lalu `DROP DATABASE IF EXISTS`.
   - **`seeded_test_db` (`scope="module"`):** Membersihkan seluruh baris dalam urutan FK (`reversed(Base.metadata.sorted_tables)`) dan menjalankan seed deterministik di awal modul test.
   - **`unseeded_test_db` (`scope="function"`):** Menyediakan DB uji ter-migrasi yang kosong untuk pengujian `run_initial_seed()`, lalu memulihkan kondisi ter-seed pada teardown.

---

## C. Legacy Test Migration (`H-01`)

Seluruh 9 file test yang sebelumnya menyentuh `settings.DATABASE_URL` atau menduplikasi provisioning DB uji telah dimigrasi dan dideduplikasi **tanpa menghapus atau melemahkan satu pun assertion**:

| Kategori | File Test | Perubahan Utama |
| :--- | :--- | :--- |
| **Migrasi Legacy (DB dev → DB terisolasi)** | [test_auth_login.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth_login.py) | Menghapus `create_async_engine(settings.DATABASE_URL)`, beralih ke `seeded_test_db` & `db_session_mod.AsyncSessionLocal()`. |
| **Migrasi Legacy (DB dev → DB terisolasi)** | [test_auth_session.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth_session.py) | Menghapus `create_async_engine(settings.DATABASE_URL)`, beralih ke `seeded_test_db` & `db_session_mod.AsyncSessionLocal()`. |
| **Migrasi Legacy (DB dev → DB terisolasi)** | [test_rbac_authorization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_rbac_authorization.py) | Menghapus `create_async_engine(settings.DATABASE_URL)`, beralih ke `seeded_test_db` & `db_session_mod.AsyncSessionLocal()`. |
| **Migrasi Legacy (DB dev → DB terisolasi)** | [test_user_management.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_user_management.py) | Menghapus `create_async_engine(settings.DATABASE_URL)`, beralih ke `seeded_test_db` & `db_session_mod.AsyncSessionLocal()`. |
| **Migrasi Legacy (DB dev → DB terisolasi)** | [test_initial_seeding.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_initial_seeding.py) | Bermigrasi ke `unseeded_test_db`; memverifikasi `SELECT DATABASE() != "db_pengaduan_aspirasi"`, first-run creation (`categories=6`, `users=3`, `profiles=2`), idempotensi, dan preservasi data non-seed. |
| **Migrasi Legacy (Read DB dev → DB terisolasi)** | [test_database_schema.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_database_schema.py) | Mengarahkan `test_live_mysql_database_schema_and_utc_session` ke `isolated_test_db` dengan assertion `db_name != "db_pengaduan_aspirasi"`, sekaligus memperbaiki docstring lama `19` → `20` tabel. |
| **Deduplikasi Provisioning DB** | [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py) | Menghapus ~134 baris duplikasi `CREATE/DROP DATABASE` & `alembic upgrade head`; mengonsumsi `seeded_test_db` & `isolated_test_db` dari `conftest.py`. |
| **Deduplikasi Provisioning DB** | [test_auth07_refresh_rotation.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth07_refresh_rotation.py) | Menghapus duplikasi provisioning DB lokal (~110 baris); mempertahankan concurrency engine khusus yang terikat ketat ke `isolated_auth07_db["url"]`. |
| **Deduplikasi Provisioning DB** | [test_auth07_hardening.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth07_hardening.py) | Menghapus duplikasi provisioning DB lokal (~90 baris); me-alias `isolated_auth07_p2_db` ke `seeded_test_db`. |
| **Regression Suite Baru** | [test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py) | Menambahkan **4 regression test** (standalone imports, Base metadata + `alembic check`, guard keamanan DB 5 lapis, isolasi runtime session). |

---

## D. Database Safety Verification

### 1. Audit Statis Seluruh Direktori `test/`
Pemindaian seluruh file `test/*.py` terhadap simbol `DATABASE_URL`, `db_pengaduan_aspirasi`, dan `create_async_engine` mengonfirmasi:
- **0** file test yang membuat koneksi ke `settings.DATABASE_URL` atau `db_pengaduan_aspirasi`.
- Satu-satunya `create_async_engine` di luar `conftest.py` berada di [test_auth07_refresh_rotation.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth07_refresh_rotation.py#L454) yang diarahkan langsung ke `isolated_auth07_db["url"]` (`db_pengaduan_aspirasi_pytest`).

### 2. Verifikasi Guard Live End-to-End
Percobaan paksa menjalankan pytest dengan `TEST_DATABASE_URL=mysql+asyncmy://root:@localhost:3306/db_pengaduan_aspirasi` langsung **diblokir sebelum menyentuh MySQL** (`exit code 1`):
```text
db_guard.TestDatabaseSafetyError: Database 'db_pengaduan_aspirasi' terlarang untuk pengujian karena merupakan database development/referensi/sistem.
```

### 3. Perbandingan Snapshot `db_pengaduan_aspirasi` & Kebersihan Infrastruktur (Sebelum vs Sesudah Full Pytest)
| Pemeriksaan | Sebelum Phase 2.0.1 | Sesudah `pytest -v` (60/60) | Status |
| :--- | :--- | :--- | :--- |
| `SHOW DATABASES LIKE 'db_pengaduan_aspirasi%'` | `['db_pengaduan_aspirasi']` | `['db_pengaduan_aspirasi']` | **BERSIH (0 DB uji tertinggal)** |
| `alembic_version` (`db_pengaduan_aspirasi`) | `47c83f604605` (`head`) | `47c83f604605` (`head`) | **IDENTIK** |
| Jumlah tabel (`db_pengaduan_aspirasi`) | `21` (20 model + `alembic_version`) | `21` | **IDENTIK** |
| Row count seluruh 21 tabel (`pengguna=3`, `kategori=6`, `profil_pengurus=2`, `roles=3`, `permissions=12`, `role_permissions=15`, `sesi_pengguna=170`, `riwayat_refresh_token=170`, lainnya `0`) | Snapshot awal tercatat | **100% Identik** (`COUNTS_IDENTICAL_TO_PRE_SNAPSHOT: True`) | **0 MUTASI DB DEV** |
| Redis DB `0` & DB `1` key count | `db0 = 0`, `db1 = 0` | `db0 = 0`, `db1 = 0` | **BERSIH (0 key tersisa)** |
| Kontrak OpenAPI live (`app.main:app`) | `10` path / `12` operasi | `10` path / `12` operasi | **TIDAK BERUBAH** |

---

## E. Test Results

**Perintah:** `.\.venv\Scripts\python.exe -m pytest -v`  
**Environment:** Python `3.12.10`, pytest `9.1.1`, MySQL `8.0.30` (isolated DB `db_pengaduan_aspirasi_pytest`), Redis `8.12.0` (isolated prefix `dpm_ums:pytest_rl:` & DB `1` pada test live Redis).

| Metrik | Jumlah |
| :--- | :---: |
| **Total Collected** | **60** (`56` eksisting + `4` regression test baru) |
| **Passed** | **60** |
| **Failed** | **0** |
| **Skipped** | **0** |
| **Errors** | **0** |
| **Warnings** | **1** *(upstream `StarletteDeprecationWarning` `httpx2` — temuan pre-existing `M-03`)* |
| **Durasi** | **32.78s** |

### Ringkasan Per File Test
| File Test | Hasil |
| :--- | :---: |
| [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py) | `11/11 PASSED` |
| [test_auth07_hardening.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth07_hardening.py) | `5/5 PASSED` |
| [test_auth07_refresh_rotation.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth07_refresh_rotation.py) | `4/4 PASSED` |
| [test_auth_login.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth_login.py) | `6/6 PASSED` |
| [test_auth_session.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth_session.py) | `5/5 PASSED` |
| [test_database_schema.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_database_schema.py) | `5/5 PASSED` |
| [test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py) *(baru)* | `4/4 PASSED` |
| [test_initial_seeding.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_initial_seeding.py) | `3/3 PASSED` |
| [test_project_foundation.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_project_foundation.py) | `6/6 PASSED` |
| [test_rbac_authorization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_rbac_authorization.py) | `6/6 PASSED` |
| [test_user_management.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_user_management.py) | `5/5 PASSED` |

---

## F. Git Change Summary

> [!NOTE]
> Tidak ada perintah Git destruktif (`git reset`, `git clean`, dll.) dan tidak ada `git commit` yang dijalankan. Perubahan pre-existing dari tahap sebelumnya tetap utuh.

### Perubahan Khusus Phase 2.0.1 (Backend)
- **File Baru (`5` file):**
  - [app/models/registry.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/registry.py)
  - [pytest.ini](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/pytest.ini)
  - [test/db_guard.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/db_guard.py)
  - [test/conftest.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/conftest.py)
  - [test/test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py)
- **File Dimodifikasi (`15` file):**
  - Fondasi ORM & config: [app/models/base.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/base.py), [app/models/__init__.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/__init__.py), [alembic/env.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/alembic/env.py), [app/main.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py), [app/core/config.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/config.py), [.env.example](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/.env.example)
  - Migrasi & deduplikasi test: [test_auth_login.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth_login.py), [test_auth_session.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth_session.py), [test_rbac_authorization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_rbac_authorization.py), [test_user_management.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_user_management.py), [test_database_schema.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_database_schema.py), [test_initial_seeding.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_initial_seeding.py), [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py), [test_auth07_refresh_rotation.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth07_refresh_rotation.py), [test_auth07_hardening.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth07_hardening.py)
- **Konfirmasi Non-Mutasi:**
  - Folder `app/db/`: **Tidak ada**.
  - Seluruh 7 berkas `app/modules/*/models.py`: **0** perubahan Phase 2.0.1.
  - `alembic/versions/*`, `docs/*`, `.env`: **0** perubahan Phase 2.0.1.
  - **Repository Frontend (`sistem-pengaduan-aspirasi-mahasiswa`):** **100% tidak tersentuh** (`FE_TOTAL=163 M=80 D=11 UNTRACKED=72` — identik dengan baseline Phase 2.0).

---

## G. Remaining Findings (Dari Phase 2.0, Di Luar Ruang Lingkup Phase 2.0.1)

| ID | Severity | Status | Keterangan & Waktu Penanganan |
| :--- | :---: | :---: | :--- |
| **`H-01`** | ~~High~~ | **RESOLVED** | Seluruh 60 test backend kini terisolasi pada `db_pengaduan_aspirasi_pytest` dengan guard 5 lapis. |
| **`H-02`** | ~~High~~ | **RESOLVED** | Circular import `app/models/__init__.py` selesai tuntas dengan `registry.py` + PEP 562 lazy export; 0 perubahan pada `app/modules/*/models.py`. |
| **`M-02`** | ~~Medium~~ | **RESOLVED** | `TEST_DATABASE_URL`, `pytest.ini`, `test/db_guard.py`, dan `test/conftest.py` telah terpusat & menghapus duplikasi di 3 suite AUTH-06/07. |
| **`H-03`** | **High (Design)** | **OPEN (Pre-Phase 2.2)** | Keputusan desain yang belum dikunci: **`OPEN-02`** (retensi `ip_pengirim_hash`), **`OPEN-03`** (daftar resmi `fakultas`/`prodi`), serta keselarasan field metadata aspirasi (`sub_kategori`, `lokasi_kejadian`, `tanggal_kejadian`, `anonim`) antara frontend vs model `Aspirasi`. *Tidak menghalangi Phase 2.1 (Modul Kategori), tetapi wajib dikunci sebelum Phase 2.2 (Pengajuan Aspirasi).* |
| **`M-01`** | Medium | **OPEN** | Working tree Git backend (`30` modified, `13` untracked) dan frontend (`163` item) belum di-commit. Disarankan membuat baseline commit bertahap oleh pemilik repo sebelum fitur bisnis baru ditambahkan. |
| **`M-03`** | Medium | **OPEN (Non-blocking)** | `requirements-lock.txt` belum tersedia dan muncul 1 peringatan upstream Starlette (`httpx2`). |
| **`M-04`** | Medium | **OPEN (Non-blocking)** | 2 item `Needs Verification` dari Phase 1.1 belum memiliki test runtime terdedikasi: (a) perilaku header `Authorization: Bearer` bersamaan dengan cookie sesi valid, dan (b) perilaku startup `APP_ENV=production` saat `REDIS_URL` kosong. |
| **`L-01`–`L-03`** | Low | **OPEN (Non-blocking)** | `L-01` (beberapa file modul bisnis masih 0 byte hingga diimplementasikan di Phase 2.1+), `L-02` (beberapa dokumen `docs/` menyebut baseline pre-2.0.1 bila tidak diperbarui opsional), `L-03` (tidak menghalangi Phase 2.1). |

---

## H. Recommendation

**Keputusan: `READY FOR PHASE 2.1` (dengan rekomendasi commit checkpoint terlebih dahulu)**

1. **Seluruh blocker teknis Phase 2.0 (`H-01`, `H-02`, `M-02`) telah 100% terselesaikan dan terverifikasi (`60/60 PASSED`, `0` mutasi DB development, `0` schema drift Alembic, `0` circular import).**
2. **Langkah Opsional Sebelum Phase 2.1:** Disarankan Anda melakukan *git checkpoint commit* atas perubahan fondasi + dokumentasi Phase 1.1 + stabilisasi Phase 2.0.1 di repository backend agar diff implementasi modul bisnis Phase 2.1 tetap bersih dan mudah ditinjau.
3. **Kesiapan Phase 2.1 (Modul Kategori):** Fondasi backend siap untuk memasuki **Phase 2.1** setelah persetujuan eksplisit Anda. Sementara itu, keputusan desain **`H-03`** (`OPEN-02`, `OPEN-03`, dan keselarasan kolom metadata `aspirasi`) dapat dikunci sebelum memasuki **Phase 2.2 (Modul Pengajuan & Pelacakan Aspirasi)**.
4. **Pekerjaan dihentikan di sini** sesuai instruksi — belum ada endpoint bisnis, modul kategori, maupun migrasi baru yang dibuat.
