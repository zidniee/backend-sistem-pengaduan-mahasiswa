# Laporan Phase 2.1 — Metadata & Categories
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

**Tanggal:** 2026-12-01  
**Status Fase:** **SELESAI & TERVERIFIKASI**  
**Batas Akhir:** Implementasi berhenti tepat pada endpoint baca kategori (`GET /api/v1/meta/categories`); belum ada fitur pengajuan aspirasi, upload lampiran, tracking tiket, ML, ataupun perubahan frontend.

---

## A. Audit Hasil

### 1. Model ORM `Kategori` & Skema Tabel MySQL
- **Model ORM ([app/modules/aspirations/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py#L78-L110)):** `Kategori(Base, TimestampMixin, SoftDeleteMixin)` memetakan tabel `kategori` dengan tepat 8 kolom: `id` (`INT UNSIGNED PK`), `nama` (`VARCHAR(100) UNIQUE`), `deskripsi` (`TEXT NULL`), `target_sla_hari` (`TINYINT UNSIGNED NOT NULL DEFAULT 7`), `is_active` (`TINYINT(1) NOT NULL DEFAULT 1`), `created_at`, `updated_at`, `deleted_at`.
- Model `Kategori` beserta relasinya (`aspirasi_list`, `rekomendasi_isu_list`) **tidak diubah sama sekali**.

### 2. Data Aktual Database & Seeder `DEFAULT_CATEGORIES`
Data aktual pada `db_pengaduan_aspirasi.kategori` identik 100% dengan `DEFAULT_CATEGORIES` pada [seed.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/seed.py#L97-L128):

| `id` | `nama` | `target_sla_hari` | `is_active` | `deleted_at` |
| :---: | :--- | :---: | :---: | :---: |
| `1` | `Fasilitas Kampus` | `5` | `1` | `NULL` |
| `2` | `Finansial & UKT` | `7` | `1` | `NULL` |
| `3` | `Akademik & KRS` | `3` | `1` | `NULL` |
| `4` | `Keamanan Kampus` | `2` | `1` | `NULL` |
| `5` | `Kebijakan Ormawa` | `5` | `1` | `NULL` |
| `6` | `Layanan Daring & SIA` | `3` | `1` | `NULL` |

### 3. Audit Pemetaan Kategori Frontend & Kontrak API
- **Internal Dashboard (`SYSTEM_CATEGORIES` di [workflow.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/utils/workflow.ts#L178-L184)):** Cocok 100% (6 kategori dan urutan identik dengan `id = 1..6`).
- **Form Publik `/aspirasi/kirim` ([page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/kirim/page.tsx#L420-L437), [pages.json](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/locales/id/pages.json#L273-L281), `CATEGORY_MAP` di [route.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/api/public/aspirations/route.ts#L9-L17)):** Menggunakan 7 indeks posisional (`0..6`) dengan 3 ketidakselarasan terhadap DB:
  1. Urutan indeks `1, 2, 5` berbeda dari `kategori.id` (`3, 2, 4`).
  2. Indeks `3` berlabel `"Birokrasi & Pelayanan Administrasi"` di form namun dipetakan ke `"Layanan Daring & SIA"` (`id=6`) di `CATEGORY_MAP[3]`.
  3. Indeks `6` berlabel `"Lainnya"` tidak memiliki padanan pada tabel `kategori`, dan oleh prototipe frontend dialihkan diam-diam ke `"Fasilitas Kampus"`.
- **Statistik Publik ([page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/statistik/page.tsx#L24-L29)):** `CATEGORY_ID_TO_LEDGER_PARAM` hanya mendefinisikan 4 slug statis (`fasilitas`, `ukt`, `akademik`, `ormawa: null`).
- **Kontrak API (`docs/api-contract.md` §5.1 & `OPEN-03`):** Endpoint `GET /api/v1/meta/categories` ditetapkan publik. Usulan awal `targetUnits` dan `campuses` pada catatan `[Planned]` tidak memiliki tabel master di database (kolom `unit_tujuan` dan `kampus` pada `aspirasi` bertipe `VARCHAR` bebas), sehingga sesuai aturan larangan data hardcoded Phase 2.1, response hanya memuat `categories` langsung dari tabel `kategori`.

---

## B. Implementasi

Seluruh implementasi ditempatkan secara modular di `app/modules/aspirations/` dan diregistrasikan ke router `/api/v1`:

| File | Status | Tanggung Jawab |
| :--- | :---: | :--- |
| [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/schemas.py) | Dimodifikasi *(dari 0 B)* | Mendefinisikan `CategoryResponse` (`id`, `nama`, `deskripsi`, `target_sla_hari`) dan `CategoryListResponse` (`categories`). |
| [repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/repository.py) | Dimodifikasi *(dari 0 B)* | `CategoryRepository.list_active(session)` — query async SQLAlchemy ke `Kategori` dengan filter `is_active IS TRUE` dan `deleted_at IS NULL`, urut `id ASC`. |
| [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/service.py) | Baru | `CategoryService.list_active_categories(session)` — orkestrasi pembacaan dari repository dan pemetaan ke `CategoryListResponse`. |
| [router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/router.py) | Dimodifikasi *(dari 0 B)* | `meta_router` (`prefix="/meta"`, tag `"Metadata"`) mengekspos `GET /meta/categories` + `router` sebagai aggregator modul tanpa akses DB/business logic langsung. |
| [__init__.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/__init__.py) | Dimodifikasi *(dari 0 B)* | PEP 562 lazy `_EXPORTS` untuk `aspirations_router`, `meta_router`, `CategoryService`, `CategoryRepository`, schema, dan seluruh simbol ORM tanpa memicu circular import. |
| [main.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py#L24-L128) | Dimodifikasi | Mendaftarkan `aspirations_router` ke `_build_api_v1_router()`. |

---

## C. API Contract

- **Method & Path:** `GET /api/v1/meta/categories`
- **Authentication:** **Publik** (tanpa cookie sesi, JWT, RBAC, maupun CSRF; CORS preflight `OPTIONS` didukung otomatis).
- **Status Code:** `200 OK` (sukses), `405 METHOD_NOT_ALLOWED` (metode selain `GET`/`OPTIONS`), `429 RATE_LIMIT_EXCEEDED`, `500 DATABASE_ERROR` / `INTERNAL_SERVER_ERROR`, `503 SERVICE_UNAVAILABLE`.
- **OpenAPI Schema:** Tag `Metadata`, operationId `list_categories_api_v1_meta_categories_get`, response model `CategoryListResponse`, error responses menggunakan `ApiErrorResponse`.
- **Contoh Response Aktual (dari MySQL `kategori`):**
```json
{
  "categories": [
    {
      "id": 1,
      "nama": "Fasilitas Kampus",
      "deskripsi": "Kerusakan fasilitas fisik, ruang kuliah, AC, proyektor, listrik, dan prasarana kampus.",
      "target_sla_hari": 5
    },
    {
      "id": 2,
      "nama": "Finansial & UKT",
      "deskripsi": "Banding UKT, cicilan pembayaran, keringanan biaya kuliah, dan informasi beasiswa.",
      "target_sla_hari": 7
    },
    {
      "id": 3,
      "nama": "Akademik & KRS",
      "deskripsi": "Kendala KRS, jadwal kuliah/ujian, transparansi penilaian, dan bimbingan akademik.",
      "target_sla_hari": 3
    },
    {
      "id": 4,
      "nama": "Keamanan Kampus",
      "deskripsi": "Keamanan lingkungan kampus, penerangan area parkir, ketertiban, dan pencegahan pelanggaran etika/PPKS.",
      "target_sla_hari": 2
    },
    {
      "id": 5,
      "nama": "Kebijakan Ormawa",
      "deskripsi": "Kebijakan organisasi kemahasiswaan, perizinan kegiatan, dan tata kelola ruang sekretariat.",
      "target_sla_hari": 5
    },
    {
      "id": 6,
      "nama": "Layanan Daring & SIA",
      "deskripsi": "Gangguan sistem informasi akademik, portal MyKRS, jaringan Wi-Fi kampus, dan layanan digital.",
      "target_sla_hari": 3
    }
  ]
}
```
- **Total Kontrak OpenAPI Saat Ini:** `11` path / `13` operasi (`12` operasi sebelumnya + `GET /api/v1/meta/categories`). Seluruh 12 operasi lama (`/health`, `/api/v1/health`, `/api/v1/auth/*`, `/api/v1/users*`) tetap 100% tidak berubah.

---

## D. Database

- **Sumber Data:** Tabel MySQL `kategori` via `CategoryRepository.list_active(db)`.
- **Filter Aktif & Soft-Delete:** `WHERE kategori.is_active IS true AND kategori.deleted_at IS NULL ORDER BY kategori.id ASC`.
- **Migrasi & Schema Drift:** **0 migration baru dibuat**; `alembic heads` dan `alembic current` tetap `47c83f604605 (head)`; `alembic check` pada DB uji terisolasi keluar dengan kode `0` (0 drift).
- **Integritas DB Development:** `db_pengaduan_aspirasi` memiliki row count **100% identik** di seluruh 21 tabel sebelum vs sesudah pengujian, **0 DB uji temporer tertinggal** (`SHOW DATABASES LIKE 'db_pengaduan_aspirasi%'` → `['db_pengaduan_aspirasi']`), dan Redis DB `0`/`1` bersih (`0` key).

---

## E. Frontend Compatibility

1. **Identitas Kategori Stabil:** Endpoint mengekspos `id` (`1..6`) yang stabil sebagai primary key FK `aspirasi.kategori_id` sehingga frontend pada fase integrasi tidak lagi bergantung pada indeks posisional dropdown (`categoryIndex`).
2. **Kesesuaian Field:**
   - `nama` cocok persis dengan `SYSTEM_CATEGORIES` dan tipe `AspirationCategoryKey` di dashboard frontend (`Fasilitas Kampus`, `Finansial & UKT`, `Akademik & KRS`, `Keamanan Kampus`, `Kebijakan Ormawa`, `Layanan Daring & SIA`).
   - `deskripsi` tersedia sebagai teks bantu pilihan pada formulir `/aspirasi/kirim`.
   - `target_sla_hari` menyediakan target SLA bawaan per kategori bagi kebutuhan tampilan & perhitungan SLA dashboard.
3. **Catatan Non-Mutasi:** Frontend (`sistem-pengaduan-aspirasi-mahasiswa`) tidak diubah pada Phase 2.1 (`FE_TOTAL=163`, identik dengan baseline). Penyesuaian dropdown form `/aspirasi/kirim` untuk memanggil `/api/v1/meta/categories` dicatat untuk tahap integrasi frontend.

---

## F. Testing

### Perintah yang Dijalankan
1. Test modul kategori: `.\.venv\Scripts\python.exe -m pytest test/test_meta_categories.py -v` → **`6 passed, 1 warning in 16.77s`**
2. Full backend suite: `.\.venv\Scripts\python.exe -m pytest -v` → **`66 passed, 1 warning in 42.68s`**

### Ringkasan Statistik Pengujian
| Kategori | Jumlah |
| :--- | :---: |
| Test Lama (Phase 2.0 + 2.0.1) | **60** |
| Test Baru (`test/test_meta_categories.py`) | **6** |
| **Total Collected** | **66** |
| **Passed** | **66** |
| **Failed / Skipped / Error** | **0 / 0 / 0** |

### Cakupan 6 Test Baru ([test_meta_categories.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_meta_categories.py))
1. `test_aspirations_module_imports_cleanly_and_registers_openapi` (`unit`) — cold subprocess imports tanpa circular import & validasi skema OpenAPI.
2. `test_meta_categories_returns_active_seeded_categories_in_stable_order` (`integration`) — validasi 6 kategori aktif terurut ID dan zero leakage kolom internal.
3. `test_meta_categories_excludes_inactive_and_soft_deleted_records` (`integration`) — memastikan kategori `is_active=False` dan/atau `deleted_at IS NOT NULL` dikecualikan.
4. `test_meta_categories_returns_empty_list_when_no_active_categories` (`integration`) — menguji `unseeded_test_db` (kosong maupun seluruh baris tersembunyi) tetap `200` `{"categories": []}`.
5. `test_meta_categories_public_access_headers_cors_and_method_guard` (`integration`) — akses tanpa auth, header keamanan/rate-limit, CORS preflight `OPTIONS`, dan penolakan `405` untuk `POST/PUT/PATCH/DELETE`.
6. `test_meta_categories_database_failure_returns_safe_500_without_leaks` (`integration`) — simulasi `OperationalError` → `500 DATABASE_ERROR` tanpa membocorkan SQL/DSN/traceback.

*(Penyesuaian minimal di test lama: menambahkan `/api/v1/meta/categories` ke `expected_paths` pada [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py#L1185-L1206) dan memperbarui jumlah path OpenAPI `10` → `11` pada [test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py#L44).)*

---

## G. Git Change Summary

> Tidak ada operasi Git destruktif dan belum ada commit yang dibuat.

### Perubahan Khusus Phase 2.1 (Backend)
- **File Baru (`2` file):**
  - [app/modules/aspirations/service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/service.py) — layanan bisnis baca kategori aktif.
  - [test/test_meta_categories.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_meta_categories.py) — 6 test unit & integrasi modul kategori.
- **File Dimodifikasi (`7` file):**
  - [app/modules/aspirations/__init__.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/__init__.py) — lazy export modul `aspirations`.
  - [app/modules/aspirations/schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/schemas.py) — `CategoryResponse` & `CategoryListResponse`.
  - [app/modules/aspirations/repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/repository.py) — `CategoryRepository.list_active()`.
  - [app/modules/aspirations/router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/router.py) — endpoint publik `GET /api/v1/meta/categories`.
  - [app/main.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py) — registrasi `aspirations_router`.
  - [test/test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py) — pembaruan `expected_paths` route inventory.
  - [test/test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py) — pembaruan jumlah path OpenAPI (`10` → `11`).
- **Tidak Tersentuh pada Phase 2.1:** `app/modules/aspirations/models.py`, `alembic/versions/*`, `app/modules/{auth,rbac,users}/*`, `.env`, `docs/*`, serta keseluruhan repository frontend.

---

## H. Remaining Findings

Temuan yang berada di luar lingkup Phase 2.1 dan perlu keputusan sebelum **Phase 2.2 (Pengajuan & Pelacakan Aspirasi)**:

1. **Ketidakselarasan Opsi Kategori Form Frontend vs Tabel `kategori` (`OPEN-02`):**
   - Form `/aspirasi/kirim` memiliki opsi indeks `6` = `"Lainnya"` yang tidak ada di DB (dialihkan diam-diam ke `Fasilitas Kampus` di Next.js) serta indeks `3` = `"Birokrasi & Pelayanan Administrasi"` yang dipetakan ke `Layanan Daring & SIA`. Perlu keputusan apakah `"Lainnya"` dihapus dari UI, ditambahkan sebagai kategori ke-7 di DB/ML, atau tetap dipetakan eksplisit ke kategori induk tertentu, dan apakah label indeks `3` diselaraskan ke `Layanan Daring & SIA`.
2. **Keputusan Metadata `targetUnits` & `campuses`:**
   - Saat ini `GET /api/v1/meta/categories` hanya mengembalikan `categories` (bersumber dari DB). Jika UI membutuhkan daftar kanonik kampus (`Kampus 1 Pabelan`, `Kampus 2 Pabelan`, `Kampus 4 Gonilan`, `Layanan Daring / SIA`), unit tujuan resmi, serta daftar fakultas/prodi (`H-03` / `OPEN-03`), perlu diputuskan pada Phase 2.2 apakah sumbernya disimpan di tabel DB baru, kolom tambahan, atau konfigurasi domain yang disepakati.
3. **Keputusan Desain `H-03` Lainnya Sebelum Phase 2.2:**
   - Kebijakan retensi/pelacakan `ip_pengirim_hash`, anti-spam survei anonim (`OPEN-04`), dan keselarasan field opsional form frontend vs kolom tabel `aspirasi`.
4. **Temuan Non-Blocking Eksisting:**
   - `M-01` (perubahan backend & frontend belum di-commit di Git), `M-03` (`requirements-lock.txt` belum ada & peringatan `StarletteDeprecationWarning: httpx2`), `M-04` (2 item `Needs Verification` runtime Auth/Redis prod), serta pembaruan `docs/api-contract.md` & `docs/PRD.md` bila ingin menaikkan status `GET /api/v1/meta/categories` dari `[Planned]` → `[Implemented]`.

---

## I. Recommendation

**Keputusan: `PHASE 2.1 COMPLETE — SIAP MENUJU PERENCANAAN PHASE 2.2`**

- Endpoint `GET /api/v1/meta/categories` telah terimplementasi bersih mengikuti arsitektur Modular Monolith, membaca data aktual MySQL secara aman, terdokumentasi di OpenAPI `3.1.0`, teruji dengan `66/66 PASSED` pada DB testing terisolasi, dan menjaga integritas 100% fondasi serta DB development.
- **Pekerjaan dihentikan di sini sesuai instruksi.** Langkah yang disarankan sebelum memasuki **Phase 2.2** adalah:
  1. *(Opsional)* Commit checkpoint perubahan Phase 2.0 + 2.0.1 + 2.1 di Git.
  2. Mengunci keputusan **`OPEN-02`**, **`OPEN-03`**, **`OPEN-04`**, status opsi `"Lainnya"` / `"Birokrasi & Pelayanan Administrasi"`, serta kebutuhan metadata kampus/fakultas/prodi/unit tujuan sebelum memulai **Phase 2.2 (Public Aspirations Intake & Tracking)**.
