# Official Business Rules — Pengajuan & Pelacakan Aspirasi Mahasiswa
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

| Atribut Dokumen | Keterangan |
| :--- | :--- |
| **Versi** | `1.0` (Phase 2.2.0 — Tahap 2: Business Rules, Data Model Target & API Contract Finalization) |
| **Tanggal** | 2026-12-01 |
| **Status Dokumen** | Acuan Resmi Aturan Bisnis & Spesifikasi Target Sebelum Tahap 3 (Data Model) & Tahap 4 (Implementasi) |
| **Dokumen Terkait** | [PRD](./PRD.md) · [Architecture](./architecture.md) · [API Contract](./api-contract.md) |
| **Basis Audit Aktual** | Commit `1568567` (`20` tabel MySQL, `5` revisi Alembic `47c83f604605`, `11` path / `13` operasi API aktif, `66/66` test lulus) |

---

## 1. Tujuan, Ruang Lingkup & Klasifikasi Keputusan

Dokumen ini mengunci aturan bisnis, spesifikasi field formulir, tata kelola master data, privasi & anonimitas, keamanan anti-spam, mekanisme pelacakan, serta transisi status workflow untuk fitur **Pengajuan dan Pelacakan Aspirasi Mahasiswa DPM UMS**.

### 1.1 Konvensi Status Keputusan Bisnis
Seluruh aturan pada dokumen ini menggunakan tepat tiga label klasifikasi:

| Label | Makna |
| :--- | :--- |
| **`DECIDED`** | Keputusan bisnis yang telah disepakati pemilik proyek dan wajib diterapkan pada Tahap 3–4. |
| **`PROPOSED`** | Rekomendasi teknis yang selaras dengan arsitektur backend, namun masih perlu ditinjau kesesuaian akhirnya pada Tahap 3 (Data Model) sebelum dimigrasi/diimplementasikan. |
| **`OPEN`** | Item yang masih menunggu penentuan data resmi atau keputusan lanjutan dan **tidak boleh** diasumsikan sepihak sebagai `DECIDED`. |

### 1.2 Pemisahan Kondisi Aktual vs Target
- **`[Implemented]`:** Sudah berjalan di source code backend aktual (`app/`) dan terverifikasi pengujian.
- **`[Target — Tahap 3/4]` / `[Planned]`:** Desain bisnis/teknis yang belum diimplementasikan di kode atau skema database saat ini.

> [!IMPORTANT]
> Antarmuka frontend yang ada saat ini bersifat **template prototipe** dan **bukan** sumber kebenaran akhir bagi aturan bisnis, validasi, maupun daftar master data. Sumber kebenaran aturan validasi berada pada **backend**.

---

## 2. Aturan Bisnis Kategori Aspirasi & Klasifikasi Awal

**Status: `DECIDED` (alur proses & tanpa pilihan mahasiswa) · `OPEN` (daftar final kategori & training ML)**

1. **Mahasiswa Tidak Memilih Kategori (`DECIDED`):**
   - Pada formulir pengiriman aspirasi publik (`POST /api/v1/public/aspirations` `[Planned]`), mahasiswa **tidak** memilih kategori aspirasi secara manual.
   - Kategori, prioritas (`urgensi`), dan unit tujuan ditetapkan melalui **klasifikasi Machine Learning (Linear SVM + TF-IDF)** dan/atau **verifikasi serta koreksi oleh Ketua Komisi I** (Human-in-the-Loop).
