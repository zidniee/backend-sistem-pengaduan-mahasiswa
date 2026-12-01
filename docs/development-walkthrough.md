# Walkthrough: Fondasi Proyek, Database & Initial Data Seeding

## Bagian 1 — Database `db_pengaduan_aspirasi` & ORM SQLAlchemy 2.0
- Database baru **`db_pengaduan_aspirasi`** dibuat (`InnoDB`, `utf8mb4_unicode_ci`) tanpa menyentuh `skripsi`, dengan 15 model ORM dan migrasi Alembic [25c9063f2f1b_initial_schema.py](../alembic/versions/25c9063f2f1b_initial_schema.py).

## Bagian 2 — Project Foundation
- Entry point [app/main.py](../app/main.py), logging JSON terstruktur + redaksi sensitif [logging.py](../app/core/logging.py), Argon2id & JWT [security.py](../app/core/security.py), sliding-window rate limiter [rate_limiter.py](../app/core/rate_limiter.py), error contract `{ error, code, details }` [exceptions.py](../app/core/exceptions.py) & [response.py](../app/core/response.py), serta health-check MySQL nyata [health.py](../app/core/health.py).

## Bagian 3 — Initial Data Seeding

### Perubahan yang Dilakukan
1. **[app/core/config.py](../app/core/config.py), `.env`, [.env.example](../.env.example)**:
   - Menambahkan konfigurasi variabel kredensial akun pengujian berbasis environment (`SEED_COORDINATOR_*`, `SEED_MEMBER_*`, `SEED_STUDENT_*`) tanpa menyimpan password plaintext di kode Python maupun `.env.example`.
2. **[app/models/seed.py](../app/models/seed.py)**:
   - Mengimplementasikan guard lingkungan `ensure_seed_allowed()` yang hanya mengizinkan `APP_ENV` dalam `{"development", "test", "testing"}` (memblokir keras `production`).
   - Mengimplementasikan `build_test_user_specs()` yang memvalidasi email dan panjang password minimal 8 karakter dari `.env`.
   - Mengimplementasikan `seed_categories()` untuk 6 kategori kanonik (`Fasilitas Kampus`, `Finansial & UKT`, `Akademik & KRS`, `Keamanan Kampus`, `Kebijakan Ormawa`, `Layanan Daring & SIA`).
   - Mengimplementasikan `seed_test_users()` menggunakan `hash_password()` (**Argon2id**) dan `ProfilPengurus` 1:1 khusus untuk peran pengurus (`koordinator` dan `anggota`), serta mempertahankan password & record existing tanpa menimpa/menghapus.
3. **[test/test_initial_seeding.py](../test/test_initial_seeding.py)**:
   - Menguji blokir environment production/staging, validasi password kosong/pendek, keberhasilan insert akun Argon2id & 6 kategori, verifikasi hash via `verify_password()`, idempotensi eksekusi ulang, dan perlindungan data/password non-seed existing.

### Hasil Pengujian Terakhir
- CLI `.\.venv\Scripts\python.exe -m app.models.seed` (eksekusi ke-1): `categories_created=6, users_created=3, profiles_created=2`.
- CLI `.\.venv\Scripts\python.exe -m app.models.seed` (eksekusi ke-2): `categories_created=0, categories_skipped=6, users_created=0, users_skipped=3, profiles_created=0, profiles_skipped=2`.
- `.\.venv\Scripts\python.exe -m pytest -v`: **14/14 Passed (1.71s)**.

---

## Bagian 4 — Instalasi Plugin Antigravity `obra/superpowers`

### Langkah yang Dilakukan
- Menjalankan `agy plugin install https://github.com/obra/superpowers` (berhasil langsung meng-clone dan memasang ke `~/.gemini/config/plugins/superpowers`).

### Hasil Verifikasi
- `agy plugin list`:
  - **`superpowers` (`enabled`, versi `7.0.2`, Source `antigravity`)**
  - **15 skills terpasang**: `brainstorming`, `diagnosing-superpowers`, `dispatching-parallel-agents`, `executing-plans`, `finishing-a-development-branch`, `receiving-code-review`, `requesting-code-review`, `subagent-driven-development`, `systematic-debugging`, `test-driven-development`, `using-git-worktrees`, `using-superpowers`, `verification-before-completion`, `writing-plans`, `writing-skills`.
- Workspace proyek `backend-sistem-pengaduan-aspirasi-mahasiswa` tidak berubah akibat instalasi plugin.

---

## Bagian 5 — Authentication Login (`TASK AUTH-01`)

### Perubahan yang Dilakukan
1. **[app/modules/users/repository.py](../app/modules/users/repository.py)**: Mengimplementasikan `UserRepository.get_by_login_identifier()` untuk pencarian akun non-deleted (`deleted_at IS NULL`) berdasarkan `email` atau `nomor_induk` (*case-insensitive*) beserta eager-load `profil_pengurus`.
2. **[app/modules/auth/schemas.py](../app/modules/auth/schemas.py)**: Mendefinisikan `LoginRequest` (`identifier`, `password` min 6 char, `rememberMe`), `AuthUserResponse` (tanpa `kata_sandi`/secret), dan `LoginResponse`.
3. **[app/modules/auth/service.py](../app/modules/auth/service.py)**: Mengimplementasikan `AuthService.authenticate_login()` dengan *anti-enumeration timing guard* (`_DUMMY_ARGON2_HASH`), verifikasi `verify_password()` sebelum cek `status_aktif`, penolakan akun nonaktif `403 ACCOUNT_INACTIVE`, serta penerbitan JWT via `create_access_token()` (`sub`, `role`, `iat`, `exp`, `jti`).
4. **[app/modules/auth/router.py](../app/modules/auth/router.py)**, **[app/modules/auth/__init__.py](../app/modules/auth/__init__.py)**, **[app/main.py](../app/main.py)**: Mendaftarkan `POST /api/v1/auth/login` dengan rate limiter `5/minute` dan penyetelan cookie `HttpOnly; SameSite=Lax` (`dpm_ums_session`).
5. **[test/test_auth_login.py](../test/test_auth_login.py)** & **[test/test_project_foundation.py](../test/test_project_foundation.py)**: Menguji 9+ skenario wajib (login email & NIM, password salah, user tidak ditemukan, soft-deleted user, input kosong/malformed, akun nonaktif, DB down `500`, dekode JWT, rate limit `429`, dan memastikan `/me` & `/logout` belum aktif).

