# Final Integration Audit Report — Phase 8.2

**Proyek:** Sistem Manajemen Aspirasi Mahasiswa DPM Universitas Muhammadiyah Surakarta (UMS)  
**Tanggal Audit:** 2026-12-12  
**Sifat Audit:** *Read-Only Code, Contract, Security, Database & Integration Audit* (tanpa modifikasi kode sumber, migrasi, `.env`, artefak ML, maupun database development)

---

## A. Executive Summary

- **Status Keseluruhan Phase 8.2:** Secara inti arsitektur dan implementasi backend (Phase 8.2.1: `unit_tujuan` berbasis database, 17 permission RBAC, proteksi integritas historis/ML) serta frontend (Phase 8.2.2–8.2.4: Master Data 5 tab, Global User Management, dan perbaikan *Gap 4* shell/sidebar) **telah berjalan konsisten dengan kontrak**, **namun terdapat 1 temuan keamanan `HIGH`** pada pembukaan endpoint `GET /api/v1/meta/target-units` tanpa autentikasi serta beberapa temuan tingkat `MEDIUM`/`LOW` yang perlu diperhatikan sebelum Phase 8.3 dilanjutkan.
- **Tingkat Kesiapan Integrasi:** **PASS WITH CONDITIONS / READY WITH CONDITIONS**
  - Lapisan **Auth + RBAC + BFF Proxy + Master Data Admin + Global User Management** terintegrasi langsung ke FastAPI `/api/v1/*` dengan CSRF double-submit dan `{ data, meta }`.
  - Lapisan **Portal Aspirasi Publik (`/aspirasi/*`)** serta **11 halaman operasional dashboard Komisi I** masih memakai endpoint prototype Next.js/data statis sesuai pentahapan menuju Phase 8.3–8.5.
- **Temuan Paling Kritis (`HIGH`):**
  - **`AUD-82-01` (HIGH):** `GET /api/v1/meta/target-units` (`app/modules/master/router.py:135-148`) masih dipasang pada `public_meta_router` **tanpa autentikasi maupun RBAC**, sehingga daftar unit tujuan internal (`id`, `kode`, `nama`, `deskripsi`) dapat diakses secara anonim maupun oleh role `mahasiswa`. Frontend `src/features/master/services/metadataService.ts` (`fetchPublicTargetUnits` & `fetchPublicMetadataBundle`) juga memanggilnya sebagai *unauthenticated bundle*.
- **Rekomendasi Kelanjutan:**
  1. Pindahkan endpoint daftar dropdown `target-units` dari `public_meta_router` ke rute internal terautentikasi berizin (`require_any_permission(...)`), dan pisahkan dari `fetchPublicMetadataBundle()` di frontend sebelum memulai Phase 8.3 agar tidak pernah terikat ke form publik `/aspirasi/kirim`.
  2. Terapkan migrasi `alembic upgrade head` (`1a2b3c4d5e09`) dan tambahkan mekanisme seed opsional `SEED_SUPER_ADMIN_*` (di luar audit) agar pengujian manual `/dashboard/users` dapat dijalankan di lingkungan lokal.
  3. Perbaiki berkas `.next/dev/types/validator.ts` yang terkorupsi akibat proses `next dev` sebelum build/verifikasi TypeScript CI berikutnya.

---

## B. Repository Integrity

Verifikasi `git status --short`, branch, dan commit terakhir tepat sebelum audit dimulai:

| Aspek | Repository Backend | Repository Frontend |
| :--- | :--- | :--- |
| **Lokasi** | `D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa` | `D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa` |
| **Branch** | `main` | `main` |
| **Commit Terakhir** | `a617837` (`feat: advokasi, report dan merapikan`) | `7f7b75a` (`feat(skills): install ui-ux-pro-max and design skills suite from nextlevelbuilder`) |
| **Perubahan Lokal (Pre-Audit)** | 35 modified files (`app/`, `docs/`, `test/`), 4 untracked entries (`alembic/versions/1a2b3c4d5e09_add_unit_tujuan_master_and_permission.py`, `app/modules/master/query_helpers.py`, `docs/implementation/`, `test/test_target_units_master.py`) | 78 modified/deleted files + untracked directories (`src/app/api/`, `src/app/dashboard/{master,users,...}/`, `src/features/{master,users,auth,dashboard}/`, `test/`, `docs/`, `GEMINI.md`) |
| **Status File Audit** | `docs/audit/phase-8.2-final-integration-audit.md` belum ada sebelumnya (`False`) | Tidak ada file audit sebelumnya (`False`) |
| **Konfirmasi Read-Only** | **Nihil modifikasi kode sumber, migrasi, `.env`, `.joblib`, maupun database development.** Hanya menambah dokumen laporan baru `docs/audit/phase-8.2-final-integration-audit.md`. | **Nihil modifikasi file pada repository frontend selama audit.** |

---

## C. Backend Audit

### C.1 Arsitektur Modular Monolith & RBAC (`17` Permissions)
- **Router Mounting (`app/main.py:141-153`):** Seluruh modul terdaftar di bawah prefix `/api/v1`: `v1_health_router`, `advocacy_router`, `aspirations_router`, `master_router`, `dashboard_router`, `reports_router`, `workflow_router`, `classification_router`, `auth_router`, dan `users_router` (**56 OpenAPI paths, 86 operations**).
- **Middleware Privasi & Keamanan (`app/main.py:42-116`):**
  - `RequestContextLoggingMiddleware` secara eksplisit memasking `client_ip` (`None`) untuk prefix `/api/v1/public/aspirations`.
  - `SecurityHeadersMiddleware` menambahkan `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`.
