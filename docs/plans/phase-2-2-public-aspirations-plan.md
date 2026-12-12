# Implementation Plan — Phase 2.2: Public Aspirations Intake & Tracking
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

---

## Goal Description

Mengimplementasikan dua endpoint inti portal aspirasi publik di dalam modul `app/modules/aspirations/` tanpa mengubah skema database maupun membuat migrasi Alembic baru (seluruh tabel `aspirasi`, `lampiran`, `riwayat_status`, `kategori`, `survei_kepuasan` sudah tersedia dan terverifikasi pada MySQL):

1. **`POST /api/v1/public/aspirations`** — Penerimaan aspirasi publik (mendukung `multipart/form-data` untuk unggahan bukti biner ≤ 5 MB maupun `application/json` tanpa file), validasi kategori aktif dari DB, penegakan anonimitas (`mode_identitas = anonim`) & kerahasiaan (`is_rahasia`), tautan opsional ke akun `mahasiswa` yang sedang login (dengan guard CSRF), penerbitan kode tiket unik `ASP-UMS-YYYY-NNNN`, penyimpanan file privat di luar webroot dengan validasi *magic bytes*, pencatatan linimasa awal `riwayat_status`, dan proteksi rate limit `5/15minute` per IP.
2. **`GET /api/v1/public/aspirations/{ticket_code}`** — Pelacakan progres tiket publik tersanitasi ketat (nol PII pelapor, penyensoran penuh untuk `anonim`/`is_rahasia`, hanya menampilkan `riwayat_status` dengan `tampil_publik = True`, status & persentase progres publik deterministik, status kelayakan survei `survey_submitted` / `can_submit_survey`, dan proteksi rate limit `30/minute` per IP).

Ruang lingkup tetap menjaga integritas fondasi:
- **0** perubahan model ORM (`aspirasi`, `lampiran`, `riwayat_status`, `kategori`), **0** migrasi Alembic baru, **0** perubahan pada 13 operasi API aktif sebelumnya, **0** perubahan frontend, dan **belum** mengimplementasikan ML inference (`prediksi_ml`), ledger publik (`GET /api/v1/public/aspirations`), statistik publik, survei, maupun dashboard internal.

---

## Ringkasan Audit Read-Only Sebelum Perencanaan