### Hasil Pengujian Terakhir
- `.\.venv\Scripts\python.exe -m pytest -v`: **20 passed in 2.86s** (6 test `test_auth_login.py` + 14 test fondasi, skema DB, dan seeding).
- `.\.venv\Scripts\python.exe -m alembic check`: **Lulus (`No new upgrade operations detected.`)**.

---

## Bagian 6 — Session & Identity dengan HttpOnly Cookie (`TASK AUTH-02`)

### Perubahan yang Dilakukan
1. **[app/core/config.py](../app/core/config.py)**, **`.env`**, **[.env.example](../.env.example)**:
   - Menambahkan konfigurasi berbasis environment untuk cookie (`ACCESS_COOKIE_NAME=dpm_ums_session`, `REFRESH_COOKIE_NAME=dpm_ums_refresh`, `CSRF_COOKIE_NAME=dpm_ums_csrf`, `CSRF_HEADER_NAME=X-CSRF-Token`, `ACCESS_COOKIE_PATH=/`, `REFRESH_COOKIE_PATH=/api/v1/auth`, `CSRF_COOKIE_PATH=/`, `COOKIE_DOMAIN`, `COOKIE_SAMESITE=lax`, `COOKIE_SECURE`, `REFRESH_TOKEN_EXPIRE_DAYS=7`, `REMEMBER_REFRESH_TOKEN_EXPIRE_DAYS=14`) serta helper `resolve_cookie_security()`.
2. **[app/modules/auth/models.py](../app/modules/auth/models.py)**, **[app/modules/users/models.py](../app/modules/users/models.py)**, **[app/models/__init__.py](../app/models/__init__.py)**, **[app/models/base.py](../app/models/base.py)**, **[alembic/versions/6f2a29f6135a_add_sesi_pengguna.py](../alembic/versions/6f2a29f6135a_add_sesi_pengguna.py)**:
   - Menambahkan tabel stateful `sesi_pengguna` melalui migrasi Alembic `6f2a29f6135a` (merevisi `25c9063f2f1b`) untuk menyimpan `session_id`, SHA-256 `refresh_token_hash`, `remember_me`, `expires_at`, dan `revoked_at`, serta redaksi `token_hash` pada `Base.__repr__`.
3. **[app/modules/auth/cookies.py](../app/modules/auth/cookies.py)**, **[app/modules/auth/repository.py](../app/modules/auth/repository.py)**, **[app/modules/users/repository.py](../app/modules/users/repository.py)**:
   - Mengimplementasikan `set_auth_cookies()`, `clear_auth_cookies()`, `validate_csrf_for_state_change()`, `SessionRepository` (`create_session`, `get_by_session_id`, `get_by_refresh_token_hash`, `revoke_session`), `hash_refresh_token()`, dan `UserRepository.get_by_id_with_profile()`.
4. **[app/modules/auth/schemas.py](../app/modules/auth/schemas.py)**, **[app/modules/auth/service.py](../app/modules/auth/service.py)**, **[app/modules/auth/router.py](../app/modules/auth/router.py)**:
   - Menyelaraskan `POST /api/v1/auth/login` agar mengirim token hanya lewat cookie (`dpm_ums_session`, `dpm_ums_refresh`, `dpm_ums_csrf`) dan mengembalikan `{ "user": ..., "message": "Login berhasil." }` tanpa token pada response body.
   - Mengimplementasikan `GET /api/v1/auth/me` dengan satu metode autentikasi cookie `HttpOnly` (`dpm_ums_session`), validasi JWT + sesi aktif DB + data `Pengguna` live DB (`status_aktif`, `role` terbaru, `deleted_at IS NULL`).
   - Mengimplementasikan `POST /api/v1/auth/logout` dengan proteksi CSRF (`Origin`/`Referer` + Double-Submit `X-CSRF-Token`), pencabutan sesi & refresh token DB secara idempoten, serta penghapusan ketiga cookie (`Max-Age=0`, `Expires=Thu, 01 Jan 1970 00:00:00 GMT`).
5. **[test/test_auth_login.py](../test/test_auth_login.py)**, **[test/test_auth_session.py](../test/test_auth_session.py)**, **[test/test_database_schema.py](../test/test_database_schema.py)**, **[test/test_project_foundation.py](../test/test_project_foundation.py)**:
   - Menambahkan cakupan uji end-to-end AUTH-02 dengan helper engine `NullPool` terisolasi untuk verifikasi database di samping `TestClient`.

