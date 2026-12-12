# Proposal Pembelajaran (`/learn`) — Seluruh Projek `D:\Skripsi\website\`

## 1. Inventarisasi Projek yang Ditemukan

Hasil inspeksi *read-only* terhadap `D:\Skripsi\website\` menemukan **3 projek aktif** yang saling terhubung dalam ekosistem **Sistem Pengaduan & Aspirasi Mahasiswa DPM UMS**:

| No | Direktori Projek | Jenis / Stack | Kustomisasi Eksisting | Celah yang Ditemukan |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa` | FastAPI + SQLAlchemy 2.x Async + MySQL 8 + Alembic + Redis + Linear SVM (`scikit-learn`) | `GEMINI.md`, `.agents/skills/dpm-ums-backend-workflow/SKILL.md` | `SKILL.md` §3 belum mencantumkan `test/classification/test_wave451_ml_foundation.py` dalam daftar 3 file test yang mengunci jumlah OpenAPI paths. |
| 2 | `D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa` | Next.js `16.3.6` + React `19.2.8` + TypeScript `5` + Tailwind CSS `4` | `AGENTS.md` (blok otomatis `next dev`), `CLAUDE.md` (`@AGENTS.md`), 9 skill UI eksternal di `.agents/skills/` | Belum memiliki `GEMINI.md` dan belum ada skill workflow integrasi frontend–backend (BFF proxy, CSRF *double-submit*, RBAC permission, test runner `node --test`). |
| 3 | `D:\Skripsi\website\dataset-generator` | Workspace skrip Python & kurasi dataset sintetis CSV 12 kolom (`outputs/`, `work/`) | `.agents/skills/aspirasi-dataset/`, `.agents/skills/aspirasi-evaluator/` | Belum memiliki `GEMINI.md`; instruksi skill masih merujuk path Linux container (`/mnt/user-data/...`) alih-alih direktori Windows lokal (`outputs/` & `work/`). |

