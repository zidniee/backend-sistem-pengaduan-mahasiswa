# Product Requirements Document (PRD)
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

| Properti Dokumen | Nilai |
| :--- | :--- |
| **Versi Dokumen** | `1.2` |
| **Tanggal** | `2026-12-01` |
| **Status Dokumen** | Resmi — Baseline Phase 2.2.0 (Implementasi Aktual `Foundation`–`Phase 2.1` + Finalisasi Business Rules Phase 2.2.0) |
| **Organisasi Pemilik** | Dewan Perwakilan Mahasiswa (DPM) Universitas Muhammadiyah Surakarta — Komisi I (Advokasi dan Pengawasan) |
| **Dokumen Terkait** | [Business Rules](./business-rules.md) · [Arsitektur Teknis](./architecture.md) · [Kontrak API Resmi](./api-contract.md) · [Blueprint Historis Awal](../requirement_api.md) · [Indeks Laporan AUTH](./README.md) |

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
- **Sudah Terealisasi di Backend (`[Implemented]`):** Fondasi aplikasi FastAPI, koneksi MySQL async UTC, skema 20 tabel ORM + 5 migrasi Alembic, registrasi ORM anti-circular-import (`app/models/registry.py`), infrastruktur testing terisolasi (`pytest.ini`, `test/conftest.py`, `test/db_guard.py`, `66/66` test lulus), seeder awal idempoten, autentikasi cookie `HttpOnly`, sesi stateful & rotasi refresh token dengan deteksi reuse, CSRF double-submit + Origin/Referer, RBAC berbasis database, manajemen akun administratif (`/api/v1/users*`), endpoint metadata publik kategori (`GET /api/v1/meta/categories`), rate limiter Redis 3 dimensi fail-closed, dan validasi konfigurasi production.
- **Tersedia sebagai Prototipe Frontend (`[Frontend Prototype]`):** Seluruh layar Portal Publik (termasuk `/aspirasi/kirim`, `/aspirasi/lacak`, `/aspirasi/progres`, `/aspirasi/statistik`) dan Dashboard Internal (`/dashboard/*`) beserta route API in-memory Next.js (`/api/public/*`, `/api/dashboard/*`). *(UI frontend bersifat template prototipe, bukan sumber kebenaran akhir aturan bisnis maupun master data.)*
- **Direncanakan pada Pengembangan Backend Berikutnya (`[Planned]`):** Perluasan modul operasional (`unit_tujuan` `PROPOSED`), modul inferensi ML Linear SVM + TF-IDF + pemrosesan ulang, validasi HITL, workflow kasus & penugasan PIC, log audiensi, bank isu, agregasi dashboard, ekspor laporan PDF/XLSX/CSV, dan survei kepuasan mahasiswa. *(Pengelolaan master data formulir oleh Ketua Komisi I `koordinator` serta pengajuan & pelacakan 2 faktor telah diimplementasikan pada Gelombang 4.1–4.3.)*
- **Di Luar Cakupan Rilis Inti Awal (`OPEN-05`):** Halaman informasi statis kelembagaan pada portal publik (`/profil`, `/keanggotaan`, `/dokumen`, `/publikasi`, `/kontak`) tetap statis pada tahap integrasi sistem aspirasi utama dan masuk backlog opsional pasca modul advokasi & ML selesai.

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

| Aktor | Role Teknis (`pengguna.peran`) | Status | Deskripsi & Peran Bisnis | Area Akses Utama |
| :--- | :--- | :---: | :--- | :--- |
| **Publik (Tamu / Tanpa Login)** | *(Tidak terautentikasi)* | `[Implemented]` *(Portal)* / `[Planned]` *(API Publik)* | Pengunjung portal atau mahasiswa yang mengirim aspirasi (mode Anonim atau Non-Anonim Tanpa Login), melacak tiket menggunakan **Nomor Tiket + Kode Akses Rahasia**, dan melihat publikasi *workflow tracking* Komisi (`is_publik = true`). | Portal publik (`/`, `/aspirasi/*`), `GET /api/v1/meta/categories` (`[Implemented]`), endpoint publik target (`[Planned]`). |
| **Mahasiswa UMS** | `mahasiswa` | `[Implemented]` *(Auth/RBAC)* / `[Planned]` *(Riwayat Aspirasi)* | Mahasiswa terautentikasi yang mengirim aspirasi dengan **auto-fill identitas** dari profil pendaftaran (mode Non-Anonim Dengan Login maupun Anonim terhubung akun) dan memantau riwayat aspirasinya secara permanen. Tidak memiliki akses dashboard internal. | Portal publik + `/api/v1/auth/*` + riwayat akun pribadi `[Planned]`. |
| **Anggota Komisi I** | `anggota` | `[Implemented]` *(Auth/RBAC)* / `[Planned]` *(Kasus)* | Pengurus Komisi I yang menindaklanjuti kasus yang secara eksplisit ditugaskan kepadanya (*object-level ownership*). Berwenang mengakses kontak sukarela (email/WA) pelapor anonim **khusus pada kasus yang menjadi tanggung jawabnya** untuk konfirmasi tindak lanjut. | Ruang kerja terbatas `/dashboard/kasus`, `/dashboard/kasus/[id]`, `/dashboard/panduan`, `/dashboard/akun`. |
| **Ketua Komisi I (Koordinator)** | `koordinator` | `[Implemented]` *(Auth/RBAC/Master Data)* / `[Planned]` *(Operasional Kasus)* | Pimpinan Komisi I yang memegang kewenangan operasional penuh sekaligus **pengelola master data formulir aspirasi** (`fakultas`, `program_studi`, `lokasi_kejadian`, `kategori` melalui permission granular `master.*.manage`): melihat seluruh aspirasi, memverifikasi intake, mengendalikan publikasi (`is_publik`), memvalidasi/mengoreksi ML, mempromosikan kasus, menugaskan PIC, mengubah prioritas/eskalasi, menutup kasus, mengakses kontak tindak lanjut sesuai kewenangan, mengelola audiensi/bank isu, melihat analitik tim, dan mengekspor laporan. | Seluruh modul operasional `/dashboard/*` & manajemen master data formulir (`/api/v1/admin/meta/*`). |
| **Admin Super** | `super_admin` | `[Implemented]` *(Role & `user.manage`)* · **`OPEN`** *(Rincian tugas tambahan)* | Peran administratif terpisah dari operasional Komisi I (pemegang default `user.manage`). **Tidak** menjadi pengelola otomatis master data formulir aspirasi dan **tidak** memiliki izin operasional Komisi I (*least privilege* & *separation of duties*). Rincian kewenangan tambahan di luar `user.manage` masih berstatus `OPEN` / belum ditentukan. | Manajemen akun (`/api/v1/users*`). |