### Hasil Pengujian Terakhir
- `.\.venv\Scripts\python.exe -m pytest -v`: **25 passed in 3.60s** (`test_auth_login.py`: 6, `test_auth_session.py`: 5, `test_database_schema.py`: 5, `test_initial_seeding.py`: 3, `test_project_foundation.py`: 6).
- `.\.venv\Scripts\python.exe -m alembic check`: **Lulus (`No new upgrade operations detected.`)**.

---

## Bagian 7 — Authorization RBAC & Permission (`TASK AUTH-03`)

### Perubahan yang Dilakukan
1. **Model Database, Policy & Migrasi RBAC**:
   - **[app/modules/rbac/models.py](../app/modules/rbac/models.py)**, **[app/modules/users/models.py](../app/modules/users/models.py)**, **[app/models/__init__.py](../app/models/__init__.py)**: Menambahkan model `Role` (`roles`), `Permission` (`permissions`), dan `RolePermission` (`role_permissions`) beserta relasi ORM `Pengguna.rbac_role` terikat ke `pengguna.peran`.
   - **[alembic/versions/59f289631b3a_add_rbac_tables.py](../alembic/versions/59f289631b3a_add_rbac_tables.py)**: Migrasi non-destruktif yang membuat ketiga tabel RBAC serta menanamkan 3 role kanonik (`koordinator`, `anggota`, `mahasiswa`), 12 permission, dan 15 mapping awal secara aman (lulus round-trip `upgrade` → `downgrade` → `upgrade` → `alembic check`).
   - **[app/modules/rbac/constants.py](../app/modules/rbac/constants.py)**, **[app/modules/rbac/policies.py](../app/modules/rbac/policies.py)**, **[app/models/seed.py](../app/models/seed.py)**: Mendefinisikan katalog `PermissionCode` (menandai `user.manage` tanpa grant default serta menandai ketiadaan dasar `Ketua DPM`/`Sekretaris Jenderal DPM` di perencanaan) dan `seed_rbac_policies()` yang idempoten.
2. **Repository, Service & Dependencies RBAC**:
   - **[app/modules/rbac/repository.py](../app/modules/rbac/repository.py)** & **[app/modules/rbac/service.py](../app/modules/rbac/service.py)**: Mengimplementasikan `RbacRepository.get_active_role_permissions()` dan `RbacService` (`AuthorizationContext`, `resolve_context`, `ensure_permissions`, `ensure_roles`, serta `ensure_case_access` untuk *object-level ownership*) dengan prinsip *fail-closed*, *least privilege*, serta mengabaikan klaim JWT/payload request.
   - **[app/modules/rbac/dependencies.py](../app/modules/rbac/dependencies.py)** & **[app/modules/rbac/__init__.py](../app/modules/rbac/__init__.py)**: Menyediakan FastAPI dependency `require_permissions()`, `require_any_permission()`, `require_roles()`, dan `Authorization`.
3. **Pemisahan Lapisan Authentication vs Authorization**:
   - **[app/modules/auth/dependencies.py](../app/modules/auth/dependencies.py)**, **[app/modules/auth/service.py](../app/modules/auth/service.py)**, **[app/modules/auth/router.py](../app/modules/auth/router.py)**, **[app/modules/auth/__init__.py](../app/modules/auth/__init__.py)**: Mengekstrak `get_current_user` (`CurrentUser`) untuk autentikasi cookie & pengikatan `user_id_ctx`, serta mengintegrasikannya pada `GET /api/v1/auth/me` tanpa mengubah kontrak AUTH-02.
4. **Pengujian Otomatis RBAC**:
   - **[test/test_database_schema.py](../test/test_database_schema.py)**, **[test/test_initial_seeding.py](../test/test_initial_seeding.py)**, dan **[test/test_rbac_authorization.py](../test/test_rbac_authorization.py)**: Memperbarui daftar 19 tabel ORM, memverifikasi idempotensi seeding RBAC, serta menguji seluruh 9 skenario wajib RBAC/Authorization (`401`, matriks izin, `403`, role tak dikenal/nonaktif *fail-closed*, anti-*privilege escalation*, mutasi live DB, akun nonaktif, akses publik, dan redaksi error).

### Hasil Pengujian Terakhir
- `.\.venv\Scripts\python.exe -m alembic check`: **Lulus (`No new upgrade operations detected.`)**.
- `.\.venv\Scripts\python.exe -m app.models.seed` (eksekusi ke-1 & ke-2): **Idempoten penuh (`created=0` pada semua entitas; `categories_skipped=6, users_skipped=3, profiles_skipped=2, roles_skipped=3, permissions_skipped=12, role_permissions_skipped=15`)**.
- `.\.venv\Scripts\python.exe -m pytest -v`: **31 passed in 5.86s** (`test_auth_login.py`: 6, `test_auth_session.py`: 5, `test_database_schema.py`: 5, `test_initial_seeding.py`: 3, `test_project_foundation.py`: 6, `test_rbac_authorization.py`: 6).

---

## Bagian 8 — User Management (`TASK AUTH-04`)