- **RBAC (`app/modules/rbac/{constants,policies,service}.py`):**
  - Terdefinisi tepat **17 permission** pada `PermissionCode` (`aspiration.{create,view,verify,assign,update,resolve}`, `case.view_own`, `classification.validate`, `dashboard.view`, `advocacy.manage`, `report.export`, `user.manage`, `master.{fakultas,prodi,lokasi,kategori,unit_tujuan}.manage`).
  - Evaluasi dilakukan secara *live* dari database melalui `RbacService.resolve_context` (`app/modules/rbac/service.py:45-79`) yang fail-closed terhadap akun `deleted_at != NULL`, `status_aktif = False`, maupun role tidak dikenal/nonaktif (`FORBIDDEN_PERMISSION` / `FORBIDDEN_ROLE`).
  - **Pemisahan `super_admin`:** Pada `DEFAULT_ROLE_PERMISSION_MATRIX` (`app/modules/rbac/policies.py:173-203`), `super_admin` hanya memiliki `user.manage` (0 izin master data, 0 izin dashboard/workflow/advokasi). `master.unit_tujuan.manage` dan keempat izin `master.*.manage` lainnya diberikan **eksklusif kepada `koordinator`**.
  - **BOLA / Kepemilikan Kasus:** `RbacService.ensure_case_access` (`app/modules/rbac/service.py:135-154`) membatasi aktor tanpa `aspiration.view` (`anggota`) agar hanya dapat mengakses kasus dengan `assignee_id == context.user.id` (`403 FORBIDDEN_CASE_OWNER`), sementara `get_my_aspiration_detail` (`app/modules/aspirations/service.py:800-809`) mengunci kueri pada `pelapor_id == current_user.id`.

### C.2 Matriks Endpoint Backend × Role × Permission (Ringkasan Kritis)

| Kelompok Endpoint | Method | Auth / Dependency | Permission Wajib | CSRF Mutation | `super_admin` | `koordinator` | `anggota` | `mahasiswa` | Anonim / Publik |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `/api/v1/health` | `GET` | Publik | — | — | Ya | Ya | Ya | Ya | Ya |
| `/api/v1/auth/{login,refresh,logout}` | `POST` | Publik / Cookie Refresh | — | Ya (refresh/logout dgn cookie) | Ya | Ya | Ya | Ya | Ya |
| `/api/v1/auth/me` | `GET` | `CurrentUser` | — | — | Ya | Ya | Ya | Ya | 401 |
| `/api/v1/users*` (`list`, `detail`, `create`, `patch`, `put role`, `patch status`) | `GET/POST/PATCH/PUT` | `ManageUsersAuth` | `user.manage` | Ya (`require_csrf`) | **Ya** | 403 | 403 | 403 | 401 |
| `/api/v1/meta/{categories,faculties,study-programs,locations}` | `GET` | Publik *(Tanpa Auth)* | — | — | Ya | Ya | Ya | Ya | Ya |
| **`/api/v1/meta/target-units`** | `GET` | **Publik *(Tanpa Auth)*** *(Temuan `AUD-82-01`)* | **Tidak Ada** | — | **Ya** | **Ya** | **Ya** | **Ya** | **Ya *(Temuan)*** |
| `/api/v1/admin/meta/faculties*` | `GET/POST/PATCH/DELETE` | `ManageFacultyAuth` | `master.fakultas.manage` | Ya | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/admin/meta/study-programs*` | `GET/POST/PATCH/DELETE` | `ManageStudyProgramAuth` | `master.prodi.manage` | Ya | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/admin/meta/locations*` | `GET/POST/PATCH/DELETE` | `ManageLocationAuth` | `master.lokasi.manage` | Ya | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/admin/meta/categories*` | `GET/POST/PATCH/DELETE` | `ManageCategoryAuth` | `master.kategori.manage` | Ya | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/admin/meta/target-units*` | `GET/POST/PATCH/DELETE` | `ManageTargetUnitAuth` | `master.unit_tujuan.manage` | Ya | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/public/aspirations` | `POST` | `OptionalCurrentUser` | — | Ya (jika ada sesi) | Ya | Ya | Ya | Ya | Ya |
| `/api/v1/public/aspirations/track`, `GET .../statistics`, `GET /public/aspirations`, `POST .../{ticketCode}/survey` | `GET/POST` | Publik / 2FA atau `OptionalCurrentUser` | — | Ya (survey dgn sesi) | Ya | Ya | Ya | Ya | Ya |
| `/api/v1/my/aspirations*` | `GET` | `CurrentUser` (`pelapor_id == user.id`) | — | — | Milik sendiri | Milik sendiri | Milik sendiri | **Milik sendiri** | 401 |
| `/api/v1/dashboard/aspirations` (`GET`) & `/{id}` (`GET`) | `GET` | `AspirationViewAuth` | `aspiration.view` | — | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/dashboard/aspirations` (`POST`) | `POST` | `AspirationCreateAndVerifyAuth` | `aspiration.create` + `aspiration.verify` | Ya | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/dashboard/aspirations/{id}` (`PATCH`) | `PATCH` | `AspirationVerifyAuth` | `aspiration.verify` | Ya | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/dashboard/aspirations/{id}/promote` | `POST` | `AspirationAssignAuth` | `aspiration.assign` | Ya | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/dashboard/aspirations/{id}/classification*` & `/reclassify` | `GET/POST` | `ClassificationValidateAuth` | `classification.validate` | Ya (POST) | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/dashboard/cases` & `/{id}` & `/{id}/history` & `attachments/{id}/download` | `GET` | `CaseReadAuth` | `aspiration.view` OR `case.view_own` (BOLA PIC) | — | 403 | **Ya** (semua) | **Ya** (PIC saja) | 403 | 401 |
| `/api/v1/dashboard/cases/{id}/assign` | `POST` | `AspirationAssignAuth` | `aspiration.assign` | Ya | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/dashboard/cases/{id}` | `PATCH` | `CaseUpdateAuth` | `aspiration.update` OR `aspiration.resolve` (+ guard resolve & BOLA PIC) | Ya | 403 | **Ya** | **Ya** (hanya progres PIC sendiri) | 403 | 401 |
| `/api/v1/dashboard/summary` & `/team` | `GET` | `DashboardViewAuth` | `dashboard.view` | — | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/dashboard/{audiences,issues,agendas}*` | `GET/POST/PATCH/DELETE` | `AdvocacyManageAuth` | `advocacy.manage` | Ya | 403 | **Ya** | 403 | 403 | 401 |
| `/api/v1/dashboard/reports/*` | `GET/POST` | `ReportExportAuth` | `report.export` | Ya (POST export) | 403 | **Ya** | 403 | 403 | 401 |