> [!IMPORTANT]
> **Pemisahan Kewenangan Master Data Formulir vs `super_admin` (`DECIDED`):**
> Pengelolaan master data formulir aspirasi (`fakultas`, `program_studi`, `lokasi_kejadian`, `kategori`) dipegang oleh **Ketua Komisi I (`koordinator`)** berbasis permission granular (`master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage`), bukan pemeriksaan nama role. Peran **`super_admin`** tetap ada sebagai role tersendiri (`user.manage`) tanpa otomatis memiliki kewenangan master data formulir maupun operasional Komisi I; rincian kewenangan tambahan `super_admin` tetap **`OPEN`**.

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
| `dashboard.view` | `dashboard` | Ya | Tidak | Tidak | **`[Implemented]`** (`/api/v1/dashboard/summary`, `/api/v1/dashboard/team`) | Diberikan eksplisit melalui tabel `role_permissions` (`koordinator`); role lain termasuk `super_admin` tidak memperoleh bypass otomatis (`403 FORBIDDEN_PERMISSION`). |
| `advocacy.manage` | `advocacy` | Ya | Tidak | Tidak | `[Planned]` | Kebijakan target pengelolaan log audiensi kampus dan Bank Isu / Rekomendasi. |
| `report.export` | `advocacy` / `reports` | Ya | Tidak | Tidak | **`[Implemented]`** (`/api/v1/dashboard/reports/*`) | Pratinjau analytics terpadu, ekspor PDF/XLSX/CSV privat TTL 24 jam, riwayat audit `riwayat_ekspor`, dan unduhan aman (`audit-internal` khusus pembuat ekspor). |
| `user.manage` | `users` | **Tidak** | **Tidak** | **Tidak** | **`[Implemented]`** (`/api/v1/users*`) | **0 default grant** — melindungi seluruh 6 endpoint `/api/v1/users*` hingga pemegang kewenangan ditetapkan (**OPEN-01**). |

---

## 4. Status Implementasi dan Roadmap

Pemisahan tegas antara komponen yang sudah berjalan dan yang masih dalam pengembangan:

| Fase | Lingkup Pekerjaan | Status Aktual | Bukti di Repository |
| :--- | :--- | :--- | :--- |
| **Fondasi, `AUTH-01`–`AUTH-07` & Phase 2.0.1** | Entry point FastAPI, config env, MySQL UTC, Alembic (`5` migrasi, `20` tabel ORM), resolusi circular import `app/models/registry.py`, infrastruktur pytest terisolasi (`pytest.ini`, `test/conftest.py`, `test/db_guard.py`), seeder awal, logging JSON, error handler, health check, login/logout/me/refresh cookie `HttpOnly` + reuse detection, CSRF double-submit, RBAC live DB, User Management API, Redis rate limiter 3 dimensi fail-closed, production config check, integrasi auth Next.js BFF + `authGuard`. | **`[Implemented]`** | `app/main.py`, `app/core/*`, `app/models/*`, `app/modules/{auth,rbac,users}/*`, `alembic/versions/*`, `pytest.ini`, `test/conftest.py`, `test/db_guard.py` |
| **Phase 2.1 — Metadata & Categories** | Endpoint baca master kategori aktif (`GET /api/v1/meta/categories`) secara modular di `app/modules/aspirations/` (filter `is_active=True` & `deleted_at IS NULL`, urut `id ASC`, 6 test khusus, total `66/66` test backend lulus). | **`[Implemented]`** | `app/modules/aspirations/{__init__,schemas,repository,service,router}.py`, `test/test_meta_categories.py` |
| **Phase 2.2.0 — Finalisasi Business Rules & Kontrak API** | Penyusunan aturan bisnis resmi (`docs/business-rules.md`) serta penyelarasan PRD, Architecture, dan API Contract untuk 3 model pengiriman, tata kelola master data oleh Ketua Komisi I (`koordinator`), 3 pilihan lokasi, pelacakan 2 faktor, `is_publik`, CAPTCHA, dan alur ML. | **`[Implemented — Dokumentasi]`** | `docs/business-rules.md`, `docs/PRD.md`, `docs/architecture.md`, `docs/api-contract.md` |
| **UI & API In-Memory Portal Aspirasi & Dashboard** | Halaman `/aspirasi/*` dan `/dashboard/*` beserta route handler prototipe (`/api/public/*` dan `/api/dashboard/*` berbasis store memori + validasi sesi & CSRF ke FastAPI). | **`[Frontend Prototype]`** | Frontend `src/app/(public)/*`, `src/app/dashboard/*`, `src/app/api/{public,dashboard}/*` |
| **Fase Lanjutan — Tahap 3/4 Data Model, Master Data, Aspirations Publik, ML, Workflow, Advocacy, Dashboard & Reports** | Migrasi data model (`fakultas`, `program_studi`, `lokasi_kejadian`, `profil_mahasiswa`, `super_admin`, penyesuaian `aspirasi`), CRUD master data oleh Ketua Komisi I (`koordinator` via `master.*.manage`), endpoint pengajuan 3 model + CAPTCHA + lampiran privat + pelacakan 2 faktor + riwayat `/my/aspirations` (Gelombang 4.1–4.3 `[Implemented]`); sedangkan `unit_tujuan` (`OPEN`), inferensi Linear SVM + TF-IDF + retry, workflow kasus & PIC, audiensi, bank isu, agregasi KPI, ekspor PDF/XLSX/CSV, dan migrasi frontend masih `[Planned]`. | **`[Sebagian Implemented — 4.1 s.d. 4.3]`** | `app/modules/master/*`, `app/modules/aspirations/*`, `alembic/versions/1a2b3c4d5e01`–`05`; modul `ml/`, `classification/`, `workflow/`, `advocacy/`, `dashboard/` menunggu gelombang berikutnya |

> [!NOTE]
> **Klarifikasi Penting:** Keberadaan 20 model ORM di `app/modules/*/models.py` dan tabel di MySQL **tidak** berarti seluruh modul bisnis sudah aktif. Saat ini baru **8 tabel** yang aktif dipakai oleh kode aplikasi (`pengguna`, `profil_pengurus`, `sesi_pengguna`, `riwayat_refresh_token`, `roles`, `permissions`, `role_permissions`, dan `kategori` pada `GET /api/v1/meta/categories` & seeder), sedangkan **12 tabel bisnis lainnya belum dipakai oleh endpoint maupun service apa pun**.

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

### 5.3 Pengajuan Aspirasi Publik, Master Data, Lampiran, dan Pelacakan Tiket (`Backend: [Sebagian — Hanya /meta/categories Implemented]` · `Frontend: [Frontend Prototype]`)
*(Rincian aturan bisnis dan tabel field lengkap merujuk pada [docs/business-rules.md](./business-rules.md).)*