### Perubahan yang Dilakukan
1. **Skema Database, Migrasi & Pencabutan Sesi Massal**:
   - **[app/modules/users/models.py](../app/modules/users/models.py)** & **[alembic/versions/6532c4c898fc_unique_pengguna_nomor_induk.py](../alembic/versions/6532c4c898fc_unique_pengguna_nomor_induk.py)**: Menambahkan `UniqueConstraint("nomor_induk", name="uq_pengguna_nomor_induk")` pada `pengguna` (lolos round-trip `upgrade` → `downgrade` → `upgrade` → `alembic check`) serta mengekstrak `ROLE_LABELS` bersama agar tidak duplikat dengan `AuthService`.
   - **[app/modules/auth/repository.py](../app/modules/auth/repository.py)** & **[app/modules/auth/cookies.py](../app/modules/auth/cookies.py)**: Menambahkan `SessionRepository.revoke_all_for_user()` untuk mencabut seluruh sesi & refresh token aktif pada `sesi_pengguna` saat akun dinonaktifkan atau rolenya diubah, serta dependency `require_csrf()` untuk proteksi mutasi cookie-authenticated.
   - Memperbaiki circular import antar-paket dengan lazy export PEP 562 (`__getattr__`) di [app/modules/auth/__init__.py](../app/modules/auth/__init__.py), [app/modules/rbac/__init__.py](../app/modules/rbac/__init__.py), dan [app/modules/users/__init__.py](../app/modules/users/__init__.py).
2. **Modul User Management (`/api/v1/users*`)**:
   - **[app/modules/users/schemas.py](../app/modules/users/schemas.py)**: Skema strict (`ConfigDict(extra="forbid")`), validasi email, NIM, dan kekuatan kata sandi (`CreateUserRequest`, `UpdateUserProfileRequest` memblokir `password`/`role`/`status_aktif`/`permissions`, `UpdateUserRoleRequest`, `UpdateUserStatusRequest`, `UserListResponse`, `UserDetailResponse`, `UserMutationResponse`).
   - **[app/modules/users/repository.py](../app/modules/users/repository.py)**: Menambahkan `list_users()` (pagination + search `nama`/`email`/`nomor_induk` + filter `role`/`status` + ordering deterministik `id.asc()`), `exists_by_email()`, `exists_by_nomor_induk()`, dan `count_active_users_with_permission()`.
   - **[app/modules/users/service.py](../app/modules/users/service.py)**: `UserManagementService` menegakkan hash Argon2id, pengecekan duplikat email/NIM (`409`), validasi role DB aktif (`404 ROLE_NOT_FOUND`), pencegahan *role escalation* (`403 FORBIDDEN_ROLE_ESCALATION`), *anti-self-lockout* (`CANNOT_DEACTIVATE_SELF`, `CANNOT_DEMOTE_SELF`, `LAST_ADMIN_PROTECTED`), revokasi semua sesi saat deaktivasi & perubahan role, serta pencatatan ke structured security JSON logger.
   - **[app/modules/users/router.py](../app/modules/users/router.py)** & **[app/main.py](../app/main.py)**: Mendaftarkan `GET /api/v1/users`, `GET /api/v1/users/{user_id}`, `POST /api/v1/users`, `PATCH /api/v1/users/{user_id}`, `PUT /api/v1/users/{user_id}/role`, dan `PATCH /api/v1/users/{user_id}/status` dengan `require_permissions(PermissionCode.USER_MANAGE)` dan `require_csrf` (`user.manage` tetap 0 grant default sesuai keputusan Opsi 2).
3. **Pengujian Otomatis**:
   - **[test/test_user_management.py](../test/test_user_management.py)**: Menguji 5 grup skenario komprehensif (list/pagination/search/filter/detail, create Argon2id & unique constraint DB & proteksi update profil, ubah role & anti-eskalasi & revokasi sesi, deaktivasi/reaktivasi & blokir login akun nonaktif & anti-self-deactivation, serta `401`/`403` tanpa `user.manage`/CSRF/forged JWT/DB `500`/endpoint publik).

### Hasil Pengujian Terakhir
- `.\.venv\Scripts\python.exe -m alembic check`: **Lulus (`No new upgrade operations detected.`)** pada revisi `6532c4c898fc`.
- `.\.venv\Scripts\python.exe -m pytest -v`: **36 passed, 0 failed in 7.61s** (`test_auth_login.py`: 6, `test_auth_session.py`: 5, `test_database_schema.py`: 5, `test_initial_seeding.py`: 3, `test_project_foundation.py`: 6, `test_rbac_authorization.py`: 6, `test_user_management.py`: 5).

---

## Bagian 9 — Integrasi Authentication Frontend dan Backend (`TASK AUTH-05`)

### Perubahan yang Dilakukan
1. **Sinkronisasi Permission RBAC pada Backend (`AuthUserResponse`)**:
   - **[app/modules/auth/schemas.py](../app/modules/auth/schemas.py)**, **[app/modules/auth/service.py](../app/modules/auth/service.py)**, **[app/modules/auth/router.py](../app/modules/auth/router.py)**: Menambahkan `permissions: List[str]` pada `AuthUserResponse` yang diambil live dari database via `RbacRepository.get_active_role_permissions()` saat `POST /api/v1/auth/login` maupun `GET /api/v1/auth/me` (mempertahankan `user.manage` tanpa grant default untuk seluruh role).
   - **[test/test_auth_login.py](../test/test_auth_login.py)** & **[test/test_auth_session.py](../test/test_auth_session.py)**: Menambahkan asersi array `permissions` per role (`koordinator` tidak punya `user.manage`, `anggota` = 3 izin, `mahasiswa` = 1 izin, dan mutasi role di DB langsung memperbarui permissions pada `/api/v1/auth/me`).
