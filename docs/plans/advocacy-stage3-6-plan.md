# Implementation Plan — Advocacy Management DPM UMS (Tahap 3–6: Lanjutan dari Tahap 2)

> **Status saat ini:** **Tahap 2 (Audiensi Management)** sudah selesai terimplementasi di working tree ([router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/advocacy/router.py), [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/advocacy/schemas.py), [repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/advocacy/repository.py), [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/advocacy/service.py), dan [test_advocacy_audiences.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_advocacy_audiences.py)).
> Rencana ini melanjutkan perjalanan dari titik aktual tersebut ke **Tahap 3 (Rekomendasi Isu & Pemetaan Isu)**, **Tahap 4 (Agenda Parlemen)**, **Tahap 5 (Pengujian & Regresi Penuh)**, dan **Tahap 6 (Sinkronisasi Dokumentasi)**.

---

## Goal Description

Melengkapi modul `app/modules/advocacy/` di atas fondasi Tahap 2 yang sudah berjalan agar seluruh domain advokasi Komisi I DPM UMS tersedia penuh melalui FastAPI tanpa menambah migrasi database baru (`zero schema migration`):
1. **Tahap 3 — Manajemen Rekomendasi Isu (`rekomendasi_isu`) & Pemetaan Isu Bebas PII:** CRUD lengkap Bank Isu strategis plus endpoint analisis klaster/agregasi isu yang memanggil kembali query `ReportsRepository` / `ReportsService` (`ReportType.PEMETAAN_ISU`) dan menyertakan ringkasan status rekomendasi tanpa duplikasi logika analytics.
2. **Tahap 4 — Manajemen Agenda Parlemen (`agenda_parlemen`):** CRUD lengkap agenda parlemen dengan validasi sinkron `waktu_label` / `waktu_mulai < waktu_selesai`, filter periode UTC (`DashboardService._parse_period` / `WorkflowService._parse_date_range`), dan keterhubungan langsung ke `GET /api/v1/dashboard/summary` (`agenda_mendatang`) serta `GET /api/v1/dashboard/reports/aktivitas-advokasi/preview`.
3. **Tahap 5 & 6 — Pengujian Integrasi, Regresi, dan Sinkronisasi Dokumentasi Resmi.**

### Verifikasi Baseline Aktual di Workspace
- **Komponen yang sudah berjalan (`[Implemented — Tahap 2]`):**
  - `GET /api/v1/dashboard/audiences`, `GET /api/v1/dashboard/audiences/{audience_id}`, `POST /api/v1/dashboard/audiences`, `PATCH /api/v1/dashboard/audiences/{audience_id}`, `DELETE /api/v1/dashboard/audiences/{audience_id}`.
  - OpenAPI saat ini memiliki **`47` path unik** (`45` baseline Dashboard/Reports + `2` path Audiensi).
  - Alembic pada revisi tunggal **`1a2b3c4d5e08` (head)**; seluruh 5 tabel advokasi (`audiensi`, `audiensi_aspirasi`, `rekomendasi_isu`, `riwayat_ekspor`, `agenda_parlemen`) sudah tersedia pada `app/modules/advocacy/models.py`.
  - Permission **`PermissionCode.ADVOCACY_MANAGE` (`"advocacy.manage"`)** sudah aktif dan dipetakan ke `koordinator` melalui `AdvocacyManageAuth` (`app/modules/advocacy/dependencies.py`) + `CsrfProtection`.
- **Catatan Koreksi Angka Path OpenAPI pada Rencana Awal:**
  Penambahan Tahap 3 (`issues`: `3` path) dan Tahap 4 (`agendas`: `2` path) di atas `47` path aktual akan menghasilkan tepat **`52` path unik** di OpenAPI (`45` pre-advocacy + `2` audiences + `3` issues + `2` agendas = `52` unique paths; dihitung per URL path, bukan jumlah method HTTP).

---

## User Review Required

