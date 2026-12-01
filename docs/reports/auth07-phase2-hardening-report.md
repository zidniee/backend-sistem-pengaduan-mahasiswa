# LAPORAN VERIFIKASI & HARDENING: TASK AUTH-07 Phase 2 (`AUTH07-02` – `AUTH07-05`)

**Sistem Manajemen Aspirasi Mahasiswa DPM UMS**  
**Cakupan Tahap:** `AUTH07-02` (Hardened Rate Limiting + Live Redis `127.0.0.1:6379`), `AUTH07-03` (CSRF `/api/dashboard/*`), `AUTH07-04` (`/api/auth/me` Retirement), dan `AUTH07-05` (Fail-Fast Production Startup Config)  
**Status Keseluruhan TASK AUTH-07 (Phase 1 + Phase 2):** **PASS / VERIFIED**

---

## A. Ringkasan Eksekutif & Keputusan Arsitektur

1. Seluruh temuan keamanan yang tercatat pada `AUTH-06` (`auth06_report.md`) telah diselesaikan sepenuhnya pada **Phase 1 (`AUTH07-01` disetujui)** dan **Phase 2 (`AUTH07-02` sampai `AUTH07-05`)** tanpa merusak desain UI frontend, kontrak API yang berjalan, ataupun struktur modular monolith backend.
2. Sesuai ketetapan arsitektur **Opsi B + Live Redis (`127.0.0.1:6379`) + Strict Fail-Closed**:
   - Apabila `REDIS_URL` terkonfigurasi (`redis://127.0.0.1:6379/0`), backend menggunakan **`RedisRateLimitStore`** dengan skrip Lua `ZSET` atomik.
   - Apabila `REDIS_URL` kosong, sistem menggunakan **`InMemorySlidingWindowStore`** untuk development/testing lokal.
   - Apabila Redis mengalami gangguan (*disconnect*, *timeout*, atau kegagalan eksekusi skrip Lua), sistem mengembalikan **HTTP `503 Service Unavailable`** (`SERVICE_UNAVAILABLE`, bukan `429`), mencatat log aman tanpa membocorkan kredensial `REDIS_URL`, **tidak melakukan *auto-fallback*** ke memori lokal, serta otomatis *reconnect* saat Redis pulih kembali.
   - Kebijakan *fail-open* (`RATE_LIMIT_FAIL_OPEN=True`) hanya berlaku bila diaktifkan secara eksplisit pada lingkungan non-production dan **ditolak keras pada `APP_ENV=production`** baik saat startup maupun saat runtime.
3. Hak akses sensitif `user.manage` tetap terjaga dengan **`0` default grants** pada seluruh role, dan tidak ada token yang disimpan di `localStorage` atau `sessionStorage`.

---

## B. Implementasi `AUTH07-02` — Hardened Login Rate Limiting & `RedisRateLimitStore`

