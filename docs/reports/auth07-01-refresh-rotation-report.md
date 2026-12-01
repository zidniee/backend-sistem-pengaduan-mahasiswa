# CHECKPOINT REPORT: AUTH07-01 — Refresh Token Rotation & Silent Refresh Integration

> [!IMPORTANT]
> Laporan ini disusun khusus untuk checkpoint **Phase 1 (`AUTH07-01`)** dari **TASK AUTH-07 — Authentication Hardening**. Implementasi **Phase 2 (`AUTH07-02` sampai `AUTH07-05`) belum dijalankan** menunggu evaluasi dan persetujuan atas laporan checkpoint ini.

---

## A. Ringkasan Eksekusi & Kepatuhan Ruang Lingkup `AUTH07-01`

1. Seluruh mekanisme **Refresh Token Rotation**, **Multi-Generation Reuse Detection**, **MySQL InnoDB Concurrent Row Locking**, **CSRF Protection pada `/api/v1/auth/refresh`**, serta **Next.js BFF + Single-Flight Silent Refresh** berhasil diimplementasikan dan diverifikasi tanpa mengubah desain UI, struktur modular monolith, ataupun perilaku endpoint yang sudah ada di `AUTH-01` sampai `AUTH-06`.
2. Prinsip keamanan yang tetap terjaga:
   - Refresh token hanya dikirim dan diterima via cookie `HttpOnly` (`dpm_ums_refresh`, `Path=/api/v1/auth`) dan disimpan di database dalam bentuk digest SHA-256 (`hash_refresh_token()`).
   - Zero token storage di `localStorage` maupun `sessionStorage` frontend.
   - Zero token/hash/password/secret pada payload HTTP response maupun JSON logs.
   - Hak akses `user.manage` tetap memiliki **0 default grants** pada seluruh role.

---

## B. Perubahan Skema Database & Migrasi Alembic

| Komponen | Lokasi File | Detail Perubahan |
| :--- | :--- | :--- |
| ORM Models & Exports | [models.py](../../app/modules/auth/models.py)<br>[__init__.py](../../app/models/__init__.py)<br>[auth/__init__.py](../../app/modules/auth/__init__.py) | Menambahkan kolom `token_generation` (server default `1`), `last_rotated_at` (`DateTime(timezone=True)`), dan `revoked_reason` (`String(64)`) serta relasi `refresh_tokens` ke `SesiPengguna`; menambahkan model `RiwayatRefreshToken` (`riwayat_refresh_token`) dengan `UniqueConstraint("token_hash", name="uq_rrt_token_hash")` dan index `idx_rrt_sesi_gen (sesi_id, generation)`. |
| Alembic Migration | [47c83f604605_add_refresh_token_rotation_history.py](../../alembic/versions/47c83f604605_add_refresh_token_rotation_history.py) | Revisi dari `6532c4c898fc`. `upgrade()` membuat `riwayat_refresh_token`, menambah kolom rotation pada `sesi_pengguna`, dan mengisi backfill riwayat generasi awal dari baris `sesi_pengguna` yang sudah ada. `downgrade()` menghapus kolom tambahan lalu `op.drop_table('riwayat_refresh_token')` secara bersih di MySQL InnoDB. |

**Hasil Uji Migrasi Round-Trip:**
- `alembic upgrade head` -> `alembic downgrade -1` -> `alembic upgrade head` -> `alembic check` (**Lulus**: `No new upgrade operations detected.`).

---

## C. Arsitektur Backend Rotation, Concurrency Control & Reuse Detection

1. **Repository & Canonical Locking ([repository.py](../../app/modules/auth/repository.py)):**
   - `SessionRepository.create_session()` sekarang melakukan `flush()` dan mencatat token awal ke `riwayat_refresh_token` (`generation=1`).
   - `SessionRepository.get_history_and_lock_session_by_token_hash()` mencari `sesi_id` lalu selalu mengunci tabel induk **`SesiPengguna` lebih dahulu** dengan `SELECT ... FOR UPDATE` (`populate_existing=True`), baru diikuti locking row `RiwayatRefreshToken`. Pola ini mencegah stale snapshot di isolasi `REPEATABLE READ` MySQL InnoDB serta mencegah deadlock ketika dua permintaan `/refresh` datang bersamaan.
   - `SessionRepository.rotate_refresh_token()` menandai `current_history.rotated_at`, menaikkan `sesi.token_generation`, memperbarui `sesi.refresh_token_hash` dan `sesi.last_rotated_at`, lalu menambah generasi baru di `riwayat_refresh_token` **tanpa mengubah `sesi.expires_at`** (mencegah perpanjangan batas waktu `remember_me` tanpa batas).
   - `SessionRepository.revoke_session_family()`, `revoke_session()`, dan `revoke_all_for_user()` menandai `revoked_at` + `revoked_reason` pada `SesiPengguna` sekaligus menutup seluruh baris `RiwayatRefreshToken` milik sesi tersebut.

