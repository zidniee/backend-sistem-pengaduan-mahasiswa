# Laporan Tahap 2 — Phase 2.2.0: Finalisasi Business Rules & Sinkronisasi Dokumentasi
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

**Tanggal:** 2026-12-01  
**Acuan Rencana Disetujui:** [phase-2-2-0-business-rules-plan.md](file:///C:/Users/MSI/.gemini/antigravity-cli/brain/694f6f10-8fdd-437a-9ef0-a89155df4107/phase-2-2-0-business-rules-plan.md) *(Revisi v5 — Final)*  
**Acuan Audit Tahap 1:** [phase-2-2-0-stage1-audit-report.md](file:///C:/Users/MSI/.gemini/antigravity-cli/brain/694f6f10-8fdd-437a-9ef0-a89155df4107/phase-2-2-0-stage1-audit-report.md)  
**Cakupan Tahap 2:** Dokumentasi saja (`docs/`), `0` perubahan source code, `0` migrasi Alembic, `0` mutasi database, `0` perubahan frontend.

---

### A. Ringkasan

Tahap 2 dari Revisi Implementation Plan **Phase 2.2.0** telah diselesaikan untuk mengunci aturan bisnis dan menyelaraskan seluruh dokumentasi resmi backend sebelum memasuki Tahap 3 (Persiapan Perubahan Data Model):

1. **Penerbitan dokumen aturan bisnis resmi baru** pada [business-rules.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/business-rules.md) yang memisahkan secara ketat keputusan **`DECIDED`** (`D-01` s.d. `D-11`), rekomendasi teknis **`PROPOSED`** (`P-01` s.d. `P-05`), dan item terbuka **`OPEN`** (`O-01` s.d. `O-03`), termasuk:
   - Tepat **3 model pengiriman aspirasi**: **Anonim** (UI hanya menampilkan Email & WhatsApp dan **keduanya opsional**; dapat tanpa login maupun dengan login), **Non-Anonim Tanpa Login** (wajib Nama, NIM, Email `nim@student.ums.ac.id` sesuai NIM, WhatsApp; Fakultas & Prodi opsional), dan **Non-Anonim Dengan Login** (auto-fill dari akun terdaftar & riwayat permanen).
   - Mahasiswa **tidak memilih kategori secara manual**; klasifikasi awal dilakukan oleh pipeline ML Linear SVM + TF-IDF dengan *graceful degradation* dan pemrosesan ulang (*retry*).
   - Pengendali utama publikasi adalah **`is_publik`** (`DECIDED`, default `false`) untuk menampilkan *workflow tracking* Komisi I tanpa PII/kontak/kode akses, sementara `is_rahasia` dipertahankan berstatus **`PROPOSED`** untuk evaluasi di Tahap 3.
   - Keunikan & arsip permanen nomor tiket berstatus **`DECIDED`**, sedangkan format persis `ASP-UMS-YYYY-NNNN` tetap **`PROPOSED`**. Pelacakan tanpa login wajib 2 faktor (**Nomor Tiket + Kode Akses Rahasia** ter-hash) dengan masa berlaku **`selesai_pada + 30 hari`**.
   - Master data dinamis (**Fakultas**, **Program Studi**, **Lokasi Kejadian**, **Kategori**, plus usulan **Unit Tujuan**) dikelola eksklusif oleh **`super_admin`** (master `kampus` dihapus; data awal operasional dibiarkan kosong, fixture UMS hanya untuk pengujian otomatis).
   - Keamanan anti-spam & privasi: **Cloudflare Turnstile** (*free tier* di balik abstraksi `CaptchaVerifier`), **`ip_pengirim_hash` (`HMAC-SHA256`) retensi 30 hari** tanpa menyimpan IP mentah, dan standar redaksi log OWASP.
2. **Sinkronisasi penuh ketiga dokumen resmi eksisting** ke **v1.2** ([PRD.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/PRD.md), [architecture.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/architecture.md), dan [api-contract.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/api-contract.md)) agar 100% konsisten dengan kondisi implementasi aktual pasca Phase 2.0.1 & Phase 2.1 (`11` path unik / `13` operasi OpenAPI aktif, `20` tabel aktual, `66/66` test `PASSED`) serta target Phase 2.2.0.
3. **Validasi otomatis read-only** atas tautan lokal, sintaks seluruh diagram Mermaid, kecocokan live OpenAPI `3.1.0`, ketiadaan kebocoran `.env`, dan non-mutasi `git status` selesai dengan hasil **`0` error dan `0` warning**.

---

### B. File yang Diperiksa

Seluruh berkas berikut diperiksa dalam mode baca-saja (*read-only*) selama Tahap 1–Tahap 2 untuk menjaga akurasi faktual 100%:

- **Dokumentasi & Perencanaan:**
  - [phase-2-2-0-business-rules-plan.md](file:///C:/Users/MSI/.gemini/antigravity-cli/brain/694f6f10-8fdd-437a-9ef0-a89155df4107/phase-2-2-0-business-rules-plan.md)
  - [phase-2-2-0-stage1-audit-report.md](file:///C:/Users/MSI/.gemini/antigravity-cli/brain/694f6f10-8fdd-437a-9ef0-a89155df4107/phase-2-2-0-stage1-audit-report.md)
  - [walkthrough.md](file:///C:/Users/MSI/.gemini/antigravity-cli/brain/694f6f10-8fdd-437a-9ef0-a89155df4107/walkthrough.md)
  - [PRD.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/PRD.md), [architecture.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/architecture.md), [api-contract.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/api-contract.md)
- **Kode Sumber Backend (Inspeksi Read-Only & Live OpenAPI Cross-Check):**
  - [main.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/main.py) *(verifikasi live `app.openapi()`: `11` path / `13` operasi aktif)*
  - [config.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/config.py)
  - [aspirations/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py), [router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/router.py), [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/schemas.py)
  - `.env` *(dibaca di memori skrip validasi hanya untuk memastikan `0` kebocoran rahasia; tanpa mencetak nilai sensitif)*
- **Status Repositori:**
  - `git status --short` pada backend (`D:\Skripsi\website\backend-sistem-pengaduan-aspirasi-mahasiswa`) dan frontend (`D:\Skripsi\website\sistem-pengaduan-aspirasi-mahasiswa`).

---

### C. File yang Diubah

Tepat **4 berkas dokumentasi** pada direktori `docs/` (1 baru, 3 diperbarui):

| Status | File | Ringkasan Perubahan |
| :---: | :--- | :--- |
| **NEW** | [docs/business-rules.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/business-rules.md) | Dokumen aturan bisnis resmi Phase 2.2.0 (`370` baris): klasifikasi `D-01`–`D-11` (`DECIDED`), `P-01`–`P-05` (`PROPOSED`), `O-01`–`O-03` (`OPEN`), 3 model pengiriman & matriks validasi field, matriks akses kontak anonim, `is_publik` vs `is_rahasia`, tata kelola master data `super_admin`, pelacakan 2 faktor (`Selesai + 30 hari`), CAPTCHA Turnstile + IP hash 30 hari + redaksi log, ML Linear SVM + *graceful degradation*, state machine 2-enum DB, dan 3 diagram Mermaid. |
| **MODIFIED** | [docs/PRD.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/PRD.md) | Diperbarui ke **v1.2** (`331` baris): tautan ke `business-rules.md`, aktor `super_admin` (`[Target — Tahap 3]`), status `GET /api/v1/meta/categories` → `Backend: [Implemented]`, penyelarasan `FR-ASP-01`–`05`, `FR-ML-01`–`03`, `FR-ADV-02` (hapus `kampus`, pakai `lokasi kejadian` & `program studi`), diagram alur §6.1, format tiket `PROPOSED` §6.4, privasi/anonimitas & `is_publik` §6.6, pembaruan `OPEN-01`–`06` §8.1, dan metrik uji `66/66 PASSED` §8.2. |
| **MODIFIED** | [docs/architecture.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/architecture.md) | Diperbarui ke **v1.2** (`785` baris): sinkronisasi kondisi aktual pasca Phase 2.0.1 & Phase 2.1 (`11` path / `13` operasi aktif, `8` tabel aktif + `12` belum dipakai, `66/66` test, resolusi `H-01`/`H-02`/`M-02`), penambahan §10.6 `[Target — Tahap 3, Belum Dimigrasi]`, pembaruan konfigurasi target (`IP_HASH_SECRET`, `CAPTCHA_*`, Redis prod fail-fast `PROPOSED`), topologi §3 & arsitektur target §13. |
| **MODIFIED** | [docs/api-contract.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/api-contract.md) | Diperbarui ke **v1.2** (`802` baris): sinkronisasi Bagian A (`[Implemented]`, `11` path / `13` operasi aktif termasuk `13) GET /api/v1/meta/categories`, `OPEN-03` RESOLVED), pemetaan kesenjangan frontend pada Bagian B (`[Frontend Prototype]`), dan finalisasi kontrak target Phase 2.2.0 pada Bagian C (`[Planned]`, termasuk master data publik & `super_admin`, `POST /api/v1/public/aspirations`, `POST /api/v1/public/aspirations/track` `PROPOSED`, `GET /api/v1/my/aspirations`, `GET /api/v1/public/aspirations` `is_publik=true`, serta survei terverifikasi). |

*(Catatan: `0` perubahan dilakukan pada `app/`, `test/`, `alembic/`, `.env`, database MySQL, maupun repository frontend.)*

---

### D. Hasil Pengujian

Seluruh verifikasi bersifat **read-only** dan dijalankan setelah penyuntingan selesai:

| No | Jenis Pemeriksaan | Hasil | Detail Bukti |
| :---: | :--- | :---: | :--- |
| 1 | **Validasi Tautan Relatif & Anchor Markdown** | **PASS (`0` error)** | `49` tautan lokal & anchor diperiksa lintas 4 berkas `docs/`; `0` broken links, `0` tautan `file:///` di dalam dokumen repo. |
| 2 | **Validasi Sintaks Blok Mermaid** | **PASS (`0` error)** | `14` blok Mermaid (`3` di `business-rules.md`, `2` di `PRD.md`, `9` di `architecture.md`) diverifikasi: seluruh tipe diagram didukung, `0` tag HTML, kutip ganda & blok `subgraph`/`alt`/`erDiagram` seimbang 100%. |
| 3 | **Cross-Check Live OpenAPI `3.1.0` & Konsistensi Lintas-Dokumen** | **PASS (`0` error)** | `app.openapi()` mengembalikan tepat `11` path unik / `13` operasi aktif dan cocok 100% dengan tabel & rincian `1)`–`13)` pada `docs/api-contract.md` Bagian A; `0` penanda `[Implemented]` di Bagian C; `0` frase stale (`10 path unik`, `12 operasi aktif`, `56 test`, `SQLAlchemy 2.0`, label gabungan). |
| 4 | **Audit Kebocoran Rahasia `.env`** | **PASS (`0` error)** | Seluruh kredensial/URL sensitif pada `.env` dipindai terhadap keempat berkas `docs/`; **`0` kebocoran**. |
| 5 | **Verifikasi Non-Mutasi (`git status --short`)** | **PASS (`0` error)** | Backend hanya menampilkan 4 berkas target (`?? docs/business-rules.md`, ` M docs/PRD.md`, ` M docs/architecture.md`, ` M docs/api-contract.md`); Frontend tetap tepat `163` item lokal tanpa satu pun perubahan. |

*(Pengujian `pytest` tidak perlu dijalankan ulang pada Tahap 2 karena `0` file Python/konfigurasi/DB yang dimodifikasi; baseline terakhir pada `HEAD 1568567` tetap `66/66 PASSED`.)*

---

### E. Dampak

1. **Database & Migrasi Alembic:** **Tidak ada perubahan pada Tahap 2.** Seluruh perubahan skema (`super_admin`, tabel master `fakultas`/`program_studi`/`lokasi_kejadian`/`unit_tujuan`, perubahan kolom `aspirasi` seperti `kategori_id NULLABLE`, `kode_akses_hash`, `kode_akses_expires_at`, `is_publik`, `alasan_pembatasan_publik`, `lokasi_id`, `lokasi_lainnya`, `tanggal_kejadian`, `fakultas_id`, `program_studi_id`, `ip_pengirim_hash`, serta kolom profil identitas mahasiswa) didokumentasikan secara terpisah sebagai **`[Target — Tahap 3, Belum Dimigrasi]`** dan tidak dimigrasi sebelum persetujuan Tahap 3.
2. **Kontrak API Aktif:** **Tidak ada breaking change.** Seluruh **13 endpoint aktif** (`11` path unik termasuk `GET /api/v1/meta/categories`) tetap berjalan tanpa perubahan kontrak.
3. **Frontend (Dampak Rencana Fase Lanjut):** Saat Tahap 4 (Backend) & integrasi frontend dijalankan kelak, formulir pengajuan publik perlu menyesuaikan: menghapus pilihan kategori mahasiswa & pilihan kampus, menerapkan 3 model identitas (mode anonim hanya tampilkan Email & WhatsApp opsional), menambahkan widget Cloudflare Turnstile, menampilkan Kode Akses Rahasia satu kali untuk non-login, serta mengganti pelacakan publik 1-faktor menjadi 2-faktor (`POST /api/v1/public/aspirations/track`).
4. **Auth, RBAC & Keamanan:** Peran ke-4 `super_admin` dan pemindahan `user.manage` + CRUD master data disiapkan pada dokumen target; tidak ada perubahan perilaku autentikasi atau RBAC aktif pada Tahap 2.

---

### F. Temuan dan Risiko

1. **Item `OPEN` yang Sengaja Belum Ditutup (Menunggu Penentuan Pemilik Proyek — Bukan Cacat Tahap 2):**
   - **`O-01` (`OPEN-02`):** Daftar final `kategori` dan dataset training model ML belum dibekukan sampai pemilik proyek menentukan label final & membangun model Linear SVM.
   - **`O-02`:** Daftar final `unit_tujuan` UMS belum dibuat (direncanakan menjadi master data yang dapat diisi `super_admin` bersamaan dengan pembangunan ML).
   - **`O-03`:** Kebijakan opsional pemulihan/kirim ulang kode akses rahasia (bagi pelapor anonim/non-login yang menyertakan email sebelum `selesai_pada + 30 hari`).
2. **Item `PROPOSED` yang Perlu Dikonfirmasi pada Tahap 3 (Persiapan Perubahan Data Model):**
   - **`P-01`:** Format persis nomor tiket (usulan `ASP-UMS-YYYY-NNNN` vs skema lain) dan mekanisme pembangkitan anti-*race condition*.
   - **`P-02`:** Keputusan akhir kolom `is_rahasia` (apakah tetap dipakai terpisah dari `is_publik` untuk sensor ekspor internal, atau dinonaktifkan dari kontrak API dan digantikan sepenuhnya oleh `is_publik` + `alasan_pembatasan_publik`).
   - **`P-03`:** Rancangan tabel master `fakultas`, `program_studi`, `lokasi_kejadian`, `unit_tujuan`, profil identitas mahasiswa untuk auto-fill Model 3 (`GAP-12`), perubahan kolom `aspirasi`, serta penambahan role `super_admin` & permission `master.*`.
   - **`P-04`:** Penggunaan `POST /api/v1/public/aspirations/track` (body JSON) menggantikan `GET .../track/{kode}` agar kode akses rahasia tidak pernah masuk URL/access log.
   - **`P-05`:** Kewajiban `REDIS_URL` pada `APP_ENV=production` (`GAP-09`), penyelarasan path artefak ML `ml/*.joblib` (`GAP-08`), dan mekanisme eksekusi + retry klasifikasi ML.
3. **Risiko Integrasi yang Perlu Diwaspadai di Tahap 3–4:**
   - Karena format email mahasiswa UMS memuat NIM (`nim@student.ums.ac.id`), saat pelapor anonim mengisi email secara sukarela, implementasi Tahap 4 wajib memisahkan field/endpoint kontak tindak lanjut khusus `koordinator` & `anggota` PIC agar tidak bocor ke pencarian, daftar, dashboard, ekspor standar, maupun log JSON.

---

### G. Status

**`COMPLETED WITH OPEN ISSUES`**

- **Keterangan Status:** Seluruh ruang lingkup dan kriteria penerimaan **Tahap 2 (Finalisasi Business Rules & Dokumentasi)** telah **selesai 100%** dengan validasi `0` error dan `0` warning serta `0` mutasi kode/DB/frontend. Status `COMPLETED WITH OPEN ISSUES` dicantumkan secara transparan karena item **`O-01`, `O-02`, `O-03`** memang sengaja tetap berstatus **`OPEN`** sesuai arahan pengguna (daftar kategori/unit tujuan & ML ditentukan kemudian) dan **`P-01`–`P-05`** tetap berstatus **`PROPOSED`** untuk dibahas pada Tahap 3.
- **Gerbang Persetujuan Berikutnya:** Eksekusi berhenti di sini. Mohon peninjauan dan persetujuan Anda untuk hasil Tahap 2 (serta bila diinginkan, arahan awal untuk item `P-01`–`P-05`) sebelum melangkah ke **Tahap 3 — Persiapan Perubahan Data Model (Proposal Skema & Rencana Migrasi)**.
