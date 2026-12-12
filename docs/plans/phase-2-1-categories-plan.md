# Implementation Plan — Phase 2.1: Metadata & Categories
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

---

## Goal Description

Mengimplementasikan endpoint bisnis pertama setelah stabilisasi fondasi:

- **`GET /api/v1/meta/categories`** — endpoint metadata publik yang membaca daftar kategori aspirasi aktif (non-deleted) secara langsung dari tabel MySQL `kategori` melalui arsitektur Modular Monolith pada `app/modules/aspirations/`.

Ruang lingkup tetap ketat sesuai aturan wajib Phase 2.1:
- **Tanpa** perubahan model ORM `Kategori`, **tanpa** migrasi Alembic baru, **tanpa** CRUD kategori, **tanpa** data kategori hardcoded, **tanpa** perubahan Auth/RBAC/Users, **tanpa** perubahan kontrak 12 endpoint aktif sebelumnya, **tanpa** perubahan frontend, dan **berhenti sebelum Phase 2.2**.

---

## Ringkasan Audit Read-Only (Tahap A)

### 1. Model ORM `Kategori`, Seeder, dan Data Aktual MySQL
- **Model ORM ([models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py#L78-L110)):** `class Kategori(Base, TimestampMixin, SoftDeleteMixin)` memetakan tabel `kategori` dengan 8 kolom aktual: `id` (`INT UNSIGNED PK`), `nama` (`VARCHAR(100) UNIQUE`), `deskripsi` (`TEXT NULL`), `target_sla_hari` (`TINYINT UNSIGNED NOT NULL DEFAULT 7`), `is_active` (`TINYINT(1) NOT NULL DEFAULT 1`), `created_at`, `updated_at`, `deleted_at`.
- **Data Aktual `db_pengaduan_aspirasi.kategori` & `DEFAULT_CATEGORIES` ([seed.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/seed.py#L97-L128)):** Identik 100% (6 baris aktif, semua `is_active = 1`, `deleted_at = NULL`):

| `id` | `nama` | `target_sla_hari` | `is_active` | `deleted_at` |
| :---: | :--- | :---: | :---: | :---: |
| `1` | `Fasilitas Kampus` | `5` | `1` | `NULL` |
| `2` | `Finansial & UKT` | `7` | `1` | `NULL` |
| `3` | `Akademik & KRS` | `3` | `1` | `NULL` |
| `4` | `Keamanan Kampus` | `2` | `1` | `NULL` |
| `5` | `Kebijakan Ormawa` | `5` | `1` | `NULL` |
| `6` | `Layanan Daring & SIA` | `3` | `1` | `NULL` |

### 2. Audit Konsumen & Pemetaan Kategori Frontend
Pemeriksaan pada repository frontend (`sistem-pengaduan-aspirasi-mahasiswa`) menemukan **3 representasi kategori berbeda**:

1. **Dashboard Internal (`SYSTEM_CATEGORIES` di [workflow.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/utils/workflow.ts#L178-L184)):**
   - Memuat tepat **6 nilai** yang 100% cocok (nama & urutan) dengan `kategori.nama` pada `id = 1..6`.
2. **Form Publik `/aspirasi/kirim` ([page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/kirim/page.tsx#L420-L437), [pages.json](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/locales/id/pages.json#L273-L281), dan `CATEGORY_MAP` di [route.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/api/public/aspirations/route.ts#L9-L17)):**
   - Saat ini mengirim indeks dropdown posisional `categoryIndex` (`0..6`, **7 opsi**), bukan ID stabil database.
   - **Ditemukan 3 ketidakselarasan nyata:**

| `categoryIndex` (Form) | Label Form (`locales/id/pages.json`) | Mapping `CATEGORY_MAP.key` (`route.ts`) | Padanan Stabil DB (`kategori.id` & `nama`) | Temuan |
| :---: | :--- | :--- | :--- | :--- |
| `0` | `Fasilitas & Sarana Kampus` | `Fasilitas Kampus` | `id=1` (`Fasilitas Kampus`) | Label UI lebih panjang, padanan stabil `id=1`. |
| `1` | `Akademik, Kurikulum & Jadwal KRS` | `Akademik & KRS` | `id=3` (`Akademik & KRS`) | **Urutan berbeda** (`index 1` vs DB `id=3`). |
| `2` | `Penyesuaian UKT & Bantuan Keuangan` | `Finansial & UKT` | `id=2` (`Finansial & UKT`) | **Urutan berbeda** (`index 2` vs DB `id=2`). |
| `3` | `Birokrasi & Pelayanan Administrasi` | `Layanan Daring & SIA` | `id=6` (`Layanan Daring & SIA`) | **Ketidakselarasan semantik:** label form menyebut *Birokrasi & Pelayanan Administrasi*, sementara `CATEGORY_MAP[3]` memetakan ke `Layanan Daring & SIA`. |
| `4` | `Kegiatan Organisasi Mahasiswa (Ormawa)` | `Kebijakan Ormawa` | `id=5` (`Kebijakan Ormawa`) | Label UI berbeda redaksi, padanan stabil `id=5`. |
| `5` | `Keamanan & Ketertiban Kampus` | `Keamanan Kampus` | `id=4` (`Keamanan Kampus`) | **Urutan berbeda** (`index 5` vs DB `id=4`). |
| `6` | `Lainnya` | `Fasilitas Kampus` *(fallback!)* | **Tidak ada padanan di DB** | **TEMUAN:** Tidak ada kategori `"Lainnya"` di tabel `kategori`; prototipe frontend secara diam-diam mengalihkannya ke `"Fasilitas Kampus"`. |

3. **Halaman Statistik Publik ([page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/statistik/page.tsx#L24-L29)):**
   - `CATEGORY_ID_TO_LEDGER_PARAM` hanya memiliki 4 slug statis (`fasilitas`, `ukt`, `akademik`, `ormawa -> null`) dan belum mencakup `Keamanan Kampus` serta `Layanan Daring & SIA`.

### 3. Implikasi terhadap Kontrak API & Test Eksisting
- **Struktur Modul `app/modules/aspirations/` Saat Ini:** `__init__.py` (0 B), `models.py` (13.136 B), `repository.py` (0 B), `router.py` (0 B), `schemas.py` (0 B); `service.py` belum ada.
- **Test Inventory Route Eksisting:** [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py#L1185-L1198) dan [test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py#L44) mengunci exact set `10` path OpenAPI (`12` operasi). Keduanya perlu diperbarui untuk mengakui `/api/v1/meta/categories` sebagai path resmi ke-11 (`13` operasi) tanpa mengurangi satu pun assertion keamanan.

---

## User Review Required

> [!IMPORTANT]
> **Keputusan Desain 1 — Bentuk Payload `GET /api/v1/meta/categories` (Zero Field Hardcoded)**
>
> Pada catatan `[Planned]` di [api-contract.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/api-contract.md#L639), sempat diusulkan `categories`, `targetUnits`, dan `campuses`. Namun:
> 1. Tabel master `target_units` dan `campuses` **tidak ada di database MySQL** (kolom `unit_tujuan` dan `kampus` pada `aspirasi` bertipe `VARCHAR` bebas).
> 2. Aturan Phase 2.1 secara tegas melarang data hardcoded maupun penambahan field yang belum memiliki sumber data.
>
> Oleh karena itu, endpoint direncanakan mengembalikan **payload domain langsung** (selaras dengan keputusan `OPEN-03` dan seluruh 12 endpoint aktif) yang 100% bersumber dari tabel `kategori`:
> ```json
> {
>   "categories": [
>     {
>       "id": 1,
>       "nama": "Fasilitas Kampus",
>       "deskripsi": "Kerusakan fasilitas fisik, ruang kuliah, AC, proyektor, listrik, dan prasarana kampus.",
>       "target_sla_hari": 5
>     }
>   ]
> }
> ```
> - Menggunakan `snake_case` konsisten dengan seluruh response aktif backend (`AuthUserResponse`, `ManagedUserResponse`).
> - Menggunakan kunci objek root `"categories"` (bukan array polos) agar tetap *forward-compatible* apabila metadata master tambahan yang bersumber dari DB diperkenalkan di fase mendatang.
> - Tidak menyertakan kolom internal audit (`created_at`, `updated_at`, `deleted_at`) maupun flag redundan `is_active` (seluruh item yang dikembalikan dijamin aktif dan tidak soft-deleted).

> [!WARNING]
> **Keputusan Desain 2 — Opsi `"Lainnya"` & Label Indeks `3` di Frontend (Dicatat, Tidak Dimutasi)**
>
> Sesuai aturan wajib Phase 2.1, kami **tidak** menambahkan baris `"Lainnya"` ke tabel `kategori`, **tidak** mengubah 6 baris seeder aktual, dan **tidak** mengubah kode frontend. Temuan ketidakselarasan `CATEGORY_MAP` (indeks `3` dan indeks `6` `"Lainnya"`) akan dilaporkan di Bagian H laporan akhir untuk diputuskan sebelum integrasi form `/aspirasi/kirim` pada Phase 2.2+.

> [!NOTE]
> **Keputusan Desain 3 — Penyesuaian Route Inventory Assertion pada 2 File Test**
>
> Menambahkan `"/api/v1/meta/categories"` ke `expected_paths` pada [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py#L1185-L1198) (disertai validasi eksplisit bahwa route tersebut khusus `GET` publik) dan memperbarui jumlah path pada [test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py#L44) dari `10` → `11`. Seluruh assertion keamanan Auth, RBAC, CSRF, dan User Management tetap 100% utuh.

---

## Proposed Changes

### Arsitektur Modular (`app/modules/aspirations/`)

```mermaid
flowchart LR
    Main["app/main.py (_build_api_v1_router)"] --> Init["app/modules/aspirations/__init__.py (PEP 562 lazy exports)"]
    Init --> Router["app/modules/aspirations/router.py (meta_router: GET /meta/categories)"]
    Router --> Service["app/modules/aspirations/service.py (CategoryService)"]
    Router --> Schemas["app/modules/aspirations/schemas.py (CategoryResponse, CategoryListResponse)"]
    Service --> Repo["app/modules/aspirations/repository.py (CategoryRepository)"]
    Service --> Schemas
    Repo --> Models["app/modules/aspirations/models.py (Kategori — TIDAK DIUBAH)"]
```

- **Router** tidak menyentuh `AsyncSession` secara langsung untuk query dan tidak memuat business logic; hanya menerima `db: DatabaseSession` dan mendelegasikan ke `CategoryService.list_active_categories(db)`.
- **`__init__.py`** memakai pola PEP 562 lazy `_EXPORTS` + `__getattr__` (identik dengan [app/modules/users/__init__.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/__init__.py)) sehingga impor `from app.modules.aspirations.models import Kategori` tidak pernah memuat `router`/`service`/`repository` secara eager → **0 circular import**.

---

### Component 1 — Modul `app/modules/aspirations/` (Metadata & Categories)

#### [MODIFY] [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/schemas.py)
Mengisi file kosong (0 B) dengan schema Pydantic v2 yang memetakan tepat kolom aktual model `Kategori`:
```python
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class CategoryResponse(BaseModel):
    """Public metadata representation of an active aspiration category."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., ge=1, description="ID stabil kategori dari tabel master kategori")
    nama: str = Field(..., description="Nama kanonik kategori aspirasi")
    deskripsi: Optional[str] = Field(
        default=None,
        description="Penjelasan cakupan kategori aspirasi",
    )
    target_sla_hari: int = Field(
        ...,
        ge=1,
        description="Target SLA penanganan default dalam satuan hari",
    )


class CategoryListResponse(BaseModel):
    """Direct domain payload for GET /api/v1/meta/categories."""

    categories: List[CategoryResponse] = Field(
        default_factory=list,
        description="Daftar kategori aspirasi aktif terurut berdasarkan ID",
    )
```

#### [MODIFY] [repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/repository.py)
Mengisi file kosong (0 B) dengan `CategoryRepository`:
```python
from typing import List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.aspirations.models import Kategori


class CategoryRepository:
    """Data access helpers for aspiration category master metadata."""

    @staticmethod
    async def list_active(session: AsyncSession) -> List[Kategori]:
        """Return all active, non-soft-deleted categories ordered deterministically by ID."""
        stmt = (
            select(Kategori)
            .where(
                Kategori.is_active.is_(True),
                Kategori.deleted_at.is_(None),
            )
            .order_by(Kategori.id.asc())
        )
        return list((await session.execute(stmt)).scalars().all())
```

#### [NEW] [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/service.py)
Lapisan service tipis dan konsisten dengan pola `AuthService` / `UserManagementService`:
```python
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.aspirations.repository import CategoryRepository
from app.modules.aspirations.schemas import CategoryListResponse, CategoryResponse


class CategoryService:
    """Business service for public aspiration metadata queries."""

    @staticmethod
    async def list_active_categories(session: AsyncSession) -> CategoryListResponse:
        """Fetch active non-deleted categories from MySQL and map to response schema."""
        records = await CategoryRepository.list_active(session)
        return CategoryListResponse(
            categories=[CategoryResponse.model_validate(record) for record in records]
        )
```

#### [MODIFY] [router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/router.py)
Mengisi file kosong (0 B) dengan `meta_router` dan aggregator `router` milik modul `aspirations`:
- Endpoint: `GET /meta/categories` (ter-mount di bawah prefix `/api/v1` → **`GET /api/v1/meta/categories`**).
- Autentikasi: **Publik** (tanpa `CurrentUser`, tanpa RBAC, tanpa CSRF karena read-only `GET`).
- Dokumentasi OpenAPI: `tags=["Metadata"]`, `summary`, `description`, `response_model=CategoryListResponse`, `status_code=200`, serta spesifikasi error `responses={429, 500, 503}` menggunakan `ApiErrorResponse` dari `app.core.response`.
- Global exception handler di [exceptions.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/exceptions.py#L317-L345) otomatis menerjemahkan kegagalan `SQLAlchemyError` menjadi `500 DATABASE_ERROR` (`{ error, code, details: null }`) tanpa membocorkan detail internal.

#### [MODIFY] [\_\_init\_\_.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/__init__.py)
Menerapkan PEP 562 lazy `_EXPORTS` + `__getattr__` (mengikuti [app/modules/users/__init__.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/__init__.py)) untuk mengekspor:
- `aspirations_router` (`router`), `meta_router`
- `CategoryRepository`, `CategoryService`, `CategoryResponse`, `CategoryListResponse`
- Simbol model (`Kategori`, `Aspirasi`, `Lampiran`, `SurveiKepuasan`, dan 5 enum domain)

---

### Component 2 — Integrasi Router di `app/main.py`

#### [MODIFY] [main.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py)
- Mengimpor `from app.modules.aspirations import aspirations_router`.
- Mendaftarkan `api_router.include_router(aspirations_router)` di dalam `_build_api_v1_router()` (baris 122–127) tanpa mengubah urutan middleware, exception handler, maupun router eksisting (`v1_health_router`, `auth_router`, `users_router`).

---

### Component 3 — Automated Testing & Regresi

#### [NEW] [test_meta_categories.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_meta_categories.py)
Menggunakan fixture terisolasi (`isolated_test_db`, `seeded_test_db`, `unseeded_test_db`) dari [test/conftest.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/conftest.py) (0 koneksi ke `db_pengaduan_aspirasi`). Mencakup 6 skenario komprehensif:

1. **`test_meta_categories_returns_active_seeded_categories_in_stable_order` (`integration`):**
   - Memverifikasi `GET /api/v1/meta/categories` tanpa cookie/auth mengembalikan HTTP `200`, `Content-Type: application/json`, dan tepat 6 kategori aktif terurut `id` menaik (`1..6`) yang cocok 100% dengan tabel `kategori` di DB testing.
   - Memverifikasi setiap item hanya memuat tepat 4 field (`{"id", "nama", "deskripsi", "target_sla_hari"}`) dengan tipe data valid dan tanpa membocorkan kolom internal (`deleted_at`, `created_at`, `updated_at`, `is_active`).
2. **`test_meta_categories_excludes_inactive_and_soft_deleted_records` (`integration`):**
   - Menambahkan/memutasi baris di DB testing terisolasi untuk 3 kondisi pengecualian:
     - `is_active = False, deleted_at = None` (nonaktif)
     - `is_active = True, deleted_at = NOW()` (soft-deleted meski `is_active=True`)
     - `is_active = False, deleted_at = NOW()` (nonaktif + soft-deleted)
   - Memverifikasi hanya kategori yang `is_active = True AND deleted_at IS NULL` yang dikembalikan (lalu memulihkan state agar tidak mencemari test lain).
3. **`test_meta_categories_returns_empty_list_when_no_active_categories` (`integration`):**
   - Menggunakan `unseeded_test_db` (tabel `kategori` kosong) → memverifikasi `GET /api/v1/meta/categories` mengembalikan `200` dengan `{"categories": []}`.
   - Juga memverifikasi saat ada baris tetapi semuanya `is_active = False` atau `deleted_at IS NOT NULL` tetap mengembalikan `{"categories": []}`.
4. **`test_meta_categories_public_access_headers_cors_and_method_guard` (`integration`):**
   - Akses publik tanpa cookie/CSRF mengembalikan `200`, header keamanan standar (`X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`), header rate-limit (`X-RateLimit-*`), dan CORS preflight `OPTIONS` sukses.
   - Metode non-GET (`POST`, `PUT`, `PATCH`, `DELETE`) ditolak dengan `405 METHOD_NOT_ALLOWED` dalam format `{ error, code, details }` (konfirmasi tidak ada CRUD).
5. **`test_meta_categories_database_failure_returns_safe_500_without_leaks` (`integration`):**
   - Mensimulasikan `OperationalError("SELECT * FROM kategori", {}, Exception("mysql://root:supersecret@localhost:3306/db_pengaduan_aspirasi"))` pada `CategoryRepository.list_active` via `monkeypatch`.
   - Memverifikasi HTTP `500`, `code == "DATABASE_ERROR"`, `details is None`, dan **tidak ada kebocoran** `"mysql://"`, `"supersecret"`, `"SELECT"`, `"kategori"`, atau `"Traceback"` di response body.
6. **`test_aspirations_module_imports_cleanly_and_registers_openapi` (`unit`):**
   - Memverifikasi pada subprocess Python bersih bahwa `app.modules.aspirations`, `app.modules.aspirations.models`, `app.modules.aspirations.repository`, `app.modules.aspirations.service`, `app.modules.aspirations.router`, dan `app.main:app` dapat diimpor mandiri tanpa circular import, serta skema OpenAPI mendokumentasikan `GET /api/v1/meta/categories` dengan tag `Metadata` dan schema `CategoryListResponse`.

#### [MODIFY] [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py) & [test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py)
- Menambahkan `"/api/v1/meta/categories"` pada `expected_paths` di `test_auth06_security_route_inventory_log_redaction_and_rate_limit_spoof` (serta memastikan hanya method `GET` yang terdaftar pada path tersebut).
- Memperbarui assertion jumlah path OpenAPI di `test_standalone_model_and_policy_imports_have_no_circular_import` dari `10` menjadi `11`.

---

## Verification Plan

### Automated Tests
1. Jalankan khusus suite modul kategori:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest test/test_meta_categories.py -v
   ```
2. Jalankan seluruh test suite backend (target: **`66 passed, 0 failed, 0 skipped, 0 errors`** — 60 test sebelumnya + 6 test baru):
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```

### Structural, Schema & Safety Checks
1. **Alembic Drift & Migration Check:**
   - Memastikan `alembic check` pada DB testing terisolasi keluar dengan kode `0` dan `alembic heads` / `alembic current` tetap `47c83f604605 (head)` (0 migrasi baru).
2. **OpenAPI Verification:**
   - Memverifikasi `app.main:app.openapi()` memuat tepat `11` path / `13` operasi aktif (`GET /api/v1/meta/categories` + 12 operasi aktif sebelumnya tetap utuh).
3. **Database Safety & Hygiene Verification:**
   - Memverifikasi `db_pengaduan_aspirasi` memiliki row count identik pada seluruh 21 tabel sebelum & sesudah pengujian, `0` DB testing temporer tertinggal, dan `0` key tersisa di Redis DB `0`/`1`.
4. **Git Hygiene Check:**
   - Memverifikasi `git status` & `git diff` backend (0 perubahan pada `models.py`, `alembic/versions/*`, `app/modules/auth/*`, `app/modules/rbac/*`, `app/modules/users/*`, `.env`) dan `git status` frontend (0 perubahan).
5. **Laporan Akhir Phase 2.1 (Bagian A–I):**
   - Menyajikan laporan terstruktur Bagian A s.d. I lalu **berhenti menunggu persetujuan sebelum Phase 2.2**.
