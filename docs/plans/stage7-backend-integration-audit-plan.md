# Implementation Plan — Tahap 7: Backend Integration Audit & Readiness

## Goal Description

Melaksanakan **audit read-only menyeluruh** terhadap repositori backend `D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa` menjelang integrasi penuh dengan frontend Next.js (`D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa`).

Audit ini akan memverifikasi implementasi aktual lintas **10 modul domain** (`auth`, `rbac`, `users`, `master`, `aspirations`, `classification`, `workflow`, `dashboard`, `reports`, `advocacy`), lapisan inti (`app/core/`, `app/models/`), `alembic/`, dan `test/` terhadap 4 dokumen acuan resmi (`docs/api-contract.md`, `docs/PRD.md`, `docs/business-rules.md`, `docs/architecture.md`) tanpa mengandalkan laporan terdahulu sebagai bukti tunggal.

---

## Baseline Aktual yang Telah Diverifikasi

Berdasarkan pemeriksaan awal (*read-only*):
- **Repositori Backend:** Memiliki 10 modul pada `app/modules/`, 13 berkas revisi Alembic di `alembic/versions/` (head `1a2b3c4d5e08`), serta `31` berkas `.py` di bawah `test/` (termasuk `test/classification/*`).
- **Working Tree Git Pra-Audit:** Terdapat `14` berkas modified (`M`) dan `13` entri untracked (`??`, termasuk `GEMINI.md`, `.agents/`, `app/modules/reports/`, `app/modules/advocacy/*`, `1a2b3c4d5e08_...`) yang **wajib dipertahankan 100% utuh**.
- **Aturan Kerja (`GEMINI.md` & `dpm-ums-backend-workflow`):** Seluruh eksekusi Python/pytest/Alembic memakai `.\.venv\Scripts\python.exe`, memakai database terisolasi (`TestDatabaseContext`), dan dilarang menyentuh `db_pengaduan_aspirasi`, `.env`, `alembic upgrade/downgrade`, atau repository frontend.

---

## User Review Required

> [!IMPORTANT]
> **Prinsip Non-Mutasi Tahap 7:** Selama audit berjalan hingga Approval Gate, **tidak ada satu pun berkas kode, migration, test, `.env`, atau frontend yang akan diubah**, serta **tidak ada `alembic upgrade`/`downgrade`** maupun commit Git yang dijalankan. Semua pemeriksaan bersifat *read-only* (termasuk pengujian `pytest -v` pada database pengujian terisolasi lalu diverifikasi bersih `LEFTOVER_PYTEST_DBS = []`).

1. **Lokasi Output Laporan Audit:**
   - Laporan audit lengkap Bagian 1–10 akan disimpan sebagai artifact **`stage7-backend-integration-audit-report.md`** di direktori artifact sesi ini (serta ringkasan utamanya disajikan di respons akhir), sehingga direktori `docs/` dan `git status --short` backend tetap tidak tersentuh.
2. **Pemisahan Status Bukti:**
   - Setiap temuan pada Bagian 1–10 akan diberi tingkat keparahan (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `INFORMATIONAL`) dan dilabeli tegas:
     - **[Terbukti dari Kode / Output Uji]** — disertai path file, baris, simbol, atau log aktual.
     - **[Potensi Risiko — Butuh Uji Lanjutan]** — diidentifikasi lewat analisis statis dan membutuhkan verifikasi skenario runtime tambahan.
     - **[Belum Dapat Diverifikasi]** — mis. integrasi eksternal live (Turnstile remote / Redis production) atau perilaku runtime pada database development yang memang dilarang disentuh.

---

## Open Questions

> [!NOTE]
> Tidak ada blocker untuk memulai audit *read-only* setelah rencana ini disetujui. Hanya ada **1 preferensi penyajian** yang dapat Anda konfirmasi (opsional; default memakai artifact saja):
> - **Penyimpanan Laporan Audit:** Apakah laporan lengkap cukup disimpan sebagai artifact (`stage7-backend-integration-audit-report.md`) tanpa mengubah working tree repo, ataukah Anda juga menginginkan file laporan baru di dalam `docs/` backend setelah audit selesai? *(Default rencana ini: simpan sebagai artifact saja agar `git status --short` backend tetap 100% unchanged.)*

