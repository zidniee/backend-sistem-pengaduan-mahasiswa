# Checklist & Runbook Deployment Produksi — Backend DPM UMS

Dokumen ini menjadi acuan operasional untuk membawa backend **Sistem Manajemen Aspirasi Mahasiswa DPM UMS** (`APP_ENV=production`) ke server produksi menggunakan Docker Compose (`compose.yaml`).

---

## 1. Prasyarat Infrastruktur Produksi

1. **MySQL 8 Eksternal (`utf8mb4_unicode_ci`, UTC `+00:00`)**:
   - Siapkan database khusus produksi (mis. `db_pengaduan_aspirasi_prod`) — **jangan** gunakan nama berakhiran `_test`/`_pytest` atau awalan `test_db_`.
   - Pisahkan kredensial:
     - **User migrator**: memiliki hak DDL + DML untuk menjalankan `alembic upgrade head` dan `bootstrap_prod`.
     - **User aplikasi (`dpm_prod_app`)**: *least-privilege* DML saja (`SELECT, INSERT, UPDATE, DELETE, EXECUTE`) untuk runtime `api`.
2. **Redis Eksternal (`requirepass`, `appendonly yes`)**:
   - Wajib aktif karena `RATE_LIMIT_ENABLED=True` dan `RATE_LIMIT_FAIL_OPEN=False` pada produksi.
   - Jika Redis diakses lintas jaringan publik, wajib memakai TLS (`rediss://:...`).
3. **Cloudflare Turnstile (Live Domain)**:
   - Daftarkan domain produksi resmi di dashboard Cloudflare Turnstile dan ambil **Secret Key produksi**.
   - Dummy test key (`1x000...AA`, `2x000...AA`, `3x000...AA`) **otomatis ditolak** saat `APP_ENV=production`.
4. **Cloudflare Tunnel / Reverse Proxy TLS**:
   - Untuk memakai `compose.yaml --profile tunnel`, buat Named Tunnel di Cloudflare Zero Trust Dashboard yang mengarah ke `http://api:8000`, lalu simpan tokennya ke `TUNNEL_TOKEN` pada `.env.docker`.
   - Pastikan `TRUSTED_PROXY_HEADERS=True` dan `COOKIE_SECURE=True`.
5. **Artefak Machine Learning (`LinearSVC` + `TfidfVectorizer`)**:
   - File `.joblib` dan `.csv` diabaikan oleh `.gitignore`.
   - Sebelum menjalankan `docker compose build` di server produksi, pastikan file model terlatih sudah disalin ke:
     - `app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib`
     - `app/modules/classification/artifacts/manifest.json` (`ML_VERIFY_CHECKSUMS=True`)

---

## 2. Konfigurasi `.env.docker` Produksi

Salin template dan isi seluruh kredensial unik:

```bash
cp .env.docker.example .env.docker
```

Pastikan variabel berikut sudah terisi valid (tanpa placeholder `<CHANGE_ME...>` / `<EXTERNAL_...>`):

- `APP_ENV=production`
- `DEBUG=False` (menonaktifkan `/docs`, `/redoc`, `/openapi.json`)
- `SECRET_KEY`, `ACCESS_CODE_HASH_SECRET`, `IP_HASH_SECRET`: masing-masing minimal 32 karakter acak dan **saling berbeda**.
- `CORS_ORIGINS`: origin **HTTPS** domain frontend resmi (contoh: `https://aspirasi.dpm.ums.ac.id`), dilarang `http://`, `*`, `localhost`, atau IP.
- `COOKIE_SECURE=True` (`COOKIE_DOMAIN` opsional; isi domain publik tanpa skema/port/`*`).
- `CAPTCHA_ENABLED=True` dan `CAPTCHA_SECRET_KEY=<live_turnstile_secret>`.
- `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME` (atau `DATABASE_URL`).
- `REDIS_URL=redis://:<password>@<host>:6379/0` (atau `rediss://...`).
- `TRUSTED_PROXY_HEADERS=True` dan `TUNNEL_TOKEN=<cloudflare_tunnel_token>`.
- `MAINTENANCE_MODE=False`.