- **FR-ASP-01 (`Backend: [Implemented]` · `Frontend: [Planned — Phase 8.3]`):** Mahasiswa dapat mengirim aspirasi dalam **3 model pengiriman (`DECIDED`)**: (1) **Anonim** (UI hanya menampilkan Email & WhatsApp yang keduanya **opsional**; bila diisi format email tetap `nim@student.ums.ac.id`), (2) **Non-Anonim Tanpa Login** (seluruh identitas & kontak — Nama, NIM, Email `nim@student.ums.ac.id`, WhatsApp, Fakultas, Program Studi — bersifat **opsional** dan divalidasi format bila diisi), dan (3) **Non-Anonim Dengan Login** (auto-fill identitas dari data pendaftaran akun). Mahasiswa hanya mengisi **Judul** (wajib), **Isi** (wajib), **Tempat Kejadian** (opsional 3 pilihan: lokasi terdaftar / lokasi lainnya / tidak ada lokasi), **Tanggal Kejadian** (opsional — bila kosong mengacu waktu masuk aduan), verifikasi **CAPTCHA (Cloudflare Turnstile)** wajib, dan opsional **lampiran bukti** (JPG, JPEG, PNG, WEBP, PDF maks. `5 MB` dengan validasi *magic bytes* dan penyimpanan privat di luar webroot). Mahasiswa **tidak** memilih kategori maupun Unit Tujuan secara manual.
  - *Catatan Kesenjangan Prototipe Aktual:* UI `/aspirasi/kirim` dan route prototipe Next.js `POST /api/public/aspirations` masih berupa template yang memakai `categoryIndex`, `campusIndex`, belum memiliki 3 pilihan lokasi gedung/lantai, belum memiliki CAPTCHA, serta belum mengirim file biner maupun `email`/`whatsapp`.
- **FR-ASP-02 (`Backend: [Planned]` · `Frontend: [Frontend Prototype]`):**
  - Untuk pengiriman **tanpa login**, pelacakan wajib menggunakan **2 faktor (`DECIDED`)**: **Nomor Tiket + Kode Akses Rahasia** (disimpan hash di DB, ditampilkan 1x saat submit berhasil, tidak pernah dipublikasikan/log, dibatasi percobaan gagal, dan **berlaku hingga 30 hari setelah aspirasi selesai**).
  - Untuk pengiriman **dengan login**, riwayat aspirasi (baik non-anonim maupun anonim milik sendiri) tersimpan permanen pada akun mahasiswa (`GET /api/v1/my/aspirations` `[Planned]`).
  - Route prototipe Next.js `GET /api/public/aspirations/[ticket]` saat ini baru membaca store in-memory 1 faktor tanpa kode akses maupun timeline DB.
- **FR-ASP-03 (`Backend: [Implemented]` · `Frontend: [Planned — Phase 8.3]`):** Publikasi aduan (`/aspirasi/progres`) hanya menampilkan aspirasi yang disetujui untuk publikasi (**`is_publik = true`**, default **`false`**) dengan filter publik aman (`search`, `status`, `category_id`, `year`) dan berfokus menampilkan **tindakan yang telah dilakukan Komisi I sebagai *workflow tracking*** tanpa identitas, email, WhatsApp, kode akses, Unit Tujuan internal, maupun informasi rahasia, serta ringkasan statistik agregat publik (`/aspirasi/statistik`) bebas PII.
- **FR-ASP-04 (`Backend: [Planned]` · `Frontend: [Planned]`):** Pemilik aspirasi dapat mengisi survei kepuasan (skor bintang `1..5` + ulasan opsional) **maksimal 1 kali** setelah kasus berstatus `Selesai`, diverifikasi melalui sesi akun (`pelapor_id == user.id`) untuk pengguna login atau kombinasi **Nomor Tiket + Kode Akses Rahasia** (dalam 30 hari pasca-`Selesai`) untuk pelapor tanpa login.
- **FR-ASP-05 (`Backend: [Implemented]` · `Frontend: [Planned]`):**
  - Endpoint metadata baca publik (`GET /api/v1/meta/categories`, `GET /api/v1/meta/faculties`, `GET /api/v1/meta/study-programs`, `GET /api/v1/meta/locations`) dan endpoint CRUD master data formulir (`/api/v1/admin/meta/{faculties,study-programs,locations,categories,target-units}`) dikelola oleh **Ketua Komisi I (`koordinator`)** berbasis permission granular (`master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage`, `master.unit_tujuan.manage`), dengan proteksi agar data yang direferensikan tidak terhapus permanen (`409 MASTER_DATA_IN_USE`). Master `kampus` dihapus; daftar `unit_tujuan` tersedia khusus internal terautentikasi melalui `GET /api/v1/dashboard/meta/target-units` yang selaras dengan model ML.