---

## Proposed Execution Strategy (Tahap 7 Read-Only)

### Fase 0 — Baseline, Test Suite & Cek Drift Alembic (`F`)
1. Kunci baseline `git status --short` dan konfirmasi keadaan awal `db_pengaduan_aspirasi` / `LEFTOVER_PYTEST_DBS` sebelum & sesudah uji.
2. Jalankan perintah wajib secara langsung:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   .\.venv\Scripts\python.exe -m alembic check
   ```
3. Ekstrak metadata OpenAPI 3.1.0 (`app.openapi()`) secara programatik (tanpa memodifikasi aplikasi) untuk mendata tepat seluruh **52 paths** dan **79+ operasi** (`method`, `path`, `summary`, `operationId`, tag, dependency, `requestBody` schema, `responses` schema, status codes).

### Fase 1 — Audit Inventaris API & Pemetaan Frontend (`A`)
- Verifikasi 100% operasi aktual dari router tiap modul (`auth`, `users`, `master`, `aspirations`, `classification`, `workflow`, `dashboard`, `reports`, `advocacy`, `health`) beserta dependency otorisasi (`CurrentUser`, `OptionalCurrentUser`, `require_permissions(...)`, `require_csrf`, `rate_limit`, CAPTCHA).
- Kelompokkan tepat sesuai daftar 15+ grup pada permintaan Tahap 7 (Authentication & Session, User Management & RBAC, Master Data publik/admin, Aspirations & My Aspirations, Classification & HITL, Workflow Intake, Case Management & Attachments, Public Tracking & Feed, Dashboard Summary, Dashboard Team, Reports & Analytics, Reports Export & Audit History, Advocacy: Audiensi, Advocacy: Rekomendasi Isu, Advocacy: Pemetaan Isu, Advocacy: Agenda Parlemen, Health).
- Inspeksi *read-only* frontend (`D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa\src\config\env.ts`, `src\app\api\`, `src\features\`, `src\app\`) untuk memetakan setiap endpoint backend ke consumer frontend aktual vs handler prototipe/yang belum tersambung.

### Fase 2 — Audit Keselarasan Kontrak API (`B`)
Bandingkan kode + schema Pydantic + OpenAPI aktual dengan `docs/api-contract.md`, `docs/PRD.md`, `docs/business-rules.md`, dan `docs/architecture.md`:
- Kontrak `DECIDED` / `Planned` yang belum diimplementasikan (mis. apakah survei kepuasan pasca-`Selesai`, master data UI integration, dll. sudah ada atau belum).
- Perbedaan bentuk request/response, penamaan field (snake_case vs ekspektasi frontend camelCase), enum, dan error code (`400`/`401`/`403`/`404`/`409`/`410`/`422`/`429`/`503`).
- Konsistensi pagination (`page`, `limit`, `meta`) dan filter (`period`, `date_from`/`date_to`, `search`/`q`, `status`).
- Endpoint tumpang tindih (mis. `/dashboard/issues/mapping` vs `/dashboard/reports/pemetaan-isu/preview`, `/dashboard/team` vs `/users`) dan endpoint yang belum jelas consumer frontend-nya.

### Fase 3 — Audit Keamanan End-to-End (`C`)
Periksa implementasi aktual di `app/core/` (`security.py`, `captcha.py`, `rate_limiter.py`, `logging.py`, `exceptions.py`) dan seluruh modul:
- Cookie JWT lifecycle (`HttpOnly`, `Secure`, `SameSite`), refresh token rotation & reuse detection (`riwayat_refresh_token`, family revocation).
- Validasi `require_csrf` + `Origin`/`Referer` di `app/modules/auth/cookies.py`.
- Dynamic permission check dari DB di `RbacService` (`rbac/service.py`), proteksi seluruh `/dashboard/*`, `/admin/meta/*`, `/users/*`, serta guard `_ensure_no_role_escalation` & isolasi `super_admin`.
- Pemisahan data anonim (`AspirationPrivacyPolicy`, `mode_identitas`, `pelapor_id`), pembatasan akses kontak sukarela anonim, dan status implementasi `is_rahasia` (`PROPOSED`).
- Otorisasi unduhan lampiran privat (`/dashboard/attachments/{id}/download`) & path-traversal safety pada file upload/ekspor laporan (`/dashboard/reports/{export_id}/download`, kepemilikan atau hak baca `report.export`, TTL `REPORT_EXPORT_TTL_HOURS`).
- Rate limiting & tracking publik (`/public/aspirations`, `/public/aspirations/track`), masking `client_ip`, `SensitiveDataFilter` + `Base.__repr__()` redaction, serta batas validasi input & pagination (`le=100`, max rows export).

### Fase 4 — Audit Integrasi Antarmodul (`D`) & Database/ORM (`E`)
- **Integrasi Antarmodul (`D`):** Telusuri alur data nyata lintas repository & service pada:
  `Classification -> Aspirations -> Workflow -> Case Management -> Dashboard -> Agenda Parlemen -> Dashboard Summary & Reports -> Audiensi -> Aspirasi -> Rekomendasi Isu -> Pemetaan Isu -> Reports -> PDF/XLSX/CSV Export`.
  Periksa konsistensi definisi "kasus aktif", "periode waktu", filter unit/kategori, pemisahan hasil ML (`prediksi_ml`) vs keputusan manusia (`aspirasi` & `riwayat_validasi_klasifikasi`), serta konsistensi metrik `Reports` vs `Dashboard` vs `Advocacy`.
- **Database & ORM (`E`):** Periksa seluruh model di `app/modules/*/models.py` + 13 revisi `alembic/versions/` secara *read-only* (relasi, `ondelete` `CASCADE`/`RESTRICT`/`SET NULL`, `UniqueConstraint`, `Index`, `SoftDeleteMixin` + konsistensi filter `deleted_at IS NULL`, penanganan timezone naive/aware UTC MySQL `ensure_utc`, konsistensi Enum Python vs DB, query agregasi vs `ONLY_FULL_GROUP_BY`, potensi N+1 query / `selectinload`, serta locking/race condition seperti generasi `kode_pelacakan` / `nomor_kasus` / `nomor_dokumen` & atomisitas transaksi).

### Fase 5 — Audit Test Coverage (`F`) & Penyusunan Laporan Akhir (`G`)
- Petakan seluruh berkas `test/` per modul dan silangkan dengan:
  - Semua **52 path / 79+ operasi** untuk menemukan endpoint tanpa test atau hanya teruji jalur sukses.
  - Business rule `DECIDED` pada `docs/business-rules.md` untuk menemukan aturan yang belum teruji atau hanya teruji parsial.
  - Skenario keamanan (IDOR, privilege escalation, reuse token, rate limit Redis down, path traversal, PDF/XLSX formula/HTML injection, kebocoran log) dan integrasi end-to-end antarmodul.
  - Potensi *test-order dependency* (global rate limiter state, singleton model registry, shared mutable state).
- Susun laporan lengkap Bagian 1–10 dengan klasifikasi `CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `INFORMATIONAL`, lalu **berhenti pada Approval Gate** tanpa mengubah satu baris kode pun.

---

## Verification Plan

### Automated Checks (Read-Only Non-Mutating)
1. `.\.venv\Scripts\python.exe -m pytest -v` (di `D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa` — berjalan di DB test terisolasi).
2. `.\.venv\Scripts\python.exe -m alembic check` (hanya pengecekan drift read-only).
3. Verifikasi `git status --short` backend & frontend **sebelum dan sesudah audit** identik 100%, serta verifikasi `LEFTOVER_PYTEST_DBS = []` dan `db_pengaduan_aspirasi` tidak berubah.

### Manual Verification
- Memastikan seluruh 52 path dan seluruh operasi HTTP OpenAPI tercatat tanpa terlewat.
- Memastikan setiap temuan keamanan, kontrak, integrasi, DB, dan testing menyertakan path file & nomor baris aktual yang dibaca langsung di sesi ini, serta memisahkan jelas *terbukti dari kode*, *potensi risiko*, dan *belum dapat diverifikasi*.
