# Product Requirements Document (PRD)
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

| Properti Dokumen | Nilai |
| :--- | :--- |
| **Versi Dokumen** | `1.1` |
| **Tanggal** | `2026-12-01` |
| **Status Dokumen** | Resmi — Baseline Phase 1.1 (Berdasarkan Implementasi Aktual `Foundation`–`AUTH-07` + Keputusan Phase 0) |
| **Organisasi Pemilik** | Dewan Perwakilan Mahasiswa (DPM) Universitas Muhammadiyah Surakarta — Komisi I (Advokasi dan Pengawasan) |
| **Dokumen Terkait** | [Arsitektur Teknis](./architecture.md) · [Kontrak API Resmi](./api-contract.md) · [Blueprint Historis Awal](../requirement_api.md) · [Indeks Laporan AUTH](./README.md) |

> [!IMPORTANT]
> **Konvensi Status Implementasi & Pemisahan Lapisan:** Seluruh kebutuhan dalam dokumen ini memisahkan status **Backend** dan **Frontend** secara eksplisit (`Backend: [...]` · `Frontend: [...]`) agar tidak ada pencampuran antara fitur backend yang sudah aktif dan prototipe antarmuka:
> - **`[Implemented]`** — Sudah tersedia secara nyata dan terverifikasi pada source code aktual lapisan terkait.
> - **`[Frontend Prototype]`** — Sudah memiliki antarmuka UI dan/atau route handler *in-memory* atau data statis TypeScript di frontend Next.js, namun belum terhubung ke backend FastAPI & MySQL.
> - **`[Planned]`** — Masih berupa rencana pengembangan pada lapisan terkait; belum memiliki implementasi endpoint/service/business logic di backend FastAPI (keberadaan model ORM atau migrasi tabel saja **tidak** dihitung sebagai `[Implemented]`).
> - **`Needs Verification`** — Perilaku atau uji runtime yang belum dapat diverifikasi langsung dalam sesi audit/dokumentasi ini.

---

## 1. Pendahuluan

### 1.1 Latar Belakang Sistem
Dewan Perwakilan Mahasiswa Universitas Muhammadiyah Surakarta (DPM UMS), khususnya **Komisi I (Advokasi dan Pengawasan)**, membutuhkan sistem terpusat untuk menghimpun aspirasi dan pengaduan mahasiswa, mengawal tindak lanjutnya secara terukur terhadap biro/unit kampus, serta menyajikan transparansi kinerja legislasi dan advokasi kepada mahasiswa.

Pada tahap awal proyek, antarmuka frontend Next.js (`sistem-pengaduan-aspirasi-mahasiswa`) dibangun menggunakan penyimpanan sementara berbasis memori (*in-memory singleton*) dan data statis TypeScript. Dokumen perencanaan awal ([requirement_api.md](../requirement_api.md)) disusun sebagai blueprint untuk memindahkan seluruh logika operasional, autentikasi, otorisasi, persistensi MySQL, dan klasifikasi Machine Learning (**Linear SVM + TF-IDF**) ke backend **FastAPI Modular Monolith**.

Hingga saat ini, fondasi proyek backend, skema database lengkap, dan seluruh lapisan keamanan autentikasi serta otorisasi (`AUTH-01` hingga `AUTH-07`) telah diimplementasikan. Dokumen PRD ini menetapkan acuan produk resmi yang selaras dengan kondisi aktual repository dan keputusan bisnis yang disepakati pada Phase 0.

### 1.2 Tujuan Produk
1. Menyediakan kanal pengajuan aspirasi mahasiswa yang aman, mendukung mode **anonim** dan **rahasia**, serta pelacakan progres tiket secara transparan bagi mahasiswa UMS.
2. Menyediakan pusat kendali operasional (*Dashboard Internal Komisi I*) untuk verifikasi intake, penugasan anggota komisi, pemantauan tenggat SLA (*Service Level Agreement*), pencatatan audiensi kampus, pengelolaan Bank Isu strategis, dan ekspor laporan kelembagaan.
3. Mengintegrasikan klasifikasi teks otomatis berbasis **Linear SVM + TF-IDF** dengan pola **Human-in-the-Loop (HITL)** untuk membantu Ketua Komisi I tanpa menghilangkan kendali keputusan manusia dan tanpa menampilkan skor probabilitas/confidence palsu.
4. Menegakkan keamanan akses berbasis **HttpOnly Cookie**, **CSRF protection**, **RBAC berbasis database**, dan **object-level ownership** guna mencegah kebocoran data sensitif mahasiswa serta penyalahgunaan kewenangan.

### 1.3 Ruang Lingkup
- **Sudah Terealisasi di Backend (`[Implemented]`):** Fondasi aplikasi FastAPI, koneksi MySQL async UTC, skema 20 tabel ORM + 5 migrasi Alembic, seeder awal idempoten, autentikasi cookie `HttpOnly`, sesi stateful & rotasi refresh token dengan deteksi reuse, CSRF double-submit + Origin/Referer, RBAC berbasis database, manajemen akun administratif (`/api/v1/users*`), rate limiter Redis 3 dimensi fail-closed, dan validasi konfigurasi production.
- **Tersedia sebagai Prototipe Frontend (`[Frontend Prototype]`):** Seluruh layar Portal Publik (termasuk `/aspirasi/kirim`, `/aspirasi/lacak`, `/aspirasi/progres`, `/aspirasi/statistik`) dan Dashboard Internal (`/dashboard/*`) beserta route API in-memory Next.js (`/api/public/*`, `/api/dashboard/*`).
- **Direncanakan pada Pengembangan Backend Berikutnya (`[Planned]`):** Seluruh API publik aspirasi, upload & unduhan privat lampiran, modul inferensi ML Linear SVM + TF-IDF, validasi HITL, workflow kasus & penugasan PIC, log audiensi, bank isu, agenda parlemen, agregasi dashboard, ekspor laporan PDF/XLSX/CSV, dan survei kepuasan mahasiswa.
- **Di Luar Cakupan Rilis Inti Awal:** Halaman informasi statis kelembagaan pada portal publik (`/profil`, `/keanggotaan`, `/dokumen`, `/publikasi`, `/kontak`) tetap statis pada tahap integrasi sistem aspirasi utama kecuali diputuskan lain pada keputusan terbuka.

### 1.4 Istilah dan Definisi

