# TASK AUTH-07 Phase 2 Plan Addendum — Integrasi Live Redis (`127.0.0.1:6379`)

> **Konteks Terverifikasi:**
> - Pemeriksaan langsung mengonfirmasi server Redis aktif merespons `PING: True` pada `127.0.0.1:6379`.
> - Implementasi kode utama `AUTH07-02`–`AUTH07-05` sudah lulus seluruh pengujian unit/contract awal (**55/55 backend pytest** dengan *async mock Redis* + **17/17 frontend tests** + `tsc` + `eslint` + `next build`).
> - Addendum rencana ini memetakan langkah integrasi dan verifikasi terhadap instance **Redis nyata (`127.0.0.1:6379`)** serta menjaga pembersihan *socket* antar event loop.

---

## Goal Description

Mengaktifkan dan memverifikasi penuh `RedisRateLimitStore` terhadap server Redis nyata di `127.0.0.1:6379` sambil menjaga kebijakan **fail-closed HTTP `503`** (tanpa *auto-fallback* ke memori lokal saat Redis down dan tetap memakai *fail-closed* default di `production`):
1. Menyempurnakan manajemen lifecycle koneksi di `RedisRateLimitStore.reset()` agar menutup koneksi loop sementara dengan aman (mencegah `ResourceWarning` / error event-loop saat dipakai lewat `asyncio.run(...)` pada suite test).
2. Mengonfigurasi `REDIS_URL=redis://127.0.0.1:6379/0` di `backend/.env` (serta mendokumentasikan contoh `127.0.0.1:6379` pada `.env.example`).
3. Menambah skenario pengujian **Live Redis `127.0.0.1:6379`** di [test/test_auth07_hardening.py](../../test/test_auth07_hardening.py) untuk memvalidasi skrip Lua `ZSET` langsung di engine Redis `5.0.14.1`, pembersihan prefix `SCAN` terisolasi, *cooldown* multi-dimensi `(ip, id_hash)` / `(ip)` / `(id_hash)`, penolakan `503` saat host/port tidak terjangkau tanpa *fallback* memori, dan pemulihan saat terhubung kembali.
4. Menjalankan seluruh backend test (`pytest -v`), `alembic check`, frontend static/build checks, dan **Live E2E (`verify_e2e_auth07_phase2.py`)** melawan **FastAPI + Redis `127.0.0.1:6379` + MySQL terisolasi + Next.js + Headless Edge CDP**, lalu menyampaikan laporan hasil lengkap Phase 2.

---

## User Review Required

> [!IMPORTANT]
> **Ketergantungan Operasional saat `REDIS_URL` Diaktifkan di `.env`:**
> Karena kebijakan runtime memilih **fail-closed HTTP `503` (tanpa auto-fallback ke `InMemorySlidingWindowStore`)**, maka setelah `REDIS_URL=redis://127.0.0.1:6379/0` ditulis ke `backend/.env`, server Redis pada `127.0.0.1:6379` wajib dalam keadaan aktif setiap kali menjalankan backend lokal maupun menjalankan `pytest` yang memuat `.env` tersebut (kecuali `REDIS_URL` dikosongkan sementara).

> [!NOTE]
> - Pengujian live Redis di `pytest` dan E2E memakai DB Redis `/1` (misal `redis://127.0.0.1:6379/1`) dan prefix khusus (`dpm_ums_test_rl:` / `dpm_ums_e2e_rl:`) serta membersihkan seluruh kunci uji saat teardown agar tidak bercampur dengan cache aplikasi utama di `/0`.
> - Jika `test_auth07_hardening.py` mendeteksi `127.0.0.1:6379` aktif (sudah terkonfirmasi `PING: True`), pengujian live Lua & ZSET langsung dijalankan terhadap engine Redis nyata sebagai tambahan di atas *async mock Redis* tests (`disconnect`, `timeout`, `reconnect`, dan `Lua ResponseError`).

## Open Questions

*Semua keputusan teknis sudah jelas; menunggu persetujuan Anda atas penambahan konfigurasi `REDIS_URL=redis://127.0.0.1:6379/0` di `backend/.env` dan eksekusi pengujian live Redis.*

---

## Proposed Changes

