# Laporan Penyelesaian Phase 8.6.4–8.6.6 — ML API, Frontend HITL & E2E Integration

**Tanggal:** 2026-12-13  
**Ruang Lingkup:** Backend (`D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa`) & Frontend (`D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`)  
**Status:** Selesai dan Terverifikasi (Menunggu Peninjauan Sebelum Fase Berikutnya)  

---

## 1. Audit Kondisi Awal

Berdasarkan audit sebelum implementasi Phase 8.6.4–8.6.6 terhadap kode aktual di kedua repositori dan laporan [phase-8.6.1-8.6.3-completion-report.md](./phase-8.6.1-8.6.3-completion-report.md):

1. **Backend ML Readiness & Summary Gaps:**
   - `ArtifactLoader` dan `ModelRegistry.status_snapshot()` sudah melacak status load dan error ringkas pasca Phase 8.6.3, namun `MlModelReadinessSummary` belum mengekspos metadata runtime terstruktur seperti `bundle_format`, `preprocessing_mode`, `checksum_verified`, `sklearn_compatible`, `sklearn_version`, `checked_at`, dan `warnings`.
   - `GET /api/v1/dashboard/summary` mengembalikan `rekap_ml` saja dan belum menyertakan `ml_readiness`, `distribusi_prediksi_ml`, `prediksi_ml_terbaru`, maupun `validasi_ml_terbaru`.
   - `DashboardAspirationListItem` dan `DashboardAspirationDetailItem` pada modul workflow belum menyertakan `unit_tujuan_id` dan `classification_repository` / `workflow/repository` belum melakukan `selectinload` terhadap relasi `PrediksiML.prediksi_unit_tujuan_ref`.
2. **Frontend ML Overview & HITL Gaps:**
   - `dashboardService.ts` masih memanggil `fetchRecentMlPreview()` yang memetakan daftar aspirasi biasa (`Aspirasi.kategori_id`) seolah-olah merupakan pratinjau hasil prediksi ML, serta menyimpulkan kesiapan model dari metrik agregat.
   - Halaman `/dashboard/aspirasi/[id]` sudah memanggil `fetchAspirationClassification(...)`, tetapi hasil kelima dari `Promise.all` tidak dikonsumsi, tidak direfresh pada `reloadDetail()`, serta bersama `/dashboard/kasus/[id]` sempat mengisi `unit_tujuan_id` secara hardcoded dengan `null`.
   - `BackendMlRecommendationCard` belum memanfaatkan `modelReadiness` dari backend (misalnya menonaktifkan aksi *Klasifikasi Ulang* saat model `unavailable` dan menampilkan `pesan_error_ringkas`) dan tab riwayat prediksi ML terpisah dari `PrediksiML` belum ditampilkan penuh.
3. **E2E Tooling & Governance Baseline:**
   - Kedua repositori tidak memasang Playwright atau Selenium. Pengujian lintas-layer nyata tersedia pada backend (`FastAPI TestClient` + MySQL test terisolasi `db_pengaduan_aspirasi_pytest` + artifact riil `pipeline_aspirasi_ums.joblib`), sedangkan frontend menggunakan `node --test`, React SSR (`renderToStaticMarkup`), TypeScript (`tsc`), ESLint, dan `next build`.
   - Dataset korpus ML masih berstatus `synthetic_llm_assisted` dengan `is_verified=False`, dan artifact runtime `pipeline_aspirasi_ums.joblib` tetap dikunci agar tidak di-retrain atau ditimpa.

---

## 2. Perubahan Backend

Perubahan dilakukan secara *backward-compatible* dengan memperluas DTO, repository, dan service yang sudah ada tanpa membuat endpoint duplikat, tabel/migrasi baru, atau permission RBAC baru:

1. **Runtime Readiness Metadata (`classification` module):**
   - `app/modules/classification/ml/loader.py`: Menambahkan field `bundle_format`, `preprocessing_mode`, `checksum_verified`, `sklearn_compatible`, `sklearn_version`, dan `warnings` pada `ArtifactLoadReport`, serta menangkap `InconsistentVersionWarning` melalui `warnings_sink` saat `_load_joblib_with_integrity()` berjalan tanpa membocorkan path filesystem internal maupun SHA-256 lengkap.
   - `app/modules/classification/ml/pipeline.py`: Menambahkan timestamp UTC `_checked_at` saat `ModelRegistry.load()`/`unload()` dan mengekspos 7 field kesiapan tersebut dalam `status_snapshot()`.
   - `app/modules/classification/api/schemas.py`: Memperluas `MlModelReadinessSummary` dengan 7 field opsional/terstruktur (`bundle_format`, `preprocessing_mode`, `checksum_verified`, `sklearn_compatible`, `sklearn_version`, `checked_at`, `warnings`).
   - `app/modules/classification/services/classification_service.py`: Memperbarui `build_model_readiness()` untuk memetakan seluruh field dari `ModelRegistry.status_snapshot()`.
2. **Eager Loading & `unit_tujuan_id` pada Workflow/Classification:**
   - `app/modules/classification/repositories/classification_repository.py` & `app/modules/workflow/repository.py`: Menambahkan `selectinload(Aspirasi.prediksi_ml_history).selectinload(PrediksiML.prediksi_unit_tujuan_ref)` untuk menghindari N+1 query / `MissingGreenlet` pada async SQLAlchemy.
   - `app/modules/workflow/schemas.py` & `app/modules/workflow/service.py`: Menambahkan `unit_tujuan_id: Optional[int] = None` pada `DashboardAspirationListItem` dan `DashboardAspirationDetailItem` dan mengisinya pada `_serialize_list_item()` dan `_serialize_detail_item()`.
3. **Dashboard ML Summary & Distributions (`dashboard` module):**
   - `app/modules/dashboard/schemas.py`: Memperluas `DashboardSummaryResponse` dengan `ml_readiness` (`MlModelReadinessSummary`), `distribusi_prediksi_ml` (`MlPredictionDistributions`), `prediksi_ml_terbaru` (`list[DashboardMlPredictionPreviewItem]`), dan `validasi_ml_terbaru` (`list[DashboardMlValidationPreviewItem]`).
   - `app/modules/dashboard/repository.py`: Menambahkan agregasi SQL `GROUP BY` untuk distribusi hasil `PrediksiML` (kategori, urgensi, unit tujuan) dan query limit 5 untuk prediksi ML terbaru serta riwayat validasi ML terbaru menggunakan `selectinload`, tanpa membocorkan PII pelapor.
   - `app/modules/dashboard/service.py`: Memetakan seluruh data ML summary serta memastikan `/api/v1/dashboard/summary` tetap mengembalikan HTTP `200` dengan `ml_readiness.state = "unavailable"` saat artifact gagal/tidak tersedia.
4. **Dokumentasi Kontrak:**
   - Memperbarui `docs/api-contract.md` dan `docs/PRD.md` (`FR-DASH-01`) untuk mendokumentasikan perluasan endpoint dan definisi metrik.

---

## 3. Perubahan Frontend

Perubahan pada `D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa` mempertahankan gaya visual glass dashboard yang ada dan menjadikan backend sebagai satu-satunya sumber kebenaran:

1. **Kontrak Tipe & Adapter (`src/features/dashboard/types.ts`, `src/features/dashboard/services/dashboardService.ts`):**
   - Memperluas `BackendMlModelReadinessSummary`, `BackendDashboardAspirationListItem`, `BackendDashboardAspirationDetailItem` (`unit_tujuan_id`), `BackendDashboardSummaryResponse`, serta ViewModel `DashboardMlSummary`, `DashboardMlPreviewItem`, `DashboardMlValidationActivityItem`, dan `DashboardMlDistributionBucket`.
   - Menghapus `fetchRecentMlPreview()` dari `dashboardService.ts` dan `src/app/dashboard/page.tsx` agar dashboard tidak lagi menebak rekomendasi ML dari `Aspirasi.kategori_id`.
   - `adaptSummaryToViewModel(summary, teamData)` memetakan langsung `ml_readiness`, `distribusi_prediksi_ml`, `prediksi_ml_terbaru`, dan `validasi_ml_terbaru` dari response backend, serta memisahkan jumlah total aspirasi dari jumlah prediksi ML (`hasAnyPrediction`). Fallback `summary.rekap_ml.berhasil > 0` hanya digunakan jika `summary.ml_readiness` dihilangkan oleh payload lama.
2. **Dashboard ML Overview (`src/features/dashboard/components/MlOverviewPanel.tsx`):**
   - Menampilkan 5 bagian terpisah secara eksplisit: (1) Status Kesiapan Model (`ready`/`degraded`/`unavailable` dengan kode error/peringatan aman), (2) Statistik Prediksi ML vs Status Validasi Manusia (HITL), (3) Distribusi Klasifikasi berdasarkan target, (4) Prediksi ML Terbaru (menampilkan badge `Inferensi Gagal` dan `errorSummary` apabila prediksi gagal), serta (5) Aktivitas Validasi Terbaru.
3. **Panel Klasifikasi & Halaman Detail (`src/features/dashboard/components/MlClassificationPanel.tsx`, `src/app/dashboard/aspirasi/[id]/page.tsx`, `src/app/dashboard/kasus/[id]/page.tsx`):**
   - Memperluas `BackendMlRecommendationCard` dengan props `modelReadiness`, `classificationError`, tampilan `pesan_error_ringkas`, dan menonaktifkan tombol *Klasifikasi Ulang* saat model berstatus `unavailable`. Tidak ada skor confidence mentah yang ditampilkan (sesuai keputusan `D-09`).
   - Menambahkan komponen `BackendMlPredictionHistoryList` dan tab `"predictions"` (`Prediksi ML`) pada `/dashboard/aspirasi/[id]` untuk menampilkan riwayat prediksi historis tanpa mengubah data prediksi historis secara diam-diam.
   - Mengonsumsi hasil ke-5 `Promise.all` (`fetchAspirationClassification`) pada `/dashboard/aspirasi/[id]`, memperbaruinya dalam `reloadDetail()`, `handleReclassify`, `handleApproveMlPrediction`, dan `handleSaveManualOrCorrectedClassification`, menjaga double-submit guard (`busyAction !== null || reclassifying`), serta mengirimkan `unit_tujuan_id` aktual baik pada `/dashboard/aspirasi/[id]` maupun `/dashboard/kasus/[id]`.

---

## 4. Kontrak Endpoint dan Response

Ketiga endpoint yang diperluas bersifat **backward-compatible** (seluruh field lama dipertahankan):

1. **`GET /api/v1/dashboard/summary`** (`DASHBOARD_VIEW`)
   - **Field tambahan pada `data`:**
     - `ml_readiness`: `MlModelReadinessSummary` (`state`, `active_model_name`, `artifact_ready`, `manifest_valid`, `last_error_code`, `bundle_format`, `preprocessing_mode`, `checksum_verified`, `sklearn_compatible`, `sklearn_version`, `checked_at`, `warnings`).
     - `distribusi_prediksi_ml`: objek berisi distribusi per target (`kategori`, `urgensi`, `unit_tujuan`) dari tabel `prediksi_ml`.
     - `prediksi_ml_terbaru`: hingga 5 item ringkas prediksi ML terbaru (`aspirasi_id`, `nomor_tiket`, `judul`, `status_prediksi`, `prediksi_kategori`, `prediksi_urgensi`, `prediksi_unit_tujuan`, `pesan_error_ringkas`, `created_at`).
     - `validasi_ml_terbaru`: hingga 5 aktivitas HITL terbaru dari `riwayat_validasi_klasifikasi`.
   - **Degradasi:** Jika artifact/manifest tidak tersedia atau checksum gagal, endpoint tetap mengembalikan HTTP `200` dengan `ml_readiness.state = "unavailable"` dan tanpa stacktrace/path internal.
