# Implementation Plan — Tahap 7.1–7.5: Backend Pre-Integration Remediation

## Goal Description

Menyelesaikan seluruh perbaikan pra-integrasi backend DPM UMS hasil temuan **Tahap 7 — Backend Integration Audit & Readiness** tanpa perubahan skema database (`0` migrasi Alembic baru), tanpa mengubah `.env` maupun repository frontend, dan tetap mempertahankan Modular Monolith serta seluruh perubahan lokal yang ada.

Pekerjaan dibagi dalam 5 tahap berurutan:
- **Tahap 7.1 — Security & Logic Fix:** Perbaikan `SEC-01` (`super_admin` user/role management), filter tanggal kedaluwarsa pada `get_upcoming_agendas()`, dan pengamanan tipe sel string XLSX di semua sheet.
- **Tahap 7.2 — API Contract Standardization:** Penyeragaman seluruh endpoint daftar terpaginasi memakai key **`data`** dan **`meta`** (`page`, `limit`, `total_items`, `total_pages`, `has_next`, `has_prev`) dengan **`total_pages = 0` saat `total_items = 0`**.
- **Tahap 7.3 — Public Endpoint Completion:** Implementasi dua endpoint target `DECIDED`: `POST /api/v1/public/aspirations/{ticketCode}/survey` (`OPEN-04`) dan `GET /api/v1/public/aspirations/statistics`.
- **Tahap 7.4 — ML Artifact & Documentation:** Sinkronisasi `pipeline_aspirasi_ums.joblib` dengan `scikit-learn 1.9.1`, pembaruan docstring `D-09`, serta sinkronisasi `docs/api-contract.md` (§2.1, §3.3, §5.1–§5.5).
- **Tahap 7.5 — Regression Verification:** Verifikasi penuh `pytest -v`, `alembic check`, OpenAPI (`54` paths / `81` operasi), non-mutasi `db_pengaduan_aspirasi`, `LEFTOVER_PYTEST_DBS = []`, dan `git status`.

---

## User Review Required

> [!IMPORTANT]
> Mohon tinjau 3 poin desain kontrak & kompatibilitas berikut sebelum implementasi dimulai:

1. **Batas Cakupan Standardisasi Pagination `{ data, meta }` (`Tahap 7.2`):**
   - Standardisasi ke wrapper `{ "data": [...], "meta": { "page", "limit", "total_items", "total_pages", "has_next", "has_prev" } }` dengan `total_pages = 0` saat `total_items = 0` diterapkan pada **seluruh 13 endpoint daftar terpaginasi** (`GET /users`, `/admin/meta/{faculties,study-programs,locations,categories}`, `/public/aspirations`, `/my/aspirations`, `/dashboard/aspirations`, `/dashboard/cases`, `/dashboard/audiences`, `/dashboard/issues`, `/dashboard/agendas`, `/dashboard/reports/history`) serta sub-tabel **`ReportPreviewResponse.table`** (`columns`, `data`, `meta`).
   - **Pengecualian Non-Paginasi:** 5 endpoint dropdown lookup `/api/v1/meta/{categories,faculties,study-programs,locations,target-units}` tidak berpaginasi (tidak memiliki `page`/`limit`/`meta`), sehingga tetap mengembalikan field array ringannya masing-masing (`categories`, `faculties`, `study_programs`, `locations`, `target_units`).
   - Pada `IssueListResponse` (`/dashboard/issues`), `mapping_summary` tetap dipertahankan sebagai field opsional bersisian dengan `data` dan `meta`.

2. **Pembaruan Asersi Versi ML pada `test_e2e_full_lifecycle.py` (`Tahap 7.4`):**
   - `test/test_e2e_full_lifecycle.py:1104-1105` saat ini menguji `assert len(sklearn_warnings) >= 1` (`InconsistentVersionWarning` karena `pipeline_aspirasi_ums.joblib` memakai `1.6.1`).
   - Setelah artifact disinkronkan ke runtime `scikit-learn 1.9.1`, asersi tersebut akan diubah menjadi **`assert len(sklearn_warnings) == 0`** dan seluruh uji parity + akurasi dataset referensi (`>= 0.90`, `len(vocabulary_) == 10360`) wajib tetap lulus.

3. **Zero Database Migration:**
   - Tabel `survei_kepuasan`, `aspirasi`, `agenda_parlemen`, `roles`, `permissions`, dan `role_permissions` sudah lengkap pada revisi head **`1a2b3c4d5e08`**. Tahap 7.1–7.5 **tidak membutuhkan** file migrasi Alembic baru.