| Komponen | Lokasi | Mekanisme Terverifikasi |
| :--- | :--- | :--- |
| Konfigurasi & Dependensi | [requirements.txt](../../requirements.txt)<br>[config.py](../../app/core/config.py)<br>[.env.example](../../.env.example) | Menambahkan `redis>=5.0.0` (`redis==8.2.0` terinstal di `.venv`). Menambahkan field `RATE_LIMIT_LOGIN_IP="30/minute"`, `REDIS_URL`, `RATE_LIMIT_KEY_PREFIX="dpm_ums:rl:"`, `RATE_LIMIT_REDIS_TIMEOUT_SECONDS=1.5`, dan `RATE_LIMIT_FAIL_OPEN=False` beserta validator normalisasi string kosong ke `None`. `.env` lokal dikonfigurasi ke `REDIS_URL=redis://127.0.0.1:6379/0`. |
| Exception 503 & Store Terdistribusi | [exceptions.py](../../app/core/exceptions.py)<br>[rate_limiter.py](../../app/core/rate_limiter.py)<br>[core/__init__.py](../../app/core/__init__.py)<br>[main.py](../../app/main.py) | `RedisRateLimitStore` mengeksekusi `_LUA_SLIDING_WINDOW` secara atomik via `ZREMRANGEBYSCORE` / `ZCARD` / `ZADD` / `PEXPIRE`, mengisolasi client Redis per *running event loop*, mendaur ulang socket broken saat error/timeout untuk memastikan reconnect bersih, menghapus hanya kunci berprefix via `SCAN`/`DELETE`, dan menutup koneksi di `reset()` & `lifespan` shutdown (`await default_rate_limiter.aclose()`). Gangguan Redis di middleware (`RateLimitMiddleware`) maupun dependensi route memunculkan `ServiceUnavailableException` (**HTTP `503`**). Log error memakai `RATE_LIMIT_REDIS_ERROR op=... target=... exc_type=...` (`_safe_redis_target()` menghapus username/password URL). |
| Pembatasan Login 3 Dimensi | [rate_limiter.py](../../app/core/rate_limiter.py)<br>[auth/router.py](../../app/modules/auth/router.py) | `login_rate_limit()` meng-hash `identifier` ternormalisasi via HMAC-SHA256 ber-kunci `SECRET_KEY` (`hash_rate_limit_identifier()`, zero PII), lalu menegakkan: **(1)** `(ip, id_hash)` `5/minute` (`auth_login`) agar mahasiswa lain di balik IP NAT kampus tidak ikut terblokir; **(2)** `(ip)` `30/minute` (`auth_login_ip`) untuk menahan *IP spray*; **(3)** `(id_hash)` `5/15minute` (`auth_login_account`) berbasis `LOGIN_ATTEMPT_LIMIT`/`LOGIN_LOCKOUT_TIME` dengan counter dicatat saat gagal (`record_login_failure`) dan dibersihkan saat login `200 OK` (`clear_login_rate_limits`), respons seragam untuk akun terdaftar maupun fiktif. |

---

## C. Implementasi `AUTH07-03` — CSRF Protection Prototipe `/api/dashboard/*`

1. **Validator Server ([authGuard.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/server/authGuard.ts)):**
   - Fungsi `validateDashboardCsrf(request)` menegakkan kecocokan header `Origin` (atau fallback `Referer`) terhadap origin aplikasi (`request.nextUrl.origin`, header `host`, atau `NEXT_PUBLIC_APP_URL`) sekaligus perbandingan *constant-time* (`crypto.timingSafeEqual()`) antara cookie `dpm_ums_csrf` dan header `X-CSRF-Token`, mengembalikan `403` JSON `{ error, code: "CSRF_VALIDATION_FAILED", details: null }` bila gagal.
2. **Seluruh 7 Route Mutasi `/api/dashboard/*` & 6 Halaman Dashboard Client:**
   - Terpasang di: [aspirations/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/aspirations/route.ts) (`POST`), [aspirations/[id]/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/aspirations/%5Bid%5D/route.ts) (`PATCH`), [aspirations/[id]/promote/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/aspirations/%5Bid%5D/promote/route.ts) (`POST`), [cases/[id]/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/cases/%5Bid%5D/route.ts) (`PATCH`), [cases/[id]/assign/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/cases/%5Bid%5D/assign/route.ts) (`POST`), [audiences/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/audiences/route.ts) (`POST`), dan [issues/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/issues/route.ts) (`POST`).
   - Seluruh 8 panggilan mutasi pada 6 halaman dashboard client ([aspirasi/[id]](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/aspirasi/%5Bid%5D/page.tsx), [kasus/[id]](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/kasus/%5Bid%5D/page.tsx), [live-board](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/live-board/page.tsx), [penugasan](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/penugasan/page.tsx), [audiensi](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/audiensi/page.tsx), [bank-isu](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/bank-isu/page.tsx)) dimigrasikan ke `requestJson()` yang diekspor melalui [src/features/auth/index.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/index.ts).