2. **`GET /api/v1/dashboard/aspirations/{aspiration_id}/classification`** (`ASPIRATIONS_VIEW`)
   - Memperkaya `model_readiness` dengan 7 field metadata runtime baru dan eager-load `prediksi_unit_tujuan_ref`.
3. **`GET /api/v1/dashboard/aspirations` & `GET /api/v1/dashboard/aspirations/{aspiration_id}`** (`ASPIRATIONS_VIEW`)
   - Menambahkan `unit_tujuan_id: int | null` pada item list dan detail aspirasi agar panel detail dan HITL dapat membaca rekomendasi/unit tujuan aktual.

---

## 5. Implementasi Human-in-the-Loop

Alur kerja Human-in-the-Loop (HITL) berjalan dengan backend sebagai sumber kebenaran:

1. Saat aspirasi diajukan, `ClassificationService.classify_after_submit()` dijalankan **setelah** transaksi penyimpanan aspirasi di-commit, dan menyimpan record `PrediksiML` beserta snapshot kategori/urgensi/unit tujuan (atau status gagal dengan `pesan_error_ringkas`).
2. Pengurus yang memiliki izin melihat hasil prediksi dan riwayatnya pada `BackendMlRecommendationCard` dan tab `Prediksi ML` (`BackendMlPredictionHistoryList`).
3. Aksi persetujuan/koreksi dan klasifikasi ulang di frontend (`classificationService.ts`) selalu menyertakan header CSRF (`X-CSRF-Token`), menerapkan state loading + pencegahan *double submission*, dan menangani error otorisasi/validasi/konflik (`400`/`403`/`409`) dari backend.
4. Backend memvalidasi RBAC (`require_permissions`), mencatat identitas aktor pada `riwayat_validasi_klasifikasi` secara *append-only*, serta mempertahankan record `PrediksiML` lama pada aksi `reclassify` sehingga riwayat prediksi dan keputusan manusia sebelumnya tidak tertimpa secara diam-diam.

---

## 6. Pengujian Backend, Frontend, dan E2E

Sesuai aturan pelaporan, pengujian dipisahkan berdasarkan lingkungan eksekusinya:

| Kategori Pengujian | Lingkungan & Scope Nyata | Hasil Terakhir |
|---|---|---|
| **Backend Unit, Integration & Real-Stack E2E** (`pytest`) | `FastAPI TestClient` + MySQL test terisolasi (`db_pengaduan_aspirasi_pytest` via `TestDatabaseContext`) + artifact riil `pipeline_aspirasi_ums.joblib` + `manifest.json`. Mencakup `test/classification/test_ml_pipeline_integration.py`, `test/test_dashboard_team_and_summary.py`, dan `test/test_e2e_full_lifecycle.py` (alur submit -> summary ML readiness -> detail klasifikasi -> validasi/koreksi HITL -> reclassify -> promosi kasus -> skenario negatif checksum mismatch, akses tanpa izin, ML unavailable, dan proteksi PII). | **149 passed, 1 warning** (`242.36s` / `0:04:02`) |
| **Frontend Integration, Service, SSR & Component Tests** (`node --test`) | Berjalan dengan mock `fetch` dan React `renderToStaticMarkup` (`test/dashboard-workflow-integration.test.mjs` dan 6 file test lain). Menguji mapping `ml_readiness`, `distribusi_prediksi_ml`, `prediksi_ml_terbaru`, `validasi_ml_terbaru`, kondisi `unavailable`/kosong, nol skor confidence mentah, CSRF header HITL, dan kontrak layanan. **Catatan:** Bukan E2E lintas-proses browser nyata karena Playwright/Selenium belum terpasang di repository frontend. | **76 passed, 0 failed** (`24` suites); khusus `dashboard-workflow-integration.test.mjs`: **11 passed, 0 failed** (`4` suites) |
| **Frontend Static Typecheck, Lint & Production Build** | `npx tsc --noEmit`, `npm run lint` (`eslint`), dan `npm run build` (`Next.js 16.3.6 Turbopack`). | **Lulus 100%** (0 error TypeScript, 0 error ESLint, 59 route app berhasil di-generate) |

