# Laporan Penyelesaian Phase 8.6.1–8.6.3 — MVP Machine Learning Foundation

**Tanggal:** 2026-12-13  
**Cakupan:** Backend `D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa` (tanpa mengubah frontend, `.env`, database development `db_pengaduan_aspirasi`, maupun artifact runtime `pipeline_aspirasi_ums.joblib`)  
**Acuan Audit:** [phase-8.6-readiness-audit.md](../audit/phase-8.6-readiness-audit.md)

---

## 1. Kondisi Awal

Berdasarkan audit Phase 8.6.0, pipeline runtime Machine Learning (`TfidfVectorizer` + `MultiOutputClassifier(CalibratedClassifierCV(cv=3, method="sigmoid", estimator=LinearSVC(class_weight="balanced")))`) telah aktif dan terintegrasi *post-commit* pada intake publik maupun pencatatan manual internal. Namun ditemukan beberapa celah pada fondasi ML:

1. **Duplikasi Modul Usang:** Terdapat file bayangan `app/modules/classification/experiments.py` dengan import rusak di samping paket resmi `app/modules/classification/experiments/`.
2. **Ketidakselarasan Target & Status Dataset:** `app/modules/classification/experiments/dataset.py` membatasi `TargetName` pada `kategori` & `urgensi`, menolak kolom `unit_tujuan` (`FORBIDDEN_O02_TARGET_COLUMN`), dan belum memisahkan secara eksplisit eksperimen MVP atas dataset sintetis (`is_verified=False`) dari syarat ekspor produksi (`is_verified=True`).
3. **Ketiadaan Evaluasi Out-of-Sample Terdokumentasi:** Belum ada artefak laporan evaluasi *hold-out* / *cross-validation* 3 target (`kategori`, `urgensi`, `unit_tujuan`) maupun pembandingan objektif `experiment_raw` vs `IndonesianTextPreprocessor` (`sastrawi_v1`).
4. **Ketiadaan `manifest.json` & Verifikasi Checksum Unified Pipeline:** `ArtifactLoader._load_unified_pipeline()` memuat `pipeline_aspirasi_ums.joblib` dengan `verify_checksums=False` karena `app/modules/classification/artifacts/manifest.json` belum tersedia.
5. **Anonimisasi Teks Bebas Saat Inferensi:** Mode aktif `experiment_raw` pada `LinearSvmPipeline` belum meredaksi pola PII inline (NIM, email, nomor HP/WA, URL, nomor ID numerik panjang) *in-memory* sebelum vektorisasi TF-IDF.
6. **Sinkronisasi Dokumentasi:** `PRD.md`, `business-rules.md`, `data-model-design-phase-2.2.0.md`, dan `architecture.md` masih memuat catatan lama era `O-01`/`O-02` `OPEN` dan direktori `ml/`.

---

## 2. Perubahan Setiap Subfase

### Phase 8.6.1 — Dataset Governance & Experiment Cleanup
1. **Penghapusan File Duplikat:** Menghapus `app/modules/classification/experiments.py`. Seluruh import runtime maupun test telah mengarah ke paket `app/modules/classification/experiments/` dan diisolasi dari proses startup FastAPI.
2. **Dukungan 3 Target Resmi:** `TargetName` pada `experiments/dataset.py` dan `experiments/experiments.py` diperluas menjadi `Literal["kategori", "urgensi", "unit_tujuan"]` dengan validasi terhadap `CANONICAL_TARGET_UNITS` (`13` unit). Blokir lama `FORBIDDEN_O02_TARGET_COLUMN` dihapus, sementara `FORBIDDEN_PII_COLUMNS` tetap ditolak keras.
3. **Pemisahan Eksperimen MVP vs Ekspor Produksi:**
   - `DatasetRecord` diperluas untuk membaca seluruh 12 kolom `dataset_aspirasi_ums_full.csv` (termasuk `source_type`, `generation_id`, `skenario`, `unit_status`, `alasan_unit`) sambil mempertahankan `extra="forbid"` dan `is_verified=False` untuk data sintetis.
   - `prepare_target_dataset(..., allow_unverified_synthetic=False)` dan `audit_dataset(..., allow_unverified_synthetic=False)` mempertahankan gating `is_verified=True` sebagai default. Eksperimen MVP harus mengaktifkan `allow_unverified_synthetic=True` secara eksplisit (hanya berlaku bagi baris `source_type == "synthetic_llm_assisted"`).
   - `export_verified_artifact_bundle()` menegakkan pemisahan kebijakan ekspor: dataset yang mengandung baris belum terverifikasi/sintetis (`not ds.is_production_export_eligible`) ditolak keras dengan `UNVERIFIED_DATASET_EXPORT_BLOCKED` pada ekspor produksi maupun tanpa `allow_ineligible_export=True`, terlepas dari `allow_unverified_synthetic`.