---

## D. Implementasi `AUTH07-04` & `AUTH07-05`

1. **`AUTH07-04` — Pensiun `/api/auth/me` ([src/app/api/auth/me/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/auth/me/route.ts)):**
   - Handler `GET` mengembalikan HTTP `503` `{ error: "Autentikasi lokal telah dinonaktifkan. Gunakan endpoint resmi /api/v1/auth/me.", code: "AUTH_PROVIDER_UNCONFIGURED", details: null }` konsisten dengan `/api/auth/login` dan `/api/auth/logout`, dengan pemindaian nol pemanggil `/api/auth/me` di `src/`.
2. **`AUTH07-05` — Validasi Konfigurasi Keamanan Production Startup ([security.py](../../app/core/security.py)):**
   - Ketika `APP_ENV=production`, `validate_security_config()` menolak startup (`RuntimeError` tanpa membocorkan nilai kunci/password) jika salah satu terpenuhi: `SECRET_KEY` kosong/placeholder/`< 32` karakter, `DEBUG=True`, `COOKIE_SECURE=False`, `COOKIE_DOMAIN` tidak valid (skema/path/port/spasi/wildcard `*.`/`localhost`/IP), `CORS_ORIGINS` kosong/wildcard `*`/bukan HTTPS/mengarah ke `localhost`/`127.0.0.1`, `RATE_LIMIT_ENABLED=False`, `RATE_LIMIT_FAIL_OPEN=True`, atau `REDIS_URL` tidak memakai skema valid. Mode `development` dan `testing` tetap berjalan normal.

---

## E. Cakupan Pengujian Baru & Diperbarui

1. **[test_auth07_hardening.py](../../test/test_auth07_hardening.py) (5 skenario):**
   - `test_redis_store_lua_contract_empty_url_selection_and_prefix_scan`: validasi kontrak Lua *sliding window* lewat async mock Redis (`FakeAsyncRedisClient`), `peek`/`hit`/`clear`/`SCAN` prefix `reset`, dan fallback `InMemorySlidingWindowStore` saat `REDIS_URL` kosong.
   - `test_redis_disconnect_timeout_lua_error_reconnect_and_fail_open_policy`: simulasi `ConnectionError` (*disconnect*), `TimeoutError` (*timeout*), `ResponseError` (kegagalan eksekusi skrip Lua) -> **HTTP `503 SERVICE_UNAVAILABLE`** (bukan `429`), pemulihan otomatis saat reconnect -> `200`, sanitasi log bebas password `REDIS_URL`, dan pembuktian `RATE_LIMIT_FAIL_OPEN=True` hanya berlaku di non-production while production tetap `503`.
   - `test_login_rate_limit_multi_dimensional_shared_nat_and_distributed_protection`: isolasi `(ip, id_hash)` NAT kampus, *IP spray ceiling* `(ip)`, *distributed brute-force cooldown* lintas IP `(id_hash)` seragam untuk email valid/tidak valid, zero PII di bucket key, dan pembersihan counter setelah login `200 OK`.
   - `test_redis_store_live_instance_lua_zset_and_unreachable_503`: verifikasi langsung ke instance Redis nyata `127.0.0.1:6379/1`, isolasi sentinel key di luar prefix, kegagalan koneksi TCP nyata port `16379` -> HTTP `503` (bukan fallback memori), dan reconnect kembali ke `127.0.0.1:6379/1`.
   - `test_production_startup_security_validation_fail_fast`: verifikasi seluruh aturan startup `production` dan kelancaran startup `development`.