| Istilah | Definisi |
| :--- | :--- |
| **Aspirasi** | Masukan, keluhan, atau aduan yang dikirimkan oleh mahasiswa (secara anonim maupun teridentifikasi) sebelum atau sesudah diverifikasi oleh Ketua Komisi I. |
| **Kasus Operasional** | Aspirasi yang telah lolos verifikasi dan **dipromosikan** untuk ditangani secara aktif oleh Komisi I dengan nomor kasus resmi, penanggung jawab (PIC), dan tenggat SLA (mengikuti pemodelan Opsi A pada tabel `aspirasi`). |
| **PIC (Penanggung Jawab)** | Anggota Komisi I yang ditunjuk menangani suatu kasus operasional (`penanggung_jawab_id`). |
| **HITL (Human-in-the-Loop)** | Alur kerja di mana sistem ML memberikan 3 rekomendasi awal (*Kategori*, *Urgensi*, *Unit Tujuan*), lalu Ketua Komisi I menyetujui atau mengoreksinya secara eksplisit sebelum keputusan final. |
| **SLA (Service Level Agreement)** | Batas waktu penanganan kasus berdasarkan target hari penyelesaian per kategori dan/atau tenggat khusus yang ditetapkan Ketua Komisi I. |
| **BFF Proxy** | *Backend-for-Frontend* same-origin proxy pada Next.js (`/api/v1/auth/*`) yang meneruskan permintaan, cookie `HttpOnly`, header CSRF, dan header rate limit ke backend FastAPI. |
| **Opsi A (Single Extended Entity)** | Keputusan rancangan di mana tahap *intake* aspirasi dan tahap *kasus operasional* disimpan dalam satu tabel utama `aspirasi` menggunakan pemisah `status_verifikasi` dan `nomor_kasus` (`NULL` vs terisi), tanpa tabel `kasus_advokasi` terpisah. |

---

## 2. Gambaran Produk

### 2.1 Sistem Manajemen Aspirasi Mahasiswa DPM UMS
Platform terdiri atas dua permukaan terpadu yang berbagi kontrak otorisasi dan sumber data tunggal di masa target:

1. **Portal Publik Kelembagaan:** Melayani mahasiswa UMS dan masyarakat kampus untuk mengirim aspirasi, melacak progres tiket secara publik tanpa membocorkan identitas pelapor, melihat statistik transparansi penanganan aspirasi, mengisi survei kepuasan pasca-penyelesaian, serta mengakses informasi kelembagaan DPM UMS.
2. **Dashboard Internal Komisi I (Advokasi & Pengawasan):** Melayani Ketua Komisi I (*Koordinator*) dan Anggota Komisi I dalam menyaring aspirasi masuk, memvalidasi rekomendasi ML, mempromosikan dan menugaskan kasus, memperbarui progres penanganan, memantau beban kerja tim, mencatat log audiensi kampus, mengelola Bank Isu, dan mengekspor laporan resmi.

### 2.2 Batasan Sistem Saat Ini
- **Penyimpanan Prototipe Frontend Bersifat Volatil:** Seluruh data aspirasi, kasus, tim, audiensi, rekomendasi isu, dan riwayat ekspor yang terlihat pada layar `/dashboard/*` dan `/api/public/*` di Next.js saat ini berasal dari memori sementara (`globalThis.__dpmCoordinatorStore`) atau data statis TypeScript, **bukan** data persisten MySQL.
- **Belum Ada Layar Manajemen Pengguna di Frontend:** Meskipun 6 endpoint `/api/v1/users*` telah tersedia di FastAPI `[Implemented]`, belum ada halaman UI frontend yang mengonsumsi endpoint tersebut dan permission `user.manage` masih bernilai **0 default grant**.
- **Belum Ada Artefak & Layanan ML Aktif:** Model Linear SVM + TF-IDF beserta file `.joblib` belum tersedia di direktori `ml/`. Prediksi ML di tampilan frontend saat ini masih berstatus demonstrasi UI in-memory.

---

## 3. Aktor dan Hak Akses

### 3.1 Profil Aktor Sistem

| Aktor | Role Teknis (`pengguna.peran`) | Deskripsi & Peran Bisnis | Area Akses Utama |
| :--- | :--- | :--- | :--- |
| **Publik (Tamu / Tanpa Login)** | *(Tidak terautentikasi)* | Pengunjung portal atau mahasiswa yang mengirim aspirasi secara anonim maupun melacak kode tiket publik. | Portal publik (`/`, `/aspirasi/kirim`, `/aspirasi/lacak`, `/aspirasi/progres`, `/aspirasi/statistik`), endpoint publik yang direncanakan. |
| **Mahasiswa UMS** | `mahasiswa` | Mahasiswa terautentikasi yang dapat mengirim aspirasi teridentifikasi atas akunnya, melacak tiket, dan mengakses portal publik. Tidak memiliki akses ke dashboard internal. | Portal publik + endpoint auth pribadi (`/api/v1/auth/*`). |
| **Anggota Komisi I** | `anggota` | Pengurus Komisi I yang bertugas menindaklanjuti kasus yang secara eksplisit ditugaskan kepadanya (*object-level ownership*). | Ruang kerja terbatas `/dashboard/kasus`, `/dashboard/kasus/[id]`, `/dashboard/panduan`, `/dashboard/akun`. |
| **Ketua Komisi I (Koordinator)** | `koordinator` | Pimpinan Komisi I yang memegang kewenangan operasional penuh: melihat seluruh aspirasi, memverifikasi intake, memvalidasi/mengoreksi ML, mempromosikan kasus, menugaskan PIC, mengubah prioritas/eskalasi, menutup kasus, mengelola audiensi/bank isu, melihat analitik tim, dan mengekspor laporan. | Seluruh modul `/dashboard/*` (kecuali operasi manajemen akun jika `user.manage` tidak diberikan). |

> [!CAUTION]
> **Status Kewenangan `user.manage` (Keputusan Terbuka):**
> Sesuai keputusan Phase 0 dan implementasi aktual pada `app/modules/rbac/policies.py` serta migrasi `59f289631b3a`, permission `user.manage` didefinisikan di katalog RBAC dengan **0 default grant** (tidak diberikan kepada `koordinator`, `anggota`, maupun `mahasiswa`). Penetapan aktor resmi pemegang hak kelola akun pengguna (apakah diberikan kepada `koordinator`, role baru seperti Sekretariat/Super Admin, atau tetap dikelola lewat skrip/DB) **masih berstatus Keputusan Terbuka**.

### 3.2 Matriks Permission & Role (Skema & Engine RBAC `[Implemented]` — Kebijakan Akses Target Modul Bisnis `[Planned]`)

