# Tahap 7 — Laporan Backend Integration Audit & Readiness
**Sistem Manajemen Aspirasi Mahasiswa DPM UMS**  
**Tanggal Audit:** `2026-12-11` · **Mode:** *Read-Only* (Nol mutasi source code, database development, migration, `.env`, maupun frontend)

---

## 1. Ringkasan Kondisi Backend

- **Status Umum:** Fondasi backend **siap diuji/diintegrasikan secara bertahap dengan 2 temuan `HIGH` yang wajib diselesaikan** sebelum UI Manajemen Pengguna (`super_admin`) dan alur publik/dashboard Next.js disambungkan penuh.
- **Inventaris Modul & Endpoint (`[Terbukti dari Output/Kode]`):**
  - `10` modul domain aktif pada [app/main.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py#L141-L153): `advocacy`, `aspirations`, `auth`, `classification`, `dashboard`, `master`, `rbac`, `reports`, `users`, `workflow` (+ `core.health`).
  - Total **`52` unique OpenAPI paths** dan **`79` HTTP operations** aktif pada skema OpenAPI `3.1.0`.
- **Database & Skema (`[Terbukti dari Output/Kode]`):**
  - **`24` tabel ORM** terdaftar topologis pada [app/models/registry.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/registry.py#L12-L21) (`Base.metadata`).
  - `alembic check` berakhir dengan kode **`0` (`No new upgrade operations detected.`)**; head revisi tunggal adalah **`1a2b3c4d5e08`**.
  - Database development `db_pengaduan_aspirasi` terkonfirmasi pada `1a2b3c4d5e08` dengan `aspirasi = 0` dan `LEFTOVER_PYTEST_DBS = []`.
- **Pengujian Otomatis (`[Terbukti dari Output Uji]`):**
  - `.\.venv\Scripts\python.exe -m pytest -v` menghasilkan **`135 passed, 0 failed, 0 skipped, 8 warnings`** dalam **`228.83s`** lintas `30` file `test_*.py`.
- **Pipeline ML (`[Terbukti dari Output Uji/Kode]`):**
  - `DefaultModelRegistry` memuat `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib` (`MultiOutputClassifier(CalibratedClassifierCV(LinearSVC))` + `TfidfVectorizer` untuk `9` kategori, `4` urgensi, `13` unit tujuan; `ML_ENABLE_TARGET_UNIT=True`), namun memicu `7` `InconsistentVersionWarning` karena di-pickle di `scikit-learn 1.6.1` sedangkan `.venv` menjalankan `1.9.1`.

---

## 2. Inventaris 52 OpenAPI Paths dan 79 Operasi

> Seluruh daftar berikut diekstrak langsung dari `app.openapi()` dan `APIRoute` aktif pada `app/main.py` (`52` path unik / `79` operasi HTTP).  
> **Legenda Consumer Frontend (inspeksi read-only `sistem-pengaduan-aspirasi-mahasiswa/src/`):**  
> - `BFF Proxy (Live)` = sudah terhubung ke FastAPI `/api/v1/*`  
> - `Prototype Gap` = frontend masih memanggil Next.js `/api/public/*` atau `/api/dashboard/*` (in-memory)  
> - `Belum Ada UI` = belum ada halaman/caller di frontend

### 2.1 Authentication & Session (`4` paths / `4` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `POST` | `/api/v1/auth/login` | Login email/NIM, set cookie `HttpOnly` | Publik (`login_rate_limit`) | Tidak (penerbit token awal) | `LoginRequest` | `LoginResponse` | `200`, `422` *(runtime: 401/403/429)* | `BFF Proxy (Live)` |
| 2 | `POST` | `/api/v1/auth/refresh` | Rotasi refresh token & perbarui cookie | Refresh cookie | Ya (`validate_csrf_for_state_change`) + RL | `-` | `RefreshResponse` | `200` *(runtime: 401/403/429)* | `BFF Proxy (Live)` |
| 3 | `GET` | `/api/v1/auth/me` | Ambil profil & permission live dari DB | `CurrentUser` | Tidak | `-` | `CurrentUserResponse` | `200` *(runtime: 401/403)* | `BFF Proxy (Live)` |
| 4 | `POST` | `/api/v1/auth/logout` | Cabut sesi & refresh token, hapus cookie | Opsional cookie | Ya (`validate_csrf_for_state_change`) | `-` | `LogoutResponse` | `200` *(runtime: 403)* | `BFF Proxy (Live)` |

### 2.2 User Management & RBAC (`4` paths / `6` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 5 | `GET` | `/api/v1/users` | Daftar pengguna terpaginasi | `CurrentUser` + `user.manage` | Tidak | `-` | `UserListResponse` | `200`, `422` | `Belum Ada UI` |
| 6 | `POST` | `/api/v1/users` | Buat akun pengguna baru | `CurrentUser` + `user.manage` | `require_csrf` | `CreateUserRequest` | `UserMutationResponse` | `201`, `422` | `Belum Ada UI` |
| 7 | `GET` | `/api/v1/users/{user_id}` | Detail pengguna + profil | `CurrentUser` + `user.manage` | Tidak | `-` | `UserDetailResponse` | `200`, `422` | `Belum Ada UI` |
| 8 | `PATCH` | `/api/v1/users/{user_id}` | Perbarui profil pengguna | `CurrentUser` + `user.manage` | `require_csrf` | `UpdateUserProfileRequest` | `UserMutationResponse` | `200`, `422` | `Belum Ada UI` |
| 9 | `PUT` | `/api/v1/users/{user_id}/role` | Ubah role & cabut sesi | `CurrentUser` + `user.manage` | `require_csrf` | `UpdateUserRoleRequest` | `UserMutationResponse` | `200`, `422` | `Belum Ada UI` |
| 10 | `PATCH` | `/api/v1/users/{user_id}/status` | Aktif/nonaktifkan akun | `CurrentUser` + `user.manage` | `require_csrf` | `UpdateUserStatusRequest` | `UserMutationResponse` | `200`, `422` | `Belum Ada UI` |

### 2.3 Metadata Publik (`/meta/*`) & Manajemen Master Data (`/admin/meta/*`) (`13` paths / `25` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 11 | `GET` | `/api/v1/meta/categories` | Daftar kategori aktif | Publik | Tidak | `-` | `CategoryListResponse` | `200`, `429`, `500`, `503` | `Prototype Gap` (`/aspirasi/kirim` tanpa pilih kategori) |
| 12 | `GET` | `/api/v1/meta/faculties` | Daftar fakultas aktif | Publik | Tidak | `-` | `PublicFacultyListResponse` | `200`, `429`, `500`, `503` | `Prototype Gap` (`/aspirasi/kirim`) |
| 13 | `GET` | `/api/v1/meta/study-programs` | Daftar prodi aktif (`?fakultas_id=`) | Publik | Tidak | `-` | `PublicStudyProgramListResponse` | `200`, `422`, `429`, `500`, `503` | `Prototype Gap` (`/aspirasi/kirim`) |
| 14 | `GET` | `/api/v1/meta/locations` | Daftar lokasi gedung/lantai aktif | Publik | Tidak | `-` | `PublicLocationListResponse` | `200`, `429`, `500`, `503` | `Prototype Gap` (`/aspirasi/kirim`) |
| 15 | `GET` | `/api/v1/meta/target-units` | Daftar 13 unit tujuan kanonik | Publik | Tidak | `-` | `TargetUnitListResponse` | `200`, `429`, `500`, `503` | `Belum Ada UI` (filter/HITL) |
| 16–20 | `GET`/`POST`/`GET`/`PATCH`/`DELETE` | `/api/v1/admin/meta/faculties` & `/{faculty_id}` | CRUD master fakultas | `CurrentUser` + `master.fakultas.manage` | Ya (`POST`/`PATCH`/`DELETE`) | `FacultyCreateRequest` / `FacultyUpdateRequest` | `AdminFaculty{List,Detail,Mutation}Response` | `200`/`201`, `400..503` | `Belum Ada UI` |
| 21–25 | `GET`/`POST`/`GET`/`PATCH`/`DELETE` | `/api/v1/admin/meta/study-programs` & `/{study_program_id}` | CRUD master program studi | `CurrentUser` + `master.prodi.manage` | Ya (`POST`/`PATCH`/`DELETE`) | `StudyProgramCreateRequest` / `StudyProgramUpdateRequest` | `AdminStudyProgram{List,Detail,Mutation}Response` | `200`/`201`, `400..503` | `Belum Ada UI` |
| 26–30 | `GET`/`POST`/`GET`/`PATCH`/`DELETE` | `/api/v1/admin/meta/locations` & `/{location_id}` | CRUD master lokasi kejadian | `CurrentUser` + `master.lokasi.manage` | Ya (`POST`/`PATCH`/`DELETE`) | `LocationCreateRequest` / `LocationUpdateRequest` | `AdminLocation{List,Detail,Mutation}Response` | `200`/`201`, `400..503` | `Belum Ada UI` |
| 31–35 | `GET`/`POST`/`GET`/`PATCH`/`DELETE` | `/api/v1/admin/meta/categories` & `/{category_id}` | CRUD master kategori | `CurrentUser` + `master.kategori.manage` | Ya (`POST`/`PATCH`/`DELETE`) | `CategoryCreateRequest` / `CategoryUpdateRequest` | `AdminCategory{List,Detail,Mutation}Response` | `200`/`201`, `400..503` | `Belum Ada UI` |

### 2.4 Aspirations, Public Tracking & My Aspirations (`4` paths / `5` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 36 | `POST` | `/api/v1/public/aspirations` | Submit 3 mode + Turnstile + lampiran + ML post-commit | `OptionalCurrentUser` + RL (`5/15m`) + Turnstile | `require_csrf` *(wajib bila ada cookie auth)* | `Request/Multipart` / JSON | `PublicAspirationCreateResponse` | `201`, `400`, `401`, `403`, `404`, `413`, `415`, `422`, `429`, `500`, `503` | `Prototype Gap` (`/aspirasi/kirim` -> `/api/public/aspirations`) |
| 37 | `GET` | `/api/v1/public/aspirations` | Feed publik aduan (`is_publik=true`, nol PII) | Publik | Tidak | `-` | `PublicFeedListResponse` | `200`, `422`, `429`, `500`, `503` | `Prototype Gap` (`/aspirasi/progres` masih data statis) |
| 38 | `POST` | `/api/v1/public/aspirations/track` | Pelacakan 2FA tiket + `kode_akses` | Publik + RL (`30/m` + `10/15m` per tiket) | Tidak | `PublicTrackRequest` | `PublicTrackResponse` | `200`, `401`, `410`, `422`, `429`, `500`, `503` | `Prototype Gap` (`/aspirasi/lacak` masih `GET` tanpa `kode_akses`) |
| 39 | `GET` | `/api/v1/my/aspirations` | Daftar aspirasi permanen milik user login | `CurrentUser` | Tidak | `-` | `MyAspirationListResponse` | `200`, `401`, `403`, `422`, `429`, `500`, `503` | `Belum Ada UI` |
| 40 | `GET` | `/api/v1/my/aspirations/{aspiration_id}` | Detail aspirasi permanen milik user login | `CurrentUser` (`pelapor_id == user.id`) | Tidak | `-` | `MyAspirationDetailResponse` | `200`, `401`, `403`, `404`, `422`, `429`, `500`, `503` | `Belum Ada UI` |

### 2.5 Classification (`3` paths / `3` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 41 | `GET` | `/api/v1/dashboard/aspirations/{aspiration_id}/classification` | Lihat prediksi ML, riwayat validasi, & kesiapan model | `CurrentUser` + `classification.validate` | Tidak | `-` | `ClassificationOverviewResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/aspirasi/[id]`) |
| 42 | `POST` | `/api/v1/dashboard/aspirations/{aspiration_id}/classification/validate` | Validasi HITL (`approved` / `corrected` / manual) | `CurrentUser` + `classification.validate` | `require_csrf` | `ValidateClassificationRequest` | `ValidateClassificationResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/aspirasi/[id]`) |
| 43 | `POST` | `/api/v1/dashboard/aspirations/{aspiration_id}/reclassify` | Jalankan ulang ML append-only pada `prediksi_ml` | `CurrentUser` + `classification.validate` | `require_csrf` | `-` | `ReclassifyAspirationResponse` | `200`, `400..503` | `Belum Ada UI` |

### 2.6 Workflow Intake (`3` paths / `5` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 44 | `GET` | `/api/v1/dashboard/aspirations` | Daftar antrean intake Komisi I terpaginasi | `CurrentUser` + `aspiration.view` | Tidak | `-` | `DashboardAspirationListResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/aspirasi`) |
| 45 | `POST` | `/api/v1/dashboard/aspirations` | Input aspirasi manual oleh Koordinator | `CurrentUser` + `aspiration.create` & `aspiration.verify` | `require_csrf` | `DashboardManualAspirationCreateRequest` | `DashboardAspirationMutationResponse` | `201`, `400..503` | `Prototype Gap` (`/dashboard/aspirasi`) |
| 46 | `GET` | `/api/v1/dashboard/aspirations/{aspiration_id}` | Detail intake + kontak sesuai otorisasi | `CurrentUser` + `aspiration.view` | Tidak | `-` | `DashboardAspirationDetailResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/aspirasi/[id]`) |
| 47 | `PATCH` | `/api/v1/dashboard/aspirations/{aspiration_id}` | Verifikasi (`accept`/`request_info`/`reject`/`reopen`) + `is_publik` | `CurrentUser` + `aspiration.verify` | `require_csrf` | `AspirationVerifyUpdateRequest` | `DashboardAspirationMutationResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/aspirasi/[id]`) |
| 48 | `POST` | `/api/v1/dashboard/aspirations/{aspiration_id}/promote` | Promosi ke Kasus Operasional (`KSS-*`) | `CurrentUser` + `aspiration.assign` | `require_csrf` | `PromoteAspirationRequest` | `DashboardAspirationMutationResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/aspirasi/[id]`) |