2. **Service & Router ([schemas.py](../../app/modules/auth/schemas.py), [service.py](../../app/modules/auth/service.py), [router.py](../../app/modules/auth/router.py)):**
   - Endpoint `POST /api/v1/auth/refresh` (`RefreshResponse`) memvalidasi rate limit (`settings.RATE_LIMIT`, scope `"auth_refresh"`) dan CSRF `validate_csrf_for_state_change(request)` sebelum membaca token. Kegagalan CSRF (`403 CSRF_VALIDATION_FAILED`) tidak menghapus cookie sah pengguna.
   - Menolak token kosong/tak dikenal (`401 REFRESH_TOKEN_INVALID`), sesi telah dicabut (`401 REFRESH_TOKEN_REVOKED`), sesi kedaluwarsa (`401 REFRESH_TOKEN_EXPIRED`), maupun akun non-aktif (`403 ACCOUNT_INACTIVE`, disertai pencabutan family). Pada seluruh kegagalan `UnauthorizedException` dan `ForbiddenException` di dalam alur `/refresh`, response menyertakan header pembersih cookie via `clear_auth_cookies()`.
   - **Reuse Detection Multi-Generasi:** Pemutaran ulang token lama (`rotated_at is not None`, `revoked_at is not None`, `generation != sesi.token_generation`, atau `sesi.refresh_token_hash != token_hash`) memicu `revoke_session_family(..., reason="REFRESH_TOKEN_REUSE")`, mencatat log security `REFRESH_TOKEN_REUSE_DETECTED` (hanya `session_id`, `user_id`, dan angka generasi — tanpa raw token/hash), dan membiarkan sesi aktif lain milik pengguna yang sama di perangkat berbeda tetap berjalan normal.
   - **Batas TTL Cookie & JWT:** `access_max_age` dan `refresh_max_age` dihitung dari sisa durasi menuju `sesi.expires_at` (`remember_me=True` tetap dibatasi ceiling 14 hari, standar 1 hari; JWT `exp` selalu `<= remaining_seconds`).

---

## D. Integrasi Frontend & Next.js BFF Proxy

| Komponen | Lokasi File | Peran dalam `AUTH07-01` |
| :--- | :--- | :--- |
| Endpoint Config & BFF Route | [env.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/config/env.ts)<br>[route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/v1/auth/refresh/route.ts) | Menambah `API_ENDPOINTS.auth.refresh = "/api/v1/auth/refresh"` dan BFF route `POST /api/v1/auth/refresh` melalui `proxyToBackendAuth()` (meneruskan cookie `HttpOnly`, header `X-CSRF-Token`, `Origin`, `Referer`, dan seluruh `Set-Cookie`). |
| HTTP Client Single-Flight Retry | [httpClient.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/services/httpClient.ts) | Menambahkan `refreshAuthSession()` dengan deduplikasi *single-flight* (`inFlightRefreshPromise`) dan satu kali silent retry otomatis pada status `401` apabila konteks CSRF cookie (`dpm_ums_csrf`) ada serta path bukan `/auth/{login,refresh,logout}`. Permintaan ulang membangun ulang header agar membawa token CSRF hasil rotasi terbaru; kegagalan refresh langsung diteruskan fail-closed ke `AuthContext` menuju `/login`. |
| Auth Service Guardrail | [authService.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/services/authService.ts) | Menyetel `skipAuthRefresh: true` pada konfirmasi `/api/v1/auth/me` tepat setelah `login()` agar kegagalan penulisan cookie saat login tetap melapor `SESSION_COOKIE_MISSING` tanpa menukar refresh token baru. |

---

## E. Cakupan & Pembaruan Pengujian Otomatis

1. **[test_auth07_refresh_rotation.py](../../test/test_auth07_refresh_rotation.py) (4 tests):**
   - `test_refresh_valid_token_rotates_cookies_preserves_remember_me_and_retires_old_token`: verifikasi rotasi gen1->gen2->gen3, pelestarian deadline `remember_me`, zero token di JSON body, `rotated_at`, dan akses `/me` dengan cookie baru.
   - `test_refresh_rejects_missing_invalid_expired_revoked_and_csrf_failures`: verifikasi penolakan missing cookie, unknown token (+ CSRF fail-fast `403` vs valid CSRF `401` + clear cookie), sesi revoked setelah logout, serta DB expiry.
   - `test_refresh_reuse_detection_revokes_compromised_family_only_and_logs_safely`: simulasi `gen1 -> gen2 -> gen3` lalu attacker replay `gen1`, membuktikan `acc_a3` & `rt_a3` langsung tercabut (`SESSION_REVOKED`/`REFRESH_TOKEN_REVOKED`, `revoked_reason="REFRESH_TOKEN_REUSE"`), **Session B milik user yang sama di browser lain tetap hidup**, dan log JSON bebas rahasia.
   - `test_refresh_concurrent_requests_serialized_prevent_double_issue`: dua permintaan `/api/v1/auth/refresh` serentak lewat `asyncio.gather` dan `httpx.ASGITransport` dengan token yang sama (`[200, 401]`, kegagalan terkunci sebagai `REFRESH_TOKEN_REVOKED`, tidak ada double-issue).