2. **Konfigurasi Environment, Direct API + BFF Proxy Fallback & Server Guard**:
   - **[.env.example](../../sistem-pengaduan-aspirasi-mahasiswa/.env.example)**, `.env.local`, dan **[src/config/env.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/config/env.ts)**: Mengarahkan `API_ENDPOINTS.auth` ke `/api/v1/auth/{login,me,logout}`, menyetel `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`, `INTERNAL_API_BASE_URL=http://127.0.0.1:8000`, serta `ENABLE_DEMO_AUTH=false` dan `NEXT_PUBLIC_ENABLE_DEMO_AUTH=false` (membiarkan endpoint prototipe `/api/dashboard/*` & `/api/public/*` tetap same-origin sampai modul terkait bermigrasi ke FastAPI).
   - **[src/features/auth/server/bffAuthProxy.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/server/bffAuthProxy.ts)**, **[src/app/api/v1/auth/login/route.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/v1/auth/login/route.ts)**, **[me/route.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/v1/auth/me/route.ts)**, **[logout/route.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/v1/auth/logout/route.ts)**: Proxy BFF same-origin yang meneruskan `Cookie`, `Origin`, `Referer`, `X-CSRF-Token`, serta seluruh header `Set-Cookie`.
   - **[src/app/api/auth/login/route.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/auth/login/route.ts)** & **[src/features/dashboard/server/authGuard.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/server/authGuard.ts)**: Menonaktifkan autentikasi simulasi lokal (`503 AUTH_PROVIDER_UNCONFIGURED`) dan menghapus ketergantungan HMAC mock sehingga `authGuard.ts` memvalidasi cookie browser langsung ke `${INTERNAL_API_BASE_URL}/api/v1/auth/me` berbasis permission.
3. **HTTP Client Terpusat, User Adapter, Permissions & AuthContext**:
   - **[src/features/auth/types.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/types.ts)** & **[src/features/auth/permissions.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/permissions.ts)**: Normalisasi `BackendAuthUser` → `User` via `mapBackendUserToFrontendUser()`, helper fail-closed (`hasPermission`, `hasAllPermissions`, `hasAnyPermission`, `canAccessDashboardPath`, `getDefaultPostLoginRoute`), tanpa hardcode grant di frontend.
   - **[src/features/auth/services/httpClient.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/services/httpClient.ts)**, **[authService.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/services/authService.ts)**, **[AuthContext.tsx](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/store/AuthContext.tsx)**, **[hooks/useAuth.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/hooks/useAuth.ts)**, **[index.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/index.ts)**: Penghapusan total `localStorage`/`demoRole`/token palsu, penyertaan `credentials: "include"` + `X-CSRF-Token` pada mutasi, timeout 15 detik, pemanggilan `GET /api/v1/auth/me` seusai `POST /api/v1/auth/login` dengan deduplikasi in-flight, pemisahan state `401` vs `403` vs `connection_error`, dan propagasi gagal logout tanpa klaim sukses palsu. *(Catatan AUTH-05G: refresh token rotation endpoint belum dibuat di backend sehingga `401` langsung membersihkan state sesi dan mengarahkan ke `/login`).*
4. **Integrasi UI Auth & Permission-Based Dashboard (Tanpa Redesign Visual)**:
   - **[src/app/(auth)/login/page.tsx](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/%28auth%29/login/page.tsx)** & **[src/features/auth/components/LoginForm.tsx](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/components/LoginForm.tsx)**: Auto-redirect pengguna yang sudah login, redirect pasca-login berbasis permission (`koordinator` → `/dashboard`, `anggota` → `/dashboard/kasus`, `mahasiswa` → `/`), penghapusan preset quick-login, proteksi double submit, dan tampilan error akurat.
   - **[src/features/auth/components/ProtectedRoute.tsx](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/components/ProtectedRoute.tsx)**, **[CoordinatorShell.tsx](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/components/CoordinatorShell.tsx)**, **[CoordinatorSidebar.tsx](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/components/CoordinatorSidebar.tsx)**, **[ConfirmActionDialog.tsx](../../sistem-pengaduan-aspirasi-mahasiswa/src/shared/components/ConfirmActionDialog.tsx)**, serta halaman **[akun](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/akun/page.tsx)**, **[panduan](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/panduan/page.tsx)**, **[aspirasi/[id]](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/aspirasi/%5Bid%5D/page.tsx)**, **[kasus](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/kasus/page.tsx)**, **[kasus/[id]](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/dashboard/kasus/%5Bid%5D/page.tsx)**, dan **[unauthorized](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/unauthorized/page.tsx)**: Menghilangkan bug `user ? ... : true` menjadi *fail-closed* berbasis permission, menambah retry UI saat `connection_error`, menjaga modal tidak ter-unmount selama proses logout, dan menampilkan error bila logout gagal.

### Hasil Pengujian Terakhir AUTH-05
- **Backend (`.\.venv\Scripts\python.exe -m pytest -v`)**: **36 passed, 0 failed in 8.59s** + `alembic check` (`No new upgrade operations detected.`).
- **Frontend Static & Unit/Contract (`test/auth-integration.test.mjs`)**:
  - `npx tsc --noEmit`: **Lulus (0 error)**.
  - `npm run lint`: **Lulus (0 error, 0 warning)**.
  - `node --test test/auth-integration.test.mjs`: **7/7 passed (3 suites, 0 failed, 0 skipped)**.
  - `npm run build`: **Lulus (`next build`, 64 static + dynamic routes terbangun bersih)**.