> [!NOTE]
> Tabel di bawah memetakan `3` role, `12` kode permission, dan `15` mapping default yang sudah tersimpan di tabel `roles`, `permissions`, `role_permissions` (`[Implemented]` bersama `RbacService` di `app/modules/rbac/`). Namun, untuk **11 permission modul bisnis** (`aspiration.*`, `case.view_own`, `classification.validate`, `dashboard.view`, `advocacy.manage`, `report.export`), matriks ini merupakan **kebijakan akses target (`[Planned]` pada penegakan endpoint bisnis)** karena endpoint FastAPI modul terkait belum diimplementasikan. Saat ini hanya **`user.manage`** yang sudah terhubung ke endpoint aktif (`/api/v1/users*`), dengan **0 default grant** (`OPEN-01`).

| Kode Permission | Modul | `koordinator` | `anggota` | `mahasiswa` | Status Penegakan Endpoint Backend | Keterangan Penegakan |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| `aspiration.create` | `aspirations` | Ya | Ya | Ya | `[Planned]` | Kebijakan target pengajuan aspirasi pengguna terautentikasi. |
| `aspiration.view` | `aspirations` | Ya | Tidak | Tidak | `[Planned]` | Kebijakan target akses daftar dan detail seluruh aspirasi intake Komisi I. |
| `aspiration.verify` | `aspirations` | Ya | Tidak | Tidak | `[Planned]` | Kebijakan target aksi `accept`, `request_info`, atau `reject` pada intake. |
| `aspiration.assign` | `workflow` | Ya | Tidak | Tidak | `[Planned]` | Kebijakan target promosi aspirasi ke kasus & penetapan/pengalihan PIC. |
| `case.view_own` | `workflow` | Ya | Ya | Tidak | `[Planned]` *(helper `ensure_case_access` siap)* | Kebijakan target akses kasus & lampiran; `anggota` dibatasi `penanggung_jawab_id == user.id`. |
| `aspiration.update` | `workflow` | Ya | Ya | Tidak | `[Planned]` *(helper `ensure_case_access` siap)* | Kebijakan target pembaruan progres/status tindak lanjut kasus (anggota hanya kasus miliknya). |
| `aspiration.resolve` | `workflow` | Ya | Tidak | Tidak | `[Planned]` | Kebijakan target penutupan kasus `Selesai`, perubahan prioritas, dan eskalasi (*least privilege*). |
| `classification.validate` | `classification` | Ya | Tidak | Tidak | `[Planned]` | Kebijakan target persetujuan atau koreksi 3 output Linear SVM pada alur HITL. |
| `dashboard.view` | `dashboard` | Ya | Tidak | Tidak | `[Planned]` | Kebijakan target akses ringkasan KPI dashboard, Live Board, dan kinerja tim. |
| `advocacy.manage` | `advocacy` | Ya | Tidak | Tidak | `[Planned]` | Kebijakan target pengelolaan log audiensi kampus dan Bank Isu / Rekomendasi. |
| `report.export` | `advocacy` | Ya | Tidak | Tidak | `[Planned]` | Kebijakan target pratinjau, unduh laporan PDF/XLSX/CSV, dan lihat riwayat ekspor. |
| `user.manage` | `users` | **Tidak** | **Tidak** | **Tidak** | **`[Implemented]`** (`/api/v1/users*`) | **0 default grant** — melindungi seluruh 6 endpoint `/api/v1/users*` hingga pemegang kewenangan ditetapkan (**OPEN-01**). |

---

## 4. Status Implementasi dan Roadmap

Pemisahan tegas antara komponen yang sudah berjalan dan yang masih dalam pengembangan:

| Fase | Lingkup Pekerjaan | Status Aktual | Bukti di Repository |
| :--- | :--- | :--- | :--- |
| **Fondasi & `AUTH-01`–`AUTH-07`** | Entry point FastAPI, config env, MySQL UTC, Alembic (`5` migrasi, `20` tabel ORM), seeder awal, logging JSON, error handler, health check, login/logout/me cookie `HttpOnly`, refresh token rotation + reuse detection, CSRF double-submit, RBAC live DB, User Management API, Redis rate limiter 3 dimensi fail-closed, production config check, integrasi auth Next.js BFF + `authGuard`. | **`[Implemented]`** (untuk layer backend foundation, auth, RBAC, users & FE auth integration) | `app/main.py`, `app/core/*`, `app/models/*`, `app/modules/{auth,rbac,users}/*`, `alembic/versions/*`, frontend `src/features/auth/*` & `authGuard.ts` |
| **UI & API In-Memory Portal Aspirasi & Dashboard** | Halaman `/aspirasi/*` dan `/dashboard/*` beserta 14 route handler prototipe (`/api/public/*` dan `/api/dashboard/*` berbasis store memori + validasi sesi & CSRF ke FastAPI). | **`[Frontend Prototype]`** | Frontend `src/app/(public)/*`, `src/app/dashboard/*`, `src/app/api/{public,dashboard}/*` |
| **Fase Lanjutan — Modul Bisnis Backend (`Aspirations`, `ML`, `Classification`, `Workflow`, `Advocacy`, `Dashboard`, `Reports`)** | Endpoint `/api/v1/meta/*`, `/api/v1/public/aspirations*`, `/api/v1/dashboard/*`, penyimpanan lampiran privat biner, inferensi Linear SVM + TF-IDF in-process, engine KPI/SLA, ekspor PDF/XLSX/CSV Python, dan migrasi panggilan frontend dari in-memory ke `/api/v1/*`. | **`[Planned]`** | Baru tersedia model ORM (`aspirations`, `classification`, `workflow`, `advocacy`) dan folder/file placeholder kosong (`ml/`, `dashboard/`, router/schema kosong) |

> [!NOTE]
> **Klarifikasi Penting:** Keberadaan 20 model ORM di `app/modules/*/models.py` dan tabel di MySQL **tidak** berarti modul `aspirations`, `classification`, `workflow`, `advocacy`, dan `dashboard` sudah aktif. Saat ini, baru **8 tabel** yang digunakan oleh kode aplikasi/seeder (`pengguna`, `profil_pengurus`, `sesi_pengguna`, `riwayat_refresh_token`, `roles`, `permissions`, `role_permissions`, serta `kategori` di seeder), sedangkan **12 tabel bisnis lainnya belum dipakai oleh endpoint maupun service apa pun**.

---

## 5. Kebutuhan Fungsional