### C.3 User Management & Anti-Escalation (`app/modules/users/service.py`)
- `_ensure_no_role_escalation` (`lines 149-174`): HANYA `super_admin` aktif dengan `user.manage` yang dapat mengangkat/mengelola role `super_admin`; aktor lain (meski secara eksplisit diberi `user.manage`) tetap diblokir `403 FORBIDDEN_ROLE_ESCALATION` jika mencoba menunjuk `super_admin` atau permission melebihi haknya.
- Anti-Lockout (`lines 250-297`): Menolak `409 CANNOT_DEACTIVATE_SELF`, `409 CANNOT_DEMOTE_SELF`, dan `409 LAST_ADMIN_PROTECTED` pada pengelola `user.manage` aktif terakhir.
- Perubahan role dan penonaktifan memanggil `SessionRepository.revoke_all_for_user()` sebelum commit (`lines 459, 501`). Tidak ada endpoint *hard delete* pengguna maupun *admin password reset* yang melampaui kontrak.

### C.4 Master Data, Unit Tujuan & Integrasi ML/Workflow/Reports
- **Keunikan & Lock `unit_tujuan`:** `alembic/versions/1a2b3c4d5e09` (`lines 81-83`) memasang `uq_unit_tujuan_kode`, `uq_unit_tujuan_nama`, dan `uq_unit_tujuan_ml_class` permanen (tidak mengizinkan reuse pasca soft-delete). `MasterDataService` (`app/modules/master/service.py:196-231`) menangani `IntegrityError` menjadi HTTP `409 TARGET_UNIT_CODE_ALREADY_EXISTS` / `TARGET_UNIT_NAME_ALREADY_EXISTS`, mengunci perubahan `kode` dengan `409 TARGET_UNIT_CODE_LOCKED` bila `ml_class_label` terisi atau unit telah direferensikan, serta menolak soft-delete (`409 MASTER_DATA_IN_USE`) bila direferensikan oleh `aspirasi`, `audiensi`, `rekomendasi_isu`, `prediksi_ml`, atau `riwayat_validasi_klasifikasi`.
- **Artefak ML & Resolusi:** Verifikasi langsung `pipeline_aspirasi_ums.joblib` menunjukkan `clf.estimators_[2].classes_` berjumlah **13 kelas dan identik 100%** dengan `CANONICAL_TARGET_UNITS`. `ClassificationService._build_prediction_row` (`lines 240-297`) memanggil `ClassificationRepository.resolve_target_unit_for_ml` berdasarkan `ml_class_label` (tidak pernah mencocokkan unit baru ber-`ml_class_label = NULL`), mempertahankan `prediksi_unit_tujuan` mentah + `prob_unit_tujuan`, menyetel `prediksi_unit_tujuan_id = NULL` saat unresolved/nonaktif, dan menulis marker `TARGET_UNIT_LABEL_UNRESOLVED` / `TARGET_UNIT_INACTIVE` di `pesan_error_ringkas`.
- **HITL Guard (`classification_service.py:534-567`):** Keputusan `APPROVED` ditolak `409 PREDICTED_TARGET_UNIT_INACTIVE` / `PREDICTED_TARGET_UNIT_UNRESOLVED` jika unit prediksi nonaktif atau belum terpetakan; keputusan `CORRECTED` tidak pernah menimpa `prediksi_ml` mentah.
- **Agregasi Lintas Waktu & Snapshot Historis:** Query `dashboard`, `reports`, dan `advocacy` mengelompokkan statistik memakai `build_target_unit_grouping` (`app/modules/master/query_helpers.py:68-84`) berdasarkan `unit_tujuan_id`, sementara kolom string `aspirasi.unit_tujuan`, `audiensi.unit_tujuan`, dan `rekomendasi_isu.unit_tujuan` tetap tidak diubah secara massal ketika nama master diedit.
- **Database & Alembic:** `alembic heads` berada pada `1a2b3c4d5e09 (head)` dengan `down_revision = 1a2b3c4d5e08`. Database development (`db_pengaduan_aspirasi`) masih berada pada `1a2b3c4d5e08` (sengaja belum dimigrasi selama audit *read-only*), sehingga `alembic check` terhadap target `.env` melaporkan `Target database is not up to date`. Pada DB pengujian terisolasi (`db_pengaduan_aspirasi_pytest`), pengujian migrasi & skema `test_phase220_wave41_data_model_migrations.py` dan `test_target_units_master.py` terverifikasi lulus penuh.

---

## D. Frontend Audit