### 2.7 Case Management & Attachments (`5` paths / `6` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 49 | `GET` | `/api/v1/dashboard/cases` | Daftar kasus (`anggota` terkunci ke PIC sendiri) | `CurrentUser` + (`aspiration.view` \| `case.view_own`) | Tidak | `-` | `DashboardAspirationListResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/kasus`, `/penugasan`, `/live-board`) |
| 50 | `GET` | `/api/v1/dashboard/cases/{case_id}` | Detail kasus (BOLA PIC) | `CurrentUser` + (`aspiration.view` \| `case.view_own`) + BOLA | Tidak | `-` | `DashboardAspirationDetailResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/kasus/[id]`) |
| 51 | `PATCH` | `/api/v1/dashboard/cases/{case_id}` | Update progres/status/prioritas/eskalasi (`resolve` khusus koordinator) | `CurrentUser` + (`aspiration.update` \| `aspiration.resolve`) + BOLA | `require_csrf` | `UpdateCaseRequest` | `DashboardAspirationMutationResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/kasus/[id]`) |
| 52 | `POST` | `/api/v1/dashboard/cases/{case_id}/assign` | Penetapan/alih PIC | `CurrentUser` + `aspiration.assign` | `require_csrf` | `AssignCasePicRequest` | `AssignCasePicResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/kasus/[id]`, `/penugasan`) |
| 53 | `GET` | `/api/v1/dashboard/cases/{case_id}/history` | Riwayat status, penugasan & unified timeline | `CurrentUser` + (`aspiration.view` \| `case.view_own`) + BOLA | Tidak | `-` | `CaseHistoryResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/kasus/[id]`) |
| 54 | `GET` | `/api/v1/dashboard/attachments/{attachment_id}/download` | Unduh lampiran privat di luar webroot | `CurrentUser` + (`aspiration.view` \| `case.view_own`) + BOLA | Tidak | `-` | `FileResponse` | `200`, `400..503` | `Belum Ada UI` |

