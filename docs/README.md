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
| **Stage D (Staging & E2E Lintas Proses)** | Isolasi `ENV_FILE`, validasi startup `APP_ENV=staging`, MySQL `:3307` & Redis `:6380` terpisah, health check DB/Redis/ML, Same-Origin BFF `.next-staging` (`:3001` -> `:8001`), Backup/Restore, E2E + Keamanan + Simulasi Kegagalan | **PASS (Staging Lokal); BLOCKED (HTTPS/Domain Publik)** — Dokumentasi Stage D dihimpun pada repo frontend (`sistem-pengaduan-aspirasi-mahasiswa/docs/reports/stage-d-completion-report.md` & `docs/deployment/staging-*.md`) |

---

## Arsip Dokumen Teknis Lanjutan (Phase 0 – Stage 7.5 & Phase 2.2.0)

### 1. Audit (`docs/audit/`)
- [phase-0-repository-audit.md](./audit/phase-0-repository-audit.md) — Audit awal repository fondasi backend & rencana dokumentasi
- [final-audit-phase-1-1.md](./audit/final-audit-phase-1-1.md) — Audit final review dokumentasi Phase 1.1
- [phase-2-2-0-stage1-audit-report.md](./audit/phase-2-2-0-stage1-audit-report.md) — Audit implementasi aktual Tahap 1 Phase 2.2.0
- [stage7-backend-integration-audit-report.md](./audit/stage7-backend-integration-audit-report.md) — Audit pra-integrasi frontend Tahap 7
- [phase-8.2-final-integration-audit.md](./audit/phase-8.2-final-integration-audit.md) — Audit final integrasi Phase 8.2
- [phase-8.6-readiness-audit.md](./audit/phase-8.6-readiness-audit.md) — Audit read-only kesiapan integrasi Machine Learning (Phase 8.6.0)

### 2. Laporan Progres & Validasi (`docs/reports/`)
- [auth06-integration-security-report.md](./reports/auth06-integration-security-report.md)
- [auth07-01-refresh-rotation-report.md](./reports/auth07-01-refresh-rotation-report.md)
- [auth07-phase2-hardening-report.md](./reports/auth07-phase2-hardening-report.md)
- [phase-2-0-baseline-report.md](./reports/phase-2-0-baseline-report.md)
- [phase-2-0-1-stabilization-report.md](./reports/phase-2-0-1-stabilization-report.md)
- [phase-2-1-categories-report.md](./reports/phase-2-1-categories-report.md)
- [phase-2-2-0-stage2-docs-report.md](./reports/phase-2-2-0-stage2-docs-report.md)
- [phase-8.6.1-8.6.3-completion-report.md](./reports/phase-8.6.1-8.6.3-completion-report.md) — Laporan penyelesaian Phase 8.6.1–8.6.3 (Dataset Governance, Evaluasi Out-of-Sample 3 Target, Manifest & Keamanan Artifact ML)
- [phase-8.6.4-8.6.6-completion-report.md](./reports/phase-8.6.4-8.6.6-completion-report.md) — Laporan penyelesaian Phase 8.6.4–8.6.6 (Backend ML Readiness & Summary API, Frontend ML Overview & HITL, Regresi & Integrasi E2E)

### 3. Implementasi & Kesiapan Integrasi (`docs/implementation/`)
- [phase-8.2-audit.md](./implementation/phase-8.2-audit.md)
- [phase-8.2-plan.md](./implementation/phase-8.2-plan.md)
- [phase-8.3-readiness-audit.md](./implementation/phase-8.3-readiness-audit.md)
- [phase-8.3-progress.md](./implementation/phase-8.3-progress.md)

### 4. Rencana Implementasi (`docs/plans/`)
- [auth07-phase2-implementation-plan.md](./plans/auth07-phase2-implementation-plan.md)
- [phase-1-documentation-plan.md](./plans/phase-1-documentation-plan.md)
- [phase-1-1-refinement-plan.md](./plans/phase-1-1-refinement-plan.md)
- [phase-2-0-1-stabilization-plan.md](./plans/phase-2-0-1-stabilization-plan.md)
- [phase-2-1-categories-plan.md](./plans/phase-2-1-categories-plan.md)
- [phase-2-2-public-aspirations-plan.md](./plans/phase-2-2-public-aspirations-plan.md)
- [phase-2-2-0-business-rules-plan.md](./plans/phase-2-2-0-business-rules-plan.md)
- [phase-2-2-0-stage3-plan.md](./plans/phase-2-2-0-stage3-plan.md)
- [advocacy-stage3-6-plan.md](./plans/advocacy-stage3-6-plan.md)
- [stage7-backend-integration-audit-plan.md](./plans/stage7-backend-integration-audit-plan.md)
- [stage7-remediation-plan.md](./plans/stage7-remediation-plan.md)
- [learning_proposal.md](./plans/learning_proposal.md)
- [learn-web-backend-rewrite-plan.md](./plans/learn-web-backend-rewrite-plan.md)