- **BFF Proxy & HTTP Client (`src/app/api/v1/[...path]/route.ts`, `src/features/auth/server/bffAuthProxy.ts`, `src/features/auth/services/httpClient.ts`):**
  - General BFF proxy melakukan validasi path (mencegah open-proxy traversal), meneruskan `Cookie`, `Origin`, `Referer`, `X-CSRF-Token`, `Set-Cookie`, dan men-stream request multipart serta response JSON/biner tanpa mengekspos `INTERNAL_API_BASE_URL` ke browser.
  - `requestJson()`, `requestBlob()`, dan `requestMultipart()` menggunakan `credentials: "include"`, injeksi `X-CSRF-Token` pada mutasi, dan *single-flight* silent refresh `POST /api/v1/auth/refresh` saat `401`.
- **RBAC, Route Protection & Perbaikan *Gap 4*:**
  - `src/features/auth/permissions.ts`: Tersinkronisasi dengan seluruh **17 permission** backend (`BACKEND_PERMISSIONS`), `DASHBOARD_ENTRY_PERMISSIONS` (`lines 26-35`), dan `getDefaultDashboardPath` (`lines 315-317`).
  - `CoordinatorShell.tsx` (`lines 222, 136-163, 290-345`): Membuka akses shell untuk `DASHBOARD_ENTRY_PERMISSIONS` (sehingga `super_admin` tidak lagi diblokir ke `/login`), menyesuaikan badge peran (`Super Admin • Manajemen Akun`), menonaktifkan tautan `/dashboard/akun` bagi peran tanpa izin (`canAccessAccountPage`), dan mengalihkan akses langsung ke `/dashboard` oleh role non-koordinator menggunakan `getDefaultPostLoginRoute(user)`.
  - `CoordinatorSidebar.tsx` (`lines 145-160, 274-284, 576-667`): Menambahkan grup `"ADMINISTRASI"` (`/dashboard/master`, `/dashboard/users`), menyaring seluruh menu berdasarkan `canAccessDashboardPath`, menyembunyikan grup kosong, dan menonaktifkan tautan `/dashboard/akun` di footer saat `canAccessAccountPage = false`.
- **Master Data (`/dashboard/master`):** `MasterDataWorkspace.tsx` menampilkan tab domain sesuai permission `master.*.manage`, memakai `adaptBackendPagination`, menyediakan filter/search/sort/`include_deleted`, menampilkan detail referensi relasional, mengunci input `kode` untuk unit berstatus `is_ml_canonical = true`, dan menampilkan catatan ML untuk `Kategori` & `Unit Tujuan`. *(Catatan: untuk unit non-kanonik yang sudah direferensikan, pembatasan `kode` ditegakkan server melalui `409 TARGET_UNIT_CODE_LOCKED` dan ditampilkan ke UI karena `AdminTargetUnitResponse` list belum menyertakan flag `is_referenced` — temuan `AUD-82-04`.)*
- **Global User Management (`/dashboard/users`):** `UsersManagementWorkspace.tsx` terlindungi `<ProtectedRoute requiredPermissions={[BACKEND_PERMISSIONS.USER_MANAGE]}>`, hanya mengelola daftar/detail/buat/edit profil/ubah role/ubah status akun global. Terkonfirmasi **nihil** referensi ke `/dashboard/tim`, `/dashboard/penugasan`, `aspiration.assign`, *hard delete* user, maupun *admin password reset*.
- **Portal Aspirasi Publik (`/aspirasi/*`):** Halaman `/aspirasi/kirim`, `/aspirasi/lacak`, `/aspirasi/progres`, dan `/aspirasi/statistik` **belum dimigrasikan ke backend FastAPI `/api/v1/*`** (merupakan cakupan **Phase 8.3**). Khususnya `/aspirasi/kirim` masih memakai `fetch(apiUrl(API_ENDPOINTS.public.aspirations))` (`/api/public/aspirations` prototype in-memory) dengan dropdown lokal `categoryIndex`/`campusIndex` dan tanpa `/api/v1/meta/*` maupun CAPTCHA Turnstile. Namun terkonfirmasi `/aspirasi/kirim` **tidak** menampilkan dropdown `unit_tujuan`.

---

## E. Public vs Internal Data Security

