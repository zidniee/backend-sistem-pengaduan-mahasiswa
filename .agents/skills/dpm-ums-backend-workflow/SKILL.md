---
name: dpm-ums-backend-workflow
description: >-
  Checklist dan prosedur teknis untuk mengimplementasikan fitur, model & migrasi
  Alembic, pipeline ML Linear SVM + TF-IDF, dan verifikasi regresi pada backend
  FastAPI + MySQL 8 Modular Monolith DPM UMS.
---

# DPM UMS Backend Implementation & Verification Workflow

Gunakan skill ini setiap kali menambah atau mengubah modul, model SQLAlchemy,
endpoint API, migrasi Alembic, atau komponen ML di `app/` dan `test/`.

## 1. Pemeriksaan Pra-Eksekusi (Terarah)
1. Cek state aktual dengan `git status --short` dan daftar revisi di `alembic/versions/` agar tidak mengulang tahap yang sudah selesai.
2. Untuk perubahan router/API: periksa `app/main.py` (`_build_api_v1_router`) dan hitung **unique OpenAPI URL paths** (bukan jumlah method HTTP).
3. Di PowerShell 5.1, gunakan `.\.venv\Scripts\python.exe` secara langsung; jangan memakai `&&` / `||` atau utilitas POSIX (`grep`, `head`, `rm -rf`).
4. Cek `docs` untuk daftar endpoint, model, dan migrasi yang terdokumentasi. Jika ada perubahan, perbarui dokumen tersebut.
5. Cek `docs/PRD.md` untuk daftar endpoint, model, dan migrasi yang terdokumentasi. Jika ada perubahan, perbarui dokumen tersebut.
6. Jika perubahan dilakukan di frontend, periksa skill `../sistem-pengaduan-aspirasi-mahasiswa/.agents/skills/dpm-ums-frontend-integration/SKILL.md` dan `../sistem-pengaduan-aspirasi-mahasiswa/GEMINI.md` untuk prosedur sinkronisasi dan verifikasi.


## 2. Pola Teknis Penting di Repo Ini

### A. Registry Model & Migrasi Alembic MySQL 8
- Setiap modul baru yang memiliki model ORM wajib didaftarkan dalam urutan topologi di `app/models/registry.py` (`MODEL_MODULES`) agar `Base.metadata` dan `alembic check` akurat.
- Sebelum menjalankan `op.drop_constraint(..., type_='unique')` pada kolom yang direferensikan Foreign Key, **buat lebih dulu** indeks non-unik pengganti (`op.create_index(...)`) untuk mencegah MySQL `ERROR 1553`.
- Lengkapi `downgrade()` dengan guard `COUNT(*)` jika perubahan mengubah kolom `NOT NULL -> NULL` atau melonggarkan `UNIQUE` menjadi `1:N`.
- Wajib verifikasi round-trip (`upgrade` & `downgrade`) pada DB test terisolasi dan pastikan `.\.venv\Scripts\python.exe -m alembic check` bebas drift tanpa menyentuh `db_pengaduan_aspirasi`.

### B. Query MySQL `ONLY_FULL_GROUP_BY`, Upload & Async Reload
- Pada agregasi analitik (`reports`, `dashboard`, `advocacy`), hindari kolom non-agregat di luar `GROUP BY`; pisahkan query agregasi terkelompok lalu gabungkan di Python bila perlu menjaga seluruh item detail.
- Simpan file upload/ekspor hanya di bawah `settings.UPLOAD_DIR` (`uploads/`, `uploads/reports/`) di luar webroot dengan sanitasi path dan bersihkan file sementara jika transaksi DB gagal.
- Gunakan `.execution_options(populate_existing=True)` saat mengambil ulang entitas setelah `await session.commit()` alih-alih `session.expire_all()`.

### C. Pipeline & Pengujian ML (`LinearSVC` + `TfidfVectorizer`)
- Gunakan satu sumber preprocessing (`IndonesianTextPreprocessor` di `app/modules/classification/ml/preprocessing.py`). Perhatikan bahwa `PySastrawi` melakukan stemming sebelum filter stopword pasca-stemming (mis. `"perbaikan"` -> `"baik"` terhapus sebagai stopword).
- Artifact produksi dimuat saat startup melalui `ArtifactLoader` dari `app/modules/classification/artifacts/` (`model_result/pipeline_aspirasi_ums.joblib`, `dataset/dataset_aspirasi_ums_full.csv`), bukan folder terpisah.
- Semua fixture dataset / `.joblib` untuk pengujian **harus** ditulis di `tmp_path` pytest — jangan menimpa artifact operasional di `app/modules/classification/artifacts/`.

## 3. Sinkronisasi Test Inventaris & Verifikasi Akhir
Setiap kali menambah, mengubah, atau menghapus endpoint FastAPI atau tabel skema:
1. Perbarui `expected_paths` di `test/test_auth06_integration.py` (memastikan seluruh rute `/dashboard/*` dan `/admin/meta/*` memakai dependency RBAC + `require_csrf` pada mutasi).
2. Perbarui statement import dan `assert len(app.openapi()['paths']) == <jumlah>` di `test/test_foundation_stabilization.py` (serta `test/test_database_schema.py` jika mengubah daftar tabel/enum).
3. Perbarui `assert len(application.openapi()["paths"]) == <jumlah>` di `test/classification/test_wave451_ml_foundation.py`.
4. Jalankan validasi:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest <file_test_terkait> -v
   .\.venv\Scripts\python.exe -m pytest -v
   .\.venv\Scripts\python.exe -m alembic check
   .\.venv\Scripts\python.exe -c "from app.main import app; print('OpenAPI paths:', len(app.openapi()['paths']))"
   ```
5. Verifikasi akhir: database dev tetap pada revisi awalnya (`LEFTOVER_PYTEST_DBS = []`), `.env` dan frontend tidak berubah.