**Keterbatasan E2E Lintas-Proses:** Repository frontend tidak memiliki runner browser E2E (Playwright/Cypress/Selenium). Alur lengkap dengan database MySQL dan artifact model ML riil dibuktikan melalui suite E2E backend (`test_e2e_full_lifecycle.py`), sedangkan integrasi UI/service frontend dibuktikan melalui test kontrak/adapter, SSR, dan build Next.js.

---

## 7. Hasil Regresi

Seluruh pemeriksaan regresi setelah perubahan final berjalan bersih tanpa kegagalan:

1. **Full Backend Regression (`.\.venv\Scripts\python.exe -m pytest -v`):** `149 passed, 1 warning` (hanya `StarletteDeprecationWarning` internal FastAPI `TestClient`). Tidak ada test yang di-skip atau dilemahkan.
2. **Alembic Schema Check (`.\.venv\Scripts\python.exe -m alembic check`):** `No new upgrade operations detected.` (tidak ada perubahan skema/migrasi yang tidak direncanakan).
3. **OpenAPI Spec Check:** `56` paths terdeteksi tanpa path duplikat atau operasi yang hilang.
4. **Full Frontend Checks:** `npx tsc --noEmit`, `npm run lint`, `node --test test/*.test.mjs` (`76/76` pass), dan `npm run build` (59/59 static/dynamic routes) seluruhnya exit code `0`.

---

## 8. Perbandingan Checksum Artifact Sebelum dan Sesudah

Artifact runtime `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib` tidak pernah di-retrain, dimodifikasi, maupun ditimpa selama Phase 8.6.4–8.6.6:

| Pemeriksaan | Nilai SHA-256 (`pipeline_aspirasi_ums.joblib`) |
|---|---|
| **Baseline Sebelum Phase 8.6.4 (dari `manifest.json` / Phase 8.6.3)** | `01c0b5686be0c5ef9a5bcf1cdd3956e661b8158d42b71790e32e1ea5fcc3fd47` |
| **Hasil Verifikasi `Get-FileHash` Setelah Phase 8.6.6** | `01C0B5686BE0C5EF9A5BCF1CDD3956E661B8158D42B71790E32E1EA5FCC3FD47` |
| **Status Kecocokan** | **Identik (100% cocok)** |

---

## 9. Perubahan Git pada Kedua Repository

Seluruh perubahan tetap berada di working tree lokal tanpa `git commit`, `git push`, ataupun perubahan `.env` / `.env.local` dan `db_pengaduan_aspirasi`.

### A. Backend (`D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa`)
- **Modified (`M`):**
  - `app/modules/classification/api/schemas.py`
  - `app/modules/classification/experiments/__init__.py` *(dari Phase 8.6.1)*
  - `app/modules/classification/experiments/dataset.py` *(dari Phase 8.6.1)*
  - `app/modules/classification/experiments/experiments.py` *(dari Phase 8.6.1)*
  - `app/modules/classification/experiments/exporter.py` *(dari Phase 8.6.1)*
  - `app/modules/classification/ml/loader.py`
  - `app/modules/classification/ml/pipeline.py`
  - `app/modules/classification/ml/preprocessing.py` *(dari Phase 8.6.2–8.6.3)*
  - `app/modules/classification/repositories/classification_repository.py`
  - `app/modules/classification/services/classification_service.py`
  - `app/modules/dashboard/repository.py`
  - `app/modules/dashboard/schemas.py`
  - `app/modules/dashboard/service.py`
  - `app/modules/workflow/repository.py`
  - `app/modules/workflow/schemas.py`
  - `app/modules/workflow/service.py`
  - `docs/PRD.md`, `docs/README.md`, `docs/api-contract.md`, `docs/architecture.md`, `docs/business-rules.md`, `docs/data-model-design-phase-2.2.0.md`
  - `test/classification/test_ml_pipeline_integration.py`
  - `test/classification/test_wave453_ml_dataset_experiments.py` *(dari Phase 8.6.1–8.6.3)*
  - `test/test_dashboard_team_and_summary.py`
  - `test/test_e2e_full_lifecycle.py`
