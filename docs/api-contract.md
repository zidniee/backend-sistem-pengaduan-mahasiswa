# Official Backend API Contract
## Sistem Manajemen Aspirasi Mahasiswa DPM UMS

| Properti Dokumen | Nilai |
| :--- | :--- |
| **Versi Dokumen** | `1.2` |
| **Tanggal** | `2026-12-01` |
| **Versi OpenAPI Backend** | `3.1.0` (`info.version: 1.0.0`, `54` path unik, `81` operasi aktif — mencakup Fase `Foundation`–`Stage 7`) |
| **Status Dokumen** | Resmi — Phase 2.2.0 (`54` path aktif terimplementasi & target lanjutan) |
| **Dokumen Terkait** | [Business Rules](./business-rules.md) · [PRD](./PRD.md) · [Arsitektur Teknis](./architecture.md) · [Blueprint Historis Awal](../requirement_api.md) |

> [!IMPORTANT]
> **Aturan Kejujuran Kontrak API:**
> - **Bagian A (`[Implemented]`)** hanya mendokumentasikan **13 endpoint aktif** (`11` path unik) pada `app/main.py` yang benar-benar terdaftar di OpenAPI `3.1.0`.
> - **Bagian B (`[Frontend Prototype]`)** mendokumentasikan route Next.js (`/api/v1/auth/*` BFF, legacy `/api/auth/*`, `/api/public/*`, `/api/dashboard/*`) sebagai integrasi/prototipe frontend serta peta endpoint yang perlu diperbarui saat migrasi, **bukan** endpoint FastAPI.
> - **Bagian C (`[Planned]`)** mendokumentasikan rancangan endpoint target hasil finalisasi Phase 2.2.0 (`DECIDED` / `PROPOSED` / `OPEN`). Endpoint pada Bagian C **belum tersedia** di FastAPI maupun OpenAPI — pencantumannya tidak berarti sudah diimplementasikan.
> - **`Needs Verification`** menandai perilaku/skenario uji runtime yang belum tercakup test otomatis.
> - Seluruh contoh payload, ID, email, NIM, kode akses, dan nilai waktu pada dokumen ini merupakan **`[Contoh Data Fiktif]`** dan bukan rahasia/kredensial nyata.

---

## 1. Konvensi API

### 1.1 Base URL dan Versioning
- **Direct FastAPI Backend (Lokal):** `http://127.0.0.1:8000` atau `http://localhost:8000`
- **Same-Origin Frontend BFF Proxy (Opsional untuk Auth):** `http://localhost:3000` (meneruskan `/api/v1/auth/*` ke `INTERNAL_API_BASE_URL`)
- **Prefix API Resmi:** `/api/v1` (pengecualian: `GET /health` di root untuk probe infrastruktur)
- **OpenAPI / Swagger (Hanya saat `DEBUG=True`):** `/docs`, `/redoc`, `/openapi.json`