2. **Kategori Bersifat Data-Driven & Dikelola Ketua Komisi I (`DECIDED`):**
   - Enam baris awal pada tabel `kategori` ([app/models/seed.py](../app/models/seed.py#L97-L128)) yang saat ini disajikan oleh `GET /api/v1/meta/categories` (`[Implemented]`) hanyalah data seed awal untuk fondasi dan pengujian — **bukan** daftar final label training ML.
   - Penyesuaian, penambahan, penonaktifan, dan pemeliharaan master kategori dilakukan oleh **Ketua Komisi I (`koordinator`)** melalui fitur master data berbasis permission granular (`master.kategori.manage`).
3. **Prioritas Integrasi ML & Konsekuensi `kategori_id NULLABLE` (`DECIDED` urutan · `PROPOSED` skema):**
   - Pipeline integrasi klasifikasi ML dibangun dan dihubungkan lebih dulu sebelum training dataset kategori final dibekukan.
   - Karena mahasiswa tidak mengirim kategori dan aspirasi **wajib tetap tersimpan** saat model ML belum dilatih atau mengalami kegagalan inferensi (*graceful degradation*), kolom `aspirasi.kategori_id` direncanakan diubah dari `NOT NULL` menjadi **`NULLABLE`** pada Tahap 3 (`PROPOSED`).

---

## 3. Spesifikasi Field Formulir Pengajuan & Tiga Model Pengiriman

### 3.1 Tiga Model Pengiriman Aspirasi (`DECIDED`)

Sistem mendukung tepat **3 model pengiriman** dengan perilaku identitas dan pelacakan sebagai berikut:

| Model Pengiriman | Kondisi Autentikasi | `is_anonymous` | `pelapor_id` (`user_id`) | Sumber Identitas | Mekanisme Pelacakan |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **Model 1 — Anonim** | Tanpa login **atau** sudah login | `true` | `NULL` (tanpa login) atau `user.id` (bila login) | UI hanya tampilkan **Email** & **WhatsApp** (keduanya **opsional**) | Tanpa login: **Nomor Tiket + Kode Akses Rahasia** (aktif hingga `Selesai + 30 hari`). Bila login: tersimpan permanen di akunnya. |
| **Model 2 — Non-Anonim Tanpa Login** | Tanpa login | `false` | `NULL` | Diisi opsional oleh mahasiswa di formulir | **Nomor Tiket + Kode Akses Rahasia** (aktif hingga `Selesai + 30 hari`). |
| **Model 3 — Non-Anonim Dengan Login** | Sudah login (cookie sesi + CSRF valid) | `false` | `user.id` | **Auto-fill otomatis** dari data pendaftaran / profil akun mahasiswa (tidak perlu mengetik ulang) | **Riwayat permanen pada akun mahasiswa** (`pelapor_id`), tanpa batas kedaluwarsa 30 hari. |

> [!NOTE]
> **Pemisahan `user_id` (`pelapor_id`) dan `is_anonymous` (`DECIDED`):**
> Anonimitas tidak sama dengan ketiadaan relasi akun. Jika mahasiswa yang sudah login memilih mengirim secara **Anonim**, `pelapor_id` tetap terisi agar riwayat aspirasi tersimpan permanen pada akun pelapor, **tetapi** seluruh identitas pribadi pelapor tidak ditampilkan kepada petugas penanganan dan dilarang bocor melalui API daftar, detail, ekspor, maupun dashboard.

### 3.2 Matriks Aturan Identitas & Kontak Pelapor (`DECIDED`)

| Field Identitas / Kontak | Model 2: Non-Anonim Tanpa Login | Model 3: Non-Anonim Dengan Login | Model 1: Anonim (`is_anonymous = true`) | Aturan Validasi Backend |
| :--- | :---: | :---: | :---: | :--- |
| **Nama lengkap** | **Opsional** (`NULL` diizinkan) | Auto-fill dari profil akun | Opsional / tidak tampil di UI (`NULL` diizinkan) | Min. 2, maks. 150 karakter bila diisi. |
| **NIM** | **Opsional** (`NULL` diizinkan) | Auto-fill dari profil akun | Opsional / tidak tampil di UI (`NULL` diizinkan) | Format resmi NIM UMS (`3–30` karakter alfanumerik aman) bila diisi. Bila NIM dan email mahasiswa keduanya diisi pada mode non-anonim, bagian `<nim>` harus cocok (*case-insensitive*). |
| **Email mahasiswa UMS** | **Opsional** (`NULL` diizinkan) | Auto-fill dari profil akun | **Opsional** (tampil di UI, boleh dikosongkan/`NULL`) | Bila diisi (pada non-anonim maupun anonim), wajib mengikuti format resmi **`nim@student.ums.ac.id`**. |
| **Nomor WhatsApp aktif** | **Opsional** (`NULL` diizinkan) | Auto-fill dari profil akun | **Opsional** (tampil di UI, boleh dikosongkan/`NULL`) | Bila diisi, nomor telepon/WhatsApp valid (`8–30` karakter digit/`+`/`-`/spasi). |
| **Fakultas** | **Opsional** (`NULL` diizinkan) | Auto-fill / opsional | Opsional / tidak tampil di UI (`NULL` diizinkan) | Relasi ke master data `fakultas` (`fakultas_id` aktif & non-deleted); bukan syarat wajib pengajuan. |
| **Program studi** | **Opsional** (`NULL` diizinkan) | Auto-fill / opsional | Opsional / tidak tampil di UI (`NULL` diizinkan) | Relasi ke master data `program_studi` (`program_studi_id` aktif & non-deleted); jika `fakultas_id` juga diisi, wajib memenuhi `program_studi.fakultas_id == fakultas_id`. |

### 3.3 Spesifikasi Lengkap Seluruh Field Aspirasi

| Field / Atribut | Klasifikasi Sumber | Status Keputusan | Tipe & Validasi Target | Kolom DB Aktual / Target |
| :--- | :--- | :---: | :--- | :--- |
| `judul` | **Wajib diisi mahasiswa** | `DECIDED` | `string`, `min=8`, `max=255` | `aspirasi.judul` `[Implemented — ORM]` |
| `isi` | **Wajib diisi mahasiswa** | `DECIDED` | `string`, `min=25`, `max=10000` | `aspirasi.isi` `[Implemented — ORM]` |
| `pilihan_lokasi` (`lokasi_id` / `lokasi_lainnya`) | **Opsional diisi mahasiswa** (3 pilihan eksklusif) | `DECIDED` (konsep) · `PROPOSED` (kolom) | Lihat aturan mutual-exclusivity §5.2 | Target Tahap 3: `aspirasi.lokasi_id` (`FK -> lokasi_kejadian.id NULL`), `aspirasi.lokasi_lainnya` (`VARCHAR(200) NULL`) |
| `tanggal_kejadian` | **Opsional diisi mahasiswa** | `DECIDED` | `date` (`YYYY-MM-DD`, tidak boleh tanggal masa depan `<= UTC/WIB hari ini`); bila kosong, sistem mengacu tanggal masuk aduan (`created_at`) | Target Tahap 3: `aspirasi.tanggal_kejadian` (`DATE NULL`) |
| `is_anonymous` / `mode_identitas` | **Wajib ditentukan mahasiswa** (default `false` / non-anonim) | `DECIDED` | Boolean / enum (`anonim` vs `teridentifikasi`) | `aspirasi.mode_identitas` `[Implemented — ORM]` |
| `nama_pelapor`, `nim_pelapor`, `email_pelapor`, `whatsapp_pelapor` | **Opsional (Model 1 & 2) / Auto-fill login (Model 3)** | `DECIDED` | Mengikuti tabel §3.2 | `aspirasi.{nama,nim,email,whatsapp}_pelapor` `[Implemented — ORM]` |
| `fakultas_id`, `program_studi_id` | **Opsional diisi mahasiswa / Auto-fill login** | `DECIDED` (opsional & master) · `PROPOSED` (FK) | FK ke master aktif `fakultas` & `program_studi`; konsisten bila keduanya diisi | Target Tahap 3: FK nullable pada `aspirasi` (dan profil mahasiswa) |
| `lampiran` (file bukti) | **Opsional diunggah mahasiswa** | `DECIDED` | Maks. `5 MB`, ekstensi whitelist (`jpg`, `jpeg`, `png`, `webp`, `pdf`), verifikasi **magic bytes** header biner, nama file acak UUID di luar webroot (`url_file = NULL`) | `lampiran` `[Implemented — ORM]` |
| `captcha_token` | **Wajib diisi klien publik** (tidak disimpan di DB) | `DECIDED` | Token Cloudflare Turnstile diverifikasi *server-side* sebelum penyimpanan | Tidak disimpan di DB (ephemeral verification) |
| `kategori_id` | **Dihasilkan ML / Diverifikasi Pengurus** | `DECIDED` (proses) · `PROPOSED` (`NULLABLE`) | Tidak diterima dari mahasiswa saat submit; diisi ML bila berhasil atau oleh Ketua Komisi I | `aspirasi.kategori_id` (Target Tahap 3: diubah menjadi `NULLABLE`) |
| `urgensi` | **Dihasilkan ML / Diverifikasi Pengurus** | `DECIDED` | Enum `Rendah`, `Sedang`, `Tinggi`, `Kritis` (default awal `Sedang`) | `aspirasi.urgensi` `[Implemented — ORM]` |
| `unit_tujuan` / `unit_tujuan_id` | **Dihasilkan ML / Diverifikasi Pengurus** | `DECIDED` (proses & master FK) | Tidak diisi mahasiswa; ditetapkan oleh ML / Ketua Komisi I | `aspirasi.unit_tujuan` & `aspirasi.unit_tujuan_id` (`1a2b3c4d5e09`) `[Implemented — ORM]` |
| `kode_pelacakan` | **Dihasilkan Sistem** | `DECIDED` (unik & arsip) · `PROPOSED` (format) | Unik (`uq_aspirasi_tiket`); format usulan `ASP-UMS-YYYY-NNNN` (`PROPOSED`) | `aspirasi.kode_pelacakan` `[Implemented — ORM]` |
| `kode_akses_hash` & `kode_akses_expires_at` | **Dihasilkan Sistem** (khusus pengiriman tanpa login) | `DECIDED` (2 faktor & retensi 30h pasca-selesai) · `PROPOSED` (kolom) | Hash kriptografis (Argon2id/HMAC-SHA256); plaintext ditampilkan 1x saat submit berhasil; `expires_at` dihitung saat status menjadi `Selesai` (`+30 hari`) | Target Tahap 3: kolom baru pada `aspirasi` |
| `status` & `status_verifikasi` | **Dihasilkan Sistem / Diubah Pengurus** | `DECIDED` | Awal: `status = Diterima`, `status_verifikasi = menunggu_verifikasi` | `aspirasi.status`, `aspirasi.status_verifikasi` `[Implemented — ORM]` |
| `is_publik` & `alasan_pembatasan_publik` | **Dihasilkan Sistem / Diubah Pengurus** | `DECIDED` (`is_publik`) · `PROPOSED` (`alasan_pembatasan_publik`) | Default **`is_publik = false`**; diubah menjadi `true` hanya setelah disetujui publikasi | Target Tahap 3: kolom baru pada `aspirasi` |
| `is_rahasia` | **Dievaluasi Tahap 3** | **`PROPOSED`** | Kolom sudah ada di migrasi awal (`default=False`), berpotensi tumpang tindih dengan `is_publik`; lihat analisis §4.2 | `aspirasi.is_rahasia` `[Implemented — ORM]` |
| `ip_pengirim_hash` | **Dihasilkan Sistem** | `DECIDED` (retensi 30 hari) · `PROPOSED` (kolom) | `HMAC-SHA256(IP_HASH_SECRET, client_ip)` (`CHAR(64) NULL`), dihapus (`SET NULL`) otomatis setelah 30 hari | Target Tahap 3: kolom baru pada `aspirasi` |

---

## 4. Aturan Anonimitas, Akses Kontak & Visibilitas Publik

### 4.1 Batas Akses Identitas & Kontak (`DECIDED`)

| Aktor / Saluran | Identitas Pribadi (`nama`, `nim`, `pelapor_id`) pada Mode Anonim | Kontak Sukarela (`email`, `whatsapp`) pada Mode Anonim | Identitas & Kontak pada Mode Non-Anonim | Kode Akses Rahasia | `ip_pengirim_hash` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Publik / Halaman `/aspirasi/progres`** | **Dilarang tampil** | **Dilarang tampil** | **Dilarang tampil** | **Dilarang tampil** | **Dilarang tampil** |
| **Pelacakan Publik (Tiket + Kode Akses)** | **Dilarang tampil** | **Dilarang tampil** | **Dilarang tampil** | Hanya input verifikasi (tidak dikembalikan) | **Dilarang tampil** |
| **Pemilik Akun Login (`pelapor_id == user.id`)** | Boleh lihat riwayat miliknya sendiri | Boleh lihat miliknya sendiri | Boleh lihat miliknya sendiri | Tidak diperlukan (akses via akun) | **Dilarang tampil** |
| **Anggota Komisi I (`anggota`, PIC kasus terkait)** | **Dilarang tampil** (disensor) | **Diizinkan khusus PIC kasus terkait** untuk konfirmasi tindak lanjut | Diizinkan khusus kasus yang ditugaskan kepadanya (BOLA) | **Dilarang tampil** | **Dilarang tampil** |
| **Anggota Komisi I (Bukan PIC)** | **Dilarang** (`403 FORBIDDEN_CASE_OWNER`) | **Dilarang** (`403`) | **Dilarang** (`403`) | **Dilarang** | **Dilarang** |
| **Ketua Komisi I (`koordinator`)** | **Dilarang tampil pada tampilan penanganan** | **Diizinkan** untuk konfirmasi tindak lanjut | Diizinkan penuh untuk verifikasi & advokasi | **Dilarang tampil** | **Dilarang tampil** |
| **Ekspor Laporan `standar-kelembagaan`** | **Disensor penuh** | **Disensor penuh** | **Disensor penuh** | **Dilarang tampil** | **Dilarang tampil** |
| **Log Aplikasi (JSON Logs)** | **Dilarang dicatat** | **Diredaksi (`SensitiveDataFilter`)** | **Diredaksi (`SensitiveDataFilter`)** | **Dilarang dicatat & diredaksi** | Tidak perlu dicatat |

> [!CAUTION]
> **Perlindungan Khusus Email Mode Anonim:** Karena format email mahasiswa UMS memuat NIM (`nim@student.ums.ac.id`), saat pelapor anonim mencantumkan email secara sukarela, endpoint internal harus menyajikannya **terpisah pada kanal/field kontak tindak lanjut terbatas** hanya bagi `koordinator` dan `anggota` PIC kasus terkait, serta **wajib** mengecualikannya dari endpoint daftar, pencarian teks, ekspor standar, dashboard agregat, dan log aplikasi.

### 4.2 Visibilitas Publik (`is_publik`) vs Analisis `is_rahasia`

1. **`is_publik` — Pengendali Utama Publikasi (`DECIDED`):**
   - **Default: `is_publik = false`** (*privacy by default*). Aspirasi yang baru masuk **tidak otomatis muncul** di halaman publik (`/aspirasi/progres`).
   - Hanya aspirasi yang secara eksplisit disetujui untuk publikasi oleh Ketua Komisi I (`is_publik = true`) yang boleh muncul pada daftar publik.
   - **Konten Publikasi Aduan (*Workflow Tracking*):** Halaman publik hanya menampilkan ringkasan non-sensitif dan **rangkaian tindakan yang telah dilakukan Komisi I** (`riwayat_status` dengan `tampil_publik = true`), **tanpa** identitas pelapor, email, WhatsApp, kode akses rahasia, **Unit Tujuan internal**, maupun informasi rahasia. Pelacakan publik 2 faktor juga mengecualikan field `unit_tujuan` dari respons.
   - Jika aspirasi ditutup/dibatasi dari publikasi karena alasan keamanan atau kerahasiaan (`is_publik = false`), pengurus dapat mencatat alasannya secara opsional pada `alasan_pembatasan_publik` (`PROPOSED`).
2. **Evaluasi `is_rahasia` (`PROPOSED` — Bukan `DECIDED`):**
   - Hasil audit Tahap 1 mencatat bahwa kolom `aspirasi.is_rahasia` (`BOOLEAN DEFAULT 0`) **sudah ada** pada migrasi awal `25c9063f2f1b` dan model [aspirations/models.py](../app/modules/aspirations/models.py#L153-L158).
   - Kolom `is_rahasia` **tidak dinaikkan menjadi `DECIDED`** karena berpotensi tumpang tindih dengan `is_publik`.
   - **Perbedaan kebutuhan bisnis yang diusulkan untuk dievaluasi pada Tahap 3 (`PROPOSED`):**
     - `is_publik` mengatur **apakah aspirasi tampil di portal transparansi publik** (keputusan kurasi eksternal oleh Komisi I).
     - `is_rahasia` (jika tetap dipertahankan) menandai **klasifikasi kerahasiaan internal tingkat tinggi** (mis. laporan PPKS, ancaman keamanan, intimidasi) yang juga memicu penyensoran narasi rinci pada ekspor laporan internal maupun pembatasan pengungkapan detail pada pelacakan.
     - Apabila pada Tahap 3 disepakati bahwa seluruh pembatasan tersebut cukup diwakili oleh `is_publik = false` + `alasan_pembatasan_publik` + kebijakan RBAC, maka `is_rahasia` dapat dibiarkan non-aktif/tidak dipakai pada kontrak API baru tanpa merusak migrasi historis.

---

## 5. Tata Kelola Master Data Formulir & Kedudukan `super_admin`

### 5.1 Kewenangan Pengelolaan Master Data oleh Ketua Komisi I (`DECIDED`)

- Pengelolaan master data yang digunakan pada formulir aspirasi (**`fakultas`**, **`program_studi`**, **`lokasi_kejadian`**, dan **`kategori`**) merupakan tanggung jawab **Ketua Komisi I (`koordinator`)** dan ditegakkan di backend melalui permission RBAC granular (`master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage`), bukan semata pemeriksaan nama role.
- Ketua Komisi I berwenang menambah, melihat/mencari, mengubah, serta menonaktifkan/mengarsipkan (soft delete) data master yang tidak lagi digunakan, dengan perlindungan penuh agar data master yang sudah direferensikan oleh data operasional/aspirasi tidak dihapus permanen.
- Anggota Komisi I (`anggota`), Mahasiswa (`mahasiswa`), maupun role lain **tidak otomatis** memiliki hak mengelola master data formulir tanpa permission eksplisit.
- **Kedudukan Peran `super_admin` (`DECIDED` pemisahan · `OPEN` rincian tugas tambahan):**
  - `super_admin` tetap dipertahankan sebagai role tersendiri dalam sistem (terpisah dari operasional Komisi I dan tidak memiliki izin operasional Komisi I).
  - `super_admin` **bukan** pengelola otomatis master data formulir aspirasi maupun akses dashboard Komisi I (`dashboard.view` ditegakkan eksplisit via `role_permissions` tanpa *bypass* `super_admin`). Rincian kewenangan tambahan `super_admin` di luar `user.manage` tetap berstatus **`OPEN` / belum ditentukan** (tidak boleh dikarang).
- **Kebijakan Data Awal (`DECIDED`):**
  - Tabel master operasional **`fakultas`**, **`program_studi`**, dan **`lokasi_kejadian`** dibiarkan **kosong pada awal deployment** agar diisi, ditambah, diubah, dan dinonaktifkan langsung oleh **Ketua Komisi I (`koordinator`)**.
  - Khusus untuk **pengujian otomatis (`test/`)**, diperbolehkan menyisipkan fixture data uji realistis sesuai lingkungan UMS pada database testing terisolasi (`db_pengaduan_aspirasi_pytest`).
- **Master `kampus` Dihapus (`DECIDED`):** Kebutuhan lokasi kampus sudah diwakilkan oleh master **`lokasi_kejadian`**.

### 5.2 Ringkasan 5 Domain Master Data

| Master Data | Status | Pengelola | Kebijakan Data Isi | Catatan Relasi |
| :--- | :---: | :---: | :--- | :--- |
| **`fakultas`** | `DECIDED` | Ketua Komisi I (`koordinator` · `master.fakultas.manage`) | Kosong saat awal; diisi Ketua Komisi I *(12 fakultas di frontend hanya acuan awal)* | Induk bagi `program_studi`; opsional sebagai asal pelapor pada `aspirasi`. |
| **`program_studi`** | `DECIDED` | Ketua Komisi I (`koordinator` · `master.prodi.manage`) | Kosong saat awal; diisi Ketua Komisi I | Memiliki `fakultas_id NOT NULL -> fakultas.id`; dropdown dinamis bergantung fakultas; opsional pada `aspirasi`. |
| **`lokasi_kejadian`** | `DECIDED` | Ketua Komisi I (`koordinator` · `master.lokasi.manage`) | Kosong saat awal; diisi Ketua Komisi I *(contoh Gedung J Lt. 1–4 hanya ilustrasi)* | Menyimpan `nama_gedung`, `lantai`, `is_active`, timestamps; dirujuk `aspirasi.lokasi_id`. |
| **`kategori`** | `DECIDED` (pengelola, CRUD & 9 label ML) | Ketua Komisi I (`koordinator` · `master.kategori.manage`) | 9 kategori kanonis ML aktif (`1a2b3c4d5e07`) + kelola CRUD koordinator | Dirujuk `aspirasi.kategori_id` (`NULLABLE`), `prediksi_ml`, & `rekomendasi_isu`. |
| **`unit_tujuan`** | `DECIDED` (`1a2b3c4d5e09` · 13 unit kanonis) | Ketua Komisi I (`koordinator` · `master.unit_tujuan.manage`) | 13 unit kanonis ML aktif (`ml_class_label` terpisah dari `nama`/`kode`); baca internal `/dashboard/meta/target-units` | Target routing klasifikasi ML, workflow kasus, & advokasi Komisi I. |

### 5.3 Aturan Lokasi Kejadian 3 Pilihan (`DECIDED`)

Form pengajuan menyediakan tepat 3 pilihan lokasi kejadian yang saling eksklusif (*mutually exclusive*):

| Pilihan Lokasi Mahasiswa | `lokasi_id` | `lokasi_lainnya` | Contoh Penggunaan |
| :--- | :---: | :---: | :--- |
| **1. Lokasi terdaftar** | **Terisi** (FK aktif ke `lokasi_kejadian.id`) | **`NULL`** | Gedung & lantai resmi yang telah diinput Ketua Komisi I (mis. ilustrasi: Gedung J Lantai 2). |
| **2. Lokasi lainnya** | **`NULL`** | **Terisi** (`min=3`, `max=200`) | Area parkir belakang kampus, halaman fakultas, sekitar fasilitas kampus. |
| **3. Tidak ada lokasi terkait** | **`NULL`** | **`NULL`** | Permasalahan administrasi, birokrasi, kebijakan akademik, layanan daring/SIA. |

Backend wajib menolak kombinasi tidak sah (mis. `lokasi_id` dan `lokasi_lainnya` keduanya terisi secara bersamaan → `422 VALIDATION_ERROR`).

---

## 6. Nomor Tiket, Kode Akses Rahasia & Pelacakan Aspirasi

### 6.1 Aturan Nomor Tiket
- **Keunikan (`DECIDED`):** Setiap aspirasi memiliki nomor tiket unik (`uq_aspirasi_tiket`).
- **Arsip Permanen (`DECIDED`):** Nomor tiket **tidak dihapus** sampai aspirasi selesai dan tetap disimpan sebagai referensi arsip.
- **Format & Pembangkitan (`PROPOSED`):** Format `ASP-UMS-YYYY-NNNN` dan mekanisme pembangkitan sekuensial anti-*race condition* berstatus `PROPOSED` sampai format resmi ditetapkan.

### 6.2 Pelacakan Tanpa Login (2 Faktor) vs Dengan Login (`DECIDED`)
- **Pengguna Login (`pelapor_id` terisi):** Aspirasi terikat permanen pada akunnya; mahasiswa dapat memantau seluruh aspirasi miliknya (termasuk yang dikirim secara anonim saat login) melalui endpoint riwayat akun (`GET /api/v1/my/aspirations` `[Planned]`) tanpa batas waktu 30 hari.
- **Pengguna Tanpa Login (`pelapor_id = NULL`):**
  1. Saat pengajuan berhasil (`201 Created`), sistem menerbitkan **Nomor Tiket** dan **Kode Akses Rahasia** dengan entropi kriptografis memadai (`>= 128-bit`, mis. 16–24 karakter acak aman) yang **hanya dikembalikan 1 kali** pada response pembuatan.
  2. Backend hanya menyimpan **hash** kode akses (`kode_akses_hash`), **bukan** plaintext.
  3. Kode akses **tidak pernah** dikembalikan pada endpoint daftar aspirasi, tidak pernah dipublikasikan, dan tidak pernah dicatat di log aplikasi.
  4. **Masa Berlaku (`DECIDED`):** Kode akses tetap aktif sepanjang proses penanganan hingga aspirasi berstatus `Selesai`, ditambah **30 hari kalender setelah tanggal selesai** (`selesai_pada + 30 hari`).
  5. **Verifikasi 2 Faktor (`DECIDED` konsep · `PROPOSED` endpoint `POST /api/v1/public/aspirations/track`):** Pelacakan wajib menyertakan Nomor Tiket **dan** Kode Akses Rahasia melalui body JSON (bukan URL query string) dengan pembatasan percobaan gagal (rate limit per IP dan per nomor tiket).
  6. **Verifikasi Survei Kepuasan (`DECIDED` — Resolusi `OPEN-04`):** Pengisian survei kepuasan (maks. 1x setelah `Selesai`) diverifikasi melalui sesi akun (`pelapor_id == user.id`) untuk pengguna login, atau melalui verifikasi Nomor Tiket + Kode Akses Rahasia (dalam jendela 30 hari pasca-`Selesai`) untuk pelapor tanpa login.

### 6.3 Informasi yang Boleh vs Dilarang Ditampilkan

| Saluran | Informasi yang Boleh Ditampilkan | Informasi yang Dilarang Ditampilkan |
| :--- | :--- | :--- |
| **Publikasi Aduan (`/aspirasi/progres`, khusus `is_publik = true`)** | Nomor tiket, judul publik tersanitasi, kategori (bila sudah ditetapkan), unit tujuan (bila ada), status publik, persentase progres, tanggal masuk, dan daftar **tindakan yang telah dilakukan Komisi I** (`riwayat_status` dengan `tampil_publik = true`). | Seluruh identitas pelapor (`nama`, `nim`, `pelapor_id`), `email_pelapor`, `whatsapp_pelapor`, `fakultas`/`prodi` sensitif, **kode akses rahasia**, `ip_pengirim_hash`, catatan internal (`tampil_publik = false`), file lampiran privat, prediksi mentah ML, dan seluruh aspirasi dengan `is_publik = false`. |
| **Pelacakan Terverifikasi (Tiket + Kode Akses atau Akun Pemilik)** | Nomor tiket, judul, kategori (atau `null` bila belum diklasifikasikan), status & status verifikasi, status publik, persentase progres, ringkasan terakhir, linimasa publik (`tampil_publik = true`), tanggal dibuat/diperbarui, status `survey_submitted` & `can_submit_survey`. | `kode_akses_hash`, `ip_pengirim_hash`, catatan internal (`tampil_publik = false`), identitas pengurus pribadi internal, data `prediksi_ml` mentah, dan pada mode anonim tidak membocorkan PII ke pihak ketiga. |

---

## 7. Klasifikasi Machine Learning (Linear SVM + TF-IDF)

**Status: `DECIDED` (terintegrasi dengan artifact final `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib`)**

1. **Tiga Keluaran + Probabilitas Terkalibrasi (`DECIDED`):** Pipeline `TfidfVectorizer` + `MultiOutputClassifier(CalibratedClassifierCV(cv=3, estimator=LinearSVC, method='sigmoid'))` menghasilkan 3 rekomendasi awal (**9 Kategori**, **4 Tingkat Urgensi**, dan **13 Unit Tujuan** sesuai label final dataset) beserta skor probabilitas terkalibrasi (`prob_kategori`, `prob_urgensi`, `prob_unit_tujuan`) yang disimpan pada `prediksi_ml` untuk tinjauan internal pengurus. Nilai `decision_function` mentah tetap dilarang dijadikan persentase, dan data prediksi/probabilitas tidak dibuka ke endpoint publik.
2. **Alur Pemrosesan & Pemisahan Prediksi vs Validasi (`DECIDED`):**
   - Aspirasi divalidasi dan disimpan ke database **lebih dulu** sebelum inferensi ML dijalankan.
   - Hasil prediksi awal disimpan secara *immutable* pada tabel `prediksi_ml` (`status_validasi = pending`).
   - Verifikasi/koreksi oleh Ketua Komisi I menyimpan keputusan akhir pada `aspirasi` dan mencatat diff audit (`awal_*` vs `final_*`) pada `riwayat_validasi_klasifikasi` **tanpa pernah menghapus prediksi awal**.
3. **Penanganan Kegagalan ML (`DECIDED`):**
   - Kegagalan inferensi atau ketiadaan artefak `.joblib` **tidak boleh** menggagalkan penyimpanan aspirasi.
   - `prediksi_ml` mencatat `status_inferensi = 'gagal'` (dengan `prediksi_kategori_id`, `prediksi_urgensi`, `prediksi_unit_tujuan`, serta `prob_*` bernilai `NULL` — **dilarang mengarang hasil fallback**).
   - Sistem menyediakan mekanisme **pemrosesan ulang (*retry* / reklasifikasi)** (`POST /api/v1/dashboard/aspirations/{id}/reclassify`) dan petugas tetap dapat mengklasifikasikan secara manual.
4. **Penyelarasan Konfigurasi Teknis (`Implemented`):** Konfigurasi pada [app/core/config.py](../app/core/config.py) (`ML_PIPELINE_PATH`) menunjuk `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib` dengan `ML_MANIFEST_PATH=app/modules/classification/artifacts/manifest.json`, `ML_VERIFY_CHECKSUMS=True`, dan `ML_ENABLE_TARGET_UNIT=True`.
5. **Tata Kelola Dataset MVP vs Produksi (`DECIDED`):** Dataset acuan `dataset_aspirasi_ums_full.csv` (`1.800` baris, `source_type=synthetic_llm_assisted`) wajib mempertahankan `is_verified=False`. Eksperimen MVP dapat mengaktifkan `allow_unverified_synthetic=True` secara terbatas untuk evaluasi, sedangkan ekspor artifact produksi pada `experiments/` tetap mewajibkan ground truth terverifikasi manusia (`is_verified=True`) yang dikumpulkan pasca-MVP. Anonimisasi teks bebas (`anonymize_text`) dijalankan *in-memory* sebelum inferensi.

---

## 8. Status Aspirasi & Matriks Transisi Workflow

**Status: `DECIDED` (mempertahankan 2-enum DB & SOP Komisi I) · `PROPOSED` (detail transisi lanjutan)**

Sistem mempertahankan arsitektur **Opsi A (Single Extended Entity)** dengan 2 enum DB aktual (`StatusVerifikasi` dan `StatusAspirasi`) yang dipetakan secara deterministik ke status tampilan publik:

### 8.1 Pemetaan 2-Enum DB ke Tahap SOP & Tampilan Publik

| Tahap SOP Komisi I | `status_verifikasi` (DB) | `status` (DB) | Label Tampilan Publik | Progres Publik |
| :--- | :--- | :--- | :--- | :---: |
| 1–2. Diajukan / Menunggu Verifikasi | `menunggu_verifikasi` | `Diterima` | `Menunggu Verifikasi` | `25%` |
| 2b. Butuh Klarifikasi Pelapor | `butuh_info` | `Diterima` | `Menunggu Verifikasi` | `30%` |
| 3. Diverifikasi (Non-Kasus) | `diterima` | `Diterima` | `Diverifikasi` / `Dalam Penanganan` | `45%` |
| 3b. Dipromosikan ke Kasus (Telaah Awal) | `diteruskan_kasus` | `Ditinjau` | `Dalam Penanganan` | `50%` |
| 4. Dalam Penanganan / Advokasi Aktif | `diteruskan_kasus` | `Ditindaklanjuti` | `Dalam Penanganan` | `75%` |
| 5. Menunggu Tindak Lanjut Unit | `diteruskan_kasus` | `Menunggu Tanggapan` | `Menunggu Tindak Lanjut` | `85%` |
| 6. Selesai / Ditutup | `diteruskan_kasus` *(atau `diterima`)* | `Selesai` | `Selesai` | `100%` |
| 7. Ditolak saat Verifikasi | `ditolak` | `Ditolak` | `Ditolak` | `15%` |

### 8.2 Matriks Transisi Status Legal

| Dari | Ke | Aktor Berwenang | Syarat Wajib & Jejak Audit |
| :--- | :--- | :--- | :--- |
| *(Submit Baru)* | `Diterima` + `menunggu_verifikasi` | Sistem | Otomatis mencatat baris awal `riwayat_status` (`tampil_publik = true`, `is_publik = false`). |
| `menunggu_verifikasi` | `butuh_info` | `koordinator` | Wajib catatan klarifikasi di `riwayat_status`. |
| `menunggu_verifikasi` / `butuh_info` | `ditolak` + `Ditolak` | `koordinator` | Wajib `alasan_penolakan >= 10` karakter; terlarang bila sudah dipromosikan ke kasus (`409`). |
| `menunggu_verifikasi` / `butuh_info` | `diterima` + `Diterima` | `koordinator` | Verifikasi diterima non-kasus; opsional set `is_publik = true`. |
| `menunggu_verifikasi` / `butuh_info` / `diterima` | `diteruskan_kasus` + `Ditinjau` | `koordinator` | Menerbitkan `nomor_kasus` & `tenggat_sla`; opsional penugasan PIC (`riwayat_penugasan`). |
| `Ditinjau` | `Ditindaklanjuti` / `Menunggu Tanggapan` | `koordinator`, `anggota` (PIC) | Mencatat baris `riwayat_status`; `anggota` hanya untuk kasus miliknya (`ensure_case_access`). |
| `Ditindaklanjuti` ↔ `Menunggu Tanggapan` | Saling bolak-balik | `koordinator`, `anggota` (PIC) | Mencatat progres tindak lanjut atau eskalasi (eskalasi & ubah prioritas khusus `koordinator`). |
| `Ditinjau` / `Ditindaklanjuti` / `Menunggu Tanggapan` | `Selesai` | **`koordinator` saja** | Wajib `hasil_akhir`; menetapkan `selesai_pada` (memicu hitungan `kode_akses_expires_at = selesai_pada + 30 hari` bagi non-login & mengaktifkan `can_submit_survey`). |
| `Selesai` | `Ditindaklanjuti` (Re-open) | **`koordinator` saja** | Wajib catatan alasan pembukaan kembali pada `riwayat_status`. |

### 8.1 Aturan Filter Waktu Dashboard & Pemisahan Data Tim (`DECIDED`)
- **Evaluasi Zona Waktu & Filter Periode:** Seluruh filter periode (`period`: `all | YYYY | YYYY-MM`) dan rentang tanggal (`date_from`/`date_to`) pada `GET /api/v1/dashboard/summary` serta `GET /api/v1/dashboard/team` dievaluasi pada zona waktu **UTC**. Kombinasi `period != all` dengan `date_from`/`date_to` ditolak dengan `400 INVALID_FILTER_COMBINATION`.
- **Akurasi Agregasi Tim & SLA:** Penugasan aktif dihitung dari `penanggung_jawab_id` terkini (tidak pernah dari histori lama `riwayat_penugasan`), kasus `Selesai` tidak dihitung sebagai kasus aktif, dan SLA breach mengikuti `(status != 'Selesai' AND tenggat_sla < NOW_UTC) OR (status = 'Selesai' AND selesai_pada > tenggat_sla)`. Dashboard tidak memuat pemeringkatan kinerja subjektif maupun PII/catatan internal mahasiswa.

### 8.2 Aturan Reporting, Analytics, Privasi Ekspor & CSV Safety (`DECIDED`)
- **Konsistensi Preview vs Ekspor (`ResolvedReportContext`):** Pratinjau (`GET /api/v1/dashboard/reports/{report_type}/preview`) dan ekspor (`POST /api/v1/dashboard/reports/{report_type}/export`) berbagi logika `AnalyticsCore` dan validasi filter UTC identik (7 preset: `all`, `7d`, `30d`, `90d`, `this_month`, `this_year`, `custom`; filter tidak relevan per laporan ditolak `400 INVALID_FILTER_FOR_REPORT_TYPE`). Kasus aktif sebelum `tenggat_sla` tidak dianggap terlambat; kasus tanpa `tenggat_sla` dikecualikan dari penyebut kepatuhan SLA. Dokumen ekspor mencerminkan snapshot transaksi saat `generated_at` permintaan ekspor dijalankan.
- **Privasi Laporan & Pemisahan Unduhan:** Mode `standar-kelembagaan` menghapus seluruh PII dan menyensor narasi `is_rahasia = true`; `pemetaan-isu` selalu dipaksa ke `standar-kelembagaan` di business logic. Mode `audit-internal` (hanya `report.export`) dilarang membuka identitas pelapor `anonim`, tetap menyensor `is_rahasia = true`, dan unduhan berkasnya dibatasi eksklusif ke pembuat ekspor (`403 FORBIDDEN_REPORT_OWNER`).
- **Penyimpanan Privat, Batas Baris & Sanitasi Ekspor:** Berkas PDF (`fpdf2`), XLSX (`openpyxl write_only=True`), dan CSV disimpan di `UPLOAD_DIR/reports/` (UUID, TTL 24 jam, `410 REPORT_EXPORT_EXPIRED`); ekspor melebihi `REPORT_MAX_ROWS_*` ditolak `400 EXPORT_ROW_LIMIT_EXCEEDED`. Mitigasi CSV Formula Injection (`=`, `+`, `-`, `@` langsung maupun setelah spasi/`\t`/`\r`/`\n`) serta fallback Unicode PDF diterapkan hanya pada lapisan serializer ekspor tanpa pernah memodifikasi data asli di database.

### 8.3 Aturan Manajemen Advokasi: Audiensi, Bank Isu, Pemetaan Isu & Agenda Parlemen (`DECIDED`)
- **Otorisasi & Integritas Referensial Advokasi:** Seluruh operasi `/api/v1/dashboard/audiences*`, `/issues*`, dan `/agendas*` hanya dapat diakses pemegang permission live DB `advocacy.manage` (secara default `koordinator`) disertai proteksi CSRF pada mutasi (`POST`/`PATCH`/`DELETE`), tanpa bypass otomatis untuk `super_admin`. Validasi `unit_tujuan` pada `audiensi` dan `rekomendasi_isu` wajib merujuk 13 unit resmi UMS (`CANONICAL_TARGET_UNIT_SET`).
- **Privasi Tautan Audiensi & Pemetaan Isu (`standar-kelembagaan`):** Ringkasan aspirasi tertaut pada `audiensi_aspirasi` dilarang memuat PII/kontak pelapor dan menyensor judul baris `is_rahasia = true`. Endpoint analisis `GET /api/v1/dashboard/issues/mapping` memaksa mode bebas PII dengan memakai ulang agregasi SQL `ReportsService`/`ReportsRepository`. Kode `rekomendasi_isu` unik (`uq_rekomendasi_kode`, `409 DUPLICATE_ISSUE_CODE`) termasuk terhadap arsip *soft-delete*.
- **Sinkronisasi Agenda Parlemen:** Validasi waktu agenda mendukung `waktu_label` atau pasangan `waktu_mulai < waktu_selesai` (`"HH:MM - HH:MM WIB"`). Jadwal aktif (`Terjadwal`/`Berlangsung`) otomatis muncul pada `agenda_mendatang` di `GET /api/v1/dashboard/summary` serta laporan `aktivitas-advokasi`, sedangkan publikasi agenda publik `/api/v1/agendas*` tetap berada di backlog opsional (`OPEN-05`).

---

## 9. Keamanan, Anti-Spam, CAPTCHA, Redis & Standar Logging

1. **Verifikasi CAPTCHA (`DECIDED`):**
   - Menggunakan **Cloudflare Turnstile** (*free tier*) di balik abstraksi `CaptchaVerifier` (`PROPOSED` teknis).
   - Wajib diverifikasi *server-side* pada `POST /api/v1/public/aspirations` sebelum memproses penyimpanan file/DB; menolak token kosong/tidak valid (`400`/`422`) dan fail-closed (`503`) saat layanan verifikasi tidak terjangkau di production.
2. **Rate Limiting & Redis (`DECIDED` tidak membuat rate limiter ganda · `PROPOSED` hardening prod):**
   - Menggunakan `RateLimitMiddleware` global (`60/minute`) dan dependency `rate_limit()` dengan `RedisRateLimitStore` Lua ZSET yang sudah ada di [app/core/rate_limiter.py](../app/core/rate_limiter.py).
   - Batas publik target: `RATE_LIMIT_PUBLIC_SUBMIT` (`5/15minute`), `RATE_LIMIT_PUBLIC_TRACK` (`30/minute` + pembatasan gagal verifikasi kode akses per nomor tiket).
   - Saat Redis dikonfigurasi tetapi tidak terjangkau, sistem **fail-closed `503 SERVICE_UNAVAILABLE`** (`[Implemented]`).
   - **Hardening Production (`PROPOSED`):** Memperkuat `validate_security_config()` di [app/core/security.py](../app/core/security.py#L158-L164) agar **mewajibkan `REDIS_URL` terisi** saat `APP_ENV=production` sehingga tidak pernah diam-diam turun ke `InMemorySlidingWindowStore`.
3. **IP Hash & Retensi 30 Hari (`DECIDED` retensi 30 hari · `PROPOSED` kolom DB):**
   - **IP mentah tidak boleh disimpan** pada tabel `aspirasi`.
   - `ip_pengirim_hash` dihitung menggunakan `HMAC-SHA256(IP_HASH_SECRET, client_ip)` (secret terpisah dari `SECRET_KEY` JWT) dan **otomatis dihapus (`SET ip_pengirim_hash = NULL`) setelah 30 hari** oleh *scheduled cleanup job* tanpa menghapus record aspirasi.
   - `ip_pengirim_hash` tidak digunakan sebagai identifikasi pengguna tunggal dan tidak pernah dikembalikan pada response API.
4. **Standar Logging Keamanan & Privasi (`DECIDED`):**
   - Mengikuti standar OWASP Logging: dilarang mencatat `kode_akses`, `kode_akses_hash`, `captcha_token`, `email_pelapor`, `whatsapp_pelapor`, kata sandi, token sesi, maupun isi aspirasi sensitif/anonim.
   - Memperluas `SensitiveDataFilter` di [app/core/logging.py](../app/core/logging.py#L17-L45) untuk meredaksi kata kunci `kode_akses`, `access_code`, `captcha_token`, `email_pelapor`, serta mengevaluasi penyamaran/penghapusan `client_ip` mentah pada structured log JSON untuk endpoint aspirasi publik.

---

## 10. Diagram Alur Pengajuan, Pelacakan & State Machine

### 10.1 Diagram Alur Pengajuan Aspirasi Publik `[Target — Tahap 4]`

```mermaid
flowchart TD
    A["Mahasiswa Mengisi Formulir (Judul, Isi, Lokasi Opsional, Tgl Opsional, Mode Identitas, Lampiran Opsional)"] --> B["Verifikasi CAPTCHA Server-Side (Cloudflare Turnstile)"]
    B -- "Gagal" --> B_ERR["Tolak 400/422 CAPTCHA_INVALID atau 503"]
    B -- "Valid" --> C["Cek Rate Limit Redis Sliding Window (Fail-Closed 503)"]
    C -- "Melebihi Batas" --> C_ERR["Tolak 429 RATE_LIMIT_EXCEEDED"]
    C -- "Lolos" --> D{"Cek Sesi Login & Mode Identitas"}
    D -- "Model 3: Login + Non-Anonim" --> D1["Auto-Fill Identitas dari Profil Akun (pelapor_id terisi)"]
    D -- "Model 2: Tanpa Login + Non-Anonim" --> D2["Validasi Wajib: Nama, NIM, Email NIM@student.ums.ac.id Cocok, WA; Fakultas/Prodi Opsional"]
    D -- "Model 1: Anonim (Login/Tanpa Login)" --> D3["Email & WA Opsional; pelapor_id terisi jika Login; PII Dilarang Bocor"]
    D1 --> E["Validasi 3 Pilihan Lokasi, Tanggal <= Hari Ini, & Magic Bytes Lampiran <= 5MB"]
    D2 --> E
    D3 --> E
    E --> F["Hitung ip_pengirim_hash (HMAC-SHA256) + Generate Nomor Tiket & Hash Kode Akses (jika Tanpa Login)"]
    F --> G["Transaksi Atomik DB: Simpan Aspirasi (is_publik=false, kategori_id=NULL) + Lampiran Privat + RiwayatStatus Awal"]
    G --> H["Jalankan Klasifikasi ML (Linear SVM + TF-IDF)"]
    H -- "Berhasil" --> H1["Simpan 3 Prediksi Immutable di prediksi_ml (status_validasi=pending)"]
    H -- "Gagal / Model Belum Ada" --> H2["Simpan status_inferensi=gagal di prediksi_ml (Graceful Degradation)"]
    H1 --> I["Respons 201 Created: Nomor Tiket (+ Kode Akses Plaintext 1x jika Tanpa Login)"]
    H2 --> I
```

### 10.2 Diagram Alur Pelacakan & Publikasi Aduan `[Target — Tahap 4]`

```mermaid
sequenceDiagram
    actor Mhs as Mahasiswa / Publik
    participant API as FastAPI Backend
    participant RL as Redis Rate Limiter
    participant DB as MySQL Database

    alt Jalur A: Publikasi Aduan (Workflow Tracking)
        Mhs->>API: GET /api/v1/public/aspirations
        API->>RL: Cek rate limit publik
        API->>DB: Query aspirasi WHERE is_publik=true AND deleted_at IS NULL
        DB-->>API: Baris publik + riwayat_status (tampil_publik=true)
        API-->>Mhs: 200 OK (Hanya progres & tindakan Komisi; nol PII & nol kode akses)
    else Jalur B: Pelacakan Tanpa Login (2 Faktor)
        Mhs->>API: POST /api/v1/public/aspirations/track (kode_pelacakan + kode_akses)
        API->>RL: Cek rate limit per IP & per tiket
        API->>DB: Ambil aspirasi berdasarkan kode_pelacakan
        API->>API: Verifikasi hash kode_akses (constant-time) & cek belum > 30h pasca-Selesai
        alt Valid
            DB-->>API: Status publik, progres %, riwayat_status (tampil_publik=true), status survei
            API-->>Mhs: 200 OK (Data tersanitasi tanpa PII/catatan internal)
        else Tidak Valid / Kedaluwarsa
            API-->>Mhs: 401/404/410 Error Standar (tanpa log kode akses)
        end
    else Jalur C: Pelacakan Akun Login
        Mhs->>API: GET /api/v1/my/aspirations (Cookie HttpOnly)
        API->>DB: Query aspirasi WHERE pelapor_id = current_user.id
        DB-->>API: Riwayat permanen (termasuk kiriman anonim milik sendiri)
        API-->>Mhs: 200 OK
    end
```

### 10.3 Diagram State Machine Workflow Aspirasi `[Target — Tahap 4]`

```mermaid
stateDiagram-v2
    [*] --> Diterima_MenungguVerifikasi: Submit Aspirasi (is_publik=false)
    Diterima_MenungguVerifikasi --> Diterima_ButuhInfo: Koordinator minta klarifikasi
    Diterima_ButuhInfo --> Diterima_MenungguVerifikasi: Tinjau ulang
    Diterima_MenungguVerifikasi --> Ditolak: Koordinator tolak (alasan >= 10 char)
    Diterima_ButuhInfo --> Ditolak: Koordinator tolak (alasan >= 10 char)
    Diterima_MenungguVerifikasi --> Diterima_NonKasus: Koordinator terima non-kasus
    Diterima_ButuhInfo --> Diterima_NonKasus: Koordinator terima non-kasus
    Diterima_MenungguVerifikasi --> Ditinjau: Promosi ke Kasus (nomor_kasus + SLA)
    Diterima_NonKasus --> Ditinjau: Eskalasi ke Kasus
    Ditinjau --> Ditindaklanjuti: PIC / Koordinator tindak lanjut
    Ditinjau --> MenungguTanggapan: Menunggu jawaban unit tujuan
    Ditindaklanjuti --> MenungguTanggapan: Kirim rekomendasi ke unit
    MenungguTanggapan --> Ditindaklanjuti: Respons diterima / tindak lanjut
    Ditinjau --> Selesai: Ditutup Koordinator (hasil_akhir)
    Ditindaklanjuti --> Selesai: Ditutup Koordinator (hasil_akhir)
    MenungguTanggapan --> Selesai: Ditutup Koordinator (hasil_akhir)
    Selesai --> Ditindaklanjuti: Dibuka kembali khusus Koordinator
```

---

## 11. Daftar Item yang Masih Berstatus `PROPOSED` dan `OPEN`

### 11.1 Ringkasan Item `PROPOSED` (Ditinjau Final di Tahap 3 — Persiapan Perubahan Data Model)
1. **`P-01`:** Format persis nomor tiket (`ASP-UMS-YYYY-NNNN`) dan strategi pembangkitan sekuensial.
2. **`P-02`:** Evaluasi redundansi vs pembedaan kolom lama `is_rahasia` terhadap `is_publik`, serta kolom opsional `alasan_pembatasan_publik`.
3. **`P-03`:** Struktur skema tabel master `fakultas`, `program_studi`, `lokasi_kejadian`, `unit_tujuan`, kolom baru `aspirasi` (`kategori_id NULLABLE`, `kode_akses_hash`, `kode_akses_expires_at`, `lokasi_id`, `lokasi_lainnya`, `tanggal_kejadian`, `fakultas_id`, `program_studi_id`, `is_publik`, `ip_pengirim_hash`), profil mahasiswa untuk auto-fill, serta integrasi role `super_admin` ke enum/RBAC.
4. **`P-04`:** Pemilihan metode `POST /api/v1/public/aspirations/track` untuk pelacakan 2 faktor tanpa login.
5. **`P-05`:** Kewajiban `REDIS_URL` pada `APP_ENV=production` di `validate_security_config()`, penyelarasan path `ml/*.joblib`, dan desain endpoint reklasifikasi ML.

### 11.2 Ringkasan Item `OPEN` (Tidak Menghalangi Tahap 2–3, Diisi di Tahap Berikutnya)
1. **`O-01` (Terselesaikan — Integrasi ML):** 9 kategori final diselaraskan sesuai artifact & dataset (`app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib`) melalui migrasi [1a2b3c4d5e07](../alembic/versions/1a2b3c4d5e07_sync_ml_categories_and_calibrated_probs.py) dan [seed.py](../app/models/seed.py).
2. **`O-02` (Terselesaikan — 13 Unit Tujuan):** 13 label unit tujuan kanonik diaktifkan (`ML_ENABLE_TARGET_UNIT=True`) beserta tabel master `unit_tujuan` (revisi `1a2b3c4d5e09`), CRUD `master.unit_tujuan.manage`, dan endpoint baca internal terautentikasi `GET /api/v1/dashboard/meta/target-units` (menggantikan `/api/v1/meta/target-units` yang telah dihapus dari rute publik).
3. **`O-03`:** Kebijakan pemulihan / kirim ulang kode akses rahasia bagi pelapor tanpa login yang menyertakan email sebelum batas 30 hari pasca-`Selesai`.
4. **`O-04` (Rincian Tugas Tambahan `super_admin`):** Peran `super_admin` dipertahankan terpisah dari operasional Komisi I dan tidak otomatis mengelola master data formulir aspirasi; rincian kewenangan tambahan di luar `user.manage` tetap belum ditentukan (`OPEN`).
*(Catatan: Isi data operasional `fakultas`, `program_studi`, dan `lokasi_kejadian` tidak lagi menjadi blocker karena telah diputuskan `DECIDED` dikosongkan pada awal sistem untuk diisi langsung oleh Ketua Komisi I (`koordinator`), sementara pengujian otomatis memakai fixture data UMS.)*

---

## 12. Batas Cakupan Organisasi MVP (`DECIDED`) & Roadmap Ekspansi DPM UMS

1. **Batas MVP Aktif — Hanya Komisi I + Administrasi Akun Global:**
   - **Operasional Advokasi & Pengawasan:** Eksklusif untuk **Komisi I** (`koordinator` dan `anggota`) pada fase MVP pertama.
   - **Pengelolaan Akun Global vs Anggota Komisi:** `user.manage` dikelola oleh `super_admin` (`/api/v1/users*`), sedangkan penugasan & pengawasan beban kerja anggota Komisi I dilakukan oleh `koordinator` tanpa memberikan `user.manage` kepadanya dan tanpa memberikan izin operasional/master kepada `super_admin`.
   - **Penegakan Teknis MVP:** Penugasan PIC kasus, pimpinan audiensi, dan daftar staf tim memvalidasi batas Komisi I via `is_commission_in_mvp_scope(ProfilPengurus.komisi)` dan merekam `Aspirasi.komisi_pengawal`.
2. **Roadmap Organisasi Pasca-MVP *(Out of Scope untuk MVP Saat Ini)*:**
   - Ekspansi ke **Ketua DPM**, **Sekretaris Jenderal DPM**, **Komisi II (Pendanaan)**, **Komisi III (Perundang-undangan)**, dan **Komisi IV (Eksternal)** beserta ruang kerja masing-masing dan isolasi query per komisi/jabatan berada di roadmap pengembangan lanjutan pasca-MVP.