### Component 1 — Socket Lifecycle Safety & Live Redis Configuration (`AUTH07-02`)

#### [MODIFY] [app/core/rate_limiter.py](../../app/core/rate_limiter.py)
- Pada `RedisRateLimitStore.reset()`, menutup client loop aktif (`await self._drop_loop_client(loop)`) di blok `finally` setelah selesai melakukan `SCAN` + `DELETE` prefix, sehingga pemanggilan sinkron via `asyncio.run(default_rate_limiter.reset())` tidak meninggalkan koneksi TCP menggantung pada event loop yang sudah ditutup.

#### [MODIFY] `backend/.env` & [.env.example](../../.env.example)
- Menambahkan pada `.env` pengembangan lokal (nilai rahasia lain tetap dipertahankan utuh):
  ```dotenv
  RATE_LIMIT_LOGIN_IP=30/minute
  LOGIN_ATTEMPT_LIMIT=5
  LOGIN_LOCKOUT_TIME=15
  REDIS_URL=redis://127.0.0.1:6379/0
  RATE_LIMIT_KEY_PREFIX=dpm_ums:rl:
  RATE_LIMIT_REDIS_TIMEOUT_SECONDS=1.5
  RATE_LIMIT_FAIL_OPEN=False
  ```
- Menambahkan komentar contoh `# REDIS_URL=redis://127.0.0.1:6379/0` di `.env.example` dengan default tetap kosong (`REDIS_URL=`).

---

### Component 2 — Live Redis Integration Tests & End-to-End Verification

#### [MODIFY] [test/test_auth07_hardening.py](../../test/test_auth07_hardening.py)
- Menambahkan pengujian `test_redis_store_live_instance_lua_zset_and_unreachable_503` yang terhubung langsung ke `redis://127.0.0.1:6379/1` (prefix unik `dpm_ums_live_test_rl:`):
  - Memverifikasi eksekusi skrip Lua `_LUA_SLIDING_WINDOW` nyata pada engine Redis `5.0.14.1` (`peek`, `hit`, blokir `429` dengan `retry_after_seconds >= 1`, `clear`, serta pembersihan `SCAN`/`DEL` bertarget tanpa menghapus kunci lain di luar prefix).
  - Menetapkan sementara URL ke port tak terpakai (`redis://127.0.0.1:16379/1`) guna memverifikasi secara nyata koneksi TCP gagal menghasilkan **HTTP `503 SERVICE_UNAVAILABLE`** (bukan `429`), dan ketika dikembalikan ke `redis://127.0.0.1:6379/1` sistem otomatis *reconnect* bersih (`200`/`401` + header `X-RateLimit-*`).

#### [MODIFY] `scratch/verify_e2e_auth07_phase2.py`
- Mengubah environment Uvicorn E2E agar memakai **`REDIS_URL=redis://127.0.0.1:6379/1`** dengan prefix `dpm_ums_e2e_rl:` serta membersihkan kunci prefix E2E di `finally` teardown bersama penghapusan database MySQL uji `db_pengaduan_aspirasi_auth07_p2_e2e`.

---

## Verification Plan

### Automated Tests & Live Full-Stack Verification
1. **Backend Pytest Full Suite (dengan Live Redis `127.0.0.1:6379` aktif + Async Mock Redis fault tests):**
   ```powershell
   .\.venv\Scripts\python.exe -m pytest test/test_auth07_hardening.py -v
   .\.venv\Scripts\python.exe -m pytest -v
   .\.venv\Scripts\python.exe -m alembic check
   ```
2. **Frontend Static, Unit & Build Checks:**
   ```powershell
   node --test test/auth-integration.test.mjs
   npx tsc --noEmit
   npm run lint
   npm run build
   ```
3. **Live Full-Stack HTTP + Edge CDP E2E (FastAPI + Live Redis `127.0.0.1:6379/1` + MySQL Terisolasi + Next.js `:3100`):**
   ```powershell
   .\.venv\Scripts\python.exe scratch\verify_e2e_auth07_phase2.py
   ```
4. **Laporan Checkpoint Phase 2:** Menyajikan laporan verifikasi komprehensif dan berhenti sebelum berlanjut ke tahap berikutnya sesuai permintaan Anda.