---

## 3. Deployment Awal, Migrasi & Bootstrap Data Produksi

1. **Build image produksi (`target: runtime`)**:
   ```bash
   docker compose --env-file .env.docker build api
   ```
2. **Jalankan migrasi skema Alembic** (pakai env/kredensial migrator jika dipisah):
   ```bash
   docker compose --env-file .env.docker --profile migrate run --rm migrate
   ```
   *(Migrasi otomatis menanam 4 role RBAC, 17 permission, 21 `role_permissions`, dan 13 `unit_tujuan` kanonis.)*
3. **Jalankan bootstrap data awal produksi** (menanam **9 kategori kanonis ML** secara idempoten, dan opsional membuat 1 akun awal `super_admin` atau `koordinator` tanpa akun dummy):
   ```bash
   docker compose --env-file .env.docker run --rm --no-deps \
     -e BOOTSTRAP_ADMIN_ROLE=super_admin \
     -e BOOTSTRAP_ADMIN_NAME="Administrator DPM UMS" \
     -e BOOTSTRAP_ADMIN_EMAIL="admin@dpm.ums.ac.id" \
     -e BOOTSTRAP_ADMIN_NIM="ADM000001" \
     -e BOOTSTRAP_ADMIN_PASSWORD="<StrongPasswordMin12Chars!>" \
     api python -m app.models.bootstrap_prod
   ```
   > Setelah akun awal terbuat, kosongkan variabel `BOOTSTRAP_ADMIN_*` dari riwayat shell/env. Login sebagai `super_admin` untuk membuat akun `koordinator` & `anggota` Komisi I melalui manajemen user, lalu login sebagai `koordinator` untuk mengisi master data fakultas, program studi, dan lokasi kejadian resmi UMS.
4. **Nyalakan layanan API + Cloudflare Tunnel**:
   ```bash
   docker compose --env-file .env.docker --profile tunnel up -d
   ```

---

## 4. Prosedur Update & Migrasi Aman (`MAINTENANCE_MODE`)

Saat melakukan upgrade skema database di produksi:

1. Backup database MySQL & volume `uploads_data` terlebih dahulu (lihat Bagian 5).
2. Aktifkan mode pemeliharaan sementara (`MAINTENANCE_MODE=True` di `.env.docker`), lalu restart `api` agar seluruh request `/api/v1/*` mengembalikan HTTP `503 MAINTENANCE_MODE` dengan header `Retry-After` sementara `/health` tetap responsif.
3. Build image baru dan jalankan migrasi:
   ```bash
   docker compose --env-file .env.docker build api
   docker compose --env-file .env.docker --profile migrate run --rm migrate
   ```
4. Set kembali `MAINTENANCE_MODE=False` dan jalankan ulang:
   ```bash
   docker compose --env-file .env.docker --profile tunnel up -d
   ```

---

## 5. Verifikasi Pasca-Deploy & Backup

- **Probe Kesehatan**:
  - `GET https://<api-domain>/health` harus mengembalikan HTTP `200`:
    - `status: "healthy"`
    - `maintenance_mode: false`
    - `checks.database.status: "up"` (`timezone: "+00:00"`)
    - `checks.redis.status: "up"`
    - `checks.ml_model.status: "ready"`
- **Dokumentasi Swagger Nonaktif**:
  - `GET https://<api-domain>/docs` dan `/openapi.json` harus mengembalikan `404`.
- **Backup Berkala**:
  - **MySQL**: `mysqldump --single-transaction --routines --triggers --hex-blob <db_name> > backup_$(date +%F).sql`
  - **Volume Lampiran (`uploads_data`)**:
    ```bash
    docker run --rm -v backend-sistem-pengaduan-aspirasi-mahasiswa_uploads_data:/data:ro -v $(pwd)/backups:/backup alpine:3.21 tar czf /backup/uploads_$(date +%F).tar.gz -C /data .
    ```