- **Live E2E HTTP + Headless Browser Verification** (`uvicorn` 127.0.0.1:8000 + `next start` localhost:3100 + headless Microsoft Edge CDP `verify_e2e_auth05.py`):
  - **Part A (HTTP, CORS, BFF & authGuard)**: Verifikasi preflight CORS diizinkan vs ditolak origin asing, legacy `/api/auth/login` mengembalikan `503`, `/api/v1/auth/{login,me,logout}` lewat proxy Next.js BFF meneruskan cookie HttpOnly & memblokir logout tanpa `X-CSRF-Token` (`403 CSRF_VALIDATION_FAILED`), serta `/api/dashboard/summary` lulus `200` melalui validasi session FastAPI dan langsung terkunci `401` setelah logout.
  - **Part B (Real Browser UI Flow)**: Pengalihan `/dashboard` belum login ke `/login` tanpa quick-login demo, alert `401` login salah, login `koordinator` → `/dashboard` dengan cookie `HttpOnly` terverifikasi aman (tidak muncul di `document.cookie` / nol `localStorage`), persistensi sesi setelah reload di `/dashboard/akun`, redirect balik ke `/dashboard` bila membuka `/login` saat login, logout via modal memanggil CSRF + `POST /logout` (`200`) & mengunci ulang `/dashboard`, login `anggota` → `/dashboard/kasus` (sidebar tersaring & `/dashboard/penugasan` → `/unauthorized`), serta login `mahasiswa` (`L200230118`) → `/` & `/dashboard` → `/unauthorized`.


---

## Bagian 10 — Integration Testing & Security Validation (`TASK AUTH-06`)

### Pekerjaan & Validasi yang Dilakukan
1. **Suite Integrasi & Keamanan Backend Terisolasi (`test/test_auth06_integration.py`)**:
   - Menjalankan `11` skenario pengujian integrasi penuh AUTH-06 pada database MySQL terisolasi `db_pengaduan_aspirasi_test` (migrasi Alembic `upgrade head` + seeding resmi, dengan guard penolakan keras bila `APP_ENV=production` atau DB `skripsi`, serta penghapusan DB uji di teardown).
   - Memvalidasi autentikasi email/NIM, atribut cookie dev & production (`HttpOnly`, `SameSite`, `Secure`, `Path`, `Domain`), penolakan sesi kedaluwarsa di DB meski JWT `exp` masih valid (`401 SESSION_REVOKED`), validasi hash SHA-256 refresh token & ketiadaan `/api/v1/auth/refresh`, proteksi CSRF seluruh endpoint mutasi (`/auth/logout` & `/users*` termasuk `Origin: null`), seluruh 10 kriteria RBAC 3 role + sinkronisasi mutasi DB di `/api/v1/auth/me` (`user.manage` tetap `0` grant default), `LAST_ADMIN_PROTECTED` + pencabutan **2+ sesi & refresh token bersamaan** pada perubahan role & deaktivasi, introspeksi keamanan setiap `APIRoute`, redaksi log JSON, imunnya rate limiter terhadap spoofing `X-Forwarded-For`, dan pemeriksaan kebersihan secret statis.
2. **Perbaikan Minimal Frontend + Perluasan Contract Tests (`test/auth-integration.test.mjs`)**:
   - Menonaktifkan endpoint legacy **[src/app/api/auth/logout/route.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/auth/logout/route.ts)** dengan `503 AUTH_PROVIDER_UNCONFIGURED` agar tidak dapat menghapus cookie lokal secara sepihak tanpa mencabut sesi FastAPI DB (TDD *RED→GREEN*).
   - Memperbarui **[src/features/auth/server/bffAuthProxy.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/server/bffAuthProxy.ts)** agar meneruskan header `Retry-After`, `X-RateLimit-*`, dan `X-Request-ID` dari FastAPI.
   - Menambahkan 4 *contract test* AUTH-06 untuk `authGuard.ts`, `bffAuthProxy.ts`, pensiun legacy `/api/auth/{login,logout}`, dan scan nol HMAC mock/secret statis (`11/11` passed).
3. **Live E2E HTTP + Headless Browser Verification (`verify_e2e_auth06.py`)**:
   - Dijalankan terhadap database uji terisolasi `db_pengaduan_aspirasi_e2e` + `uvicorn` (`127.0.0.1:8000`) + `next start` (`localhost:3100`) + Microsoft Edge CDP: seluruh uji CORS, BFF, `Retry-After` pada `429`, `authGuard`/BOLA `/api/dashboard/cases/[id]`, penanganan `connection_error` & pemulihan retry saat backend mati/nyala kembali, retensi error modal saat logout gagal CSRF, revokasi sesi DB mid-session, serta akses 3 peran (`koordinator`, `anggota`, `mahasiswa`) **PASSED (`exit code 0`)**.
4. **Laporan Akhir Terstruktur**:
   - Disimpan lengkap beserta matriks area, bug & perbaikan, *Security Findings* (`Medium`/`Low`/`Informational`), keterbatasan *Refresh Token Rotation*, dan kesimpulan **PASS WITH FINDINGS** di [auth06_report.md](reports/auth06-integration-security-report.md).

### Hasil Pengujian Akhir AUTH-06
- **Backend Pytest (`.\.venv\Scripts\python.exe -m pytest -v`)**: **47 passed, 0 failed in 18.02s** (`test_auth06_integration.py`: 11, ditambah 36 test AUTH-01–05) + **`alembic check`** (`No new upgrade operations detected.`).
- **Frontend (`sistem-pengaduan-aspirasi-mahasiswa`)**: `node --test test/auth-integration.test.mjs` (**11/11 passed, 4 suites, 0 failed**), `npx tsc --noEmit` (**0 error**), `npm run lint` (**0 error, 0 warning**), `npm run build` (**Lulus**, 64 routes).
- **Live E2E (`verify_e2e_auth06.py`)**: **PASSED (exit code 0)**, DB sementara dibersihkan, `user.manage grants: 0`.