4. **Sinkronisasi Dokumentasi:** Memperbarui `docs/PRD.md`, `docs/business-rules.md`, `docs/data-model-design-phase-2.2.0.md`, dan `docs/architecture.md`.

### Phase 8.6.2 — Reproducibility & Technical Model Evaluation
1. **Modul Evaluasi Deterministik:** Menambahkan `app/modules/classification/experiments/evaluation.py` dan entrypoint `app/modules/classification/experiments/__main__.py` (`python -m app.modules.classification.experiments`).
2. **Evaluasi Out-of-Sample Berpasangan:** Menjalankan evaluasi deterministik (`random_state=42`) dengan **80/20 Stratified Hold-Out Split** dan **5-Fold `StratifiedKFold`** pada split yang identik untuk membandingkan `experiment_raw` dan `sastrawi_v1` (`IndonesianTextPreprocessor`) di ketiga target (`kategori`, `urgensi`, `unit_tujuan`) menggunakan `TfidfVectorizer(ngram_range=(1,2), min_df=2, sublinear_tf=True, norm="l2")` + `CalibratedClassifierCV(cv=3, method="sigmoid", estimator=LinearSVC(C=1.0, class_weight="balanced"))`.
3. **Penyimpanan Laporan:** Menyimpan metrik agregat lengkap (`accuracy`, `macro_precision`, `macro_recall`, `macro_f1`, `weighted_f1`, per-class `classification_report`, `confusion_matrix`, diagnostik PySastrawi, dan daftar keterbatasan) tanpa teks mentah/PII di `app/modules/classification/artifacts/evaluation_report.json`.

### Phase 8.6.3 — Model Manifest & Artifact Security
1. **Skema Manifest Unified Pipeline:** Memperluas `ModelArtifactManifest` pada `app/modules/classification/ml/loader.py` agar mendukung `bundle_format="unified_pipeline"` (selain `"split_artifacts"` yang tetap *backward-compatible*), `preprocessing_mode`, `compatible_sklearn_versions`, dan `UnifiedPipelineArtifactSpec`.
2. **Penerbitan `manifest.json`:** Menerbitkan `app/modules/classification/artifacts/manifest.json` untuk `model_result/pipeline_aspirasi_ums.joblib` dengan SHA-256 aktual (`01c0b5686be0c5ef9a5bcf1cdd3956e661b8158d42b71790e32e1ea5fcc3fd47`), versi `scikit-learn` (`1.9.1`, kompatibel `1.9.*`), fingerprint preprocessing `experiment-tfidf-raw-v1` (`8f2edfaf098d0e2e8fc725f864276414e5635ecd8aec02f228c4625844bc8a77`), ukuran vocabulary (`10360`), serta kelas lengkap untuk 9 kategori, 4 urgensi, dan 13 unit tujuan.
3. **Penegakan Keamanan `ArtifactLoader`:**
   - `ML_VERIFY_CHECKSUMS=True` kini wajib memverifikasi SHA-256 unified pipeline (`CHECKSUM_MISMATCH` bila dimodifikasi, `CHECKSUM_MISSING` bila checksum dihilangkan).
   - Menegakkan validasi `compatible_sklearn_versions` (`SKLEARN_VERSION_INCOMPATIBLE`), pencegahan *path traversal* (`UNSAFE_ARTIFACT_PATH`), validasi kelas manifest (`MANIFEST_CLASSES_MISMATCH`), dan penanganan aman JSON/skema invalid (`MANIFEST_INVALID`).
   - Seluruh kegagalan manifest/checksum mengembalikan `ModelLoadState.UNAVAILABLE` tanpa menghentikan startup FastAPI dan tanpa menggagalkan pengajuan aspirasi.