---

## Open Questions

> [!NOTE]
> Tidak ada blocker kritis untuk mulai mengeksekusi Tahap 7.1–7.5. Jika ada preferensi berbeda pada 2 detail di bawah, beri tahu saat menyetujui rencana:
> 1. **Field `has_next` & `has_prev` di `meta`:** Keputusan kontrak menyebut `meta` minimal memuat `page`, `limit`, `total_items`, dan `total_pages`. Rencana tetap menyertakan `has_next` dan `has_prev` (`false` ketika `total_pages = 0`) karena sudah terpakai di seluruh modul.
> 2. **Batas Filter Periode pada `GET /api/v1/public/aspirations/statistics`:** Rencana menambahkan parameter query opsional `period` (`all` / `YYYY` / `YYYY-MM`, default `all`, UTC) agar selaras dengan dropdown periode UI `/aspirasi/statistik`.

---

## Proposed Changes

### Tahap 7.1 — Security & Logic Fix

#### [MODIFY] [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/service.py)
- Perbarui `_ensure_no_role_escalation()` agar menerima `target_role: PeranPengguna` bersama `target_role_permissions`:
  - Jika `actor_ctx.role_code == PeranPengguna.SUPER_ADMIN.value` dan `actor_ctx.has_permission(PermissionCode.USER_MANAGE)`: izinkan pengelolaan role target di dalam `PeranPengguna` (`super_admin`, `koordinator`, `anggota`, `mahasiswa`) tanpa memberi permission Komisi I kepada `super_admin`.
  - Jika aktor bukan `super_admin` (mis. role lain yang suatu saat diberi `user.manage`): tolak `403 FORBIDDEN_ROLE_ESCALATION` jika `target_role == PeranPengguna.SUPER_ADMIN` atau jika `not target_role_permissions.issubset(actor_ctx.permissions)`.
  - Tetap pertahankan `_ensure_admin_continuity_before_losing_manage()` (anti-lockout admin terakhir) dan proteksi `CANNOT_DEMOTE_SELF` / `CANNOT_DEACTIVATE_SELF`.

#### [MODIFY] [repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/dashboard/repository.py) & [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/dashboard/service.py)
- Pada `DashboardRepository.get_upcoming_agendas()`, terima `today_utc: Optional[date] = None` (default `datetime.now(timezone.utc).date()`) dan tambahkan kondisi **`AgendaParlemen.tanggal >= active_today`**.
- Teruskan `today_utc=now_utc.date()` dari `DashboardService.get_summary()`.

#### [MODIFY] [exporters.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/reports/exporters.py)
- Tambahkan helper `_make_xl_text_cell(ws, value, *, font=None, fill=None)` yang membangun `WriteOnlyCell(ws, value=text)` dengan **`cell.data_type = "s"`**.
- Terapkan pada seluruh sel teks pada Sheet `Ringkasan` (metadata dokumen/periode/filter, label KPI, rumus, pembanding) dan Sheet `Analisis` (header judul grafik dan label titik `x_key`), memastikan seluruh string di ketiga sheet (`Ringkasan`, `Data`, `Analisis`) selalu bertipe XML string `"s"` dan tidak pernah dievaluasi sebagai formula Excel.

#### [MODIFY] [test_user_management.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_user_management.py), [test_dashboard_team_and_summary.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_dashboard_team_and_summary.py), [test_reports_analytics_and_export.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_reports_analytics_and_export.py)
- Tambahkan skenario uji menggunakan aktor **`super_admin` sungguhan** (buat/ubah role `mahasiswa`, `anggota`, `koordinator`, tolak eskalasi oleh `anggota`/`koordinator`, dan verifikasi `super_admin` tetap ditolak `403` pada `/dashboard/*` dan `/admin/meta/*`).
- Tambahkan verifikasi agenda berstatus `Terjadwal` dengan `tanggal < today_utc` tidak tampil di `agenda_mendatang`.
- Tambahkan verifikasi `openpyxl` memeriksa `cell.data_type == "s"` untuk string berawalan `=`, `+`, `-`, `@` pada sheet `Ringkasan`, `Data`, dan `Analisis`.

---

### Tahap 7.2 — API Contract Standardization (`data` & `meta`, `total_pages = 0`)

#### [MODIFY] [response.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/response.py)
- Tambahkan fungsi helper tunggal `build_pagination_meta(page: int, limit: int, total_items: int) -> PaginationMeta`:
  ```python
  total_pages = math.ceil(total_items / limit) if total_items > 0 else 0
  return PaginationMeta(
      page=page,
      limit=limit,
      total_items=total_items,
      total_pages=total_pages,
      has_next=total_pages > 0 and page < total_pages,
      has_prev=total_pages > 0 and page > 1,
  )
  ```
