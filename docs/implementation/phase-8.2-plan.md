# Implementation Plan (Final Revisi — Phase 8.2: Backend & Frontend Master Data, Unit Tujuan, Global User Management & Gap 4)

**Acuan Audit:** [`docs/implementation/phase-8.2-audit.md`](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/implementation/phase-8.2-audit.md)  
**Repository:**
- Backend: `D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa`
- Frontend: `D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`

---

## 1. Verifikasi Langsung Artefak Model ML (`Constraint 1`)

Pemeriksaan *read-only* langsung pada `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib` (`ArtifactLoader.load` & `joblib.load`):
- **Pipeline Steps:** `[('tfidf', 'TfidfVectorizer'), ('clf', 'MultiOutputClassifier')]` (`state=ready`, `model_version=pipeline-pipeline_aspirasi_ums`).
- **Estimator Unit Tujuan:** `clf.estimators_[2]` (`CalibratedClassifierCV`, `n_classes = 13`).
- **Kecocokan `estimators_[2].classes_` vs `CANONICAL_TARGET_UNITS` (`ml/constants.py`):** **100% identik** (`MODEL ONLY = set()`, `CANONICAL ONLY = set()`, urutan tuple sama persis).
- Oleh karena itu, mapping 13 seed kanonis dengan `ml_class_label = nama` dinyatakan terverifikasi langsung dari artefak `.joblib`:
  1. `DIR_AKADEMIK_ADMISI` → `Direktorat Akademik dan Admisi`
  2. `DIR_ASET_SARPRAS` → `Direktorat Aset, Sarana, dan Prasarana`
  3. `DIR_KEMAHASISWAAN` → `Direktorat Kemahasiswaan dan Pengembangan Talenta Inovasi`
  4. `DIR_KEUANGAN` → `Direktorat Keuangan`
  5. `DIR_PASCASARJANA` → `Direktorat Pascasarjana`
  6. `DIR_REPUTASI_UI` → `Direktorat Reputasi, Kemitraan, dan Urusan Internasional`
  7. `DIR_RISET_KI` → `Direktorat Riset, Pengabdian kepada Masyarakat, Publikasi, dan Sentra KI`
  8. `DIR_STI` → `Direktorat Sistem dan Teknologi Informasi`
  9. `LEMBAGA_MK_BAHASA` → `Lembaga Pengembangan Mata Kuliah dan Layanan Bahasa`
  10. `LEMBAGA_PIP` → `Lembaga Pengembangan Pendidikan dan Inovasi Pembelajaran`
  11. `LEMBAGA_PPA` → `Lembaga Pengembangan Persyarikatan, Pengkaderan, dan Alumni`
  12. `LEMBAGA_PAIK` → `Lembaga Pengembangan Pondok, Al-Islam, dan Kemuhammadiyahan`
  13. `SATGAS_PPKPT` → `Satgas PPKPT`

---

## 2. Desain Skema, FK, Snapshot Historis & Aturan Uniqueness (`Constraint 2–5`)

### 2.1 Tabel `unit_tujuan` (`app/modules/master/models.py`)
| Kolom | Tipe MySQL 8 | Constraint / Default | Aturan & Invarian |
| :--- | :--- | :--- | :--- |
| `id` | `INT UNSIGNED` | PK, `AUTO_INCREMENT` | Identitas relasional master (`unit_tujuan_id`). |
| `kode` | `VARCHAR(30)` | `NOT NULL`, `UNIQUE` (`uq_unit_tujuan_kode`) | Kode permanen (`^[A-Za-z0-9._\-]{2,30}$`, uppercase). **Tidak dapat digunakan ulang** (termasuk soft-deleted) dan **terkunci** bila `ml_class_label IS NOT NULL` atau sudah direferensikan (`409 TARGET_UNIT_CODE_LOCKED`). |
| `nama` | `VARCHAR(150)` | `NOT NULL`, `UNIQUE` (`uq_unit_tujuan_nama`) | Nama tampilan operasional. Mengubah `nama` hanya memperbarui baris master — **tidak** mengubah `ml_class_label` dan **tidak** memperbarui massal snapshot historis. |
| `deskripsi` | `VARCHAR(255)` | `NULL` | Keterangan opsional cakupan unit. |
| `ml_class_label` | `VARCHAR(150)` | `NULL`, `UNIQUE` (`uq_unit_tujuan_ml_class`) | Label string exact estimator `clf.estimators_[2]`. Hanya terisi untuk unit kanonis model ML; unit baru buatan admin selalu `ml_class_label = NULL`. |
| `is_active` | `BOOLEAN` | `NOT NULL`, `DEFAULT 1` | Unit nonaktif dihilangkan dari dropdown/pemilihan baru, tetapi tetap terbaca pada data historis. |
| `created_at`, `updated_at`, `deleted_at` | `DATETIME(6)` | `TimestampMixin`, `SoftDeleteMixin` | Soft delete hanya diizinkan bila `is_referenced == False` (`409 MASTER_DATA_IN_USE`). |

- **Kebijakan Uniqueness & Soft Delete (`Constraint 5`):** Mengikuti pola seragam 4 master tabel eksisting (`fakultas`, `program_studi`, `lokasi_kejadian`, `kategori`), **aturan non-reuse ketat** diterapkan pada DB dan service: baik `kode` maupun `nama` dari baris yang sudah di-soft-delete (`deleted_at IS NOT NULL`) **tidak boleh dipakai ulang** untuk membuat entitas baru (ditolak `409 TARGET_UNIT_CODE_ALREADY_EXISTS` / `TARGET_UNIT_NAME_ALREADY_EXISTS`); admin dapat mengaktifkan kembali (`PATCH is_active=true`) bila dibutuhkan.