### 5.1 Autentikasi dan Manajemen Sesi (`Backend: [Implemented]` · `Frontend: [Implemented]`)
- **FR-AUTH-01 (`Backend: [Implemented]` · `Frontend: [Implemented]`):** Pengguna dapat masuk menggunakan `email` atau `nomor_induk` (NIM/NIK, *case-insensitive*) dan `kata_sandi` dengan opsi `rememberMe` (`7` hari vs `14` hari masa berlaku refresh token).
- **FR-AUTH-02 (`Backend: [Implemented]` · `Frontend: [Implemented]`):** Token sesi (`dpm_ums_session`, `dpm_ums_refresh`) dikirim eksklusif via cookie `HttpOnly` (tidak pernah pada body JSON atau `localStorage`), disertai cookie `dpm_ums_csrf` untuk validasi double-submit CSRF.
- **FR-AUTH-03 (`Backend: [Implemented]` · `Frontend: [Implemented]`):** Sistem menyediakan pemeriksaan identitas sesi aktif (`GET /api/v1/auth/me`) yang memverifikasi JWT sekaligus status sesi di DB (`sesi_pengguna`), status aktif akun, penghapusan lunak (`deleted_at`), dan permission RBAC live dari DB.
- **FR-AUTH-04 (`Backend: [Implemented]` · `Frontend: [Implemented]`):** Sistem mendukung rotasi refresh token (`POST /api/v1/auth/refresh`) dengan penguncian baris InnoDB (`SELECT ... FOR UPDATE`), batas umur tetap mengacu deadline sesi awal, dan pencabutan seluruh *token family* sesi saat terdeteksi pemakaian ulang token lama (*reuse detection*).
- **FR-AUTH-05 (`Backend: [Implemented]` · `Frontend: [Implemented]`):** Pengguna dapat mengakhiri sesi (`POST /api/v1/auth/logout`) secara idempoten dengan proteksi CSRF, mencabut sesi & riwayat token di DB, dan menghapus cookie auth.
- **FR-AUTH-06 (`Backend: [Planned]` · `Frontend: [Planned]`):** Fitur ubah kata sandi mandiri, reset kata sandi, dan registrasi mandiri mahasiswa (`RegisterForm.tsx` saat ini menolak registrasi dan mengarahkan aktivasi ke Sekretariat Jenderal).

### 5.2 RBAC dan Manajemen Pengguna (`Backend: [Implemented]` · `Frontend: [Sebagian / Planned]`)
- **FR-RBAC-01 (`Backend: [Implemented]` · `Frontend: [Implemented]`):** Seluruh endpoint terproteksi mengevaluasi role & permission secara *fail-closed* dari tabel `roles`, `permissions`, dan `role_permissions` (mengabaikan klaim role di payload atau JWT jika berbeda dengan DB); frontend memvalidasi permission via `/api/v1/auth/me` & `authGuard.ts`.
- **FR-RBAC-02 (`Backend: [Implemented — Helper Siap, Endpoint Kasus Planned]` · `Frontend: [Frontend Prototype]`):** Sistem menyediakan helper `RbacService.ensure_case_access()` untuk menegakkan *object-level ownership* (`penanggung_jawab_id == current_user.id`) bagi peran `anggota`. Saat ini penegakan BOLA kasus baru berjalan di route prototipe Next.js (`/api/dashboard/cases*`), sedangkan endpoint kasus FastAPI masih `[Planned]`.
- **FR-USER-01 (`Backend: [Implemented]` · `Frontend: [Planned]`):** Pemegang izin `user.manage` dapat melihat daftar pengguna terpaginasi (search `nama`/`email`/`nomor_induk`, filter `role` & `status`), melihat detail pengguna + `profil_pengurus`, membuat akun dengan hash Argon2id, memperbarui profil (menolak mutasi `password`/`role`/`status`/`permissions` di endpoint profil), mengubah role secara terkontrol (anti-eskalasi & anti-demote diri), serta mengaktifkan/menonaktifkan akun (mencabut seluruh sesi aktif & melindungi admin aktif terakhir). Antarmuka UI admin di frontend belum dibuat (`[Planned]`).
- **FR-USER-02 (`Backend: [Planned — Kebijakan Terbuka OPEN-01]` · `Frontend: [Planned]`):** Integrasi antarmuka frontend untuk pengelolaan akun pengguna dan penetapan kebijakan resmi pemegang grant `user.manage`.

### 5.3 Pengajuan Aspirasi Publik, Lampiran, dan Pelacakan Tiket (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`)
- **FR-ASP-01 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Mahasiswa dapat mengirim aspirasi baru dalam mode `anonim` atau `teridentifikasi`, memilih kategori, lokasi kampus/fakultas/prodi, menandai kasus rahasia (`is_rahasia`), dan mengunggah lampiran bukti pendukung (JPG, JPEG, PNG, WEBP, PDF maks. `5 MB` dengan validasi *magic bytes* dan penyimpanan privat di luar webroot pada implementasi backend target).
  - *Catatan Kesenjangan Prototipe Aktual:* Route prototipe frontend `POST /api/public/aspirations` saat ini hanya menerima JSON *in-memory* tanpa `email`, `whatsapp`, `isConfidential` eksplisit, dan baru menerima metadata nama/ukuran lampiran tanpa upload biner.
- **FR-ASP-02 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Mahasiswa/publik dapat melacak progres aspirasi menggunakan `kode_pelacakan` melalui tampilan yang tersanitasi ketat (identitas pelapor anonim/rahasia serta catatan internal disensor). Route prototipe `GET /api/public/aspirations/[ticket]` baru membaca store *in-memory* tanpa timeline DB dan status survei.
- **FR-ASP-03 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Publik dapat melihat daftar ledger progres aspirasi terpaginasi (`/aspirasi/progres`) dan ringkasan statistik agregat publik (`/aspirasi/statistik`) dari data MySQL nyata (saat ini di frontend baru berupa halaman UI dengan data statis TypeScript).
- **FR-ASP-04 (`Backend: [Planned]` · `Frontend: [Planned]`):** Mahasiswa/pemilik tiket dapat mengisi survei kepuasan (skor bintang `1..5` + ulasan opsional) **maksimal 1 kali** per aspirasi setelah kasus berstatus `Selesai`.
- **FR-ASP-05 (`Backend: [Planned]` · `Frontend: [Planned]`):** Endpoint metadata master (`GET /api/v1/meta/categories`) untuk menyajikan daftar kategori aktif, unit tujuan, dan kampus agar dropdown frontend sinkron dengan database.