- Selaraskan pula `paginated_response()` agar memakai rumus `total_pages = math.ceil(total_items / limit) if total_items > 0 else 0`.

#### [MODIFY] Seluruh Schema & Service Daftar Terpaginasi
1. `app/modules/users/`: `UserListResponse` (`items` -> `data`, tetap `meta`) & `UserService.list_users()`.
2. `app/modules/master/`: `AdminFacultyListResponse`, `AdminStudyProgramListResponse`, `AdminLocationListResponse`, `AdminCategoryListResponse` (`items` -> `data`, tetap `meta`) & `MasterDataService`.
3. `app/modules/aspirations/`: `PublicFeedListResponse`, `MyAspirationListResponse` (`items` -> `data`, tetap `meta`) & `AspirationService`.
4. `app/modules/workflow/`: `DashboardAspirationListResponse` (`items` -> `data`, tetap `meta`) & `WorkflowService._build_pagination_meta` -> delegasi ke `build_pagination_meta`.
5. `app/modules/advocacy/`: `AudienceListResponse`, `IssueListResponse`, `AgendaListResponse` (`items` -> `data`, `pagination` -> `meta`) & `AdvocacyService`.
6. `app/modules/reports/`: `ReportHistoryListResponse` (`items` -> `data`, `pagination` -> `meta`), `ReportTablePayload` (`items` -> `data`, `pagination` -> `meta`) & `ReportsService` / `AnalyticsCore`.
7. Sinkronkan seluruh berkas test yang mengonsumsi response daftar (`test_user_management.py`, `test_phase220_wave42_aspiration_submit_track.py`, `test_phase220_wave43_master_data_crud.py`, `test_phase220_wave44_workflow.py`, `test_workflow_attachments_and_filters.py`, `test_advocacy_audiences.py`, `test_advocacy_management.py`, `test_reports_analytics_and_export.py`, `test_e2e_full_lifecycle.py`, `test_project_foundation.py`).

---

### Tahap 7.3 — Public Endpoint Completion (`survey` & `statistics`)

#### [MODIFY] [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/schemas.py), [repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/repository.py), [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/service.py), [router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/router.py)

1. **`POST /api/v1/public/aspirations/{ticket_code}/survey`**
   - **Dependencies:** `OptionalCurrentUser`, `require_csrf` (hanya aktif otomatis bila ada cookie auth), `rate_limit(lambda: settings.RATE_LIMIT_PUBLIC_TRACK, "public_survey")`.
   - **Request (`PublicSurveyCreateRequest`):** `skor_bintang: int = Field(..., ge=1, le=5)`, `ulasan: Optional[str] = Field(None, max_length=2000)`, `kode_akses: Optional[str] = Field(None, max_length=128)`.
   - **Otorisasi & Anti-Spam (`OPEN-04` DECIDED):**
     - Jika `current_user is not None`: cocokkan `aspiration.pelapor_id == current_user.id` (bukan miliknya -> `403 FORBIDDEN_SURVEY_OWNER`, tidak ada -> `404 TICKET_NOT_FOUND`).
     - Jika `current_user is None`: wajib kirim `kode_akses`; periksa per-ticket brute force (`RATE_LIMIT_PUBLIC_TRACK_TICKET`), verifikasi `verify_access_code()`, cek `is_access_code_expired()` (`410 ACCESS_CODE_EXPIRED`), salah -> `401 ACCESS_CODE_INVALID`.
     - Validasi status harus `StatusAspirasi.SELESAI` (`409 SURVEY_NOT_ELIGIBLE`) dan belum ada `SurveiKepuasan` non-deleted (`409 SURVEY_ALREADY_SUBMITTED` + tangkap `IntegrityError uq_survei_aspirasi`).
   - **Response (`201 Created` `PublicSurveyResponse`):** `kode_pelacakan`, `skor_bintang`, `ulasan`, `survey_submitted=True`, `created_at`, `message` (tanpa PII, tanpa `kode_akses`).