| Data / Endpoint | Public Access | Internal Access | Expected Policy | Actual Result |
| :--- | :--- | :--- | :--- | :--- |
| **`GET /api/v1/meta/target-units`** | **Terbuka (Tanpa Login)** | Semua Staf | **Hanya internal terautentikasi** (Unit Tujuan adalah data operasional internal DPM; mahasiswa tidak boleh memilih/mengintip rute internal). | **NON-COMPLIANT (`AUD-82-01` HIGH):** Terpasang di `public_meta_router` (`master/router.py:135-148`) & dipanggil oleh `fetchPublicTargetUnits` (`metadataService.ts`). |
| **`GET/POST/PATCH/DELETE /api/v1/admin/meta/target-units*`** | Ditolak (`401`) | `koordinator` (`master.unit_tujuan.manage`), role lain `403` | Eksklusif `master.unit_tujuan.manage`; nol akses publik/`mahasiswa`/`anggota`/`super_admin`. | **COMPLIANT:** Ditegakkan via `ManageTargetUnitAuth` + `require_csrf`. |
| **`GET /api/v1/meta/{faculties,study-programs,locations,categories}`** | Terbuka (`GET` read-only aktif) | Semua | Metadata formulir formulir publik (`faculties`, `study-programs`, `locations`) & katalog aktif read-only non-PII. | **COMPLIANT:** Mengembalikan hanya item `is_active=True` & `deleted_at IS NULL`. |
| **`POST /api/v1/public/aspirations`** | Terbuka + Turnstile + RL (`5/15m`) | Opsional login + CSRF | Mahasiswa dilarang mengirim `unit_tujuan`, `unit_tujuan_id`, `kategori_id`, `is_publik`; tidak ada kebocoran `unit_tujuan` di respons. | **COMPLIANT:** `PublicAspirationCreateRequest` (`extra="forbid"`) menolak field terlarang; aspirasi disimpan dengan `unit_tujuan=NULL`; `PublicAspirationCreateResponse` bebas `unit_tujuan` & PII. |
| **Form `/aspirasi/kirim` (UI Frontend)** | Terbuka | Opsional | Tidak boleh menampilkan field `unit_tujuan`. *(Catatan: jalur target Phase 8.3 harus memanggil `/api/v1/public/aspirations`.)* | **UI COMPLIANT / PROTO-API LEAK RISK:** UI tidak menampilkan `unit_tujuan`, tetapi masih mengirim ke prototype `/api/api/public/aspirations/route.ts` yang di server Next.js in-memory (`lines 9-17`) masih memetakan `targetUnit` dummy *(pending Phase 8.3)*. |
| **`POST /api/v1/public/aspirations/track` & `GET /api/v1/public/aspirations`** | Publik (2FA / `is_publik=True`) | Internal | Sesuai `business-rules.md` §6.3: tampilkan `unit_tujuan` *(bila sudah ditetapkan internal)* tanpa pernah membocorkan `prediksi_ml` mentah, `kode_akses_hash`, catatan internal (`tampil_publik=false`), atau PII. | **COMPLIANT:** `aspirations/service.py` memproyeksikan `asp.unit_tujuan` (selalu `NULL` sampai divalidasi/ditetapkan manusia; `classify_after_submit` hanya menulis ke `prediksi_ml`). |
| **`GET /api/v1/my/aspirations*`** | Ditolak (`401`) | `CurrentUser` (`pelapor_id == user.id`) | Hanya milik pelapor sendiri (termasuk kiriman anonimnya); bebas catatan internal & prediksi ML mentah. | **COMPLIANT:** Dikunci pada `pelapor_id == current_user.id`. |
| **`GET /api/v1/users*`** | Ditolak (`401`) | Eksklusif `user.manage` (`super_admin`) | Administrasi akun global tanpa membocorkan password hash atau mencampuri kasus/penugasan Komisi I. | **COMPLIANT:** `ManagedUserResponse` ter-sanitasi + `ManageUsersAuth`. |

---

## F. Backend–Frontend Integration Matrix

| Fitur | Endpoint Backend | Service / Implementasi Frontend | Status Integrasi | Temuan |
| :--- | :--- | :--- | :--- | :--- |
| **Auth & Session Lifecycle** | `/api/v1/auth/{login,refresh,logout,me}` | `authService.ts`, `AuthContext.tsx`, `bffAuthProxy.ts` | **READY** | Lulus integrasi & silent refresh single-flight. |
| **General Same-Origin Proxy & RBAC** | `/api/v1/[...path]` + 17 Permission | `api/v1/[...path]/route.ts`, `permissions.ts`, `ProtectedRoute.tsx` | **READY** | Sinkron 17 permission & `super_admin` *Gap 4* tertutup. |
| **Master Data Admin (5 Domain)** | `/api/v1/admin/meta/{faculties,study-programs,locations,categories,target-units}*` | `masterAdminService.ts`, `MasterDataWorkspace.tsx` (`/dashboard/master`) | **READY WITH MINOR UX NOTE** | Terintegrasi penuh (`{data, meta}`, CSRF, 409). Minor UX `AUD-82-04`: `kode` non-ML referenced baru ditolak saat submit (`409`). |
| **Public Metadata Dropdowns (4 Domain + Target Units)** | `/api/v1/meta/{faculties,study-programs,locations,categories,target-units}` | `metadataService.ts` | **CONDITIONAL (`AUD-82-01`)** | 4 metadata publik siap dipakai Phase 8.3; `target-units` di `metadataService.ts` harus dipindah ke layanan internal. |
| **Global User Management** | `/api/v1/users*` (`GET/POST/PATCH/PUT`) | `userAdminService.ts`, `UsersManagementWorkspace.tsx` (`/dashboard/users`) | **READY** | Terpisah ketat dari `/dashboard/tim` & `/dashboard/penugasan`. |
| **Public Aspiration Submission & 2FA Tracking** | `/api/v1/public/aspirations*`, `/api/v1/my/aspirations*` | `src/app/aspirasi/{kirim,lacak,progres,statistik}/page.tsx` | **PROTOTYPE (Phase 8.3)** | Belum dimigrasikan; masih memanggil `/api/public/*` atau data statis (`AUD-82-02`). |
| **Dashboard Summary, Intake, Cases, Team & Assignment** | `/api/v1/dashboard/{summary,aspirations,cases,team}*` | `/dashboard/{page,aspirasi,kasus,penugasan,tim,live-board,kinerja}` | **PROTOTYPE (Phase 8.4)** | Masih memanggil `/api/dashboard/*` prototype dengan CSRF & `requestJson`. |
| **Advocacy & Reports Export** | `/api/v1/dashboard/{audiences,issues,agendas,reports}*` | `/dashboard/{audiensi,bank-isu,pemetaan-isu,laporan}` | **PROTOTYPE (Phase 8.5)** | Masih memanggil `/api/dashboard/*`; `requestBlob` siap untuk Phase 8.5. |

---

## G. End-to-End Scenario Results