4. **Anonimisasi Teks Bebas Sebelum Inferensi:** Memindahkan `anonymize_text()` dan `AnonymizationResult` ke `app/modules/classification/ml/preprocessing.py` serta menambahkan `preprocess_raw_experiment_text(..., anonymize_pii=True)`. `LinearSvmPipeline._prepare_inference_text()` kini meredaksi NIM UMS, email, nomor HP/WA, URL, dan nomor ID numerik 12–18 digit *in-memory* sebelum vektorisasi TF-IDF pada mode `experiment_raw` maupun `sastrawi_v1`.

---

## 3. File yang Dibuat, Diubah, dan Dihapus

| Aksi | File | Ringkasan |
|---|---|---|
| **Dihapus** | `app/modules/classification/experiments.py` | Menghapus duplikat usang dengan import rusak. |
| **Dibuat** | `app/modules/classification/experiments/evaluation.py` | Pipeline evaluasi out-of-sample deterministik 3 target (`experiment_raw` vs `sastrawi_v1`). |
| **Dibuat** | `app/modules/classification/experiments/__main__.py` | CLI entrypoint paket `experiments`. |
| **Dibuat** | `app/modules/classification/artifacts/manifest.json` | Manifest integritas SHA-256 unified pipeline aktif. |
| **Dibuat** | `app/modules/classification/artifacts/evaluation_report.json` | Laporan metrik teknis non-PII hasil benchmark 3 target. |
| **Dibuat** | `docs/reports/phase-8.6.1-8.6.3-completion-report.md` | Laporan penyelesaian Phase 8.6.1–8.6.3. |
| **Diubah** | `app/modules/classification/ml/preprocessing.py` | `anonymize_text()`, `AnonymizationResult`, `preprocess_raw_experiment_text()`. |
| **Diubah** | `app/modules/classification/ml/loader.py` | Dukungan `unified_pipeline` pada `ModelArtifactManifest` & `ArtifactLoader`, cek versi `sklearn`, wajib SHA-256 saat `verify_checksums=True`. |
| **Diubah** | `app/modules/classification/ml/pipeline.py` | Anonimisasi teks bebas *in-memory* sebelum vektorisasi pada `LinearSvmPipeline`. |
| **Diubah** | `app/modules/classification/experiments/dataset.py` | Dukungan 3 target (`unit_tujuan`), `allow_unverified_synthetic`, `preprocessing_mode`, metadata audit sintetis. |
| **Diubah** | `app/modules/classification/experiments/experiments.py` | Dukungan 3 target & pemisahan ketat kebijakan eksperimen vs ekspor produksi (`UNVERIFIED_DATASET_EXPORT_BLOCKED`). |
| **Diubah** | `app/modules/classification/experiments/exporter.py` | Pembaruan catatan metadata target `unit_tujuan` dan `kategori`. |
| **Diubah** | `app/modules/classification/experiments/__init__.py` | Ekspor simbol modul `evaluation.py`. |
| **Diubah** | `test/classification/test_wave453_ml_dataset_experiments.py` | Pembaruan uji O-02 menjadi 3 target validasi `CANONICAL_TARGET_UNITS`, gating produksi, dan uji reprodusibilitas evaluasi. |
| **Diubah** | `test/classification/test_ml_pipeline_integration.py` | Uji `manifest.json` aktif, keamanan manifest/checksum, *graceful degradation* saat submit, dan invariansi anonimisasi PII. |
| **Diubah** | `docs/PRD.md`, `docs/business-rules.md`, `docs/data-model-design-phase-2.2.0.md`, `docs/architecture.md`, `docs/README.md` | Sinkronisasi status ML/O-01/O-02, tata kelola dataset sintetis, dan indeks laporan. |

*Catatan:* `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib` tetap utuh (SHA-256 tidak berubah) dan tidak ada perubahan pada frontend, `.env`, maupun migrasi Alembic.

---

## 4. Keputusan Dataset Governance

