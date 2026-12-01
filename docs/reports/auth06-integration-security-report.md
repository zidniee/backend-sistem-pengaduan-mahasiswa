# Laporan Akhir Pengujian Integrasi & Validasi Keamanan (TASK AUTH-06)

**Sistem Manajemen Aspirasi Mahasiswa DPM UMS**  
**Cakupan Evaluasi:** Modul Authentication, Session/Cookie/CSRF, RBAC/Permission, User Management, CORS/BFF Proxy, dan Integrasi Frontend–Backend (`AUTH-01` s.d. `AUTH-05`).  
**Tanggal Eksekusi:** 30 November 2026  

---

## A. Ringkasan

- **Status Keseluruhan AUTH-06:** **PASS WITH FINDINGS**
- **Prinsip Pelaksanaan:** Pengujian dilakukan terhadap database pengujian MySQL terisolasi (`db_pengaduan_aspirasi_test` & `db_pengaduan_aspirasi_e2e` yang dimigrasi Alembic `head`, di-seed bersih, lalu dihapus pasca-uji), tanpa menyentuh database referensi `skripsi` dan tetap mempertahankan `user.manage` dengan `0` grant default.
- **Jumlah Pengujian Dijalankan:**
  - **Backend Pytest:** `47` test dijalankan (`11` test integrasi/keamanan baru AUTH-06 pada DB terisolasi + `36` test regresi AUTH-01–AUTH-05) → **47 Passed, 0 Failed, 0 Skipped** (`18.02s`).
  - **Alembic Schema Check (`alembic check`):** **Lulus** (`No new upgrade operations detected.`).
  - **Frontend Unit & Contract Tests (`node --test test/auth-integration.test.mjs`):** `11` test dijalankan (`4` suite, mencakup `+4` test baru AUTH-06) → **11 Passed, 0 Failed, 0 Skipped** (`623.52ms`).
  - **Frontend Static & Production Build:** `npx tsc --noEmit` (**0 error**), `npm run lint` (**0 error, 0 warning**), `npm run build` (**Lulus**, 64 routes terbangun).
  - **Live E2E HTTP + CORS + BFF + Headless Microsoft Edge (`verify_e2e_auth06.py`):** **Seluruh skenario Part A (HTTP/CORS/BFF/authGuard/BOLA/RateLimit) dan Part B (12 skenario UI browser nyata) PASSED** (`exit code 0`).
- **Total Berhasil / Gagal / Dilewati:** `58` automated test (`47` Pytest + `11` Node contract) + `1` Full Live E2E Suite + `4` static/build/schema checks → **Semua Lulus (0 Failed, 0 Skipped)**.

---

## B. Hasil Pengujian