> [!IMPORTANT]
> **Keputusan Desain yang Sudah Diterapkan di Tahap 2 & Dikonfirmasi untuk Tahap 3–4:**
> 1. **Validasi `unit_tujuan` pada `RekomendasiIsu`:** Mengikuti Tahap 2 (`Audiensi`), `unit_tujuan` divalidasi ketat terhadap `CANONICAL_TARGET_UNIT_SET` (13 unit resmi UMS) menggunakan `AdvocacyService._validate_target_unit()` (mengembalikan `400 INVALID_TARGET_UNIT`), sehingga klaster `RekomendasiIsu` selalu cocok 100% dengan agregasi `aspirasi.unit_tujuan` pada laporan `pemetaan-isu`.
> 2. **Sinkronisasi Waktu pada `AgendaParlemen`:** Menggunakan kembali `AdvocacyService.resolve_waktu_label()` (menerima `waktu_label` **atau** pasangan `waktu_mulai < waktu_selesai` yang diformat `"HH:MM - HH:MM WIB"`, menolak `400 INVALID_TIME_INPUT` / `INVALID_TIME_RANGE`) tanpa mengubah struktur kolom DB `agenda_parlemen` (`tanggal: Date`, `waktu_label: VARCHAR(50)`).
> 3. **Pemisahan & Kompatibilitas Endpoint Isu (`GET /dashboard/issues` vs `/issues/mapping`):**
>    - `GET /api/v1/dashboard/issues/mapping` (didaftarkan **sebelum** `/issues/{issue_id}`): endpoint khusus analisis Pemetaan Isu bebas PII (memakai ulang `ReportsService.resolve_context(ReportType.PEMETAAN_ISU)` + `ReportsRepository.get_pemetaan_isu_metrics()` + `get_pemetaan_isu_charts()` + ringkasan status `RekomendasiIsu` + klaster domain `(kategori_id, unit_tujuan, urgensi)`).
>    - `GET /api/v1/dashboard/issues`: daftar CRUD terpaginasi `rekomendasi_isu` dengan opsional `include_mapping: bool = True` yang menyematkan `mapping_summary` ringkas agar kompatibel baik dengan modul CRUD maupun kontrak `docs/api-contract.md`.
> 4. **Cakupan Publik `agenda_parlemen`:** Sesuai batas rencana awal, **tidak** membuka endpoint publik `/api/v1/agendas` (tetap `[Planned]` / `OPEN-05`); manajemen `AgendaParlemen` ditempatkan eksklusif pada `/api/v1/dashboard/agendas*` di balik `advocacy.manage` + `require_csrf`.

---

## Proposed Changes

### 1. Schemas (`app/modules/advocacy/schemas.py`)

#### [MODIFY] [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/advocacy/schemas.py)
Menambahkan DTO Pydantic v2 `snake_case` tanpa menghapus/mengubah kontrak Tahap 2 (`Audiensi`):
- **Rekomendasi Isu (`RekomendasiIsu`):**
  - `IssueCategorySummary`, `IssueAuthorSummary` (`id`, `nama`, `role`)
  - `IssueItem` (`id`, `kode`, `judul`, `kategori`, `cakupan_kampus`, `unit_tujuan`, `urgensi`, `status`, `isi_rekomendasi`, `dibuat_oleh`, `created_at`, `updated_at`)
  - `IssueCreateRequest` (`kode?: str <= 30`, `judul` min 3 max 255, `kategori_id >= 1`, `cakupan_kampus` min 2 max 150, `unit_tujuan`, `urgensi = UrgensiAspirasi.SEDANG`, `status = StatusRekomendasiIsu.KAJIAN`, `isi_rekomendasi` min 10)
  - `IssueUpdateRequest` (parsial untuk semua field kecuali `id`)
  - `IssueMappingSummary` (`total_isu`, `tinggi_kritis`, `total_rekomendasi`, `dominant_category_name`, `dominant_category_count`, `dominant_unit_name`, `dominant_unit_count`, `recommendations_by_status: Dict[str, int]`)
  - `IssueListResponse` (`items: List[IssueItem]`, `pagination: PaginationMeta`, `mapping_summary: Optional[IssueMappingSummary] = None`)
  - `IssueMutationResponse` (`message: str`, `issue: IssueItem`)
- **Pemetaan Isu Bebas PII (`GET /api/v1/dashboard/issues/mapping`):**
  - `IssueClusterItem` (`kategori_id`, `kategori_nama`, `unit_tujuan`, `urgensi`, `jumlah_aspirasi`, `rekomendasi_terkait: List[IssueClusterRecommendationRef]`)
  - `IssueMappingResponse` (`generated_at`, `filters_applied`, `summary: IssueMappingSummary`, `distributions` dari `ReportsRepository.get_pemetaan_isu_charts`, `clusters: List[IssueClusterItem]`, `privacy_mode = "standar-kelembagaan"`)
- **Agenda Parlemen (`AgendaParlemen`):**
  - `AgendaItem` (`id`, `judul`, `jenis`, `tanggal`, `waktu_label`, `lokasi`, `penyelenggara`, `status`, `created_at`, `updated_at`)
  - `AgendaCreateRequest` (`judul`, `jenis`, `tanggal`, `waktu_label?`, `waktu_mulai?`, `waktu_selesai?`, `lokasi?`, `penyelenggara?`, `status = StatusAgendaParlemen.TERJADWAL`)
  - `AgendaUpdateRequest` (parsial dengan semantic `model_fields_set`)
  - `AgendaListResponse` (`items: List[AgendaItem]`, `pagination: PaginationMeta`)
  - `AgendaMutationResponse` (`message: str`, `agenda: AgendaItem`)

