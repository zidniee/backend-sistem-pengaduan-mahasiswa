# Laporan Audit Menyeluruh Pra-Implementasi — Phase 8.2 (Frontend & Backend)

**Tanggal Audit:** 2026-12-11  
**Cakupan:** Audit *read-only* terhadap repository backend (`D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa`) dan repository frontend (`D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`) sebelum eksekusi perubahan skema Unit Tujuan, Master Data, Global User Management, serta perbaikan Route Guard & Sidebar `super_admin` (Gap 4).  
**Status:** Read-only audit selesai — belum ada perubahan kode aplikasi, skrip migrasi Alembic, maupun skema database.

---

## 1. Kondisi Git Kedua Repository

### 1.1 Backend (`D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa`)
- **Branch aktif:** `main`
- **Commit terakhir:** `a617837 feat: advokasi, report dan merapikan`
- **Working tree (`git status --short`):** bersih (*clean*, 0 modified, 0 untracked).

### 1.2 Frontend (`D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`)
- **Branch aktif:** `main`
- **Commit terakhir:** `7f7b75a feat(skills): install ui-ux-pro-max and design skills suite from nextlevelbuilder`
- **Working tree:** memiliki perubahan lokal aktif (fondasi Next.js 16 + desain + **Phase 8.1**: BFF proxy `/api/v1/[...path]`, `httpClient.ts`, `permissions.ts`, `pagination.ts`, dan `test/auth-integration.test.mjs`). Seluruh perubahan lokal ini wajib dipertahankan utuh.

---

## 2. Kondisi Aktual Backend

### 2.1 Arsitektur & Registry Model (`app/models/registry.py`)
- Backend menggunakan **Modular Monolith** dengan 8 domain ORM yang diregistrasikan melalui `register_all_models()`:
  1. `app.modules.master.models`: `fakultas`, `program_studi`, `lokasi_kejadian`
  2. `app.modules.users.models`: `pengguna`, `profil_pengurus`, `profil_mahasiswa`
  3. `app.modules.auth.models`: `sesi_pengguna`, `riwayat_refresh_token`
  4. `app.modules.rbac.models`: `roles`, `permissions`, `role_permissions`
  5. `app.modules.aspirations.models`: `kategori`, `aspirasi`, `lampiran`, `survei_kepuasan`
  6. `app.modules.classification.models` (`entities.py`): `prediksi_ml`, `riwayat_validasi_klasifikasi`
  7. `app.modules.workflow.models`: `riwayat_status`, `riwayat_penugasan`
  8. `app.modules.advocacy.models`: `audiensi`, `audiensi_aspirasi`, `rekomendasi_isu`, `riwayat_ekspor`, `agenda_parlemen`
- **Total tabel aktual ORM:** 24 tabel. **Tabel `unit_tujuan` belum ada.**

### 2.2 Status Alembic & Migrasi Terakhir
- **Alembic current & head:** `1a2b3c4d5e08` (`1a2b3c4d5e08_add_report_export_storage_and_expiry.py`) — tunggal & sinkron (`alembic heads` == `alembic current`).
- Rangkaian migrasi master/RBAC sebelumnya:
  - `1a2b3c4d5e01`: tabel `fakultas`, `program_studi`, `lokasi_kejadian`
  - `1a2b3c4d5e02`: role `super_admin` + `master.{fakultas,prodi,lokasi,kategori}.manage`
  - `1a2b3c4d5e05`: pemindahan 4 permission master formulir ke `koordinator` (`super_admin` hanya memegang `user.manage`)
  - `1a2b3c4d5e07`: penambahan kolom probabilitas terkalibrasi (`prob_kategori`, `prob_urgensi`, `prob_unit_tujuan`) pada `prediksi_ml` serta sinkronisasi 9 kategori kanonis ML.