1. **Status Verifikasi Tetap Jujur (`is_verified=False`):** Seluruh `1.800` baris pada `dataset_aspirasi_ums_full.csv` memiliki `source_type = "synthetic_llm_assisted"` dan tetap berstatus `is_verified = False` (`verified_rows = 0`, `unverified_rows = 1800`, `unit_needs_review_rows = 69`).
2. **Pemisahan Eksperimen vs Ekspor Produksi:**
   - `allow_unverified_synthetic=True` hanya mengizinkan data sintetis masuk ke evaluasi/eksperimen MVP.
   - Ekspor artifact produksi (`export_verified_artifact_bundle`) menolak dataset yang memiliki baris `is_verified=False` (`UNVERIFIED_DATASET_EXPORT_BLOCKED`), sehingga model baru hanya boleh diekspor untuk produksi setelah tersedia korpus riil mahasiswa terverifikasi (`is_verified=True`) pasca-MVP.
3. **Kesiapan Retraining Pasca-MVP:** Pipeline `experiments/` mendukung 3 target kanonis secara penuh, sehingga ketika data mahasiswa riil terverifikasi tersedia kelak, retraining dapat dilakukan tanpa merombak arsitektur.

---

## 5. Hasil Evaluasi Teknis

Evaluasi dijalankan secara deterministik (`random_state=42`, `test_size=0.2` → `1.440` train / `360` test, serta `5-fold StratifiedKFold`) pada `1.800` baris korpus sintetis. **Catatan penting:** Metrik berikut mengukur konsistensi *out-of-sample* pada dataset sintetis LLM (`is_verified=False`), **bukan** bukti akurasi pada aspirasi riil mahasiswa UMS.

| Target | Mode Preprocessing | Hold-out Accuracy | Macro Precision | Macro Recall | Macro F1 | Weighted F1 | 5-Fold CV Macro F1 (Mean) | Baseline Majority (Acc / Macro F1) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **`kategori`** (`9` kelas) | **`experiment_raw`** *(aktif)* | **`0.9861`** | `0.9863` | `0.9861` | **`0.9861`** | `0.9861` | **`0.9844`** | `0.1111` / `0.0222` |
| **`kategori`** (`9` kelas) | `sastrawi_v1` | `0.9806` | `0.9808` | `0.9806` | `0.9806` | `0.9806` | `0.9788` | `0.1111` / `0.0222` |
| **`urgensi`** (`4` kelas) | **`experiment_raw`** *(aktif)* | **`0.9250`** | `0.9290` | `0.9263` | **`0.9268`** | `0.9252` | **`0.9303`** | `0.2778` / `0.1087` |
| **`urgensi`** (`4` kelas) | `sastrawi_v1` | `0.8944` | `0.8967` | `0.8944` | `0.8953` | `0.8946` | `0.9057` | `0.2778` / `0.1087` |
| **`unit_tujuan`** (`13` kelas) | **`experiment_raw`** *(aktif)* | **`0.9583`** | `0.9577` | `0.9531` | **`0.9543`** | `0.9584` | **`0.9724`** | `0.1278` / `0.0174` |
| **`unit_tujuan`** (`13` kelas) | `sastrawi_v1` | `0.9444` | `0.9365` | `0.9214` | `0.9241` | `0.9441` | `0.9635` | `0.1278` / `0.0174` |

### Analisis Diagnostik & Keputusan Preprocessing
- Diagnostik `evaluate_preprocessing_impact()` atas `1.800` dokumen menunjukkan `sastrawi_v1` mereduksi `70.098` token mentah menjadi `46.656` token (retensi `0.6656`), dengan `20.722` stopword pra-stemming dan `2.099` kolisi pasca-stemming (mis. `"peserta" -> "serta"`, `"pembaruan" -> "baru"`, `"permohonan" -> "mohon"`, `"persetujuan" -> "tuju"`, `"perbaikan" -> "baik"`).
- Pada perbandingan berpasangan, `experiment_raw` (unigram+bigram, `min_df=2`, `lowercase=True`, tanpa stemming PySastrawi) menghasilkan performa lebih tinggi dan stabil pada ketiga target serta selaras 100% dengan `pipeline_aspirasi_ums.joblib` aktif. Karena itu, **model runtime tidak diganti**.
- Laporan lengkap per-class `classification_report` dan `confusion_matrix` tersimpan di [evaluation_report.json](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/artifacts/evaluation_report.json).

---

## 6. Implementasi Manifest dan Checksum