| Area | Pengujian | Status | Bukti |
|---|---|---|---|
| **Authentication** | Login email & NIM (spasi/huruf kecil), `rememberMe` (`7` vs `14` hari TTL), password salah, akun tidak ditemukan, SQLi-like payload (`' OR 1=1 --`), akun nonaktif (`403` setelah verifikasi sandi), akun soft-delete (`401`), input kosong/pendek/`>128` karakter/JSON invalid (`422`), `/api/v1/auth/me` sinkron DB live, logout & blokir pasca-logout, nol token di body & nol `localStorage`/`sessionStorage`. | **PASS** | `test/test_auth06_integration.py` (3 fungsi test Auth Flow), `test/test_auth_login.py` (6/6), `verify_e2e_auth06.py` Part B.1–B.4 (`47/47` Pytest & E2E exit 0). |
| **Session & Cookie** | Atribut cookie dev vs simulasi production (`HttpOnly`, `Secure` aktif di `production`/`SameSite=none`, `SameSite`, `Path=/` vs `Path=/api/v1/auth`, `Domain`), penghapusan `Max-Age=0` & `Expires=Thu, 01 Jan 1970 00:00:00 GMT` saat logout, cookie akses & refresh tak terbaca di `document.cookie`, sesi kedaluwarsa di DB (`SesiPengguna.expires_at`) ditolak `401 SESSION_REVOKED` meski JWT `exp` masih valid, penonaktifan & mutasi role mid-session langsung berlaku, validasi refresh token SHA-256 & penolakan pasca-revokasi/kadaluarsa. | **PASS** | `test/test_auth06_integration.py` (`test_auth06_session_*`, `test_auth06_refresh_*`), `test/test_auth_session.py` (5/5), `verify_e2e_auth06.py` Part B.3 & B.8. |
| **CSRF** | Penolakan mutasi tanpa header `X-CSRF-Token`, token tidak cocok, `Origin` asing, `Origin: null`, dan `Referer` asing ketika `Origin` absen (`403 CSRF_VALIDATION_FAILED`) di `/api/v1/auth/logout` serta seluruh mutasi `/api/v1/users*` (`POST`, `PATCH`, `PUT`); logout idempoten saat tanpa sesi maupun diulang. | **PASS** | `test/test_auth06_integration.py` (`test_auth06_session_csrf_enforcement_and_idempotency`), `test/test_user_management.py`, `verify_e2e_auth06.py` Part A & B.7. |
| **RBAC** | Uji penuh peran `koordinator`, `anggota`, dan `mahasiswa`: `401` anonim & Bearer-only, `403` tanpa izin, `200` dengan izin valid, permission bersumber live DB (mengabaikan klaim JWT/header/query palsu), mutasi `role_permissions` & `permissions.is_active` langsung terlihat di `/api/v1/auth/me`, akun nonaktif & role tidak aktif/tak dikenal fail-closed, endpoint publik `/health` & `/api/v1/health` tetap terbuka, `user.manage` terjaga `0` grant default (diuji dengan grant sementara di DB terisolasi). | **PASS** | `test/test_auth06_integration.py` (`test_auth06_rbac_*`), `test/test_rbac_authorization.py` (6/6), DB check (`user.manage grants: 0`). |
| **User Management** | Pembuatan akun dengan hash Argon2id, penolakan duplikasi email & NIM (`409` + DB `UniqueConstraint`), pembaruan profil menjaga hash & menolak injeksi `password`/`role`/`status`/`permissions` (`422`), perubahan role + anti-eskalasi (`403 FORBIDDEN_ROLE_ESCALATION`), aktivasi/deaktivasi, `CANNOT_DEACTIVATE_SELF`, `CANNOT_DEMOTE_SELF`, `LAST_ADMIN_PROTECTED` (`409`), serta pencabutan massal **2+ sesi & refresh token bersamaan** saat role berubah atau akun dinonaktifkan. | **PASS** | `test/test_auth06_integration.py` (`test_auth06_user_management_*`), `test/test_user_management.py` (5/5). |
| **Frontend Integration** | Uji headless Edge nyata: redirect `/dashboard/*` belum login ke `/login`, ketiadaan tombol quick-login demo, alert kredensial salah (`401`) & akun nonaktif (`403`), redirect berbasis permission pasca-login (`koordinator` → `/dashboard`, `anggota` → `/dashboard/kasus`, `mahasiswa` → `/`), reload menjaga sesi valid, halaman `/login` me-redirect pengguna sudah login, akses langsung URL tanpa izin → `/unauthorized`, sidebar tersaring izin, gangguan backend mid-session ditangani sebagai `connection_error` + tombol retry memulihkan sesi, kegagalan CSRF saat logout mempertahankan modal/error tanpa klaim sukses, dan nol penyimpanan token klien. | **PASS** | `node --test test/auth-integration.test.mjs` (`11/11`), `npx tsc --noEmit`, `npm run lint`, `npm run build`, `verify_e2e_auth06.py` Part B (`B.1`–`B.10`). |
| **CORS & BFF** | Preflight `OPTIONS` & origin diizinkan (`http://localhost:3000`, `http://localhost:3100`) dengan `Access-Control-Allow-Credentials: true` (non-wildcard), penolakan origin asing & `null`, `credentials: include`, BFF proxy (`/api/v1/auth/*`) meneruskan `Cookie`, `Origin`, `Referer`, `X-CSRF-Token`, banyak `Set-Cookie`, dan `Retry-After`/`X-RateLimit-*` (`429`), kegagalan CSRF `403`, delegasi server-side `authGuard.ts` ke `/api/v1/auth/me` + BOLA check `/api/dashboard/cases/{id}`, serta pensiun permanen legacy `/api/auth/login` & `/api/auth/logout` (`503`). | **PASS** | `test/auth-integration.test.mjs` Suite 4 (`4/4` subtests), `verify_e2e_auth06.py` Part A. |

---

## C. Bug dan Perbaikan