### 2.2 Konsistensi Foreign Key vs Snapshot Historis (`Constraint 2`)
1. Kolom nullable `unit_tujuan_id` (`INT UNSIGNED NULL`, `FK -> unit_tujuan.id`, `ON DELETE RESTRICT ON UPDATE CASCADE`) + index ditambahkan pada:
   - `aspirasi.unit_tujuan_id`
   - `audiensi.unit_tujuan_id`
   - `rekomendasi_isu.unit_tujuan_id`
   - `prediksi_ml.prediksi_unit_tujuan_id`
   - `riwayat_validasi_klasifikasi.awal_unit_tujuan_id` & `final_unit_tujuan_id`
2. Kolom string existing (`aspirasi.unit_tujuan`, `prediksi_ml.prediksi_unit_tujuan`, `riwayat_validasi_klasifikasi.{awal,final}_unit_tujuan`, `audiensi.unit_tujuan`, `rekomendasi_isu.unit_tujuan`) **dipertahankan sebagai snapshot historis transaksi** (tidak pernah diperbarui massal saat `unit_tujuan.nama` diubah).
3. Seluruh operasi tulis baru (`WorkflowService`, `ClassificationService`, `AdvocacyService`) **wajib menyimpan FK `unit_tujuan_id` dan snapshot `unit_tujuan = row.nama` secara serentak** hanya untuk unit aktif (`is_active=True, deleted_at IS NULL`).
4. **Agregasi Dashboard & Laporan Lintas Waktu:** `DashboardRepository.get_distributions()`, `ReportsRepository` (`rekap-aspirasi`, `kinerja-komisi`, `pemetaan-isu`), dan `AdvocacyRepository.get_issue_clusters()` melakukan `outerjoin(UnitTujuan, ...)` dan mengelompokkan berdasarkan **`unit_tujuan_id`** (`COALESCE(UnitTujuan.nama, Aspirasi.unit_tujuan, "Belum Ditentukan")`, aman terhadap MySQL 8 `ONLY_FULL_GROUP_BY`), sedangkan tampilan detail/timeline riwayat tetap dapat menampilkan snapshot historis saat transaksi.

### 2.3 Resolusi Prediksi ML (`Constraint 4`)
1. `ClassificationRepository.resolve_target_unit_for_ml(session, raw_label)` **mengutamakan `UnitTujuan.ml_class_label`** (`deleted_at IS NULL`) dan **tidak pernah mencocokkan unit baru dengan `ml_class_label IS NULL`**.
2. Jika `ml_class_label` cocok dan `is_active == True` -> isi `prediksi_unit_tujuan_id = unit.id` dan `prediksi_unit_tujuan = raw_label` (label kelas model asli).
3. Jika `is_active == False` atau label tidak ditemukan -> `prediksi_unit_tujuan_id = None` (tidak memaksa mapping ke unit lain), **pertahankan `prediksi_unit_tujuan = raw_label`** & `prob_unit_tujuan`, serta catat kode unresolved yang aman (`TARGET_UNIT_INACTIVE` / `TARGET_UNIT_LABEL_UNRESOLVED`) di `pesan_error_ringkas`.
4. Keputusan HITL `APPROVED` ditolak (`409 TARGET_UNIT_UNRESOLVED_FOR_APPROVAL`) bila `prediksi_unit_tujuan_id` unresolved/nonaktif sehingga koordinator mengarahkan melalui `CORRECTED`.

---

## 3. Rencana Per Tahap & Pengujian (`Constraint 6` + `Phase 8.2.5`)

1. **Tahap 3 & 4 — Backend `Unit Tujuan` & Uji (`STOP GATE`):**
   - Tambah `master.unit_tujuan.manage` (hanya ke `koordinator`), model `UnitTujuan`, migrasi `1a2b3c4d5e09` (tabel + 5 kolom FK + seed 13 unit + backfill FK + permission), CRUD `/api/v1/admin/meta/target-units`, `GET /api/v1/meta/target-units` berbasis DB, update ML/Workflow/Advocacy/Dashboard/Reports, `docs/architecture.md` & `docs/api-contract.md`, dan suite `test/test_target_units_master.py` + regresi penuh pytest + `alembic check`.
2. **Tahap 5 — Frontend Master Data (`/dashboard/master` — 5 tab):** `src/config/env.ts`, `src/features/master/*`, `/dashboard/master` berbasis permission tanpa CSS gradient.
3. **Tahap 6 — Frontend Global User Management (`/dashboard/users`):** `src/config/env.ts`, `src/features/users/*`, `/dashboard/users` murni akun global (`user.manage`), terpisah dari Member Management.
4. **Tahap 7 — Gap 4 (`permissions.ts`, `CoordinatorShell.tsx`, `CoordinatorSidebar.tsx`):** `MASTER_UNIT_TUJUAN_MANAGE` (17 permissions), `DASHBOARD_ENTRY_PERMISSIONS`, `getDefaultDashboardPath()`, filter sidebar & proteksi footer `/dashboard/akun`.
5. **Tahap 8 — Regression Testing Penuh & Laporan Akhir Phase 8.2:** Jalankan seluruh 19 skenario frontend (`test/auth-integration.test.mjs` + `test/master-users-integration.test.mjs`), `npm run lint`, `tsc.cmd --noEmit --incremental false`, pytest backend, `alembic check`, verifikasi OpenAPI, dan konfirmasi integritas Git kedua repo.
