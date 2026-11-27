# DOKUMEN PERENCANAAN BACKEND & ANALISIS SISTEM
## Sistem Manajemen Aspirasi Mahasiswa — Dewan Perwakilan Mahasiswa (DPM) UMS

> [!IMPORTANT]
> **Status Dokumen:** Tahap Perencanaan & Analisis Sistem (**Read-Only Blueprint**). Belum ada kode backend, migrasi database, perubahan skema, maupun modifikasi frontend yang diterapkan. Dokumen ini menjadi acuan resmi sebelum implementasi dimulai setelah seluruh keputusan terbuka disetujui.

### Konvensi Klasifikasi Informasi dalam Dokumen
Untuk menjaga ketepatan analisis dan mencegah asumsi tersamar sebagai fakta, setiap poin penting ditandai secara eksplisit:
- **[Fakta Repo]**: Ditemukan langsung pada source code frontend/route handler repository saat ini.
- **[Fakta DB]**: Ditemukan langsung pada dump MySQL `skripsi` yang dilampirkan.
- **[Kebutuhan UI]**: Kebutuhan data/aksi yang muncul dari tampilan dan interaksi UI aktual.
- **[Rekomendasi Teknis]**: Usulan desain arsitektur, skema, atau API untuk implementasi backend.
- **[Perlu Konfirmasi]**: Asumsi, perbedaan antara DB dan UI, atau aturan bisnis yang membutuhkan keputusan final pengguna sebelum implementasi.

---

## 1. Project Overview

**Sistem Manajemen Aspirasi Mahasiswa DPM UMS** adalah platform web kelembagaan yang menggabungkan:
1. **Portal Publik Kelembagaan DPM UMS**: penyampaian aspirasi mahasiswa (anonim maupun teridentifikasi), pelacakan tiket publik, transparansi progres/statistik aspirasi, profil lembaga, keanggotaan, agenda parlemen, produk hukum, kinerja, dokumen, publikasi berita, dan kontak.
2. **Dashboard Internal Komisi I (Advokasi & Pengawasan)**: pusat verifikasi aspirasi masuk, validasi rekomendasi klasifikasi Machine Learning berbasis **Human-in-the-Loop (Linear SVM + TF-IDF)**, manajemen kasus operasional, penugasan anggota komisi, pemantauan SLA & kinerja tim, pencatatan audiensi kampus, bank isu/rekomendasi strategis, serta ekspor laporan resmi (PDF/XLSX/CSV).

### Tujuan Perencanaan Backend
- Menggantikan penyimpanan simulasi in-memory (`globalThis.__dpmCoordinatorStore`) dan autentikasi demo dengan backend persisten terhubung ke database MySQL `skripsi`.
- Menyelaraskan struktur database MySQL yang sudah ada dengan kebutuhan UI aktual tanpa membuat tabel/endpoint redundan.
- Mengintegrasikan model **Linear SVM + TF-IDF** untuk menghasilkan 3 rekomendasi awal (*Kategori*, *Prioritas*, *Unit Tujuan*) tanpa skor probabilitas/confidence yang tidak didukung model, sekaligus mencatat jejak validasi/koreksi pengurus.
- Menegakkan otorisasi berbasis role (*Role-Based Access Control* + *Object-Level Ownership*) secara ketat di sisi server.

---

## 2. Hasil Audit Repository