### 2.8 Dashboard Summary & Team (`2` paths / `2` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 55 | `GET` | `/api/v1/dashboard/summary` | Agregasi KPI, tren, distribusi, ML, agenda & aktivitas | `CurrentUser` + `dashboard.view` | Tidak | `-` | `DashboardSummaryResponse` | `200`, `400`, `401`, `403`, `422`, `429`, `500`, `503` | `Prototype Gap` (`/dashboard`, `/kinerja`) |
| 56 | `GET` | `/api/v1/dashboard/team` | Beban kerja, utilisasi & kinerja tim Komisi I | `CurrentUser` + `dashboard.view` | Tidak | `-` | `DashboardTeamResponse` | `200`, `400`, `401`, `403`, `422`, `429`, `500`, `503` | `Prototype Gap` (`/dashboard/tim`) |

### 2.9 Reports & Analytics + Reports Export (`5` paths / `5` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 57 | `GET` | `/api/v1/dashboard/reports/{report_type}/preview` | Pratinjau analytics JSON (`AnalyticsCore`) | `CurrentUser` + `report.export` | Tidak | `-` | `ReportPreviewResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/laporan`) |
| 58 | `GET` | `/api/v1/dashboard/reports/export` | Alias kompatibilitas pratinjau laporan | `CurrentUser` + `report.export` | Tidak | `-` | `ReportPreviewResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/laporan`) |
| 59 | `POST` | `/api/v1/dashboard/reports/{report_type}/export` | Generate PDF/XLSX/CSV & audit `riwayat_ekspor` | `CurrentUser` + `report.export` | `require_csrf` | `ReportExportRequest` | `ReportExportRecordResponse` | `201`, `400..503` | `Prototype Gap` (`/dashboard/laporan`) |
| 60 | `GET` | `/api/v1/dashboard/reports/history` | Riwayat ekspor terpaginasi | `CurrentUser` + `report.export` | Tidak | `-` | `ReportHistoryListResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/laporan`) |
| 61 | `GET` | `/api/v1/dashboard/reports/{export_id}/download` | Unduh dokumen ekspor privat (`audit-internal` owner-only) | `CurrentUser` + `report.export` | Tidak | `-` | `FileResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/laporan`) |