### 1.2 Metode HTTP, CORS Preflight, Content-Type, dan Format Waktu
- **HTTP Methods Endpoint Aktif (OpenAPI `3.1.0`):** `GET`, `POST`, `PUT`, `PATCH` (pada `13` operasi aktif; belum ada operasi aktif dengan metode `DELETE`).
- **CORS Preflight (`OPTIONS`):** Ditangani pada lapisan middleware oleh `CORSMiddleware` ([main.py](../app/main.py#L148-L161)) sebelum masuk ke routing endpoint dan dikecualikan dari `RateLimitMiddleware`, sehingga **`OPTIONS` bukan metode handler endpoint bisnis** (`allow_methods` pada konfigurasi CORS sendiri mencakup `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`).
- **Content-Type:** `application/json` (UTF-8) untuk seluruh endpoint aktif saat ini. *(Endpoint target pengajuan aspirasi `POST /api/v1/public/aspirations` `[Planned]` mendukung `multipart/form-data` untuk upload lampiran biner sekaligus `application/json` tanpa file.)*
- **Format Tanggal & Waktu:** ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ` atau `+00:00`, contoh: `2026-12-01T02:00:00Z`). Seluruh koneksi MySQL dan payload API memakai UTC; konversi ke WIB (`Asia/Jakarta`) dilakukan pada lapisan presentasi UI/ekspor.

### 1.3 Autentikasi Berbasis Cookie & Perilaku Header `Authorization: Bearer`
Backend menerima autentikasi **eksklusif melalui cookie `HttpOnly`**. Dependency `get_current_user()` ([dependencies.py](../app/modules/auth/dependencies.py#L12-L20)) hanya membaca `request.cookies.get(settings.ACCESS_COOKIE_NAME)` dan tidak pernah membaca header HTTP `Authorization`:

| Skenario Pengiriman `Authorization: Bearer` | Perilaku Backend Aktual | Status Verifikasi |
| :--- | :--- | :--- |
| **Dikirim sendiri (tanpa cookie `dpm_ums_session`)** | `raw_access_token` bernilai `None` -> ditolak **`401 UNAUTHENTICATED`**. | Terverifikasi di source code & 3 file test (`test_auth_session.py`, `test_rbac_authorization.py`, `test_auth06_integration.py`). |
| **Dikirim bersamaan dengan cookie `dpm_ums_session` yang valid** | Header `Authorization: Bearer` **diabaikan sepenuhnya** (tidak dipakai, tidak menimpa identitas cookie, dan tidak memicu `401`); autentikasi diproses murni dari cookie `dpm_ums_session` (nilai `Bearer ...` di log tetap disensor oleh `SensitiveDataFilter`). | Terverifikasi secara statis melalui audit source code `app/`; **belum ada test case otomatis di `test/` untuk kombinasi ini (`Needs Verification`)**. |

| Nama Cookie (Default) | Path | `HttpOnly` | `SameSite` | `Secure` | TTL / Max-Age | Fungsi |
| :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| `dpm_ums_session` | `/` | `true` | `lax` *(konfigurabel)* | `false` di dev HTTP; `true` di `production`/HTTPS/`SameSite=none` | `60` menit (`ACCESS_TOKEN_EXPIRE_MINUTES * 60`) atau sisa TTL sesi saat refresh | Menyimpan Access JWT (`HS256`: `sub`, `sid`, `role`, `iat`, `exp`, `jti`). |
| `dpm_ums_refresh` | `/api/v1/auth` | `true` | `lax` | Sama dengan di atas | `7` hari (`rememberMe=false`) atau `14` hari (`rememberMe=true`); saat rotasi dibatasi sisa `sesi.expires_at` | Menyimpan token acak refresh (`48` byte URL-safe); di DB disimpan SHA-256 hash-nya. |
| `dpm_ums_csrf` | `/` | `false` | `lax` | Sama dengan di atas | Mengikuti `refresh_max_age` | Token Double-Submit CSRF yang dibaca oleh frontend JS dan dikirim kembali di header `X-CSRF-Token`. |

- **Proteksi CSRF (`X-CSRF-Token` + `Origin`/`Referer`):**
  - Wajib pada mutasi cookie-authenticated (`/api/v1/auth/refresh`, `/api/v1/auth/logout` saat cookie auth ada, serta seluruh mutasi `/api/v1/users*`).
  - Memeriksa kesamaan origin header `Origin` (atau fallback `Referer`) terhadap `CORS_ORIGINS ∪ {request_origin}`, serta membandingkan nilai cookie `dpm_ums_csrf` dengan header `X-CSRF-Token` secara *constant-time*.
- **Header Rate Limit (Otomatis dari `RateLimitMiddleware` pada path non-exempt & error `429`):**
  - `X-RateLimit-Limit`: Batas permintaan dalam jendela waktu.
  - `X-RateLimit-Remaining`: Sisa kuota pada jendela aktif.
  - `X-RateLimit-Reset`: Detik menuju reset kuota terlama.
  - `Retry-After`: Detik tunggu minimum (muncul saat status `429`).
- **Header Korelasi & Keamanan Standar (Seluruh Respons):**
  - `X-Request-ID`: Mengembalikan header `X-Request-ID` klien bila memenuhi pola `^[A-Za-z0-9._-]{1,64}$`, atau menghasilkan UUID hex 32 karakter baru.
  - `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`.

---

## 2. Response Contract

### 2.1 Bentuk Success Response Aktual (`[Implemented]`)
Sesuai implementasi aktual pada `app/modules/auth/schemas.py`, `app/modules/users/schemas.py`, `app/modules/aspirations/schemas.py`, dan `app/core/health.py`, seluruh **13 endpoint aktif** mengembalikan **payload domain langsung `snake_case`** tanpa wrapper generik:

| Kelompok Endpoint | Bentuk JSON Sukses Aktual | Contoh Struktur |
| :--- | :--- | :--- |
| **Health (`/health`, `/api/v1/health`)** | Status readiness langsung | `{ "status": "healthy", "service": "...", "environment": "...", "timestamp": "...Z", "checks": { "database": { ... } } }` |
| **Metadata Kategori (`GET /api/v1/meta/categories`)** | Daftar master domain | `{ "categories": [CategoryResponse] }` |
| **Auth Login & Refresh** | User + pesan | `{ "user": AuthUserResponse, "message": "..." }` |
| **Auth Me & User Detail** | User tunggal | `{ "user": AuthUserResponse \| ManagedUserResponse }` |
| **Auth Logout** | Status boolean + pesan | `{ "ok": true, "message": "..." }` |
| **List Terpaginasi Standar (13 endpoint list + `ReportPreviewResponse.table`)** | List terpaginasi seragam | `{ "data": [...], "meta": { "page", "limit", "total_items", "total_pages", "has_next", "has_prev" } }` *(dengan `total_pages = 0` bila `total_items = 0`; `mapping_summary` opsional tetap pada `IssueListResponse`)* |
| **User List (`GET /api/v1/users`)** | List terpaginasi | `{ "data": [ManagedUserResponse], "meta": PaginationMeta }` |
| **User Mutasi (`POST`/`PATCH`/`PUT`)** | User termutasi + pesan | `{ "user": ManagedUserResponse, "message": "..." }` |

> [!NOTE]
> **Keputusan `OPEN-03` (`RESOLVED — DECIDED`):**
> File [response.py](../app/core/response.py) memang memuat helper `ApiResponse` / `PaginatedResponse` yang tidak digunakan oleh 13 endpoint aktif (hanya `PaginationMeta`, `ApiErrorResponse`, dan `error_response()` yang dipakai aktif). Keputusan final adalah mempertahankan **payload domain langsung `snake_case`** untuk seluruh endpoint aktif maupun modul baru Fase 2–4 agar konsisten dengan seluruh kontrak aktif dan klien frontend.

### 2.2 Bentuk Error Response Standar (`ApiErrorResponse`) & Pengecualian Endpoint Health
Kecuali respons kesiapan khusus dari endpoint Health saat basis data gagal/timeout (lihat tabel perbandingan di bawah dan §3.1), seluruh error (`4xx`/`5xx`) dari endpoint, `RateLimitMiddleware`, maupun exception tak terduga ditangani oleh global exception handlers pada [exceptions.py](../app/core/exceptions.py) dan dikembalikan melalui `error_response()` dengan bentuk seragam:

```json
{
  "error": "Pesan kesalahan ramah pengguna dalam Bahasa Indonesia.",
  "code": "MACHINE_READABLE_ERROR_CODE",
  "details": null
}
```

| Kondisi Error / Kegagalan | Endpoint Terdampak | Format Payload HTTP `503` Aktual | Sumber Implementasi |
| :--- | :--- | :--- | :--- |
| **Koneksi/Query MySQL Gagal atau Timeout (`3.0s`)** | `GET /health` & `GET /api/v1/health` | **Format Health Readiness Khusus:** `{ "status": "unhealthy", "service": "...", "environment": "...", "timestamp": "...Z", "checks": { "database": { "status": "down", "error": "..." } } }` | `health_check_handler()` ([health.py](../app/core/health.py#L55-L68)) |
| **Redis Rate Limiter Down / Timeout (*Fail-Closed*)** | Seluruh endpoint non-exempt (termasuk `GET /api/v1/health`, **kecuali** `GET /health`) | **Format Global `error_response()`:** `{ "error": "Layanan pembatasan permintaan sementara tidak tersedia.", "code": "SERVICE_UNAVAILABLE", "details": null }` | `RateLimitMiddleware` ([rate_limiter.py](../app/core/rate_limiter.py#L330-L334)) |

*Catatan OpenAPI `422` vs Runtime Aktual:* Skema OpenAPI `/openapi.json` menampilkan `HTTPValidationError` (`{ detail: [...] }`) bawaan FastAPI untuk status `422`, namun saat runtime **`validation_exception_handler` menimpa format tersebut** menjadi envelope `{ "error": "Validasi data input gagal.", "code": "VALIDATION_ERROR", "details": [{ "field": "...", "message": "...", "type": "..." }] }`.

### 2.3 Katalog Error Codes (Aktif vs Persiapan Modul Planned)

#### 2.3.1 Error Codes yang Benar-Benar Dihasilkan Endpoint Aktif, Middleware & Global Handlers (`[Implemented]`)

| HTTP Status | `code` | Sumber / Makna pada Sistem Aktif |
| :---: | :--- | :--- |
| `400` | `INVALID_ROLE_FILTER`, `INVALID_STATUS_FILTER` | Parameter query filter `role`/`status` pada `GET /api/v1/users` tidak valid (`UserManagementService`). |
| `401` | `UNAUTHENTICATED` | Cookie `dpm_ums_session` tidak ada (termasuk Bearer-only tanpa cookie), atau pengguna soft-deleted/tidak ditemukan. |
| `401` | `INVALID_CREDENTIALS` | Email/NIM atau kata sandi salah pada `POST /api/v1/auth/login` (identik untuk akun fiktif & soft-deleted). |
| `401` | `TOKEN_EXPIRED`, `INVALID_TOKEN` | Access JWT kedaluwarsa (`TOKEN_EXPIRED`) atau rusak/tanda tangan tidak cocok (`INVALID_TOKEN`). |
| `401` | `SESSION_REVOKED` | Sesi `sesi_pengguna` sudah dicabut (`revoked_at`) atau melewati `expires_at` DB. |
| `401` | `REFRESH_TOKEN_INVALID`, `REFRESH_TOKEN_REVOKED`, `REFRESH_TOKEN_EXPIRED` | Refresh token kosong/tidak dikenal, dicabut (logout/reuse detection/admin revoke), atau kedaluwarsa. |
| `403` | `ACCOUNT_INACTIVE` | Akun memiliki `status_aktif = false` (diterima hanya setelah password/sesi terverifikasi). |
| `403` | `CSRF_VALIDATION_FAILED` | Header `Origin`/`Referer` ditolak atau header `X-CSRF-Token` tidak cocok dengan cookie `dpm_ums_csrf`. |
| `403` | `FORBIDDEN_PERMISSION`, `FORBIDDEN_ROLE_ESCALATION` | Kekurangan permission DB (mis. `user.manage` dengan 0 default grant), atau percobaan memberi role di luar batas izin aktor (`UserManagementService`). |
| `404` | `ROUTE_NOT_FOUND` | Path URL tidak terdaftar pada aplikasi FastAPI (handler `StarletteHTTPException` 404). |
| `404` | `USER_NOT_FOUND`, `ROLE_NOT_FOUND` | ID pengguna atau role tujuan pada `/api/v1/users*` tidak ditemukan/nonaktif. |
| `405` | `METHOD_NOT_ALLOWED` | Metode HTTP tidak didukung oleh route yang cocok. |
| `409` | `DATABASE_CONFLICT` | Pelanggaran `IntegrityError` SQLAlchemy pada handler global (lapisan pengaman DB). |
| `409` | `EMAIL_ALREADY_EXISTS`, `NIM_ALREADY_EXISTS` | Duplikasi email atau NIM/NIK pada `/api/v1/users`. |
| `409` | `CANNOT_DEACTIVATE_SELF`, `CANNOT_DEMOTE_SELF`, `LAST_ADMIN_PROTECTED` | Guard *anti-self-lockout* dan perlindungan pengelola pengguna aktif terakhir. |
| `422` | `VALIDATION_ERROR`, `INVALID_STAFF_PROFILE` | Gagal validasi Pydantic/input (termasuk `extra="forbid"`, path/query param) atau pengisian `profil_pengurus` untuk role `mahasiswa`. |
| `429` | `RATE_LIMIT_EXCEEDED` | Kuota permintaan global, `auth_refresh`, atau salah satu dari 3 dimensi `login_rate_limit` terlampaui (disertai `Retry-After`). |
| `500` | `DATABASE_ERROR`, `INTERNAL_SERVER_ERROR` | Kegagalan transaksi/koneksi database (`SQLAlchemyError` selain `IntegrityError`) atau error tak terduga (zero leak SQL/traceback). |
| `503` | `SERVICE_UNAVAILABLE` | Redis rate limiter down/timeout (*fail-closed*) dari `RateLimitMiddleware` (termasuk pada `/api/v1/health`; **catatan:** `/health` dan `/api/v1/health` saat MySQL down mengembalikan format readiness khusus `status: "unhealthy"`, bukan envelope `{error, code, details}`). |

#### 2.3.2 Exception Classes, Error Codes & Helper yang Disiapkan / Direncanakan (Belum Dipicu oleh 13 Endpoint Aktif — `[Planned]`)

Komponen di bawah sudah tersedia pada `app/core/exceptions.py`, `app/core/response.py`, atau `app/modules/rbac/`, atau dirancang khusus untuk kontrak target Phase 2.2.0, namun **belum pernah dikembalikan** oleh ke-13 endpoint aktif saat ini:

| Komponen / `code` | Status HTTP | Letak Sumber & Keterangan |
| :--- | :---: | :--- |
| `FORBIDDEN_ROLE` | `403` | Dihasilkan oleh `RbacService.ensure_roles()` / `require_roles()` (`rbac/service.py`) serta peta fallback `_HTTP_STATUS_CODE_MAP` `403`; baru diuji lewat route test dinamis, belum dipasang pada 13 endpoint aktif. |
| `FORBIDDEN_CASE_OWNER` | `403` | Dihasilkan oleh `RbacService.ensure_case_access()` (`rbac/service.py`); disiapkan untuk penegakan BOLA modul kasus (`[Planned]`). |
| `FileUploadException` (`FILE_UPLOAD_ERROR`, `PAYLOAD_TOO_LARGE`, `UNSUPPORTED_MEDIA_TYPE`) | `400` / `413` / `415` | Kelas exception siap pakai di `exceptions.py` untuk validasi ukuran `<= 5 MB`, ekstensi, dan *magic bytes* lampiran (`[Planned]`). |
| `CAPTCHA_REQUIRED`, `CAPTCHA_INVALID`, `CAPTCHA_UNAVAILABLE` | `400` / `422` / `503` | Error code target Phase 2.2.0 untuk verifikasi server-side Cloudflare Turnstile pada `POST /api/v1/public/aspirations` (`[Planned]`). |
| `INVALID_STUDENT_EMAIL`, `EMAIL_NIM_MISMATCH`, `INVALID_LOCATION_COMBINATION`, `FACULTY_STUDY_PROGRAM_MISMATCH` | `422` | Error code validasi target Phase 2.2.0 untuk format `nim@student.ums.ac.id`, kecocokan NIM-email non-anonim, 3 pilihan lokasi, dan konsistensi master fakultas-prodi (`[Planned]`). |
| `TICKET_NOT_FOUND`, `ACCESS_CODE_INVALID`, `ACCESS_CODE_EXPIRED` | `401` / `404` / `410` | Error code target Phase 2.2.0 untuk pelacakan 2 faktor tanpa login (kode akses kedaluwarsa `> 30 hari` pasca-`Selesai`) (`[Planned]`). |
| `MLModelInferenceException` (`ML_INFERENCE_ERROR`) | `500` | Kelas exception di `exceptions.py` (pada submit publik ditangani *graceful degradation* `status_inferensi='gagal'`, tidak membatalkan submit) (`[Planned]`). |
| `DatabaseOperationException` | `500` | Kelas exception di `exceptions.py` (belum pernah di-`raise` eksplisit; saat ini error DB ditangani oleh `sqlalchemy_exception_handler`). |
| Kode fallback generik (`BAD_REQUEST`, `NOT_FOUND`, `CONFLICT`, `HTTP_ERROR`) | `400`/`404`/`409` | Default kelas `AppException` atau peta `_HTTP_STATUS_CODE_MAP` di `exceptions.py`. |
| `ApiResponse`, `PaginatedResponse`, `success_response()`, `paginated_response()` | `200`/`201` | Helper envelope di `app/core/response.py` (tidak dipakai karena `OPEN-03` RESOLVED memakai payload domain langsung). |

---

## 3. Bagian A — Endpoint Aktif `[Implemented]`

Ringkasan seluruh **13 endpoint aktif** (`11` path unik) pada `app/main.py` per verifikasi OpenAPI `3.1.0`:

| No | Method | Path | Modul / Tag | Auth & Permission | CSRF | Rate Limit | Status |
| :---: | :--- | :--- | :--- | :--- | :---: | :--- | :---: |
| 1 | `GET` | `/health` | System Health | Publik | Tidak | Exempt global RL | `[Implemented]` |
| 2 | `GET` | `/api/v1/health` | System Health | Publik | Tidak | Global RL (`60/min`) | `[Implemented]` |
| 3 | `POST` | `/api/v1/auth/login` | Authentication | Publik | Tidak | Global RL + 3-dim `login_rate_limit()` | `[Implemented]` |
| 4 | `POST` | `/api/v1/auth/refresh` | Authentication | Cookie `dpm_ums_refresh` | Wajib bila ada cookie auth / Origin | Global RL + `auth_refresh` (`60/min`) | `[Implemented]` |
| 5 | `GET` | `/api/v1/auth/me` | Authentication | Cookie `dpm_ums_session` (`CurrentUser`) | Tidak | Global RL | `[Implemented]` |
| 6 | `POST` | `/api/v1/auth/logout` | Authentication | Opsional (Idempoten) | Wajib jika ada cookie auth | Global RL | `[Implemented]` |
| 7 | `GET` | `/api/v1/users` | User Management | `CurrentUser` + `user.manage` | Tidak | Global RL | `[Implemented]` |
| 8 | `GET` | `/api/v1/users/{user_id}` | User Management | `CurrentUser` + `user.manage` | Tidak | Global RL | `[Implemented]` |
| 9 | `POST` | `/api/v1/users` | User Management | `CurrentUser` + `user.manage` | Wajib (`require_csrf`) | Global RL | `[Implemented]` |
| 10 | `PATCH` | `/api/v1/users/{user_id}` | User Management | `CurrentUser` + `user.manage` | Wajib (`require_csrf`) | Global RL | `[Implemented]` |
| 11 | `PUT` | `/api/v1/users/{user_id}/role` | User Management | `CurrentUser` + `user.manage` | Wajib (`require_csrf`) | Global RL | `[Implemented]` |
| 12 | `PATCH` | `/api/v1/users/{user_id}/status` | User Management | `CurrentUser` + `user.manage` | Wajib (`require_csrf`) | Global RL | `[Implemented]` |
| 13 | `GET` | `/api/v1/meta/categories` | Metadata (`aspirations`) | Publik | Tidak | Global RL (`60/min`) | `[Implemented]` |

---

### 3.1 System Health

#### 1) `GET /health` &nbsp;|&nbsp; 2) `GET /api/v1/health` `[Implemented]`
- **Tujuan:** Memeriksa kesiapan aplikasi serta konektivitas nyata ke MySQL (`SELECT 1` dan `SELECT @@session.time_zone`) dengan timeout `HEALTHCHECK_DB_TIMEOUT_SECONDS` (`3.0` detik).
- **Authentication / Permission:** Publik (tanpa cookie maupun permission).
- **Rate Limit & Perbedaan Perilaku `503`:**
  - `GET /health` **dikecualikan** dari `RateLimitMiddleware` (ideal untuk probe infrastruktur). Satu-satunya respons `503` berasal dari `health_check_handler()` dengan format readiness khusus (`status: "unhealthy"`).
  - `GET /api/v1/health` **melewati** `RateLimitMiddleware` (`60/minute` per IP). Jika ping MySQL gagal, respons `503` memakai format readiness khusus (`status: "unhealthy"`); namun jika Redis rate limiter gagal/timeout sebelum masuk handler, `RateLimitMiddleware` mengembalikan format global `error_response()` HTTP `503 SERVICE_UNAVAILABLE`.
- **Request Body / Parameters:** Tidak ada.
- **Status Codes:** `200 OK` (healthy), `503 Service Unavailable` (DB unhealthy pada `/health` & `/api/v1/health`, atau Redis rate limiter down pada `/api/v1/health`), `429 Too Many Requests` (`/api/v1/health` saja).

**Contoh Response `200 OK` `[Contoh Data Fiktif]`:**
```json
{
  "status": "healthy",
  "service": "Sistem Manajemen Aspirasi Mahasiswa DPM UMS",
  "environment": "development",
  "timestamp": "2026-12-01T02:00:00.123456Z",
  "checks": {
    "database": {
      "status": "up",
      "latency_ms": 1.84,
      "timezone": "+00:00"
    }
  }
}
```

**Contoh Response `503 Service Unavailable` — Skenario 1: DB Down (`GET /health` & `GET /api/v1/health`) `[Contoh Data Fiktif]`:**
```json
{
  "status": "unhealthy",
  "service": "Sistem Manajemen Aspirasi Mahasiswa DPM UMS",
  "environment": "development",
  "timestamp": "2026-12-01T02:00:05.000000Z",
  "checks": {
    "database": {
      "status": "down",
      "error": "Koneksi basis data gagal atau tidak merespons."
    }
  }
}
```

**Contoh Response `503 Service Unavailable` — Skenario 2: Redis Rate Limiter Down (`GET /api/v1/health` saja):**
```json
{
  "error": "Layanan pembatasan permintaan sementara tidak tersedia.",
  "code": "SERVICE_UNAVAILABLE",
  "details": null
}
```

---

### 3.2 Authentication (`/api/v1/auth`)

#### Skema Bersama `AuthUserResponse`
Field yang dikembalikan pada `/login`, `/refresh`, dan `/me`:
`id` (`int`), `nama` (`string`), `email` (`string`), `role` (`string`), `role_label` (`string`), `nomor_induk` (`string | null`), `status_aktif` (`bool`), `komisi` (`string | null`), `jabatan` (`string | null`), `fakultas` (`string | null`), `prodi` (`string | null`), `permissions` (`string[]`, terurut alfabetis dari live DB).

#### 3) `POST /api/v1/auth/login` `[Implemented]`
- **Tujuan:** Memverifikasi kredensial (email institusi atau NIM/NIK + kata sandi Argon2id), mencatat sesi stateful pada `sesi_pengguna` & generasi ke-1 pada `riwayat_refresh_token`, lalu menyetel 3 cookie autentikasi tanpa mengekspos token di body JSON.
- **Authentication / Permission:** Publik.
- **CSRF / Rate Limit:** Tidak membutuhkan CSRF. Dilindungi `RateLimitMiddleware` (`global:{ip}`) + `login_rate_limit()` 3 dimensi: `(ip, hmac(identifier))` `5/minute`, `(ip)` `30/minute`, dan `(hmac(identifier))` `5/15minute`.
- **Request Body (`LoginRequest`):**
  - `identifier`: `string` wajib, `1..150` karakter (tidak boleh hanya spasi; pencocokan email/NIM *case-insensitive*).
  - `password`: `string` wajib, `6..128` karakter (tidak boleh hanya spasi).
  - `rememberMe` *(alias `remember_me`)*: `boolean`, default `false` (`7` hari vs `14` hari TTL refresh token).
- **Headers & Cookies Response:** Menyetel `Set-Cookie` untuk `dpm_ums_session` (`HttpOnly`, `Path=/`), `dpm_ums_refresh` (`HttpOnly`, `Path=/api/v1/auth`), dan `dpm_ums_csrf` (`HttpOnly=false`, `Path=/`).
- **Status Codes:** `200 OK`, `401 Unauthorized` (`INVALID_CREDENTIALS`), `403 Forbidden` (`ACCOUNT_INACTIVE`), `422 Unprocessable Content` (`VALIDATION_ERROR`), `429 Too Many Requests` (`RATE_LIMIT_EXCEEDED`), `500 Internal Server Error` (`DATABASE_ERROR`), `503 Service Unavailable` (`SERVICE_UNAVAILABLE` bila Redis gangguan).

**Contoh Request `[Contoh Data Fiktif]`:**
```json
{
  "identifier": "contoh.koor@ums.ac.id",
  "password": "ContohPasswordAman123",
  "rememberMe": true
}
```

**Contoh Response `200 OK` `[Contoh Data Fiktif]`:**
```json
{
  "user": {
    "id": 1,
    "nama": "Contoh Koordinator",
    "email": "contoh.koor@ums.ac.id",
    "role": "koordinator",
    "role_label": "Ketua Komisi I — Advokasi & Pengawasan",
    "nomor_induk": "X000000001",
    "status_aktif": true,
    "komisi": "Komisi I (Advokasi & Pengawasan)",
    "jabatan": "Ketua Komisi I — Advokasi & Pengawasan",
    "fakultas": "Fakultas Hukum",
    "prodi": "Ilmu Hukum",
    "permissions": [
      "advocacy.manage",
      "aspiration.assign",
      "aspiration.create",
      "aspiration.resolve",
      "aspiration.update",
      "aspiration.verify",
      "aspiration.view",
      "case.view_own",
      "classification.validate",
      "dashboard.view",
      "report.export"
    ]
  },
  "message": "Login berhasil."
}
```

#### 4) `POST /api/v1/auth/refresh` `[Implemented]`
- **Tujuan:** Memvalidasi CSRF dan cookie refresh token, melakukan rotasi token atomik dengan penguncian baris InnoDB (`FOR UPDATE`), mendeteksi pemakaian ulang token lama (*reuse detection* -> mencabut seluruh *token family* sesi tersebut), serta menerbitkan 3 cookie baru dengan `Max-Age` dibatasi sisa masa berlaku `sesi.expires_at`.
- **Authentication / Permission:** Cookie `dpm_ums_refresh`.
- **CSRF / Rate Limit:** `validate_csrf_for_state_change` memeriksa `Origin`/`Referer` dan wajib header `X-CSRF-Token` cocok dengan cookie `dpm_ums_csrf` bila request membawa cookie auth (`dpm_ums_session`, `dpm_ums_refresh`, atau `dpm_ums_csrf`). Rate limit `global:{ip}` + `auth_refresh` (`60/minute`). *(Jika request tanpa cookie auth dan tanpa `Origin`/`Referer` asing, CSRF pass-through lalu service mengembalikan `401 REFRESH_TOKEN_INVALID` + `clear_auth_cookies`.)*
- **Request Body:** Tidak diperlukan (atau `{}`).
- **Perilaku Error & Cookie Clearing:**
  - Jika gagal validasi CSRF (`403 CSRF_VALIDATION_FAILED`), cookie pengguna **tidak** dihapus.
  - Jika gagal pada `AuthService.refresh_access_session` (`401 REFRESH_TOKEN_INVALID`, `REFRESH_TOKEN_REVOKED`, `REFRESH_TOKEN_EXPIRED`, `UNAUTHENTICATED`, atau `403 ACCOUNT_INACTIVE`), respons menyertakan `Set-Cookie` penghapusan (`Max-Age=0`) untuk ketiga cookie auth.
- **Status Codes:** `200 OK`, `401 Unauthorized`, `403 Forbidden`, `429 Too Many Requests`, `500 Internal Server Error` (`DATABASE_ERROR`), `503 Service Unavailable`.

**Contoh Response `200 OK` `[Contoh Data Fiktif]`:**
```json
{
  "user": {
    "id": 1,
    "nama": "Contoh Koordinator",
    "email": "contoh.koor@ums.ac.id",
    "role": "koordinator",
    "role_label": "Ketua Komisi I — Advokasi & Pengawasan",
    "nomor_induk": "X000000001",
    "status_aktif": true,
    "komisi": "Komisi I (Advokasi & Pengawasan)",
    "jabatan": "Ketua Komisi I — Advokasi & Pengawasan",
    "fakultas": "Fakultas Hukum",
    "prodi": "Ilmu Hukum",
    "permissions": [
      "advocacy.manage",
      "aspiration.assign",
      "aspiration.create",
      "aspiration.resolve",
      "aspiration.update",
      "aspiration.verify",
      "aspiration.view",
      "case.view_own",
      "classification.validate",
      "dashboard.view",
      "report.export"
    ]
  },
  "message": "Sesi berhasil diperbarui."
}
```

#### 5) `GET /api/v1/auth/me` `[Implemented]`
- **Tujuan:** Mengembalikan identitas pengguna aktif beserta daftar permission terbaru dari DB (`roles`/`permissions`/`role_permissions`), memvalidasi tanda tangan JWT + keaktifan `sesi_pengguna` + `status_aktif` + `deleted_at IS NULL`.
- **Authentication / Permission:** Wajib cookie `dpm_ums_session` (`CurrentUser`). Tidak ada permission khusus selain akun aktif.
- **CSRF / Rate Limit:** Tidak butuh CSRF. Dilindungi `RateLimitMiddleware` (`60/minute`).
- **Status Codes:** `200 OK`, `401 Unauthorized` (`UNAUTHENTICATED`, `INVALID_TOKEN`, `TOKEN_EXPIRED`, `SESSION_REVOKED`), `403 Forbidden` (`ACCOUNT_INACTIVE`), `429`, `500`, `503`.

**Contoh Response `200 OK` `[Contoh Data Fiktif]`:**
```json
{
  "user": {
    "id": 3,
    "nama": "Contoh Mahasiswa",
    "email": "contoh.mhs@student.ums.ac.id",
    "role": "mahasiswa",
    "role_label": "Mahasiswa UMS",
    "nomor_induk": "X200000003",
    "status_aktif": true,
    "komisi": null,
    "jabatan": null,
    "fakultas": null,
    "prodi": null,
    "permissions": ["aspiration.create"]
  }
}
```

#### 6) `POST /api/v1/auth/logout` `[Implemented]`
- **Tujuan:** Mengakhiri sesi secara idempoten, mencabut baris `sesi_pengguna` (berdasarkan `sid` dari access JWT walaupun sudah expired dan/atau hash dari `dpm_ums_refresh`) beserta `riwayat_refresh_token`, dan menghapus ketiga cookie autentikasi (`Max-Age=0`).
- **Authentication / Permission:** Opsional/Idempoten (mengembalikan `200` walaupun tanpa sesi).
- **CSRF / Rate Limit:** Wajib `Origin`/`Referer` valid; jika request membawa cookie auth (`dpm_ums_session`, `dpm_ums_refresh`, atau `dpm_ums_csrf`), wajib menyertakan header `X-CSRF-Token` yang cocok (`403 CSRF_VALIDATION_FAILED`). Dilindungi `RateLimitMiddleware`.
- **Status Codes:** `200 OK`, `403 Forbidden` (`CSRF_VALIDATION_FAILED`), `429`, `500` (`DATABASE_ERROR`), `503`.

**Contoh Response `200 OK`:**
```json
{
  "ok": true,
  "message": "Sesi berhasil diakhiri."
}
```

---

### 3.3 User Management (`/api/v1/users`)

> [!IMPORTANT]
> Seluruh 6 endpoint `/api/v1/users*` mewajibkan `CurrentUser` + permission **`user.manage`**. Karena `user.manage` memiliki **0 default grant** di DB, seluruh role standar (`koordinator`, `anggota`, `mahasiswa`) akan menerima `403 FORBIDDEN_PERMISSION` sampai grant diberikan secara eksplisit.

#### Skema Bersama `ManagedUserResponse` & `StaffProfileInput`/`Response`
- **`ManagedUserResponse`:** `id`, `nama`, `email`, `role`, `role_label`, `nomor_induk`, `status_aktif`, `created_at` (ISO UTC), `updated_at` (ISO UTC), `profil_pengurus` (`StaffProfileResponse | null` — pada `UserManagementService` hanya diserialisasi jika `profil_pengurus.deleted_at IS NULL` dan role ∈ `{"koordinator", "anggota"}`).
- **`StaffProfileInput` (`extra="forbid"`):** `komisi?` (`2..100`), `jabatan?` (`2..150`), `fakultas?` (`<=100`), `prodi?` (`<=100`), `spesialisasi?` (`string[]`, alias `spesialisasi_json`, `spesialisasiJson`), `ketersediaan?` (`tersedia | padat | cuti_sidang`), `kapasitas_maksimal?` (`1..50`, alias `kapasitasMaksimal`).

> **Catatan Sinkronisasi Pra-Integrasi (Tahap 7.1–7.4):**
> 1. Seluruh 13 endpoint daftar terpaginasi dan `ReportPreviewResponse.table` menggunakan wrapper seragam `{ "data": [...], "meta": PaginationMeta }` dengan `meta` mencakup `page`, `limit`, `total_items`, `total_pages` (`0` saat `total_items == 0`), `has_next`, dan `has_prev`; sementara 5 endpoint dropdown `/api/v1/meta/*` tetap mengembalikan array domain ringan tanpa pagination.
> 2. Endpoint `GET /api/v1/users*` mendukung pengelolaan lintas peran oleh `super_admin` (`user.manage`) sambil mengunci aktor non-`super_admin` dengan aturan subset permission & anti-eskalasi ke `super_admin`.

#### 7) `GET /api/v1/users` `[Implemented]`
- **Tujuan:** Menampilkan daftar akun pengguna non-deleted terpaginasi (`id ASC`) dengan pencarian dan filter.
- **Auth & Permission:** `CurrentUser` + `user.manage`.
- **Query Parameters:**
  - `page`: `integer >= 1` (default `1`)
  - `limit`: `integer 1..100` (default `10`)
  - `search`: `string <= 150` (pencarian *case-insensitive* `LIKE` dengan escaping `%`/`_`/`\` pada `nama`, `email`, `nomor_induk`)
  - `role`: `string <= 50` (`koordinator`, `anggota`, `mahasiswa`, atau `all`; selainnya -> `400 INVALID_ROLE_FILTER`)
  - `status`: `string <= 20` (`all`, `active`/`aktif`/`true`/`1`, `inactive`/`nonaktif`/`false`/`0`; selainnya -> `400 INVALID_STATUS_FILTER`)
- **Status Codes:** `200 OK`, `400 Bad Request`, `401 Unauthorized`, `403 Forbidden`, `422`, `429`, `500`, `503`.

**Contoh Response `200 OK` `[Contoh Data Fiktif]`:**
```json
{
  "data": [
    {
      "id": 2,
      "nama": "Contoh Anggota",
      "email": "contoh.anggota@dpm.ums.ac.id",
      "role": "anggota",
      "role_label": "Anggota Komisi I — Advokasi & Pengawasan",
      "nomor_induk": "X000000002",
      "status_aktif": true,
      "created_at": "2026-12-01T01:00:00Z",
      "updated_at": "2026-12-01T01:00:00Z",
      "profil_pengurus": {
        "komisi": "Komisi I (Advokasi & Pengawasan)",
        "jabatan": "Anggota Komisi I — Advokasi & Pengawasan",
        "fakultas": "FKIP",
        "prodi": "PGSD",
        "spesialisasi": ["Fasilitas Kampus"],
        "ketersediaan": "tersedia",
        "kapasitas_maksimal": 8
      }
    }
  ],
  "meta": {
    "page": 1,
    "limit": 10,
    "total_items": 1,
    "total_pages": 1,
    "has_next": false,
    "has_prev": false
  }
}
```

#### 8) `GET /api/v1/users/{user_id}` `[Implemented]`
- **Tujuan:** Mengambil detail satu pengguna non-deleted beserta profil pengurusnya (tanpa `kata_sandi`).
- **Auth & Permission:** `CurrentUser` + `user.manage`.
- **Path Parameter:** `user_id` (`integer >= 1`).
- **Status Codes:** `200 OK` (`UserDetailResponse`), `401`, `403`, `404 USER_NOT_FOUND`, `422`, `429`, `500`, `503`.

**Contoh Response `200 OK` `[Contoh Data Fiktif]`:**
```json
{
  "user": {
    "id": 2,
    "nama": "Contoh Anggota",
    "email": "contoh.anggota@dpm.ums.ac.id",
    "role": "anggota",
    "role_label": "Anggota Komisi I — Advokasi & Pengawasan",
    "nomor_induk": "X000000002",
    "status_aktif": true,
    "created_at": "2026-12-01T01:00:00Z",
    "updated_at": "2026-12-01T01:00:00Z",
    "profil_pengurus": null
  }
}
```

#### 9) `POST /api/v1/users` `[Implemented]`
- **Tujuan:** Membuat akun pengguna baru dengan hash Argon2id, pengecekan duplikasi email/NIM, validasi role aktif DB, dan pencegahan *role escalation*.
- **Auth, Permission & CSRF:** `CurrentUser` + `user.manage` + `require_csrf` (`Origin`/`Referer` + `X-CSRF-Token`).
- **Request Body (`CreateUserRequest`, `extra="forbid"`):**
  - `nama` (`2..150`), `email` (`5..150`, validasi format & lowercase), `password` (`8..128`, wajib kombinasi huruf+angka, menolak daftar sandi lemah & tidak boleh sama dengan email/local-part/NIM), `role` (`1..50`), `nomor_induk?` (`3..30` regex `[A-Za-z0-9._-]`, alias `nomorInduk`/`nim`), `status_aktif?` (`bool`, default `true`, alias `statusAktif`), `profil_pengurus?` (`StaffProfileInput`, alias `profilPengurus` — ditolak `422 INVALID_STAFF_PROFILE` bila `role` adalah `mahasiswa`).
- **Status Codes:** `201 Created` (`UserMutationResponse`), `401`, `403` (`FORBIDDEN_PERMISSION`, `CSRF_VALIDATION_FAILED`, `FORBIDDEN_ROLE_ESCALATION`), `404 ROLE_NOT_FOUND`, `409` (`EMAIL_ALREADY_EXISTS`, `NIM_ALREADY_EXISTS`), `422` (`VALIDATION_ERROR`, `INVALID_STAFF_PROFILE`), `429`, `500`, `503`.

**Contoh Request `[Contoh Data Fiktif]`:**
```json
{
  "nama": "Contoh Pengurus Baru",
  "email": "pengurus.baru@dpm.ums.ac.id",
  "password": "ContohSandiKuat99",
  "role": "anggota",
  "nomor_induk": "X100000099",
  "status_aktif": true,
  "profil_pengurus": {
    "jabatan": "Anggota Komisi I — Bidang Akademik",
    "fakultas": "FKI",
    "prodi": "Informatika",
    "spesialisasi": ["Akademik & KRS"],
    "kapasitas_maksimal": 8
  }
}
```

**Contoh Response `201 Created` `[Contoh Data Fiktif]`:**
```json
{
  "user": {
    "id": 4,
    "nama": "Contoh Pengurus Baru",
    "email": "pengurus.baru@dpm.ums.ac.id",
    "role": "anggota",
    "role_label": "Anggota Komisi I — Advokasi & Pengawasan",
    "nomor_induk": "X100000099",
    "status_aktif": true,
    "created_at": "2026-12-01T02:10:00Z",
    "updated_at": "2026-12-01T02:10:00Z",
    "profil_pengurus": {
      "komisi": "Komisi I (Advokasi & Pengawasan)",
      "jabatan": "Anggota Komisi I — Bidang Akademik",
      "fakultas": "FKI",
      "prodi": "Informatika",
      "spesialisasi": ["Akademik & KRS"],
      "ketersediaan": "tersedia",
      "kapasitas_maksimal": 8
    }
  },
  "message": "Pengguna baru berhasil dibuat."
}
```

#### 10) `PATCH /api/v1/users/{user_id}` `[Implemented]`
- **Tujuan:** Memperbarui profil pengguna (`nama`, `email`, `nomor_induk`, `profil_pengurus`) tanpa mengubah kata sandi, role, status aktif, atau permission.
- **Auth, Permission & CSRF:** `CurrentUser` + `user.manage` + `require_csrf`.
- **Path Parameter:** `user_id` (`integer >= 1`).
- **Request Body (`UpdateUserProfileRequest`, `extra="forbid"`):** Minimal satu field dari `nama?`, `email?`, `nomor_induk?` (`null` diperbolehkan untuk mengosongkan NIM), `profil_pengurus?`. Mengirim body `{}` atau field terlarang (`password`, `role`, `status_aktif`, `permissions`) ditolak `422`; mengirim `nama: null` atau `email: null` ditolak `422`.
- **Status Codes:** `200 OK` (`UserMutationResponse`), `401`, `403`, `404 USER_NOT_FOUND`, `409` (`EMAIL_ALREADY_EXISTS`, `NIM_ALREADY_EXISTS`), `422` (`VALIDATION_ERROR`, `INVALID_STAFF_PROFILE`), `429`, `500`, `503`.

**Contoh Request & Response `200 OK` `[Contoh Data Fiktif]`:**
```json
{
  "nama": "Contoh Pengurus Diperbarui",
  "profil_pengurus": {
    "ketersediaan": "padat",
    "kapasitas_maksimal": 10
  }
}
```
```json
{
  "user": {
    "id": 4,
    "nama": "Contoh Pengurus Diperbarui",
    "email": "pengurus.baru@dpm.ums.ac.id",
    "role": "anggota",
    "role_label": "Anggota Komisi I — Advokasi & Pengawasan",
    "nomor_induk": "X100000099",
    "status_aktif": true,
    "created_at": "2026-12-01T02:10:00Z",
    "updated_at": "2026-12-01T02:15:00Z",
    "profil_pengurus": {
      "komisi": "Komisi I (Advokasi & Pengawasan)",
      "jabatan": "Anggota Komisi I — Bidang Akademik",
      "fakultas": "FKI",
      "prodi": "Informatika",
      "spesialisasi": ["Akademik & KRS"],
      "ketersediaan": "padat",
      "kapasitas_maksimal": 10
    }
  },
  "message": "Profil pengguna berhasil diperbarui."
}
```

#### 11) `PUT /api/v1/users/{user_id}/role` `[Implemented]`
- **Tujuan:** Mengubah role pengguna secara terkontrol dengan guard anti-eskalasi (`target_perms ⊆ actor_perms`), anti-self-demote, perlindungan admin aktif terakhir, dan pencabutan seluruh sesi aktif target jika role berubah.
- **Auth, Permission & CSRF:** `CurrentUser` + `user.manage` + `require_csrf`.
- **Path Parameter:** `user_id` (`integer >= 1`).
- **Request Body (`UpdateUserRoleRequest`, `extra="forbid"`):** `role` (`string`, wajib), `profil_pengurus?` (`StaffProfileInput`, hanya boleh jika role tujuan `koordinator` atau `anggota`).
- **Status Codes:** `200 OK` (`UserMutationResponse`), `401`, `403` (`FORBIDDEN_PERMISSION`, `CSRF_VALIDATION_FAILED`, `FORBIDDEN_ROLE_ESCALATION`), `404` (`USER_NOT_FOUND`, `ROLE_NOT_FOUND`), `409` (`CANNOT_DEMOTE_SELF`, `LAST_ADMIN_PROTECTED`), `422`, `429`, `500`, `503`.

**Contoh Request `[Contoh Data Fiktif]`:**
```json
{
  "role": "koordinator",
  "profil_pengurus": {
    "jabatan": "Ketua Komisi I — Advokasi & Pengawasan"
  }
}
```

#### 12) `PATCH /api/v1/users/{user_id}/status` `[Implemented]`
- **Tujuan:** Mengaktifkan (`true`) atau menonaktifkan (`false`) akun pengguna. Penonaktifan melarang pengelola menonaktifkan diri sendiri maupun pengelola aktif terakhir, serta otomatis mencabut seluruh sesi & refresh token aktif target di DB.
- **Auth, Permission & CSRF:** `CurrentUser` + `user.manage` + `require_csrf`.
- **Path Parameter:** `user_id` (`integer >= 1`).
- **Request Body (`UpdateUserStatusRequest`, `extra="forbid"`):** `status_aktif` (`boolean`, alias `statusAktif`).
- **Status Codes:** `200 OK` (`UserMutationResponse`), `401`, `403`, `404 USER_NOT_FOUND`, `409` (`CANNOT_DEACTIVATE_SELF`, `LAST_ADMIN_PROTECTED`), `422`, `429`, `500`, `503`.

**Contoh Request & Response `200 OK` `[Contoh Data Fiktif]`:**
```json
{
  "status_aktif": false
}
```
```json
{
  "user": {
    "id": 4,
    "nama": "Contoh Pengurus Diperbarui",
    "email": "pengurus.baru@dpm.ums.ac.id",
    "role": "koordinator",
    "role_label": "Ketua Komisi I — Advokasi & Pengawasan",
    "nomor_induk": "X100000099",
    "status_aktif": false,
    "created_at": "2026-12-01T02:10:00Z",
    "updated_at": "2026-12-01T02:20:00Z",
    "profil_pengurus": {
      "komisi": "Komisi I (Advokasi & Pengawasan)",
      "jabatan": "Ketua Komisi I — Advokasi & Pengawasan",
      "fakultas": "FKI",
      "prodi": "Informatika",
      "spesialisasi": ["Akademik & KRS"],
      "ketersediaan": "padat",
      "kapasitas_maksimal": 10
    }
  },
  "message": "Akun pengguna berhasil dinonaktifkan."
}
```

---

### 3.4 Metadata (`/api/v1/meta`)

#### 13) `GET /api/v1/meta/categories` `[Implemented]`
- **Tujuan:** Mengambil seluruh master kategori aspirasi aktif (`is_active = True`) yang belum dihapus lunak (`deleted_at IS NULL`) dari tabel MySQL `kategori`, terurut deterministik berdasarkan `id ASC`. *(Catatan Phase 2.2.0: kategori tidak lagi dipilih mahasiswa pada form pengajuan publik, tetapi endpoint ini tetap aktif untuk referensi filter/dashboard internal dan disinkronkan dengan pengelolaan master oleh Ketua Komisi I (`koordinator`) melalui `master.kategori.manage`.)*
- **Authentication / Permission:** Publik (tanpa cookie sesi maupun RBAC; read-only `GET`, menolak `POST`/`PUT`/`PATCH`/`DELETE` dengan `405 METHOD_NOT_ALLOWED`).
- **Rate Limit:** Global `RateLimitMiddleware` (`60/minute`).
- **Response Schema (`CategoryListResponse`):** `{ "categories": [{ "id": int, "nama": str, "deskripsi": str | null, "target_sla_hari": int }] }`. Tidak mengekspos kolom audit internal (`created_at`, `updated_at`, `deleted_at`, `is_active`). Mengembalikan `{ "categories": [] }` (`200 OK`) bila tidak ada kategori aktif.
- **Status Codes:** `200 OK`, `405 METHOD_NOT_ALLOWED`, `429 RATE_LIMIT_EXCEEDED`, `500 DATABASE_ERROR` (tanpa bocor detail SQL/DSN), `503 SERVICE_UNAVAILABLE`.

**Contoh Response `200 OK` (Data Seed Aktual):**
```json
{
  "categories": [
    {
      "id": 1,
      "nama": "Fasilitas Kampus",
      "deskripsi": "Kerusakan fasilitas fisik, ruang kuliah, AC, proyektor, listrik, dan prasarana kampus.",
      "target_sla_hari": 5
    },
    {
      "id": 2,
      "nama": "Finansial & UKT",
      "deskripsi": "Banding UKT, cicilan pembayaran, keringanan biaya kuliah, dan informasi beasiswa.",
      "target_sla_hari": 7
    }
  ]
}
```

---

## 4. Bagian B — Integrasi Frontend `[Frontend Prototype]`

> [!WARNING]
> Seluruh route di bawah berada di repository **frontend Next.js** (`src/app/api/**`), **bukan** endpoint FastAPI. Route `/api/public/*` dan `/api/dashboard/*` masih menggunakan penyimpanan volatil in-memory (`globalThis.__dpmCoordinatorStore`) dan tidak menyimpan data ke MySQL.

### 4.1 Klasifikasi 21 Route Handler di Frontend Next.js

| Kelompok | Path di Next.js (`src/app/api/`) | Method | Mekanisme Guard & CSRF | Keterangan & Pemetaan ke Backend |
| :--- | :--- | :--- | :--- | :--- |
| **BFF Auth Proxy** (4 route) | `/api/v1/auth/login`, `/refresh`, `/me`, `/logout` | `POST`, `POST`, `GET`, `POST` | `proxyToBackendAuth()` → `${INTERNAL_API_BASE_URL}/api/v1/auth/*` | **`[Implemented]` (Proxy):** Meneruskan `Cookie`, `Origin`, `Referer`, `X-CSRF-Token`, `X-Forwarded-For`, seluruh `Set-Cookie`, dan `Retry-After`/`X-RateLimit-*`/`X-Request-ID`. |
| **Legacy Auth Retired** (3 route) | `/api/auth/login`, `/api/auth/logout`, `/api/auth/me` | `POST`, `POST`, `GET` | Mengembalikan `503 AUTH_PROVIDER_UNCONFIGURED` | **Dipensiunkan:** Digantikan oleh `/api/v1/auth/*`. |
| **Prototipe Publik** (2 route) | `/api/public/aspirations` | `POST` | Publik (tanpa auth) | **`[Frontend Prototype]`:** Menerima JSON `categoryIndex` (`0..6`), `campusIndex`, tanpa `email`/`whatsapp`/`isConfidential` & tanpa upload biner. Target: `POST /api/v1/public/aspirations` `[Planned]`. |
| | `/api/public/aspirations/[ticket]` | `GET` | Publik (tersanitasi) | **`[Frontend Prototype]`:** Lookup tiket di memori; tidak mengembalikan timeline DB maupun status survei. Target: `GET /api/v1/public/aspirations/{ticketCode}` `[Planned]`. |
| **Prototipe Dashboard** (12 route, 19 handler) | `/api/dashboard/summary` | `GET` | `requireCoordinatorSession` (`dashboard.view`) | Query: `period`, `range`. Target: `GET /api/v1/dashboard/summary` `[Planned]`. |
| | `/api/dashboard/aspirations` | `GET`, `POST` | `requireCoordinatorSession` + CSRF pada `POST` | `GET` filter intake; `POST` pencatatan aspirasi manual koordinator di memori. Target: modul `aspirations` `[Planned]`. |
| | `/api/dashboard/aspirations/[id]` | `GET`, `PATCH` | `requireCoordinatorSession` + CSRF pada `PATCH` | `PATCH` aksi `accept`, `request_info`, `reject`, `validate_classification`. Target: modul `aspirations` & `classification` `[Planned]`. |
| | `/api/dashboard/aspirations/[id]/promote` | `POST` | `requireCoordinatorSession` + CSRF | Promosi ke kasus operasional in-memory. Target: `POST /api/v1/dashboard/aspirations/{id}/promote` `[Planned]`. |
| | `/api/dashboard/cases` | `GET` | `requireCommissionStaffSession` + BOLA (`anggota` ditolak `mode=board`, dikunci `scopeAssigneeId`) | Target: `GET /api/v1/dashboard/cases` `[Planned]`. |
| | `/api/dashboard/cases/[id]` | `GET`, `PATCH` | `requireCommissionStaffSession` + CSRF pada `PATCH` + BOLA (`FORBIDDEN_CASE_OWNER`) | Target: `GET/PATCH /api/v1/dashboard/cases/{id}` `[Planned]`. |
| | `/api/dashboard/cases/[id]/assign` | `POST` | `requireCoordinatorSession` + CSRF | Target: `POST /api/v1/dashboard/cases/{id}/assign` `[Planned]`. |
| | `/api/dashboard/team` | `GET` | `requireCoordinatorSession` | Query `period`. Target: `GET /api/v1/dashboard/team` `[Planned]`. |
| | `/api/dashboard/audiences` | `GET`, `POST` | `requireCoordinatorSession` + CSRF pada `POST` | Target: `GET/POST /api/v1/dashboard/audiences` `[Planned]`. |
| | `/api/dashboard/issues` | `GET`, `POST` | `requireCoordinatorSession` + CSRF pada `POST` | Query `period`. Target: `GET/POST /api/v1/dashboard/issues` `[Planned]`. |
| | `/api/dashboard/reports/export` | `GET` | `requireCoordinatorSession` | Query 16 parameter filter/preview/download (`pdf`/`xlsx`/`csv`). Target: `GET /api/v1/dashboard/reports/export` `[Planned]`. |
| | `/api/dashboard/reports/history` | `GET` | `requireCoordinatorSession` | Query `q`, `period`, `type`, `format`, `page`, `pageSize`. Target: `GET /api/v1/dashboard/reports/history` `[Planned]`. |

### 4.2 Kesenjangan Integrasi & Endpoint Prototipe yang Perlu Diperbarui Saat Migrasi ke FastAPI
1. **Form `/aspirasi/kirim` (`POST /api/public/aspirations` → `POST /api/v1/public/aspirations`):**
   - Prototipe saat ini mengirim JSON dengan `categoryIndex` (`0..6`) dan `campusIndex` tanpa upload file biner, tanpa CAPTCHA, dan tanpa `email`/`whatsapp`.
   - Sesuai aturan bisnis final Phase 2.2.0 ([business-rules.md](./business-rules.md)), saat bermigrasi ke FastAPI: (a) **hapus input kategori** dari form mahasiswa, (b) dukung **3 model pengiriman** (Anonim: hanya Email & WA opsional; Non-Anonim Tanpa Login: wajib Nama, NIM, Email `nim@student.ums.ac.id` cocok NIM, WA; Non-Anonim Dengan Login: auto-fill), (c) ganti `campusIndex` menjadi **3 pilihan lokasi kejadian** (`lokasi_id` / `lokasi_lainnya` / tanpa lokasi) + opsional `tanggal_kejadian`, (d) kirim token **CAPTCHA Cloudflare Turnstile**, dan (e) gunakan `multipart/form-data` saat melampirkan file biner ≤ 5 MB.
2. **Halaman `/aspirasi/lacak` (`GET /api/public/aspirations/[ticket]` → `POST /api/v1/public/aspirations/track` `PROPOSED` / `GET /api/v1/my/aspirations`):**
   - Prototipe saat ini hanya menerima 1 faktor (`ticket`). Saat bermigrasi ke FastAPI, pelacakan tanpa login wajib menambahkan input **Kode Akses Rahasia** (aktif hingga `Selesai + 30 hari`), sedangkan pengguna login melacak melalui riwayat akunnya.
3. **Halaman `/aspirasi/progres` & `/aspirasi/statistik`:** Masih membaca data statis TypeScript; targetnya membaca `GET /api/v1/public/aspirations` (khusus `is_publik = true` untuk *workflow tracking* tindakan Komisi tanpa kode akses/PII) dan `GET /api/v1/public/aspirations/statistics`.
4. **Endpoint `/api/v1/users*` & Manajemen Master Data Formulir (`/api/v1/admin/meta/*`):** Belum memiliki antarmuka UI di Next.js (`[Planned]`).
5. **Halaman `/register`:** `RegisterForm.tsx` bersifat gate client-side; `authService.register()` melempar `403 REGISTRATION_MANAGED_BY_SECRETARIAT`.

---

## 5. Bagian C — Endpoint Target `[Planned — Kontrak Finalisasi Phase 2.2.0]`

> [!CAUTION]
> Seluruh endpoint dalam Bagian C berstatus **`[Planned]`** — **belum diimplementasikan** di router FastAPI dan **belum ada** di skema OpenAPI `3.1.0`. Kontrak pada §5.1–§5.2 mencerminkan aturan bisnis final Phase 2.2.0 ([business-rules.md](./business-rules.md)) dengan pembedaan label `DECIDED` / `PROPOSED` / `OPEN`. Seluruh payload sukses menggunakan **payload domain langsung `snake_case`** (`OPEN-03` RESOLVED) dan seluruh error menggunakan `{ error, code, details }`.

### 5.1 Metadata Publik & Pengelolaan Master Data Formulir (Ketua Komisi I / `master.*.manage`)

| Method | Path | Tujuan | Aktor / Auth & Permission | Status |
| :--- | :--- | :--- | :--- | :---: |
| `GET` | `/api/v1/meta/faculties` | Daftar master `fakultas` aktif (non-deleted) untuk dropdown asal pelapor opsional. | Publik (read-only) | `[Implemented — Gelombang 4.3]` (`DECIDED`) |
| `GET` | `/api/v1/meta/study-programs` | Daftar master `program_studi` aktif dengan induk `fakultas` aktif; filter opsional `?fakultas_id=` (cascading dropdown). | Publik (read-only) | `[Implemented — Gelombang 4.3]` (`DECIDED`) |
| `GET` | `/api/v1/meta/locations` | Daftar master `lokasi_kejadian` aktif (`nama_gedung`, `lantai`, `keterangan`) untuk opsi "Lokasi terdaftar". | Publik (read-only) | `[Implemented — Gelombang 4.3]` (`DECIDED`) |
| `GET` | `/api/v1/dashboard/meta/target-units` | Daftar `unit_tujuan` aktif berbasis database (`id`, `kode`, `nama`, `deskripsi`) khusus referensi filter internal, validasi HITL, advokasi, dan laporan. *(Endpoint lama `/api/v1/meta/target-units` telah dihapus dari jalur publik; mengembalikan `404`.)* | `CurrentUser` + salah satu permission operasional (`aspiration.view`, `aspiration.assign`, `classification.validate`, `dashboard.view`, `advocacy.manage`, `report.export`, `master.unit_tujuan.manage`) | `[Implemented — AUD-82-01 Remediation]` (`DECIDED`) |
| `GET`/`POST`/`PATCH`/`DELETE` | `/api/v1/admin/meta/{faculties,study-programs,locations,categories}` | CRUD master data formulir (list terpaginasi `{ data, meta }` dengan search/filter/sort, detail beserta ringkasan referensi, tambah, ubah/nonaktifkan `is_active`, serta soft delete yang menolak `409 MASTER_DATA_IN_USE` bila sudah direferensikan). Data operasional awal dibiarkan kosong untuk diisi Ketua Komisi I. | `CurrentUser` + permission granular (`master.fakultas.manage`, `master.prodi.manage`, `master.lokasi.manage`, `master.kategori.manage` — dipegang **Ketua Komisi I / `koordinator`**) + CSRF pada `POST`/`PATCH`/`DELETE` | `[Implemented — Gelombang 4.3]` (`DECIDED` kewenangan Ketua Komisi I & permission-based · `PROPOSED` path) |
| `GET`/`POST`/`PATCH`/`DELETE` | `/api/v1/admin/meta/target-units` | CRUD master `unit_tujuan` berbasis database (`kode` & `nama` non-reuse unik, penguncian perubahan `kode` dengan `409 TARGET_UNIT_CODE_LOCKED` bila `ml_class_label` terisi atau sudah direferensikan, pemisahan label ML *frozen*, dan tolak hapus `409 MASTER_DATA_IN_USE` lintas `aspirasi`/`audiensi`/`rekomendasi_isu`/`prediksi_ml`/`riwayat_validasi_klasifikasi`). | `CurrentUser` + `master.unit_tujuan.manage` (eksklusif **Ketua Komisi I / `koordinator`**) + CSRF pada `POST`/`PATCH`/`DELETE` | `[Implemented — Phase 8.2.1]` (`DECIDED`) |

> [!NOTE]
> **Pemisahan Metadata Publik vs Internal & Otorisasi Master Data:** Keempat endpoint `/api/v1/meta/{faculties,study-programs,locations,categories}` bersifat read-only publik tanpa PII. Sebaliknya, daftar `unit_tujuan` merupakan data operasional internal DPM sehingga hanya tersedia melalui rute terautentikasi `/api/v1/dashboard/meta/target-units` (baca operasional via `require_any_permission(...)`) dan `/api/v1/admin/meta/target-units*` (CRUD eksklusif `master.unit_tujuan.manage` oleh Ketua Komisi I / `koordinator`). Penegakan akses memakai evaluasi permission live database; `anggota` default tanpa izin baca tersebut, `mahasiswa`, serta `super_admin` ditolak `403 FORBIDDEN_PERMISSION`.

*(Master `kampus` dihapus dari kontrak target karena telah diwakilkan oleh `lokasi_kejadian`.)*

### 5.2 Pengajuan, Pelacakan 2 Faktor, Riwayat Akun & Publikasi Aspirasi `[Implemented]`

#### A. Ringkasan Endpoint Publik & Akun Mahasiswa

| Method | Path | Tujuan | Aktor / Auth & Rate Limit | Status |
| :--- | :--- | :--- | :--- | :---: |
| `POST` | `/api/v1/public/aspirations` | Pengajuan aspirasi (3 model pengiriman) + verifikasi CAPTCHA Cloudflare Turnstile + upload biner opsional ≤ 5 MB + simpan `ip_pengirim_hash` (retensi 30h) + pemicu inferensi ML (*graceful degradation*) + terbitkan nomor tiket (& `kode_akses` 1x bila tanpa login). | Publik / Opsional sesi login + CSRF bila login; RL `5/15minute` | **`[Implemented]`** (`DECIDED`) |
| `POST` | `/api/v1/public/aspirations/track` | Pelacakan 2 faktor tanpa login dengan body JSON `{ kode_pelacakan, kode_akses }` (verifikasi hash *constant-time*, aktif hingga `Selesai + 30 hari`). | Publik; RL `30/minute` + batas gagal per tiket | **`[Implemented]`** (`DECIDED` 2 faktor · `PROPOSED` metode `POST`) |
| `GET` | `/api/v1/my/aspirations` & `/{id}` | Daftar (`{ data, meta }`) & detail riwayat aspirasi permanen milik mahasiswa yang login (`pelapor_id == current_user.id`, termasuk kiriman anonim milik sendiri), nol `unit_tujuan` internal maupun kode akses. | `CurrentUser` (`mahasiswa`/`anggota`/`koordinator`) | **`[Implemented]`** (`DECIDED` riwayat permanen) |
| `GET` | `/api/v1/public/aspirations` | Publikasi aduan (`/aspirasi/progres`): hanya baris **`is_publik = true`** terpaginasi (`{ data, meta }`), mendukung filter opsional (`search` pada kode tiket/judul, `status`, `category_id`, `year`), fokus pada *workflow tracking* tindakan Komisi I (`tampil_publik = true`), nol PII/email/WA/kode akses/Unit Tujuan internal/info rahasia. | Publik; RL global | **`[Implemented]`** (`DECIDED`) |
| `GET` | `/api/v1/public/aspirations/statistics` | Statistik agregat publik (`/aspirasi/statistik`), mendukung query opsional `?period=` (`all` [default], `YYYY`, `YYYY-MM`, perhitungan UTC, ketat `400 INVALID_PERIOD`), zero PII & zero teks mentah `lokasi_lainnya`. | Publik; RL global | **`[Implemented]`** (`DECIDED`) |
| `POST` | `/api/v1/public/aspirations/{ticketCode}/survey` | Survei kepuasan (bintang `1..5` + ulasan opsional) maks. 1x pasca-`Selesai`. Diverifikasi via sesi akun (`pelapor_id == user.id` + CSRF) atau `kode_akses` dalam 30 hari pasca-`Selesai`. | Pemilik terverifikasi (Akun atau Tiket + Kode Akses) | **`[Implemented]`** (`DECIDED` resolusi `OPEN-04`) |

#### B. Spesifikasi Kontrak `POST /api/v1/public/aspirations` (`[Implemented]`)
- **Content-Type:** `multipart/form-data` (wajib saat mengirim file `attachment`) atau `application/json` (tanpa file).
- **Field Request Target:**
  - `judul` (`string`, wajib, `8..255`), `isi` (`string`, wajib, `25..10000`), `captcha_token` (`string`, wajib — diverifikasi ke Cloudflare Turnstile sebelum simpan).
  - **Tanpa input kategori:** `kategori_id` **tidak** diterima pada endpoint ini (`DECIDED`).
  - **Lokasi Kejadian (Opsional — 3 Pilihan Eksklusif):** `lokasi_id?` (`int`, FK aktif ke `lokasi_kejadian.id`) **atau** `lokasi_lainnya?` (`string`, `3..200`), **atau** keduanya `null` (tidak ada lokasi terkait). Mengirim keduanya bersamaan → `422 INVALID_LOCATION_COMBINATION`.
  - `tanggal_kejadian?` (`date`, opsional, `<= hari ini`; bila kosong mengacu `created_at`).
  - `is_anonymous` (`boolean`, default `false`).
  - **Model 1 — Anonim (`is_anonymous = true`):** `email_pelapor?` (opsional, bila diisi wajib format `nim@student.ums.ac.id`), `whatsapp_pelapor?` (opsional); `nama_pelapor`, `nim_pelapor`, `fakultas_id`, `program_studi_id` boleh `null`. Bila pengguna login + anonim, `pelapor_id` tetap terisi namun identitas pribadi disensor dari petugas/API/ekspor/dashboard.
  - **Model 2 — Non-Anonim Tanpa Login (`is_anonymous = false`, tanpa sesi):** Seluruh field identitas & kontak bersifat **opsional** (`nama_pelapor`, `nim_pelapor`, `email_pelapor`, `whatsapp_pelapor`, `fakultas_id`, `program_studi_id`); apabila diisi tetap divalidasi formatnya (`email_pelapor` format `nim@student.ums.ac.id`, konsisten dengan `nim_pelapor` bila keduanya diisi, serta konsistensi aktif `fakultas_id`/`program_studi_id`).
  - **Model 3 — Non-Anonim Dengan Login (`is_anonymous = false`, cookie sesi + CSRF valid):** Identitas & kontak di-autofill otomatis dari profil akun pendaftaran (`pelapor_id = user.id`).
  - `attachment?` (file biner opsional, ≤ `5 MB`, ekstensi `jpg/jpeg/png/webp/pdf` + verifikasi *magic bytes*, disimpan UUID privat di luar webroot).
- **Contoh Response Target `201 Created` (Pengiriman Tanpa Login) `[Contoh Data Fiktif]`:**
```json
{
  "id": 101,
  "kode_pelacakan": "ASP-UMS-2026-0001",
  "kode_akses": "KODE-ACAK-SATU-KALI-CONTOH",
  "kode_akses_notice": "Simpan nomor tiket dan kode akses rahasia ini. Kode akses hanya ditampilkan satu kali dan berlaku hingga 30 hari setelah aspirasi selesai.",
  "status": "Diterima",
  "status_verifikasi": "menunggu_verifikasi",
  "is_anonymous": true,
  "is_publik": false,
  "ml_status": "gagal",
  "lampiran_count": 1,
  "created_at": "2026-12-01T10:00:00Z",
  "message": "Aspirasi berhasil dikirim."
}
```
*(Catatan: Field `kode_akses` hanya dikembalikan pada Model 1 tanpa login & Model 2, dan **bernilai `null` / tidak diterbitkan** pada pengiriman dengan login karena pelapor melacak melalui riwayat akunnya. Format `ASP-UMS-2026-0001` berstatus `PROPOSED`.)*
- **Error Status Codes Target:** `400` (`BAD_REQUEST`, `FILE_UPLOAD_ERROR`, `CAPTCHA_REQUIRED`), `404` (`LOCATION_NOT_FOUND`, `FACULTY_NOT_FOUND`, `STUDY_PROGRAM_NOT_FOUND`), `413` (`PAYLOAD_TOO_LARGE`), `415` (`UNSUPPORTED_MEDIA_TYPE`), `422` (`VALIDATION_ERROR`, `CAPTCHA_INVALID`, `INVALID_STUDENT_EMAIL`, `EMAIL_NIM_MISMATCH`, `INVALID_LOCATION_COMBINATION`, `FACULTY_STUDY_PROGRAM_MISMATCH`), `429` (`RATE_LIMIT_EXCEEDED`), `500` (`DATABASE_ERROR`), `503` (`SERVICE_UNAVAILABLE`, `CAPTCHA_UNAVAILABLE`).

#### C. Spesifikasi Kontrak `POST /api/v1/public/aspirations/track` (`[Implemented — PROPOSED Metode POST]`)
- **Request Body:** `{ "kode_pelacakan": "ASP-UMS-2026-0001", "kode_akses": "KODE-ACAK-SATU-KALI-CONTOH" }`.
- **Perilaku Keamanan:** Verifikasi *constant-time* terhadap `kode_akses_hash`, menolak bila kedaluwarsa (`NOW_UTC > selesai_pada + 30 hari` → `410 ACCESS_CODE_EXPIRED`), menolak pasangan salah (`401 ACCESS_CODE_INVALID` / `404 TICKET_NOT_FOUND` seragam atau terkontrol tanpa log `kode_akses`), dan tidak pernah mengembalikan identitas pelapor, email, WhatsApp, **`unit_tujuan` internal**, `kode_akses_hash`, `ip_pengirim_hash`, catatan internal (`tampil_publik = false`), maupun prediksi ML mentah.
- **Contoh Response Target `200 OK` `[Contoh Data Fiktif]`:**
```json
{
  "item": {
    "kode_pelacakan": "ASP-UMS-2026-0001",
    "judul": "Contoh Ringkasan Aspirasi",
    "kategori": null,
    "status": "Diterima",
    "status_verifikasi": "menunggu_verifikasi",
    "status_publik": "Menunggu Verifikasi",
    "progress_percent": 25,
    "is_publik": false,
    "ringkasan_terakhir": "Aspirasi berhasil diterima dan masuk ke antrean verifikasi Komisi I DPM UMS.",
    "created_at": "2026-12-01T10:00:00Z",
    "updated_at": "2026-12-01T10:00:00Z"
  },
  "public_timeline": [
    {
      "id": 1,
      "status": "Diterima",
      "status_verifikasi": "menunggu_verifikasi",
      "aksi_label": "Aspirasi Diterima",
      "catatan_publik": "Aspirasi berhasil diterima dan masuk ke antrean verifikasi Komisi I DPM UMS.",
      "created_at": "2026-12-01T10:00:00Z"
    }
  ],
  "survey_submitted": false,
  "can_submit_survey": false
}
```

### 5.3 Aspirations Intake, Visibility, Attachment & ML Classification HITL `[Sebagian Implemented — Gelombang 4.4 & 4.5.2]`

| Method | Path | Tujuan | Aktor / Permission | Status |
| :--- | :--- | :--- | :--- | :---: |
| `GET` | `/api/v1/dashboard/aspirations` | Daftar & filter aspirasi masuk Komisi I terpaginasi (`/dashboard/aspirasi`); mendukung `search`, `status_verifikasi`, `status`, `urgensi`, `kategori_id`, `unit_tujuan`, `date_from`/`date_to`, `is_publik`, `sort_by`/`sort_order`; menyembunyikan identitas & kontak pada baris anonim di daftar dan mencegah *search oracle* pada kontak anonim. | `CurrentUser` + `aspiration.view` (`koordinator`) | **`[Implemented]`** |
| `POST` | `/api/v1/dashboard/aspirations` | Pencatatan aspirasi manual langsung oleh koordinator dari dashboard (mendukung mode non-anonim/anonim, 3 pilihan lokasi, opsional `kategori_id`/`unit_tujuan`/`status_verifikasi`), mencatat `riwayat_status` & memicu inferensi ML pasca-commit (*graceful degradation*). | `CurrentUser` + `aspiration.create` & `aspiration.verify` + CSRF | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/aspirations/{aspiration_id}` | Detail aspirasi lengkap (termasuk `unit_tujuan_id` & `unit_tujuan`), linimasa `riwayat_status`, `riwayat_penugasan`, serta `prediksi_ml_terbaru`, `riwayat_prediksi_ml`, dan `riwayat_validasi_klasifikasi`. Pada mode anonim, identitas pribadi disembunyikan; kontak sukarela (`email`/`whatsapp`) hanya dapat diakses sesuai kewenangan pada blok `kontak_tindak_lanjut`. | `CurrentUser` + `aspiration.view` | **`[Implemented — Phase 8.6.4]`** |
| `PATCH` | `/api/v1/dashboard/aspirations/{aspiration_id}` | Verifikasi intake (`accept`, `request_info`, `reopen_verification`, `reject`), pengaturan publikasi (`is_publik`, opsional `alasan_pembatasan_publik`), serta penetapan manual opsional `kategori_id`/`urgensi`. | `CurrentUser` + `aspiration.verify` + CSRF | **`[Implemented — Gelombang 4.4]`** |
| `GET` | `/api/v1/dashboard/aspirations/{aspiration_id}/classification` | Ringkasan klasifikasi operasional saat ini, `prediksi_ml_terbaru` (termasuk `prob_kategori`, `prob_urgensi`, `prob_unit_tujuan` terkalibrasi dari `CalibratedClassifierCV`), riwayat prediksi *append-only* (`riwayat_prediksi_ml`), riwayat validasi HITL (`riwayat_validasi_klasifikasi`), serta `model_readiness` aktual (`state`, `model_version`, `manifest_present`, `vectorizer_loaded`, `bundle_format`, `preprocessing_mode`, `checksum_verified`, `sklearn_compatible`, `sklearn_version`, `checked_at`, `warnings`, `targets`) tanpa PII pelapor, path internal, atau digest SHA-256 penuh. | `CurrentUser` + `classification.validate` (`koordinator`) | **`[Implemented — Phase 8.6.4]`** |
| `POST` | `/api/v1/dashboard/aspirations/{aspiration_id}/classification/validate` | Validasi HITL oleh Koordinator Komisi I (`approved` menyetujui 3 rekomendasi ML lengkap; `corrected` mengoreksi kategori, urgensi, dan/atau 13 unit tujuan resmi, atau menetapkan klasifikasi manual saat ML gagal). Mencatat `riwayat_validasi_klasifikasi` secara *append-only* tanpa mengubah hasil prediksi ML sebelumnya. | `CurrentUser` + `classification.validate` + CSRF | **`[Implemented]`** |
| `POST` | `/api/v1/dashboard/aspirations/{aspiration_id}/reclassify` | Menjalankan ulang pipeline Linear SVM + TF-IDF dengan artifact aktif, mencatat baris prediksi baru pada `prediksi_ml` tanpa menimpa prediksi sebelumnya, mengembalikan `503 ML_MODEL_UNAVAILABLE` bila model belum tersedia, dan **tidak** mengubah keputusan klasifikasi manusia sebelumnya secara diam-diam. | `CurrentUser` + `classification.validate` + CSRF | **`[Implemented — Gelombang 4.5.2]`** |
| `POST` | `/api/v1/dashboard/aspirations/{aspiration_id}/promote` | Promosi aspirasi terverifikasi menjadi Kasus Operasional (`nomor_kasus`, `tenggat_sla`, opsional PIC awal + `riwayat_penugasan`). | `CurrentUser` + `aspiration.assign` + CSRF | **`[Implemented — Gelombang 4.4]`** |
| `GET` | `/api/v1/dashboard/attachments/{attachment_id}/download` | Unduhan biner lampiran privat di luar webroot (`Content-Disposition: attachment`, validasi path relatif terhadap `UPLOAD_DIR`, nol ekspos `storage_key` / path server) dengan pemeriksaan BOLA (`koordinator` seluruh lampiran; `anggota` hanya lampiran kasus operasional yang ditugaskan kepadanya). | `CurrentUser` + `aspiration.view` atau `case.view_own` (BOLA PIC) | **`[Implemented]`** |

### 5.4 Cases, Workflow & Team Management `[Implemented]`

| Method | Path | Tujuan | Aktor / Permission | Status |
| :--- | :--- | :--- | :--- | :---: |
| `GET` | `/api/v1/dashboard/cases` | Daftar kasus operasional terpaginasi dengan filter `search`, `status`, `urgensi`, `kategori_id`, `unit_tujuan`, `dieskalasi`, `penanggung_jawab_id`, `unassigned`, `sla_from`/`sla_to`, `overdue` (rumus SLA Breach), & `sort_by`/`sort_order` (`anggota` otomatis terkunci ke kasus PIC sendiri di sisi server). | `CurrentUser` + `aspiration.view` atau `case.view_own` | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/cases/{case_id}` | Detail kasus operasional + linimasa `riwayat_status` + `riwayat_penugasan` + kontak tindak lanjut terbatas (BOLA PIC). | `CurrentUser` + `ensure_case_access` (BOLA) | **`[Implemented — Gelombang 4.4]`** |
| `GET` | `/api/v1/dashboard/cases/{case_id}/history` | Riwayat perubahan status, catatan tindak lanjut (publik & internal), dan audit penugasan PIC kasus secara append-only (`riwayat_status`, `riwayat_penugasan`, dan array tergabung `timeline[]` kronologis dengan `jenis_aktivitas`, `aktor`, `waktu`, `status_sebelum`, `status_sesudah`, `catatan`, `tampil_publik`). | `CurrentUser` + `ensure_case_access` (BOLA) | **`[Implemented]`** |
| `PATCH` | `/api/v1/dashboard/cases/{case_id}` | Update progres/catatan tindak lanjut kasus; ubah prioritas, eskalasi, penutupan (`Selesai` + set `kode_akses_expires_at = selesai_pada + 30 hari`), dan pembukaan kembali (`Selesai -> Ditindaklanjuti` + reset expiry) dibatasi hanya `aspiration.resolve` (`koordinator`). | `CurrentUser` + `aspiration.update` / `aspiration.resolve` + CSRF + BOLA | **`[Implemented — Gelombang 4.4]`** |
| `POST` | `/api/v1/dashboard/cases/{case_id}/assign` | Penetapan atau pengalihan PIC pengurus Komisi I aktif (`riwayat_penugasan` + `riwayat_status` + `workload_advisory` non-blocking). | `CurrentUser` + `aspiration.assign` + CSRF | **`[Implemented — Gelombang 4.4]`** |
| `GET` | `/api/v1/dashboard/team` | Direktori tim, utilisasi kapasitas aktif, dan statistik kinerja per anggota per periode UTC (`period`, `date_from`/`date_to`, `kategori_id`, `urgensi`, `unit_tujuan`, `status`; `period != all` + `date_from`/`date_to` ditolak `400 INVALID_FILTER_COMBINATION`), tanpa pemeringkatan subjektif dan tanpa PII pelapor. | `CurrentUser` + `dashboard.view` (`koordinator`) | **`[Implemented]`** |

### 5.5 Advocacy, Dashboard Summary, Reports & Lanjutan `[Sebagian Implemented — Advocacy, Dashboard & Reporting Aktif]`

| Method | Path | Tujuan | Aktor / Permission Target | Status |
| :--- | :--- | :--- | :--- | :---: |
| `GET` | `/api/v1/dashboard/audiences` | Daftar & pencarian log audiensi kampus (`search`, `status`, `unit_tujuan`, `date_from`/`date_to`, pagination). | `CurrentUser` + `advocacy.manage` | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/audiences/{audience_id}` | Detail log audiensi beserta ringkasan aspirasi tertaut bebas PII & penyensoran judul kasus rahasia. | `CurrentUser` + `advocacy.manage` | **`[Implemented]`** |
| `POST` | `/api/v1/dashboard/audiences` | Mencatat log audiensi kampus baru dengan validasi unit kanonik UMS, pimpinan aktif, waktu terformat WIB, dan relasi M:N `audiensi_aspirasi`. | `CurrentUser` + `advocacy.manage` + CSRF | **`[Implemented]`** |
| `PATCH` | `/api/v1/dashboard/audiences/{audience_id}` | Memperbarui metadata, hasil audiensi, atau sinkronisasi idempoten relasi `audiensi_aspirasi`. | `CurrentUser` + `advocacy.manage` + CSRF | **`[Implemented]`** |
| `DELETE` | `/api/v1/dashboard/audiences/{audience_id}` | Soft delete (`deleted_at`) log audiensi kampus. | `CurrentUser` + `advocacy.manage` + CSRF | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/issues` | Daftar terpaginasi Bank Isu (`rekomendasi_isu`) dengan filter & pencarian plus opsional `mapping_summary`. | `CurrentUser` + `advocacy.manage` | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/issues/mapping` | Analisis Pemetaan Isu agregat bebas PII (klaster kategori/unit/urgensi, distribusi, & status rekomendasi) memakai ulang SQL `ReportsRepository`/`ReportsService`. | `CurrentUser` + `advocacy.manage` | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/issues/{issue_id}` | Detail rekomendasi kebijakan Bank Isu (`rekomendasi_isu`). | `CurrentUser` + `advocacy.manage` | **`[Implemented]`** |
| `POST` | `/api/v1/dashboard/issues` | Menambahkan rekomendasi kebijakan baru ke Bank Isu (kode otomatis `ISU-*` atau eksplisit unik `409 DUPLICATE_ISSUE_CODE`, kategori aktif, 13 unit resmi). | `CurrentUser` + `advocacy.manage` + CSRF | **`[Implemented]`** |
| `PATCH` | `/api/v1/dashboard/issues/{issue_id}` | Memperbarui konten, urgensi, atau progres status rekomendasi Bank Isu. | `CurrentUser` + `advocacy.manage` + CSRF | **`[Implemented]`** |
| `DELETE` | `/api/v1/dashboard/issues/{issue_id}` | Soft delete (`deleted_at`) rekomendasi kebijakan Bank Isu sambil mempertahankan keunikan kode arsip. | `CurrentUser` + `advocacy.manage` + CSRF | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/agendas` | Daftar jadwal agenda parlemen terpaginasi dengan pencarian & filter `jenis`, `status`, `period` UTC/`date_from`/`date_to`. | `CurrentUser` + `advocacy.manage` | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/agendas/{agenda_id}` | Detail jadwal agenda parlemen (`agenda_parlemen`). | `CurrentUser` + `advocacy.manage` | **`[Implemented]`** |
| `POST` | `/api/v1/dashboard/agendas` | Menjadwalkan agenda parlemen baru (`waktu_label` atau `waktu_mulai < waktu_selesai`), otomatis tercermin di `/dashboard/summary` & laporan advokasi. | `CurrentUser` + `advocacy.manage` + CSRF | **`[Implemented]`** |
| `PATCH` | `/api/v1/dashboard/agendas/{agenda_id}` | Memperbarui jadwal, rentang waktu, atau status agenda parlemen. | `CurrentUser` + `advocacy.manage` + CSRF | **`[Implemented]`** |
| `DELETE` | `/api/v1/dashboard/agendas/{agenda_id}` | Soft delete (`deleted_at`) jadwal agenda parlemen. | `CurrentUser` + `advocacy.manage` + CSRF | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/summary` | Agregasi terpadu seluruh KPI, alur 5 tahap, tren 6/12/18 bulan, distribusi isu operasional, top-5 kasus perhatian, rekap validasi ML (`rekap_ml`), kesiapan model runtime (`ml_readiness`), distribusi prediksi ML (`distribusi_prediksi_ml`), pratinjau prediksi ML terbaru (`prediksi_ml_terbaru`), riwayat validasi HITL terbaru (`validasi_ml_terbaru`), utilisasi tim, aktivitas terbaru, dan agenda mendatang dalam rentang UTC (`period`: `all`/`YYYY`/`YYYY-MM`, `date_from`/`date_to`, `range`, `kategori_id`, `urgensi`, `unit_tujuan`, `status`; tetap aman `200 OK` saat model `unavailable`). | `CurrentUser` + `dashboard.view` (`koordinator`) | **`[Implemented — Phase 8.6.4]`** |
| `GET` | `/api/v1/dashboard/reports/{report_type}/preview` | Pratinjau analytics terpadu (KPI + pembanding periode, grafik agregat, dan tabel terpaginasi `limit <= 100`) untuk 5 laporan (`rekap-aspirasi`, `rekap-kasus`, `kinerja-sla`, `pemetaan-isu`, `aktivitas-advokasi`) berbasis `ResolvedReportContext` & UTC; menolak filter tidak relevan per tipe laporan (`400 INVALID_FILTER_FOR_REPORT_TYPE`) dan memaksa `pemetaan-isu` ke `standar-kelembagaan`. | `CurrentUser` + `report.export` (`koordinator`) | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/reports/export` | Alias pratinjau JSON *read-only* kompatibel kontrak awal (mendelegasikan langsung ke `AnalyticsCore` identik dengan `/{report_type}/preview`). | `CurrentUser` + `report.export` (`koordinator`) | **`[Implemented]`** |
| `POST` | `/api/v1/dashboard/reports/{report_type}/export` | Mengeksekusi generasi file **PDF (`fpdf2`)**, **XLSX (`openpyxl write_only=True`)**, atau **CSV** (anti formula injection `=,+,-,@`) di luar event loop (`asyncio.to_thread`), menyimpan berkas privat UUID ke `UPLOAD_DIR/reports/` (TTL 24 jam), menegakkan batas `MAX_ROWS` (`400 EXPORT_ROW_LIMIT_EXCEEDED`), dan mencatat baris audit `riwayat_ekspor` (`Berhasil`/`Gagal`). | `CurrentUser` + `report.export` + CSRF | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/reports/history` | Riwayat audit ekspor laporan (`riwayat_ekspor`) terpaginasi dengan pencarian & filter `type`, `period`, `format`, `status` (tanpa mengekspos `storage_key`). | `CurrentUser` + `report.export` (`koordinator`) | **`[Implemented]`** |
| `GET` | `/api/v1/dashboard/reports/{export_id}/download` | Mengunduh berkas laporan privat dari `UPLOAD_DIR/reports/` dengan cek kedaluwarsa (`410 REPORT_EXPORT_EXPIRED`), anti-*path traversal*, dan penguncian pembuat khusus `audit-internal` (`403 FORBIDDEN_REPORT_OWNER`). | `CurrentUser` + `report.export` | **`[Implemented]`** |
| `GET`/`POST`/`PATCH` | `/api/v1/agendas*` *(opsional)* | Pengelolaan & publikasi `agenda_parlemen` dinamis (menunggu keputusan OPEN-05). | Publik (read) / `koordinator` (write) | `[Planned]` |
| `POST` | `/api/v1/auth/change-password`, `/register` | Ubah kata sandi akun sendiri & registrasi mandiri mahasiswa (pengembangan lanjutan). | `CurrentUser` / Publik | `[Planned]` |