### 2.3 Endpoint Aktual Terkait Phase 8.2
- **Metadata Publik (`/api/v1/meta/*`, tanpa autentikasi):**
  - `GET /api/v1/meta/faculties` (`master/router.py`) -> `{ faculties: [{ id, kode, nama }] }`
  - `GET /api/v1/meta/study-programs?fakultas_id=` (`master/router.py`) -> `{ study_programs: [{ id, fakultas_id, kode, nama, jenjang }] }`
  - `GET /api/v1/meta/locations` (`master/router.py`) -> `{ locations: [{ id, nama_gedung, lantai, keterangan }] }`
  - `GET /api/v1/meta/categories` (`aspirations/router.py`) -> `{ categories: [{ id, nama, deskripsi, target_sla_hari }] }`
  - `GET /api/v1/meta/target-units` (`aspirations/router.py`) -> `{ target_units: [{ nama }] }` — **SAAT INI masih membaca konstanta Python `CANONICAL_TARGET_UNITS` (`13` item), BUKAN dari database MySQL.**
- **Admin Master Data (`/api/v1/admin/meta/*`, `require_permissions` + `require_csrf`):**
  - Tersedia lengkap (5 operasi per domain: list `{data, meta}`, detail `{item, references, is_referenced}`, `POST` 201, `PATCH`, `DELETE` soft-delete dengan blokir `409 MASTER_DATA_IN_USE`):
    - `/faculties` (`master.fakultas.manage`)
    - `/study-programs` (`master.prodi.manage`)
    - `/locations` (`master.lokasi.manage`)
    - `/categories` (`master.kategori.manage`)
  - **Belum tersedia:** `/api/v1/admin/meta/target-units`.
- **Global User Management (`/api/v1/users*`, `user.manage` + `require_csrf`):**
  - `GET /api/v1/users` (`page`, `limit`, `search`, `role`, `status`=`active|inactive|all`) -> `{ data, meta }`
  - `GET /api/v1/users/{user_id}` -> `{ user }`
  - `POST /api/v1/users` -> `201 { user, message }`
  - `PATCH /api/v1/users/{user_id}` -> hanya `nama`, `email`, `nomor_induk`, `profil_pengurus` (`extra="forbid"`, menolak `password`, `role`, `status_aktif`)
  - `PUT /api/v1/users/{user_id}/role` -> `role`, `profil_pengurus?`
  - `PATCH /api/v1/users/{user_id}/status` -> `status_aktif: bool` (mencabut sesi aktif saat dinonaktifkan).
  - *Catatan:* Tidak ada endpoint `DELETE /api/v1/users/{id}` (hapus permanen) maupun reset password admin.

### 2.4 Permission & Role Mapping Aktual (`app/modules/rbac/constants.py` & `policies.py`)
- Total **16 permission** aktif:
  - `super_admin` -> hanya **`user.manage`** (1 permission).
  - `koordinator` (Ketua Komisi I) -> 15 permission: `aspiration.create`, `aspiration.view`, `aspiration.verify`, `aspiration.assign`, `case.view_own`, `aspiration.update`, `aspiration.resolve`, `classification.validate`, `dashboard.view`, `advocacy.manage`, `report.export`, `master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage`.
  - `anggota` -> `aspiration.create`, `case.view_own`, `aspiration.update`.
  - `mahasiswa` -> `aspiration.create`.
- Permission `master.unit_tujuan.manage` **belum ada** di `PermissionCode`, `DEFAULT_ROLE_PERMISSION_MATRIX`, maupun tabel `permissions`.

### 2.5 Kondisi Machine Learning & Penggunaan `unit_tujuan` di Seluruh Backend
- **Pipeline ML (`app/modules/classification/`):**
  - Artefak aktif `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib` memuat `TfidfVectorizer` + `MultiOutputClassifier(CalibratedClassifierCV(LinearSVC, method="sigmoid"))` dengan 3 head prediksi:
    1. `kategori` (9 kelas pada `CANONICAL_CATEGORIES`)
    2. `urgensi` (4 kelas `UrgensiAspirasi`)
    3. `unit_tujuan` (13 kelas pada `CANONICAL_TARGET_UNITS` dalam `app/modules/classification/ml/constants.py`), dan `settings.ML_ENABLE_TARGET_UNIT = True`.
