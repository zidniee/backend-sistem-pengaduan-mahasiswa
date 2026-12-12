# Implementation Plan (Revisi v5 — Final Siap Eksekusi Tahap 2) — Phase 2.2.0
## Finalisasi Business Rules, Data Model Target & API Contract (Dokumentasi Saja)

---

## Goal Description

Melaksanakan **Tahap 2 — Finalisasi Business Rules dan Dokumentasi** dari Revisi Plan Phase 2.2.0 berdasarkan bukti audit Tahap 1 ([phase-2-2-0-stage1-audit-report.md](file:///C:/Users/MSI/.gemini/antigravity-cli/brain/694f6f10-8fdd-437a-9ef0-a89155df4107/phase-2-2-0-stage1-audit-report.md)) serta seluruh keputusan pengguna hingga **Revisi v5** (`L47`, `L88`–`L97`).

**Batasan Ketat Tahap 2 (Saat Dieksekusi Setelah Disetujui):**
- Hanya menghasilkan & memperbarui 4 berkas dokumentasi resmi di `docs/`:
  1. `docs/business-rules.md` *(baru)*
  2. `docs/PRD.md` *(revisi v1.2)*
  3. `docs/architecture.md` *(revisi v1.2)*
  4. `docs/api-contract.md` *(revisi v1.2)*
- **0 perubahan source code (`app/`), 0 perubahan test (`test/`), 0 migrasi Alembic (`alembic/`), 0 perubahan database, dan 0 perubahan frontend.**
- Klasifikasi keputusan dijaga ketat (`DECIDED`, `PROPOSED`, `OPEN`) dan status implementasi dipisahkan tegas (`[Implemented]` vs `[Target — Tahap 3/4]` vs `[Planned]`).

---

## Ringkasan Perubahan dari Revisi v4 ke Revisi v5

1. **Email & WhatsApp pada Mode Anonim (`L47`):** Saat pengguna mengaktifkan mode **Anonim**, UI hanya menampilkan kolom **Email** dan **Nomor WhatsApp**, dan **keduanya bersifat OPSIONAL** (boleh diisi, boleh dikosongkan/`NULL`). Jika diisi sukarela, format email tetap divalidasi `nim@student.ums.ac.id` dan kontak hanya dapat diakses untuk konfirmasi tindak lanjut sesuai kewenangan (`koordinator` & `anggota` PIC terkait).
2. **Tiga Model Pengiriman Aspirasi (`L96`):** Ditetapkan secara eksplisit tepat **3 model pengiriman**:
   - **Model 1 — Anonim (`is_anonymous = true`):** Dapat tanpa login (`pelapor_id = NULL`, mendapat tiket + kode akses) maupun saat login (`pelapor_id` terisi untuk riwayat akun permanen, namun identitas pribadi tetap disembunyikan dari petugas/API/ekspor/dashboard).
   - **Model 2 — Non-Anonim Tanpa Login (`is_anonymous = false`, `pelapor_id = NULL`):** Wajib isi Nama, NIM, Email `nim@student.ums.ac.id` (sesuai NIM), WhatsApp; Fakultas & Prodi opsional; mendapat tiket + kode akses rahasia.
   - **Model 3 — Non-Anonim Dengan Login (`is_anonymous = false`, `pelapor_id = user.id`):** Identitas di-autofill otomatis dari data pendaftaran/profil akun mahasiswa; tersimpan permanen di riwayat akunnya.
3. **Masa Berlaku Kode Akses & Retensi IP Hash (`L94`, `L95`):**
   - **Kode akses rahasia (tanpa login):** Berlaku penuh sepanjang proses hingga aspirasi selesai **ditambah 30 hari setelah selesai** (`selesai_pada + 30 hari`), lalu kedaluwarsa (nomor tiket tetap tersimpan sebagai arsip). Pengguna login tersimpan permanen di akunnya.
   - **Retensi `ip_pengirim_hash` (`HMAC-SHA256`):** Ditetapkan **30 hari** sejak pengiriman, lalu di-null-kan berkala oleh *cleanup job*.
4. **Provider CAPTCHA (`L93`):** Ditetapkan menggunakan **Cloudflare Turnstile** (*free tier*, di balik abstraksi `CaptchaVerifier` agar mudah diganti bila perlu).
5. **Pengisian Master Data (`L88`–`L92`):**
   - Tabel master **`fakultas`**, **`program_studi`**, dan **`lokasi_kejadian`** **dibiarkan kosong** pada lingkungan operasional untuk diisi & dikelola sendiri oleh **`super_admin`**; khusus **pengujian otomatis (`test/`)** menggunakan data fixture realistis sesuai lingkungan UMS.
   - Daftar isi **`kategori`** (`OPEN-02`) dan **`unit_tujuan`** tetap **`OPEN`** (belum dibekukan sampai pemilik proyek menentukannya & membangun model ML).
6. **Keputusan Praktik Terbaik (`L97` — `OPEN-01`, `OPEN-04`, `OPEN-05`):**
   - **`user.manage` & pengelolaan master data:** Diarahkan eksklusif ke **`super_admin`** (*separation of duties* bersih dengan `koordinator` Komisi I).
   - **Survei kepuasan (`OPEN-04`):** Diverifikasi lewat sesi akun (`pelapor_id == user.id`) untuk pengguna login, atau kombinasi **Nomor Tiket + Kode Akses Rahasia** (dalam jendela 30 hari pasca-`Selesai`) untuk pelapor tanpa login.
   - **Portal non-aspirasi (`OPEN-05`):** Tetap di luar cakupan inti Phase 2 (backlog opsional pasca modul advokasi & ML).

---

## Matriks Aturan Identitas Pelapor (`DECIDED`)

| Field | Model 2: Non-Anonim Tanpa Login | Model 3: Non-Anonim Dengan Login | Model 1: Anonim (`is_anonymous = true`) | Validasi & Keterangan |
| :--- | :---: | :---: | :---: | :--- |
| **Nama lengkap** | **Wajib** | Auto-fill dari akun | Opsional / tidak tampil di UI (`NULL` diizinkan) | Validasi backend mengacu `is_anonymous` & status sesi. |
| **NIM** | **Wajib** | Auto-fill dari akun | Opsional / tidak tampil di UI (`NULL` diizinkan) | Pada non-anonim **wajib sesuai** dengan bagian `nim` pada email `nim@student.ums.ac.id`. |
| **Email mahasiswa UMS** | **Wajib** | Auto-fill dari akun | **Opsional** (tampil di UI, boleh kosong/`NULL`) | Jika diisi wajib format `nim@student.ums.ac.id`. Pada anonim hanya untuk konfirmasi tindak lanjut oleh `koordinator` & `anggota` PIC; dilarang bocor ke publik/daftar/ekspor/log. |
| **WhatsApp aktif** | **Wajib** | Auto-fill dari akun | **Opsional** (tampil di UI, boleh kosong/`NULL`) | Pada anonim opsional; jika diisi hanya untuk konfirmasi tindak lanjut sesuai kewenangan. |
| **Fakultas** | **Opsional** (`NULL` diizinkan) | Auto-fill / opsional | Opsional / tidak tampil di UI (`NULL` diizinkan) | Master data `fakultas` (dikelola `super_admin`). |
| **Program studi** | **Opsional** (`NULL` diizinkan) | Auto-fill / opsional | Opsional / tidak tampil di UI (`NULL` diizinkan) | Master data `program_studi` (dikelola `super_admin`); bila keduanya diisi wajib konsisten dengan `fakultas`. |

---

## Matriks Keputusan Terkini: `DECIDED` / `PROPOSED` / `OPEN`

### A. Status `DECIDED` (Disepakati Pengguna)

| No | Domain | Keputusan `DECIDED` |
| :---: | :--- | :--- |
| **D-01** | **Informasi Utama Aspirasi** | Mahasiswa mengisi Judul (Wajib), Isi (Wajib), Tempat Kejadian (Opsional — 3 pilihan: lokasi terdaftar / lokasi lainnya / tidak ada lokasi terkait), Tanggal Kejadian (Opsional — bila kosong mengacu waktu masuk aduan), mode identitas, kontak sesuai matriks, dan opsional lampiran. Mahasiswa **tidak** memilih kategori secara manual. |
| **D-02** | **3 Model Pengiriman & Validasi Backend** | Mendukung tepat 3 model: **Anonim** (UI hanya tampilkan Email & WhatsApp opsional), **Non-Anonim Tanpa Login** (wajib Nama, NIM, Email `nim@student.ums.ac.id` sesuai NIM, WA; Fakultas & Prodi opsional), dan **Non-Anonim Dengan Login** (auto-fill identitas dari data pendaftaran akun). Validasi backend adalah sumber kebenaran. |
| **D-03** | **Pemisahan `user_id` & `is_anonymous`** | Relasi akun (`pelapor_id`) dan anonimitas (`is_anonymous`) adalah dua konsep terpisah. Pada mode anonim, identitas pribadi tidak ditampilkan kepada petugas penanganan dan dilarang bocor melalui API daftar, detail, ekspor, maupun dashboard. |
| **D-04** | **Akses Kontak Sukarela Mode Anonim** | Email dan/atau WhatsApp yang diisi sukarela pada mode anonim hanya digunakan untuk konfirmasi tindak lanjut dan aksesnya dibatasi pada **Ketua Komisi (`koordinator`) dan Anggota Komisi (`anggota` PIC kasus terkait)**. |
| **D-05** | **Pelacakan Tanpa Login (2 Faktor & Masa Berlaku)** | Pengiriman tanpa login wajib dilacak dengan **Nomor Tiket + Kode Akses Rahasia** (hash di DB, bukan plaintext; tidak di endpoint list/log/publikasi; rate limited; **aktif hingga 30 hari setelah aspirasi selesai**). Pengguna login memiliki riwayat permanen pada akunnya. |
| **D-06** | **Keunikan & Arsip Nomor Tiket** | Nomor tiket bersifat **unik** dan dipertahankan permanen sebagai referensi arsip (tidak dihapus sampai maupun setelah selesai). |
| **D-07** | **Visibilitas Publik (`is_publik`)** | Pengendali utama publikasi adalah **`is_publik`** dengan default **`false`**. Hanya aspirasi dengan `is_publik = true` yang tampil di halaman publik sebagai *workflow tracking* tindakan Komisi I. Identitas, email, WhatsApp, kode akses, dan informasi rahasia dilarang ikut dipublikasikan. |
| **D-08** | **Master Data Dinamis & Peran `super_admin`** | Mekanisme master data **Fakultas**, **Program Studi** (konsisten dengan Fakultas), **Lokasi Kejadian**, dan **Kategori** dikelola eksklusif oleh **`super_admin`** (bukan koordinator/anggota/mahasiswa). Data awal operasional tabel master dibiarkan kosong untuk diisi `super_admin`; pengujian memakai data fixture sesuai UMS. Master `kampus` dihapus. |
| **D-09** | **Konsep Proses Klasifikasi ML** | Linear SVM + TF-IDF menghasilkan 3 output (Kategori, Prioritas, Unit Tujuan) tanpa confidence score; prediksi awal terpisah dari validasi petugas; kegagalan ML tidak menghilangkan aspirasi + tersedia pemrosesan ulang tanpa fallback karangan; integrasi pipeline ML diprioritaskan lebih dulu sebelum training kategori final. |
| **D-10** | **CAPTCHA, Retensi IP Hash & Standar Logging** | **CAPTCHA gratis** (**Cloudflare Turnstile** di balik abstraksi `CaptchaVerifier`), **`ip_pengirim_hash` (`HMAC-SHA256`) retensi 30 hari** tanpa menyimpan IP mentah di DB, serta **standar logging** yang meredaksi seluruh data sensitif. |
| **D-11** | **Model 2-Enum Status DB & Praktik Terbaik Eksisting** | Mempertahankan 2-enum DB aktual (`StatusVerifikasi` + `StatusAspirasi`) dipetakan ke status publik; grant `user.manage` diarahkan ke `super_admin`; survei pasca-`Selesai` diverifikasi lewat sesi akun login atau Tiket + Kode Akses (dalam 30 hari pasca-`Selesai`); portal non-aspirasi (`OPEN-05`) di luar cakupan inti Phase 2. |

### B. Status `PROPOSED` (Rekomendasi Teknis — Belum Dinaikkan Menjadi `DECIDED`)

| No | Domain | Rekomendasi Teknis `PROPOSED` |
| :---: | :--- | :--- |
| **P-01** | **Format & Mekanisme Pembentukan Nomor Tiket** | Usulan format `ASP-UMS-YYYY-NNNN` dan pembangkitan sekuensial anti-*race condition* (tetap `PROPOSED` sampai format persis ditetapkan). |
| **P-02** | **Evaluasi `is_rahasia` & `alasan_pembatasan_publik`** | Kolom `is_rahasia` sudah terpasang di migrasi awal ORM, tetapi berstatus **`PROPOSED`** karena berpotensi tumpang tindih dengan `is_publik` (perbedaan bisnis yang dievaluasi di Tahap 3: `is_publik` = izin tampil halaman publik, `is_rahasia` = sensitivitas internal untuk sensor laporan ekspor standar). `alasan_pembatasan_publik` opsional diusulkan untuk mencatat alasan `is_publik = false`. |
| **P-03** | **Master Data `unit_tujuan` & Struktur Skema Tahap 3** | Usulan tabel master `unit_tujuan` (dikelola `super_admin`), struktur tabel `fakultas`, `program_studi`, `lokasi_kejadian`, kolom baru pada `aspirasi` (`kategori_id NULLABLE`, `kode_akses_hash`, `kode_akses_expires_at`, `lokasi_id`, `lokasi_lainnya`, `tanggal_kejadian`, `fakultas_id`, `program_studi_id`, `is_publik`, `alasan_pembatasan_publik`, `ip_pengirim_hash`), profil identitas mahasiswa untuk auto-fill, serta penambahan role `super_admin` di RBAC. |
| **P-04** | **Endpoint Pelacakan 2 Faktor (`POST .../track`)** | Usulan `POST /api/v1/public/aspirations/track` dengan body JSON `{ kode_pelacakan, kode_akses }` agar kode akses rahasia tidak tercatat di URL, browser history, atau access log proxy. |
| **P-05** | **Hardening Redis Production & Pipeline ML** | Mewajibkan `REDIS_URL` pada `APP_ENV=production` agar fail-fast (tidak turun ke InMemory), penyelarasan path `ml/*.joblib`, serta strategi eksekusi & retry klasifikasi ML. |

### C. Status `OPEN` (Menunggu Penentuan Data Final di Tahap Selanjutnya — Tidak Menghalangi Tahap 2)

| No | Domain | Status `OPEN` |
| :---: | :--- | :--- |
| **O-01** | **Daftar Final Kategori & Dataset Training ML (`OPEN-02`)** | Belum ditentukan pemilik proyek & model ML belum dilatih; pengisian dilakukan nanti setelah ditentukan. |
| **O-02** | **Daftar Final Unit Tujuan UMS** | Belum dibuat pemilik proyek; pengisian dilakukan nanti bersamaan dengan pembangunan ML & master data oleh `super_admin`. |
| **O-03** | **Kebijakan Pemulihan / Kirim Ulang Kode Akses** | Opsional di fase lanjut: apakah pelapor tanpa login yang menyertakan email dapat meminta kirim ulang kode akses baru sebelum 30 hari pasca-`Selesai`. |
| *(Catatan)* | *Isi operasional `fakultas`, `program_studi`, `lokasi_kejadian`* | *Tidak perlu diputuskan di kode/docs karena kosong di awal dan akan diisi langsung oleh `super_admin` melalui fitur master data (`D-08`).* |

---

## Proposed Changes (Hanya Dieksekusi Setelah Persetujuan — Tahap 2)

1. **[NEW] [business-rules.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/business-rules.md):** Dokumen aturan bisnis lengkap memuat seluruh `D-01`–`D-11`, `P-01`–`P-05`, `O-01`–`O-03`, tabel spesifikasi field formulir untuk 3 model pengiriman, analisis `is_publik` vs `is_rahasia`, matriks akses kontak anonim, state machine workflow, dan 3 diagram Mermaid (alur pengajuan, pelacakan 2 faktor, state machine).
2. **[MODIFY] [PRD.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/PRD.md) (v1.2):** Sinkronisasi seluruh aturan `DECIDED`/`PROPOSED`/`OPEN`, penambahan aktor `super_admin` (`[Target]`), `GET /api/v1/meta/categories` → `Backend: [Implemented]`, dan pembaruan §5, §6, §8.1.
3. **[MODIFY] [architecture.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/architecture.md) (v1.2):** Sinkronisasi kondisi aktual pasca Phase 2.0.1 & Phase 2.1 (`11` path / `13` operasi aktif, `66/66` test, `20` tabel aktual) serta bagian terpisah `[Target — Tahap 3/4]` untuk master data dinamis, perubahan skema `aspirasi`, profil mahasiswa, `super_admin`, pipeline ML + retry, Cloudflare Turnstile, Redis prod fail-fast, dan standar redaksi log.
4. **[MODIFY] [api-contract.md](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/docs/api-contract.md) (v1.2):** Pemisahan tegas Bagian A (`[Implemented]` — `13) GET /api/v1/meta/categories`, `11` path / `13` operasi aktif, `OPEN-03` RESOLVED), Bagian B (`[Frontend Prototype]` & peta dampak migrasi UI), dan Bagian C (`[Planned — Kontrak Finalisasi Phase 2.2.0]`).

---

## Verification Plan (Untuk Eksekusi Tahap 2 Setelah Disetujui)

1. Validasi tautan relatif Markdown dan sintaks seluruh blok Mermaid pada 4 dokumen `docs/` (`0` broken links, `0` syntax errors, `0` HTML tags).
2. Audit konsistensi lintas-dokumen terhadap matriks `DECIDED` / `PROPOSED` / `OPEN`, status `[Implemented]` / `[Target]` / `[Planned]`, dan `0` kebocoran `.env`.
3. Verifikasi non-mutasi via `git status --short` (hanya 4 berkas di `docs/`; `0` perubahan pada `app/`, `alembic/`, `test/`, `.env`, database, dan frontend), diikuti Laporan Tahap 2 (Bagian A–G) dan berhenti menunggu persetujuan sebelum Tahap 3.