### 2.1 Stack Teknologi & Konfigurasi Saat Ini **[Fakta Repo]**
| Aspek | Kondisi Aktual di Repository | Referensi File |
|---|---|---|
| Framework Frontend | Next.js `16.3.6` (App Router + Turbopack) + React `19.2.8` + React Compiler | [package.json](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/package.json), [next.config.ts](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/next.config.ts) |
| Styling & Animasi | Tailwind CSS `v4` (`@tailwindcss/postcss`), `lucide-react@^1.81.0`, `motion@^14.14.0` | [package.json](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/package.json), [globals.css](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/globals.css) |
| Bahasa & Kualitas | TypeScript `v5`, ESLint `v9` (`eslint-config-next`) | [package.json](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/package.json) |
| Konfigurasi API & Env | Sudah terisolasi di `publicEnv`/`apiUrl`/`API_ENDPOINTS` (mendukung `NEXT_PUBLIC_API_BASE_URL`) dan `serverEnv` (`INTERNAL_API_BASE_URL`, `DATABASE_URL`, `DPM_SESSION_SECRET`) | [env.ts](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/config/env.ts), [serverEnv.ts](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/config/serverEnv.ts), [.env.example](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/.env.example) |
| Autentikasi Sementara | Cookie `HttpOnly` bertanda tangan HMAC-SHA256 (`dpm_ums_session`), divalidasi via `authGuard.ts`; kredensial demo dibaca dari env server (`ENABLE_DEMO_AUTH`) | [authGuard.ts](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/server/authGuard.ts), [login/route.ts](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/api/auth/login/route.ts) |
| Penyimpanan Data Saat Ini | In-memory singleton `globalThis.__dpmCoordinatorStore` (hilang saat server restart) + file data statis TypeScript untuk portal publik | [repository.ts](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/server/repository.ts), `src/features/landing/data/*` |
| State Management | React Context (`AuthContext`, `LanguageContext` untuk i18n ID/EN publik) + React local state (`useState`/`useEffect` fetch per halaman). Tidak memakai Redux/Zustand/React Query. | [AuthContext.tsx](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/store/AuthContext.tsx), [LanguageContext.tsx](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/i18n/LanguageContext.tsx) |
| Generator Dokumen | Generator murni TypeScript tanpa dependency eksternal (`pdfGenerator.ts`, `xlsxGenerator.ts`, CSV RFC 4180 + sanitasi formula injection) | [reportExporter.ts](file:///d:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/server/reportExporter.ts) |

### 2.2 Struktur Direktori Utama **[Fakta Repo]**
- `src/app/` — 47 halaman/page route (30 halaman portal publik & auth + 15 halaman dashboard internal + 2 legacy redirect) dan **17 Next.js API Route Handlers** di `src/app/api/`.
- `src/config/` — Pemisahan ketat env client (`env.ts`) dan env server (`serverEnv.ts`).
- `src/features/auth/` — `LoginForm`, `RegisterForm`, `ProtectedRoute`, `AuthContext`, `authService`, tipe `UserRole`.
- `src/features/dashboard/` — Seluruh komponen dashboard (sidebar collapsible, KPI cards, pipeline workflow, volume & issue charts, ML HITL panel, team workload, activity feed, agenda panel), tipe domain (`types.ts`), helper workflow (`workflow.ts`), dan lapisan server sementara (`repository.ts`, `aggregator.ts`, `aspirationsService.ts`, `authGuard.ts`, `reportExporter.ts`).
- `src/features/landing/`, `agenda/`, `documents/`, `performance/`, `publications/`, `transparency/` — Komponen dan data statis portal publik kelembagaan.
- `src/shared/components/` — Komponen reusable: `ResponsiveDataTable`, `DataPagination`, `AccessibleTabs`, `ConfirmActionDialog`, `InstitutionalDialog`, `Badge`, `Button`, `Card`, `Input`, `Select`, `Textarea`, `EmptyErrorState`, `StatusFeedback`.

### 2.3 Inventarisasi Mock Data & Data Simulasi **[Fakta Repo]**
1. **In-Memory Operational Store (`repository.ts`)**:
   - `aspirations`: **39 record** (36 dari `SEED_SPECS` Des 2025–Nov 2026 + 3 dari `NON_CASE_EXTRA_ASPIRATIONS`: `butuh_info`, `diterima` non-kasus, `ditolak`).
   - `advocacyCases`: **33 record** kasus operasional (`KAS-K1-2026-001` s.d. `033`).
   - `cases`: **37 record** proyeksi gabungan (`syncCasesProjection()`, mengecualikan `ditolak` dan `diterima` non-kasus).
   - `members`: **6 anggota** Komisi I (`mem-k1-01` s.d. `mem-k1-06`).
   - `audiences`: **5 log audiensi** (`Terjadwal`, `Menunggu Tindak Lanjut`, `Terlaksana`).
   - `recommendations`: **5 rekomendasi** Bank Isu (`REK-K1-2026-01` s.d. `05`).
   - `exportHistory`: **3 riwayat ekspor** awal (batas simpan maks. 100 di memori).
2. **Static TypeScript Data (`src/features/landing/data/*`)**:
   - `aspirations.data.ts`: angka ringkasan statis (`totalReceived: 412`), 4 kategori, 4 distribusi kampus, 4 SLA statis, dan 4 tiket contoh publik (`recentAspirationsData`).
   - `agendas.data.ts`: 4 agenda parlemen mendatang (juga diimpor langsung oleh `aggregator.ts` untuk panel Agenda Mendatang dashboard!), 3 progres RUU, 2 kegiatan pasca-acara.
   - `commissions.data.ts`, `laws.data.ts`, `news.data.ts`, `heroSlides.data.ts`, `organization.data.ts`, `transparency.data.ts`: data profil lembaga, 10 anggota struktural, 4 produk hukum, 5 berita LPM, 8 dokumen transparansi, dan slot keuangan/kinerja bernilai `null`.

### 2.4 Temuan Kritis pada Frontend & API Sementara **[Fakta Repo]**
- **Form Registrasi (`RegisterForm.tsx`)**: Tidak terhubung ke endpoint apa pun; `authService.register()` selalu melempar pesan error instruksi aktivasi via Sekretariat Jenderal.
- **Form Pengiriman Aspirasi (`/aspirasi/kirim`)**: Field `whatsapp`, `email`, dan `agreement` divalidasi di client tetapi **tidak dikirim** dalam body `POST /api/public/aspirations`. Selain itu, unggahan `attachment` baru mengirim metadata `{ name, sizeLabel, fileType }` tanpa upload file biner aktual.
- **Form Kontak (`/kontak`)**: Murni simulasi client (`setTimeout 500ms`), tidak mengirim ke server.
- **Halaman Publik Aspirasi (`/aspirasi`, `/aspirasi/progres`, `/aspirasi/statistik`)**: Masih membaca data statis TypeScript (`aspirations.data.ts`), sehingga aspirasi baru dari `/aspirasi/kirim` hanya muncul di `/aspirasi/lacak` dan `/dashboard`, belum di `/aspirasi/progres` atau `/aspirasi/statistik`.
- **Halaman Akun (`/dashboard/akun`)**: Bersifat read-only untuk profil pengguna; belum ada form ubah profil maupun ubah kata sandi.

---

## 3. Inventarisasi UI dan Fitur

### 3.1 Pengelompokan Fitur Berdasarkan Area Sistem **[Fakta Repo + Kebutuhan UI]**

| Area Sistem | Route / Halaman Aktual | Fitur Utama yang Tersedia di UI | Status Koneksi Data Saat Ini |
|---|---|---|---|
| **Portal Publik — Aspirasi** | `/aspirasi`, `/aspirasi/kirim`, `/aspirasi/lacak`, `/aspirasi/progres`, `/aspirasi/statistik`, `/aspirasi/alur` | Form kirim aspirasi (anonim/teridentifikasi + lampiran), lacak status tiket, tabel progres publik (filter/sort/paging), statistik publik, alur SOP | `/kirim` & `/lacak` ke Next API in-memory; lainnya masih statis TS |
| **Portal Publik — Kelembagaan** | `/`, `/profil`, `/keanggotaan`, `/agenda/*`, `/dokumen/*`, `/kinerja/*`, `/publikasi/*`, `/kontak` | Profil DPM, susunan komisi, agenda parlemen, produk hukum/JDIH, transparansi, berita, form kontak | 100% statis TS (`landing/data/*`); `/kontak` simulasi client |
| **Autentikasi & Akun** | `/login`, `/register`, `/dashboard/akun`, `/unauthorized` | Login NIM/Email + password + rememberMe, logout konfirmasi, cek sesi `/api/auth/me`, info profil & role, pemilih bahasa portal publik | Next API cookie HMAC-SHA256 demo; `/register` non-aktif |
| **Dashboard Ketua Komisi** | `/dashboard` | Filter periode (`all`, tahun, bulan) & rentang grafik (6/12/18 bln), Alert kondisional kendala, 6 KPI kinerja, Alur Status Aduan 5 tahap, Grafik Tren & Distribusi Isu, Ringkasan Aspirasi 6 KPI, Pusat Perhatian Kasus (maks 5), Ringkasan ML, Monitoring Tim, Aktivitas Terbaru, Agenda Mendatang | Next API `/api/dashboard/summary` (in-memory) |
| **Manajemen Aspirasi (Intake)** | `/dashboard/aspirasi`, `/dashboard/aspirasi/[id]` | List/search/filter (status verifikasi, kategori, prioritas, rentang tanggal, periode)/sort/pagination; detail aspirasi, verifikasi (`Terima`, `Minta Info`, `Tolak` wajib alasan ≥10 karakter), promosi ke Kasus Operasional | Next API `/api/dashboard/aspirations*` (in-memory) |
| **Klasifikasi & Validasi ML (HITL)** | `/dashboard/aspirasi/[id]`, `/dashboard/kasus/[id]`, `/dashboard` | Tampilan 3 rekomendasi ML (*Kategori*, *Prioritas*, *Unit Tujuan*) tanpa confidence %, aksi `Setujui Rekomendasi` atau `Koreksi Klasifikasi`, riwayat koreksi (sebelum → sesudah), ringkasan status validasi (`Menunggu`, `Disetujui`, `Dikoreksi`) | Mode demonstrasi UI di `repository.ts` (belum tersambung model SVM) |
| **Manajemen Kasus & Workflow** | `/dashboard/kasus`, `/dashboard/kasus/[id]`, `/dashboard/live-board` | Tabel & Kanban kasus (filter status, PIC, kategori, prioritas, tenggat SLA, eskalasi), detail kasus (role-aware Ketua vs Anggota), pembaruan progres/status/eskalasi/hasil akhir penutupan, Live Monitoring Board 5 tahap | Next API `/api/dashboard/cases*` (in-memory) |
| **Penugasan & Monitoring Tim** | `/dashboard/penugasan`, `/dashboard/tim`, `/dashboard/kinerja` | Antrean kasus aktif belum/sudah ada PIC, rekomendasi kecocokan spesialisasi bidang, penetapan/pengalihan PIC + tenggat + instruksi + peringatan anggota `cuti_sidang`, direktori beban kerja tim, evaluasi kinerja & drill-down kasus per anggota | Next API `/api/dashboard/team`, `/cases/:id/assign` (in-memory) |
| **Advokasi, Audiensi & Pemetaan Isu** | `/dashboard/audiensi`, `/dashboard/bank-isu`, `/dashboard/pemetaan-isu` | Pencatatan & pencarian log audiensi kampus tertaut kode tiket, pengelolaan Bank Isu & Rekomendasi strategis, pemetaan agregat isu per kategori/kampus/fakultas/unit tujuan | Next API `/api/dashboard/audiences`, `/issues` (in-memory) |
| **Laporan & Ekspor** | `/dashboard/laporan` | 5 jenis laporan, 7 preset periode + rentang tanggal kustom, filter kontekstual, pratinjau tabel & grafik terpaginasi, 2 mode privasi (`standar-kelembagaan` & `audit-internal`), unduh PDF/XLSX/CSV, riwayat audit ekspor + fitur `Gunakan Ulang` | Next API `/api/dashboard/reports/*` (in-memory) |
| **Panduan SOP** | `/dashboard/panduan` | Referensi statis 5 status, matriks SLA, piagam privasi, batasan kewenangan Ketua vs Anggota | Statis (tidak butuh endpoint backend) |

### 3.2 Matriks Pemetaan UI ke Kebutuhan Data Backend **[Kebutuhan UI]**

| Halaman | Komponen Utama | Kebutuhan Data | Operasi Backend | Role Akses |
|---|---|---|---|---|
| `/aspirasi/kirim` | Form Pengajuan Aspirasi | Master kategori, lokasi kampus/fakultas, input judul, uraian, identitas/anonim, kontak, file lampiran | Create aspirasi + upload lampiran + trigger prediksi ML + generate `kode_pelacakan` | Publik / Mahasiswa |
| `/aspirasi/lacak` | Pencarian Tiket & Timeline | Data publik aspirasi tersanitasi (tanpa identitas pelapor), status & progres %, linimasa `tampil_publik=1`, form survei kepuasan (bila selesai) | Lookup by `kode_pelacakan`, (opsional) Submit survei kepuasan | Publik / Mahasiswa |
| `/aspirasi/progres` & `/statistik` | Ledger & Statistik Publik | Daftar aspirasi publik tersanitasi, agregat total/selesai/diproses/per kategori/per kampus/SLA | List + filter + pagination; Agregasi publik | Publik |
| `/login` & `/dashboard/akun` | Form Login, AuthContext, Akun | Verifikasi NIM/Email + password, data profil user & role, sesi cookie/token | Login, Logout, Get Current User (`/me`) | Semua / Terautentikasi |
| `/dashboard` | Alert, 6 KPI, Alur Status, Grafik Tren & Isu, Ringkasan Aspirasi, Pusat Perhatian Kasus (5), Ringkasan ML, Monitoring Tim, Aktivitas, Agenda | Agregasi KPI periode & pembanding periode sebelumnya, deret waktu 6/12/18 bln (`created_at` & `selesai_pada`), distribusi kategori, top-5 kasus urgensi/SLA, rekap validasi ML, beban anggota, 7 aktivitas terbaru, 6 agenda/tenggat | Agregasi multi-dimensi + Query periodik (`period`, `range`) | Ketua Komisi / Admin |
| `/dashboard/aspirasi` | KPI Intake & Tabel Aspirasi | Daftar aspirasi lengkap dengan facet status verifikasi, badge anonim/rahasia, jumlah lampiran, status ML, tautan kasus | List, search, multi-filter, date range, sort, pagination | Ketua Komisi / Admin |
| `/dashboard/aspirasi/[id]` | Detail Aspirasi, Panel Rekomendasi ML, Tab Validasi, Tab Promosi Kasus, Tab Riwayat | Detail aspirasi, lampiran (download aman), 3 rekomendasi ML, riwayat koreksi ML, riwayat verifikasi, daftar anggota & unit tujuan | Detail, Update verifikasi (`accept`/`request_info`/`reject`), Validasi/Koreksi ML, Promote ke Kasus | Ketua Komisi / Admin |
| `/dashboard/kasus` | KPI Role-Aware, Tabel & Kanban Kasus | Daftar kasus operasional + facet status/SLA/tenggat dekat/tanpa PIC (untuk Anggota: terkunci ketat pada kasus yang ditugaskan padanya) | List, search, filter (status, PIC, kategori, prioritas, SLA, eskalasi), sort, pagination | Ketua Komisi (semua), Anggota Komisi (milik sendiri) |
| `/dashboard/kasus/[id]` | Detail Kasus, Rekomendasi ML Read-Only, Form Penugasan, Form Progres, Timeline, Audiensi | Detail kasus + aspirasi asal + rekomendasi ML + audiensi terkait + riwayat penugasan + linimasa progres | Detail, Assign/Reassign PIC (Ketua), Update progres/status/catatan (Ketua & PIC), Tutup kasus/ubah prioritas/eskalasi (Ketua) | Ketua Komisi (penuh), Anggota Komisi (terbatas milik sendiri) |
| `/dashboard/live-board` | Board 5 Tahap | Seluruh tiket aktif/selesai dikelompokkan 5 tahap workflow | List board + Quick status transition | Ketua Komisi / Admin |
| `/dashboard/penugasan` | Antrean & Form Penugasan | Daftar kasus aktif + daftar anggota beserta kapasitas, utilisasi, spesialisasi, dan status ketersediaan | List queue + List team + Assign/Reassign PIC | Ketua Komisi / Admin |
| `/dashboard/tim` & `/kinerja` | Kartu Tim & Tabel Kinerja Anggota | Daftar anggota, profil/spesialisasi/kapasitas, jumlah kasus aktif/selesai/prioritas tinggi/SLA breach, rata-rata respons & durasi penyelesaian, drill-down kasus | Agregasi kinerja per anggota (`period`) + List kasus per anggota | Ketua Komisi / Admin |
| `/dashboard/audiensi` | Daftar & Form Log Audiensi | Log audiensi kampus tertaut kode tiket, status (`Terjadwal`, `Menunggu Tindak Lanjut`, `Terlaksana`), ringkasan & hasil | List, search/filter, Create (dan Update status) | Ketua Komisi / Admin |
| `/dashboard/bank-isu` & `/pemetaan-isu` | Rekomendasi Strategis & Klaster Isu | Rekomendasi isu berulang + agregasi isu berdasarkan kategori, kampus, fakultas, dan unit tujuan (tanpa identitas pelapor) | List/Create rekomendasi + Agregasi pemetaan isu (`period`) | Ketua Komisi / Admin |
| `/dashboard/laporan` | Konfigurator, Pratinjau, Unduh & Riwayat Ekspor | Pratinjau terpaginasi + grafik + generator file PDF/XLSX/CSV sesuai 5 tipe laporan & 2 mode privasi + audit log riwayat ekspor | Preview query, Stream export file, Audit log ekspor, List history | Ketua Komisi / Admin |

---

## 4. Hasil Audit Database (`skripsi`)

### 4.1 Struktur Database Aktual **[Fakta DB]**
Database MySQL `8.0.30` (InnoDB, `utf8mb4_unicode_ci`) terdiri dari **6 tabel** dengan konvensi soft-delete (`deleted_at`) dan audit timestamp (`created_at`, `updated_at`) yang konsisten:

| Tabel | Primary Key | Kolom Kunci, Tipe Data, Nullable & Default | Unique & Index | Foreign Key & Referential Action |
|---|---|---|---|---|
| `pengguna` | `id` (`INT UNSIGNED AI`) | `nama` VARCHAR(150) NN, `email` VARCHAR(150) NN, `kata_sandi` VARCHAR(255) NN, `peran` ENUM(`mahasiswa`,`anggota`,`koordinator`) DEFAULT `mahasiswa`, `nomor_induk` VARCHAR(30) NULL, `status_aktif` TINYINT(1) DEFAULT `1`, timestamps + `deleted_at` | `UQ uq_pengguna_email(email)`, `IDX idx_pengguna_peran(peran)` | — |
| `kategori` | `id` (`INT UNSIGNED AI`) | `nama` VARCHAR(100) NN, `deskripsi` TEXT NULL, `target_sla_hari` TINYINT UNSIGNED DEFAULT `7`, timestamps + `deleted_at` | `UQ uq_kategori_nama(nama)` | — |
| `aspirasi` | `id` (`INT UNSIGNED AI`) | `kode_pelacakan` VARCHAR(20) NN, `judul` VARCHAR(255) NN, `isi` TEXT NN, `mode_identitas` ENUM(`anonim`,`teridentifikasi`) DEFAULT `anonim`, `nama_pelapor` VARCHAR(150) NULL, `nim_pelapor` VARCHAR(30) NULL, `fakultas` VARCHAR(100) NULL, `kategori_id` INT UNSIGNED NN, `unit_tujuan` VARCHAR(150) NULL, `komisi_pengawal` VARCHAR(100) NULL, `pelapor_id` INT UNSIGNED NULL, `penanggung_jawab_id` INT UNSIGNED NULL, `status` ENUM(`Diterima`,`Ditinjau`,`Ditindaklanjuti`,`Menunggu Tanggapan`,`Selesai`,`Ditolak`) DEFAULT `Diterima`, `urgensi` ENUM(`Rendah`,`Sedang`,`Tinggi`,`Kritis`) DEFAULT `Sedang`, `tenggat_sla` DATETIME NULL, `selesai_pada` DATETIME NULL, timestamps + `deleted_at` | `UQ uq_aspirasi_tiket(kode_pelacakan)`, `IDX idx_aspirasi_status(status)`, `IDX idx_aspirasi_tenggat(tenggat_sla)`, FK indexes | `kategori_id → kategori(id)` (`RESTRICT`/`CASCADE`), `pelapor_id → pengguna(id)` (`SET NULL`/`CASCADE`), `penanggung_jawab_id → pengguna(id)` (`SET NULL`/`CASCADE`) |
| `lampiran` | `id` (`INT UNSIGNED AI`) | `aspirasi_id` INT UNSIGNED NN, `nama_file` VARCHAR(255) NN, `url_file` VARCHAR(500) NN, `ukuran_kb` INT UNSIGNED NN, timestamps + `deleted_at` | `IDX idx_lampiran_aspirasi(aspirasi_id)` | `aspirasi_id → aspirasi(id)` (`CASCADE`/`CASCADE`) |
| `riwayat_status` | `id` (`INT UNSIGNED AI`) | `aspirasi_id` INT UNSIGNED NN, `pengguna_id` INT UNSIGNED NULL, `status` ENUM(6 nilai sama dengan `aspirasi.status`) NN, `catatan_publik` TEXT NN, `tampil_publik` TINYINT(1) DEFAULT `1`, timestamps + `deleted_at` | `IDX idx_riwayat_waktu(aspirasi_id, created_at)`, FK index | `aspirasi_id → aspirasi(id)` (`CASCADE`/`CASCADE`), `pengguna_id → pengguna(id)` (`SET NULL`/`CASCADE`) |
| `survei_kepuasan` | `id` (`INT UNSIGNED AI`) | `aspirasi_id` INT UNSIGNED NN, `skor_bintang` TINYINT UNSIGNED NN, `ulasan` TEXT NULL, timestamps + `deleted_at` | `UQ uq_survei_aspirasi(aspirasi_id)` (1:0..1 per aspirasi) | `aspirasi_id → aspirasi(id)` (`CASCADE`/`CASCADE`) |

### 4.2 Analisis Isi Data & Anomali pada Dump SQL **[Fakta DB]**
1. **Jumlah Record**: `pengguna` = 3, `kategori` = 5, `aspirasi` = 1, `lampiran` = 1, `riwayat_status` = 4, `survei_kepuasan` = 1. Belum ada data masif untuk menguji distribusi statistik; seluruh data saat ini merupakan seed awal 1 skenario end-to-end (`TRK-2026-0001`).
2. **Distribusi Kategori Seed**:
   - `1`: *Sarana & Prasarana* (SLA 5 hari) — 1 aspirasi
   - `2`: *Akademik & Perkuliahan* (SLA 3 hari) — 0 aspirasi
   - `3`: *UKT & Finansial* (SLA 7 hari) — 0 aspirasi
   - `4`: *Birokrasi & Layanan* (SLA 5 hari) — 0 aspirasi
   - `5`: *PPKS & Etika Kampus* (SLA 2 hari) — 0 aspirasi
3. **Anomali & Temuan Penting pada Dump**:
   - **Hash Password Dummy & Identik**: Ketiga akun `pengguna` memakai string hash yang sama persis (`$2a$12$e8Y5tJd3E/Wp6H9l5k4pXeM7Q8rT9u1v2w3x4y5z6a7b8c9d0e1f`, panjang 59 karakter, bukan hash bcrypt 60 karakter yang valid). Wajib di-rehash ulang dengan generator kriptografis sah saat seeding backend.
   - **Inkonsistensi Zona Waktu (`UTC` vs `WIB`)**: Pada `aspirasi` id `1`, `created_at` bernilai `2026-10-17 02:14:13` (UTC, karena dump menggunakan `time_zone = "+00:00"`), sedangkan `selesai_pada` bernilai `2026-10-17 09:14:13` (tepat +7 jam / WIB) dan `tenggat_sla` `2026-10-22 09:14:13` (+5 hari dari WIB). Pencampuran tipe `TIMESTAMP` (UTC) dan `DATETIME` (WIB lokal) menyebabkan salah hitung durasi penyelesaian/SLA bila dihitung langsung via SQL `TIMESTAMPDIFF`.
   - **Timestamp `riwayat_status` Identik**: Keempat transisi status (`Diterima`, `Ditinjau`, `Ditindaklanjuti`, `Selesai`) memiliki `created_at` persis sama (`2026-10-17 02:14:13`), sehingga metrik *Fast Response Time* akan terbaca 0 jam pada data seed ini.
   - **Kewenangan Penutupan di Seed vs Frontend**: Baris `riwayat_status` id `4` (`status = 'Selesai'`) dilakukan oleh `pengguna_id = 2` (`Nabila Putri`, peran `'anggota'`), sedangkan logika frontend/backend sementara saat ini melarang `anggota_komisi` menutup kasus (`ditutup` khusus Ketua Komisi). **[Perlu Konfirmasi]**
   - **Constraint `CHECK` pada `survei_kepuasan.skor_bintang`**: Tidak tercantum eksplisit pada definisi tabel dump (hanya `tinyint UNSIGNED`), sehingga validasi rentang `1..5` wajib ditegakkan di lapisan aplikasi dan/atau constraint DB.
   - **URL Lampiran Relatif Publik**: `lampiran.url_file` berisi `/uploads/aspirasi/ac_mati.jpg`, yang berisiko terekspos tanpa autentikasi jika disajikan sebagai static file publik.

---

## 5. Database Mapping & Evaluasi Kesesuaian

### 5.1 Kesenjangan Utama Antara Database (`skripsi`) vs UI Aktual **[Fakta DB vs Fakta Repo]**

| Permasalahan | Kondisi Saat Ini | Rekomendasi | Alasan |
|---|---|---|---|
| **1. Perbedaan Taksonomi Kategori (5 vs 6/7)** | DB `kategori` memiliki 5 nama (*Sarana & Prasarana*, *Akademik & Perkuliahan*, *UKT & Finansial*, *Birokrasi & Layanan*, *PPKS & Etika Kampus*). Frontend `SYSTEM_CATEGORIES` memakai 6 nama berbeda (*Fasilitas Kampus*, *Finansial & UKT*, *Akademik & KRS*, *Keamanan Kampus*, *Kebijakan Ormawa*, *Layanan Daring & SIA*). | **[Perlu Konfirmasi]** Tetapkan satu taksonomi kategori tunggal yang identik dengan label training model Linear SVM, lalu jadikan tabel `kategori` di DB sebagai *Single Source of Truth* yang dibaca frontend secara dinamis. | Mencegah ketidaksesuaian output prediksi Linear SVM, broken filter, dan kesalahan agregasi grafik Distribusi Isu. |
| **2. Perbedaan Enum Status & Siklus Verifikasi vs Kasus** | DB `aspirasi.status` memakai 1 enum 6 nilai (`Diterima`, `Ditinjau`, `Ditindaklanjuti`, `Menunggu Tanggapan`, `Selesai`, `Ditolak`). UI memisahkan *VerificationStatus* (`menunggu_verifikasi`, `butuh_info`, `diterima`, `diteruskan_kasus`, `ditolak`) dan *CaseHandlingStatus* (`ditinjau`, `diadvokasikan`, `menunggu`, `ditutup`). Tidak ada status `Butuh Informasi` di DB. | Pertahankan alur status inti berbasis DB dengan penambahan status/kolom verifikasi (`status_verifikasi` termasuk `butuh_info`, `alasan_penolakan`) serta pemetaan kanonik yang konsisten ke UI (lihat Analisis 5.2). | Memastikan seluruh tombol aksi di `/dashboard/aspirasi/[id]` (*Terima*, *Minta Info*, *Tolak*, *Teruskan ke Kasus*) dan 5 kolom *Alur Status Aduan* dapat dipersistensikan tanpa kehilangan makna. |
| **3. Tidak Ada Penyimpanan Prediksi ML & Audit Koreksi (HITL)** | Belum ada kolom maupun tabel di DB `skripsi` untuk menyimpan 3 rekomendasi awal model Linear SVM (*kategori*, *prioritas*, *unit tujuan*), status validasi (`pending`/`approved`/`corrected`), maupun riwayat koreksi pengurus. | Tambahkan tabel khusus `prediksi_ml` (1:1 per aspirasi untuk output awal model — *immutable*) dan `riwayat_validasi_klasifikasi` (1:N untuk setiap persetujuan/koreksi pengurus). | Menjamin prinsip *Human-in-the-Loop*: prediksi awal model tetap utuh terpisah dari keputusan final pengurus, sekaligus dapat diaudit di tab *Riwayat Koreksi* dan *Ringkasan ML* dashboard. |
| **4. Atribut Aspirasi & Operasional yang Belum Ada di `aspirasi`** | Belum ada kolom `kampus`, `prodi`, `email_pelapor`, `whatsapp_pelapor`, `is_rahasia`, `direspons_pertama_pada`, `dieskalasi`, `tujuan_eskalasi`, `alasan_penolakan`, `hasil_akhir`, `diverifikasi_oleh_id`, `diverifikasi_pada`. | Tambahkan kolom operasional tersebut pada `aspirasi` (atau pada `kasus_advokasi` jika entitas dipisah — lihat 5.2) dengan nilai default aman & nullable agar kompatibel dengan record existing. | Dibutuhkan langsung oleh form `/aspirasi/kirim`, KPI *Fast Response Time* & *Escalation Rate*, pemetaan kampus, perlindungan kasus rahasia, dan laporan ekspor. |
| **5. Tidak Ada Metadata Beban Kerja Anggota pada `pengguna`** | Tabel `pengguna` hanya menyimpan `nama`, `email`, `kata_sandi`, `peran`, `nomor_induk`, `status_aktif`. Tidak ada `jabatan`, `komisi`, `fakultas`, `prodi`, `spesialisasi`, `ketersediaan` (`tersedia`/`padat`/`cuti_sidang`), `kapasitas_maksimal`. | Tambahkan tabel `profil_pengurus` berelasi 1:1 dengan `pengguna` (khusus `peran IN ('anggota','koordinator')`), bukan menumpuk kolom khusus pengurus yang akan selalu `NULL` untuk ribuan mahasiswa. | Menjaga normalisasi tabel `pengguna` sekaligus mendukung penuh `/dashboard/tim`, `/dashboard/penugasan`, `/dashboard/kinerja`, dan panel *Monitoring Tim*. |
| **6. Tidak Ada Riwayat Penugasan (Reassignment Audit)** | `aspirasi.penanggung_jawab_id` hanya menyimpan PIC terakhir; pengalihan PIC sebelumnya, pemberi tugas, tenggat penugasan, dan catatan instruksi tidak tercatat. | Tambahkan tabel `riwayat_penugasan` (`aspirasi_id`/`kasus_id`, `pic_sebelumnya_id`, `pic_baru_id`, `ditugaskan_oleh_id`, `tenggat_tugas`, `catatan`, `created_at`). | Dibutuhkan oleh halaman `/dashboard/penugasan`, tab *Riwayat Penugasan* di `/dashboard/kasus/[id]`, dan feed *Aktivitas Terbaru*. |
| **7. Tidak Ada Tabel Pendukung Modul Dashboard Lainnya** | Belum ada tabel untuk Log Audiensi (`/dashboard/audiensi`), Bank Isu & Rekomendasi (`/dashboard/bank-isu`), Riwayat Ekspor (`/dashboard/laporan`), dan Agenda Parlemen (`/dashboard` Agenda Mendatang). | Tambahkan tabel modular sesuai prioritas fase: `audiensi` (+ `audiensi_aspirasi`), `rekomendasi_isu`, `riwayat_ekspor`, dan `agenda_parlemen` (jika agenda ingin dinamis). | Menghilangkan ketergantungan pada array in-memory dan file TS statis agar seluruh menu sidebar dashboard persisten di MySQL. |
| **8. Ketidakselarasan Format Tiket & Zona Waktu** | DB seed memakai `TRK-2026-0001`; frontend memakai `ASP-UMS-2026-0412`. DB mencampur `TIMESTAMP` (UTC) dan `DATETIME` (WIB). | Standarkan seluruh kolom waktu DB ke UTC (`DATETIME(3)` atau `TIMESTAMP` UTC konsisten) dan konfirmasi format kode tiket final (`ASP-UMS-YYYY-NNNN` vs `TRK-YYYY-NNNN`). | Menghindari bug selisih +7 jam pada perhitungan *Fast Response Time*, *Durasi Penyelesaian*, dan *SLA Breach*. |
| **9. `survei_kepuasan` Sudah Ada di DB Tetapi Belum Aktif di UI** | Tabel `survei_kepuasan` sudah ada lengkap dengan unique FK `aspirasi_id`, namun KPI *Student Satisfaction* di UI saat ini dikunci `available: false` (`Belum Tersedia`). | Sediakan endpoint `POST /api/v1/public/aspirations/{ticket}/survey` (hanya saat status `Selesai`, 1x per tiket) dan hitung KPI *Student Satisfaction* secara dinamis: tampilkan rata-rata skor (skala 1–5) bila `COUNT > 0`, atau `"Belum Tersedia"` bila `COUNT = 0`. | Memanfaatkan tabel DB yang sudah dirancang dengan baik tanpa mengarang angka kepuasan. |
| **10. Metadata & Keamanan `lampiran`** | `lampiran` tidak menyimpan `mime_type` dan menyimpan path mentah `/uploads/...`. | Tambahkan `mime_type` dan `storage_key` (path privat di luar webroot) serta sajikan unduhan melalui endpoint terautentikasi. | Mencegah kebocoran bukti sensitif mahasiswa melalui tebakan URL statis. |

### 5.2 Analisis Konseptual: Single Entity (`aspirasi`) vs Pemisahan (`aspirasi` + `kasus_advokasi`) **[Rekomendasi Teknis]**

Frontend saat ini memisahkan halaman **Daftar Aspirasi** (tahap masuk & verifikasi) dan **Manajemen Kasus** (tahap penanganan operasional & penugasan PIC), sedangkan DB `skripsi` menyatukannya di tabel `aspirasi`. Berikut perbandingan objektif kedua pendekatan:

| Kriteria | Opsi A: Tetap 1 Tabel Utama `aspirasi` + Kolom Verifikasi & Nomor Kasus | Opsi B: Pisahkan `aspirasi` (Intake) + `kasus_advokasi` (1:0..1 Operasional) |
|---|---|---|
| **Kesesuaian dengan DB `skripsi`** | **Sangat tinggi** — mempertahankan `aspirasi.penanggung_jawab_id`, `tenggat_sla`, `selesai_pada`, dan FK `riwayat_status`/`survei_kepuasan` tanpa memecah skema existing. | Membutuhkan pemindahan kolom operasional (`penanggung_jawab_id`, `tenggat_sla`, `selesai_pada`) ke tabel baru `kasus_advokasi` serta penyesuaian relasi. |
| **Pemisahan Aspirasi Non-Kasus (`Diterima Non-Kasus` / `Ditolak`)** | Ditangani via kolom `status_verifikasi` + `nomor_kasus` (`NULL` bila belum/tidak menjadi kasus; terisi `KAS-K1-2026-xxx` bila dipromosikan). | Terpisah secara fisik: baris `kasus_advokasi` hanya dibuat saat aspirasi dipromosikan menjadi kasus advokasi. |
| **Kompleksitas Query & Agregasi Dashboard** | Lebih sederhana — 1 query ke `aspirasi` sudah mencukupi KPI, alur 5 tahap, tren bulanan, dan `survei_kepuasan`. | Membutuhkan `LEFT JOIN kasus_advokasi` pada hampir setiap query dashboard, laporan, dan pelacakan publik. |
| **Risiko Redundansi Data** | Rendah (tanpa duplikasi judul/isi/prioritas/status antara dua tabel). | Sedang (perlu menjaga sinkronisasi status & prioritas antara `aspirasi` dan `kasus_advokasi`). |
| **Kesesuaian untuk Proyek Skripsi & Evolusi** | Sangat praktis, minim migrasi merusak, 100% mampu menyajikan 2 tampilan UI terpisah (`/dashboard/aspirasi` vs `/dashboard/kasus`) lewat filter `nomor_kasus IS NOT NULL` / `status_verifikasi = 'diteruskan_kasus'`. | Lebih ideal jika suatu saat **1 aspirasi dapat menghasilkan >1 kasus paralel** lintas komisi, atau **beberapa aspirasi digabung ke 1 kasus kolektif (M:N)**. |

> [!TIP]
> **Rekomendasi Arsitektur Entitas:**
> - **Rekomendasi Utama (Opsi A — Extended `aspirasi` + Tabel Pendukung Spesifik)** untuk implementasi awal agar selaras penuh dengan dump `skripsi`, bebas redundansi status, dan tetap mendukung penuh dua layar UI terpisah (*Daftar Aspirasi* vs *Manajemen Kasus*) melalui pasangan `status_verifikasi` + `nomor_kasus` (`UNIQUE NULLABLE`) + tabel audit `riwayat_penugasan` & `riwayat_status`.
> - **Alternatif (Opsi B — `kasus_advokasi` terpisah)** layak dipilih **hanya jika** DPM UMS memerlukan relasi 1-ke-banyak atau banyak-ke-banyak (misal: menggabungkan 5 laporan Wi-Fi mahasiswa ke dalam 1 kasus advokasi kolektif). **[Perlu Konfirmasi]**

---

## 6. Business Process Flow

### 6.1 Alur Aspirasi Mahasiswa (End-to-End) **[Fakta Repo + Fakta DB + Rekomendasi Teknis]**

```mermaid
flowchart TD
    A["Mahasiswa Mengisi Form (/aspirasi/kirim)"] --> B["Validasi Input & Sanitasi Lampiran"]
    B --> C["Simpan Aspirasi ke DB + Generate Kode Tiket"]
    C --> D["Inferensi Linear SVM + TF-IDF (3 Rekomendasi Awal)"]
    D --> E["Simpan Hasil Prediksi Awal (Immutable) + Status Validasi: Pending"]
    E --> F["Tiket & Kode Pelacakan Diberikan ke Mahasiswa"]
    E --> G["Masuk Daftar Aspirasi Ketua Komisi (/dashboard/aspirasi)"]

    G --> H{"Peninjauan & Validasi ML (Human-in-the-Loop)"}
    H -- "Setujui Rekomendasi" --> I["Catat Validasi: Approved"]
    H -- "Koreksi Kategori / Prioritas / Unit" --> J["Catat Validasi: Corrected + Audit Diff"]

    I --> K{"Keputusan Verifikasi Ketua Komisi"}
    J --> K
    K -- "Data Kurang Lengkap" --> L["Status: Butuh Info Tambahan (Catatan ke Pelapor)"]
    L -. "Klarifikasi / Pemeriksaan Ulang" .-> K
    K -- "Duplikat / Di Luar Kewenangan" --> M["Status: Ditolak (Wajib Alasan Resmi >= 10 Karakter)"]
    K -- "Masukan Berkala Non-Advokasi" --> N["Status: Diterima (Non-Kasus / Bank Masukan)"]
    K -- "Memerlukan Advokasi" --> O["Promosi ke Manajemen Kasus (Generate No. Kasus & Tenggat SLA)"]

    O --> P["Penetapan PIC Anggota Komisi & Arahan"]
    P --> Q["Penanganan Kasus (Ditinjau -> Diadvokasikan -> Menunggu Unit)"]
    Q --> R["Evaluasi & Penutupan Kasus (Hasil Akhir Resmi)"]
    R --> S["Publikasi Status Selesai di Pelacakan Tiket"]
    S --> T["Survei Kepuasan Mahasiswa (Opsional, 1x per Tiket)"]
```

**Kondisi Khusus yang Harus Ditangani Backend:**
1. **Aspirasi Anonim vs Rahasia**:
   - `mode_identitas = 'anonim'`: `nama_pelapor`, `nim_pelapor`, `pelapor_id` disimpan `NULL`; pada respons publik & laporan standar ditampilkan `"Pelapor Anonim (Dilindungi)"`.
   - `is_rahasia = true`: meski mahasiswa teridentifikasi untuk verifikasi internal DPM, isi sensitif disensor pada daftar ringkas & laporan `standar-kelembagaan` serta tidak pernah dibocorkan ke pihak eksternal.
2. **Aspirasi Tidak Lengkap (`butuh_info`)**: Status tertahan di antrean verifikasi tanpa menghitung beban SLA penanganan kasus operasional hingga informasi dilengkapi atau diputuskan lebih lanjut.
3. **Aspirasi Ditolak (`ditolak`)**: Wajib menyertakan `alasan_penolakan` (minimal 10 karakter), tidak masuk ke metrik kasus operasional aktif, dan tidak dapat langsung dipromosikan ke kasus sebelum diterima kembali.
4. **Aspirasi Diterima Non-Kasus (`diterima`)**: Dicatat sebagai masukan konstruktif berkala tanpa memaksa pembentukan kasus advokasi, namun tetap dapat dipromosikan sewaktu-waktu jika eskalasi dibutuhkan.
5. **Kegagalan Layanan ML saat Submit**: Kegagalan inferensi ML **tidak boleh menggagalkan** penerimaan aspirasi mahasiswa. Aspirasi tetap tersimpan, `prediksi_ml` ditandai `status_inferensi = 'gagal'`, dan pengurus tetap dapat mengklasifikasikan manual.

### 6.2 State Diagram Siklus Hidup Kasus Operasional

```mermaid
stateDiagram-v2
    [*] --> Masuk: Mahasiswa mengirim aspirasi
    Masuk --> ButuhInfo: Ketua Komisi meminta klarifikasi
    ButuhInfo --> Masuk: Klarifikasi diperiksa ulang
    Masuk --> Ditolak: Tidak memenuhi syarat (alasan resmi)
    Masuk --> DiterimaNonKasus: Masukan sah tanpa advokasi kasus
    Masuk --> Ditinjau: Promosi menjadi Kasus Operasional
    DiterimaNonKasus --> Ditinjau: Dipromosikan ke Kasus
    Ditinjau --> Diadvokasikan: Koordinasi / audiensi aktif oleh PIC
    Ditinjau --> MenungguUnit: Menunggu tanggapan biro/unit
    Diadvokasikan --> MenungguUnit: Rekomendasi dikirim ke unit tujuan
    MenungguUnit --> Diadvokasikan: Tindak lanjut lanjutan / eskalasi
    Ditinjau --> Ditutup: Diselesaikan langsung & disahkan
    Diadvokasikan --> Ditutup: Selesai & hasil akhir terdokumentasi
    MenungguUnit --> Ditutup: Realisasi unit diterima & ditutup
    Ditutup --> Diadvokasikan: Dibuka kembali (khusus Ketua Komisi)
```

### 6.3 Alur Monitoring & Definisi Matematis Indikator **[Fakta Repo + Kebutuhan UI]**
Seluruh indikator pada `/dashboard` dan `/dashboard/kinerja` didefinisikan secara terukur agar konsisten antara UI dan query SQL backend:

| Indikator | Sumber Data Aktual | Definisi Formula | Catatan Implementasi |
|---|---|---|---|
| **Total Aspirasi (Periode)** | `aspirasi` (non-`ditolak`, non-`diterima` non-kasus untuk pipeline; atau total intake di `/dashboard/aspirasi`) | `COUNT(id)` pada rentang `created_at` periode | Konsisten antara *Ringkasan Aspirasi*, *Alur Status Aduan*, dan *Distribusi Isu* |
| **Fast Response Time** | `aspirasi.created_at`, `direspons_pertama_pada` | `AVG(TIMESTAMPDIFF(MINUTE, created_at, direspons_pertama_pada) / 60.0)` (jam) | Hanya menghitung record yang sudah memiliki `direspons_pertama_pada` |
| **Resolution Rate** | `aspirasi.status` | `(COUNT(status = 'Selesai') / Total Periode) × 100%` | Delta dihitung terhadap periode pembanding sebelumnya |
| **Durasi Penyelesaian** | `aspirasi.created_at`, `selesai_pada` | `AVG(TIMESTAMPDIFF(HOUR, created_at, selesai_pada) / 24.0)` (hari) | Dihitung dari kasus berstatus `Selesai` pada periode terpilih |
| **SLA Breach** | `tenggat_sla`, `selesai_pada`, `status`, `NOW()` | `COUNT` kasus dengan `(status != 'Selesai' AND NOW() > tenggat_sla) OR (status = 'Selesai' AND selesai_pada > tenggat_sla)` | Alert paling atas hanya menghitung **SLA Breach Aktif** (`status != 'Selesai'`) |
| **Escalation Rate** | `aspirasi.dieskalasi` | `(COUNT(dieskalasi = 1) / Total Periode) × 100%` | Mencerminkan eskalasi ke WR/Biro/Pimpinan |
| **Student Satisfaction** | `survei_kepuasan.skor_bintang` | `AVG(skor_bintang)` jika `COUNT(survei) > 0`, selain itu `available = false` (`Belum Tersedia`) | Tidak pernah mengarang nilai saat belum ada responden |
| **Tren Volume Bulanan** | `created_at` (masuk) & `selesai_pada` (ditutup) | Grouping `YYYY-MM` terpisah: masuk berdasarkan bulan `created_at`, selesai berdasarkan bulan `selesai_pada` | Mendukung rentang 6, 12, dan 18 bulan |
| **Utilisasi Beban Tim** | `aspirasi` aktif per `penanggung_jawab_id` & `profil_pengurus.kapasitas_maksimal` | `MIN(100, ROUND(active_cases / kapasitas_maksimal * 100))` | Bersifat lintas periode untuk beban aktif; **tanpa ranking subjektif anggota** |

---

## 7. Machine Learning Integration Flow (Linear SVM + TF-IDF · Human-in-the-Loop)

Model **Linear Support Vector Machine (Linear SVM)** dengan ekstraksi fitur **TF-IDF** dimuat menggunakan `scikit-learn` + `joblib` sebagai artefak model terlatih di dalam modul `ml` backend (dimuat sekali saat startup aplikasi melalui *lifespan* agar latensi inferensi <50 ms).

### 7.1 Tiga Keluaran Wajib (Tanpa Confidence Score)
Dari gabungan teks aspirasi (`judul + " " + isi`), pipeline TF-IDF + Linear SVM (3 estimator atau multi-output classifier terpisah yang tersimpan di artefak `.joblib`) menghasilkan tepat **3 label diskret**:
1. **Kategori Aspirasi** (`prediksi_kategori_id` → merujuk tabel `kategori`).
2. **Prioritas / Urgensi Aspirasi** (`prediksi_urgensi` → `Rendah | Sedang | Tinggi | Kritis`).
3. **Unit Tujuan** (`prediksi_unit_tujuan` → unit/biro tujuan terstandar di UMS).

> [!WARNING]
> **Larangan Confidence Score / Probabilitas:** Linear SVM (`LinearSVC`) secara default menghasilkan margin *decision function*, bukan probabilitas terkalibrasi. Sesuai ketentuan proyek dan UI yang sudah dibangun, backend **tidak boleh** menghitung, mengirim, atau menampilkan angka confidence score maupun persentase probabilitas palsu.

### 7.2 Diagram Sekuens Alur Human-in-the-Loop

```mermaid
sequenceDiagram
    actor Mhs as Mahasiswa
    participant API as Backend API (Aspirations)
    participant ML as ML Inference Service (TF-IDF + Linear SVM)
    participant DB as MySQL Database
    actor Ketua as Ketua Komisi I

    Mhs->>API: POST /api/v1/public/aspirations (judul, isi, dll.)
    API->>DB: BEGIN TX — INSERT aspirasi (status awal)
    API->>ML: predict(judul + isi)
    alt Model Tersedia & Sukses
        ML-->>API: { kategori, prioritas, unit_tujuan, model_version }
        API->>DB: INSERT prediksi_ml (immutable, status_validasi='pending')
    else Model Belum Aktif / Error
        ML-->>API: Error / Unavailable
        API->>DB: INSERT prediksi_ml (status_inferensi='gagal', status_validasi='pending')
    end
    API->>DB: COMMIT TX
    API-->>Mhs: 201 Created { kode_pelacakan }

    Ketua->>API: GET /api/v1/dashboard/aspirations/{id}
    API->>DB: SELECT aspirasi + prediksi_ml + riwayat_validasi_klasifikasi
    API-->>Ketua: Detail Aspirasi + 3 Rekomendasi Awal (Belum Final)

    alt Menyetujui Rekomendasi
        Ketua->>API: PATCH /api/v1/dashboard/aspirations/{id}/classification (decision='approved')
        API->>DB: UPDATE prediksi_ml.status_validasi='approved' + INSERT riwayat_validasi_klasifikasi
    else Mengoreksi Salah Satu / Semua Output
        Ketua->>API: PATCH /api/v1/dashboard/aspirations/{id}/classification (decision='corrected', final values, note)
        API->>DB: UPDATE aspirasi (kategori, urgensi, unit_tujuan) + UPDATE prediksi_ml.status_validasi='corrected' + INSERT riwayat_validasi_klasifikasi (initial vs final)
    end
    API-->>Ketua: 200 OK (Data terbaru + riwayat audit koreksi)
```

### 7.3 Manfaat Penyimpanan Prediksi Awal vs Keputusan Akhir
- **Auditabilitas Penuh**: Setiap koreksi menyimpan snapshot awal model (`prediksi_ml`) dan snapshot keputusan akhir pengurus (`riwayat_validasi_klasifikasi`), sehingga UI tab *Riwayat Koreksi* dapat menampilkan perubahan secara akurat (`awal → final`).
- **Dataset Feedback untuk Retraining**: Kumpulan baris dengan `decision = 'corrected'` secara alami menjadi data *active learning / retraining* berkualitas tinggi untuk meningkatkan akurasi Linear SVM pada iterasi penelitian berikutnya tanpa perlu pelabelan ulang dari nol.

---

## 8. Role & Access Control Planning (RBAC)

### 8.1 Pemetaan Role Repository vs Database **[Fakta Repo vs Fakta DB]**

| Role di Database (`pengguna.peran`) | Role di Frontend (`UserRole`) | Cakupan Kewenangan Aktual |
|---|---|---|
| `koordinator` | `ketua_komisi` (dan alias `admin` pada `isCoordinatorRole`) | Penuh pada seluruh dashboard Komisi I, verifikasi, validasi ML, penugasan, manajemen kasus, penutupan kasus, monitoring tim, audiensi, bank isu, dan ekspor laporan. |
| `anggota` | `anggota_komisi` | Terbatas pada ruang kerja `/dashboard/kasus`, `/dashboard/kasus/[id]` (hanya kasus dengan `penanggung_jawab_id = current_user.id`), `/dashboard/panduan`, `/dashboard/akun`. |
| `mahasiswa` | `mahasiswa` | Portal publik, pengiriman aspirasi teridentifikasi, pelacakan tiket, survei kepuasan (tidak boleh mengakses `/dashboard/*` maupun `/api/v1/dashboard/*`). |
| *(Belum ada di DB)* | `admin`, `petugas` | **[Perlu Konfirmasi]** Didefinisikan pada union TypeScript `UserRole`, namun belum ada di enum DB `pengguna.peran` maupun akun demo. Perlu diputuskan apakah dipertahankan sebagai role masa depan (mis. Super Admin Sekretariat) atau disederhanakan menjadi 3 role inti DB (`koordinator`, `anggota`, `mahasiswa`). |

### 8.2 Matriks Role & Permission (Penegakan Wajib di Backend)

| Fitur / Aksi | Publik (Tanpa Login) | Mahasiswa | Anggota Komisi (`anggota`) | Ketua Komisi (`koordinator`) | Catatan / Evaluasi Kewenangan |
|---|---|---|---|---|---|
| Kirim aspirasi publik (anonim / teridentifikasi) | Ya | Ya | Ya | Ya | Identitas otomatis terikat `pelapor_id` jika mahasiswa login & non-anonim |
| Lacak status tiket publik (`kode_pelacakan`) | Ya | Ya | Ya | Ya | Data pelapor & catatan internal wajib disensor |
| Isi survei kepuasan pasca-`Selesai` | Ya (berbasis kode tiket + token/verifikasi) | Ya (tiket miliknya) | Tidak | Tidak | **[Perlu Konfirmasi]** Mekanisme anti-spam survei untuk pelapor anonim |
| Akses Dashboard Ringkasan & Analitik (`/dashboard`) | Tidak | Tidak | Tidak | **Ya** | Enforce 403 untuk `anggota` & `mahasiswa` |
| Melihat Daftar & Detail Semua Aspirasi Komisi | Tidak | Tidak | Tidak | **Ya** | Melindungi privasi aspirasi belum terverifikasi |
| Memverifikasi Aspirasi (`Terima`/`Minta Info`/`Tolak`) | Tidak | Tidak | Tidak | **Ya** | Kewenangan gerbang awal Ketua Komisi |
| Melihat 3 Rekomendasi ML | Tidak | Tidak | **Ya** (hanya pada kasus yg ditugaskan) | **Ya** (seluruh aspirasi & kasus) | Read-only pada `/dashboard/kasus/[id]` |
| Memvalidasi / Mengoreksi Rekomendasi ML | Tidak | Tidak | **Tidak** *(Evaluasi)* | **Ya** | **[Perlu Konfirmasi]** Saat ini di UI hanya Ketua Komisi di `/dashboard/aspirasi/[id]`; konfirmasi apakah Anggota perlu hak mengusulkan/mengoreksi ML pada kasusnya |
| Mempromosikan Aspirasi ke Kasus & Menetapkan/Mengalihkan PIC | Tidak | Tidak | Tidak | **Ya** | Enforce 403 di endpoint `POST .../promote` dan `POST .../assign` |
| Melihat Daftar & Detail Kasus Operasional | Tidak | Tidak | **Ya (Hanya PIC = diri sendiri)** | **Ya (Seluruh komisi)** | Enforce *Object-Level Ownership* (`assignedToId === user.id`) di query & detail API |
| Memperbarui Progres & Catatan Tindak Lanjut Kasus | Tidak | Tidak | **Ya (Hanya kasus miliknya)** | **Ya** | Anggota hanya boleh mengubah status `Ditinjau` ↔ `Diadvokasikan` ↔ `Menunggu` |
| Mengubah Prioritas, Eskalasi, & Menutup Kasus (`Selesai`) | Tidak | Tidak | **Tidak** *(Konflik dengan seed DB!)* | **Ya** | **[Perlu Konfirmasi]** Di repo saat ini khusus Ketua Komisi; di seed SQL `riwayat_status` id 4, `anggota` menutup kasus |
| Monitoring Tim, Kinerja Anggota & Live Board | Tidak | Tidak | Tidak | **Ya** | Khusus pengawasan Ketua Komisi |
| Kelola Log Audiensi & Bank Isu / Rekomendasi | Tidak | Tidak | Tidak *(Evaluasi: read-only?)* | **Ya** | Anggota hanya melihat audiensi tertaut pada detail kasus miliknya |
| Pratinjau, Ekspor Laporan (PDF/XLSX/CSV) & Riwayat Ekspor | Tidak | Tidak | Tidak | **Ya** | Mengandung data agregat & audit sensitif; wajib `koordinator` + audit log |
| Pengaturan Akun Sendiri (`/me`, logout, ganti password) | Tidak | Ya | Ya | Ya | Terbatas pada `current_user.id` |

---

## 9. Backend Architecture Proposal

### 9.1 Evaluasi Alternatif Arsitektur **[Rekomendasi Teknis]**

| Dimensi | Alternatif 1 (Direkomendasikan): **Python FastAPI Modular Monolith** | Alternatif 2: **Next.js API (Node/TS) + Microservice Python ML Terpisah** |
|---|---|---|
| **Integrasi Linear SVM + TF-IDF** | **Native in-process** (Scikit-learn & Joblib dimuat langsung di memori FastAPI). Latensi rendah, nol kegagalan jaringan antar-service, transaksi DB & prediksi atomik. | Membutuhkan HTTP call terpisah dari Node.js ke service Python (2 proses server, 2 deployment, retry/timeout handling, overhead operasional). |
| **Stack & Ekosistem** | Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, PyMySQL/aiomysql, Scikit-learn, Joblib — sesuai stack yang telah direncanakan sebelumnya. | TypeScript + Prisma/Drizzle + MySQL + tetap butuh Python FastAPI untuk ML. |
| **Kesesuaian untuk Skala Proyek** | Ideal untuk tim kecil/skripsi: 1 codebase backend, 1 database MySQL, 1 dokumentasi OpenAPI/Swagger otomatis (`/docs`). | Over-engineered untuk kebutuhan saat ini karena memecah sistem jadi distributed services. |
| **Pemanfaatan Frontend Existing** | Sangat mulus karena `src/config/env.ts` sudah memakai helper `apiUrl()` & `API_ENDPOINTS`, serta `serverEnv.ts` sudah menyiapkan `INTERNAL_API_BASE_URL`. | Dapat mempertahankan route handler Next.js yang ada, namun tetap harus menulis ulang seluruh `repository.ts` dari in-memory ke SQL. |
| **Ekspor PDF/XLSX/CSV** | Menggunakan library matang Python (`WeasyPrint`/`ReportLab`, `openpyxl`, `csv` stdlib) dengan streaming response efisien. | Dapat memakai ulang `pdfGenerator.ts` & `xlsxGenerator.ts` yang sudah ditulis di TypeScript. |

### 9.2 Rekomendasi Arsitektur Terpilih: FastAPI Modular Monolith + Next.js Frontend (BFF Proxy Opsional)

```mermaid
flowchart LR
    subgraph Client["Browser Pengguna (Publik / Mahasiswa / Pengurus)"]
        UI["Next.js 16 Frontend (React 19 + Tailwind v4)"]
    end

    subgraph Edge["Next.js Server (BFF / Reverse Proxy)"]
        Proxy["Same-Origin Proxy /api/v1/* (Meneruskan HttpOnly Cookie)"]
    end

    subgraph Backend["Python FastAPI Modular Monolith (/api/v1)"]
        MW["Middleware: CORS, Request-ID, Rate Limit, Exception Handler"]
        AuthMod["Auth, Users & RBAC Guard"]
        CoreMod["Aspirations, Case Mgmt & Workflow Modules"]
        MLMod["ML Inference (TF-IDF + Linear SVM) & Validation Module"]
        OpsMod["Team, Audiences, Issue Bank & Agenda Modules"]
        AnalyticMod["Dashboard Analytics, Reports (PDF/XLSX/CSV) & Audit Logs"]
    end

    subgraph Data["Data & Artifact Layer"]
        MySQL[("MySQL 8.0 (skripsi)")]
        ModelFile[("Joblib Artifacts (.joblib: TF-IDF + Linear SVM)")]
        Storage[("Private File Storage (Lampiran Aspirasi)")]
    end

    UI --> Proxy
    Proxy --> MW
    MW --> AuthMod
    MW --> CoreMod
    MW --> MLMod
    MW --> OpsMod
    MW --> AnalyticMod

    CoreMod --> MLMod
    AuthMod --> MySQL
    CoreMod --> MySQL
    MLMod --> MySQL
    MLMod --> ModelFile
    OpsMod --> MySQL
    AnalyticMod --> MySQL
    CoreMod --> Storage
```

### 9.3 Prinsip Arsitektur Internal (Clean Modular Monolith)
1. **Separation of Concerns per Modul**: Setiap modul domain dipisahkan menjadi 4 lapisan tegas:
   - `router` (HTTP contract, auth/role dependency injection, status code),
   - `schemas` (Pydantic v2 request/response validation terpusat),
   - `service` (business rules, workflow state transition validation, RBAC ownership check, boundary transaksi DB),
   - `repository` (query SQLAlchemy teroptimasi & bebas logika HTTP).
2. **Dependency Injection (FastAPI `Depends`)**: Injeksi sesi database (`get_db`), autentikasi pengguna aktif (`get_current_user`), otorisasi role (`require_roles("koordinator")`), serta singleton ML predictor (`get_ml_service`).
3. **Database Transaction Management**: Operasi komposit (seperti *submit aspirasi + simpan lampiran + simpan prediksi ML + catat riwayat status awal*, atau *koreksi ML + update aspirasi + catat riwayat validasi*) dieksekusi dalam **1 transaksi ACID** (`commit` seluruhnya atau `rollback` penuh saat gagal).
4. **Centralized Validation & Error Handling**: Semua error domain (`NotFoundError`, `ForbiddenError`, `ConflictError`, `ValidationError`) dipetakan oleh global exception handler menjadi format JSON seragam:
   `{ "error": "<pesan ramah Bahasa Indonesia>", "code": "<MACHINE_CODE>", "details": [...] }`.
5. **API Versioning**: Seluruh endpoint backend baru memakai prefix `/api/v1/...` agar evolusi kontrak API tidak merusak integrasi frontend.
6. **Komunikasi Frontend ↔ Backend (BFF Proxy vs Direct Origin)**:
   - **Direkomendasikan: Same-Origin Proxy via Next.js (`rewrites` atau route proxy ke `INTERNAL_API_BASE_URL`)** — menjaga cookie `HttpOnly; SameSite=Lax` tetap same-origin tanpa kompleksitas cookie lintas-domain (`SameSite=None`), sekaligus menyembunyikan host internal FastAPI.
   - Alternatif Direct Origin (`NEXT_PUBLIC_API_BASE_URL=https://api.dpm.ums.ac.id`) tetap didukung dengan CORS ketat (`allow_credentials=True` + daftar origin eksplisit).

---

## 10. Modul dan Tanggung Jawab

| No | Nama Modul | Tujuan & Tanggung Jawab Utama | Data yang Dikelola | Ketergantungan Modul | Batasan Kewenangan | Fitur Utama |
|---|---|---|---|---|---|---|
| 1 | **Authentication (`auth`)** | Verifikasi kredensial, penerbitan/verifikasi token sesi (`HttpOnly` cookie / JWT), logout, proteksi brute-force | `pengguna`, sesi/refresh token (jika stateful) | `users`, `activity_logs` | Publik (login), Terautentikasi (`/me`, logout) | Login NIM/Email, Logout, Get Current Session, Change Password (fase lanjut) |
| 2 | **Users (`users`)** | Pengelolaan akun pengguna & profil dasar | `pengguna`, `profil_pengurus` | `roles` | Diri sendiri (read), `koordinator`/admin (read anggota) | Profil akun aktif, lookup identitas pengurus |
| 3 | **Roles & Permissions (`rbac`)** | Definisi policy role & verifikasi kepemilikan objek (*object-level authorization*) | Konstanta/policy role (`koordinator`, `anggota`, `mahasiswa`) | `auth` | Diterapkan lintas seluruh router & service | Guard role endpoint, guard ownership kasus, guard redaksi privasi |
| 4 | **Aspirations (`aspirations`)** | Penerimaan aspirasi publik (intake), penyimpanan lampiran aman, verifikasi awal, dan pelacakan publik tersanitasi | `aspirasi`, `kategori`, `lampiran`, `survei_kepuasan` | `ml`, `workflow`, `activity_logs` | Publik (`POST` kirim, `GET` lacak, `POST` survei); `koordinator` (daftar/detail/verifikasi) | Submit aspirasi, upload/download lampiran aman, lacak tiket, filter/search/paging intake, verifikasi (`accept`/`request_info`/`reject`) |
| 5 | **Machine Learning (`ml`)** | Memuat artefak TF-IDF + Linear SVM (`.joblib`), prapemrosesan teks bahasa Indonesia, inferensi 3 label (*Kategori*, *Prioritas*, *Unit Tujuan*) tanpa confidence score | `prediksi_ml`, artefak `.joblib` | `aspirations` (kategori master) | Internal service (dipanggil saat intake / re-run koordinator) | Prediksi 3 keluaran awal, pencatatan versi model & status inferensi |
| 6 | **Classification Validation (`classification`)** | Menjalankan alur *Human-in-the-Loop*: persetujuan atau koreksi atas rekomendasi ML beserta jejak perbandingan sebelum-sesudah | `prediksi_ml`, `riwayat_validasi_klasifikasi`, `aspirasi` | `aspirations`, `ml`, `activity_logs` | `koordinator` (validasi/koreksi); `anggota` (read-only pada kasus miliknya) | Setujui rekomendasi, koreksi kategori/prioritas/unit, riwayat koreksi |
| 7 | **Case Management (`cases`)** | Promosi aspirasi terverifikasi menjadi kasus operasional, pengelolaan SLA, eskalasi pimpinan, pembaruan progres, dan penutupan kasus | `aspirasi` (kolom kasus / atau `kasus_advokasi`), `riwayat_status` | `aspirations`, `workflow`, `team`, `audiences`, `activity_logs` | `koordinator` (penuh); `anggota` (read & update progres hanya kasus miliknya) | Promosi kasus, tabel & kanban kasus, detail kasus, update progres, eskalasi, penutupan |
| 8 | **Workflow (`workflow`)** | Menjaga integritas mesin status (*state machine*), validasi transisi legal, otomatisasi `direspons_pertama_pada`, `tenggat_sla`, dan `selesai_pada` | `riwayat_status`, aturan transisi & SLA per `kategori`/prioritas | `cases`, `aspirations` | Dipanggil internal oleh `aspirations` & `cases` | Validasi transisi status, perhitungan SLA breach, sinkronisasi status publik (`tampil_publik`) |
| 9 | **Team Management (`team`)** | Pengelolaan profil beban kerja anggota, penetapan/pengalihan PIC, deteksi ketersediaan (`cuti_sidang`) & kecocokan spesialisasi | `profil_pengurus`, `riwayat_penugasan`, agregat `aspirasi` | `users`, `cases`, `activity_logs` | `koordinator` | Daftar tim & utilisasi kapasitas, antrean penugasan, assign/reassign PIC, kinerja per anggota |
| 10 | **Advocacy Ops (`audiences` & `issues`)** | Pencatatan log audiensi kampus tertaut tiket, pengelolaan Bank Isu & Rekomendasi strategis, serta pemetaan isu agregat | `audiensi`, `audiensi_aspirasi`, `rekomendasi_isu`, `agenda_parlemen` | `aspirations`, `cases` | `koordinator` (CRUD); `anggota` (read-only audiensi terkait kasusnya) | CRUD audiensi, CRUD rekomendasi bank isu, pemetaan isu agregat per kategori/kampus/fakultas/unit |
| 11 | **Dashboard & Analytics (`dashboard`)** | Agregasi teroptimasi untuk 100% widget dashboard Ketua Komisi (KPI, alur status, tren 6/12/18 bln, distribusi isu, top-5 kasus perhatian, ringkasan ML, beban tim, agenda) | Read-only agregasi dari `aspirasi`, `prediksi_ml`, `profil_pengurus`, `audiensi`, `survei_kepuasan`, `agenda_parlemen` | `aspirations`, `cases`, `ml`, `team`, `audiences`, `activity_logs` | `koordinator` | Summary endpoint terpadu dengan filter `period` & `range` |
| 12 | **Reports (`reports`)** | Kompilasi 5 jenis laporan kelembagaan, penegakan 2 mode privasi (`standar-kelembagaan` & `audit-internal`), streaming PDF/XLSX/CSV, dan audit riwayat ekspor | `riwayat_ekspor` + query read-only dari modul lain | `aspirations`, `cases`, `team`, `audiences`, `issues` | `koordinator` | Preview terpaginasi, download PDF/XLSX/CSV (tanpa simpan file permanen), riwayat ekspor |
| 13 | **Activity Logs (`activity_logs`)** | Pencatatan jejak audit operasional & keamanan (verifikasi, koreksi ML, penugasan, perubahan status, eskalasi, ekspor laporan) | `riwayat_status`, `riwayat_validasi_klasifikasi`, `riwayat_penugasan`, `riwayat_ekspor`, (opsional `log_audit_keamanan`) | Semua modul mutasi | `koordinator` (feed aktivitas dashboard); internal write-only | Feed aktivitas terbaru dashboard, audit trail forensik |

---

## 11. Conceptual ERD & Rancangan Kebutuhan Data

### 11.1 Prinsip Efisiensi Skema (Tanpa Tabel Redundan)
- **6 Tabel Existing Dipertahankan** (`pengguna`, `kategori`, `aspirasi`, `lampiran`, `riwayat_status`, `survei_kepuasan`) — hanya diperkaya kolom terukur yang dibutuhkan UI & bisnis.
- **Tidak Membuat Tabel `workflow_status` atau `roles` Terpisah yang Berlebihan**: Karena jumlah role (3–4) dan status workflow (5–6) stabil, penggunaan ENUM/lookup tervalidasi di aplikasi + DB sudah cukup ringan tanpa join berlapis.
- **Tidak Membuat Tabel `kasus_advokasi` Terpisah (Opsi A — Rekomendasi Utama)**: Menggunakan kolom operasional pada `aspirasi` (`status_verifikasi`, `nomor_kasus`, `penanggung_jawab_id`, `tenggat_sla`, `selesai_pada`, `dieskalasi`, `hasil_akhir`) sehingga menghindari duplikasi judul, isi, prioritas, dan kategori. *(Bila pengguna memilih Opsi B, kolom kasus tersebut dipindahkan ke tabel 1:0..1 `kasus_advokasi`.)*

### 11.2 Ringkasan Entitas Existing (Diperluas) & Entitas Baru yang Direkomendasikan

| Entitas | Status | Tujuan | Atribut Kunci / Tambahan | Relasi | Risiko Redundansi & Mitigasi |
|---|---|---|---|---|---|
| `pengguna` | **Existing** | Akun autentikasi seluruh aktor | Tetap + pastikan bcrypt/Argon2id valid | 1:0..1 `profil_pengurus`, 1:N `aspirasi` (pelapor & PIC) | Rendah — metadata pengurus dipisah ke `profil_pengurus` |
| `profil_pengurus` | **Baru** | Metadata operasional & kapasitas anggota Komisi I | `pengguna_id` (PK/FK), `komisi`, `jabatan`, `fakultas`, `prodi`, `spesialisasi_json`, `ketersediaan` (`tersedia`/`padat`/`cuti_sidang`), `kapasitas_maksimal` | 1:1 `pengguna` | Nol — menghindari kolom kosong bagi akun mahasiswa |
| `kategori` | **Existing** | Master kategori aspirasi & SLA default | Tetap (`nama`, `deskripsi`, `target_sla_hari`) + sinkronisasi label ML | 1:N `aspirasi`, 1:N `prediksi_ml` | Nol — satu *Single Source of Truth* untuk UI & ML |
| `aspirasi` | **Existing (Diperluas)** | Entitas utama aspirasi & siklus kasus | Kolom existing + `status_verifikasi`, `nomor_kasus` (UQ NULL), `kampus`, `prodi`, `email_pelapor`, `whatsapp_pelapor`, `is_rahasia`, `direspons_pertama_pada`, `dieskalasi`, `tujuan_eskalasi`, `alasan_penolakan`, `hasil_akhir`, `diverifikasi_oleh_id`, `diverifikasi_pada` | N:1 `kategori`, N:1 `pengguna` (pelapor, PIC, verifikator), 1:0..1 `prediksi_ml`, 1:N `lampiran`, `riwayat_status`, `riwayat_penugasan`, `riwayat_validasi_klasifikasi`, 1:0..1 `survei_kepuasan` | Rendah — tidak menduplikasi teks aspirasi di tabel kasus terpisah |
| `prediksi_ml` | **Baru** | Menyimpan 3 output awal Linear SVM (immutable) & status validasi HITL | `id`, `aspirasi_id` (UQ FK), `prediksi_kategori_id` (FK), `prediksi_urgensi`, `prediksi_unit_tujuan`, `status_inferensi` (`berhasil`/`gagal`/`mode_demo`), `status_validasi` (`pending`/`approved`/`corrected`), `model_version`, `created_at` | 1:1 `aspirasi`, N:1 `kategori` | Nol — memisahkan prediksi awal mesin dari keputusan final di `aspirasi` |
| `riwayat_validasi_klasifikasi` | **Baru** | Audit trail setiap persetujuan/koreksi klasifikasi ML | `id`, `aspirasi_id` (FK), `pengguna_id` (FK), `keputusan` (`approved`/`corrected`), `awal_kategori_id`, `awal_urgensi`, `awal_unit_tujuan`, `final_kategori_id`, `final_urgensi`, `final_unit_tujuan`, `catatan`, `created_at` | N:1 `aspirasi`, N:1 `pengguna` | Rendah — snapshot eksplisit diperlukan agar histori diff tetap utuh walau kategori diubah berulang |
| `lampiran` | **Existing (Diperluas)** | Metadata bukti pendukung aspirasi | Kolom existing + `mime_type`, `storage_key` (path privat) | N:1 `aspirasi` | Nol |
| `riwayat_status` | **Existing** | Linimasa perubahan status (publik & internal via `tampil_publik`) | Tetap + opsional `aksi_label` (mis. `Verifikasi`, `Koordinasi Unit`, `Penutupan Kasus`) | N:1 `aspirasi`, N:1 `pengguna` | Nol — dipakai untuk pelacakan publik & timeline kasus |
| `riwayat_penugasan` | **Baru** | Jejak penetapan & pengalihan PIC anggota | `id`, `aspirasi_id` (FK), `pic_sebelumnya_id` (FK NULL), `pic_baru_id` (FK), `ditugaskan_oleh_id` (FK), `tenggat_tugas`, `catatan`, `created_at` | N:1 `aspirasi`, N:1 `pengguna` | Nol — melengkapi `aspirasi.penanggung_jawab_id` |
| `survei_kepuasan` | **Existing** | Penilaian kepuasan mahasiswa pasca-selesai | Tetap + constraint `CHECK (skor_bintang BETWEEN 1 AND 5)` | 1:0..1 `aspirasi` | Nol |
| `audiensi` + `audiensi_aspirasi` | **Baru** | Log audiensi kampus & tautan ke aspirasi terkait | `audiensi`: `id`, `judul`, `tanggal`, `waktu_label`, `lokasi`, `unit_tujuan`, `pimpinan_id` (FK), `status`, `ringkasan`, `hasil`; pivot: `(audiensi_id, aspirasi_id)` | M:N `aspirasi` | Nol — menggantikan array string `relatedTicketCodes` agar integritas referensial terjaga |
| `rekomendasi_isu` | **Baru** | Bank Isu & Rekomendasi kebijakan strategis | `id`, `kode` (UQ), `judul`, `kategori_id` (FK), `cakupan_kampus`, `unit_tujuan`, `urgensi`, `status`, `isi_rekomendasi`, `dibuat_oleh_id`, timestamps | N:1 `kategori`, N:1 `pengguna` | Nol — `relatedCaseCount` dihitung dinamis dari query atau pivot opsional |
| `riwayat_ekspor` | **Baru** | Audit trail ekspor laporan PDF/XLSX/CSV | `id`, `nomor_dokumen`, `pengguna_id` (FK), `jenis_laporan`, `format`, `mode_privasi`, `label_periode`, `ringkasan_filter`, `jumlah_record`, `nama_file`, `status`, `created_at` | N:1 `pengguna` | Nol — tidak menyimpan file biner hasil ekspor |
| `agenda_parlemen` *(Opsional)* | **Baru (Fase Lanjut)** | Jadwal rapat/RDPU/sidang DPM agar dinamis di dashboard & `/agenda` | `id`, `judul`, `jenis`, `tanggal`, `waktu_label`, `lokasi`, `penyelenggara`, `status` | Berdiri sendiri | Nol — menggantikan `upcomingAgendasData` statis |

### 11.3 Conceptual Entity-Relationship Diagram (Mermaid)

```mermaid
erDiagram
    PENGGUNA ||--o| PROFIL_PENGURUS : "memiliki profil pengurus"
    PENGGUNA ||--o{ ASPIRASI : "melaporkan (pelapor_id)"
    PENGGUNA ||--o{ ASPIRASI : "menangani (penanggung_jawab_id)"
    KATEGORI ||--o{ ASPIRASI : "mengkategorikan"
    ASPIRASI ||--o| PREDIKSI_ML : "memiliki rekomendasi awal"
    KATEGORI ||--o{ PREDIKSI_ML : "prediksi kategori"
    ASPIRASI ||--o{ RIWAYAT_VALIDASI_KLASIFIKASI : "diaudit klasifikasinya"
    PENGGUNA ||--o{ RIWAYAT_VALIDASI_KLASIFIKASI : "memvalidasi"
    ASPIRASI ||--o{ LAMPIRAN : "melampirkan"
    ASPIRASI ||--o{ RIWAYAT_STATUS : "mencatat linimasa"
    PENGGUNA ||--o{ RIWAYAT_STATUS : "mengubah status"
    ASPIRASI ||--o{ RIWAYAT_PENUGASAN : "mencatat penugasan PIC"
    PENGGUNA ||--o{ RIWAYAT_PENUGASAN : "ditugaskan / menugaskan"
    ASPIRASI ||--o| SURVEI_KEPUASAN : "dinilai pelapor"
    AUDIENSI ||--o{ AUDIENSI_ASPIRASI : "terkait"
    ASPIRASI ||--o{ AUDIENSI_ASPIRASI : "dibahas dalam"
    KATEGORI ||--o{ REKOMENDASI_ISU : "mengelompokkan"
    PENGGUNA ||--o{ RIWAYAT_EKSPOR : "mengunduh laporan"

    PENGGUNA {
        int id PK
        string nama
        string email UK
        string kata_sandi
        enum peran
        string nomor_induk
        bool status_aktif
    }
    PROFIL_PENGURUS {
        int pengguna_id PK,FK
        string komisi
        string jabatan
        string fakultas
        enum ketersediaan
        int kapasitas_maksimal
    }
    KATEGORI {
        int id PK
        string nama UK
        int target_sla_hari
    }
    ASPIRASI {
        int id PK
        string kode_pelacakan UK
        string nomor_kasus UK
        string judul
        text isi
        enum mode_identitas
        bool is_rahasia
        int kategori_id FK
        int pelapor_id FK
        int penanggung_jawab_id FK
        enum status_verifikasi
        enum status
        enum urgensi
        string unit_tujuan
        string kampus
        bool dieskalasi
        datetime direspons_pertama_pada
        datetime tenggat_sla
        datetime selesai_pada
    }
    PREDIKSI_ML {
        int id PK
        int aspirasi_id UK,FK
        int prediksi_kategori_id FK
        enum prediksi_urgensi
        string prediksi_unit_tujuan
        enum status_validasi
        string model_version
    }
    RIWAYAT_VALIDASI_KLASIFIKASI {
        int id PK
        int aspirasi_id FK
        int pengguna_id FK
        enum keputusan
        text catatan
        timestamp created_at
    }
    LAMPIRAN {
        int id PK
        int aspirasi_id FK
        string nama_file
        string storage_key
        string mime_type
        int ukuran_kb
    }
    RIWAYAT_STATUS {
        int id PK
        int aspirasi_id FK
        int pengguna_id FK
        enum status
        text catatan_publik
        bool tampil_publik
        timestamp created_at
    }
    RIWAYAT_PENUGASAN {
        int id PK
        int aspirasi_id FK
        int pic_sebelumnya_id FK
        int pic_baru_id FK
        int ditugaskan_oleh_id FK
        date tenggat_tugas
        text catatan
    }
    SURVEI_KEPUASAN {
        int id PK
        int aspirasi_id UK,FK
        int skor_bintang
        text ulasan
    }
    AUDIENSI {
        int id PK
        string judul
        date tanggal
        string unit_tujuan
        enum status
    }
    AUDIENSI_ASPIRASI {
        int audiensi_id PK,FK
        int aspirasi_id PK,FK
    }
    REKOMENDASI_ISU {
        int id PK
        string kode UK
        int kategori_id FK
        string judul
        enum status
    }
    RIWAYAT_EKSPOR {
        int id PK
        string nomor_dokumen
        int pengguna_id FK
        string jenis_laporan
        string format
        string mode_privasi
    }
```

---

## 12. API Design Specification (`/api/v1`)

Seluruh endpoint dirancang berdasarkan kebutuhan UI aktual tanpa endpoint spekulatif. Format error standar: `{ "error": "...", "code": "...", "details": [...] }`.

### 12.1 Modul Authentication & Users
| Method & Endpoint | Tujuan | Request | Response Sukses | Auth & Authorization | Validasi & Error Utama |
|---|---|---|---|---|---|
| `POST /api/v1/auth/login` | Autentikasi NIM/Email + kata sandi | Body: `{ identifier, password, rememberMe? }` | `200` `{ user, message }` + Set `HttpOnly` session cookie | Publik | `identifier` & `password` wajib (min 6); `401` kredensial salah; `403` akun non-aktif; `429` rate limit |
| `POST /api/v1/auth/logout` | Mengakhiri sesi | — | `200` `{ ok: true }` + Clear cookie | Publik / Terautentikasi | Selalu idempoten |
| `GET /api/v1/auth/me` | Memeriksa sesi aktif & profil user | — | `200` `{ user }` | Terautentikasi | `401` bila sesi tidak ada / kedaluwarsa |
| `GET /api/v1/meta/categories` | Mengambil master kategori & unit tujuan untuk dropdown form | — | `200` `{ categories: [...], targetUnits: [...], campuses: [...] }` | Publik | Cacheable (`public, max-age=300`) |

### 12.2 Modul Public Aspirations & Tracking
| Method & Endpoint | Tujuan | Request | Response Sukses | Auth & Authorization | Validasi & Error Utama |
|---|---|---|---|---|---|
| `POST /api/v1/public/aspirations` | Pengajuan aspirasi baru dari `/aspirasi/kirim` + inferensi ML otomatis | `multipart/form-data` (untuk file biner nyata) atau JSON: `title`, `description`, `categoryId`, `campus`, `faculty?`, `prodi?`, `isAnonymous`, `isConfidential?`, `name?`, `nim?`, `email?`, `whatsapp?`, `attachment?` (≤5 MB, JPG/PNG/WEBP/PDF) | `201` `{ id, ticketCode, submittedAt, status }` | Publik (opsional sesi mahasiswa bila login) | `title ≥ 8`, `description ≥ 25`; jika `!isAnonymous` wajib `name`, `nim`, `faculty`; cek magic-bytes file; `400`/`413`/`415`/`429` |
| `GET /api/v1/public/aspirations/{ticketCode}` | Pelacakan publik di `/aspirasi/lacak` | Path: `ticketCode` | `200` `{ item, publicTimeline, surveySubmitted, canSubmitSurvey }` | Publik (tersanitasi ketat) | Strip identitas anonim & catatan internal (`tampil_publik=0`); `404` tiket tidak ditemukan |
| `GET /api/v1/public/aspirations` | Daftar progres publik untuk `/aspirasi/progres` | Query: `search`, `status`, `category`, `year`, `sort`, `page`, `pageSize` | `200` `{ items, pagination, facets }` | Publik (tersanitasi ketat) | Hanya aspirasi publik non-ditolak; tanpa identitas pelapor |
| `GET /api/v1/public/aspirations/statistics` | Statistik agregat publik untuk `/aspirasi/statistik` & `/aspirasi` | Query: `period?` | `200` `{ summary, categoryStats, campusDistribution, slaMetrics }` | Publik | Data agregat penuh; zero PII |
| `POST /api/v1/public/aspirations/{ticketCode}/survey` | Pengiriman survei kepuasan pasca-`Selesai` (`survei_kepuasan`) | Body: `{ skorBintang: 1..5, ulasan? }` | `201` `{ message }` | Publik (berbasis tiket selesai) / Mahasiswa pemilik | Hanya jika `status === 'Selesai'`; `409` jika sudah pernah mengisi; `400` skor di luar `1..5` |

### 12.3 Modul Dashboard & Analytics
| Method & Endpoint | Tujuan | Request | Response Sukses | Auth & Authorization | Validasi & Error Utama |
|---|---|---|---|---|---|
| `GET /api/v1/dashboard/summary` | Seluruh data dashboard Ketua Komisi (`/dashboard`) | Query: `period` (`all` \| `YYYY` \| `YYYY-MM`), `range` (`3..24`, default `6`) | `200` `DashboardSummaryResponse` (KPI, alur status, tren volume, distribusi isu, ringkasan aspirasi, alert kendala, top-5 kasus perhatian, ringkasan ML, beban tim, aktivitas terbaru, agenda mendatang) | Auth + Role: `koordinator` | Validasi format `period` & `range`; `401`/`403` |

### 12.4 Modul Aspirations Intake & ML Classification Validation (Internal)
| Method & Endpoint | Tujuan | Request | Response Sukses | Auth & Authorization | Validasi & Error Utama |
|---|---|---|---|---|---|
| `GET /api/v1/dashboard/aspirations` | Tabel Daftar Aspirasi (`/dashboard/aspirasi`) | Query: `search`, `verificationStatus`, `category`, `priority`, `period`, `dateFrom`, `dateTo`, `promoted`, `sort`, `page`, `pageSize` | `200` `PaginatedAspirationsResponse` | Auth + Role: `koordinator` | Validasi rentang tanggal `dateFrom <= dateTo`; `pageSize <= 100` |
| `GET /api/v1/dashboard/aspirations/{id}` | Detail Aspirasi + Rekomendasi ML + Riwayat (`/dashboard/aspirasi/[id]`) | Path: `id` atau `ticketCode` | `200` `AspirationDetailResponse` (termasuk 3 output ML tanpa confidence %, `classificationHistory`, `verificationHistory`, `linkedCase`, `members`, `targetUnits`) | Auth + Role: `koordinator` | `404` bila tidak ditemukan |
| `PATCH /api/v1/dashboard/aspirations/{id}` | Verifikasi (`accept`, `request_info`, `reject`) dan/atau Validasi/Koreksi ML (`validate_classification`) | Body: `{ action, category?, priority?, targetUnit?, note?, rejectionReason?, validationDecision? }` | `200` `{ ...AspirationDetailResponse, message }` | Auth + Role: `koordinator` | `reject` wajib `rejectionReason ≥ 10` & dilarang jika sudah jadi kasus (`409`); kategori & prioritas harus valid |
| `POST /api/v1/dashboard/aspirations/{id}/promote` | Promosi aspirasi menjadi kasus operasional | Body: `{ assigneeId?, priority?, slaDays?, dueDate?, note? }` | `201` `{ ...AspirationDetailResponse, caseRecord, message }` | Auth + Role: `koordinator` | `409` jika sudah punya nomor kasus atau berstatus `ditolak`; `404` jika `assigneeId` tidak valid |
| `GET /api/v1/dashboard/attachments/{attachmentId}/download` | Unduhan lampiran bukti secara aman | Path: `attachmentId` | `200` Binary stream (`Content-Disposition: attachment`) | Auth + `koordinator` ATAU `anggota` (hanya bila PIC kasus terkait) | Cegah path traversal; `403` untuk anggota non-PIC; `404` bila file tidak ada |

### 12.5 Modul Case Management, Workflow & Live Board
| Method & Endpoint | Tujuan | Request | Response Sukses | Auth & Authorization | Validasi & Error Utama |
|---|---|---|---|---|---|
| `GET /api/v1/dashboard/cases` | Tabel & Kanban Manajemen Kasus (`/dashboard/kasus`) serta Live Board (`mode=board`) | Query: `mode?`, `search`, `status`, `assignee`, `category`, `priority`, `deadline`, `escalated`, `period`, `sort`, `page`, `pageSize` | `200` `PaginatedAdvocacyCasesResponse` (atau `PaginatedCasesResponse` jika `mode=board`) | Auth + `koordinator` (penuh) / `anggota` (wajib non-board, otomatis dikunci `scopeAssigneeId = user.id`) | `403` bila `anggota` meminta `mode=board` |
| `GET /api/v1/dashboard/cases/{id}` | Detail Kasus Operasional (`/dashboard/kasus/[id]`) | Path: `id` / `caseNumber` / `ticketCode` | `200` `AdvocacyCaseDetailResponse` (termasuk `originAspiration` + ML read-only, `relatedAudiences`, `assignmentHistory`, `timeline`) | Auth + `koordinator` ATAU `anggota` (**hanya bila `penanggung_jawab_id === user.id`**) | `403 FORBIDDEN_CASE_OWNER` untuk anggota non-PIC; `404` bila tidak ada |
| `PATCH /api/v1/dashboard/cases/{id}` | Pembaruan progres, transisi status, eskalasi, penutupan kasus, dan aksi Live Board | Body: `{ status?, priority?, escalated?, escalatedTo?, note?, finalOutcome?, fromBoard? }` | `200` `{ ...AdvocacyCaseDetailResponse, message }` | Auth + `koordinator` (penuh) / `anggota` (hanya kasus miliknya; dilarang ubah `priority`, `escalated`, `fromBoard`, atau menutup kasus sesuai konfirmasi) | Validasi mesin transisi status; penutupan kasus wajib `finalOutcome ≥ 10`; `403`/`400` |
| `POST /api/v1/dashboard/cases/{id}/assign` | Penetapan / pengalihan PIC anggota (`/dashboard/penugasan` & `/kasus/[id]`) | Body: `{ assigneeId, dueDate?, note? }` | `200` `{ ...AdvocacyCaseDetailResponse, message }` | Auth + Role: `koordinator` | `assigneeId` wajib & merupakan anggota aktif; catat ke `riwayat_penugasan` & `riwayat_status` |

### 12.6 Modul Team, Audiences, Issue Bank & Reports
| Method & Endpoint | Tujuan | Request | Response Sukses | Auth & Authorization | Validasi & Error Utama |
|---|---|---|---|---|---|
| `GET /api/v1/dashboard/team` | Direktori beban kerja & kinerja anggota (`/dashboard/tim`, `/kinerja`, `/penugasan`) | Query: `period` (`all` \| `YYYY` \| `YYYY-MM`) | `200` `{ periodKey, team, unassignedActiveCount }` | Auth + Role: `koordinator` | Dihitung langsung via SQL agregasi |
| `GET /api/v1/dashboard/audiences` | Daftar log audiensi kampus (`/dashboard/audiensi`) | Query: `search?`, `status?`, `page?`, `pageSize?` | `200` `{ audiences, pagination? }` | Auth + Role: `koordinator` | — |
| `POST /api/v1/dashboard/audiences` | Mencatat log audiensi baru | Body: `{ title, date, timeLabel?, location?, targetUnit, status?, relatedTicketCodes?, summary?, outcome? }` | `201` `{ audience }` | Auth + Role: `koordinator` | `title`, `date`, `targetUnit` wajib; validasi kode tiket tertaut |
| `PATCH /api/v1/dashboard/audiences/{id}` | Memperbarui status/hasil audiensi *(tambahan bernilai tinggi)* | Body: `{ status?, outcome?, summary?, date?, timeLabel?, location? }` | `200` `{ audience }` | Auth + Role: `koordinator` | `404` bila ID tidak ada |
| `GET /api/v1/dashboard/issues` | Pemetaan isu agregat & daftar rekomendasi (`/dashboard/pemetaan-isu`, `/bank-isu`) | Query: `period?` | `200` `IssueMappingResponse` (`byCategory`, `byCampus`, `byFaculty`, `byTargetUnit`, `recommendations`, `privacyNotice`) | Auth + Role: `koordinator` | Tanpa identitas pelapor |
| `POST /api/v1/dashboard/issues` | Menambah rekomendasi baru ke Bank Isu | Body: `{ title, categoryId, campusScope?, targetUnit?, priority?, status?, recommendation }` | `201` `{ recommendation }` | Auth + Role: `koordinator` | `title` & `recommendation` wajib |
| `GET /api/v1/dashboard/reports/export` | Pratinjau laporan & unduh file PDF/XLSX/CSV (`/dashboard/laporan`) | Query: `type`, `periodPreset`, `startDate?`, `endDate?`, `privacy`, `format`, `download?`, filter kontekstual, `page`, `pageSize` | `200` JSON `ReportPreviewResponse` (jika preview) atau Binary stream + catat `riwayat_ekspor` (jika `download=1`) | Auth + Role: `koordinator` | Paksa `privacy=standar-kelembagaan` untuk `pemetaan-isu`; sanitasi formula CSV; batas maks baris PDF |
| `GET /api/v1/dashboard/reports/history` | Riwayat audit ekspor laporan | Query: `q?`, `period?`, `type?`, `format?`, `page`, `pageSize` | `200` `ExportHistoryResponse` | Auth + Role: `koordinator` | Tanpa file permanen |

---

## 13. Security Planning

1. **Password Hashing**: Menggunakan **Argon2id** (atau **Bcrypt** cost ≥ 12 agar kompatibel dengan prefix `$2a$12$` pada skema `pengguna.kata_sandi`) dengan salt unik per pengguna. Seluruh 3 hash dummy pada dump `skripsi` wajib diganti sebelum aktivasi login nyata.
2. **Authentication & Session Management**:
   - Token JWT berumur pendek atau session token bertanda tangan disimpan dalam cookie `HttpOnly; SameSite=Lax; Secure` (di HTTPS) — melarang penyimpanan secret token di `localStorage` untuk mencegah pencurian via XSS.
   - `DPM_SESSION_SECRET` / `JWT_SECRET_KEY` wajib minimal 32 byte acak dari environment variable server (fail-fast saat startup production jika kosong).
   - Nonaktifkan seluruh akun/endpoint demo (`ENABLE_DEMO_AUTH=false`) secara default pada lingkungan production.
3. **RBAC & Object-Level Authorization (IDOR Prevention)**:
   - Setiap endpoint `/api/v1/dashboard/*` wajib memverifikasi sesi dan role di server (bukan sekadar menyembunyikan menu di frontend).
   - Endpoint detail kasus (`GET/PATCH /cases/{id}`) dan unduhan lampiran wajib memeriksa `penanggung_jawab_id == current_user.id` untuk `anggota` sehingga mencegah kebocoran kasus antar-anggota (*Broken Object Level Authorization / BOLA*).
4. **Perlindungan Privasi & Kerahasiaan Mahasiswa**:
   - **Anonimitas**: Saat `mode_identitas = 'anonim'`, backend menolak menyimpan atau mengembalikan PII pelapor pada endpoint publik dan laporan standar.
   - **Kasus Rahasia (`is_rahasia`)**: Ringkasan dan detail laporan sensitif (terutama kategori PPKS/Etika) disensor secara otomatis pada listing umum, pelacakan publik, dan ekspor mode `standar-kelembagaan`.
   - **Pemetaan Isu**: Hanya mengembalikan angka agregat, tidak pernah mengembalikan identitas individu.
5. **Proteksi File Lampiran**:
   - Validasi ketat ukuran (≤ 5 MB), ekstensi, dan **magic bytes MIME** (JPG, PNG, WEBP, PDF) untuk mencegah unggahan skrip berbahaya.
   - Simpan file dengan nama acak (UUID) di direktori privat di luar folder publik web server; sajikan hanya via endpoint terautentikasi dengan header `X-Content-Type-Options: nosniff`.
6. **Validasi Input & Proteksi Injeksi**:
   - Validasi skema ketat di batas API menggunakan Pydantic v2; seluruh query MySQL memakai **parameterized queries** SQLAlchemy ORM (bebas SQL injection).
   - Sanitasi CSV Formula Injection (`=`, `+`, `-`, `@` di awal sel) dipertahankan pada generator ekspor CSV/XLSX.
7. **Rate Limiting & CORS**:
   - Rate limit ketat pada `POST /auth/login` (mis. 5 percobaan/menit per IP+identifier), `POST /public/aspirations` (mis. 5 kirim/15 menit per IP), dan `GET /public/aspirations/{ticket}` (mencegah enumerasi kode tiket).
   - CORS dikonfigurasi ketat hanya mengizinkan origin frontend resmi (`NEXT_PUBLIC_APP_URL`) dan `allow_credentials=True`.
8. **Audit Trail**: Setiap aksi krusial (verifikasi, penolakan, koreksi ML, penetapan/pengalihan PIC, eskalasi, penutupan kasus, dan ekspor laporan) menyimpan `actor_id`, timestamp UTC, dan catatan secara *append-only*.

---

## 14. Non-Functional Requirements (NFR)

### 14.1 Performance
- **Indexing MySQL**: Pertahankan seluruh index existing (`uq_aspirasi_tiket`, `idx_aspirasi_status`, `idx_aspirasi_tenggat`, `idx_riwayat_waktu`, dll.) dan tambahkan composite index strategis:
  - `(created_at, status)` pada `aspirasi` untuk mempercepat filter periode & tren bulanan dashboard.
  - `(penanggung_jawab_id, status)` pada `aspirasi` untuk query kasus per anggota & utilisasi tim.
  - `(status_verifikasi, created_at)` pada `aspirasi` untuk daftar antrean verifikasi.
  - `(status_validasi)` pada `prediksi_ml` untuk rekap status validasi ML.
- **Efficient Aggregation**: KPI dashboard dan pemetaan isu dihitung langsung via SQL `COUNT/AVG/CASE WHEN` + `GROUP BY`, bukan menarik seluruh baris tabel ke memori Python.
- **Pagination Wajib**: Semua endpoint list (`aspirations`, `cases`, `audiences`, `reports/history`, `public/aspirations`) wajib menggunakan server-side pagination dengan batas `pageSize <= 100`.
- **ML Inference & Caching**: Artefak TF-IDF + Linear SVM dimuat **sekali saat startup** (in-memory singleton). Endpoint publik `/meta/categories` dan `/public/aspirations/statistics` dapat menggunakan cache ringan (TTL 60–300 detik) yang diinvalidasi saat ada perubahan data.

### 14.2 Reliability
- **ACID Transactions**: Seluruh operasi multi-tabel dibungkus transaksi tunggal SQLAlchemy dengan rollback otomatis saat terjadi exception.
- **Graceful ML Degradation**: Jika artefak model `.joblib` belum tersedia atau error saat inferensi, pengajuan aspirasi tetap berhasil dan ditandai untuk klasifikasi manual.
- **Structured Logging**: JSON structured logging (request ID, method, path, status, latency ms, user ID, tanpa pernah mencatat password atau isi rahasia aspirasi).
- **Backup & Recovery**: Backup harian otomatis MySQL (`mysqldump --single-transaction`) + backup direktori privat lampiran dengan retensi minimal 30 hari serta uji restore berkala.

### 14.3 Maintainability
- **Modular Monolith Structure**: Pemisahan jelas antar domain (`modules/auth`, `modules/aspirations`, `modules/ml`, `modules/cases`, `modules/team`, `modules/dashboard`, `modules/reports`, dll.).
- **Schema Migration Disiplin**: Seluruh perubahan skema MySQL dikelola ketat melalui **Alembic migrations** yang *version-controlled* dan dapat di-rollback.
- **Dokumentasi API Otomatis**: OpenAPI 3.1 / Swagger UI otomatis dari FastAPI schemas.
- **Testing Strategy**: Unit test (state machine workflow, rumus KPI/SLA, sanitasi privasi, prediksi ML), integration test API + MySQL test DB (khususnya uji RBAC `401`/`403` dan BOLA ownership `anggota`), serta contract test terhadap payload yang diharapkan frontend.

---

## 15. Frontend-Backend Integration Mapping

### 15.1 Alur Integrasi Frontend ↔ Backend

```mermaid
sequenceDiagram
    participant FE as Next.js 16 Client Pages
    participant CFG as src/config/env.ts (apiUrl + API_ENDPOINTS)
    participant BFF as Next.js Rewrite / Proxy (/api/* -> /api/v1/*)
    participant BE as FastAPI Backend (/api/v1/*)
    participant DB as MySQL 8.0 + Linear SVM

    FE->>CFG: Resolusi endpoint & credentials: "include"
    CFG->>BFF: HTTP Request + HttpOnly Cookie
    BFF->>BE: Forward Request + Cookie + X-Forwarded-For
    BE->>DB: Query / TX / ML Inference
    DB-->>BE: Result
    BE-->>BFF: JSON / Binary Stream + Set-Cookie (saat login)
    BFF-->>FE: Response kompatibel dengan tipe TypeScript frontend
```

### 15.2 Matriks Integrasi Halaman/Komponen Frontend ke Backend

| Halaman / Komponen | Sumber Data Saat Ini | Endpoint Backend Target | Status | Penyesuaian Minimal Frontend yang Diperlukan |
|---|---|---|---|---|
| `/login` (`LoginForm.tsx`) | Next API demo `POST /api/auth/login` | `POST /api/v1/auth/login` | Siap struktur | Matikan preset demo di prod (`NEXT_PUBLIC_ENABLE_DEMO_AUTH=false`); sesuaikan pemetaan role `koordinator` ↔ `ketua_komisi` (atau adapter di backend response). |
| `/register` (`RegisterForm.tsx`) | Client-only throw error | *(Opsional)* `POST /api/v1/auth/register` bila diaktifkan | Perlu konfirmasi | Pertahankan pesan registrasi terpusat Sekretariat **atau** sambungkan jika registrasi mandiri mahasiswa diaktifkan. |
| `AuthContext` & `/dashboard/akun` | Next API `/api/auth/me`, `/logout` | `GET /api/v1/auth/me`, `POST /api/v1/auth/logout` | Siap struktur | Nol perubahan UI; cukup arahkan path/proxy API. |
| `/aspirasi/kirim` | Next API `POST /api/public/aspirations` (JSON, tanpa file biner & tanpa email/WA) | `POST /api/v1/public/aspirations` (`multipart/form-data`) + `GET /api/v1/meta/categories` | Perlu penyesuaian ringan | Ubah payload dari JSON ke `FormData` agar file lampiran biner, `email`, dan `whatsapp` benar-benar terkirim; muat kategori dari API agar sinkron dengan DB & ML. |
| `/aspirasi/lacak` | Hybrid: `GET /api/public/aspirations/[ticket]` + fallback statis | `GET /api/v1/public/aspirations/{ticket}` + *(opsional)* `POST .../survey` | Siap struktur | Hapus fallback data statis saat backend aktif; tampilkan `publicTimeline` dari `riwayat_status` dan (opsional) form survei bintang 1–5 saat `Selesai`. |
| `/aspirasi`, `/aspirasi/progres`, `/aspirasi/statistik` | 100% statis (`aspirations.data.ts`) | `GET /api/v1/public/aspirations`, `GET /api/v1/public/aspirations/statistics` | Belum terhubung API | Ganti pembacaan `getLocalizedAspirationData` dengan fetch + state loading/empty/error. |
| `/dashboard` | Next API `/api/dashboard/summary` | `GET /api/v1/dashboard/summary` | Siap struktur | Pertahankan kontrak `DashboardSummaryResponse` yang identik agar **0 perubahan layout**; hilangkan badge `Data Simulasi Operasional` saat `isSimulationDataset = false`. |
| `/dashboard/aspirasi` & `/aspirasi/[id]` | Next API `/api/dashboard/aspirations*` | `GET/PATCH /api/v1/dashboard/aspirations*`, `POST .../promote`, `GET .../attachments/{id}/download` | Siap struktur | Tambahkan tautan unduh lampiran aman; saat `mlClassification.available = true`, `MlRecommendationCard` otomatis berganti dari `Data Demonstrasi UI` menjadi `Rekomendasi Model`. |
| `/dashboard/kasus`, `/kasus/[id]`, `/live-board` | Next API `/api/dashboard/cases*` | `GET/PATCH /api/v1/dashboard/cases*`, `POST .../assign` | Siap struktur | Kontrak respons tetap kompatibel; loading/empty/error state sudah tersedia di seluruh halaman. |
| `/dashboard/penugasan`, `/tim`, `/kinerja` | Next API `/api/dashboard/team`, `/cases*` | `GET /api/v1/dashboard/team`, `POST /api/v1/dashboard/cases/{id}/assign` | Siap struktur | Nol perubahan desain UI. |
| `/dashboard/audiensi` | Next API `/api/dashboard/audiences` | `GET/POST/PATCH /api/v1/dashboard/audiences` | Siap struktur | Opsional tambahkan aksi ubah status audiensi di fase lanjut. |
| `/dashboard/bank-isu` & `/pemetaan-isu` | Next API `/api/dashboard/issues` | `GET/POST /api/v1/dashboard/issues` | Siap struktur | Nol perubahan desain UI. |
| `/dashboard/laporan` | Next API `/api/dashboard/reports/export` & `/history` | `GET /api/v1/dashboard/reports/export`, `GET /api/v1/dashboard/reports/history` | Siap struktur | Kontrak preview JSON & binary blob download dipertahankan identik. |
| `/kontak` & Halaman Kelembagaan Lain (`/profil`, `/agenda`, `/dokumen`, `/kinerja`, `/publikasi`) | Statis TS / simulasi client | Di luar inti Aspirasi (Fase Opsional / CMS) | Tetap statis pada Fase 1 | Tidak memblokir peluncuran sistem aspirasi & advokasi utama. |

---

## 16. Risiko dan Potensi Masalah

| Kategori | Risiko / Potensi Masalah | Dampak | Strategi Mitigasi |
|---|---|---|---|
| **Data & ML** | **Ketidakcocokan label kategori** antara dataset training Linear SVM, tabel `kategori` DB (5 kategori), dan dropdown frontend (6–7 kategori). | Prediksi ML gagal dipetakan ke `kategori_id` atau menghasilkan kategori tidak valid di UI. | Bekukan 1 daftar kategori kanonik sebelum melatih model & membuat migrasi DB; jadikan `GET /api/v1/meta/categories` satu-satunya sumber dropdown frontend. |
| **Data & Waktu** | **Selisih zona waktu +7 jam (UTC vs WIB)** pada kolom `DATETIME` vs `TIMESTAMP` seperti pada seed `aspirasi` id `1`. | KPI *Fast Response Time*, *Durasi Penyelesaian*, dan deteksi *SLA Breach* meleset hingga 7 jam. | Terapkan kebijakan ketat: semua timestamp disimpan dalam UTC (`timezone.utc`) di Python & MySQL; konversi WIB (`Asia/Jakarta`) hanya saat formatting UI & laporan PDF/XLSX. |
| **Keamanan** | **Kebocoran data antar-anggota (IDOR/BOLA)** atau akses langsung ke file lampiran sensitif (PPKS/anonim) melalui URL `/uploads/...`. | Pelanggaran privasi mahasiswa & otorisasi internal. | Simpan file di storage privat di luar webroot; wajibkan endpoint unduh terautentikasi + cek kepemilikan `penanggung_jawab_id == user.id` di level service. |
| **Keamanan** | **Hash password dummy** di dump `skripsi` atau `ENABLE_DEMO_AUTH=true` terbawa ke production. | Celah pengambilalihan akun pengurus. | Buat skrip seed bcrypt/Argon2id resmi; matikan demo auth secara default saat `APP_ENV=production`. |
| **Ketersediaan ML** | Artefak `.joblib` hilang, versi scikit-learn tidak cocok, atau teks aspirasi terlalu pendek/noise saat inferensi. | Kegagalan saat mahasiswa menekan tombol kirim aspirasi. | Pin versi `scikit-learn` & `joblib` pada `requirements.txt`/`pyproject.toml`; bungkus inferensi dalam `try/except` dengan fallback `status_inferensi='gagal'` agar submit tetap sukses. |
| **Kinerja** | Ekspor PDF/XLSX jumlah baris besar atau agregasi dashboard tanpa index memperlambat server. | Timeout request saat periode panjang (`Semua Periode`). | Terapkan index komposit MySQL, batas baris PDF (`2.500`), streaming response XLSX/CSV, dan paginasi ketat. |

---

## 17. Rekomendasi Pengembangan & Poin yang Perlu Dikonfirmasi

> [!CAUTION]
> **Keputusan Wajib Sebelum Masuk Tahap Implementasi:** Mohon konfirmasi 6 poin berikut agar desain skema migrasi, RBAC, dan integrasi ML tidak mengandung asumsi sepihak:

1. **Taksonomi Kategori Kanonik (5 Kategori DB vs 6 Kategori UI)**:
   - Mana daftar kategori final yang sesuai dengan dataset training model **Linear SVM + TF-IDF** Anda? (5 kategori pada tabel `kategori` MySQL `skripsi`, 6 kategori pada `SYSTEM_CATEGORIES` frontend, atau daftar gabungan baru?)
2. **Pemodelan Entitas Aspirasi vs Kasus (Opsi A vs Opsi B)**:
   - Apakah Anda menyetujui **Opsi A** (memperluas tabel `aspirasi` existing dengan `status_verifikasi`, `nomor_kasus`, dan tabel audit `riwayat_penugasan`, tanpa tabel `kasus_advokasi` terpisah), atau membutuhkan **Opsi B** (tabel `kasus_advokasi` terpisah karena satu/banyak aspirasi perlu digabung ke satu kasus)?
3. **Kewenangan Anggota Komisi (`anggota`) untuk Menutup Kasus & Mengoreksi ML**:
   - Di frontend saat ini, **hanya Ketua Komisi** yang boleh menutup kasus (`Selesai`/`Ditutup`) dan memvalidasi/mengoreksi ML, sedangkan pada dump SQL `riwayat_status` id `4`, akun `anggota` tercatat menutup kasus menjadi `Selesai`. Mana aturan final yang berlaku di DPM UMS?
4. **Format Kode Pelacakan Resmi**:
   - Apakah format tiket final mengikuti dump DB (`TRK-2026-0001`) atau format portal saat ini (`ASP-UMS-2026-0412`)?
5. **Aktivasi Fitur Survei Kepuasan (`survei_kepuasan`) & Registrasi Mandiri (`/register`)**:
   - Apakah form survei bintang 1–5 di `/aspirasi/lacak` (untuk tiket `Selesai`) akan diaktifkan pada Fase Integrasi agar KPI *Student Satisfaction* terisi dari data nyata? Dan apakah `/register` tetap ditutup (aktivasi manual Sekretariat) atau perlu endpoint registrasi mahasiswa?
6. **Cakupan Portal Publik Non-Aspirasi & Form Kontak**:
   - Apakah halaman profil/agenda/dokumen/publikasi/kontak tetap menggunakan data statis pada tahap awal agar fokus penuh pada **Sistem Manajemen Aspirasi & Advokasi Komisi I**, atau ada modul publik tertentu (misal `agenda_parlemen` & `pesan_kontak`) yang ingin langsung dimasukkan ke backend?

---

## 18. Roadmap Implementasi Bertahap

Setiap fase menghasilkan keluaran yang dapat diuji secara terpisah tanpa memutus frontend yang sudah berjalan:

| Fase | Fokus Pekerjaan | Deliverables Utama | Kriteria Selesai (Definition of Done) |
|---|---|---|---|
| **Fase 0 — Finalisasi Keputusan & Kontrak** | Persetujuan 6 poin konfirmasi, pembekuan skema final & taksonomi kategori ML | Dokumen kontrak API disetujui + daftar label final Linear SVM | Seluruh ambiguitas DB vs UI disepakati |
| **Fase 1 — Fondasi Backend, DB & Auth** | Setup proyek FastAPI Modular Monolith, koneksi MySQL 8.0 (`skripsi`), migrasi Alembic non-destruktif, modul `auth`, `users`, `rbac` | Migrasi Alembic terverifikasi, `POST /auth/login`, `/logout`, `/me`, seeding akun aman (Argon2id/Bcrypt) | Login/logout cookie `HttpOnly` jalan, tes RBAC `401`/`403` lulus |
| **Fase 2 — Intake Publik, Lampiran & Integrasi ML (HITL)** | Modul `aspirations`, penyimpanan lampiran privat, modul `ml` (TF-IDF + Linear SVM `.joblib`), modul `classification` | `POST/GET /public/aspirations*`, `GET/PATCH /dashboard/aspirations*`, validasi & audit koreksi ML, download lampiran aman | Aspirasi baru menghasilkan 3 rekomendasi SVM nyata (tanpa confidence %), koreksi tercatat di histori |
| **Fase 3 — Manajemen Kasus, Workflow & Tim** | Modul `cases`, `workflow` state machine, `team`, `riwayat_penugasan` | `POST .../promote`, `GET/PATCH /dashboard/cases*`, `POST .../assign`, `GET /dashboard/team`, Live Board | Siklus lengkap *Masuk → Ditutup* jalan; *object-level ownership* `anggota` teruji 100% |
| **Fase 4 — Dashboard Analitik, Audiensi, Bank Isu & Laporan** | Modul `dashboard`, `audiences`, `issues`, `reports` (PDF/XLSX/CSV + 2 mode privasi), `riwayat_ekspor`, survei kepuasan | `GET /dashboard/summary`, CRUD audiensi & bank isu, ekspor PDF/XLSX/CSV + audit history | Seluruh widget `/dashboard` & 5 jenis laporan terisi 100% data MySQL tanpa mock |
| **Fase 5 — Integrasi Frontend & Hardening** | Penautan Next.js ke FastAPI (via BFF Proxy / `API_ENDPOINTS`), upload `FormData` `/aspirasi/kirim`, hubungkan `/aspirasi/progres` & `/statistik`, rate limiting, security & load test | Integrasi end-to-end tanpa redesign UI, panduan deployment & backup MySQL | Seluruh skenario uji Publik, Ketua Komisi, dan Anggota Komisi lulus tanpa error & bebas kebocoran data |