> [!NOTE]
> **Alasan Tidak Mengisi Global `C:\Users\MSI\.gemini\GEMINI.md`:** Aturan spesifik DPM UMS disimpan di masing-masing akar projek (`<repo>\GEMINI.md` dan `<repo>\.agents\skills\`) agar tidak membebani konteks projek lain di mesin yang sama (seperti `nalargizi` atau `tbcheck`). Selain itu, penemuan aturan otomatis berhenti di akar `.git` masing-masing repo sehingga aturan harus berada di dalam tiap projek, bukan di folder induk `D:\Skripsi\website\`.

---

## 2. Ringkasan Perubahan yang Diusulkan

| Aksi | Target File | Tipe | Alasan Utama | Perkiraan Ukuran |
| :--- | :--- | :--- | :--- | :--- |
| **UPDATE** | `D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa\.agents\skills\dpm-ums-backend-workflow\SKILL.md` | Skill (lokal repo) | Menambahkan `test/classification/test_wave451_ml_foundation.py` ke daftar file test yang mengunci jumlah path OpenAPI agar tidak terlewat saat menambah endpoint. | ~3.6 KB |
| **CREATE** | `D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa\GEMINI.md` | Rule always-on | Menjaga `AGENTS.md`/`CLAUDE.md` tetap utuh, mengunci batas server-only secret vs `NEXT_PUBLIC_*`, kebijakan CSRF/auth BFF, larangan render `confidencePercent` ML, dan perlindungan perubahan lokal. | ~2.7 KB *(batas 24 KB)* |
| **CREATE** | `D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa\.agents\skills\dpm-ums-frontend-integration\SKILL.md` | Skill (on-demand) | Prosedur penambahan/penggantian route prototipe ke FastAPI `/api/v1/*`, forwarding cookie/CSRF di `bffAuthProxy.ts`, sinkronisasi `BACKEND_PERMISSIONS`, dan verifikasi (`lint`, `tsc`, `node --test`). | ~3.1 KB |
| **CREATE** | `D:\Skripsi\website\dataset-generator\GEMINI.md` | Rule always-on | Memetakan path skill ke struktur Windows lokal (`outputs/` & `work/`), menjaga keutuhan 13 unit & 9 kategori + kolom terkunci `work/backup/`, dan mencegah klaim keliru atas data sintetis. | ~2.1 KB *(batas 24 KB)* |

---

## 3. Rincian Usulan Isi File

### A. Backend — Pembaruan Minor `.agents/skills/dpm-ums-backend-workflow/SKILL.md`

**Diff yang diusulkan pada Bagian `## 3. Sinkronisasi Test Inventaris & Verifikasi Akhir`:**

```diff
 ## 3. Sinkronisasi Test Inventaris & Verifikasi Akhir
 Setiap kali menambah, mengubah, atau menghapus endpoint FastAPI:
 1. Perbarui `expected_paths` di `test/test_auth06_integration.py` (memastikan seluruh rute `/dashboard/*` dan `/admin/meta/*` memakai dependency RBAC + `require_csrf` pada mutasi).
 2. Perbarui statement standalone import dan `assert len(app.openapi()['paths']) == <jumlah>` di `test/test_foundation_stabilization.py`.
+3. Perbarui asersi `assert len(application.openapi()["paths"]) == <jumlah>` di `test/classification/test_wave451_ml_foundation.py`.
-3. Jalankan validasi:
+4. Jalankan validasi:
    ```powershell
    .\.venv\Scripts\python.exe -m pytest <file_test_terkait> -v
    .\.venv\Scripts\python.exe -m pytest -v
    .\.venv\Scripts\python.exe -m alembic check
    .\.venv\Scripts\python.exe -c "from app.main import app; print('OpenAPI paths:', len(app.openapi()['paths']))"
    ```
-4. Verifikasi akhir: database dev tetap pada revisi awalnya (`LEFTOVER_PYTEST_DBS = []`), `.env` dan frontend tidak berubah.
+5. Verifikasi akhir: database dev tetap pada revisi awalnya (`LEFTOVER_PYTEST_DBS = []`), `.env` dan frontend tidak berubah.
```

---

### B. Frontend — File Baru `sistem-pengaduan-aspirasi-mahasiswa/GEMINI.md`

```markdown
---
description: Guardrail keamanan, arsitektur Next.js 16 BFF, RBAC, dan integrasi backend untuk frontend Sistem Pengaduan & Aspirasi Mahasiswa DPM UMS.
---

# Project Rules — Frontend DPM UMS

## 1. Kompatibilitas Next.js 16 & Keselamatan Workspace
- Tetap ikuti `AGENTS.md` / `CLAUDE.md`: sebelum menulis atau memodifikasi API Next.js (`16.3.6`), baca dokumentasi terkait di `node_modules/next/dist/docs/`. Jangan menghapus blok `<!-- BEGIN:nextjs-agent-rules -->` di `AGENTS.md` karena dihasilkan ulang oleh `next dev`.
- Jangan melakukan `git commit`, `git reset`, `git clean`, atau `git checkout` destruktif tanpa instruksi eksplisit pengguna. Pertahankan seluruh perubahan lokal yang belum di-commit.
- Saat mengerjakan tugas frontend, jangan memodifikasi repository backend (`D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa`), database MySQL backend, maupun `dataset-generator` kecuali diminta eksplisit.

## 2. Keamanan Auth, CSRF & Batas Server/Client
- **Jangan pernah** menyimpan token sesi/refresh ke `localStorage`/`sessionStorage` atau memalsukan permission/role di sisi klien (`mapBackendUserToFrontendUser` tidak boleh mengarang izin ketika `permissions` kosong).
- **Batas Environment:** Secret server (`DPM_SESSION_SECRET`, `INTERNAL_API_BASE_URL`, dan konfigurasi internal lainnya) hanya boleh dibaca melalui `src/config/serverEnv.ts` — dilarang keras mengimpor modul tersebut di komponen `"use client"`. Jangan meletakkan secret/kredensial di `NEXT_PUBLIC_*` dan jangan mengakses `process.env.NEXT_PUBLIC_*` secara dinamis (`src/config/env.ts`).
- **CSRF & Otorisasi Server:** Seluruh mutasi Route Handler `/api/dashboard/*` wajib memanggil `validateDashboardCsrf(request)` dan guard sesi/otorisasi di `src/features/dashboard/server/authGuard.ts`. Mutasi dari klien harus dikirim melalui `httpClient.ts` agar header double-submit `X-CSRF-Token` (dari cookie `dpm_ums_csrf`) terpasang otomatis.

## 3. Keselarasan Kontrak Backend & ML
- **Larangan Confidence Score ML:** Jangan menampilkan persentase kepercayaan / `confidencePercent` ML pada UI (`@deprecated` di `src/features/dashboard/types.ts`) karena klasifikasi menggunakan Linear SVM + TF-IDF tanpa metrik confidence bisnis.
- **Kejujuran Data Master & Layanan:** Jangan mengarang data fakultas/prodi/unit tujuan baru di luar konstanta/kontrak backend resmi (`src/features/auth/permissions.ts`, `src/config/env.ts`) dan jangan mengabaikan jalur BFF proxy `/api/v1/*` ketika `NEXT_PUBLIC_API_BASE_URL` dikosongkan.
```

---

### C. Frontend — Skill Baru `sistem-pengaduan-aspirasi-mahasiswa/.agents/skills/dpm-ums-frontend-integration/SKILL.md`

```markdown
---
name: dpm-ums-frontend-integration
description: >-
  Checklist integrasi endpoint FastAPI ke Next.js 16 App Router (BFF proxy, cookie
  HttpOnly, CSRF double-submit, sinkronisasi RBAC permissions) dan verifikasi lint,
  TypeScript, serta integration test pada frontend DPM UMS.
---

# DPM UMS Frontend Integration & Verification Workflow

Gunakan skill ini saat menyambungkan UI atau Route Handler Next.js ke backend
FastAPI (`api/v1/*`), mengubah alur auth/RBAC/CSRF, atau memverifikasi perubahan
kode di `src/`.

## 1. Pemeriksaan Pra-Eksekusi
1. Baca dokumentasi Next.js relevan di `node_modules/next/dist/docs/` jika menyentuh App Router, Route Handler, `cookies()`, atau `headers()`.
2. Periksa `src/config/env.ts` (`API_ENDPOINTS`, `apiUrl`) untuk membedakan endpoint yang sudah mengarah ke FastAPI (`/api/v1/*`) dan endpoint prototipe lokal (`/api/dashboard/*`, `/api/public/*`).

## 2. Pola Integrasi & Keamanan
1. **Same-Origin BFF Proxy:** Untuk endpoint backend `/api/v1/*`, ikuti pola `src/features/auth/server/bffAuthProxy.ts` (`proxyToBackendAuth`): teruskan header keamanan (`cookie`, `origin`, `referer`, `x-csrf-token`, `x-forwarded-for`), salin seluruh header `Set-Cookie` melalui `getSetCookie()`, dan paksa `Cache-Control: no-store`.
2. **Client HTTP & Refresh:** Gunakan `requestJson` di `src/features/auth/services/httpClient.ts` agar header `X-CSRF-Token` dan mekanisme *single-flight refresh* `/api/v1/auth/refresh` tetap konsisten.
3. **RBAC Fail-Closed:** Perbarui `BACKEND_PERMISSIONS` di `src/features/auth/permissions.ts` sesuai katalog `PermissionCode` backend lalu gunakan `hasPermission` / `hasAnyPermission`.
4. **Tampilan Klasifikasi ML:** Pertahankan pemisahan hasil saran ML dan keputusan validasi koordinator; abaikan `confidencePercent` (`@deprecated`).

## 3. Verifikasi Akhir (PowerShell 5.1)
Jalankan pemeriksaan tanpa mengubah `.env.local` atau memutus kompatibilitas test eksisting:
```powershell
npm run lint
npx tsc --noEmit
node --test test/auth-integration.test.mjs
```
Jika mengubah alur auth, cookie, atau BFF proxy, pastikan seluruh skenario di `test/auth-integration.test.mjs` tetap lulus dan tambahkan kasus uji baru dengan pola `loadTsModule`.
```

---

### D. Dataset Generator — File Baru `dataset-generator/GEMINI.md`

```markdown
---
description: Aturan lokal Windows, keutuhan skema 12 kolom, dan disiplin validasi dataset sintetis aspirasi mahasiswa UMS pada workspace dataset-generator.
---

# Project Rules — Dataset Generator Aspirasi UMS

## 1. Pemetaan Path Lingkungan Windows Lokal
- Skill di `.agents/skills/aspirasi-dataset/SKILL.md` dan `.agents/skills/aspirasi-evaluator/SKILL.md` mencantumkan path container Linux (`/mnt/user-data/outputs/...`, `/mnt/user-data/uploads`). Di workspace lokal ini, gunakan path relatif ke `D:\Skripsi\website\dataset-generator`:
  - Input/output CSV batch dan gabungan berada di `outputs\` (`batch_01_*.csv` s.d. `batch_09_*.csv`, `dataset_aspirasi_ums_full.csv`).
  - Artefak kerja, cadangan, dan skrip validasi batch berada di `work\` (`work\validate_all_batches.py`, `work\verify_and_merge_all.py`, `work\backup\`).

## 2. Sumber Kebenaran Skema & Label Kanonis
- Patuhi 12 kolom CSV dan tepat **9 kategori (`CAT01`–`CAT09`) + 13 unit (`DASP`, `DKPTI`, `DAA`, `DIRKEU`, `DSTI`, `RISET`, `DRKUI`, `PASCA`, `LPPIP`, `LPMLB`, `LP3A`, `LPPIK`, `PPKPT`)** pada `scripts/config.json`.
- Jika mapping kategori atau unit diubah, samakan `.agents/skills/aspirasi-dataset/scripts/config.json` dan `.agents/skills/aspirasi-evaluator/scripts/config.json`, serta selaraskan dengan kontrak backend sebelum pemakaian ML.
- Saat merevisi teks pada `outputs\batch_*.csv`, jaga 9 kolom terkunci (`id`, `kategori`, `urgensi`, `unit_tujuan`, `unit_status`, `alasan_unit`, `source_type`, `generation_id`, `is_verified`) tetap konsisten terhadap `work\backup\` sebagaimana dicek `work\verify_and_merge_all.py`.

## 3. Disiplin Validasi & Kejujuran Ilmiah Data
- Setelah menyunting batch mana pun, jalankan `python work/validate_all_batches.py` (dan/atau `.agents/skills/aspirasi-dataset/scripts/validate.py` dengan `--also`) serta verifikasi evaluator bila mengaudit kualitas teks.
- **Larangan Klaim Riset Palsu:** Seluruh baris hasil generator ini berstatus `source_type=synthetic_llm_assisted` dan `is_verified=False`. Jangan pernah mengklaim atau menyalin dataset ini sebagai data lapangan mahasiswa asli / *ground truth* terverifikasi untuk model produksi tanpa peninjauan manusia dan keputusan resmi proyek.
```

---

## 4. Konfirmasi & Pertanyaan Sebelum Eksekusi

Belum ada berkas aturan maupun skill yang dimodifikasi pada tahap proposal ini. Mohon konfirmasi:
1. Apakah cakupan **"semua projek yang ada di sini"** memang tepat **3 projek** di `D:\Skripsi\website\` (`backend-sistem-pengaduan-aspirasi-mahasiswa`, `sistem-pengaduan-aspirasi-mahasiswa`, dan `dataset-generator`)?
2. Apakah Anda menyetujui keempat usulan di atas untuk langsung saya terapkan ke file target masing-masing?