Selama validasi kode aktual ditemukan dua celah perilaku/integrasi pada sisi Next.js BFF yang langsung diperbaiki secara minimal beserta *regression test* (`TDD RED → GREEN`):

### 1. Endpoint Legacy `/api/auth/logout` Masih Menghapus Cookie Secara Lokal Tanpa Mencabut Sesi Backend
- **Deskripsi:** Meskipun `/api/auth/login` sudah dinonaktifkan (`503 AUTH_PROVIDER_UNCONFIGURED`) pada AUTH-05, handler `POST /api/auth/logout` masih aktif dan menghapus cookie sesi browser secara lokal tanpa validasi `X-CSRF-Token` maupun pemanggilan `POST /api/v1/auth/logout` ke FastAPI, sehingga sesi & *refresh token* di `sesi_pengguna` tetap aktif jika endpoint legacy tersebut diakses.
- **Penyebab:** Cleanup sisa rute simulasi AUTH-05 baru menonaktifkan `/api/auth/login`, belum menonaktifkan `/api/auth/logout`.
- **File yang diubah:** [src/app/api/auth/logout/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/auth/logout/route.ts)
- **Perbaikan:** Menonaktifkan `POST /api/auth/logout` dengan mengembalikan HTTP `503` (`code: "AUTH_PROVIDER_UNCONFIGURED"`) konsisten dengan `/api/auth/login` tanpa memanipulasi cookie secara sepihak.
- **Regression test:** `test/auth-integration.test.mjs` (`retires legacy /api/auth/login and /api/auth/logout cleanly with 503 AUTH_PROVIDER_UNCONFIGURED`) — diverifikasi gagal (`200 !== 503`) sebelum perbaikan dan lulus (`503`) setelah perbaikan, serta diverifikasi langsung pada HTTP E2E `verify_e2e_auth06.py` Part A.

