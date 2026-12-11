# Classification Artifacts

Direktori ini menyimpan artifact model Machine Learning dan dataset referensi untuk modul `classification`:

- `model_result/pipeline_aspirasi_ums.joblib` — Pipeline final terlatih (`TfidfVectorizer` + `MultiOutputClassifier(CalibratedClassifierCV(LinearSVC, method="sigmoid"))`) yang dimuat satu kali saat startup FastAPI melalui `ArtifactLoader` (`app/modules/classification/ml/loader.py`).
- `dataset/dataset_aspirasi_ums_full.csv` — Dataset eksperimen acuan (`9` kategori, `4` tingkat urgensi, `13` unit tujuan).

> File biner `.joblib` dan `.csv` diabaikan oleh `.gitignore` dan tidak dimodifikasi saat aplikasi runtime berjalan.