---

### 2. Repository (`app/modules/advocacy/repository.py`)

#### [MODIFY] [repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/advocacy/repository.py)
Menambahkan query SQLAlchemy Async terparameter (`deleted_at IS NULL`, `selectinload`, zero N+1):
- **Issues (`rekomendasi_isu`):**
  - `list_issues(...)`: filter `search` (`kode`/`judul`/`isi_rekomendasi`/`cakupan_kampus`), `kategori_id`, `urgensi`, `unit_tujuan`, `cakupan_kampus` (`ilike`), dan `status`; `selectinload(RekomendasiIsu.kategori, RekomendasiIsu.dibuat_oleh)`; urutan `created_at.desc(), id.desc()`.
  - `get_issue_by_id(session, issue_id)`: `selectinload` kategori & pembuat, `deleted_at IS NULL`.
  - `get_issue_by_code_any_state(session, kode)`: cek keunikan `uq_rekomendasi_kode` termasuk baris terhapus lunak agar mendeteksi konflik sebelum flush (`409 DUPLICATE_ISSUE_CODE`).
  - `get_active_category_by_id(session, category_id)`: cek `Kategori.is_active.is_(True)` dan `Kategori.deleted_at.is_(None)`.
  - `get_recommendation_status_counts(...)`: agregasi `GROUP BY RekomendasiIsu.status`.
  - `get_issue_domain_clusters(...)`: `GROUP BY (Aspirasi.kategori_id, Kategori.nama, Aspirasi.unit_tujuan, Aspirasi.urgensi)` bebas PII dan dipasangkan ke rekomendasi aktif berklaster sama `(kategori_id, unit_tujuan, urgensi)`.
  - `create_issue`, `mark_issue_soft_deleted`.
- **Agendas (`agenda_parlemen`):**
  - `list_agendas(...)`: filter `search` (`judul`/`jenis`/`lokasi`/`penyelenggara`), `jenis`, `status`, dan `date_from`/`date_to` (atau `period` UTC); urutan `tanggal.asc(), id.asc()` untuk jadwal mendatang/teratur (atau `tanggal.desc(), id.desc()` konsisten — akan mengikuti konvensi daftar manajemen `tanggal.desc(), id.desc()`, sementara widget `summary` di `DashboardRepository` tetap `tanggal.asc()`).
  - `get_agenda_by_id`, `create_agenda`, `mark_agenda_soft_deleted`.

---

### 3. Service Layer (`app/modules/advocacy/service.py`)

#### [MODIFY] [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/advocacy/service.py)
Memperluas `AdvocacyService` dengan:
- **Issue Bank CRUD:**
  - Validasi `kategori_id` aktif (`404 CATEGORY_NOT_FOUND`), `unit_tujuan` terhadap `CANONICAL_TARGET_UNIT_SET` (`400 INVALID_TARGET_UNIT`), dan enum `UrgensiAspirasi`/`StatusRekomendasiIsu`.
  - Generasi kode unik otomatis `ISU-YYYY-XXXXXX` jika `kode` tidak dikirim, plus validasi keunikan `kode` (`409 DUPLICATE_ISSUE_CODE` via lookup maupun tangkapan `IntegrityError`).
  - Pencatatan `dibuat_oleh_id = int(actor_ctx.user.id)` dan perlindungan soft delete (`404 ISSUE_NOT_FOUND` pasca delete).
- **Issue Mapping Analytics (`get_issue_mapping`):**
  - Memanggil ulang `ReportsService.resolve_context(report_type=ReportType.PEMETAAN_ISU, ...)` serta `ReportsRepository.get_pemetaan_isu_metrics()` dan `get_pemetaan_isu_charts()` tanpa menggandakan query analytics, ditambah `recommendations_by_status` & `clusters` bebas PII.
- **Parliament Agenda CRUD:**
  - Validasi `period` (`DashboardService._parse_period`) vs `date_from`/`date_to` (`WorkflowService._parse_date_range`), menolak penggabungan `period != all` dengan `date_from`/`date_to` (`400 INVALID_FILTER_COMBINATION`).
  - Validasi waktu melalui `AdvocacyService.resolve_waktu_label(...)`.
  - Penanganan soft delete (`404 AGENDA_NOT_FOUND`).

---

### 4. Router (`app/modules/advocacy/router.py`) & Exports (`__init__.py`)

