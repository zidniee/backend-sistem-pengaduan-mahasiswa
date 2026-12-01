# Dokumentasi Pengembangan Backend & Keamanan Autentikasi

**Sistem Manajemen Aspirasi Mahasiswa DPM UMS (Komisi I Advokasi & Pengawasan)**

Direktori `docs/` ini menghimpun seluruh catatan implementasi teknis, laporan pengujian integrasi/keamanan, dan rencana arsitektur dari fase fondasi basis data hingga penyelesaian *Authentication Hardening* (`AUTH-07`).

---

## Peta Dokumen Utama

| Dokumen | Deskripsi | Jalur |
| :--- | :--- | :--- |
| **Spesifikasi API & Kontrak Sistem** | Dokumen kontrak endpoint dan struktur payload sistem | [requirement_api.md](../requirement_api.md) |
| **Development Walkthrough (Bagian 1–12)** | Kronologi teknis lengkap dari Fondasi DB/Seeding hingga `AUTH-01` s.d. `AUTH-07` | [development-walkthrough.md](./development-walkthrough.md) |
| **Laporan `AUTH-06`** | Laporan akhir pengujian integrasi & validasi keamanan (`AUTH-01`–`AUTH-05` + BFF/CORS) | [auth06-integration-security-report.md](./reports/auth06-integration-security-report.md) |
| **Laporan Checkpoint `AUTH07-01`** | Implementasi *Refresh Token Rotation*, deteksi *reuse* multi-generasi, locking InnoDB `FOR UPDATE`, dan *silent refresh* frontend | [auth07-01-refresh-rotation-report.md](./reports/auth07-01-refresh-rotation-report.md) |
| **Laporan Hardening `AUTH-07` Phase 2** | Implementasi `AUTH07-02`–`AUTH07-05`: Rate limiter 3 dimensi + Live Redis `127.0.0.1:6379` (*fail-closed* HTTP `503`), CSRF `/api/dashboard/*`, pensiun `/api/auth/me`, dan validasi startup produksi | [auth07-phase2-hardening-report.md](./reports/auth07-phase2-hardening-report.md) |
| **Rencana Teknis `AUTH-07` Phase 2** | Desain teknis addendum integrasi Live Redis dan kebijakan *fail-closed* | [auth07-phase2-implementation-plan.md](./plans/auth07-phase2-implementation-plan.md) |

---

## Ringkasan Fase Terselesaikan

| Tahap | Fokus | Status Terverifikasi |
| :--- | :--- | :--- |
| **Fondasi & Seeding** | Skema MySQL `db_pengaduan_aspirasi` (Alembic), Argon2id, JWT, Rate Limiter, Structured JSON Logging, Seeder Idempoten | Selesai (`development-walkthrough.md` Bagian 1–3) |
| **`AUTH-01` – `AUTH-04`** | Login Cookie `HttpOnly`, Sesi Stateful DB `sesi_pengguna`, RBAC berbasis DB (`roles`, `permissions`, `role_permissions`), dan User Management `/api/v1/users*` | Selesai (`development-walkthrough.md` Bagian 5–8) |
| **`AUTH-05` & `AUTH-06`** | Integrasi Frontend Next.js (Direct + BFF proxy + `authGuard` permission-based) dan validasi keamanan komprehensif | **PASS WITH FINDINGS** ([auth06-integration-security-report.md](./reports/auth06-integration-security-report.md)) |
| **`AUTH-07` (`AUTH07-01` – `AUTH07-05`)** | Rotasi Refresh Token, *Silent Refresh* Single-Flight, Rate Limiting 3 Dimensi + Redis *Fail-Closed* `503`, CSRF `/api/dashboard/*`, Pensiun `/api/auth/me`, Validasi Konfigurasi Produksi | **PASS / VERIFIED** — **56/56** backend pytest + live Redis, `alembic check` bersih, **17/17** frontend tests, `next build`, Live Edge E2E lulus |
