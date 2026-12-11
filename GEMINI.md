---
description: Guardrail wajib, keamanan, privasi, RBAC, dan invarian arsitektur backend Sistem Pengaduan & Aspirasi Mahasiswa DPM UMS.
---

# Project Rules — Backend DPM UMS

## 1. Keselamatan Database, Lingkungan & Repositori Terkait
- **Dilarang keras** memodifikasi database development (`db_pengaduan_aspirasi`), production, `.env` lokal, `dataset-generator`, maupun repository frontend (`D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa`) saat mengerjakan tugas backend.
- Seluruh pengujian DB wajib berjalan melalui `TestDatabaseContext` (`test/db_guard.py`) pada database pengujian terisolasi (`db_pengaduan_aspirasi_pytest` / `test_db_pengaduan_*`), dan memastikan `LEFTOVER_PYTEST_DBS` bersih setelah test selesai.
- Jangan melakukan `git commit`, `git reset`, `git clean`, atau `git checkout` destruktif tanpa instruksi eksplisit pengguna. Pertahankan seluruh perubahan lokal yang belum di-commit.

## 2. Tata Kelola Dokumentasi, Kontrak & Keputusan Bisnis
- Jangan membuat ulang dokumen PRD, arsitektur, ERD, atau audit ketika acuan resmi di `docs/` (`business-rules.md`, `PRD.md`, `architecture.md`, `api-contract.md`, dan dokumen Phase 2.2.0) sudah tersedia; lakukan pemeriksaan terarah sesuai cakupan tugas.
- Jika pengguna menempelkan rencana tahap lama untuk melanjutkan pekerjaan, **periksa lebih dulu** `git status --short` dan isi aktual `app/` serta `test/` sebelum menyusun rencana atau menulis kode.
- **Disiplin Status & Master Kanonis:** Gunakan keputusan `DECIDED` sebagai aturan implementasi. Jangan mempromosikan `PROPOSED`/`OPEN` (seperti `is_rahasia` atau kebijakan pemulihan kode akses) menjadi `DECIDED`, jangan mengarang data operasional UMS fiktif (fakultas/prodi/lokasi), dan jangan mengubah 9 kategori / 13 unit kanonis pada `app/modules/classification/ml/constants.py` secara sepihak.

## 3. Keamanan, RBAC, Privasi & Integritas Audit
- **Privasi, Kode Akses & Log:** Jangan pernah mencatat teks mentah `judul`/`isi` aspirasi anonim, PII pelapor (`nama`, `nim`, `email`, `whatsapp`), `kode_akses`, `captcha_token`, atau secret ke log/respons publik. Jangan mengembalikan `kode_akses` plaintext setelah respons pembuatan awal atau meletakkannya di URL. `RequestContextLoggingMiddleware` wajib tetap memasking `client_ip` pada `/api/v1/public/aspirations*`.
- **RBAC Granular & Isolasi `super_admin`:** Seluruh endpoint `/dashboard/*` dan `/admin/meta/*` wajib menegakkan permission DB via `require_permissions(...)` (`PermissionCode`), bukan cek nama role. Mutasi terautentikasi wajib memakai `require_csrf`. Master data formulir dikelola melalui `master.*.manage` (`koordinator`); jangan memberikan izin operasional/workflow/advokasi Komisi I kepada `super_admin` dan pertahankan guard `_ensure_no_role_escalation` di `app/modules/users/service.py`.
- **Riwayat Append-Only:** Jangan melakukan hard delete terhadap `riwayat_status`, `riwayat_validasi_klasifikasi`, maupun `riwayat_ekspor`, atau terhadap master data yang sudah direferensikan aspirasi.

## 4. Pipeline Intake, ML & Async SQLAlchemy
- **Commit Sebelum ML:** Alur submit wajib memverifikasi CAPTCHA lebih dulu, lalu me-persist + `commit()` aspirasi sebelum memanggil `ClassificationService.classify_after_submit()` agar kegagalan inferensi `LinearSVC` + `TfidfVectorizer` tidak pernah menggagalkan penyimpanan aspirasi. Pertahankan pemisahan hasil prediksi `prediksi_ml` dari keputusan validasi manusia (`riwayat_validasi_klasifikasi`).
- **Async SQLAlchemy Session:** Hindari `await session.expire_all()` setelah `commit()` karena dapat memicu `MissingGreenlet` pada relasi/atribut aktor. Simpan ID skalar sebelum `commit()` dan gunakan `.execution_options(populate_existing=True)` pada query reload.