2. **`GET /api/v1/public/aspirations/statistics`**
   - Daftarkan pada `public_router` sebelum path berparameter apa pun.
   - Query opsional: `period: Optional[str] = Query("all")` (`all` / `YYYY` / `YYYY-MM`, divalidasi ketat dengan pesan error jelas).
   - Kueri agregat read-only (`AspirationRepository.get_public_statistics`) bebas PII dan `ONLY_FULL_GROUP_BY`-compliant:
     - `summary`: `total_aspirasi`, `sedang_ditangani`, `kasus_aktif`, `kasus_selesai`, `tingkat_penyelesaian_persen`, `avg_resolution_days`, `satisfaction` (`available`, `avg_score`, `respondent_count`).
     - `distribusi_kategori`, `distribusi_status_publik` (hasil mapping `map_public_status_and_progress` — aman bagi publik), `distribusi_lokasi` (hanya nama gedung dari master `lokasi_kejadian` + bucket umum `"Lokasi Lainnya"` & `"Tidak Mencantumkan Lokasi"` agar teks bebas `lokasi_lainnya` tak membocorkan potensi PII), serta `tren_bulanan` (6 bulan terakhir UTC).
   - Tambahkan pengujian komprehensif untuk kedua endpoint di `test/test_phase220_wave42_aspiration_submit_track.py` (jalur akun login, jalur tiket+kode akses, salah kode, kedaluwarsa >30h, sebelum `Selesai`, duplikat ke-2, BOLA akun lain, CSRF saat login, statistik kosong & terisi tanpa PII).
   - Perbarui inventaris rute di 3 file test penahan (`test_auth06_integration.py`, `test_foundation_stabilization.py`, `test_wave451_ml_foundation.py`) ke **`54` paths** / **`81` operasi**.

---

### Tahap 7.4 — ML Artifact, D-09 Docstring & `docs/api-contract.md`

1. **Sinkronisasi `pipeline_aspirasi_ums.joblib` ke `scikit-learn 1.9.1`:**
   - Latih & ekspor ulang `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib` langsung menggunakan `.venv` (`scikit-learn 1.9.1`) dari `app/modules/classification/artifacts/dataset/dataset_aspirasi_ums_full.csv` (`judul + " " + isi`) dengan konfigurasi identik artifact asal (`TfidfVectorizer(min_df=2, ngram_range=(1, 2), sublinear_tf=True)` + `MultiOutputClassifier(CalibratedClassifierCV(LinearSVC(class_weight='balanced', random_state=42), cv=3, method='sigmoid'), n_jobs=-1)`), pastikan ukuran vocabulary `10360` tepat, probabilitas terkalibrasi valid, akurasi stratified `>= 0.90`, parity terhadap `ModelRegistry` `100%`, dan **`0` `InconsistentVersionWarning`**.
   - Perbarui `test/test_e2e_full_lifecycle.py:1100-1105` agar menegakkan `assert len(sklearn_warnings) == 0`.
2. **Penyelarasan Docstring (`D-09`):**
   - Perbarui docstring di `app/modules/classification/api/schemas.py`, `app/modules/classification/services/classification_service.py`, dan `app/modules/classification/ml/loader.py` agar menjelaskan dengan akurat penggunaan probabilitas terkalibrasi opsional `CalibratedClassifierCV` (`prob_kategori`, `prob_urgensi`, `prob_unit_tujuan`) sambil tetap menolak skor margin `decision_function` mentah.
3. **Pembaruan `docs/api-contract.md`:**
   - Dokumentasikan kontrak standar pagination `{ "data": [...], "meta": { ... } }` (`total_pages = 0` saat `total_items = 0`) pada §2.1 & seluruh endpoint daftar.
   - Mutakhirkan §5.2 (`POST /public/aspirations`, `POST /public/aspirations/track`, `GET /public/aspirations`, `GET /public/aspirations/statistics`, `POST /public/aspirations/{ticketCode}/survey`, `GET /my/aspirations*`) menjadi `[Implemented]`, mutakhirkan total menjadi `54` OpenAPI paths / `81` operasi, dan catat perbaikan `SEC-01`.

---

## Verification Plan (Tahap 7.5)

### Automated Tests & Checks
```powershell
Set-Location "D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa"
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -c "from app.main import app; spec=app.openapi(); ops=sum(len([m for m in ms if m in {'get','post','put','patch','delete'}]) for ms in spec['paths'].values()); print('OpenAPI paths:', len(spec['paths']), 'ops:', ops)"
```
Plus verifikasi read-only:
- Pastikan `LEFTOVER_PYTEST_DBS = []` dan `db_pengaduan_aspirasi` tetap pada revisi `1a2b3c4d5e08` (`aspirasi = 0`).
- Pastikan `git -C "D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa" status --short` tetap identik (`165` entri, nol perubahan frontend) dan `.env` backend tidak berubah.