### 5.4 Klasifikasi Linear SVM + TF-IDF dan Human-in-the-Loop (`Backend: [Planned]`)
- **FR-ML-01 (`Backend: [Planned]` · `Frontend: N/A`):** Setiap pengajuan aspirasi baru memicu inferensi model **Linear SVM + TF-IDF** secara in-process untuk menghasilkan tepat **3 rekomendasi diskret**: Kategori, Urgensi (`Rendah`/`Sedang`/`Tinggi`/`Kritis`), dan Unit Tujuan, tanpa skor confidence atau probabilitas.
- **FR-ML-02 (`Backend: [Planned]` · `Frontend: N/A`):** Hasil prediksi awal model disimpan terpisah dan bersifat *immutable* di tabel `prediksi_ml` dengan status awal `pending`.
- **FR-ML-03 (`Backend: [Planned]` · `Frontend: N/A`):** Kegagalan layanan atau ketiadaan artefak model `.joblib` **tidak boleh menggagalkan** penerimaan aspirasi mahasiswa (*graceful degradation*: aspirasi tetap tersimpan, `status_inferensi = 'gagal'`, pengurus mengklasifikasikan secara manual).
- **FR-ML-04 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat menyetujui (`approved`) atau mengoreksi (`corrected`) salah satu maupun seluruh 3 output rekomendasi ML. Setiap keputusan wajib mencatat snapshot nilai awal vs nilai final dan catatan audit ke `riwayat_validasi_klasifikasi`. *(Di frontend, aksi `validate_classification` masih memutasi data demo *in-memory*.)*

### 5.5 Verifikasi Intake, Manajemen Kasus, Workflow, dan SLA (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`)
- **FR-WF-01 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat meninjau antrean intake aspirasi masuk dengan filter multi-dimensi, kemudian mengambil keputusan verifikasi: `accept` (Diterima Non-Kasus), `request_info` (Butuh Info Tambahan), atau `reject` (Ditolak, wajib alasan minimal 10 karakter).
- **FR-WF-02 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat mencatat aspirasi secara manual langsung dari dashboard (`POST /api/dashboard/aspirations` pada prototipe) serta mempromosikan aspirasi terverifikasi menjadi Kasus Operasional dengan menerbitkan `nomor_kasus`, menetapkan tenggat SLA, dan memilih PIC.
- **FR-WF-03 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Penanganan kasus mendukung siklus status operasional (`Ditinjau`, `Ditindaklanjuti` / *Diadvokasikan*, `Menunggu Tanggapan` / *Menunggu Unit*, `Selesai` / *Ditutup*), pencatatan linimasa publik vs internal (`riwayat_status.tampil_publik`), eskalasi ke unit/pimpinan, dan tampilan Live Monitoring Board (khusus Ketua Komisi I).
- **FR-WF-04 (`Backend: [Planned]` · `Frontend: [Planned]`):** Unduhan lampiran bukti biner pada dashboard hanya dapat dilakukan melalui endpoint terautentikasi dengan validasi hak akses koordinator atau PIC pemilik kasus, serta pencegahan *path traversal* *(belum tersedia baik di backend maupun route prototipe frontend)*.

### 5.6 Manajemen Tim, Penugasan PIC, dan Kinerja Anggota (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`)
- **FR-TEAM-01 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat menetapkan dan mengalihkan PIC kasus (`riwayat_penugasan`), dengan informasi kecocokan spesialisasi, beban aktif vs `kapasitas_maksimal`, dan peringatan bila anggota berstatus `cuti_sidang` atau `padat`.
- **FR-TEAM-02 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat memantau direktori tim dan statistik kinerja per anggota per periode (jumlah kasus aktif, selesai, prioritas tinggi, SLA breach, rata-rata waktu respons, rata-rata durasi selesai) tanpa pemeringkatan subjektif.

### 5.7 Advokasi, Audiensi, Bank Isu, Pemetaan Isu, dan Agenda Parlemen (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`)
- **FR-ADV-01 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat mencatat dan menelusuri log audiensi kampus (`audiensi`) yang tertaut secara referensial ke satu atau lebih aspirasi (`audiensi_aspirasi`), serta memperbarui status/hasil audiensi.
- **FR-ADV-02 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat mengelola Bank Isu & Rekomendasi strategis (`rekomendasi_isu`) dan melihat Pemetaan Isu agregat per kategori, kampus, fakultas, dan unit tujuan tanpa pernah menampilkan identitas pelapor.
- **FR-ADV-03 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Pengelolaan agenda parlemen dinamis (`agenda_parlemen`) sebagai pengganti data statis TypeScript untuk widget Agenda Mendatang & halaman `/agenda` di frontend.

### 5.8 Dashboard Analitik dan Ekspor Laporan (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`)
- **FR-DASH-01 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Menyediakan ringkasan terpadu KPI Dashboard Ketua Komisi I dengan filter periode (`all`, `YYYY`, `YYYY-MM`) dan rentang tren grafik (`6`/`12`/`18` bulan), termasuk alert kendala aktif, alur status 5 tahap, tren volume bulanan, distribusi isu, top-5 pusat perhatian kasus, rekap validasi ML, utilisasi tim, feed aktivitas terbaru, dan agenda mendatang.
- **FR-REP-01 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):** Menyediakan pratinjau terpaginasi dan ekspor file stream **PDF**, **XLSX**, dan **CSV** untuk 5 jenis laporan kelembagaan dengan 7 preset periode + rentang tanggal kustom, 2 mode privasi (`standar-kelembagaan` vs `audit-internal`), proteksi CSV formula injection, serta pencatatan audit tak dapat diubah di `riwayat_ekspor`.

---

## 6. Aturan Bisnis

### 6.1 Siklus Pengajuan, Verifikasi, dan Penanganan Kasus (`Backend: [Planned]`)