- **Tabel & Layanan yang Menggunakan `unit_tujuan` Saat Ini:**
  1. `aspirasi.unit_tujuan` (`String(150) NULL`)
  2. `prediksi_ml.prediksi_unit_tujuan` (`String(150) NULL`) + `prob_unit_tujuan` (`Numeric(5, 4) NULL`)
  3. `riwayat_validasi_klasifikasi.awal_unit_tujuan` & `final_unit_tujuan` (`String(150) NULL`)
  4. `audiensi.unit_tujuan` (`String(150) NOT NULL`)
  5. `rekomendasi_isu.unit_tujuan` (`String(150) NOT NULL`)
  - `ClassificationService.validate_target_unit_value()` saat ini memvalidasi secara statis terhadap `CANONICAL_TARGET_UNIT_SET | active_registry.allowed_target_units()`, lalu dipanggil oleh `WorkflowService._parse_unit_filter()` dan `AdvocacyService._validate_target_unit()`.
  - `ReportsRepository`, `DashboardRepository`, dan `AdvocacyRepository` mengelompokkan agregasi berdasarkan kolom string `unit_tujuan`.

### 2.6 Audit Pola Master Data (`is_active`, Soft Delete, Validasi, Audit Log)
- Semua model master memakai `is_active: bool` (`server_default=text("1")`), `TimestampMixin`, `SoftDeleteMixin` (`deleted_at`), `UniqueConstraint` eksplisit, dan index komposit aktif (`is_active`, `deleted_at`).
- `MasterDataService` melakukan audit trail melalui structured logger (`logger.info("Master ... (id=%s, actor_id=%s)", ...)`) sesuai `app/core/logging.py` dan menegakkan `ConflictException(..., code="MASTER_DATA_IN_USE")` sebelum `DELETE` soft-delete bila `sum(references.values()) > 0`.
- Validasi kode master menggunakan pola `^[A-Za-z0-9._\-]{1,20}$` (normalized `.strip().upper()`).

---

## 3. Kondisi Aktual Frontend

### 3.1 Infrastruktur yang Sudah Tersedia (Phase 8.1)
- BFF proxy streaming `src/app/api/v1/[...path]/route.ts` + `src/features/auth/server/bffAuthProxy.ts`.
- HTTP client terpusat `src/features/auth/services/httpClient.ts`: `requestJson()`, `requestBlob()`, `requestMultipart()`, penyisipan otomatis `X-CSRF-Token` pada mutasi, serta single-flight refresh kecuali `skipAuthRefresh: true` atau HTTP `403`.
- Pagination adapter `src/shared/utils/pagination.ts` (`adaptBackendPagination<T>()`).
- Primitif UI di `src/shared/components/`: `ResponsiveDataTable`, `DataPagination`, `InstitutionalDialog`, `ConfirmActionDialog`, `AccessibleTabs`, `StatusFeedback`, `EmptyErrorState`, `Badge`, `Button`, `Input`, `Select`, `Textarea`.
- Token desain di `src/app/globals.css`: `.dash-surface`, `.dash-sunken`, palet `navy-*` / `surface` / `paper` / `cream` / `yellow-*` / semantic tints. Halaman baru Phase 8.2 wajib **tanpa CSS gradient** dan berbahasa Indonesia (`id`).

### 3.2 Gap Frontend Terhadap Rencana Phase 8.2
1. **`src/config/env.ts`:** `API_ENDPOINTS` belum memiliki namespace `meta` (5 endpoint publik), `adminMeta` (5 domain master admin), maupun `users` (6 endpoint global user management).
2. **Module `src/features/master/` & `src/features/users/`:** Belum tersedia; halaman `/dashboard/master` dan `/dashboard/users` belum tersedia.
3. **`src/features/auth/permissions.ts`:**
   - Baru memuat 16 permission (`master.unit_tujuan.manage` belum ada).
   - Belum mengekspor `DASHBOARD_ENTRY_PERMISSIONS` maupun `getDefaultDashboardPath(user)` (baru ada `getDefaultPostLoginRoute(user)`).
   - Rule `/dashboard/master` perlu mencakup `BACKEND_PERMISSIONS.MASTER_UNIT_TUJUAN_MANAGE`.