2. **[test_project_foundation.py](../../test/test_project_foundation.py) & [test_auth_session.py](../../test/test_auth_session.py):** Disesuaikan menyertakan nilai setting `production` yang valid (`DEBUG=False`, `COOKIE_SECURE=True`, `CORS_ORIGINS=["https://dpm.ums.ac.id"]`) saat menyimulasikan `APP_ENV=production`.
3. **[auth-integration.test.mjs](../../../sistem-pengaduan-aspirasi-mahasiswa/test/auth-integration.test.mjs) (+3 unit/contract test -> total 17 tests, 6 suites):** Menguji `validateDashboardCsrf()`, penerapan CSRF + `requestJson()` di seluruh 7 route mutasi & 6 halaman client, serta pensiun `503` pada `/api/auth/me` dengan 0 caller tersisa.

---

## F. Hasil Verifikasi Akhir Setelah Perubahan Final

| Layer Verifikasi | Cakupan & Perintah | Hasil Observasi |
| :--- | :--- | :--- |
| Hardening Tests + Live Redis | `.\.venv\Scripts\python.exe -m pytest test/test_auth07_hardening.py -v` | **5 passed, 0 failed** (`10.87s`, termasuk live Redis `127.0.0.1:6379/1`) |
| Full Backend Pytest Suite | `.\.venv\Scripts\python.exe -m pytest -v` (dengan `REDIS_URL=redis://127.0.0.1:6379/0` aktif di `.env`) | **56 passed, 0 failed, 0 skipped** (`38.48s`) |
| Skema & Migrasi Alembic | `.\.venv\Scripts\python.exe -m alembic check` | **Lulus** (`No new upgrade operations detected.`, revisi `47c83f604605`) |
| Frontend Tests (`Node`) | `node --test test/auth-integration.test.mjs` | **17/17 passed, 6 suites, 0 failed, 0 skipped** (`841.15ms`) |
| TypeScript & ESLint | `npx tsc --noEmit` & `npm run lint` | **0 errors, 0 warnings** |
| Next.js Production Build | `npm run build` | **Lulus** (Turbopack selesai, seluruh 65 route statis/dinamis terbangun) |
| Live Full-Stack E2E | `verify_e2e_auth07_phase2.py` (`uvicorn` `:8000` + Live Redis `127.0.0.1:6379/1` + isolated MySQL `db_pengaduan_aspirasi_auth07_p2_e2e` + `next start` `:3100` + Microsoft Edge headless CDP) | **PASSED (`exit code 0`)** — Part A (`/api/auth/me` `503`, isolasi NAT `429 -> 200`, seluruh 7 endpoint mutasi `/api/dashboard/*` blokir `403` tanpa CSRF/origin asing & lulus `201` dengan CSRF valid) serta Part B (form UI nyata `+ Catat Audiensi Baru` dengan `requestJson` + silent refresh cookie rotation saat `dpm_ums_session` dihapus). |
| Audit Kebersihan State Pasca-Uji | MySQL `SHOW DATABASES`, Redis `KEYS *` (`/0` & `/1`), grant check `user.manage` | **Bersih** — Zero database sementara tersisa (`skripsi` tak tersentuh), `REDIS_DB0_KEYS: 0`, `REDIS_DB1_KEYS: 0`, `USER_MANAGE_GRANTS: 0`. |

---

## G. Ketergantungan Operasional & Langkah Berikutnya

1. **Operasional Pengembangan Lokal (`REDIS_URL` di `.env`):** Karena `REDIS_URL=redis://127.0.0.1:6379/0` kini aktif pada `backend/.env` dengan kebijakan **fail-closed HTTP `503`**, pastikan service Redis pada `127.0.0.1:6379` sedang berjalan saat menyalakan backend Uvicorn atau menjalankan `pytest` (atau kosongkan `REDIS_URL=` sementara bila menjalankan backend tanpa Redis).
2. **Checkpoint Selesai:** Seluruh ruang lingkup **TASK AUTH-07 (`AUTH07-01` s.d. `AUTH07-05`)** telah tuntas dan dilaporkan untuk evaluasi sebelum memulai tahap pengembangan modul berikutnya.