| Skenario | Deskripsi | Status | Tingkat Pembuktian |
| :--- | :--- | :---: | :--- |
| **A — Mahasiswa Mengajukan Aspirasi** | Backend `POST /api/v1/public/aspirations` (3 model identitas, `extra="forbid"`, commit sebelum ML ke `prediksi_ml` tanpa mengubah `aspirasi.unit_tujuan`) vs Frontend `/aspirasi/kirim` | **PARTIAL** | Backend terbukti **Automated Test** (`test_phase220_wave42` & `test_wave452_ml_integration_hitl.py`); Frontend `/aspirasi/kirim` masih prototype `/api/public/aspirations` (belum Phase 8.3) — terbukti via *Source Inspection*. |
| **B — Koordinator Memvalidasi Aspirasi** | Validasi HITL kategori, urgensi, & Unit Tujuan + koreksi manual tanpa menimpa label mentah ML + mempertahankan snapshot | **PASS** *(Backend)* / **NOT INTEGRATED** *(UI 8.4)* | Backend terbukti **Automated Test** (`test_wave452_ml_integration_hitl.py`, `test_ml_pipeline_integration.py`, `test_target_units_master.py`). UI `/dashboard/aspirasi/[id]` belum Phase 8.4. |
| **C — Unit Tujuan Nonaktif** | Nonaktif tidak muncul di pilihan baru, historis tetap terbaca, label nonaktif menghasilkan `TARGET_UNIT_INACTIVE` tanpa pemaksaan unit lain, `APPROVED` ditolak `409` | **PASS** | Terbukti **Automated Test** penuh (`test_target_units_master.py`: `test_ml_resolution_unresolved_labels_and_new_unit_never_becomes_ml_class` & `test_rename_preserves_historical_snapshots_groups_by_fk_and_blocks_delete`) + Frontend `master-users-integration.test.mjs`. |
| **D — Super Admin Mengelola Akun** | `super_admin` diarahkan ke `/dashboard/users`, mengelola `user.manage`, ditolak pada `/dashboard/master` & operasional Komisi I | **PASS** | Backend terbukti **Automated Test** (`test_user_management.py::test_user_management_super_admin_actor_and_isolation`, `test_target_units_master.py`); Frontend RBAC, `CoordinatorShell`, `CoordinatorSidebar`, dan `userAdminService` terbukti via **Automated Test** (`test/master-users-integration.test.mjs`) + *Source Inspection* (rendering browser end-to-end belum dijalankan langsung). |
| **E — Koordinator Mengelola Master Data** | Koordinator mengakses `/dashboard/master`, mengelola 5 domain (`unit_tujuan` eksklusif `master.unit_tujuan.manage`), non-berizin ditolak `401`/`403` | **PASS** | Backend terbukti **Automated Test** (`test_phase220_wave43_master_data_crud.py`, `test_target_units_master.py`); Frontend permission & service CRUD 5 domain terbukti via **Automated Test** (`test/master-users-integration.test.mjs`) + *Source Inspection*. |

---

## H. Test Results (Actual Non-Destructive Executions)

| Repository | Perintah Aktual | Target / Scope | Hasil Aktual | Catatan |
| :--- | :--- | :--- | :--- | :--- |
| **Backend** | `.\.venv\Scripts\python.exe -m pytest -v` | Seluruh test backend pada `db_pengaduan_aspirasi_pytest` terisolasi | **142 passed, 0 failed, 0 skipped** *(1 warning deprecasi `starlette.testclient`/`httpx`, durasi 261.31s)* | Mencakup seluruh modul (`classification`, `master`, `target_units`, `users`, `rbac`, `auth`, `workflow`, `advocacy`, `reports`, `dashboard`, migrasi terisolasi). |
| **Backend** | `.\.venv\Scripts\python.exe -m alembic heads` & `current` & `check` | Skema Alembic vs DB dev `.env` (`db_pengaduan_aspirasi`) — read-only | `heads`: `1a2b3c4d5e09 (head)` · `current`: `1a2b3c4d5e08` · `alembic check`: `FAILED: Target database is not up to date` *(exit -1)* | Sesuai kondisi sengaja tidak memigrasikan DB development saat audit *read-only*. Uji `alembic upgrade` & `check` lulus pada DB pytest di `test_phase220_wave41_data_model_migrations.py`. |
| **Backend** | Verifikasi `.joblib` (`Estimator[2].classes_`) | `pipeline_aspirasi_ums.joblib` vs `CANONICAL_TARGET_UNITS` | **13/13 identik (`True`)** | Diverifikasi langsung pada artefak model aktif. |
| **Frontend** | `node --test test/auth-integration.test.mjs test/master-users-integration.test.mjs` | Unit/integration test BFF, auth, RBAC 17 perm, Gap 4, Master & Users services | **26 passed, 0 failed** *(10 suites, durasi 1.70s)* | Tanpa dependensi eksternal/mock database nyata. |
| **Frontend** | `npm run lint` (`eslint`) | Seluruh source frontend | **PASS (`0` errors, `0` warnings)** | Bersih. |
| **Frontend** | `.\node_modules\.bin\tsc.cmd --noEmit --incremental false` | TypeScript compilation check | **EXIT 2 (`2` errors di `.next/dev/types/validator.ts:665,670`)** | Error berasal dari baris terpotong pada file *generated artifact* `.next/dev/types/validator.ts`, bukan pada `src/` atau `test/` (`AUD-82-03`). |

---

## I. Findings