4. **Bug Blocker pada `CoordinatorShell.tsx` (baris 211–216):**
   - `<ProtectedRoute requiredAnyPermission={[DASHBOARD_VIEW, CASE_VIEW_OWN]}>` membungkus seluruh layout `/dashboard/*`. Karena `super_admin` hanya memiliki `user.manage`, **`super_admin` akan diblokir dan dialihkan ke `/unauthorized` bahkan saat mengakses `/dashboard/users`**.
5. **Kebocoran Navigasi pada `CoordinatorSidebar.tsx` (baris 184–604):**
   - Belum memiliki item menu `/dashboard/master` dan `/dashboard/users`.
   - Kartu profil footer (baris 551–604) selalu merender `<Link href="/dashboard/akun">` secara permanen meskipun `super_admin` tidak memiliki akses ke `/dashboard/akun`.
   - Fallback `roleShortLabel` (baris 255–259) hanya mengenal `"Ketua Komisi I"` dan `"Anggota Komisi I"`.
6. **Konsumen Dropdown Publik (`/aspirasi/kirim/page.tsx`):** Masih menggunakan data statis dictionary i18n (`k.categories`, `k.campuses`, `k.faculties`) — akan disambungkan pada Phase 8.3 menggunakan `metadataService` yang dibangun di Phase 8.2.2.

---

## 4. Perbedaan dengan Rencana Sebelumnya & Gap yang Diselesaikan

| Aspek | Rencana Lama (`phase82-master-users-plan.md` Rev 1/2) | Temuan & Keputusan Baru (Prompt Master) |
| :--- | :--- | :--- |
| **Pemisahan User vs Member Management** | Catatan pemisahan ditambahkan pada Rev 2. | Ditetapkan tegas: `super_admin` (`user.manage`) hanya mengelola akun global (`/dashboard/users`); Ketua Komisi I mengelola anggota tim/penugasan (`/dashboard/tim`, `/dashboard/penugasan`, Phase 8.4) tanpa `user.manage`. |
| **Kepemilikan Master Data** | Awalnya kontradiktif di prompt lama (`super_admin` vs `koordinator`). | Final milik **Ketua Komisi I (`koordinator`)** via `master.*.manage`. `super_admin` tidak punya akses `/dashboard/master`. |
| **Status `unit_tujuan` (`O-02`)** | Direncanakan read-only (`GET /api/v1/meta/target-units` saja) menunggu Opsi B. | **Opsi B disetujui:** Dibangun tabel database `unit_tujuan`, migrasi 13 unit kanonis, permission `master.unit_tujuan.manage`, CRUD backend + frontend, dengan pemisahan ketat terhadap label kelas Linear SVM (`ml_class_label`). |
| **Gap 4 Route Guard & Sidebar `super_admin`** | Baru ditemukan saat inspeksi `CoordinatorShell` & `CoordinatorSidebar`. | Masuk kewajiban **Phase 8.2.4** (`permissions.ts`, `CoordinatorShell.tsx`, `CoordinatorSidebar.tsx`) + 19 skenario regression test pada **Phase 8.2.5**. |

---

## 5. Risiko Teknis & Strategi Mitigasi

1. **Risiko Perubahan Nama Tampilan (`nama`) Memutus Resolusi Kelas ML & Data Historis:**
   - *Risiko:* Model `pipeline_aspirasi_ums.joblib` memprediksi 13 label string spesifik. Jika `unit_tujuan` hanya dicocokkan lewat `nama`, lalu admin mengubah `nama` (mis. `"Direktorat Keuangan"` -> `"Direktorat Keuangan UMS"`), maka resolusi hasil ML gagal dan query historis/laporan bisa terpecah.
   - *Mitigasi:* Tabel `unit_tujuan` menyimpan `kode` permanen (unique), `nama` tampilan (unique), dan **`ml_class_label` (`String(150) NULL UNIQUE`)** yang dipetakan satu-satu pada 13 baris seed kanonis dan dikunci perubahannya. Seluruh kolom historis string (`aspirasi.unit_tujuan`, `prediksi_ml.prediksi_unit_tujuan`, `riwayat_validasi_klasifikasi`, `audiensi.unit_tujuan`, `rekomendasi_isu.unit_tujuan`) tetap dipertahankan, ditambah FK opsional `unit_tujuan_id` (`ON DELETE RESTRICT`) pada `aspirasi`, `audiensi`, dan `rekomendasi_isu`.