- Berkas [manifest.json](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/classification/artifacts/manifest.json) mendeskripsikan unified pipeline `model_result/pipeline_aspirasi_ums.joblib` secara akurat:
  - `bundle_format`: `"unified_pipeline"`
  - `model_version`: `"pipeline-aspirasi-ums-mvp-v1"`
  - `preprocessing_mode`: `"experiment_raw"` (`config_fingerprint`: `8f2edfaf098d0e2e8fc725f864276414e5635ecd8aec02f228c4625844bc8a77`)
  - `compatible_sklearn_versions`: `["1.9.1", "1.9.*"]`
  - `pipeline.sha256`: `01c0b5686be0c5ef9a5bcf1cdd3956e661b8158d42b71790e32e1ea5fcc3fd47` (`vocabulary_size`: `10360`)
  - `targets`: seluruh `9` kelas `kategori`, `4` kelas `urgensi`, dan `13` kelas `unit_tujuan`.
- `ArtifactLoader.load()` memverifikasi manifest, kompatibilitas `scikit-learn`, anti-path-traversal, SHA-256 (`ML_VERIFY_CHECKSUMS=True`), tipe `Pipeline` + `MultiOutputClassifier` + `CalibratedClassifierCV(LinearSVC)`, serta daftar kelas target. Setiap kegagalan menurunkan status secara aman ke `ModelLoadState.UNAVAILABLE` / `DEGRADED` tanpa memblokir startup maupun pengajuan aspirasi.

---

## 7. Pengujian dan Hasilnya

| Perintah Verifikasi | Cakupan | Hasil |
|---|---|---|
| `.\.venv\Scripts\python.exe -m app.modules.classification.experiments.evaluation` | Benchmark deterministik 3 target pada `dataset_aspirasi_ums_full.csv` | **Lulus** — Menghasilkan `evaluation_report.json` |
| `.\.venv\Scripts\python.exe -m pytest test/classification/ -v` | Unit, integrasi DB terisolasi, API HITL, manifest security, PII anonymization, & dataset/experiment tests | **27 passed, 0 failed** (`15.42s`) |
| `.\.venv\Scripts\python.exe -m pytest -v` | Full backend regression suite pada DB test terisolasi | **148 passed, 0 failed** (`225.08s`) |
| `.\.venv\Scripts\python.exe -m alembic check` | Validasi drift skema ORM vs migrasi MySQL 8 | **Lulus** (`No new upgrade operations detected`) |
| `.\.venv\Scripts\python.exe -c "from app.main import app; print('OpenAPI paths:', len(app.openapi()['paths']))"` | Inventaris unique OpenAPI paths | **`56`** (tidak berubah) |

---

## 8. Risiko yang Tersisa

1. **Generalisasi Lapangan Belum Teruji:** Model aktif dilatih dari `1.800` baris sintetis (`is_verified=False`). Keandalan pada gaya bahasa alami, singkatan, dan tipologi aspirasi mahasiswa UMS sesungguhnya baru dapat diukur setelah pengumpulan dan pelabelan korpus riil (`is_verified=True`) pasca-MVP.
2. **Ketimpangan Kelas `unit_tujuan` & Label `needs_review`:** Kelas minoritas pada `unit_tujuan` (`40` sampel) dan `69` baris `unit_status=needs_review` pada korpus sintetis memerlukan validasi manusia (HITL) secara konsisten oleh Ketua Komisi I.
3. **Sinkronisasi Tampilan Frontend & Ringkasan API (Cakupan Phase 8.6.4–8.6.6):** Sesuai audit Phase 8.6.0, penyelarasan payload ringkas preview ML pada daftar/summary backend serta tampilan `model_readiness`, `riwayat_prediksi_ml`, `pesan_error_ringkas`, dan status rekomendasi pada UI frontend berada di tahap berikutnya.

---

## 9. Kesiapan Melanjutkan Phase 8.6.4–8.6.6

**SIAP.** Seluruh fondasi tata kelola dataset, evaluasi out-of-sample 3 target yang dapat direproduksi, pengamanan `manifest.json` + verifikasi SHA-256 runtime, anonimisasi teks bebas sebelum inferensi, dan *graceful degradation* telah terverifikasi lulus penuh (`148/148` pytest, `alembic check` bersih, `56` OpenAPI paths utuh). Sistem siap dilanjutkan ke **Phase 8.6.4–8.6.6** setelah mendapat persetujuan Anda.