### 2.10 Advocacy: Audiensi, Rekomendasi Isu, Pemetaan Isu, & Agenda Parlemen (`7` paths / `16` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 62–66 | `GET`/`POST`/`GET`/`PATCH`/`DELETE` | `/api/v1/dashboard/audiences` & `/{audience_id}` | CRUD log audiensi + pivot aspirasi M:N | `CurrentUser` + `advocacy.manage` | Ya (`POST`/`PATCH`/`DELETE`) | `AudienceCreateRequest` / `AudienceUpdateRequest` | `AudienceListResponse` / `AudienceItem` / `AudienceMutationResponse` | `200`/`201`, `400..503` | `Prototype Gap` (`/dashboard/audiensi`) |
| 67 | `GET` | `/api/v1/dashboard/issues/mapping` | Agregat Pemetaan Isu bebas PII (via `ReportsRepository`) | `CurrentUser` + `advocacy.manage` | Tidak | `-` | `IssueMappingResponse` | `200`, `400..503` | `Prototype Gap` (`/dashboard/pemetaan-isu`) |
| 68–72 | `GET`/`POST`/`GET`/`PATCH`/`DELETE` | `/api/v1/dashboard/issues` & `/{issue_id}` | CRUD Bank Isu (`rekomendasi_isu`) | `CurrentUser` + `advocacy.manage` | Ya (`POST`/`PATCH`/`DELETE`) | `IssueCreateRequest` / `IssueUpdateRequest` | `IssueListResponse` / `IssueItem` / `IssueMutationResponse` | `200`/`201`, `400..503` | `Prototype Gap` (`/dashboard/bank-isu`) |
| 73–77 | `GET`/`POST`/`GET`/`PATCH`/`DELETE` | `/api/v1/dashboard/agendas` & `/{agenda_id}` | CRUD jadwal agenda parlemen | `CurrentUser` + `advocacy.manage` | Ya (`POST`/`PATCH`/`DELETE`) | `AgendaCreateRequest` / `AgendaUpdateRequest` | `AgendaListResponse` / `AgendaItem` / `AgendaMutationResponse` | `200`/`201`, `400..503` | `Belum Ada UI` (halaman publik `/agenda` masih statis) |

### 2.11 System Health (`2` paths / `2` operasi)

| No | Method | Path | Tujuan | Auth & Permission | CSRF | Request Schema | Response Schema | Status Codes | Consumer Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 78 | `GET` | `/health` | Readiness root | Publik | Tidak | `-` | `Response` | `200` *(runtime: 503)* | Ops/Infra |
| 79 | `GET` | `/api/v1/health` | Readiness API v1 | Publik | Tidak | `-` | `Response` | `200` *(runtime: 503)* | Ops/Infra |

---

## 3. Matriks Audit Kontrak API (Aktual vs `docs/*.md` & Frontend)