---

## Bagian 11 — Refresh Token Rotation & Silent Refresh (`TASK AUTH-07` Checkpoint `AUTH07-01`)

### Perubahan yang Dilakukan
1. **Skema & Migrasi Alembic (`47c83f604605`)**:
   - **[app/modules/auth/models.py](../app/modules/auth/models.py)**, **[app/models/__init__.py](../app/models/__init__.py)**, **[app/modules/auth/__init__.py](../app/modules/auth/__init__.py)**, dan **[alembic/versions/47c83f604605_add_refresh_token_rotation_history.py](../alembic/versions/47c83f604605_add_refresh_token_rotation_history.py)**: Menambahkan kolom `token_generation`, `last_rotated_at`, dan `revoked_reason` pada `sesi_pengguna` serta tabel anak `riwayat_refresh_token` (`fk_rrt_sesi`, `uq_rrt_token_hash`, `idx_rrt_sesi_gen`) disertai backfill SQL dari `sesi_pengguna` dan `downgrade()` aman untuk MySQL InnoDB.
2. **Backend Rotation, Row Locking & Reuse Detection**:
   - **[app/modules/auth/repository.py](../app/modules/auth/repository.py)**: Memperbarui `create_session()` agar menulis baris riwayat generasi ke-1, menambahkan `get_history_and_lock_session_by_token_hash()` (urutan kunci kanonis induk `SesiPengguna` lalu `RiwayatRefreshToken` memakai `FOR UPDATE` dan `populate_existing=True`), `rotate_refresh_token()`, dan `revoke_session_family()`, serta menyinkronkan `revoke_session()` / `revoke_all_for_user()` dengan `riwayat_refresh_token`.
   - **[app/modules/auth/schemas.py](../app/modules/auth/schemas.py)**, **[app/modules/auth/service.py](../app/modules/auth/service.py)**, dan **[app/modules/auth/router.py](../app/modules/auth/router.py)**: Menambahkan `RefreshResponse`, `AuthService.refresh_access_session()`, dan endpoint `POST /api/v1/auth/refresh` dengan `validate_csrf_for_state_change(request)`, `rate_limit`, rotasi cookie dengan batas TTL sisa `sesi.expires_at` asli, serta deteksi multi-generasi reuse (`REFRESH_TOKEN_REUSE`) yang hanya mencabut token family sesi terdampak tanpa memutus sesi perangkat lain dan tanpa membocorkan token di log.
3. **Frontend BFF Route & Single-Flight Silent Refresh**:
   - **[src/config/env.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/config/env.ts)** & **[src/app/api/v1/auth/refresh/route.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/v1/auth/refresh/route.ts)**: Menambahkan endpoint `/api/v1/auth/refresh` pada frontend config dan proxy BFF Next.js.
   - **[src/features/auth/services/httpClient.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/services/httpClient.ts)** & **[src/features/auth/services/authService.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/services/authService.ts)**: Menambahkan `refreshAuthSession()` single-flight dan retry `401` satu kali secara transparan bila cookie CSRF tersedia, serta propagasi gagal bersih menuju `/login`.
4. **Pengujian Otomatis & Live E2E**:
   - **[test/test_auth07_refresh_rotation.py](../test/test_auth07_refresh_rotation.py)**, **[test/test_database_schema.py](../test/test_database_schema.py)**, **[test/test_auth06_integration.py](../test/test_auth06_integration.py)**, dan **[test/auth-integration.test.mjs](../../sistem-pengaduan-aspirasi-mahasiswa/test/auth-integration.test.mjs)**.

### Hasil Verifikasi Checkpoint `AUTH07-01`
- **Alembic Migration & Schema**: `upgrade head` → `downgrade -1` → `upgrade head` → `alembic check` (`No new upgrade operations detected.`).
- **Backend Pytest (`.\.venv\Scripts\python.exe -m pytest -v`)**: **51 passed, 0 failed, 0 skipped in 27.90s**.
- **Frontend (`sistem-pengaduan-aspirasi-mahasiswa`)**: `node --test test/auth-integration.test.mjs` (**14/14 passed, 5 suites, 0 failed**), `npx tsc --noEmit` (**0 errors**), `npm run lint` (**0 errors, 0 warnings**), `npm run build` (**Lulus**, termasuk `ƒ /api/v1/auth/refresh`).
- **Live E2E (`verify_e2e_auth07_refresh.py`)**: **PASSED (exit code 0)** untuk BFF rotation/CSRF/reuse (`Part A`) maupun silent refresh & reuse revocation browser Microsoft Edge CDP (`Part B`); seluruh DB uji sementara telah dihapus bersih.

---

## Bagian 12 — Authentication Hardening Phase 2 (`TASK AUTH-07` `AUTH07-02` – `AUTH07-05`)

