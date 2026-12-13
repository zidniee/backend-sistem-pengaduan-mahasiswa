# Phase 8.6.0 — Read-Only Audit Kesiapan Integrasi Machine Learning

**Tanggal Audit:** 2026-12-12  
**Sifat Audit:** Read-Only (0 perubahan kode sumber, konfigurasi, `.env`, skema database, migrasi Alembic, artifact ML, maupun riwayat Git)  
**Repository Backend:** `D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa` (`HEAD`: `39804b7`, branch `main`)  
**Repository Frontend:** `D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa` (`HEAD`: `1cf386e`, sinkron `origin/main`)  

---

## 1. Ringkasan Kondisi Saat Ini

Hasil pemeriksaan langsung terhadap kode sumber, migrasi Alembic, artifact, dan antarmuka frontend menunjukkan bahwa **fondasi pipeline Machine Learning (`LinearSVC` + `TfidfVectorizer` + Human-in-the-Loop) sebenarnya sudah terimplementasi dan aktif pada backend maupun sebagian besar frontend**, jauh melampaui kondisi awal yang masih tertulis di beberapa dokumen perencanaan (`PRD.md`, `business-rules.md`, `data-model-design-phase-2.2.0.md`):

- **Runtime ML Backend:** Ketika `FastAPI` startup berjalan ([app/main.py#L126](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py#L126)), `default_model_registry.load_from_settings()` memuat `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib` pada `scikit-learn 1.9.1` dengan status **`READY`** dan `0` warning untuk seluruh 3 target: **9 kategori**, **4 urgensi**, dan **13 unit tujuan** (`CalibratedClassifierCV(cv=3, method="sigmoid")` di atas `LinearSVC(class_weight="balanced")`).
- **Intake & Workflow Backend:** Pengajuan publik ([app/modules/aspirations/service.py#L578](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/service.py#L578)) dan pencatatan manual internal ([app/modules/workflow/service.py#L766](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/workflow/service.py#L766)) sudah melakukan `commit()` aspirasi lebih dulu sebelum memanggil `ClassificationService.classify_after_submit()` dengan *graceful degradation*.
- **UI Frontend:** Halaman detail aspirasi ([dashboard/aspirasi/[id]/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/aspirasi/[id]/page.tsx)) sudah merender [MlClassificationPanel.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/components/MlClassificationPanel.tsx) dan memanggil endpoint `/classification/validate` serta `/reclassify`.

Namun, audit menemukan **sejumlah gap nyata dan ketidaksesuaian antar-lapisan** (terutama pada validasi/asal-usul dataset, tidak adanya `manifest.json` / verifikasi SHA-256 runtime, penyimpangan preprocessing `experiment_raw` vs `PySastrawi`, duplikasi modul usang `classification/experiments.py`, serta sinkronisasi data frontend di `dashboardService.ts` dan `[id]/page.tsx`) yang perlu diselesaikan dalam Phase 8.6.1–8.6.6.

---

## 2. Inventaris Dataset dan Model Artifact

### A. Status Dokumentasi Resmi (Diperiksa Read-Only)
Seluruh 6 dokumen acuan yang diminta **tersedia** di backend:
- [docs/PRD.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/PRD.md)
- [docs/architecture.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/architecture.md)
- [docs/api-contract.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/api-contract.md)
- [docs/business-rules.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/business-rules.md)
- [docs/data-model-design-phase-2.2.0.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/data-model-design-phase-2.2.0.md)
- [docs/README.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/README.md) (+ [frontend docs/README.md](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/docs/README.md))

**Catatan inkonsistensi dokumentasi:** `PRD.md` (§4, §67), `business-rules.md` (§2, §4), dan `data-model-design-phase-2.2.0.md` (§3.5, §7) masih menyebut `O-01`, `O-02`, kolom `prob_*`, dan tabel `unit_tujuan` sebagai `OPEN` / `PROPOSED` serta menyatakan direktori `ml/` masih kosong; sedangkan `api-contract.md` (§780–785), kode modul `classification/`, dan revisi Alembic `1a2b3c4d5e06`–`1a2b3c4d5e09` sudah mengimplementasikannya.

### B. Inventaris Artifact & Dataset Aktual vs Rencana

| Aset | Lokasi Aktual | Status Aktual | Keterangan Hasil Audit |
|---|---|---|---|
| **Unified Pipeline Model Terlatih** | `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib` | **Ada & Terlatih** | `sklearn.pipeline.Pipeline` (`tfidf` + `MultiOutputClassifier` 3 head terkalibrasi). Dimuat otomatis oleh `ArtifactLoader._load_unified_pipeline()`. |
| **Dataset Referensi** | `app/modules/classification/artifacts/dataset/dataset_aspirasi_ums_full.csv` | **Ada (`1.800` baris)** | `1.800` baris, `12` kolom (`id`, `judul`, `isi`, `kategori`, `urgensi`, `unit_tujuan`, `unit_status`, `alasan_unit`, `skenario`, `source_type`, `generation_id`, `is_verified`), `0` null, `0` duplikat teks/baris. **Seluruh 1.800 baris berstatus `source_type = synthetic_llm_assisted` dan `is_verified = False` (`unit_status`: `1.731 ready`, `69 needs_review`).** |
| **Manifest Integritas Artifact** | `app/modules/classification/artifacts/manifest.json` (`settings.ML_MANIFEST_PATH`) | **Belum Ada (Missing)** | Disebut di `app/core/config.py#L176` dan `loader.py#L64`, tetapi file fisik tidak tersedia sehingga SHA-256 tidak diverifikasi saat startup. |
| **Artifact Terpisah Per Target** | `tfidf_vectorizer.joblib`, `svm_kategori.joblib`, `svm_prioritas.joblib`, `svm_unit_tujuan.joblib` | **Tidak Ada** (`config.py#L177-180`) | Skema konfigurasi fallback legacy non-manifest; tidak dipakai selama `pipeline_aspirasi_ums.joblib` ada. |
| **Dataset Mahasiswa Terverifikasi (Riil)** | Disebut di `docs/business-rules.md` (`O-01`) & `experiments/dataset.py` (`is_verified=True`) | **Belum Tersedia** | Belum ada korpus riil berizin & terverifikasi koordinator (`is_verified=True`); korpus saat ini murni sintetis LLM untuk pengembangan/kalibrasi. |

### C. Distribusi Kelas pada `dataset_aspirasi_ums_full.csv`
- **`kategori` (9 kelas, seimbang sempurna @ 200 sampel = 1.800):**
  `AIK, Pesantren, & Perkaderan`, `Akademik & Pembelajaran`, `Fasilitas & Infrastruktur Kampus`, `Kekerasan, Perundungan, & Diskriminasi`, `Kemahasiswaan, Beasiswa, & Talenta`, `Keuangan & Biaya Pendidikan`, `Riset, Pengabdian (KKN), & Publikasi`, `Teknologi Informasi & Jaringan`, `Urusan Internasional & Kemitraan`.
- **`urgensi` (4 kelas):** `Tinggi` (`500`), `Kritis` (`500`), `Rendah` (`400`), `Sedang` (`400`).
- **`unit_tujuan` (13 kelas, *imbalanced* 40–230 sampel):**
  `Direktorat Kemahasiswaan dan Pengembangan Talenta Inovasi` (`230`), `Direktorat Sistem dan Teknologi Informasi` (`200`), `Direktorat Keuangan` (`200`), `Direktorat Riset, Pengabdian kepada Masyarakat, Publikasi, dan Sentra KI` (`200`), `Direktorat Reputasi, Kemitraan, dan Urusan Internasional` (`200`), `Satgas PPKPT` (`200`), `Direktorat Aset, Sarana, dan Prasarana` (`140`), `Lembaga Pengembangan Pondok, Al-Islam, dan Kemuhammadiyahan` (`130`), `Lembaga Pengembangan Persyarikatan, Pengkaderan, dan Alumni` (`100`), `Direktorat Akademik dan Admisi` (`70`), `Lembaga Pengembangan Pendidikan dan Inovasi Pembelajaran` (`50`), `Direktorat Pascasarjana` (`40`), `Lembaga Pengembangan Mata Kuliah dan Layanan Bahasa` (`40`).

---

## 3. Hasil Audit Preprocessing dan Training

1. **Dual-Mode Preprocessing (Temuan Penting):**
   - Di [ml/preprocessing.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/ml/preprocessing.py), tersedia `IndonesianTextPreprocessor` (`id-tfidf-svm-v1`: NFKC, lowercase, hapus URL/email/digit, filter stopword PySastrawi sebelum & sesudah stemming Nazief-Adriani).
   - Namun pada [ml/loader.py#L610-L625](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/ml/loader.py#L610-L625) dan [ml/pipeline.py#L40-L53](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/ml/pipeline.py#L40-L53), ketika memuat `pipeline_aspirasi_ums.joblib` tanpa manifest, loader otomatis beralih ke `preprocessing_mode="experiment_raw"` (`experiment-tfidf-raw-v1`, hanya `combine_aspiration_text(judul, isi, title_repeat=1)` + normalisasi spasi, sementara `TfidfVectorizer` internal menjalankan `lowercase=True`, token pattern default, `min_df=2`, `ngram_range=(1, 2)`, `sublinear_tf=True`, `norm="l2"`, `vocabulary_size=10.360`). Ini menjaga *parity* dengan model `.joblib` saat ini, **tetapi berarti preprocessing PySastrawi `IndonesianTextPreprocessor` belum dipakai pada model aktif**.
2. **Parameter Classifier pada Artifact `.joblib`:**
   - `MultiOutputClassifier(n_jobs=-1)` berisi 3 `CalibratedClassifierCV(cv=3, method="sigmoid", estimator=LinearSVC(C=1.0, class_weight="balanced", dual="auto", loss="squared_hinge", max_iter=1000, multi_class="ovr", penalty="l2", random_state=42))`.
   - Versi runtime `scikit-learn` adalah `1.9.1`; pemuatan `.joblib` bersih dengan `0` `InconsistentVersionWarning`.
3. **Konflik & Duplikasi pada Modul Eksperimen Training:**
   - [experiments/dataset.py#L31-L66](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/experiments/dataset.py#L31-L66) membatasi `TargetName = Literal["kategori", "urgensi"]` dan secara aktif menolak kolom `unit_tujuan` (`FORBIDDEN_O02_TARGET_COLUMN`), serta menolak baris `is_verified=False` (`DatasetRecord`). Akibatnya, `experiments/dataset.py` + `experiments/experiments.py` **tidak dapat mereproduksi training `pipeline_aspirasi_ums.joblib` (3-head pada `dataset_aspirasi_ums_full.csv`)** tanpa penyesuaian tata kelola `unit_tujuan` & status verifikasi data.
   - Selain itu, terdapat **file usang ganda** [app/modules/classification/experiments.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/experiments.py) yang masih mengimpor submodule lama yang tidak ada (`app.modules.classification.artifacts`, `.dataset`, `.preprocessing`), berbeda dengan [app/modules/classification/experiments/experiments.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/experiments/experiments.py).

---

## 4. Hasil Audit Evaluasi Model

Inspeksi *read-only in-memory* terhadap `pipeline_aspirasi_ums.joblib` pada `dataset_aspirasi_ums_full.csv` (dengan catatan penting: ini adalah **resubstitution / in-sample check** pada korpus sintetis yang sama karena tidak ditemukan artifact laporan hold-out/cross-validation terpisah di `artifacts/`):

| Target Klasifikasi | Jumlah Kelas | Accuracy (In-Sample) | Macro Precision | Macro Recall | Macro F1 | Weighted F1 | Salah Klasifikasi |
|---|---:|---:|---:|---:|---:|---:|---:|
| `kategori` | 9 (`200/kelas`) | `0.9928` | `0.9928` | `0.9928` | `0.9928` | `0.9928` | `13 / 1800` |
| `urgensi` | 4 (`400–500/kelas`) | `0.9872` | `0.9871` | `0.9879` | `0.9874` | `0.9872` | `23 / 1800` |
| `unit_tujuan` | 13 (`40–230/kelas`) | `0.9917` | `0.9912` | `0.9906` | `0.9909` | `0.9917` | `15 / 1800` |

- **Gap Evaluasi:** Tidak ada berkas laporan evaluasi hold-out (*train/test split* atau *StratifiedGroupKFold* cross-validation) beserta *per-class classification report* & *confusion matrix* dari pelatihan `pipeline_aspirasi_ums.joblib` yang tersimpan di `artifacts/`. Angka `~99%` di atas adalah konsistensi in-sample terhadap dataset sintetis LLM (`is_verified=False`), bukan jaminan generalisasi pada teks asli mahasiswa UMS.

---

## 5. Hasil Audit Struktur Backend

| Komponen | Lokasi | Status & Temuan |
|---|---|---|
| **Router & Endpoint** | [classification/api/router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/api/router.py) | 3 endpoint aktif di bawah `/api/v1/dashboard/aspirations`: `GET /{id}/classification`, `POST /{id}/classification/validate`, `POST /{id}/reclassify`. Seluruhnya ditegakkan via `require_permissions(PermissionCode.CLASSIFICATION_VALIDATE)` + `require_csrf` pada mutasi. |
| **Schemas / DTO** | [classification/api/schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/api/schemas.py) | Mendukung `MlPredictionItem` (termasuk `prob_kategori`, `prob_urgensi`, `prob_unit_tujuan` `[0..1]`), `MlModelReadinessSummary`, `ClassificationValidationHistoryItem`, `ValidateClassificationRequest` (`extra="forbid"`), dan `ReclassifyAspirationResponse`. |
| **Service & Business Guard** | [classification/services/classification_service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/services/classification_service.py) | Memisahkan `prediksi_ml` dari keputusan manusia (`aspirasi` + `riwayat_validasi_klasifikasi`). Menangani label kategori tidak terpetakan (`CATEGORY_LABEL_UNMAPPED`) dan unit tujuan nonaktif/belum terpetakan (`TARGET_UNIT_INACTIVE` / `TARGET_UNIT_LABEL_UNRESOLVED`). `APPROVED` ditolak `409` bila prediksi tidak lengkap atau unit/kategori nonaktif. `reclassify` bersifat append-only & mempertahankan keputusan manusia. |
| **Repository** | [classification/repositories/classification_repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/repositories/classification_repository.py) | Eager-load `kategori`, `prediksi_ml_history.prediksi_kategori`, serta relasi kategori & validator pada `riwayat_validasi_klasifikasi`. *(Catatan: `prediksi_unit_tujuan_ref` tidak di-`selectinload` secara eksplisit, karena nama & ID langsung terbaca dari kolom `prediksi_unit_tujuan` dan `prediksi_unit_tujuan_id`.)* |
| **Startup & Konfigurasi** | [app/main.py#L126](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py#L126), [app/core/config.py#L172-L182](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/config.py#L172-L182) | Pemuatan satu kali saat startup lifespan + unload saat shutdown. Non-blocking bila artifact hilang. |
| **Intake & Workflow** | [aspirations/service.py#L578](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/service.py#L578), [workflow/service.py#L766](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/workflow/service.py#L766) | Wajib commit aspirasi sebelum memanggil `classify_after_submit`. Kegagalan ML ditangkap aman (`ml_status = "deferred"` pada intake publik atau `"gagal"` pada create manual). |

---

## 6. Hasil Audit Database dan Migration

Verifikasi `alembic current` dan `alembic check` menunjukkan database berada di revision **`1a2b3c4d5e09 (head)`** tanpa drift skema (`No new upgrade operations detected`):

- **`prediksi_ml` ([classification/models/entities.py#L53-L115](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/models/entities.py#L53-L115)):** Hubungan **1:N** ke `aspirasi.id` (`1a2b3c4d5e06`), mendukung append-only re-classification; kolom nullable `prediksi_kategori_id` (FK `kategori.id`), `prediksi_urgensi`, `prediksi_unit_tujuan_id` (FK `unit_tujuan.id` dari `1a2b3c4d5e09`), `prediksi_unit_tujuan`, serta `prob_kategori`, `prob_urgensi`, `prob_unit_tujuan` (`Numeric(5,4)` dari `1a2b3c4d5e07`), `status_inferensi`, `status_validasi`, `model_version`, `pesan_error_ringkas`, dan soft-delete.
- **`riwayat_validasi_klasifikasi` ([classification/models/entities.py#L117-L211](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/models/entities.py#L117-L211)):** Mencatat `prediksi_ml_id`, `pengguna_id`, `keputusan` (`approved`/`corrected`), `sumber_mode` (`model`/`demonstration`), snapshot `awal_*` (nullable untuk klasifikasi manual saat ML gagal) dan `final_*` (termasuk `final_unit_tujuan_id` & `final_unit_tujuan`).
- **`aspirasi` & master (`kategori`, `unit_tujuan`):**
  - `aspirasi.kategori_id` bersifat `NULLABLE` (`1a2b3c4d5e04`) sehingga aspirasi tetap tersimpan bila ML gagal.
  - `1a2b3c4d5e07` menyelaraskan 9 kategori kanonis ML aktif di `kategori`.
  - `1a2b3c4d5e09` membuat tabel `unit_tujuan` (`ml_class_label` ter-decouple dari `nama`/`kode`), seeding 13 unit kanonis ML, serta menambah FK `unit_tujuan_id` di `aspirasi`, `prediksi_ml`, dan `riwayat_validasi_klasifikasi`.

---

## 7. Hasil Audit Frontend

1. **Alur Pengajuan Publik ([src/app/aspirasi/kirim/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/kirim/page.tsx) & [SubmissionConfirmationCard.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/aspirations/components/SubmissionConfirmationCard.tsx)):**
   - Sudah sesuai: form tidak mengirim `kategori_id` atau `unit_tujuan`; mahasiswa diberi informasi bahwa kategori dan unit tujuan akan diklasifikasikan dan diverifikasi Komisi I.
2. **Panel Validasi & Re-klasifikasi Detail Aspirasi ([src/app/dashboard/aspirasi/[id]/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/aspirasi/[id]/page.tsx) & [MlClassificationPanel.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/components/MlClassificationPanel.tsx)):**
   - Sudah mendukung tombol **Setujui Rekomendasi** (`keputusan: "approved"`), **Koreksi / Manual** (`keputusan: "corrected"`), dan **Klasifikasi Ulang** (`reclassifyAspiration`), dengan kontrol permission `BACKEND_PERMISSIONS.CLASSIFICATION_VALIDATE` melalui [classificationService.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/services/classificationService.ts).
   - **Gap Frontend #1 (`fetchAspirationClassification` hasil terbuang):** Di `[id]/page.tsx#L158-L162`, `fetchAspirationClassification(aspirationId)` dipanggil dalam `Promise.all([...])`, namun hasil elemen ke-5 **tidak di-destructure maupun disimpan ke state** (`then(([aspRes, cats, units, team]) => ...)`), dan `reloadDetail()` tidak mengambil ulang `model_readiness`. Akibatnya, kesiapan model (`model_readiness`), kode error inferensi (`pesan_error_ringkas` mis. `TARGET_UNIT_INACTIVE`), dan riwayat multi-prediksi (`riwayat_prediksi_ml`) belum ditampilkan ke koordinator.
   - **Gap Frontend #2 (`unit_tujuan_id` di-hardcode `null`):** Di `[id]/page.tsx#L735`, `currentState.unit_tujuan_id` selalu diisi `null` saat merender `BackendMlRecommendationCard`.
   - **Gap Frontend #3 (Probabilitas terkalibrasi vs UI):** Backend mengirim `prob_kategori`, `prob_urgensi`, `prob_unit_tujuan`, sedangkan [MlClassificationPanel.tsx#L169](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/components/MlClassificationPanel.tsx#L169) secara sengaja tidak merendernya (`Zero Raw Confidence Scores Rendered`) selaras kebijakan `D-09` sebelum kalibrasi diputuskan tampil di UI.
   - **Gap Frontend #4 (`MlOverviewPanel` di `/dashboard` via [dashboardService.ts#L605-L623](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/services/dashboardService.ts#L605-L623)):** `rekap_ml` (penghitung `Menunggu`, `Disetujui`, `Dikoreksi`) sudah berasal dari backend `summary.rekap_ml`, **tetapi** daftar `recentRecommendations` di bawahnya masih memakai `recentPreviewAspirations` (`/dashboard/aspirations`) dan mengasumsikan `predictedCategory = item.kategori_nama` serta `decision = item.kategori_id ? "approved" : "pending"` (tidak mencerminkan prediksi mentah ML atau status `corrected`).

---

## 8. Kesesuaian dengan Kebutuhan Bisnis (9 Tahap Alur End-to-End)

| Tahap Bisnis | Status Dukungan Aktual | Kesenjangan / Catatan |
|---|---|---|
| 1. Mahasiswa mengirim aspirasi | **Terdukung** (`POST /api/v1/public/aspirations`) | Tanpa pilih kategori/unit tujuan. |
| 2. Backend validasi data pengajuan | **Terdukung** | Turnstile fail-closed, 3 mode identitas, validasi lampiran. |
| 3. Sistem menjalankan preprocessing | **Terdukung Sebagian** | Berjalan via `experiment_raw` + `TfidfVectorizer` internal; `PySastrawi` `IndonesianTextPreprocessor` tidak aktif di `.joblib` saat ini. |
| 4. Model memprediksi kategori, urgensi, unit tujuan | **Terdukung** | Berjalan untuk 9 kategori, 4 urgensi, 13 unit; namun dilatih atas dataset sintetis belum terverifikasi (`is_verified=False`). |
| 5. Hasil prediksi disimpan terpisah | **Terdukung Penuh** | Tersimpan di `prediksi_ml` pasca-commit aspirasi (`aspirasi.kategori_id` tetap `NULL`). |
| 6. Pengurus memeriksa rekomendasi | **Terdukung Sebagian** | Panel `[id]/page.tsx` tampil, namun status `model_readiness`, `pesan_error_ringkas`, dan riwayat `riwayat_prediksi_ml` belum dirender, serta `MlOverviewPanel` masih menebak status dari `aspirasi`. |
| 7. Pengurus menerima atau mengoreksi hasil | **Terdukung Penuh** | `POST .../classification/validate` (`approved` / `corrected`) & frontend `[id]/page.tsx`. |
| 8. Hasil final diteruskan ke workflow penanganan | **Terdukung (Opsional saat Promosi)** | Saat promosi ke kasus ([workflow/service.py#L1008-L1031](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/workflow/service.py#L1008-L1031)), nilai final pada `aspirasi` dipakai atau dapat di-override; tidak ada blokir keras bila koordinator belum sempat mengklik validasi ML lebih dulu (perlu penegasan kebijakan bila wajib). |
| 9. Riwayat prediksi & koreksi dapat ditelusuri | **Terdukung Penuh di Backend** | Append-only di `prediksi_ml` + `riwayat_validasi_klasifikasi`; UI baru menampilkan tab riwayat validasi, belum tab riwayat multi-prediksi ML. |

---

## 9. Gap yang Harus Diselesaikan

1. **GAP-ML-01 (Kualitas & Keabsahan Dataset):** `dataset_aspirasi_ums_full.csv` (`1.800` baris) seluruhnya `synthetic_llm_assisted` dengan `is_verified=False` dan 69 baris `unit_status=needs_review`, serta belum memiliki evaluasi out-of-sample (CV/test split & confusion matrix) yang terdokumentasi di `artifacts/`.
2. **GAP-ML-02 (Missing `manifest.json` & Verifikasi Checksum):** Startup `ArtifactLoader` memuat `pipeline_aspirasi_ums.joblib` tanpa `manifest.json`, sehingga `ML_VERIFY_CHECKSUMS=True` di `config.py` tidak menegakkan integritas SHA-256 artifact `.joblib`.
3. **GAP-ML-03 (Ketidakcocokan `experiments/dataset.py` vs Pipeline 3-Target):** `experiments/dataset.py` memblokir `unit_tujuan` (`FORBIDDEN_O02_TARGET_COLUMN`) dan tidak sejalan dengan `1a2b3c4d5e09` + artifact 3-output aktif.
4. **GAP-ML-04 (Module Shadow/Dead Code `classification/experiments.py`):** File lama [app/modules/classification/experiments.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/experiments.py) masih ada dengan import rusak di samping paket [classification/experiments/](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/experiments/experiments.py).
5. **GAP-ML-05 (Preprocessing Skew Policy):** Model terlatih memakai `experiment_raw` (tanpa stopword/stemming PySastrawi), sementara modul domain mendefinisikan `IndonesianTextPreprocessor`. Perlu keputusan apakah model retrain berikutnya tetap memakai bigram raw TF-IDF atau mengaktifkan PySastrawi dengan uji komparasi F1.
6. **GAP-ML-06 (Frontend Detail & Summary Sync):** `[id]/page.tsx` membuang respons `fetchAspirationClassification()` (`model_readiness`, `riwayat_prediksi_ml`), tidak menampilkan `pesan_error_ringkas` (mis. `TARGET_UNIT_LABEL_UNRESOLVED`), dan `dashboardService.ts` membentuk preview ML summary dari tabel `aspirasi` alih-alih prediksi aktual.
7. **GAP-ML-07 (Sinkronisasi Dokumentasi):** `PRD.md`, `business-rules.md`, dan `data-model-design-phase-2.2.0.md` belum diperbarui mengikuti implementasi aktual Gelombang 4.5 / `1a2b3c4d5e07` / `1a2b3c4d5e09`.

---

## 10. Risiko Teknis dan Keamanan

1. **Risiko Keamanan Model & Supply Chain (`joblib` deserialization):** Tanpa `manifest.json` + SHA-256 (`ML_VERIFY_CHECKSUMS`), artifact `.joblib` (berbasis pickle) yang dimuat pada `_load_unified_pipeline()` (`verify_checksums=False` pada [loader.py#L528](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/ml/loader.py#L528)) tidak terverifikasi checksum-nya saat startup.
2. **Privasi Input & Anonimitas (Terjaga dengan Catatan):** `ClassificationService.classify_after_submit()` hanya menerima `judul` dan `isi` (tidak pernah mengirim `nama`, `nim`, `email`, `whatsapp`, `ip_pengirim_hash`, `kode_akses`), dan logger tidak mencatat teks mentah. **Catatan risiko tersisa:** Jika mahasiswa menuliskan NIM/email/no HP secara bebas *di dalam narasi `isi`* pada saat runtime, teks narasi itu diproses in-memory oleh `experiment_raw` (yang saat ini menonaktifkan `strip_urls_and_emails` dan `remove_digits`), meskipun tidak dicatat ke log maupun disimpan sebagai fitur model permanen.
3. **Akses Prediksi & Koreksi:** Seluruh endpoint ML berada di `/api/v1/dashboard/aspirations/{id}/classification*` dan dijaga `PermissionCode.CLASSIFICATION_VALIDATE` (`koordinator` saja) serta `require_csrf`; tidak ada kebocoran `prediksi_ml` atau `unit_tujuan` pada endpoint publik (`/api/v1/public/*`) maupun riwayat mahasiswa (`/api/v1/my/aspirations*`).
4. **Dampak Kegagalan ML terhadap Pengajuan:** Aman — `aspirations/service.py#L569-L597` menjamin transaksi aspirasi sudah ter-commit sebelum ML dipanggil; kegagalan atau ketiadaan artifact tidak menggagalkan pengajuan mahasiswa.
5. **Risiko Kalibrasi & Bias Kelas Unit Tujuan:** Kelas minoritas pada `unit_tujuan` hanya memiliki `40` sampel sintetis (dibanding `230` pada kelas terbesar), sehingga keandalan pada data lapangan nyata belum teruji hingga ada evaluasi berbasiskan sampel terverifikasi.

---

## 11. Rekomendasi Arsitektur Integrasi

Pertahankan arsitektur **Post-Commit Sync/Non-Blocking Inference + HITL Audit Trail** yang sudah dibangun, dengan penguatan utama:
1. Tambahkan langkah pra-filter atau redaksi pola PII (*in-memory* menggunakan `anonymize_text()` sebelum vektorisasi inference) agar NIM/email/telepon dalam teks bebas mahasiswa tidak memengaruhi fitur TF-IDF.
2. Terbitkan **`manifest.json`** tervalidasi SHA-256 (memperluas skema `ModelArtifactManifest` agar mendukung `unified_pipeline` maupun artifact terpisah) sehingga `ML_VERIFY_CHECKSUMS=True` aktif untuk `pipeline_aspirasi_ums.joblib`.
3. Pisahkan dengan jelas pada Dashboard Ringkasan (`/dashboard`) antara statistik `rekap_ml` (`PrediksiML`) dan preview daftar aspirasi terbaru agar UI tidak menyalahartikan `aspirasi.kategori_id != null` sebagai `decision: "approved"`.
4. Ekspos informasi diagnostik non-sensitif (`model_readiness`, `riwayat_prediksi_ml`, dan `pesan_error_ringkas`) pada tab/panel UI Koordinator di `/dashboard/aspirasi/[id]`.

---

## 12. Urutan Implementasi yang Direkomendasikan (Phase 8.6.1–8.6.6)

- **Phase 8.6.1 — Kebijakan Tata Kelola Dataset, Kebijakan Preprocessing & Cleanup Kode Mati:**
  Putuskan status verifikasi data (`dataset_aspirasi_ums_full.csv`), hapus file usang `app/modules/classification/experiments.py`, perbarui `experiments/dataset.py` untuk mendukung 3 target resmi (termasuk `unit_tujuan` pasca-`1a2b3c4d5e09`), serta sinkronkan status keputusan `O-01`/`O-02`/`D-09` pada dokumentasi `docs/`.
- **Phase 8.6.2 — Reproducibility, Hold-Out/CV Evaluation & Benchmarking:**
  Jalankan eksperimen benchmark *out-of-sample* (`StratifiedGroupKFold` / hold-out split) membandingkan `experiment_raw` vs `IndonesianTextPreprocessor` pada korpus resmi, serta simpan laporan metrik (Accuracy, Macro-F1, Per-Class Report, Confusion Matrix).
- **Phase 8.6.3 — Manifest Integritas & Keamanan Loading Startup:**
  Dukung `manifest.json` untuk unified pipeline (`sha256`, versi `scikit-learn`, preprocessing fingerprint, target `classes`), serta aktifkan anonimisasi teks input *in-memory* sebelum inferensi.
- **Phase 8.6.4 — Sinkronisasi Backend API (Readiness & Summary Preview):**
  Evaluasi penambahan field ringkas `ml_validation_status` / `prediksi_ml_terbaru` non-PII pada `DashboardAspirationListItem` (atau endpoint preview ML di summary) bila diperlukan untuk memperbaiki `MlOverviewPanel`, serta lengkapi eager-load `prediksi_unit_tujuan_ref`.
- **Phase 8.6.5 — Penyempurnaan UI Frontend HITL (`/dashboard/aspirasi/[id]` & `/dashboard`):**
  Gunakan hasil `fetchAspirationClassification()` yang sudah dipanggil di `[id]/page.tsx` (tampilkan `model_readiness`, riwayat multi-prediksi `riwayat_prediksi_ml`, marker error `pesan_error_ringkas`, dan `unit_tujuan_id` aktual), serta perbaiki sumber status keputusan di `dashboardService.ts`.
- **Phase 8.6.6 — Pengujian End-to-End, Regression Suite & Checkpoint:**
  Jalankan full `pytest` (termasuk suite `test/classification/`), `alembic check`, verifikasi frontend (`tsc --noEmit`, `eslint`, `node --test`, `next build`), dan finalisasi laporan Phase 8.6.

---

## 13. Daftar File yang Diperkirakan Perlu Dibuat atau Diubah (untuk Phase 8.6.1–8.6.6)

### Backend (`D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa`)
- *Dihapus:* `app/modules/classification/experiments.py` (duplikat usang dengan import rusak).
- *Diubah:* `app/modules/classification/experiments/dataset.py`, `app/modules/classification/experiments/experiments.py`, `app/modules/classification/ml/loader.py`, `app/modules/classification/ml/pipeline.py`, `app/modules/classification/repositories/classification_repository.py`, `app/modules/workflow/schemas.py` & `service.py` (bila `ml_validation_status` ditambahkan pada list/summary).
- *Ditambah / Diperbarui:* `app/modules/classification/artifacts/manifest.json` (+ laporan evaluasi non-PII), `test/classification/*`, serta pembaruan `docs/business-rules.md`, `docs/PRD.md`, `docs/data-model-design-phase-2.2.0.md`, `docs/api-contract.md`.

### Frontend (`D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa`)
- *Diubah:* `src/app/dashboard/aspirasi/[id]/page.tsx`, `src/features/dashboard/components/MlClassificationPanel.tsx`, `src/features/dashboard/services/dashboardService.ts`, `src/features/dashboard/types.ts`, serta `test/dashboard-workflow-integration.test.mjs`.