1. **Kesiapan Skema DB & Konfigurasi Eksisting:**
   - Tabel `aspirasi`, `lampiran`, `riwayat_status`, `kategori`, dan `survei_kepuasan` sudah lengkap di ORM ([aspirations/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/models.py), [workflow/models.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/workflow/models.py)) dan MySQL (`alembic_version = 47c83f604605`).
   - Konfigurasi di [config.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/config.py#L180-L213) sudah memuat `UPLOAD_DIR`, `MAX_UPLOAD_SIZE_MB = 5`, `ALLOWED_EXTENSIONS = ["jpg", "jpeg", "png", "webp", "pdf"]`, `RATE_LIMIT_PUBLIC_SUBMIT = "5/15minute"` (terverifikasi `parse_rate_limit` → `5 req / 900s`), dan `RATE_LIMIT_PUBLIC_TRACK = "30/minute"` (`30 req / 60s`).
   - Dependensi `python-multipart` dan `aiofiles` sudah terpasang dan dapat diimpor di `.venv`.
   - `FileUploadException` sudah tersedia di [exceptions.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/core/exceptions.py#L169-L185).
   - Folder `ml/` saat ini kosong (`0` file `.joblib`) dan `app/modules/classification/` baru berisi `models.py` → inferensi ML tetap ditunda ke fase ML terdedikasi agar tidak membuat prediksi palsu.
2. **Audit Konsumen Frontend (`/aspirasi/kirim` & `/aspirasi/lacak`):**
   - Form `/aspirasi/kirim` ([page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/kirim/page.tsx#L123-L211)) memvalidasi `title ≥ 8`, `description ≥ 25`, file ≤ 5 MB (`image/jpeg`, `image/png`, `image/webp`, `application/pdf`), dan pada non-anonim mengumpulkan `name`, `nim`, `faculty`, `prodi`, `whatsapp`, `email`.
   - Halaman `/aspirasi/lacak` ([lacak/page.tsx](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/aspirasi/lacak/page.tsx#L68-L120)) dan route prototipe ([ticket/route.ts](file:///D:/Skripsi/website/sistem-pengaduan-aspirasi-mahasiswa/src/app/api/public/aspirations/%5Bticket%5D/route.ts#L6-L127)) menampilkan ringkasan publik, `progressPercent`, `status` publik, dan menyensor `faculty` menjadi `"Identitas Dilindungi"` untuk pelapor anonim.

---

## User Review Required

> [!IMPORTANT]
> **Keputusan Desain 1 — Cakupan Tepat 2 Endpoint Inti di Phase 2.2**
>
> Phase 2.2 direncanakan mencakup tepat **2 endpoint**:
> - `POST /api/v1/public/aspirations` (Intake + lampiran aman + tiket `ASP-UMS-YYYY-NNNN` + linimasa awal)
> - `GET /api/v1/public/aspirations/{ticket_code}` (Pelacakan tiket tersanitasi + `public_timeline` + status survei)
>
> Endpoint publik lanjutan (`GET /api/v1/public/aspirations` ledger terpaginasi, `GET /api/v1/public/aspirations/statistics`, `POST /api/v1/public/aspirations/{ticket_code}/survey` yang menunggu `OPEN-04`) dan inferensi Linear SVM (`prediksi_ml` yang menunggu `OPEN-02` & artefak `.joblib`) dipisahkan ke sub-fase berikutnya agar setiap fase tetap ramping dan mudah diuji.

> [!IMPORTANT]
> **Keputusan Desain 2 — Kontrak Input (`kategori_id` Stabil, Dual Content-Type) & Payload `snake_case`**
>
> 1. **Identitas Kategori:** Wajib menggunakan **`kategori_id`** (`int >= 1`, diverifikasi aktif & non-deleted di tabel `kategori`), **bukan** indeks posisional `categoryIndex` dan **tanpa** fallback diam-diam untuk `"Lainnya"`.
> 2. **Dual Content-Type pada `POST /api/v1/public/aspirations`:** Mendukung `multipart/form-data` (wajib saat mengirim file biner `attachment`) **sekaligus** `application/json` (saat tanpa file biner). Input menerima alias `snake_case` & `camelCase` (`kategori_id`/`categoryId`, `judul`/`title`, `isi`/`description`, `mode_identitas`/`isAnonymous`, `is_rahasia`/`isConfidential`, `nama_pelapor`/`name`, `nim_pelapor`/`nim`, `email_pelapor`/`email`, `whatsapp_pelapor`/`whatsapp`, `kampus`/`campus`, `fakultas`/`faculty`, `prodi`).
> 3. **Payload Response Domain Langsung `snake_case` (Selaras `OPEN-03` & 13 Operasi Aktif):**
>    - `POST /api/v1/public/aspirations` (`201 Created`):
>      ```json
>      {
>        "id": 1,
>        "kode_pelacakan": "ASP-UMS-2026-0001",
>        "status": "Diterima",
>        "status_verifikasi": "menunggu_verifikasi",
>        "mode_identitas": "teridentifikasi",
>        "is_rahasia": false,
>        "kategori": { "id": 1, "nama": "Fasilitas Kampus" },
>        "lampiran_count": 1,
>        "created_at": "2026-12-01T06:45:00Z",
>        "message": "Aspirasi berhasil dikirim."
>      }
>      ```
>    - `GET /api/v1/public/aspirations/{ticket_code}` (`200 OK`):
>      ```json
>      {
>        "item": {
>          "id": 1,
>          "kode_pelacakan": "ASP-UMS-2026-0001",
>          "judul": "AC Ruang Kuliah Gedung FKI Mati",
>          "kategori": { "id": 1, "nama": "Fasilitas Kampus" },
>          "kampus": "Kampus 1 Pabelan",
>          "fakultas": "Fakultas Komunikasi dan Informatika",
>          "unit_tujuan": null,
>          "mode_identitas": "teridentifikasi",
>          "is_rahasia": false,
>          "status": "Diterima",
>          "status_verifikasi": "menunggu_verifikasi",
>          "status_publik": "Menunggu Verifikasi",
>          "progress_percent": 25,
>          "ringkasan_terakhir": "Aspirasi berhasil diterima dan masuk ke antrean verifikasi Komisi I DPM UMS.",
>          "created_at": "2026-12-01T06:45:00Z",
>          "updated_at": "2026-12-01T06:45:00Z"
>        },
>        "public_timeline": [
>          {
>            "id": 1,
>            "status": "Diterima",
>            "status_verifikasi": "menunggu_verifikasi",
>            "aksi_label": "Aspirasi Diterima",
>            "catatan_publik": "Aspirasi berhasil diterima dan masuk ke antrean verifikasi Komisi I DPM UMS.",
>            "created_at": "2026-12-01T06:45:00Z"
>          }
>        ],
>        "survey_submitted": false,
>        "can_submit_survey": false
>      }
>      ```

> [!WARNING]
> **Keputusan Desain 3 — Kebijakan Privasi & Anti-CSRF Attribution**
>
> - **Mode `anonim`:** Backend **memaksa** `pelapor_id`, `nama_pelapor`, `nim_pelapor`, `email_pelapor`, dan `whatsapp_pelapor` menjadi `None` di database meskipun klien mengirimnya. Pada pelacakan publik, `fakultas` disensor menjadi `"Identitas Dilindungi"`.
> - **Mode `is_rahasia = true`:** Pada `GET /api/v1/public/aspirations/{ticket_code}`, `judul` disensor menjadi `"Aspirasi Rahasia (Detail Dilindungi)"`, `fakultas` menjadi `"Identitas Dilindungi"`, `kampus` menjadi `None`, dan `isi` (narasi rinci) **tidak pernah** diekspos pada endpoint publik mana pun.
> - **Mode `teridentifikasi`:** Wajib mengisi `nama_pelapor` dan `nim_pelapor`; `email_pelapor`, `whatsapp_pelapor`, `kampus`, `fakultas`, `prodi` bersifat opsional (tetap divalidasi formatnya bila diisi).
> - **Optional Authenticated User (`pelapor_id`):** Jika pengirim memiliki sesi cookie `dpm_ums_session` valid **dan** lulus validasi CSRF (`X-CSRF-Token` + `Origin`), serta `mode_identitas == "teridentifikasi"`, maka `pelapor_id` otomatis ditautkan ke `user.id`. Jika tanpa sesi, sesi kedaluwarsa, atau tanpa header CSRF, permintaan publik **tetap diproses sebagai tamu (`pelapor_id = None`)** sehingga mencegah CSRF attribution spoofing tanpa menghambat pengirim publik.

> [!NOTE]
> **Keputusan Desain 4 — Penyesuaian Route Inventory pada 2 Test Eksisting**
>
> Sama seperti Phase 2.1, penambahan 2 path baru membutuhkan pembaruan daftar `expected_paths` (`11` → `13` path / `13` → `15` operasi) pada [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py#L1185-L1215) (dengan verifikasi eksplisit bahwa kedua route publik dilindungi `rate_limit`) serta pada [test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py#L44).

---

## Open Questions

Silakan beri tahu jika Anda menginginkan penyesuaian pada salah satu poin berikut sebelum eksekusi (bila langsung disetujui, default yang tertera akan digunakan):

1. **Field Wajib Non-Anonim (`email_pelapor` & `whatsapp_pelapor`):** Default rencana ini mewajibkan `nama_pelapor` dan `nim_pelapor`, sementara `email_pelapor`, `whatsapp_pelapor`, `fakultas`, dan `prodi` opsional (tetap divalidasi jika diisi) agar kompatibel baik dengan form lengkap `/aspirasi/kirim` maupun klien minimal. Apakah Anda ingin `email_pelapor` & `whatsapp_pelapor` dijadikan **wajib** saat `teridentifikasi`?
2. **Jumlah Lampiran per Pengajuan:** Default rencana ini mendukung **1 file lampiran opsional** (`attachment`) per pengajuan (selaras dengan form `/aspirasi/kirim` saat ini). Apakah sudah sesuai untuk Phase 2.2?

---

## Proposed Changes

### Alur Transaksi & Keamanan Phase 2.2

```mermaid
flowchart TD
    Client["Klien Publik (multipart/form-data atau JSON)"] --> RL["RateLimit: 5/15minute per IP"]
    RL --> Router["public_router: POST /api/v1/public/aspirations"]
    Router --> Parser["Validasi Content-Type + PublicAspirationCreateRequest"]
    Parser --> OptAuth["OptionalAuth: pelapor_id hanya jika sesi valid + CSRF valid + teridentifikasi"]
    OptAuth --> Service["PublicAspirationService.submit_aspiration()"]
    Service --> CatCheck["CategoryRepository.get_active_by_id() -> 404 jika nonaktif/tidak ada"]
    CatCheck --> FileCheck["AttachmentStorage: max 5MB, ext whitelist, magic bytes, UUID path"]
    FileCheck --> Tx["Single DB Transaction (commit/rollback + hapus file jika gagal)"]
    Tx --> SaveAsp["Insert Aspirasi (kode_pelacakan ASP-UMS-YYYY-NNNN, retry IntegrityError)"]
    SaveAsp --> SaveAtt["Insert Lampiran (storage_key privat, url_file=NULL)"]
    SaveAtt --> SaveHist["Insert RiwayatStatus awal (tampil_publik=True)"]
    SaveHist --> Resp["201 Created: PublicAspirationCreateResponse"]
```

---

### Component 1 — Private Attachment Storage & Magic-Bytes Validator

#### [NEW] [storage.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/storage.py)
Utility terfokus di dalam modul `aspirations` untuk keamanan unggahan lampiran bukti:
- `ValidatedAttachment(dataclass)`: `original_filename`, `canonical_ext`, `mime_type`, `size_bytes`, `size_kb`, `content: bytes`.
- `StoredAttachment(dataclass)`: `original_filename`, `storage_key`, `mime_type`, `size_kb`.
- `validate_upload_file(upload: UploadFile) -> ValidatedAttachment`:
  - Sanitasi `nama_file` (ambil basename, hapus path separator `/`/`\` & karakter kontrol, batas 255 karakter).
  - Validasi ekstensi terhadap `settings.ALLOWED_EXTENSIONS` (`jpg`, `jpeg`, `png`, `webp`, `pdf`) → `415 UNSUPPORTED_MEDIA_TYPE` bila tidak diizinkan.
  - Baca biner per potongan (`64 KB`) dengan batas keras `settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024` (abort segera jika melampaui → `413 PAYLOAD_TOO_LARGE`); tolak file kosong `0 byte` (`400 FILE_UPLOAD_ERROR`).
  - Deteksi **magic bytes** asli:
    - JPEG (`\xff\xd8\xff`) → `image/jpeg`
    - PNG (`\x89PNG\r\n\x1a\n`) → `image/png`
    - WEBP (`RIFF....WEBP`) → `image/webp`
    - PDF (`%PDF-`) → `application/pdf`
  - Pastikan ekstensi file cocok dengan tipe hasil deteksi *magic bytes* (mencegah spoofing ekstensi/HTML/skrip → `415 UNSUPPORTED_MEDIA_TYPE`).
- `save_private_attachment(validated: ValidatedAttachment) -> StoredAttachment`:
  - Menulis file secara async (`aiofiles`) ke `settings.UPLOAD_DIR / "aspirations" / f"{uuid4().hex}.{validated.canonical_ext}"`.
  - Memverifikasi `resolved_path.is_relative_to(upload_root.resolve())` (pencegahan *path traversal*).
  - Mengembalikan `storage_key = f"aspirations/{filename}"` (`url_file` selalu `None`).
- `delete_private_attachment(storage_key: str) -> None`:
  - Menghapus file secara aman (dengan verifikasi `is_relative_to`) saat transaksi DB gagal / rollback agar tidak ada orphan file di disk.

---

### Component 2 — Schemas, Repository & Service (`app/modules/aspirations/`)

#### [MODIFY] [schemas.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/schemas.py)
Mempertahankan `CategoryResponse` & `CategoryListResponse` (0 perubahan pada Phase 2.1), dan menambahkan:
- **`CategoryBriefResponse`:** `id: int`, `nama: str`.
- **`PublicAspirationCreateRequest` (`ConfigDict(extra="forbid", populate_by_name=True)`):**
  - `judul` (`min_length=8`, `max_length=255`, alias `title`)
  - `isi` (`min_length=25`, `max_length=10000`, alias `description`)
  - `kategori_id` (`int >= 1`, alias `categoryId`)
  - `mode_identitas` (`ModeIdentitas`, default `TERIDENTIFIKASI`, juga memproses alias boolean `is_anonymous` / `isAnonymous` via `@model_validator(mode="before")`)
  - `is_rahasia` (`bool`, default `False`, alias `is_confidential` / `isConfidential`)
  - `kampus` (`Optional[str]`, `max_length=100`, alias `campus`)
  - `fakultas` (`Optional[str]`, `max_length=100`, alias `faculty`)
  - `prodi` (`Optional[str]`, `max_length=100`)
  - `nama_pelapor` (`Optional[str]`, `max_length=150`, alias `name`)
  - `nim_pelapor` (`Optional[str]`, `max_length=30`, alias `nim`)
  - `email_pelapor` (`Optional[str]`, `max_length=150`, alias `email`)
  - `whatsapp_pelapor` (`Optional[str]`, `max_length=30`, alias `whatsapp`)
  - Validasi kondisional pada `@model_validator(mode="after")`:
    - Jika `mode_identitas == ANONIM`: paksa `nama_pelapor = nim_pelapor = email_pelapor = whatsapp_pelapor = None`.
    - Jika `mode_identitas == TERIDENTIFIKASI`: wajib `nama_pelapor` (min 2 karakter) dan `nim_pelapor` (3–30 karakter pola `^[A-Za-z0-9._\-]{3,30}$`); jika `email_pelapor` diisi wajib format email valid; jika `whatsapp_pelapor` diisi wajib 8–30 karakter digit/`+`/`-`/spasi.
- **`PublicAspirationCreateResponse`:** `id`, `kode_pelacakan`, `status`, `status_verifikasi`, `mode_identitas`, `is_rahasia`, `kategori: CategoryBriefResponse`, `lampiran_count: int`, `created_at: datetime`, `message: str`.
- **`PublicTimelineItemResponse`:** `id`, `status`, `status_verifikasi`, `aksi_label`, `catatan_publik`, `created_at: datetime`.
- **`PublicAspirationTrackItemResponse`:** `id`, `kode_pelacakan`, `judul`, `kategori: CategoryBriefResponse`, `kampus`, `fakultas`, `unit_tujuan`, `mode_identitas`, `is_rahasia`, `status`, `status_verifikasi`, `status_publik`, `progress_percent`, `ringkasan_terakhir`, `created_at`, `updated_at`.
- **`PublicAspirationTrackResponse`:** `item: PublicAspirationTrackItemResponse`, `public_timeline: List[PublicTimelineItemResponse]`, `survey_submitted: bool`, `can_submit_survey: bool`.

#### [MODIFY] [repository.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/repository.py)
Mempertahankan `CategoryRepository.list_active()` dan menambahkan:
- `CategoryRepository.get_active_by_id(session, kategori_id: int) -> Optional[Kategori]` (`id == kategori_id`, `is_active IS TRUE`, `deleted_at IS NULL`).
- **`AspirationRepository`:**
  - `get_next_ticket_sequence(session, year: int) -> int`: membaca nomor urut terakhir untuk prefix `ASP-UMS-{year}-` (hanya baris berpola `ASP-UMS-{year}-%`) dan mengembalikan `max_seq + 1` (mulai dari `1`).
  - `create_public_submission(session, *, aspiration: Aspirasi, initial_history: RiwayatStatus, attachment: Optional[Lampiran] = None) -> Aspirasi`: menyimpan `Aspirasi`, opsional `Lampiran`, dan `RiwayatStatus` secara atomik dalam satu transaksi (`flush()` untuk mendapatkan `aspiration.id` lalu simpan anak-anaknya).
  - `get_by_ticket_code_for_public_tracking(session, ticket_code: str) -> Optional[Aspirasi]`: memuat `Aspirasi` (`func.upper(Aspirasi.kode_pelacakan) == normalized`, `deleted_at IS NULL`) dengan `selectinload(Aspirasi.kategori)`, `selectinload(Aspirasi.riwayat_status)`, dan `selectinload(Aspirasi.survei_kepuasan)`.

#### [MODIFY] [service.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/service.py)
Mempertahankan `CategoryService` dan menambahkan **`PublicAspirationService`**:
- `submit_aspiration(session, *, payload: PublicAspirationCreateRequest, upload_file: Optional[UploadFile] = None, authenticated_user_id: Optional[int] = None) -> PublicAspirationCreateResponse`:
  1. Verifikasi `kategori = await CategoryRepository.get_active_by_id(session, payload.kategori_id)` → jika tidak ada / nonaktif / terhapus, lempar `NotFoundException("Kategori aspirasi tidak ditemukan atau tidak aktif.", code="CATEGORY_NOT_FOUND")`.
  2. Jika `upload_file` dikirim, jalankan `validate_upload_file(upload_file)` sebelum menyentuh disk/DB.
  3. Tentukan `effective_pelapor_id = authenticated_user_id if payload.mode_identitas == ModeIdentitas.TERIDENTIFIKASI else None`.
  4. Simpan file privat ke disk (`save_private_attachment`) bila ada.
  5. Dalam loop retry maks. 5 kali untuk menangani race condition `IntegrityError` pada `uq_aspirasi_tiket`:
     - Generate `kode_pelacakan = f"ASP-UMS-{now_utc.year}-{seq:04d}"`.
     - Bangun `Aspirasi`, `Lampiran` (jika ada), dan `RiwayatStatus` awal (`status = StatusAspirasi.DITERIMA`, `status_verifikasi = StatusVerifikasi.MENUNGGU_VERIFIKASI.value`, `aksi_label = "Aspirasi Diterima"`, `catatan_publik = "Aspirasi berhasil diterima dan masuk ke antrean verifikasi Komisi I DPM UMS."`, `tampil_publik = True`).
     - `commit()` transaksi; jika gagal di luar retry tiket, lakukan `rollback()` dan hapus file privat (`delete_private_attachment`) agar disk bersih.
  6. Kembalikan `PublicAspirationCreateResponse`.
- `track_by_ticket_code(session, ticket_code: str) -> PublicAspirationTrackResponse`:
  1. Normalisasi `ticket_code.strip().upper()`, validasi panjang `1..30` & karakter aman `^[A-Z0-9\-]+$` → bila tidak valid/tidak ditemukan lempar `NotFoundException("Kode tiket aspirasi tidak ditemukan.", code="TICKET_NOT_FOUND")`.
  2. Filter `public_timeline` ketat: hanya `entry` dengan `entry.deleted_at is None and entry.tampil_publik is True`, urut `(entry.created_at, entry.id)`.
  3. Hitung `status_publik` dan `progress_percent` secara deterministik (`DITERIMA`/`menunggu_verifikasi` → `25%`, `butuh_info` → `30%`, `ditolak` → `15%`, `diterima`/`diteruskan_kasus` → `45%`, `DITINJAU` → `50%`, `DITINDAKLANJUTI` → `75%`, `MENUNGGU_TANGGAPAN` → `85%`, `SELESAI` → `100%`, `DITOLAK` → `15%`).
  4. Terapkan sanitasi privasi ketat:
     - `is_rahasia = True`: `judul = "Aspirasi Rahasia (Detail Dilindungi)"`, `fakultas = "Identitas Dilindungi"`, `kampus = None`.
     - `mode_identitas = ANONIM`: `fakultas = "Identitas Dilindungi"`.
     - Nol field PII pelapor, nol `isi` mentah, nol `storage_key`, nol catatan internal `tampil_publik = False`.
  5. Hitung `survey_submitted = bool(aspiration.survei_kepuasan and aspiration.survei_kepuasan.deleted_at is None)` dan `can_submit_survey = (aspiration.status == StatusAspirasi.SELESAI) and not survey_submitted`.

---

### Component 3 — Modular Public Router & Optional Auth Helper

#### [MODIFY] [router.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/router.py)
Mempertahankan `meta_router` (`GET /meta/categories`) dan menambahkan `public_router = APIRouter(prefix="/public/aspirations", tags=["Public Aspirations"])` yang di-include ke `router` (`aspirations_router`, sehingga **`app/main.py` bahkan tidak perlu diubah**!):
- Helper `_resolve_optional_authenticated_user_id(request, db) -> Optional[int]`:
  - Hanya membaca `dpm_ums_session` jika cookie ada **dan** lolos `validate_csrf_for_state_change(request)`. Jika tidak ada cookie, CSRF tidak lolos, atau sesi tidak valid/kedaluwarsa, kembalikan `None` tanpa melempar error ke tamu publik.
- Helper `_parse_public_aspiration_submission(request) -> tuple[PublicAspirationCreateRequest, Optional[UploadFile]]`:
  - Menangani `application/json` dan `multipart/form-data` secara seragam; menerjemahkan `ValidationError` ke `RequestValidationError` (`422 VALIDATION_ERROR`), JSON rusak ke `BadRequestException` (`400 BAD_REQUEST`), dan content-type lain ke `AppException(415, "UNSUPPORTED_MEDIA_TYPE")`.
- **`POST /public/aspirations`** → `POST /api/v1/public/aspirations`:
  - `status_code=201`, `response_model=PublicAspirationCreateResponse`
  - `dependencies=[Depends(rate_limit(lambda: settings.RATE_LIMIT_PUBLIC_SUBMIT, "public_aspiration_submit"))]`
  - `openapi_extra` mendokumentasikan `multipart/form-data` + `application/json`, serta `responses={400, 404, 413, 415, 422, 429, 500, 503}` memakai `ApiErrorResponse`.
- **`GET /public/aspirations/{ticket_code}`** → `GET /api/v1/public/aspirations/{ticket_code}`:
  - `status_code=200`, `response_model=PublicAspirationTrackResponse`
  - `dependencies=[Depends(rate_limit(lambda: settings.RATE_LIMIT_PUBLIC_TRACK, "public_aspiration_track"))]`
  - `responses={404, 429, 500, 503}` memakai `ApiErrorResponse`.

#### [MODIFY] [\_\_init\_\_.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/app/modules/aspirations/__init__.py)
Menambahkan lazy export PEP 562 untuk `public_router`, `AspirationRepository`, `PublicAspirationService`, dan schema publik baru (nol eager import → nol circular import).

---

### Component 4 — Automated Testing & Regresi

#### [NEW] [test_public_aspirations.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_public_aspirations.py)
Suite pengujian terisolasi (menggunakan `seeded_test_db` dari `test/conftest.py` dan `monkeypatch.setattr(settings, "UPLOAD_DIR", tmp_path)` agar 0 file uji tersisa di `uploads/`):

1. **`test_submit_identified_aspiration_json_and_track_public_timeline` (`integration`):**
   - Kirim aspirasi teridentifikasi via JSON (`201`), cek `kode_pelacakan` cocok `^ASP-UMS-\d{4}-0001$`, cek tersimpan di DB (`aspirasi` + `riwayat_status` `tampil_publik=1`), cek pengiriman kedua mendapat nomor urut `...-0002`.
   - Lacak via `GET /api/v1/public/aspirations/{kode}` (`200`), cek `public_timeline`, `status_publik == "Menunggu Verifikasi"`, `progress_percent == 25`, `survey_submitted == False`, `can_submit_survey == False`, dan **nol kebocoran** `nama_pelapor`, `nim_pelapor`, `email_pelapor`, `whatsapp_pelapor`, `isi`.
2. **`test_submit_anonymous_and_confidential_aspirations_enforce_privacy_at_rest_and_tracking` (`integration`):**
   - Kirim `mode_identitas = "anonim"` meski payload menyertakan `nama_pelapor`/`nim_pelapor`/`email_pelapor`/`whatsapp_pelapor` → verifikasi seluruh kolom PII di DB tersimpan `NULL` (`pelapor_id IS NULL`) dan tracking menampilkan `fakultas == "Identitas Dilindungi"`.
   - Kirim `is_rahasia = True` (teridentifikasi) → verifikasi DB menyimpan identitas untuk internal, tetapi tracking menyensor `judul == "Aspirasi Rahasia (Detail Dilindungi)"`, `fakultas == "Identitas Dilindungi"`, `kampus is None`, dan nol PII.
3. **`test_submit_multipart_with_valid_attachments_and_reject_invalid_uploads` (`integration`):**
   - Uji upload valid PNG, JPEG, WEBP, dan PDF via `multipart/form-data` → verifikasi file tersimpan di `tmp_path/aspirations/<uuid>.<ext>`, `lampiran` row tercatat (`url_file is None`, `mime_type` dari magic bytes, `ukuran_kb >= 1`, `tipe_lampiran == BUKTI_PELAPOR`).
   - Uji penolakan: ekstensi `.exe`/`.svg` (`415`), spoofing `.jpg` berisi `<html>` atau `%PDF-` (`415`), file kosong `0 byte` (`400`), file > 5 MB (`413`), serta path traversal filename `../../evil.png` (disanitasi aman & tidak keluar dari `UPLOAD_DIR`).
   - Verifikasi jika DB commit gagal setelah file ditulis, file privat otomatis dihapus (0 orphan file).
4. **`test_submit_validation_errors_inactive_category_and_optional_auth_csrf_guard` (`integration`):**
   - Judul `< 8` / isi `< 25` / non-anonim tanpa `nama` atau `nim` / email invalid / field ekstra → `422 VALIDATION_ERROR`.
   - Kategori tidak ada, nonaktif (`is_active=False`), atau soft-deleted → `404 CATEGORY_NOT_FOUND`.
   - Mahasiswa login + mengirim `X-CSRF-Token` & `Origin` sah (non-anonim) → `pelapor_id == user.id`; login tetapi tanpa `X-CSRF-Token` → tetap `201` sebagai tamu (`pelapor_id IS NULL`); login + CSRF valid tetapi `mode_identitas = "anonim"` → tetap `pelapor_id IS NULL`.
5. **`test_public_tracking_filters_internal_history_soft_delete_and_survey_flags` (`integration`):**
   - Tambahkan baris `riwayat_status` dengan `tampil_publik=False` (catatan internal rahasia) → pastikan **tidak muncul** di `public_timeline` dan tidak bocor di `ringkasan_terakhir`.
   - Update status ke `Selesai` → verifikasi `progress_percent == 100`, `can_submit_survey == True`; setelah `SurveiKepuasan` ada → `survey_submitted == True`, `can_submit_survey == False`.
   - Tiket tidak ditemukan, soft-deleted (`deleted_at IS NOT NULL`), atau format invalid → `404 TICKET_NOT_FOUND` (case-insensitive lookup tetap bekerja untuk huruf kecil).
6. **`test_public_aspirations_rate_limits_and_safe_db_error_redaction` (`integration`, `security`):**
   - Verifikasi rate limit `POST /api/v1/public/aspirations` (5/15m) memblokir permintaan ke-6 dengan `429 RATE_LIMIT_EXCEEDED` + header `Retry-After` (menggunakan `RATE_LIMIT_PUBLIC_SUBMIT`).
   - Verifikasi kegagalan DB (`OperationalError`) pada `POST` dan `GET` mengembalikan `500 DATABASE_ERROR` tanpa kebocoran SQL/DSN/traceback.

#### [MODIFY] [test_auth06_integration.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_auth06_integration.py) & [test_foundation_stabilization.py](file:///D:/Skripsi/website/backend-sistem-pengaduan-aspirasi-mahasiswa/test/test_foundation_stabilization.py)
- Menambahkan `"/api/v1/public/aspirations"` dan `"/api/v1/public/aspirations/{ticket_code}"` ke `expected_paths` (`13` path / `15` operasi) dan memverifikasi keberadaan dependency `rate_limit` pada keduanya.

---

## Verification Plan

### Automated Tests
1. Jalankan khusus suite Phase 2.2:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest test/test_public_aspirations.py -v
   ```
2. Jalankan seluruh backend test suite (target: **`72 passed, 0 failed, 0 skipped, 0 errors`** — 66 test lama + 6 test baru):
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```

### Structural, Schema, Disk & DB Safety Verification
1. **Alembic & Schema:** `alembic heads` & `alembic current` tetap `47c83f604605 (head)`, `alembic check` pada DB testing terisolasi keluar dengan kode `0`, 0 migrasi baru.
2. **OpenAPI:** Memverifikasi tepat `13` path / `15` operasi aktif (seluruh 13 operasi sebelumnya tetap utuh tanpa perubahan kontrak).
3. **Database, Redis & Disk Hygiene:** Row count 21 tabel `db_pengaduan_aspirasi` 100% identik dengan snapshot awal, 0 DB testing temporer tertinggal, Redis DB `0`/`1` = `0` key, dan direktori `uploads/` proyek tetap kosong (`0` file uji tersisa).
4. **Git Hygiene:** 0 perubahan pada `models.py`, `alembic/versions/*`, `app/modules/{auth,rbac,users}/*`, `.env`, dan repository frontend.