### Perubahan yang Dilakukan
1. **`AUTH07-02` — Multi-Dimensional Login Rate Limiter & `RedisRateLimitStore` (`Fail-Closed 503`)**:
   - **[requirements.txt](../requirements.txt)**, **[.env.example](../.env.example)**, dan `.env`: Menambahkan dependensi `redis>=5.0.0` (terpasang `redis==8.2.0` di `.venv`), serta mengonfigurasi `REDIS_URL=redis://127.0.0.1:6379/0`, `RATE_LIMIT_LOGIN_IP=30/minute`, `RATE_LIMIT_KEY_PREFIX=dpm_ums:rl:`, `RATE_LIMIT_REDIS_TIMEOUT_SECONDS=1.5`, dan `RATE_LIMIT_FAIL_OPEN=False`.
   - **[app/core/config.py](../app/core/config.py)** & **[app/core/exceptions.py](../app/core/exceptions.py)**: Menambahkan validator normalisasi `REDIS_URL` dan exception `ServiceUnavailableException` (`HTTP 503 SERVICE_UNAVAILABLE`).
   - **[app/core/rate_limiter.py](../app/core/rate_limiter.py)**, **[app/core/__init__.py](../app/core/__init__.py)**, **[app/modules/auth/router.py](../app/modules/auth/router.py)**, dan **[app/main.py](../app/main.py)**: Mengimplementasikan `RedisRateLimitStore` berbasis skrip Lua `ZSET` atomik dengan lifecycle client per event loop, pembersihan koneksi aman saat `reset()` / `aclose()` / error untuk mendukung reconnect bersih, logging terstruktur bebas kredensial (`RATE_LIMIT_REDIS_ERROR`), serta kebijakan **fail-closed HTTP `503`** (tanpa *auto-fallback* ke `InMemorySlidingWindowStore` dan *fail-open* dilarang di `production`). Menambahkan pembatasan login 3 dimensi: `(ip, hmac(identifier))` (`5/minute`), `(ip)` (`30/minute`), dan `(hmac(identifier))` (`5/15minute`) dengan pembersihan counter setelah login `200 OK`.
2. **`AUTH07-03` — CSRF Protection Prototipe `/api/dashboard/*`**:
   - **[src/features/dashboard/server/authGuard.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/dashboard/server/authGuard.ts)**: Menambahkan `validateDashboardCsrf()` (validasi `Origin`/`Referer` + `crypto.timingSafeEqual()` antara cookie `dpm_ums_csrf` dan header `X-CSRF-Token`).
   - Memasang `validateDashboardCsrf(request)` pada seluruh 7 handler mutasi (`/api/dashboard/aspirations`, `aspirations/[id]`, `aspirations/[id]/promote`, `cases/[id]`, `cases/[id]/assign`, `audiences`, `issues`) serta memigrasikan seluruh mutasi client di 6 halaman (`/dashboard/aspirasi/[id]`, `kasus/[id]`, `live-board`, `penugasan`, `audiensi`, `bank-isu`) ke `requestJson()` melalui **[src/features/auth/index.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/features/auth/index.ts)**.
3. **`AUTH07-04` — Pensiun Legacy `/api/auth/me`**:
   - **[src/app/api/auth/me/route.ts](../../sistem-pengaduan-aspirasi-mahasiswa/src/app/api/auth/me/route.ts)**: Mengembalikan HTTP `503 AUTH_PROVIDER_UNCONFIGURED` konsisten dengan `/api/auth/login` dan `/api/auth/logout`.
4. **`AUTH07-05` — Fail-Fast Production Startup Config Validation**:
   - **[app/core/security.py](../app/core/security.py)**: Memperluas `validate_security_config()` pada `APP_ENV=production` agar menolak `SECRET_KEY` lemah/placeholder, `DEBUG=True`, `COOKIE_SECURE=False`, `COOKIE_DOMAIN` tidak valid, `CORS_ORIGINS` kosong/wildcard/non-HTTPS, `RATE_LIMIT_ENABLED=False`, `RATE_LIMIT_FAIL_OPEN=True`, serta `REDIS_URL` berskema tidak valid tanpa mengekspos rahasia.

### Hasil Verifikasi Akhir Phase 2 (`AUTH07-02` – `AUTH07-05`)
- **Backend Pytest (`.\.venv\Scripts\python.exe -m pytest -v`)**: **56 passed, 0 failed, 0 skipped in 38.48s** melawan live Redis `127.0.0.1:6379` (termasuk 5 skenario baru di **[test_auth07_hardening.py](../test/test_auth07_hardening.py)** untuk *async mock Redis* disconnect/timeout/Lua-error/reconnect/fail-open, live Redis Lua `ZSET` & port `16379` -> `503`, NAT isolation & distributed cooldown, serta validasi `production`) + **`alembic check`** (`No new upgrade operations detected.`).
- **Frontend (`sistem-pengaduan-aspirasi-mahasiswa`)**: `node --test test/auth-integration.test.mjs` (**17/17 passed, 6 suites, 0 failed**), `npx tsc --noEmit` (**0 errors**), `npm run lint` (**0 errors, 0 warnings**), `npm run build` (**Lulus**, 65 route entries termasuk seluruh API & dashboard pages).
- **Live Full-Stack E2E (`verify_e2e_auth07_phase2.py`)**: **PASSED (`exit code 0`)** bersama Redis `127.0.0.1:6379/1`, Uvicorn `:8000`, Next.js `:3100`, isolated MySQL DB `db_pengaduan_aspirasi_auth07_p2_e2e`, dan Microsoft Edge headless (`Part A` + `Part B` Form UI Audiensi CSRF + silent refresh); DB uji, kunci Redis (`DB0=0`, `DB1=0`), serta `user.manage grants: 0` terverifikasi bersih.
- **Laporan Akhir Phase 2:** [auth07_phase2_report.md](reports/auth07-phase2-hardening-report.md).