```mermaid
flowchart TD
    A["Mahasiswa Mengirim Aspirasi (/aspirasi/kirim)"] --> B["Validasi Input & Sanitasi Lampiran"]
    B --> C["Simpan Aspirasi ke DB + Terbitkan Kode Pelacakan"]
    C --> D["Inferensi Linear SVM + TF-IDF (3 Rekomendasi Awal)"]
    D --> E["Simpan Prediksi Awal di prediksi_ml (status_validasi = pending)"]
    E --> F["Tiket Pelacakan Diberikan ke Mahasiswa"]
    E --> G["Antrean Verifikasi Ketua Komisi I"]

    G --> H{"Validasi Rekomendasi ML (HITL)"}
    H -- "Setujui" --> I["Catat Keputusan approved"]
    H -- "Koreksi" --> J["Catat Keputusan corrected + Audit Diff"]

    I --> K{"Keputusan Verifikasi Intake"}
    J --> K
    K -- "Data Kurang Lengkap" --> L["status_verifikasi = butuh_info"]
    L -. "Klarifikasi / Tinjau Ulang" .-> K
    K -- "Di Luar Kewenangan / Duplikat" --> M["status_verifikasi = ditolak (Wajib Alasan >= 10 Karakter)"]
    K -- "Masukan Sah Non-Advokasi" --> N["status_verifikasi = diterima"]
    K -- "Perlu Advokasi Kasus" --> O["Promosi ke Kasus (Terbitkan nomor_kasus & tenggat_sla)"]
    N -. "Eskalasi Sewaktu-waktu" .-> O

    O --> P["Penetapan PIC Anggota Komisi I"]
    P --> Q["Penanganan Kasus (Ditinjau -> Ditindaklanjuti -> Menunggu Tanggapan)"]
    Q --> R["Evaluasi & Penutupan Kasus oleh Ketua Komisi I (Selesai)"]
    R --> S["Publikasi Selesai di Pelacakan Tiket"]
    S --> T["Survei Kepuasan Mahasiswa (Maks. 1x per Tiket)"]
```

*(Diagram di atas berstatus `[Target]` untuk modul bisnis Fase 2–4; belum diimplementasikan di backend FastAPI saat ini.)*

```mermaid
stateDiagram-v2
    [*] --> Diterima: Aspirasi masuk & menunggu_verifikasi
    Diterima --> Ditolak: Ditolak saat verifikasi
    Diterima --> Ditinjau: Dipromosikan menjadi kasus operasional
    Ditinjau --> Ditindaklanjuti: PIC melaksanakan koordinasi atau audiensi
    Ditinjau --> MenungguTanggapan: Menunggu jawaban biro atau unit tujuan
    Ditindaklanjuti --> MenungguTanggapan: Rekomendasi dikirim ke unit
    MenungguTanggapan --> Ditindaklanjuti: Tindak lanjut lanjutan atau eskalasi
    Ditinjau --> Selesai: Ditutup Ketua Komisi I
    Ditindaklanjuti --> Selesai: Ditutup Ketua Komisi I
    MenungguTanggapan --> Selesai: Ditutup Ketua Komisi I
    Selesai --> Ditindaklanjuti: Dibuka kembali khusus Ketua Komisi I
```

*(Diagram siklus status `StatusAspirasi` di atas berstatus `[Target]` — memetakan enum aktual `app/modules/aspirations/models.py`.)*