2. **[test_database_schema.py](../../test/test_database_schema.py) & [test_auth06_integration.py](../../test/test_auth06_integration.py):**
   - Menambah `riwayat_refresh_token` pada `EXPECTED_TABLES` dan uji redaksi `__repr__` `RiwayatRefreshToken.token_hash`.
   - Memperbarui ekspektasi `AUTH-06` agar mencerminkan hadirnya `/api/v1/auth/refresh` yang fail-closed `401 REFRESH_TOKEN_INVALID` tanpa cookie serta memiliki `rate_limit`.
3. **[auth-integration.test.mjs](../../../sistem-pengaduan-aspirasi-mahasiswa/test/auth-integration.test.mjs) (+3 tests -> total 14 tests):**
   - Silent refresh `401 -> POST /api/v1/auth/refresh -> retry /me`, skip refresh saat kunjungan anonim tanpa cookie CSRF, deduplikasi 3 panggilan `401` konkuren (termasuk mutasi `POST` dengan CSRF terbaru hasil rotasi) menjadi hanya `1` `POST /api/v1/auth/refresh`, serta propagasi fail-closed `REFRESH_TOKEN_REVOKED`.

---

## F. Ringkasan Hasil Pengujian Terakhir (Terverifikasi Setelah Perubahan Final)

| Layer Verifikasi | Perintah Eksekusi | Hasil Observasi |
| :--- | :--- | :--- |
| Migrasi & Skema MySQL | `.\.venv\Scripts\python.exe -m alembic upgrade head; downgrade -1; upgrade head; alembic check` | **Lulus** (`No new upgrade operations detected.` pada revisi `47c83f604605`) |
| Backend Automated Tests | `.\.venv\Scripts\python.exe -m pytest -v` | **51 passed, 0 failed, 0 skipped** (`27.90s`) |
| Frontend Unit & Contract Tests | `node --test test/auth-integration.test.mjs` | **14/14 passed, 5 suites, 0 failed, 0 skipped** |
| TypeScript & ESLint | `npx tsc --noEmit` & `npm run lint` | **0 errors, 0 warnings** |
| Production Build Next.js | `npm run build` | **Lulus** (`next build` Turbopack selesai, route `ƒ /api/v1/auth/refresh` terdaftar) |
| Live Full-Stack HTTP + Browser E2E | `verify_e2e_auth07_refresh.py` (`db_pengaduan_aspirasi_auth07_e2e` + `uvicorn` `:8000` + `next start` `:3100` + Edge CDP) | **PASSED (`exit code 0`)** — Part A BFF proxy & Part B real browser silent refresh recovery saat cookie `dpm_ums_session` kedaluwarsa serta redirect ke `/login` setelah replay family revocation |
| Kebersihan Database | `SHOW DATABASES` | **Bersih** (DB uji terisolasi dihapus saat teardown; database `skripsi` tidak tersentuh) |

---

## G. Sisa Pekerjaan `TASK AUTH-07` (Menunggu Persetujuan)

Pekerjaan lanjutan pada ruang lingkup **AUTH-07** yang belum dijalankan pada tahap ini:
1. **AUTH07-02** — Hardened Login Rate Limiting (`ip`, `id_hash`, `(ip, id_hash)` proporsional + persistent storage).
2. **AUTH07-03** — Proteksi CSRF double-submit + Origin/Referer pada seluruh endpoint mutasi prototipe `/api/dashboard/*` dan caller halaman dashboard.
3. **AUTH07-04** — Pensiun konsisten endpoint legacy `/api/auth/me` (`503 AUTH_PROVIDER_UNCONFIGURED`).
4. **AUTH07-05** — Fail-fast validation konfigurasi keamanan produksi pada startup FastAPI (`SECRET_KEY`, `COOKIE_SECURE`, `COOKIE_DOMAIN`, `CORS_ORIGINS`, `DEBUG`, `RATE_LIMIT_ENABLED`).

---

## H. Permintaan Keputusan Sebelum Melanjutkan Phase 2 (`AUTH07-02`–`AUTH07-05`)

> [!NOTE]
> Mohon konfirmasi persetujuan untuk melanjutkan ke **Phase 2 (`AUTH07-02` sampai `AUTH07-05`)**, sekaligus konfirmasi pilihan storage rate limit untuk **`AUTH07-02`** (paket `redis` saat ini belum terpasang di `.venv` backend):
> - **Opsi A (Zero-Infra — Direkomendasikan untuk tahap ini):** Implementasikan `MySqlRateLimitStore` melalui tabel Alembic (`rate_limit_buckets` dengan cleanup otomatis dan fallback/pilihan `InMemorySlidingWindowStore` untuk dev/single-worker), sehingga konsisten multi-worker tanpa menambah layanan Redis eksternal.
> - **Opsi B (Redis-Ready):** Tambahkan dependensi `redis>=5.0.0` dan implementasikan `RedisRateLimitStore` saat `REDIS_URL` terkonfigurasi, dengan `InMemorySlidingWindowStore` untuk lokal/testing.