### 1. `AUD-82-01` — HIGH — `GET /api/v1/meta/target-units` Terpapar Tanpa Autentikasi & Berbagi Modul Metadata Publik
- **Lokasi File & Fungsi:**
  - Backend: [router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/master/router.py#L135-L148) (`list_public_target_units` di `public_meta_router`)
  - Backend Service/Repo: `MasterDataService.list_public_target_units` ([service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/master/service.py#L267-L271)), `MasterDataRepository.list_public_target_units` ([repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/master/repository.py#L52-L60))
  - Frontend: [metadataService.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/master/services/metadataService.ts#L58-L84) (`fetchPublicTargetUnits`, `fetchPublicMetadataBundle`), [env.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/config/env.ts#L105) (`API_ENDPOINTS.meta.targetUnits`)
- **Bukti Aktual:** `GET /api/v1/meta/target-units` tidak memiliki `Depends(get_current_user)` atau `require_permissions(...)` dan mengembalikan `{ target_units: [{ id, kode, nama, deskripsi }] }` secara terbuka. Di frontend, `fetchPublicTargetUnits` disatukan dengan metadata formulir publik dalam `fetchPublicMetadataBundle()`.
- **Dampak:** Mengungkap direktori unit tujuan internal DPM (kode unit, nama, dan deskripsi internal) ke publik/mahasiswa tanpa otorisasi, serta menimbulkan risiko kesalahan integrasi pada Phase 8.3 bila ada komponen publik yang memakai `fetchPublicMetadataBundle()`.
- **Rekomendasi:**
  1. Pindahkan endpoint dropdown `target-units` ke rute internal terautentikasi (mis. `GET /api/v1/dashboard/meta/target-units` dengan `require_any_permission(DASHBOARD_VIEW, CLASSIFICATION_VALIDATE, ADVOCACY_MANAGE, MASTER_UNIT_TUJUAN_MANAGE)` atau gunakan `GET /api/v1/admin/meta/target-units` untuk pengelola), dan nonaktifkan/hapus `GET /api/v1/meta/target-units` dari `public_meta_router`.
  2. Keluarkan `targetUnits` dari `fetchPublicMetadataBundle()` di `metadataService.ts` dan pisahkan ke helper internal yang memakai `auth`/`dashboard`.
- **Test Verifikasi yang Diperlukan:** Automated test backend yang menegaskan request anonim (`401`) dan user `mahasiswa` (`403`) ditolak saat mengakses daftar referensi `target-units`, sedangkan `koordinator` / pemegang izin internal diizinkan (`200`), serta unit test frontend memastikan `fetchPublicMetadataBundle()` hanya memuat 4 metadata formulir publik (`faculties`, `study-programs`, `locations`, `categories`).

### 2. `AUD-82-02` — MEDIUM — Halaman Publik `/aspirasi/*` & Prototype `/api/public/aspirations` Masih Mengandung Pemetaan `targetUnit` Lokal Sebelum Phase 8.3
- **Lokasi File & Fungsi:**
  - [kirim/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/kirim/page.tsx#L196-L210)
  - [route.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/api/public/aspirations/route.ts#L9-L17) (`CATEGORY_MAP` dengan `targetUnit` *hardcoded*)
  - [lacak/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/lacak/page.tsx#L68-L73), [progres/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/progres/page.tsx#L65-L72), [statistik/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/statistik/page.tsx#L36-L37)
- **Bukti Aktual:** `/aspirasi/kirim` tidak mengirim `unit_tujuan` pada body JSON, namun memanggil endpoint prototype `/api/public/aspirations` yang masih mengaitkan `categoryIndex` ke string `targetUnit` fiktif (`"Biro Umum & Sarana Prasarana UMS"` dll.) dan menyimpan ke memori Next.js tanpa FastAPI, Turnstile CAPTCHA, maupun `/api/v1/meta/*`.
- **Dampak:** Bila rute prototype tidak dipensiunkan saat Phase 8.3, pengajuan dari UI belum memakai validasi backend yang sebenarnya.
- **Rekomendasi:** Selesaikan migrasi seluruh `/aspirasi/*` ke `/api/v1/public/aspirations*`, `/api/v1/my/aspirations*`, dan 4 `/api/v1/meta/*` publik pada Phase 8.3 serta pensiunkan `/api/public/aspirations*`.
- **Test Verifikasi:** End-to-end test frontend Phase 8.3 yang memastikan `POST /api/v1/public/aspirations` tidak pernah mengirim `unit_tujuan`/`kategori_id` dan rute `/api/public/*` prototype mengembalikan `410`/`503` bila dipensiunkan.

### 3. `AUD-82-03` — LOW — Kegagalan `tsc --noEmit` Akibat Artefak Terkorupsi pada `.next/dev/types/validator.ts`
- **Lokasi File:** [validator.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/.next/dev/types/validator.ts#L665-L670) (yang di-include oleh [tsconfig.json](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/tsconfig.json#L30))
- **Bukti Aktual:** Saat menjalankan `tsc.cmd --noEmit --incremental false`, compiler gagal di baris 665 (`} \n /team">> = Specific`) dan baris 670 pada berkas *generated* `.next/dev/types/validator.ts`, sementara seluruh kode di `src/` & `test/` bebas error ESLint maupun TypeScript sebelumnya.
- **Dampak:** Memblokir pemeriksaan `tsc --noEmit` yang bersih apabila `.next/dev/types` masih terbawa dari sesi `next dev` yang terhenti/parsial.
- **Rekomendasi:** Bersihkan direktori `.next/dev/types` dan jalankan `npx next typegen` lalu verifikasi ulang `tsc --noEmit --incremental false`.
- **Test Verifikasi:** Menjalankan `npx next typegen && npx tsc --noEmit --incremental false` hingga keluar dengan exit code `0`.

### 4. `AUD-82-04` — LOW — Input `kode` pada Edit Unit Tujuan Non-Kanonik yang Sudah Direferensikan Belum Terkunci di UI
- **Lokasi File & Fungsi:**
  - Frontend: [MasterFormDialog.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/master/components/MasterFormDialog.tsx#L212) (`isTargetUnitCodeLocked`)
  - Backend: [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/master/schemas.py#L560-L575) (`AdminTargetUnitResponse`) & [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/master/service.py) (`409 TARGET_UNIT_CODE_LOCKED`)
- **Bukti Aktual:** UI menonaktifkan field `kode` hanya ketika `is_ml_canonical === true`. Untuk unit tambahan non-ML (`ml_class_label = null`) yang sudah memiliki referensi operasional, `AdminTargetUnitResponse` tidak membawa flag `is_referenced`, sehingga pengguna masih bisa mengedit input `kode` lalu menerima `409 TARGET_UNIT_CODE_LOCKED` dari server.
- **Dampak:** Integritas tetap terjaga oleh backend, namun pengalaman pengguna sedikit kurang informatif pada edit unit non-ML yang sudah direferensikan.
- **Rekomendasi:** Pertimbangkan menambahkan field read-only `is_code_locked: bool` pada `AdminTargetUnitResponse` atau memuat detail (`getAdminTargetUnitDetail`) saat membuka dialog edit unit tujuan.
- **Test Verifikasi:** Uji UI/integrasi bahwa `isTargetUnitCodeLocked` mengunci `kode` baik untuk unit kanonik ML maupun unit non-ML yang sudah direferensikan.

### 5. `AUD-82-05` — INFORMATIONAL — Dev DB `db_pengaduan_aspirasi` Belum Ditingkatkan ke `1a2b3c4d5e09` & Belum Memiliki Seeder `super_admin`
- **Lokasi File:** [seed.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/models/seed.py#L143-L220), [config.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/config.py#L265-L278)
- **Bukti Aktual:** `alembic current` pada `db_pengaduan_aspirasi` tercatat `1a2b3c4d5e08` (di belakang `1a2b3c4d5e09`), dan tabel `pengguna` di dev DB saat ini hanya berisi 3 akun (`koordinator`, `anggota`, `mahasiswa`) tanpa akun `super_admin`.
- **Dampak:** Pengembang tidak dapat melakukan uji manual langsung untuk `/dashboard/users` (`super_admin`) dan `/dashboard/master` (`unit_tujuan`) terhadap dev DB sebelum menjalankan migrasi dan seeding `super_admin`.
- **Rekomendasi:** Tambahkan konfigurasi opsional `SEED_SUPER_ADMIN_*` di `config.py`, `seed.py`, dan `.env.example` di luar audit ini, lalu jalankan `alembic upgrade head` serta `python -m app.models.seed` pada environment development lokal.

---

## J. Phase 8.3 Readiness

- **READY:**
  - Infrastruktur BFF proxy `/api/v1/[...path]`, CSRF double-submit, HttpOnly cookies, dan silent refresh (`httpClient.ts`).
  - Endpoint backend `POST /api/v1/public/aspirations`, `POST /api/v1/public/aspirations/track`, `GET /api/v1/public/aspirations*`, `POST .../{ticketCode}/survey`, dan `GET /api/v1/my/aspirations*`.
  - 4 endpoint metadata publik formulir (`/api/v1/meta/{faculties,study-programs,locations,categories}`).
  - Master Data Admin 5 domain (`/dashboard/master`) & Global User Management (`/dashboard/users`) beserta perbaikan *Gap 4*.
- **READY WITH CONDITIONS:**
  - Pemakaian `metadataService.ts` untuk formulir `/aspirasi/kirim` pada Phase 8.3 **wajib** diselesaikan setelah **`AUD-82-01`** dibereskan (`GET /api/v1/meta/target-units` dipindahkan ke endpoint internal terautentikasi dan dihapus dari `fetchPublicMetadataBundle()`).
  - Pemeriksaan build/typecheck CI frontend menunggu pembersihan artefak `.next/dev/types/validator.ts` (`AUD-82-03`).
- **Urutan Penyelesaian Disarankan Sebelum Phase 8.3:**
  1. Perbaiki **`AUD-82-01`** (pindahkan/proteksi endpoint daftar `target-units` di backend + pisahkan di `metadataService.ts` + tambah negative test `401`/`403` untuk publik/`mahasiswa`).
  2. Bersihkan artefak stale `.next/dev/types` dan pastikan `npx next typegen && npx tsc --noEmit --incremental false` lulus dengan exit code `0` (**`AUD-82-03`**).
  3. *(Opsional untuk QA manual lokal)* Jalankan `alembic upgrade head` pada `db_pengaduan_aspirasi` + tambahkan dukungan opsional `SEED_SUPER_ADMIN_*` pada `seed.py` (**`AUD-82-05`**).
  4. Lanjutkan ke **Phase 8.3** (migrasi `/aspirasi/*` & pemensiunan `/api/public/*` prototype — sekaligus menutup **`AUD-82-02`**).

---

## K. Final Conclusion

**`PASS WITH CONDITIONS`**

Phase 8.2 secara fungsional dan struktural terbukti kuat (142 backend tests + 26 frontend integration tests + ESLint bersih, RBAC 17 permission berjalan *fail-closed*, integritas ML & historis `unit_tujuan` terjaga), namun terdapat **1 temuan `HIGH` (`AUD-82-01`: `GET /api/v1/meta/target-units` masih terbuka tanpa autentikasi)** serta 1 kegagalan `tsc` akibat artefak `.next/dev/types/validator.ts` yang harus ditutup sebelum memulai integrasi **Phase 8.3**.