### 2. BFF Auth Proxy Belum Meneruskan Header `Retry-After` dan `X-RateLimit-*` pada Respons Rate Limit (`429`)
- **Deskripsi:** Saat mode proxy same-origin BFF `/api/v1/auth/*` menerima `429 Too Many Requests` dari FastAPI, header standar HTTP `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, dan `X-Request-ID` tidak ikut disalin ke `NextResponse`.
- **Penyebab:** Daftar salinan header respons di `proxyToBackendAuth()` sebelumnya hanya menyalin `content-type`, `cache-control`, dan `set-cookie`.
- **File yang diubah:** [src/features/auth/server/bffAuthProxy.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/server/bffAuthProxy.ts)
- **Perbaikan:** Menambahkan daftar konstan `FORWARDED_RESPONSE_HEADERS` untuk menyalin `retry-after`, `x-ratelimit-limit`, `x-ratelimit-remaining`, `x-ratelimit-reset`, dan `x-request-id` bila hadir dari upstream FastAPI.
- **Regression test:** `test/auth-integration.test.mjs` (`forwards Cookie, CSRF, Set-Cookie, and Retry-After/RateLimit headers in BFF proxy`) — diverifikasi gagal (`null !== '58'`) sebelum perbaikan dan lulus setelah perbaikan, serta diverifikasi terhadap live `429` BFF login di `verify_e2e_auth06.py` Part A.

---

## D. Security Findings

### Critical
*Tidak ditemukan temuan Critical.*

### High
*Tidak ditemukan temuan High.*

### Medium
1. **Handler Mutasi Prototipe Next.js `/api/dashboard/*` Belum Memvalidasi Header `X-CSRF-Token`**
   - **Lokasi:** [cases/[id]/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/cases/%5Bid%5D/route.ts), [cases/[id]/assign/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/cases/%5Bid%5D/assign/route.ts), [aspirations/[id]/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/aspirations/%5Bid%5D/route.ts), [promote/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/aspirations/%5Bid%5D/promote/route.ts), [audiences/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/audiences/route.ts), [issues/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/dashboard/issues/route.ts).
   - **Detail:** Meskipun seluruh route prototipe tersebut sudah memverifikasi sesi & RBAC melalui FastAPI via [authGuard.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/server/authGuard.ts) (`SameSite=Lax` + JSON body), endpoint mutasi `POST`/`PATCH` sementara ini belum melakukan verifikasi header `X-CSRF-Token` maupun `Origin` seperti yang diterapkan di FastAPI `/api/v1/users*` dan `/api/v1/auth/logout`.
   - **Rekomendasi:** Pada migrasi Fase 2–4 ke FastAPI, wajib sertakan `Depends(require_csrf)` di setiap endpoint mutasi cookie-authenticated (atau tambahkan validator `Origin` + `X-CSRF-Token` pada handler Next.js jika dipertahankan sementara di produksi).

2. **Refresh Token Rotation Endpoint Belum Tersedia (`POST /api/v1/auth/refresh`)**
   - **Detail:** Backend menerbitkan cookie `dpm_ums_refresh` dan mengelola status revokasi DB di `sesi_pengguna`, tetapi belum ada mekanisme rotasi token untuk memperpanjang *access token* secara otomatis setelah masa `60` menit berakhir (dijelaskan lebih lanjut pada Bagian E).

### Low
1. **Endpoint Legacy [src/app/api/auth/me/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/auth/me/route.ts) Masih Aktif Sebagai Alias Tipis**
   - **Detail:** Route ini sudah aman dari sisi otorisasi karena mendelegasikan cookie browser ke `getServerSession()` (FastAPI `/api/v1/auth/me`), tidak memanggil HMAC mock lagi, dan tidak dipanggil klien UI. Namun format respons `401`-nya (`{ user: null }`) masih format prototipe lama dan tidak lagi digunakan. Sebaiknya turut dipensiunkan (`503` atau dihapus) saat transisi penuh ke `/api/v1/*`.
2. **Rate Limiter Login Berbasis IP Tunggal & Konfigurasi Lockout Akun Belum Terpakai**
   - **Detail:** `POST /api/v1/auth/login` menegakkan `5/minute` per IP klien (tahan terhadap spoofing `X-Forwarded-For` selama `TRUSTED_PROXY_HEADERS=False`), tetapi variabel `LOGIN_ATTEMPT_LIMIT=5` dan `LOGIN_LOCKOUT_TIME=15` di [config.py](../../app/core/config.py#L199-L200) belum dipakai untuk pembatasan per akun/identifier. Di jaringan Wi-Fi kampus (IP NAT bersama), batas 5/menit per IP dapat memblokir mahasiswa sah lain atau tidak menahan *credential stuffing* terdistribusi lintas banyak IP.
3. **Nilai Pengembangan `.env` Memakai `SECRET_KEY` Placeholder Dev**
   - **Detail:** Terkonfirmasi pada log startup (`SECRET_KEY menggunakan nilai pengembangan...`) bahwa `.env` lokal memakai kunci placeholder dev dan `APP_ENV=development` / `COOKIE_SECURE` kosong. Mekanisme [security.py](../../app/core/security.py#L75-L90) dan [config.py](../../app/core/config.py#L148-L156) sudah memblokir startup `production` dan memaksa `Secure` di `production`; tetap wajib memastikan checklist env production (`APP_ENV=production`, `DEBUG=False`, `SECRET_KEY` acak `>= 32` byte, `COOKIE_SECURE=True`, `CORS_ORIGINS` domain resmi HTTPS) sebelum rilis.

### Informational
1. **Permission `user.manage` Tetap Memiliki `0` Grant Default:** Sesuai keputusan Opsi 2, tidak ada role yang memiliki izin ini sampai kebijakan pengelola akun internal ditetapkan.
2. **Hardening Prop `redirectTo` pada [LoginForm.tsx](../../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/components/LoginForm.tsx#L108-L114):** Saat ini aman karena `LoginPage` tidak meneruskan query URL ke `redirectTo`, tetapi pemeriksaan `!redirectTo.startsWith("/dashboard")` perlu diperketat menjadi `/^\/[^/]/` (menolak `https://` maupun `//`) apabila di masa depan mendukung query `?redirectTo=`.
3. **Verifikasi Kebersihan Repositori & Log:** Dipastikan tidak ada `.env`/`.env.local` yang terlacak di Git, tidak ada *hardcoded credential* di `app/` atau `src/`, seluruh log JSON backend menyaring kata sandi/JWT/hash/DSN, dan respons error 500 tidak membocorkan SQL maupun stack trace.

---

## E. Keterbatasan

- **Refresh Token Rotation Belum Diimplementasikan:**
  - Sesuai catatan `AUTH-05G` dan batasan AUTH-06 §4/§7, endpoint `POST /api/v1/auth/refresh` belum dibuat (mengembalikan `404`).
  - Backend saat ini sudah menyimpan SHA-256 `refresh_token_hash` di tabel `sesi_pengguna`, mengirim cookie `HttpOnly` `dpm_ums_refresh` (`Path=/api/v1/auth`), serta mencabut dan menolak pemakaian ulang token tersebut saat logout, penonaktifan user, atau perubahan role (`REFRESH_TOKEN_REVOKED` / `REFRESH_TOKEN_EXPIRED`).
  - **Dampak terhadap UX & Pengelolaan Sesi:** Pengguna yang sesi aktifnya melewati batas `ACCESS_TOKEN_EXPIRE_MINUTES` (`60` menit) akan menerima `401 TOKEN_EXPIRED` saat memanggil `/api/v1/auth/me` atau endpoint terproteksi lain, sehingga `AuthContext` membersihkan state lokal dan mengarahkan pengguna kembali ke `/login` untuk autentikasi ulang meskipun cookie `dpm_ums_refresh` (`7`–`14` hari) belum kedaluwarsa. Implementasi rotasi token + deteksi *reuse* pada tahap berikutnya akan melengkapi umur panjang sesi tanpa mengorbankan keamanan.

---

## F. File yang Berubah

### Backend (`backend-sistem-pengaduan-aspirasi-mahasiswa`)
- **Dibuat:** [test/test_auth06_integration.py](../../test/test_auth06_integration.py) — Suite pengujian integrasi & validasi keamanan AUTH-06 berbasis MySQL terisolasi (`db_pengaduan_aspirasi_test`, `11` test mencakup Auth Flow, Cookie/CSRF/DB Session Expiry, Refresh Token validation, RBAC 3 role + DB mutations, User Management + `LAST_ADMIN_PROTECTED` + multi-session revocation, route introspection, JSON log leak check, XFF spoof immunity, dan kebersihan secret statis).
- **Diubah / Dihapus:** Tidak ada kode produksi backend yang perlu diubah selama AUTH-06.

### Frontend (`sistem-pengaduan-aspirasi-mahasiswa`)
- **Diubah:** [src/app/api/auth/logout/route.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/auth/logout/route.ts) — Menonaktifkan endpoint legacy lokal dengan `503 AUTH_PROVIDER_UNCONFIGURED`.
- **Diubah:** [src/features/auth/server/bffAuthProxy.ts](../../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/server/bffAuthProxy.ts) — Menambahkan `FORWARDED_RESPONSE_HEADERS` (`retry-after`, `x-ratelimit-*`, `x-request-id`).
- **Diubah:** [test/auth-integration.test.mjs](../../../sistem-pengaduan-aspirasi-mahasiswa/test/auth-integration.test.mjs) — Menambahkan suite `AUTH-06 BFF Proxy, Server authGuard & Legacy Route Retirement` (`4` subtest baru; total `11/11` lulus).

### Artefak / Scratch Pengujian (Di Luar Kode Produksi)
- **Dibuat:** `scratch/verify_e2e_auth06.py` — Orkestrator pengujian E2E penuh (`db_pengaduan_aspirasi_e2e` terisolasi, Uvicorn + `next start`, HTTP/CORS/BFF/authGuard/BOLA + Microsoft Edge headless 12 skenario UI).
- **Dibuat:** [auth06_report.md](auth06-integration-security-report.md) & diperbarui [walkthrough.md](../development-walkthrough.md) (Bagian 10).

---

## G. Kesimpulan

**PASS WITH FINDINGS — pengujian utama lulus, tetapi masih ada temuan yang perlu ditindaklanjuti.**

Seluruh sistem autentikasi, manajemen sesi `HttpOnly Cookie`, proteksi CSRF *double-submit*, otorisasi RBAC berbasis database, manajemen pengguna dengan pencabutan sesi massal, server-side `authGuard`, CORS, BFF proxy, serta alur UI frontend pada browser nyata lulus 100% pengujian integrasi dan validasi keamanan tanpa temuan *Critical* maupun *High*. Temuan *Medium* dan *Low* yang tersisa (CSRF pada endpoint mutasi prototipe `/api/dashboard/*` menjelang migrasi FastAPI, ketiadaan *refresh token rotation*, rate limiter per-akun, dan pemensiunan alias `/api/auth/me`) telah terdokumentasi jelas untuk ditindaklanjuti pada fase berikutnya.