### 6.2 Pemisahan Aspirasi dan Kasus (Model Opsi A)
- Sesuai keputusan arsitektur pada [requirement_api.md](../requirement_api.md) §5.2 dan implementasi skema ORM [aspirations/models.py](../app/modules/aspirations/models.py#L113-L236), sistem memakai **Opsi A (Single Extended Entity)** pada tabel `aspirasi`.
- Pemisahan antara tahap **Daftar Aspirasi (Intake)** dan **Manajemen Kasus (Operasional)** ditegakkan melalui pasangan kolom `status_verifikasi` (`menunggu_verifikasi`, `butuh_info`, `diterima`, `ditolak`, `diteruskan_kasus`) dan `nomor_kasus` (`UNIQUE NULLABLE`, terisi hanya setelah dipromosikan menjadi kasus).
- Aspirasi berstatus `butuh_info`, `ditolak`, atau `diterima` non-kasus tidak membebani metrik kasus operasional aktif, kecuali dipromosikan menjadi kasus.

### 6.3 Kategori Aspirasi
Enam kategori yang saat ini terdapat pada seeder awal ([app/models/seed.py](../app/models/seed.py#L97-L128)) merupakan **kategori awal seeder**:
1. `Fasilitas Kampus` (target SLA default: `5` hari)
2. `Finansial & UKT` (target SLA default: `7` hari)
3. `Akademik & KRS` (target SLA default: `3` hari)
4. `Keamanan Kampus` (target SLA default: `2` hari)
5. `Kebijakan Ormawa` (target SLA default: `5` hari)
6. `Layanan Daring & SIA` (target SLA default: `3` hari)

> [!WARNING]
> Keenam kategori tersebut **tidak boleh dianggap sebagai label training final model Linear SVM** sebelum dilakukan validasi dataset dan keputusan resmi pada pengembangan modul ML.

### 6.4 Format Kode Pelacakan Tiket
- Format tiket resmi yang diusulkan adalah **`ASP-UMS-YYYY-NNNN`** (contoh fiktif: `ASP-UMS-2026-0001`).
- Kolom `aspirasi.kode_pelacakan` pada database memiliki panjang `VARCHAR(30)` dan constraint unik `uq_aspirasi_tiket`. *(Sebagai catatan historis, dump `skripsi` lama memakai contoh `TRK-2026-0001`.)*

### 6.5 Klasifikasi ML dan Validasi Manusia / HITL (`Backend: [Planned]`)
- Pipeline **Linear SVM + TF-IDF** hanya menghasilkan 3 keluaran diskret (`prediksi_kategori_id`, `prediksi_urgensi`, `prediksi_unit_tujuan`).
- **Larangan Mutlak Confidence Score:** Backend dan UI dilarang menghitung, menyimpan, maupun menampilkan nilai probabilitas/confidence score pada `PrediksiML` (struktur skema DB tanpa kolom confidence sudah diuji di `test/test_database_schema.py`, sedangkan layanan inferensi ML berstatus `[Planned]`).
- Prediksi awal di `prediksi_ml` bersifat *immutable*; perubahan keputusan manusia hanya mengubah kolom final pada `aspirasi` serta menambah baris audit pada `riwayat_validasi_klasifikasi`.

### 6.6 Anonimitas dan Aspirasi Rahasia
- **`mode_identitas = 'anonim'`:** Identitas pelapor (`pelapor_id`, `nama_pelapor`, `nim_pelapor`, `email_pelapor`, `whatsapp_pelapor`) tidak disimpan atau disensor penuh sebagai `"Pelapor Anonim (Dilindungi)"` pada tampilan publik maupun laporan standar.
- **`is_rahasia = true`:** Meskipun pelapor teridentifikasi untuk verifikasi internal Komisi I (misal kasus sensitif/PPKS), isi rinci dan identitas wajib disensor pada daftar ringkas, pelacakan publik, dan ekspor laporan mode `standar-kelembagaan`.
- **Mode Privasi Ekspor:**
  - `standar-kelembagaan`: menyensor seluruh PII pelapor dan uraian sensitif untuk laporan umum/pihak eksternal.
  - `audit-internal`: hanya dapat diunduh oleh `koordinator` untuk keperluan audit internal Komisi I, tetap tercatat dalam `riwayat_ekspor`.

### 6.7 Hak Akses dan Kewenangan Anggota Komisi I
- Berdasarkan kebijakan RBAC pada `app/modules/rbac/policies.py` dan keputusan Phase 0, peran `anggota` **hanya** memiliki izin `aspiration.create`, `case.view_own`, dan `aspiration.update`.
- **Pembatasan Tegas:** Anggota Komisi I **tidak boleh**:
  1. Mengakses kasus milik anggota lain (`FORBIDDEN_CASE_OWNER`).
  2. Mengubah prioritas, menetapkan eskalasi, atau **menutup kasus menjadi `Selesai`** (`aspiration.resolve` khusus `koordinator`).
  3. Memvalidasi atau **mengoreksi hasil klasifikasi ML** (`classification.validate` khusus `koordinator`).
  4. Melihat daftar intake aspirasi sebelum dipromosikan, Live Board, analitik tim, atau mengekspor laporan.
- *Catatan Discrepancy:* Pada dump SQL historis `skripsi` (`riwayat_status` id `4`), tercatat baris historis di mana akun `anggota` mengubah status menjadi `Selesai`. Kebijakan resmi yang berlaku adalah aturan *least privilege* di `policies.py` (penutupan kasus khusus `koordinator`).

### 6.8 Definisi Matematis KPI dan SLA (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`)
Merujuk pada spesifikasi dashboard dan [requirement_api.md](../requirement_api.md) §6.3, perhitungan indikator berikut belum dijalankan di backend FastAPI (`[Planned]`, sementara tampilan UI memakai simulasi *in-memory*) dan wajib konsisten sebagai berikut saat diimplementasikan:
- **Total Aspirasi (Periode):** Jumlah aspirasi pada rentang `created_at` periode (intake atau kasus operasional sesuai widget).
- **Fast Response Time (Jam):** `AVG(TIMESTAMPDIFF(MINUTE, created_at, direspons_pertama_pada) / 60.0)` untuk kasus yang memiliki `direspons_pertama_pada`.
- **Resolution Rate (%):** `(COUNT(status = 'Selesai') / Total Periode) * 100%`.
- **Durasi Penyelesaian (Hari):** `AVG(TIMESTAMPDIFF(HOUR, created_at, selesai_pada) / 24.0)` untuk kasus berstatus `Selesai`.
- **SLA Breach:** Kasus dengan `(status != 'Selesai' AND NOW_UTC > tenggat_sla)` (*SLA Breach Aktif*) atau `(status = 'Selesai' AND selesai_pada > tenggat_sla)`.
- **Escalation Rate (%):** `(COUNT(dieskalasi = 1) / Total Periode) * 100%`.
- **Student Satisfaction:** `AVG(survei_kepuasan.skor_bintang)` jika `COUNT > 0`; jika belum ada responden, wajib mengembalikan status tidak tersedia (`"Belum Tersedia"`), dilarang mengarang skor default.
- **Utilisasi Beban Tim (%):** `MIN(100, ROUND(active_cases / kapasitas_maksimal * 100))` berdasarkan `profil_pengurus.kapasitas_maksimal`.

### 6.9 Survei Kepuasan dan Registrasi Mandiri
- **Survei Kepuasan (`[Planned]` — Masuk Cakupan Sistem):** Dapat diisi 1 kali per tiket berstatus `Selesai` (`UniqueConstraint` pada `survei_kepuasan.aspirasi_id` + `CHECK (skor_bintang BETWEEN 1 AND 5)`). Mekanisme anti-spam bagi pelapor anonim masih berstatus keputusan terbuka.
- **Registrasi Mandiri (`[Planned — Pengembangan Lanjutan]`):** Pendaftaran akun dikelola terpusat oleh internal melalui kebijakan manajemen akun; endpoint registrasi mandiri mahasiswa belum masuk rilis utama saat ini.

---

## 7. Non-Functional Requirements (NFR)

| Kategori | Persyaratan | Status Aktual |
| :--- | :--- | :--- |
| **Security** | Password di-hash **Argon2id** (`pwdlib`); token akses/refresh hanya via cookie `HttpOnly` (`SameSite=Lax`/`Strict`/`None`); proteksi CSRF double-submit + validasi `Origin`/`Referer`; rotasi refresh token + deteksi reuse; rate limit 3 dimensi Redis Lua ZSET fail-closed `503`; validasi startup production fail-fast. | **`Backend: [Implemented]`** (pada fondasi, `/api/v1/auth*`, `/api/v1/users*`) · **`Frontend: [Implemented]`** (BFF proxy & `authGuard`) |
| **Security (Lanjutan)** | Validasi ekstensi & magic bytes file lampiran (`<= 5 MB`), penyimpanan file di luar webroot dengan UUID, unduhan terautentikasi + BOLA check, sanitasi CSV formula injection (`=`, `+`, `-`, `@`). | **`Backend: [Planned]`** · **`Frontend: [Frontend Prototype]`** (sebagian logika ekspor CSV & BOLA kasus di route prototipe Next.js) |
| **Performance** | Koneksi pool MySQL async SQLAlchemy 2.x (`pool_size=20`, `max_overflow=30`), composite indexes pada `aspirasi`, `riwayat_status`, `riwayat_penugasan`, `prediksi_ml`, `sesi_pengguna`, `riwayat_refresh_token`. | **`Backend: [Implemented]`** (skema DB & konfigurasi pool) |
| **Performance (Lanjutan)** | Paginasi server-side `<= 100` pada seluruh endpoint list bisnis, agregasi KPI langsung di SQL, pemuatan artefak Linear SVM sekali saat startup (`lifespan`), batas baris PDF. | **`Backend: [Implemented]`** (hanya di `GET /api/v1/users`) · **`Backend: [Planned]`** (seluruh modul bisnis & ML) |
| **Reliability** | Transaksi ACID SQLAlchemy 2.x dengan rollback otomatis (`get_db`), graceful shutdown engine & Redis client, health check real DB query dengan timeout `3.0` detik. | **`Backend: [Implemented]`** |
| **Reliability (Lanjutan)** | *Graceful degradation* jika inferensi ML gagal saat submit aspirasi. | **`Backend: [Planned]`** |
| **Usability** | Pesan error ramah dalam Bahasa Indonesia yang konsisten dengan kontrak `{ error, code, details }` (kecuali format readiness `unhealthy` khusus `/health` DB down), informasi waktu pada UI dikonversi ke zona waktu lokal (WIB) sedangkan penyimpanan & API menggunakan UTC. | **`Backend: [Implemented]`** (`/auth/*`, `/users*`) · **`Backend: [Planned]`** (modul bisnis) |
| **Auditability** | Logging HTTP JSON terstruktur dengan `X-Request-ID`, `user_id`, latensi ms, dan redaksi rahasia otomatis (`SensitiveDataFilter`). Jejak audit DB untuk `riwayat_status`, `riwayat_penugasan`, `riwayat_validasi_klasifikasi`, dan `riwayat_ekspor`. | **`Backend: [Implemented]`** (logging & skema DB) · **`Backend: [Planned]`** (audit trail modul bisnis) |
| **Privacy** | Redaksi atribut password/token di `__repr__` ORM dan log JSON; isolasi kerahasiaan pelapor anonim & kasus `is_rahasia` di pelacakan publik dan mode ekspor standar. | **`Backend: [Implemented]`** (log/ORM `__repr__`) · **`Backend: [Planned]`** (pelacakan publik & ekspor backend) |

---

## 8. Keputusan Terbuka dan Acceptance Criteria

### 8.1 Daftar Keputusan Terbuka

| ID | Topik | Kondisi Saat Ini | Keputusan yang Dibutuhkan |
| :--- | :--- | :--- | :--- |
| **OPEN-01** | **Pemegang Kewenangan `user.manage`** | Permission `user.manage` memiliki **0 default grant** pada `policies.py` dan migrasi `59f289631b3a`, sehingga 6 endpoint `/api/v1/users*` belum dapat diakses oleh role mana pun tanpa grant manual DB. | Menetapkan apakah `user.manage` diberikan ke `koordinator`, dibuatkan role baru (mis. `admin` / Sekretariat Jenderal), atau tetap dikelola lewat CLI/DB. |
| **OPEN-02** | **Label Training Final Model Linear SVM** | `seed.py` berisi 6 kategori awal (`Fasilitas Kampus`, `Finansial & UKT`, `Akademik & KRS`, `Keamanan Kampus`, `Kebijakan Ormawa`, `Layanan Daring & SIA`), sedangkan `CATEGORY_MAP` pada prototipe `/api/public/aspirations` di frontend memetakan 7 indeks dropdown ke 6 kategori tersebut. | Validasi dataset training aktual dan pembekuan daftar kategori serta unit tujuan kanonik sebelum melatih & menanamkan artefak `.joblib`. |
| **OPEN-03** | **Standarisasi Success Response Envelope Modul Baru** | Endpoint aktif (`/auth/*`, `/users*`, `/health`) mengembalikan payload domain langsung, sementara `app/core/response.py` menyediakan `ApiResponse` / `PaginatedResponse` yang belum digunakan. | Memutuskan apakah endpoint baru Fase 2–4 tetap mengikuti pola payload domain langsung (konsisten dengan endpoint aktif & frontend) atau mengadopsi wrapper `ApiResponse`. |
| **OPEN-04** | **Mekanisme Anti-Spam Survei Pelapor Anonim** | `survei_kepuasan` membatasi 1 survei per `aspirasi_id`, namun aspirasi anonim tidak memiliki `pelapor_id`. | Menentukan mekanisme verifikasi pengisian survei untuk pelapor anonim (mis. token bukti kirim satu kali atau kombinasi kode tiket + rate limit). |
| **OPEN-05** | **Cakupan Backend Portal Non-Aspirasi** | Tabel `agenda_parlemen` sudah ada di ORM/migrasi, namun halaman `/agenda`, `/profil`, `/dokumen`, `/publikasi`, dan form `/kontak` masih statis TS di frontend. | Menentukan apakah `agenda_parlemen` dan `pesan_kontak` dimasukkan ke backlog backend setelah modul advokasi inti atau tetap di luar cakupan. |

### 8.2 Kriteria Penerimaan (*Acceptance Criteria*)

| Tahap | Kriteria Penerimaan Terukur | Status |
| :--- | :--- | :--- |
| **Tahap 1 — Fondasi, Auth & RBAC (`Foundation`–`AUTH-07`)** | Aplikasi startup aman (validasi prod fail-fast), health check probing MySQL UTC, login/refresh/me/logout cookie `HttpOnly`, rotasi refresh token + reuse detection, CSRF protection, RBAC live DB, rate limiter Redis 3 dimensi fail-closed `503`, dan User Management API mematuhi seluruh guard keamanan. *(Catatan: `pytest --collect-only` mendeteksi 56 test di `test/`; suite tidak dijalankan ulang selama Phase 1/1.1 — hasil lulus 56/56 merupakan catatan historis di `docs/reports/`, sedangkan eksekusi ulang runtime & uji kombinasi Bearer + cookie valid berstatus `Needs Verification`.)* | **`[Implemented]`** |
| **Tahap 2 — Intake Publik, Lampiran & Klasifikasi ML (`[Planned]`)** | Mahasiswa dapat mengirim aspirasi via `POST /api/v1/public/aspirations` (`multipart/form-data`), file tersimpan aman di luar webroot dengan validasi magic bytes, model Linear SVM + TF-IDF menghasilkan tepat 3 rekomendasi tanpa confidence score (dengan graceful fallback), pelacakan tiket menyensor identitas anonim/rahasia, dan Ketua Komisi I dapat memverifikasi + memvalidasi/mengoreksi ML secara atomik. | **`[Planned]`** |
| **Tahap 3 — Kasus, Workflow, Penugasan & Tim (`[Planned]`)** | Promosi kasus menghasilkan `nomor_kasus` dan `tenggat_sla`, seluruh transisi status divalidasi state machine, `anggota` terkunci ketat pada kasus yang ditugaskan kepadanya (`403 FORBIDDEN_CASE_OWNER` untuk non-PIC) dan ditolak bila mencoba menutup kasus atau mengubah prioritas/eskalasi, serta riwayat penugasan tercatat lengkap. | **`[Planned]`** |
| **Tahap 4 — Dashboard Analitik, Advokasi, Ekspor & Survei (`[Planned]`)** | Seluruh KPI dashboard dihitung via query SQL teroptimasi sesuai definisi matematis §6.8, log audiensi & bank isu persisten di MySQL, ekspor PDF/XLSX/CSV menegakkan mode privasi + sanitasi formula CSV dan mencatat `riwayat_ekspor`, survei kepuasan aktif untuk tiket `Selesai`, serta seluruh route prototipe in-memory Next.js dipensiunkan atau diarahkan ke FastAPI. | **`[Planned]`** |