- **Deleted (`D`):**
  - `app/modules/classification/experiments.py` *(duplikat usang dihapus pada Phase 8.6.1)*
- **Untracked (`??`):**
  - `app/modules/classification/artifacts/evaluation_report.json` *(Phase 8.6.2)*
  - `app/modules/classification/artifacts/manifest.json` *(Phase 8.6.3)*
  - `app/modules/classification/experiments/__main__.py` *(Phase 8.6.2)*
  - `app/modules/classification/experiments/evaluation.py` *(Phase 8.6.2)*
  - `docs/audit/phase-8.6-readiness-audit.md` *(pra-Phase 8.6.1)*
  - `docs/reports/phase-8.6.1-8.6.3-completion-report.md`
  - `docs/reports/phase-8.6.4-8.6.6-completion-report.md` *(laporan ini)*

### B. Frontend (`D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa`)
- **Modified (`M`):**
  - `src/app/dashboard/aspirasi/[id]/page.tsx`
  - `src/app/dashboard/kasus/[id]/page.tsx`
  - `src/app/dashboard/page.tsx`
  - `src/features/dashboard/components/MlClassificationPanel.tsx`
  - `src/features/dashboard/components/MlOverviewPanel.tsx`
  - `src/features/dashboard/services/dashboardService.ts`
  - `src/features/dashboard/types.ts`
  - `test/dashboard-workflow-integration.test.mjs`

---

## 10. Masalah yang Belum Terselesaikan

1. **Dataset Korpus Masih Sintetis (`is_verified=False`):** Model `pipeline_aspirasi_ums.joblib` tetap dilatih pada korpus sintetis (`synthetic_llm_assisted`) dan belum divalidasi secara formal pada data aspirasi riil mahasiswa UMS. Ekspor produksi dataset tetap terkunci.
2. **Browser E2E Runner Belum Tersedia:** Pengujian frontend baru mencakup unit/adapter, contract check, React SSR, TypeScript/ESLint, dan Next.js build; browser E2E lintas-proses penuh (Next.js server + FastAPI + MySQL) belum otomatis dijalankan dalam CI lokal.
3. **Skor Confidence Mentah & Peringatan Deprecation Eksternal:** Sesuai keputusan `D-09`, skor probabilitas mentah tetap disembunyikan. Pada sisi backend, FastAPI `TestClient` memunculkan 1 `StarletteDeprecationWarning` bawaan dependensi `httpx`/`starlette`.

---

## 11. Rekomendasi Fase Berikutnya

1. **Pengumpulan & Verifikasi Data Pasca-MVP:** Siapkan alur kurasi data aspirasi riil yang telah dianonimisasi serta verifikasi formal dari Komisi I/II/Koordinator sebelum membuka flag `is_verified=True` dan ekspor retraining produksi.
2. **Evaluasi Model Lapangan:** Bandingkan performa model terhadap data aspirasi mahasiswa terverifikasi dan jalankan eksperimen *out-of-sample* terpisah sebelum melakukan pembaruan `pipeline_aspirasi_ums.joblib` beserta `manifest.json`.
3. **Opsional — Smoke E2E Browser:** Tambahkan skrip browser E2E ringan (mis. Playwright pada lingkungan QA terisolasi) jika dibutuhkan verifikasi rendering client-side penuh terhadap backend live pasca-MVP.