### 5.4 Klasifikasi Linear SVM + TF-IDF dan Human-in-the-Loop (`Backend: [Implemented]`)
- **FR-ML-01 (`Backend: [Implemented]` · `Frontend: N/A`):** Setiap pengajuan aspirasi baru memicu inferensi model **Linear SVM + TF-IDF** (`app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib`: `TfidfVectorizer` + `MultiOutputClassifier(CalibratedClassifierCV(LinearSVC, method='sigmoid'))`) untuk menghasilkan tepat **3 rekomendasi**: Kategori (9 kelas), Urgensi (`Rendah`/`Sedang`/`Tinggi`/`Kritis`), dan Unit Tujuan (13 kelas), beserta probabilitas terkalibrasi (`prob_kategori`, `prob_urgensi`, `prob_unit_tujuan`) untuk kebutuhan audit/dashboard internal (bukan skor `decision_function` mentah, dan tidak dibuka ke publik).
- **FR-ML-02 (`Backend: [Implemented]` · `Frontend: N/A`):** Hasil prediksi awal model disimpan terpisah dan bersifat *immutable* di tabel `prediksi_ml` dengan status awal `pending` (koreksi petugas tidak pernah menghapus prediksi awal).
- **FR-ML-03 (`Backend: [Implemented]` · `Frontend: N/A`):** Kegagalan layanan atau ketiadaan artefak model `.joblib` **tidak boleh menggagalkan** penerimaan aspirasi mahasiswa (*graceful degradation*: aspirasi tetap tersimpan dengan `kategori_id = NULL`, `status_inferensi = 'gagal'`, **tanpa mengarang hasil fallback**, dan menyediakan mekanisme pemrosesan ulang/*retry* `POST /api/v1/dashboard/aspirations/{id}/reclassify` serta klasifikasi manual pengurus).
- **FR-ML-04 (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat menyetujui (`approved`) atau mengoreksi (`corrected`) kategori, urgensi, dan unit tujuan. Setiap keputusan wajib mencatat snapshot nilai awal vs nilai final dan catatan audit ke `riwayat_validasi_klasifikasi`. *(Di frontend, aksi `validate_classification` masih memutasi data demo *in-memory*.)*

### 5.5 Verifikasi Intake, Manajemen Kasus, Workflow, dan SLA (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`)
- **FR-WF-01 (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat meninjau antrean intake aspirasi masuk dengan filter multi-dimensi (`status_verifikasi`, `status`, `urgensi`, `kategori_id`, `unit_tujuan`, `date_from`/`date_to`, `is_publik`), kemudian mengambil keputusan verifikasi: `accept` (Diterima Non-Kasus), `request_info` (Butuh Info Tambahan), `reopen_verification`, atau `reject` (Ditolak, wajib alasan minimal 10 karakter).
- **FR-WF-02 (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat mencatat aspirasi secara manual langsung dari dashboard (`POST /api/v1/dashboard/aspirations`) dengan inferensi ML *post-commit* serta mempromosikan aspirasi terverifikasi menjadi Kasus Operasional dengan menerbitkan `nomor_kasus`, menetapkan tenggat SLA, dan memilih PIC.
- **FR-WF-03 (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`):** Penanganan kasus mendukung siklus status operasional (`Ditinjau`, `Ditindaklanjuti` / *Diadvokasikan*, `Menunggu Tanggapan` / *Menunggu Unit*, `Selesai` / *Ditutup* + *re-open* koordinator), filter kasus (`unit_tujuan`, `sla_from`/`sla_to`, `overdue`), pencatatan linimasa publik vs internal (`riwayat_status.tampil_publik`) & timeline aktivitas tergabung, eskalasi ke unit/pimpinan, serta penguncian BOLA PIC pada daftar dan detail kasus. *(Ringkasan agregasi `dashboard` telah tersedia pada `GET /api/v1/dashboard/summary`.)*
- **FR-WF-04 (`Backend: [Implemented]` · `Frontend: [Planned]`):** Unduhan lampiran bukti biner pada dashboard (`GET /api/v1/dashboard/attachments/{attachment_id}/download`) hanya dapat dilakukan melalui endpoint terautentikasi dengan validasi hak akses koordinator atau PIC pemilik kasus terpromosi (`BOLA`), serta pencegahan *path traversal* *(belum tersedia pada route prototipe frontend)*.

### 5.6 Manajemen Tim, Penugasan PIC, dan Kinerja Anggota (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`)
- **FR-TEAM-01 (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat menetapkan dan mengalihkan PIC kasus (`riwayat_penugasan`), dengan validasi pengurus aktif (`anggota`/`koordinator`), beban aktif vs `kapasitas_maksimal`, dan peringatan non-blocking bila anggota berstatus `cuti_sidang` atau `padat`.
- **FR-TEAM-02 (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I dapat memantau direktori tim dan statistik kinerja per anggota per periode (`GET /api/v1/dashboard/team`: jumlah kasus aktif, selesai, prioritas tinggi, SLA breach, rata-rata waktu respons, rata-rata durasi selesai, utilisasi kapasitas) tanpa pemeringkatan subjektif.

### 5.7 Advokasi, Audiensi, Bank Isu, Pemetaan Isu, dan Agenda Parlemen (`Backend: [Implemented — Portal Internal]` · `Frontend: [Frontend Prototype]`)
- **FR-ADV-01 (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I (`advocacy.manage`) dapat mencatat, mencari, memfilter, dan menelusuri log audiensi kampus (`audiensi` via `/api/v1/dashboard/audiences*`) yang tertaut secara referensial ke satu atau lebih aspirasi (`audiensi_aspirasi` bebas PII & sensor kasus rahasia), memvalidasi 13 unit resmi UMS dan pimpinan aktif Komisi I, serta memperbarui status/hasil atau mengarsipkan audiensi.
- **FR-ADV-02 (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`):** Ketua Komisi I (`advocacy.manage`) dapat mengelola Bank Isu & Rekomendasi strategis (`rekomendasi_isu` via `/api/v1/dashboard/issues*` dengan keunikan kode `409 DUPLICATE_ISSUE_CODE`, kategori aktif, dan 13 unit resmi UMS) serta melihat analisis Pemetaan Isu agregat (`GET /api/v1/dashboard/issues/mapping` memakai ulang query `ReportsRepository` bebas PII tanpa membocorkan identitas/kontak/narasi rahasia).
- **FR-ADV-03 (`Backend: [Implemented — Dashboard Internal]` · `Frontend: [Frontend Prototype]`):** Pengelolaan agenda parlemen dinamis (`agenda_parlemen` via `/api/v1/dashboard/agendas*`) dengan validasi waktu terformat WIB dan filter periode UTC yang langsung tercermin di `GET /api/v1/dashboard/summary` (`agenda_mendatang`) serta laporan `aktivitas-advokasi`. *(Publikasi non-aspirasi `/api/v1/agendas` publik tetap berada di backlog opsional `OPEN-05`.)*

### 5.8 Dashboard Analitik dan Ekspor Laporan (`Backend: [Sebagian Implemented]` · `Frontend: [Frontend Prototype]`)
- **FR-DASH-01 (`Backend: [Implemented — Phase 8.6.4]` · `Frontend: [Implemented]`):** Menyediakan ringkasan terpadu KPI Dashboard Ketua Komisi I (`GET /api/v1/dashboard/summary`) dengan filter periode UTC (`all`, `YYYY`, `YYYY-MM`), `date_from`/`date_to` (kombinasi `period != all` + `date_from`/`date_to` ditolak `400 INVALID_FILTER_COMBINATION`), filter dimensi (`kategori_id`, `urgensi`, `unit_tujuan`, `status`), dan rentang tren grafik (`6`/`12`/`18` bulan), termasuk alert kendala aktif, alur status 5 tahap, tren volume bulanan, distribusi isu, top-5 pusat perhatian kasus, rekap validasi ML + kesiapan runtime (`ml_readiness`) + distribusi & pratinjau prediksi/validasi ML aktual, utilisasi tim, feed aktivitas terbaru, dan agenda mendatang.
- **FR-REP-01 (`Backend: [Implemented]` · `Frontend: [Frontend Prototype]`):** Menyediakan pratinjau analytics & tabel terpaginasi terpadu (`GET /api/v1/dashboard/reports/{report_type}/preview`, `AnalyticsCore` + `ResolvedReportContext`) dan ekspor asinkron file privat **PDF (`fpdf2`)**, **XLSX (`openpyxl write_only=True`)**, serta **CSV** (`POST /api/v1/dashboard/reports/{report_type}/export`) untuk 5 jenis laporan kelembagaan (`rekap-aspirasi`, `rekap-kasus`, `kinerja-sla`, `pemetaan-isu`, `aktivitas-advokasi`) dengan 7 preset periode (`all`, `7d`, `30d`, `90d`, `this_month`, `this_year`, `custom`) + periode kalender UTC, 2 mode privasi (`standar-kelembagaan` vs `audit-internal`), batas eksplisit `MAX_ROWS`, sanitasi PDF Unicode, mitigasi CSV Formula Injection, unduhan privat TTL 24 jam (`410 REPORT_EXPORT_EXPIRED`), dan audit tak dapat diubah di `riwayat_ekspor`.

---

## 6. Aturan Bisnis

### 6.1 Siklus Pengajuan, Verifikasi, dan Penanganan Kasus (`Backend: [Planned]`)

```mermaid
flowchart TD
    A["Mahasiswa Mengirim Aspirasi (3 Model Identitas, Tanpa Pilih Kategori)"] --> B["Verifikasi CAPTCHA Turnstile, Validasi Input & Sanitasi Lampiran"]
    B --> C["Simpan Aspirasi (kategori_id NULL, is_publik = false) + Terbitkan Tiket Unik"]
    C --> D["Inferensi Linear SVM + TF-IDF (Graceful Degradation bila Gagal)"]
    D --> E["Simpan Prediksi Awal di prediksi_ml (status_validasi = pending) atau Antre Retry"]
    E --> F["Tiket (+ Kode Akses Rahasia untuk Non-Login, Aktif Selesai + 30 Hari)"]
    E --> G["Antrean Verifikasi Ketua Komisi I"]

    G --> H{"Validasi Rekomendasi ML (HITL)"}
    H -- "Setujui" --> I["Catat Keputusan approved"]
    H -- "Koreksi" --> J["Catat Keputusan corrected + Audit Diff"]

    I --> K{"Keputusan Verifikasi Intake & Kelayakan is_publik"}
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
    R --> S["Pembaruan Pelacakan & Portal Publik (Hanya jika is_publik = true, Tanpa PII)"]
    S --> T["Survei Kepuasan Terverifikasi (Sesi Login atau Tiket + Kode Akses <= 30 Hari)"]
```

*(Diagram alur & state machine di atas sudah diimplementasikan pada modul `aspirations`, `classification`, `workflow`, dan `dashboard`.)*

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
- Pada pengajuan aspirasi publik, **mahasiswa tidak memilih kategori secara manual (`DECIDED`)**; kategori ditetapkan melalui klasifikasi Machine Learning dan/atau verifikasi Ketua Komisi I (`aspirasi.kategori_id` bersifat `NULLABLE`).
- Seeder default ([app/models/seed.py](../app/models/seed.py)) dan migrasi [1a2b3c4d5e07](../alembic/versions/1a2b3c4d5e07_sync_ml_categories_and_calibrated_probs.py) menyelaraskan master `kategori` aktif dengan **9 kategori final eksperimen**: `AIK, Pesantren, & Perkaderan`, `Akademik & Pembelajaran`, `Fasilitas & Infrastruktur Kampus`, `Kekerasan, Perundungan, & Diskriminasi`, `Kemahasiswaan, Beasiswa, & Talenta`, `Keuangan & Biaya Pendidikan`, `Riset, Pengabdian (KKN), & Publikasi`, `Teknologi Informasi & Jaringan`, dan `Urusan Internasional & Kemitraan` (6 kategori seed awal dinonaktifkan non-destruktif).
- Master kategori dikelola oleh **Ketua Komisi I (`koordinator` · `master.kategori.manage`)**.

### 6.4 Nomor Tiket dan Kode Akses Pelacakan
- **Keunikan & Arsip (`DECIDED`):** Setiap aspirasi memiliki `kode_pelacakan` unik (`uq_aspirasi_tiket`, `VARCHAR(30)`) yang dipertahankan sebagai referensi arsip dan tidak dihapus sampai maupun setelah aspirasi selesai.
- **Format & Pembentukan (`PROPOSED`):** Format `ASP-UMS-YYYY-NNNN` (contoh fiktif: `ASP-UMS-2026-0001`) beserta mekanisme pembangkitannya berstatus **`PROPOSED`** hingga ditetapkan secara resmi. *(Dump `skripsi` historis memakai contoh `TRK-2026-0001`.)*
- **Kode Akses Rahasia Non-Login (`DECIDED`):** Pengiriman tanpa login menerima kode akses rahasia (disimpan dalam bentuk hash, tidak pernah dipublikasikan/log, rate limited, aktif hingga **30 hari setelah `Selesai`**) sebagai faktor kedua bersama nomor tiket. Pengirim yang login memantau riwayat permanennya melalui akun.

### 6.5 Klasifikasi ML dan Validasi Manusia / HITL (`Backend: [Implemented]`)
- Pipeline **Linear SVM + TF-IDF** (`app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib`) menghasilkan 3 keluaran klasifikasi (`prediksi_kategori_id`, `prediksi_urgensi`, `prediksi_unit_tujuan`) disertai probabilitas terkalibrasi dari `CalibratedClassifierCV(LinearSVC, method='sigmoid')` (`prob_kategori`, `prob_urgensi`, `prob_unit_tujuan`) untuk keperluan internal/dashboard; nilai `decision_function` mentah dilarang ditampilkan sebagai persentase.
- Prediksi awal di `prediksi_ml` bersifat *immutable*; perubahan keputusan manusia hanya mengubah kolom final pada `aspirasi` serta menambah baris audit pada `riwayat_validasi_klasifikasi`.

### 6.6 Anonimitas, Visibilitas Publik (`is_publik`) & Retensi Privasi
*(Aturan detail merujuk pada [docs/business-rules.md](./business-rules.md) §3–§4 & §9.)*
- **Pemisahan `pelapor_id` dan `is_anonymous` (`DECIDED`):** Anonimitas tidak menghapus relasi akun bagi pengguna yang login (`pelapor_id` tetap terisi agar riwayat tersimpan di akunnya, tetapi identitas pribadi dilarang tampil ke petugas penanganan, API daftar/detail, ekspor, maupun dashboard).
- **Kontak Sukarela Mode Anonim (`DECIDED`):** Saat mode anonim aktif, UI hanya menampilkan **Email** (`nim@student.ums.ac.id`) dan **WhatsApp** yang keduanya bersifat **opsional**. Jika diisi sukarela, kontak hanya dapat diakses oleh **Ketua Komisi (`koordinator`) dan Anggota Komisi (`anggota` PIC kasus terkait)** untuk konfirmasi tindak lanjut dan dilarang bocor ke publik/daftar/ekspor/log.
- **Pengendali Publikasi `is_publik` (`DECIDED`):** Publikasi aduan pada halaman publik dikendalikan oleh **`is_publik`** (default **`false`**). Hanya aspirasi yang disetujui (`is_publik = true`) yang muncul di portal transparansi sebagai *workflow tracking* tindakan Komisi I (nol identitas, email, WhatsApp, kode akses, atau info rahasia). Kolom `alasan_pembatasan_publik` (`PROPOSED`) dapat mencatat alasan pembatasan publikasi.
- **Evaluasi `is_rahasia` (`PROPOSED`):** Kolom `is_rahasia` sudah ada di migrasi awal ORM, namun berstatus **`PROPOSED`** (bukan `DECIDED`) karena berpotensi tumpang tindih dengan `is_publik`; kebutuhan pembedaan internalnya akan difinalisasi pada Tahap 3.
- **Retensi `ip_pengirim_hash` & Standar Logging (`DECIDED`):** IP mentah tidak disimpan pada tabel `aspirasi`; `ip_pengirim_hash` (`HMAC-SHA256`, kolom target Tahap 3) memiliki retensi **30 hari** lalu di-null-kan otomatis, disertai standar redaksi log OWASP.
- **Mode Privasi Ekspor (`Backend: [Implemented]`):**
  - `standar-kelembagaan`: menyensor seluruh PII pelapor (`nama`, `nim`, `email`, `whatsapp`, `pelapor_id`), kontak, dan uraian sensitif (`is_rahasia = true`); laporan `pemetaan-isu` selalu memaksa mode ini di `ResolvedReportContext`.
  - `audit-internal`: hanya untuk pemegang permission `report.export` (`koordinator`); hanya menampilkan identitas baris `mode_identitas = 'teridentifikasi'`, **melarang** pembukaan identitas `anonim`, tetap menyensor narasi `is_rahasia = true`, membatasi unduhan file arsip hanya kepada pembuat ekspor (`pengguna_id`), dan mencatat setiap ekspor di `riwayat_ekspor`.

### 6.7 Hak Akses dan Kewenangan Anggota Komisi I
- Berdasarkan kebijakan RBAC pada `app/modules/rbac/policies.py` dan keputusan Phase 0, peran `anggota` **hanya** memiliki izin `aspiration.create`, `case.view_own`, dan `aspiration.update`.
- **Pembatasan Tegas:** Anggota Komisi I **tidak boleh**:
  1. Mengakses kasus milik anggota lain (`FORBIDDEN_CASE_OWNER`).
  2. Mengubah prioritas, menetapkan eskalasi, atau **menutup kasus menjadi `Selesai`** (`aspiration.resolve` khusus `koordinator`).
  3. Memvalidasi atau **mengoreksi hasil klasifikasi ML** (`classification.validate` khusus `koordinator`).
  4. Melihat daftar intake aspirasi sebelum dipromosikan, Live Board, analitik tim, atau mengekspor laporan.
- *Catatan Discrepancy:* Pada dump SQL historis `skripsi` (`riwayat_status` id `4`), tercatat baris historis di mana akun `anggota` mengubah status menjadi `Selesai`. Kebijakan resmi yang berlaku adalah aturan *least privilege* di `policies.py` (penutupan kasus khusus `koordinator`).

### 6.8 Definisi Matematis KPI dan SLA (`Backend: [Implemented — Dashboard Summary & Team]` · `Frontend: [Frontend Prototype]`)
Merujuk pada spesifikasi dashboard dan [requirement_api.md](../requirement_api.md) §6.3, perhitungan indikator berikut dijalankan langsung di SQL (`app/modules/dashboard/repository.py`) dan diseragamkan evaluasinya dalam zona waktu **UTC** (mendukung filter `period`: `all | YYYY | YYYY-MM` serta `date_from`/`date_to`, dengan penolakan `400 INVALID_FILTER_COMBINATION` jika digabung bersama `period != all`):
- **Total Aspirasi (Periode):** Jumlah aspirasi pada rentang `created_at` periode (intake atau kasus operasional sesuai widget).
- **Fast Response Time (Jam):** `AVG(TIMESTAMPDIFF(MINUTE, created_at, direspons_pertama_pada) / 60.0)` untuk kasus yang memiliki `direspons_pertama_pada`.
- **Resolution Rate (%):** `(COUNT(status = 'Selesai') / Total Periode) * 100%`.
- **Durasi Penyelesaian (Hari):** `AVG(TIMESTAMPDIFF(HOUR, created_at, selesai_pada) / 24.0)` untuk kasus berstatus `Selesai`.
- **SLA Breach:** Kasus dengan `(status != 'Selesai' AND NOW_UTC > tenggat_sla)` (*SLA Breach Aktif*) atau `(status = 'Selesai' AND selesai_pada > tenggat_sla)`.
- **Escalation Rate (%):** `(COUNT(dieskalasi = 1) / Total Periode) * 100%`.
- **Student Satisfaction:** `AVG(survei_kepuasan.skor_bintang)` jika `COUNT > 0`; jika belum ada responden, wajib mengembalikan status tidak tersedia (`"Belum Tersedia"`), dilarang mengarang skor default.
- **Utilisasi Beban Tim (%):** `MIN(100, ROUND(active_cases / kapasitas_maksimal * 100))` berdasarkan `profil_pengurus.kapasitas_maksimal`.

### 6.9 Survei Kepuasan dan Registrasi Mandiri
- **Survei Kepuasan (`[Planned]` — Masuk Cakupan Sistem):** Dapat diisi 1 kali per tiket berstatus `Selesai` (`UniqueConstraint` pada `survei_kepuasan.aspirasi_id` + `CHECK (skor_bintang BETWEEN 1 AND 5)`). Verifikasi kepemilikan (`DECIDED` — resolusi `OPEN-04`) dilakukan lewat sesi akun (`pelapor_id == user.id`) untuk pengguna login, atau verifikasi **Nomor Tiket + Kode Akses Rahasia** (dalam jendela 30 hari pasca-`Selesai`) untuk pelapor tanpa login.
- **Registrasi Mandiri (`[Planned — Pengembangan Lanjutan]`):** Pendaftaran akun dikelola terpusat oleh internal melalui kebijakan manajemen akun; endpoint registrasi mandiri mahasiswa belum masuk rilis utama saat ini.

---

## 7. Non-Functional Requirements (NFR)

| Kategori | Persyaratan | Status Aktual |
| :--- | :--- | :--- |
| **Security** | Password di-hash **Argon2id** (`pwdlib`); token akses/refresh hanya via cookie `HttpOnly` (`SameSite=Lax`/`Strict`/`None`); proteksi CSRF double-submit + validasi `Origin`/`Referer`; rotasi refresh token + deteksi reuse; rate limit 3 dimensi Redis Lua ZSET fail-closed `503`; validasi startup production fail-fast. | **`Backend: [Implemented]`** (pada fondasi, `/api/v1/auth*`, `/api/v1/users*`, `/api/v1/meta/categories`) · **`Frontend: [Implemented]`** (BFF proxy & `authGuard`) |
| **Security (Lanjutan)** | Verifikasi **CAPTCHA (Cloudflare Turnstile)** server-side, kode akses rahasia tersimpan hash (aktif 30 hari pasca-`Selesai`), validasi ekstensi & magic bytes file lampiran (`<= 5 MB`), penyimpanan file di luar webroot dengan UUID, unduhan terautentikasi + BOLA check, `ip_pengirim_hash` (`HMAC-SHA256`, retensi 30 hari), kewajiban `REDIS_URL` di production (`PROPOSED`), dan sanitasi CSV formula injection (`=`, `+`, `-`, `@`). | **`Backend: [Planned]`** · **`Frontend: [Frontend Prototype]`** (sebagian logika ekspor CSV & BOLA kasus di route prototipe Next.js) |
| **Performance** | Koneksi pool MySQL async SQLAlchemy 2.x (`pool_size=20`, `max_overflow=30`), composite indexes pada `aspirasi`, `riwayat_status`, `riwayat_penugasan`, `prediksi_ml`, `sesi_pengguna`, `riwayat_refresh_token`. | **`Backend: [Implemented]`** (skema DB & konfigurasi pool) |
| **Performance (Lanjutan)** | Paginasi server-side `<= 100` pada seluruh endpoint list bisnis, agregasi KPI langsung di SQL, pemuatan artefak Linear SVM sekali saat startup (`lifespan`), batas baris PDF. | **`Backend: [Implemented]`** (di `GET /api/v1/users` & baca master `GET /api/v1/meta/categories`) · **`Backend: [Planned]`** (seluruh modul bisnis & ML) |
| **Reliability** | Transaksi ACID SQLAlchemy 2.x dengan rollback otomatis (`get_db`), graceful shutdown engine & Redis client, health check real DB query dengan timeout `3.0` detik. | **`Backend: [Implemented]`** |
| **Reliability (Lanjutan)** | *Graceful degradation* jika inferensi ML gagal saat submit aspirasi (`kategori_id = NULL`, `status_inferensi = 'gagal'`, tersedia mekanisme retry tanpa fallback karangan). | **`Backend: [Planned]`** |
| **Usability** | Pesan error ramah dalam Bahasa Indonesia yang konsisten dengan kontrak `{ error, code, details }` (kecuali format readiness `unhealthy` khusus `/health` DB down), informasi waktu pada UI dikonversi ke zona waktu lokal (WIB) sedangkan penyimpanan & API menggunakan UTC. | **`Backend: [Implemented]`** (`/auth/*`, `/users*`, `/meta/categories`) · **`Backend: [Planned]`** (modul bisnis lainnya) |
| **Auditability** | Logging HTTP JSON terstruktur dengan `X-Request-ID`, `user_id`, latensi ms, dan redaksi rahasia otomatis (`SensitiveDataFilter` — diperluas di Tahap 4 untuk `kode_akses`, `captcha_token`, kontak, dan standar privasi IP). Jejak audit DB untuk `riwayat_status`, `riwayat_penugasan`, `riwayat_validasi_klasifikasi`, dan `riwayat_ekspor`. | **`Backend: [Implemented]`** (logging & skema DB) · **`Backend: [Planned]`** (perluasan redaksi & audit trail modul bisnis) |
| **Privacy** | Redaksi atribut password/token di `__repr__` ORM dan log JSON; pemisahan `pelapor_id` vs `is_anonymous`, kendali publikasi `is_publik` (default `false`), retensi `ip_pengirim_hash` 30 hari, serta penyensoran pada publikasi publik dan ekspor mode standar. | **`Backend: [Implemented]`** (log/ORM `__repr__`) · **`Backend: [Planned]`** (pelacakan publik, publikasi & ekspor backend) |

---

## 8. Keputusan Terbuka dan Acceptance Criteria

### 8.1 Status Keputusan Terbuka (Diperbarui Phase 2.2.0)

*(Katalog lengkap item `DECIDED` / `PROPOSED` / `OPEN` tersedia pada [docs/business-rules.md](./business-rules.md) §11.)*

| ID | Topik | Status Terbaru | Keterangan & Tindak Lanjut |
| :--- | :--- | :---: | :--- |
| **OPEN-01** | **Pemegang Kewenangan `user.manage` & Ruang Lingkup `super_admin`** | **`DECIDED` (Master Data ke Ketua Komisi I) · `OPEN` (Rincian tugas tambahan `super_admin`)** | `user.manage` terpetakan kepada peran **`super_admin`** (terpisah dari operasional Komisi I), sedangkan pengelolaan 4 master data formulir (`fakultas`, `program_studi`, `lokasi_kejadian`, `kategori`) menjadi tanggung jawab **Ketua Komisi I (`koordinator`)** melalui permission granular `master.*.manage`. Rincian kewenangan tambahan `super_admin` di luar `user.manage` tetap berstatus **`OPEN`**. |
| **OPEN-02** | **Daftar Final Kategori, Unit Tujuan & Dataset Training Linear SVM** | **`RESOLVED (MVP — Korpus Sintetis)`** | 9 kategori (`1a2b3c4d5e07`), 4 urgensi, dan 13 unit tujuan kanonis (`1a2b3c4d5e09`) telah aktif beserta pipeline `pipeline_aspirasi_ums.joblib`. Korpus saat ini (`1.800` baris `synthetic_llm_assisted`, `is_verified=False`) digunakan terbatas untuk pengembangan/pengujian/demo MVP; pengumpulan & verifikasi data riil mahasiswa (`is_verified=True`) dilakukan pasca-MVP. |
| **OPEN-03** | **Standarisasi Success Response Envelope Modul Baru** | **`RESOLVED (DECIDED)`** | Seluruh endpoint aktif (`/health`, `/auth/*`, `/users*`, `/meta/categories`) dan endpoint baru Fase 2–4 menggunakan **payload domain langsung `snake_case`** (konsisten dengan endpoint aktif & frontend), bukan wrapper generik `ApiResponse`. |
| **OPEN-04** | **Mekanisme Anti-Spam Survei Kepuasan** | **`RESOLVED (DECIDED)`** | Verifikasi kepemilikan survei pasca-`Selesai` menggunakan sesi akun (`pelapor_id == user.id`) untuk pengguna login atau kombinasi **Nomor Tiket + Kode Akses Rahasia** (dalam 30 hari pasca-`Selesai`) untuk pelapor tanpa login. |
| **OPEN-05** | **Cakupan Backend Portal Non-Aspirasi** | **`RESOLVED (Backlog Opsional)`** | Halaman kelembagaan non-aspirasi (`/agenda`, `/profil`, `/dokumen`, `/publikasi`, `/kontak`) tetap di luar cakupan inti Phase 2 dan masuk backlog opsional pasca modul advokasi & ML selesai. |
| **OPEN-06** | **Kebijakan Pemulihan / Kirim Ulang Kode Akses** | **`OPEN`** | Opsional di fase lanjut: apakah pelapor tanpa login yang menyertakan email dapat meminta kirim ulang kode akses baru sebelum 30 hari pasca-`Selesai`. |

### 8.2 Kriteria Penerimaan (*Acceptance Criteria*)

| Tahap | Kriteria Penerimaan Terukur | Status |
| :--- | :--- | :--- |
| **Tahap 1 — Fondasi, Auth, RBAC, Stabilisasi & Kategori (`Foundation`–`Phase 2.1`)** | Aplikasi startup aman, health check probing MySQL UTC, login/refresh/me/logout cookie `HttpOnly`, rotasi refresh token + reuse detection, CSRF protection, RBAC live DB, rate limiter Redis 3 dimensi fail-closed `503`, User Management API, `GET /api/v1/meta/categories`, nol circular import (`app/models/registry.py`), dan infrastruktur pytest terisolasi terverifikasi **`66/66 PASSED`** (`0` mutasi DB dev; uji runtime kombinasi Bearer + cookie valid & startup production dengan `REDIS_URL` kosong masih `Needs Verification`). | **`[Implemented]`** |
| **Tahap 2 — Data Model Master & Aspirasi, CRUD Master Data Ketua Komisi I, Intake Publik, Pelacakan 2 Faktor & Integrasi ML** | Migrasi data model (`fakultas`, `program_studi`, `lokasi_kejadian`, `unit_tujuan`, `profil_mahasiswa`, `super_admin`, `aspirasi`), CRUD 5 master data oleh Ketua Komisi I (`koordinator` via `master.*.manage`), 3 model pengiriman (tanpa pilihan kategori mahasiswa, auto-fill login, email `nim@student.ums.ac.id`, 3 pilihan lokasi, `tanggal_kejadian` opsional, CAPTCHA Cloudflare Turnstile, upload lampiran privat ≤ 5 MB magic bytes), pelacakan 2 faktor (Tiket + Kode Akses hash aktif `Selesai + 30 hari`) & riwayat permanen pengguna login, publikasi `is_publik = true` khusus *workflow tracking*, serta pipeline Linear SVM + TF-IDF (3 output terkalibrasi + *graceful degradation* + retry `reclassify` + validasi HITL) | **`[Implemented — MVP]`** |
| **Tahap 3 — Kasus, Workflow, Penugasan & Unduhan Lampiran** | Pencatatan manual dashboard (`POST /api/v1/dashboard/aspirations`), filter intake & kasus (`unit_tujuan`, tanggal, SLA, `overdue`), promosi kasus menghasilkan `nomor_kasus` dan `tenggat_sla`, seluruh transisi status divalidasi state machine, `anggota` terkunci ketat pada kasus yang ditugaskan kepadanya (`403 FORBIDDEN_CASE_OWNER` untuk non-PIC) dan ditolak bila mencoba menutup kasus atau mengubah prioritas/eskalasi, riwayat status/penugasan (`timeline[]`) & unduhan lampiran privat terautentikasi (`GET /api/v1/dashboard/attachments/{attachment_id}/download` + anti-traversal) berjalan penuh *(kecuali `GET /api/v1/dashboard/team` yang berada di modul `dashboard` Tahap 4)*. | **`[Implemented]`** |
| **Tahap 4 — Dashboard Analitik, Reporting, Advokasi & Survei (`[Sebagian Implemented — Dashboard, Reporting & Advocacy Aktif]`)** | Seluruh KPI dashboard & tim dihitung via query SQL (`GET /api/v1/dashboard/summary`, `/team`), modul Reporting & Analytics (`GET /api/v1/dashboard/reports/{report_type}/preview`, `POST .../export`, `/history`, `/{id}/download`), serta seluruh modul Advokasi (`GET/POST/PATCH/DELETE /api/v1/dashboard/audiences*`, `/issues*` + `/issues/mapping`, `/agendas*` di balik `advocacy.manage` + CSRF) telah **`[Implemented]`**; sementara endpoint publik `/api/v1/agendas*` (`OPEN-05`) serta survei kepuasan pasca-`Selesai` tetap `[Planned]`. | **`[Sebagian Implemented]`** |

---

## 9. Cakupan Organisasi MVP & Roadmap Ekspansi Struktural DPM UMS

### 9.1 Cakupan Operasional MVP Saat Ini (Komisi I & Global Admin)
- **Komisi Operasional Aktif:** Hanya **Komisi I (Advokasi dan Pengawasan)**.
- **Peran Terbatas di Runtime MVP:**
  - `koordinator` (**Ketua Komisi I**): memegang seluruh hak operasional Komisi I, manajemen beban/penugasan anggota Komisi I, HITL ML, advokasi, laporan, dan master data formulir (`master.*.manage`), **tanpa** `user.manage`.
  - `anggota` (**Anggota Komisi I**): membaca dan memperbarui progres kasus yang secara eksplisit ditugaskan kepadanya (*object-level ownership* `CASE_VIEW_OWN` + `ASPIRATION_UPDATE`).
  - `super_admin` (**Admin Super**): mengelola akun pengguna global (`user.manage` pada `/api/v1/users*`), terpisah dari operasional Komisi I dan master data formulir; hanya dapat melihat akun pribadinya sendiri di `/dashboard/akun` untuk identifikasi sesi dan logout.
  - `mahasiswa` / Publik: mengirim aspirasi (anonim atau non-anonim dengan kontak opsional), melacak 2 faktor, mengisi survei kepuasan, dan melihat riwayat pribadi.
- **Guard Lintas Batas MVP:** Layanan backend (`WorkflowService._resolve_valid_pic`, `AdvocacyService._resolve_valid_pimpinan`, `DashboardRepository.get_active_commission_staff`, `is_commission_in_mvp_scope`) membatasi staf operasional dan penugasan hanya pada lingkup Komisi I serta mencatat `aspirasi.komisi_pengawal`.

### 9.2 Roadmap Ekspansi Pasca-MVP (Belum Diaktifkan di MVP Sekarang)
Arsitektur database dan RBAC tetap mempertahankan hook perluasan tanpa perlu membangun ulang sistem agar di fase pasca-MVP dapat diperluas bertahap kepada seluruh struktur DPM UMS:
1. **Ketua DPM & Sekretaris Jenderal DPM:** Role pimpinan & kesekretariatan dengan pandangan agregat eksekutif/persidangan dan administrasi kelembagaan sesuai mandat.
2. **Komisi II (Pendanaan), Komisi III (Perundang-undangan), dan Komisi IV (Eksternal):** Penambahan ruang kerja, halaman khusus, serta pembatasan akses per komisi berbasis atribut `ProfilPengurus.komisi`, `Aspirasi.komisi_pengawal`, dan tabel RBAC dinamis (`roles`, `permissions`, `role_permissions`).
3. **Pemilahan Kewenangan & Isolasi Query Lintas-Komisi:** Query daftar, penugasan, dan laporan akan difilter berdasarkan ruang lingkup komisi/jabatan masing-masing aktor setelah fase multi-komisi disetujui resmi.