#### [MODIFY] [router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/advocacy/router.py)
Menambahkan `issues_router` (`/dashboard/issues`, tag `Advocacy — Bank Isu`) dan `agendas_router` (`/dashboard/agendas`, tag `Advocacy — Agenda Parlemen`), semua memakai `AdvocacyManageAuth` dan `CsrfProtection` pada `POST`/`PATCH`/`DELETE`:
- `GET /api/v1/dashboard/issues`
- `GET /api/v1/dashboard/issues/mapping` *(didaftarkan tepat sebelum `/{issue_id}`)*
- `GET /api/v1/dashboard/issues/{issue_id}`
- `POST /api/v1/dashboard/issues` (`201 Created`, termasuk `409 Conflict` di `responses`)
- `PATCH /api/v1/dashboard/issues/{issue_id}` (`409 Conflict` di `responses`)
- `DELETE /api/v1/dashboard/issues/{issue_id}`
- `GET /api/v1/dashboard/agendas`
- `GET /api/v1/dashboard/agendas/{agenda_id}`
- `POST /api/v1/dashboard/agendas` (`201 Created`)
- `PATCH /api/v1/dashboard/agendas/{agenda_id}`
- `DELETE /api/v1/dashboard/agendas/{agenda_id}`

#### [MODIFY] [\_\_init\_\_.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/advocacy/__init__.py)
Tetap menjaga lazy export `AdvocacyService`, `advocacy_router`, `router`.

---

### 5. Automated Tests & Documentation Sync

#### [NEW] [test_advocacy_management.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_advocacy_management.py)
Suite pengujian lengkap (isolated MySQL test DB):
1. **Rekomendasi Isu (`rekomendasi_isu`):** CRUD penuh, kode otomatis `ISU-*` & kode eksplisit, penolakan duplikat (`409 DUPLICATE_ISSUE_CODE` termasuk terhadap baris terhapus atau huruf kapital berbeda), validasi `kategori_id` aktif/nonaktif (`404`), `unit_tujuan` kanonik (`400`), seluruh filter (`kategori_id`, `urgensi`, `unit_tujuan`, `cakupan_kampus`, `status`, `search`), pagination, dan soft delete (`404` setelah dihapus).
2. **Pemetaan Isu (`/issues/mapping` & `GET /issues` `mapping_summary`):** Verifikasi agregasi klaster & metrik cocok dengan `GET /api/v1/dashboard/reports/pemetaan-isu/preview`, zero PII/kontak pelapor pada seluruh payload, dan kombinasi filter valid/invalid.
3. **Agenda Parlemen (`agenda_parlemen`):** CRUD penuh, validasi `waktu_mulai < waktu_selesai` → `HH:MM - HH:MM WIB` & penolakan konflik input/rentang (`400`), filter `period`/`date_from`/`date_to`/`jenis`/`status`/`search` (`400 INVALID_FILTER_COMBINATION`), pembuktian live reflection langsung ke `GET /api/v1/dashboard/summary` (`agenda_mendatang`) & `GET /api/v1/dashboard/reports/aktivitas-advokasi/preview`, serta tidak adanya endpoint `/api/v1/agendas` publik.
4. **RBAC & CSRF Matrix:** Unauthenticated (`401`), `mahasiswa`/`anggota`/`super_admin` ditolak (`403 FORBIDDEN_PERMISSION`, tanpa auto-bypass `super_admin`), CSRF pada semua mutasi (`403`), dan dynamic live DB grant/revoke `advocacy.manage`.

#### [MODIFY] [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py) & [test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py)
- Menambahkan 5 path baru ke `expected_paths` di `test_auth06_integration.py` (total **`52`** path unik).
- Memperbarui assertion standalone import & `len(app.openapi()['paths']) == 52` di `test_foundation_stabilization.py`.

#### [MODIFY] Dokumentasi Resmi
Menyelaraskan status `[Implemented]` endpoint advokasi pada [api-contract.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/api-contract.md), [PRD.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/PRD.md), [architecture.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/architecture.md), [business-rules.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/business-rules.md), dan [walkthrough.md](file:///C:/Users/MSI/.gemini/antigravity-cli/brain/694f6f10-8fdd-437a-9ef0-a89155df4107/walkthrough.md).

---

## Verification Plan

### Automated Tests & Checks
```powershell
.\.venv\Scripts\python.exe -m pytest test/test_advocacy_audiences.py test/test_advocacy_management.py -v
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -c "from app.main import app; print('OpenAPI paths:', len(app.openapi()['paths']))"
```
- Seluruh pengujian berjalan di database testing terisolasi (`db_pengaduan_aspirasi_pytest`) — database development, frontend, dan `.env` tetap tidak tersentuh.