2. **Risiko Penghapusan Data Unit yang Direferensikan (`prediksi_ml` / `aspirasi` / `audiensi` / `rekomendasi_isu`):**
   - *Risiko:* Unit tampak tidak memiliki FK jika hanya dicek pada satu tabel, lalu terhapus meski sudah dipakai oleh riwayat ML/validasi.
   - *Mitigasi:* `MasterDataRepository.count_target_unit_references()` menghitung referensi di **5 tabel** (`aspirasi`, `audiensi`, `rekomendasi_isu`, `prediksi_ml`, `riwayat_validasi_klasifikasi`) baik via `unit_tujuan_id` maupun pencocokan historis `nama` / `ml_class_label`, lalu melempar `409 MASTER_DATA_IN_USE` sebelum soft-delete. Penonaktifan hanya mengubah `is_active=false` sehingga data lama tetap terbaca di detail aspirasi, laporan, dan audit log.
3. **Risiko Regresi Role Lain saat Perbaikan `CoordinatorShell.tsx`:**
   - *Risiko:* Mengubah `requiredAnyPermission` pada `CoordinatorShell` dapat membuka halaman jika guard per-path tidak ketat.
   - *Mitigasi:* `canAccessDashboardPath(user, pathname)` tetap menjadi gerbang otorisasi tunggal sebelum render; konten terlarang ditahan (`blockUnauthorizedView = !canAccessCurrentPath`) dan diarahkan ke `/unauthorized`, serta diuji terhadap `super_admin`, `koordinator`, `anggota`, dan `mahasiswa`.
4. **Risiko Benturan Kontrak `GET /api/v1/meta/target-units`:**
   - *Mitigasi:* Field `nama` tetap dipertahankan di root item (`{ target_units: [{ id, kode, nama, deskripsi }] }`) sehingga konsumen lama maupun baru tetap kompatibel, dan datanya kini bersumber 100% dari tabel `unit_tujuan` (`is_active=True, deleted_at IS NULL`).

---

## 6. Rekomendasi Urutan Implementasi

1. **Tahap 2 (Selesai bersama dokumen rencana):** Finalisasi `docs/implementation/phase-8.2-plan.md` & persetujuan pengguna.
2. **Tahap 3 & 4 (Backend Phase 8.2.1 + Verifikasi + Stop Gate):** Model `UnitTujuan`, relasi opsional `unit_tujuan_id`, migrasi Alembic `1a2b3c4d5e09` + seed 13 unit kanonis & permission `master.unit_tujuan.manage` untuk `koordinator`, CRUD admin `/api/v1/admin/meta/target-units`, update `GET /api/v1/meta/target-units` berbasis DB, sinkronisasi validator ML/Workflow/Advocacy, pembaruan `docs/architecture.md` & `docs/api-contract.md`, serta lulus seluruh pytest & `alembic check`.
3. **Tahap 5 (Frontend Phase 8.2.2):** Konfigurasi `env.ts` (`meta` + `adminMeta` 5 domain), `src/features/master/`, `/dashboard/master` (5 tab berbasis permission incl. Unit Tujuan), tanpa CSS gradient.
4. **Tahap 6 (Frontend Phase 8.2.3):** Konfigurasi `env.ts` (`users`), `src/features/users/`, `/dashboard/users` murni Global Account Management (`user.manage`).
5. **Tahap 7 (Frontend Phase 8.2.4):** Perbaikan Gap 4 pada `permissions.ts`, `CoordinatorShell.tsx`, dan `CoordinatorSidebar.tsx`.
6. **Tahap 8 (Phase 8.2.5):** Pengujian regresi terintegrasi (19 skenario frontend + backend pytest + `alembic check` + `lint` + `tsc.cmd --noEmit --incremental false`) dan laporan akhir Phase 8.2.