| Area Audit | Hasil Pemeriksaan | Bukti Spesifik |
| :--- | :--- | :--- |
| **Kontrak `DECIDED` Belum Diimplementasikan** | Ada **2 endpoint** pada `api-contract.md` §5.2 yang belum tersedia | (1) `POST /api/v1/public/aspirations/{ticketCode}/survey` (`OPEN-04` RESOLVED — tabel `survei_kepuasan` & `can_submit_survey()` sudah ada, route POST belum ada); (2) `GET /api/v1/public/aspirations/statistics` (belum ada di `aspirations/router.py`). Endpoint opsional `[Planned]` lain: `/auth/register`, `/auth/change-password`, `/agendas*` publik (`OPEN-05`), `/admin/meta/target-units` (`O-02`). |
| **Inkonsistensi Wrapper Pagination** | **Terbukti Tidak Seragam (`meta` vs `pagination` & `total_pages`)** | `aspirations`, `master`, `users`, dan `workflow` memakai kunci **`meta: PaginationMeta`** dengan `total_pages = 1` saat `total_items == 0`, sedangkan `advocacy` (`AudienceListResponse`, `IssueListResponse`, `AgendaListResponse`) dan `reports` (`ReportTablePayload`, `ReportHistoryListResponse`) memakai kunci **`pagination: PaginationMeta`** (`reports/service.py:535,792` menghasilkan `total_pages = 0` saat `total_items == 0`). |
| **Inkonsistensi Parameter Filter** | Minor perbedaan penamaan query di alias | `GET /reports/export` memakai query camelCase (`periodPreset`, `startDate`, `endDate`, `type`, `privacy`) untuk kompatibilitas prototipe Next.js, sementara `/{report_type}/preview` memakai `snake_case` (`preset_periode`, `date_from`, `date_to`, `privacy_mode`), dan `reports/history` memakai `q` (lainnya memakai `search`). |
| **Perbedaan ML Confidence (`D-09`) vs Calibrated Probs (`1a2b3c4d5e07`)** | **Docstring & Dokumentasi Tidak Sinkron dengan Schema** | [classification/api/schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/api/schemas.py#L3-L41) dan [classification_service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/services/classification_service.py#L9) masih menulis docstring larangan confidence score (`D-09`), padahal schema mengembalikan `prob_kategori`, `prob_urgensi`, `prob_unit_tujuan` dan [config.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/config.py#L181) menyetel `ML_ENABLE_TARGET_UNIT = True`. Di frontend, `dashboard/types.ts:38` menandai `confidencePercent` `@deprecated`. |
| **Status Label `docs/api-contract.md` Usang di §5.2** | `§5.2` masih tertulis `[Planned]` | `/api/v1/public/aspirations`, `/public/aspirations/track`, dan `/my/aspirations*` sudah aktif di OpenAPI namun §5.2 belum diperbarui labelnya ke `[Implemented]`. |
| **Perbedaan Nama Field & RBAC Frontend ↔ Backend** | **Kesenjangan Aktif Sebelum Integrasi** | Frontend masih memakai `camelCase` di prototipe `/api/dashboard/*` & `/api/public/*` vs `snake_case` backend; `src/features/auth/permissions.ts` belum memiliki 4 permission `master.*.manage` dan role `super_admin`; `/aspirasi/lacak` masih memakai `GET /{ticket}` alih-alih `POST /track`. |
| **Endpoint Tumpang Tindih / Tanpa UI Jelas** | 2 titik tumpang tindih terkelola | `GET /dashboard/reports/export` & `GET /dashboard/reports/{type}/preview` mendelegasikan core analytics yang sama; `GET /dashboard/issues/mapping` & `GET /dashboard/reports/pemetaan-isu/preview` berbagi SQL `ReportsRepository`; endpoint `/admin/meta/*`, `/users*`, `/reclassify`, `/attachments/{id}/download`, dan `/dashboard/agendas*` belum memiliki UI di frontend. |
| **Katalog Error Codes & OpenAPI `responses`** | Tidak seragam pada modul awal | Seluruh modul baru mendeklarasikan kode HTTP `400..503` pada OpenAPI, sedangkan `/api/v1/auth/*` dan `/api/v1/users*` hanya mendaftarkan `200`/`201` dan `422` pada decorator OpenAPI. |

---

## 4. Temuan Keamanan (Diklasifikasikan Berdasarkan Risiko & Bukti)

| ID | Tingkat | Status Bukti | Judul & Analisis Bukti Kode |
| :--- | :---: | :--- | :--- |
| **SEC-01** | **HIGH** | `[Terbukti dari Kode]` | **`super_admin` Terblokir `403 FORBIDDEN_ROLE_ESCALATION` Saat Membuat/Mengubah Role Pengguna (`POST /users`, `PUT /users/{id}/role`)**<br>Pada [rbac/policies.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/rbac/policies.py#L167-L196), `super_admin` hanya diberi `user.manage` (tanpa 15 permission Komisi I, 3 permission anggota, maupun `aspiration.create`). Namun [users/service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/users/service.py#L149-L162) (`_ensure_no_role_escalation`) menuntut `target_role_permissions.issubset(actor_ctx.permissions)`. Karena `aspiration.create` dan izin Komisi I bukan subset dari `{"user.manage"}`, `super_admin` selalu ditolak `403` saat membuat atau menetapkan role `koordinator`, `anggota`, maupun `mahasiswa`. (Di `test_user_management.py`, uji memakai `_temporary_user_manage_grant("koordinator")` sehingga celah `super_admin` tidak tertangkap.) |
| **SEC-02** | **MEDIUM** | `[Terbukti dari Kode]` | **Penyensoran `is_rahasia` Belum Diterapkan Konsisten Jika `P-02` Diaktifkan**<br>[advocacy/service.py:166](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/advocacy/service.py#L166) dan [reports/analytics.py:226](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/reports/analytics.py#L226) sudah menyensor `judul` bila `is_rahasia=True`, tetapi `AspirationRepository.list_published_public()` ([aspirations/repository.py:109-134](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/repository.py#L109-L134)) serta `WorkflowService` dan `DashboardRepository.get_top_attention_cases()` belum memfilter/menyensor `is_rahasia`. Saat ini tetap aman **selama** `P-02` ditahan (`is_rahasia=False` dipaksakan di intake publik & manual). |
| **SEC-03** | **MEDIUM** | `[Potensi Risiko]` | **Sel Analisis & Ringkasan XLSX Belum Memaksa `cell.data_type = "s"`**<br>CSV telah aman lewat `sanitize_csv_cell()` ([exporters.py:51-79](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/reports/exporters.py#L51-L79)) dan Sheet `Data` XLSX telah memaksa `cell.data_type = "s"` ([exporters.py:336-337](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/reports/exporters.py#L336-L337)), tetapi Sheet `Analisis` ([exporters.py:351,365](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/reports/exporters.py#L351-L365)) menulis `str` mentah tanpa `WriteOnlyCell` bertipe `"s"`. Jika nilai `unit_tujuan`/`x_key` berasal dari teks berawalan `=`, Excel berpotensi menafsirkannya sebagai formula. |
| **SEC-04** | **LOW** | `[Terbukti dari Kode]` | **Startup Production Mengizinkan `REDIS_URL` Kosong (`P-05`)**<br>`validate_security_config()` ([security.py:213-218](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/security.py#L213-L218)) hanya memvalidasi skema jika `REDIS_URL` diisi. Jika `APP_ENV=production` tanpa `REDIS_URL`, `RateLimiter` diam-diam jatuh ke `InMemorySlidingWindowStore` per worker proses. |
| **SEC-05** | **LOW** | `[Terbukti dari Kode]` | **Belum Ada Job Purge Otomatis untuk `ip_pengirim_hash` (>30h) & Berkas `uploads/reports/` Kedaluwarsa**<br>`ip_pengirim_hash` memiliki indeks tanggal ([aspirations/models.py:134](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py#L134)), dan penghapusan berkas laporan kedaluwarsa di [reports/service.py:886-887](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/reports/service.py#L886-L887) hanya bersifat *lazy* saat `/download` dipanggil. Belum ada *scheduled cleanup*. |
| **SEC-06** | **LOW** | `[Terbukti dari Kode]` | **`Base.__repr__()` Belum Menyaring `nama_pelapor` & `nim_pelapor`**<br>[app/models/base.py:50-60](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/base.py#L50-L60) menyaring `_hash`, `kode_akses`, `email_pelapor`, `whatsapp_pelapor`, tetapi belum menyaring `nama_pelapor`/`nim_pelapor`/`judul`/`isi` jika objek ORM `Aspirasi` di-log via `repr()`. (`SensitiveDataFilter` tetap meredaksi key JSON terstruktur dan pola email UMS/token JWT.) |
| **SEC-07** | **INFO** | `[Terbukti dari Kode]` | **Kontrol Keamanan Inti Lainnya Terverifikasi Kuat:** Cookies `HttpOnly` + `Secure` + `SameSite`; stateful refresh token family revocation & anti-reuse ([auth/service.py:335-384](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/auth/service.py#L335-L384)); CSRF double-submit + Origin/Referer check ([auth/cookies.py:102-142](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/auth/cookies.py#L102-L142)); DB-live `RbacService` + BOLA PIC ownership; upload lampiran divalidasi ekstensi + *magic bytes* + UUID privat di luar webroot + path containment; anonymous search oracle guard ([workflow/repository.py:48-64](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/workflow/repository.py#L48-L64)); IP masking `/api/v1/public/aspirations*` ([app/main.py:39-47](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py#L39-L47)); pagination dibatasi `limit <= 100`; ekspor `audit-internal` terkunci pembuat (`403 FORBIDDEN_REPORT_OWNER`). |
| **SEC-08** | **INFO** | `[Belum Dapat Diverifikasi]` | Perilaku runtime **Cloudflare Turnstile eksternal**, **Redis produksi ber-TLS**, dan header `X-Forwarded-For` di balik *reverse proxy* live belum dapat diuji tanpa lingkungan deployment aktual. |

---

## 5. Temuan Integrasi Antarmodul

1. **`Classification -> Aspirations -> Workflow` (`[Terbukti Solid]`):**
   - `submit_aspiration` memverifikasi CAPTCHA -> commit aspirasi + `RiwayatStatus` + lampiran (`kategori_id=None`, `is_publik=False`) -> lalu memanggil `ClassificationService.classify_after_submit()` dalam isolasi transaksi sehingga kegagalan ML tidak membatalkan pengajuan ([aspirations/service.py:522-578](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/service.py#L522-L578)). Keputusan manusia tersimpan di `riwayat_validasi_klasifikasi` terpisah dari `prediksi_ml` yang immutable/append-only.
2. **`Workflow -> Case Management -> Dashboard` (`[Terbukti Solid]`):**
   - Definisi "Kasus Operasional" (`status_verifikasi == 'diteruskan_kasus' AND nomor_kasus IS NOT NULL`) dan rumus SLA breach (`tenggat_sla < now` saat aktif, `selesai_pada > tenggat_sla` saat selesai) identik di [dashboard/repository.py:46-75](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/dashboard/repository.py#L46-L75) dan [reports/repository.py:93-114](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/reports/repository.py#L93-L114).
3. **`Agenda Parlemen -> Dashboard Summary` (`[MEDIUM — Temuan Bug Logika Tanggal]`):**
   - `DashboardRepository.get_upcoming_agendas()` ([dashboard/repository.py:593-609](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/dashboard/repository.py#L593-L609)) hanya menyaring `status IN ('Terjadwal', 'Berlangsung')` dengan urutan `tanggal ASC` tanpa batas bawah `tanggal >= today_utc`. Agenda yang sudah lewat tanggalnya namun belum diubah ke `Selesai`/`Dibatalkan` akan muncul paling atas sebagai "Agenda Mendatang".
4. **`Agenda Parlemen & Audiensi -> Reports` & `Rekomendasi Isu -> Pemetaan Isu -> Reports` (`[Terbukti Konsisten]`):**
   - `GET /dashboard/issues/mapping` mendelegasikan langsung konteks & agregasi ke `ReportsService.resolve_context(ReportType.PEMETAAN_ISU)` dan `ReportsRepository`, memaksa mode privasi bebas PII (`standar-kelembagaan`).
5. **`Reports -> PDF / XLSX / CSV` (`[Terbukti Solid kecuali SEC-03]`):**
   - Pratinjau dan ketiga format ekspor mengambil snapshot dari `AnalyticsCore` dalam satu konteks waktu UTC yang sama (`asyncio.to_thread` non-blocking, tulis atomik lewat `.tmp` lalu `.replace()`).

---

## 6. Temuan Database & ORM (`24` Tabel)

- **Relasi, Foreign Key & Integritas Referensial (`[Terbukti dari Kode]`):**
  - Seluruh FK pada relasi pengguna aktor memakai `ondelete="SET NULL"`, kepemilikan anak (`lampiran`, `riwayat_status`, `prediksi_ml`, `sesi_pengguna`, `role_permissions`, `profil_*`, `audiensi_aspirasi`) memakai `CASCADE`, dan referensi master aktif pada `aspirasi` / `program_studi` / `rekomendasi_isu` memakai `RESTRICT` (plus pemeriksaan `is_master_referenced` di `master/repository.py` -> `409 MASTER_DATA_IN_USE`).
  - *Catatan minor:* `Aspirasi.lokasi_id` memakai `onupdate="RESTRICT"` sedangkan FK lain memakai `onupdate="CASCADE"`; `RiwayatPenugasan.pic_baru_id` memakai `ondelete="RESTRICT"` sehingga staf yang pernah ditugaskan sebagai PIC tidak bisa di-hard-delete.
- **Unique Constraint & Jebakan `UNIQUE + NULL` MySQL 8 (`[Terbukti Aman]`):**
  - `LokasiKejadian.lantai` (`String(50) NOT NULL DEFAULT ''`) dan `ProgramStudi.jenjang` (`String(20) NOT NULL DEFAULT ''`) menghindari duplikasi baris `NULL` pada `uq_lokasi_gedung_lantai` dan `uq_prodi_fakultas_nama_jenjang`.
- **UTC Handling & `ONLY_FULL_GROUP_BY` (`[Terbukti Aman]`):**
  - `register_mysql_utc_listener` menyetel `SET time_zone = '+00:00'` pada setiap koneksi DBAPI; repository melakukan konversi `_naive_utc()` untuk filter MySQL `DATETIME` dan `ensure_utc()` saat serialisasi Pydantic.
  - Seluruh `GROUP BY` di `dashboard/repository.py`, `reports/repository.py`, dan `advocacy/repository.py` mengelompokkan seluruh kolom non-agregat atau memakai subquery teragregasi (`_latest_ml_subquery`).
- **Eager Loading (N+1) & Konkurensi (`[Terbukti Aman]`):**
  - Semua query detail/list memakai `selectinload(...)` eksplisit.
  - Generasi unik `kode_pelacakan` (`ASP-UMS-*`) dan `nomor_kasus` (`KSS-*`) menggunakan `SAVEPOINT` (`session.begin_nested()`) + retry tangkap `IntegrityError`; mutasi kasus/promosi dan rotasi refresh token memakai `SELECT ... FOR UPDATE` (`with_for_update()`).
  - *Potensi minor (`LOW`):* `_generate_unique_issue_code` (`advocacy/service.py:504-514`) dan `nomor_dokumen` (`reports/service.py:644`) memakai cek/token acak 24-bit/32-bit tanpa *savepoint retry* — risiko bentrok sangat kecil namun belum ada fallback retry jika terjadi *unique collision* pada `uq_rekomendasi_kode`.

---

## 7. Test Coverage Berdasarkan Modul (`135` Test — `30` File)

| Modul / Area Uji | Jumlah Test & Berkas | Cakupan Positif, Negatif, Keamanan & Integrasi | Celah Test yang Teridentifikasi (`[Terbukti]`) |
| :--- | :--- | :--- | :--- |
| **Foundation, DB & Alembic** | `19` (`test_project_foundation`, `test_foundation_stabilization`, `test_database_schema`, `test_initial_seeding`, `test_phase220_wave41_*`) | Struktur 24 tabel, `TestDatabaseContext`, migrasi Alembic, health DB/Redis down, JSON log redaction, seeding idempoten | Beberapa test masih memverifikasi kompatibilitas kolom lama (`kampus`, `prodi`) sebagai bagian *Expand-and-Contract* |
| **Auth & Session** | `26` (`test_auth_login`, `test_auth_session`, `test_auth06_integration`, `test_auth07_hardening`, `test_auth07_refresh_rotation`) | Cookie flags, anti-enumeration timing, refresh rotation, reuse family revocation, concurrency lock, Redis Lua ZSET, prod startup validation | `test/test_auth06_integration.py` mengandalkan reset rate limiter & kondisi urutan terisolasi di fixture |
| **RBAC & Users** | `11` (`test_rbac_authorization`, `test_user_management`) | Matrix permission dinamis, anti-lockout admin terakhir, pencabutan sesi saat role/status berubah, CSRF | **Tidak ada test end-to-end dengan aktor `super_admin` sungguhan** membuat akun `koordinator`/`anggota`/`mahasiswa` via `/api/v1/users` (sehingga bug **SEC-01** lolos tanpa terdeteksi!) |
| **Master Data** | `12` (`test_meta_categories`, `test_phase220_wave43_master_data_crud`) | CRUD 4 domain (`koordinator`), tolak `anggota`/`mahasiswa`/`super_admin`, integritas FK & `MASTER_DATA_IN_USE` | — |
| **Aspirations & Public Tracking** | `11` (`test_phase220_wave42_aspiration_submit_track`) | 3 model submit, upload PDF/gambar + magic bytes, konklurensi tiket, 2FA tracking, expired 30h (`410`), per-ticket brute force, anonim contact redaction | — (Endpoint `survey` & `statistics` belum ada sehingga belum diuji) |
| **Workflow & Attachments** | `9` (`test_phase220_wave44_workflow`, `test_workflow_attachments_and_filters`) | Verifikasi intake, promote concurrent, PIC assign/reassign + BOLA, timeline, attachment download BOLA + path traversal | Belum ada skenario khusus untuk `is_rahasia=True` (karena P-02 masih nonaktif) |
| **Classification (ML + HITL)** | `23` (8 berkas di `test/classification/`) | Preprocessing PySastrawi, checksum manifest, graceful degradation, HITL approve/correct/manual, reclassify append-only, evaluasi dataset & calibrated probabilities | Beberapa test memutasi singleton `default_model_registry` (`unload()` / `load_from_settings()`), berpotensi sensitif urutan bila dijalankan paralel (`pytest -n`); *saat ini run serial 135/135 aman* |
| **Dashboard Summary & Team** | `2` (`test_dashboard_team_and_summary`) | KPI agregasi, tren, filter periode/dimensi, tim utilisasi & pembatasan kombinasi `period` + `date_from`/`date_to` | Belum menguji filter agenda kedaluwarsa (`tanggal < today`) di `agenda_mendatang` |
| **Reports & Export** | `4` (`test_reports_analytics_and_export`) | 5 tipe laporan, preview == export parity, formula injection CSV, Unicode PDF, `audit-internal` owner lock (`403`), expiry `410`, path traversal | Belum menguji formula cell pada XLSX sheet `Analisis` |
| **Advocacy** | `5` (`test_advocacy_audiences`, `test_advocacy_management`) | CRUD Audiensi (+ M:N pivot), Bank Isu, Pemetaan Isu parity, Agenda Parlemen -> Dashboard & Reports, RBAC & CSRF | Belum menguji tabrakan kode unik auto-generated `ISU-*` secara konkluren |
| **E2E Cross-Module** | `4` (`test_e2e_full_lifecycle`) | Alur penuh submit -> ML -> HITL -> verifikasi -> promote -> PIC -> selesai + 30d -> tracking -> `/my/aspirations` -> attachment | Belum mencakup jalur penuh `Advocacy + Reports` sesudah kasus selesai dalam satu test E2E gabungan |

---

## 8. Daftar Risiko Berdasarkan Prioritas

1. **[HIGH — Block Operasional] SEC-01 (`users/service.py` + `rbac/policies.py`):** `super_admin` selalu gagal `403 FORBIDDEN_ROLE_ESCALATION` saat membuat/mengubah user menjadi `koordinator`, `anggota`, atau `mahasiswa`.
2. **[HIGH — Block Integrasi Frontend] Kesenjangan Kontrak Web ↔ Backend:** Frontend belum menyelaraskan `BACKEND_PERMISSIONS` (16 vs 12), role `super_admin`, alur tracking `POST /track` dengan `kode_akses`, form `/api/v1/meta/*` + Turnstile + `multipart`, serta selisih wrapper `meta` vs `pagination`.
3. **[MEDIUM — Kontrak & Integritas Data] Endpoint Target yang Belum Tersedia (`survey` & `statistics`) + `total_pages` `0` vs `1` + Drift `api-contract.md` & docstring `D-09`.**
4. **[MEDIUM — Operasional/ML] `InconsistentVersionWarning` (`scikit-learn 1.6.1` vs `1.9.1`)** pada `pipeline_aspirasi_ums.joblib`, **agenda lampau muncul di `agenda_mendatang`**, **XLSX sheet `Analisis` tanpa `data_type="s"`**, dan **belum seragamnya guard `is_rahasia`** jika `P-02` nanti disetujui.
5. **[LOW — Hardening Lanjutan] `REDIS_URL` opsional di check startup prod (`P-05`)**, **tidak adanya job pembersih `ip_pengirim_hash` >30h & file `uploads/reports/` kedaluwarsa**, **`Base.__repr__()`**, dan **deklarasi OpenAPI error status pada `auth`/`users`**.

---

## 9. Daftar Pekerjaan Sebelum Integrasi Frontend

1. **Perbaiki Guard Role Escalation `super_admin` (`SEC-01`):** Sesuaikan `_ensure_no_role_escalation` di `app/modules/users/service.py` agar pemegang `user.manage` berperan `super_admin` dapat membuat/menugaskan peran operasional (`koordinator`, `anggota`, `mahasiswa`, `super_admin`), tetap memblokir aktor non-`super_admin` dari eskalasi, dan tambahkan test langsung dengan aktor `super_admin`.
2. **Finalisasi Kontrak Respon Paginasi & Daftar Kosong:** Putuskan apakah endpoint `advocacy` & `reports` tetap memakai `pagination` (dokumentasikan eksplisit pada kontrak frontend) atau diseragamkan ke `meta`, serta seragamkan `total_pages` ketika `total_items == 0`.
3. **Pastikan Kebutuhan Endpoint `OPEN-04` (`POST .../survey`) & `/public/aspirations/statistics`:** Implementasikan dua endpoint target `DECIDED` ini jika halaman `/aspirasi/lacak` (fitur survei) dan `/aspirasi/statistik` ikut diintegrasikan pada gelombang frontend awal.
4. **Perbaiki Filter `get_upcoming_agendas` & XLSX `Analisis`:** Tambahkan filter `AgendaParlemen.tanggal >= today_utc` untuk status `Terjadwal` (atau definisi jelas agenda aktif) serta set `WriteOnlyCell(..., data_type="s")` pada semua string sel Sheet `Analisis` dan `Ringkasan`.
5. **Re-export / Sinkronkan `pipeline_aspirasi_ums.joblib` dengan versi `scikit-learn 1.9.1`** agar bebas `InconsistentVersionWarning` di produksi, dan selaraskan docstring `classification` + `docs/api-contract.md` §5.2 (`[Implemented]`).

---

## 10. Rekomendasi Urutan Pengerjaan Berikutnya (Setelah Persetujuan)

1. **Gelombang Perbaikan Pra-Integrasi Backend (Quick Fix & Hardening Ringan):**
   - Perbaikan `SEC-01` (`super_admin` di `users/service.py` + test eksplisit `super_admin`), perbaikan `get_upcoming_agendas`, XLSX `data_type="s"`, dan opsi penyeragaman/dokumentasi `meta` vs `pagination` + `total_pages`.
   - Implementasi opsional `POST /api/v1/public/aspirations/{kode_pelacakan}/survey` & `GET /api/v1/public/aspirations/statistics` (jika dibutuhkan langsung oleh UI publik).
   - Sinkronisasi `docs/api-contract.md` §5.2 dan re-simpan artifact ML pada `scikit-learn` versi aktif.
2. **Gelombang Integrasi Frontend (Tahap 8):**
   - **Langkah 8.1 — Sinkronisasi Fondasi Auth & RBAC Frontend:** Perbarui `BACKEND_PERMISSIONS` (16 kode), `KNOWN_ROLES` (`super_admin`), dan BFF proxy generik `/api/v1/*`.
   - **Langkah 8.2 — Portal Publik & Akun Mahasiswa:** Hubungkan `/aspirasi/kirim` (`/api/v1/meta/*`, 3 mode, Turnstile, `multipart`, modal `kode_akses` 1x), `/aspirasi/lacak` (`POST /api/v1/public/aspirations/track`), `/aspirasi/progres`, dan riwayat akun (`/my/aspirations`).
   - **Langkah 8.3 — Dashboard Operasional & Advokasi:** Migrasikan `/dashboard/*` dari in-memory `repository.ts` ke `/api/v1/dashboard/*` (summary, aspirations, classification HITL, cases, team, advocacy, reports export/download) dan tambahkan UI `/admin/meta/*` (`koordinator`) + `/users` (`super_admin`).

---

## Bukti Non-Mutasi & Verifikasi Akhir
- `.\.venv\Scripts\python.exe -m pytest -v`: **`135 passed, 0 failed, 0 skipped, 8 warnings`** (`228.83s`).
- `.\.venv\Scripts\python.exe -m alembic check`: **`No new upgrade operations detected.`** (`exit code 0`, head `1a2b3c4d5e08`).
- `LEFTOVER_PYTEST_DBS`: `[]`; `db_pengaduan_aspirasi` tetap pada `1a2b3c4d5e08` (`aspirasi = 0`).
- `git status --short` backend dan frontend (`165` item) tidak mengalami mutasi selama seluruh proses audit.
