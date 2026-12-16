# Checklist & Runbook Deployment Produksi — Backend DPM UMS

Dokumen ini menjadi acuan operasional untuk membawa backend **Sistem Manajemen Aspirasi Mahasiswa DPM UMS** (`APP_ENV=production`) ke server produksi menggunakan Docker Compose (`compose.yaml`).

---

## 1. Prasyarat Infrastruktur Produksi

1. **Server Aplikasi (Linux Ubuntu/Debian)**:
   - Terpasang `docker` dan plugin `docker compose`.
   - Clone repository di server:
     ```bash
     git clone https://github.com/zidniee/backend-sistem-pengaduan-mahasiswa.git
     cd backend-sistem-pengaduan-mahasiswa
     ```
2. **MySQL 8 Eksternal (`utf8mb4_unicode_ci`, UTC `+00:00`)**:
   - Siapkan database khusus produksi (mis. `db_pengaduan_aspirasi_prod`) — **jangan** gunakan nama berakhiran `_test`/`_pytest` atau awalan `test_db_`.
   - Pisahkan kredensial:
     - **User migrator (`dpm_prod_migrator`)**: memiliki hak DDL + DML untuk menjalankan `alembic upgrade head`.
     - **User aplikasi (`dpm_prod_app`)**: *least-privilege* DML saja (`SELECT, INSERT, UPDATE, DELETE, EXECUTE`) untuk runtime `api` dan `bootstrap_prod`.
   - *(Jika MySQL berjalan di host VPS yang sama dengan Docker, pastikan `bind-address` mengizinkan koneksi dari gateway bridge Docker dan arahkan `DB_HOST=host.docker.internal`.)*
3. **Redis Eksternal (`requirepass`, `appendonly yes`)**:
   - Wajib aktif karena `RATE_LIMIT_ENABLED=True` dan `RATE_LIMIT_FAIL_OPEN=False` pada produksi.
   - Jika Redis diakses lintas jaringan publik, wajib memakai TLS (`rediss://:...`).
4. **Cloudflare Turnstile (Live Domain)**:
   - Daftarkan domain produksi resmi di dashboard Cloudflare Turnstile dan ambil **Secret Key produksi**.
   - Dummy test key (`1x000...AA`, `2x000...AA`, `3x000...AA`) **otomatis ditolak** saat `APP_ENV=production`.
5. **Cloudflare Zero Trust Tunnel / Reverse Proxy TLS**:
   - Untuk memakai `compose.yaml --profile tunnel`, buat Named Tunnel di **Cloudflare Zero Trust -> Networks -> Tunnels**.
   - Arahkan Public Hostname (mis. `api.domain-anda.ac.id`) ke Service Type **`HTTP`** dengan URL **`api:8005`** (mengikuti `APP_PORT=8005` pada `compose.yaml`), lalu simpan tokennya ke `TUNNEL_TOKEN` pada `.env.docker`.
   - Pastikan `TRUSTED_PROXY_HEADERS=True`, `COOKIE_SECURE=True`, dan `DOCKER_API_BIND=127.0.0.1` (agar port `8005` tidak terbuka ke IP publik VPS).
6. **Artefak Machine Learning (`LinearSVC` + `TfidfVectorizer`)**:
   - File `.joblib` dan `.csv` diabaikan oleh `.gitignore`.
   - Dari mesin lokal, transfer `pipeline_aspirasi_ums.joblib` ke server sebelum `docker compose build`:
     ```powershell
     scp app\modules\classification\artifacts\model_result\pipeline_aspirasi_ums.joblib user@IP_SERVER:~/backend-sistem-pengaduan-mahasiswa/app/modules/classification/artifacts/model_result/
     ```
   - Pastikan `app/modules/classification/artifacts/manifest.json` tersedia dan `ML_VERIFY_CHECKSUMS=True`.

---

## 2. Konfigurasi `.env.docker` Produksi di Server

Salin template dan batasi hak akses berkas:

```bash
cp .env.docker.example .env.docker
chmod 600 .env.docker
```

Generate 3 secret kriptografi unik (`>= 32` karakter acak):

```bash
python3 -c "import secrets; [print(secrets.token_urlsafe(48)) for _ in range(3)]"
```

Pastikan variabel berikut sudah terisi valid di `.env.docker` (tanpa placeholder `<CHANGE_ME...>` / `<EXTERNAL_...>`):

- `DOCKER_API_BIND=127.0.0.1` dan `DOCKER_API_PORT=8005` (`APP_PORT=8005`)
- `APP_ENV=production`
- `DEBUG=False` (menonaktifkan `/docs`, `/redoc`, `/openapi.json`)
- `SECRET_KEY`, `ACCESS_CODE_HASH_SECRET`, `IP_HASH_SECRET`: 3 nilai acak berbeda hasil generate di atas.
- `CORS_ORIGINS`: origin **HTTPS** domain frontend resmi (contoh: `https://aspirasi.dpm.ums.ac.id`), dilarang `http://`, `*`, `localhost`, atau IP.
- `COOKIE_SECURE=True` (`COOKIE_DOMAIN` opsional; isi domain publik tanpa skema/port/`*`).
- `CAPTCHA_ENABLED=True` dan `CAPTCHA_SECRET_KEY=<live_turnstile_secret>`.
- `DB_HOST`, `DB_PORT`, `DB_USER` (`dpm_prod_app`), `DB_PASSWORD`, `DB_NAME` (atau `DATABASE_URL`).
- `REDIS_URL=redis://:<password>@<host>:6379/0` (atau `rediss://...`).
- `TRUSTED_PROXY_HEADERS=True` dan `TUNNEL_TOKEN=<cloudflare_tunnel_token>`.
- `MAINTENANCE_MODE=False`.

---

## 3. Deployment Awal, Migrasi & Bootstrap Data Produksi

1. **Build image produksi (`target: runtime`)**:
   ```bash
   docker compose --env-file .env.docker build api
   ```
2. **Jalankan migrasi skema Alembic** (gunakan kredensial migrator dengan hak DDL apabila `DB_USER` di `.env.docker` adalah *least-privilege* `dpm_prod_app`):
   ```bash
   docker compose --env-file .env.docker --profile migrate run --rm \
     -e DB_USER=dpm_prod_migrator \
     -e DB_PASSWORD='<password_migrator>' \
     migrate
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
3. Build image baru dan jalankan migrasi dengan user migrator:
   ```bash
   docker compose --env-file .env.docker build api
   docker compose --env-file .env.docker --profile migrate run --rm \
     -e DB_USER=dpm_prod_migrator \
     -e DB_PASSWORD='<password_migrator>' \
     migrate
   ```
4. Set kembali `MAINTENANCE_MODE=False` dan jalankan ulang:
   ```bash
   docker compose --env-file .env.docker --profile tunnel up -d
   ```

---

## 5. Verifikasi Pasca-Deploy & Backup

- **Probe Kesehatan & Keamanan Publik**:
  ```bash
  curl -s https://api.domain-anda.ac.id/health
  # Harus mengembalikan 404 (Swagger nonaktif di production):
  curl -s -o /dev/null -w "%{http_code}\n" https://api.domain-anda.ac.id/docs
  ```
  Respons `/health` harus HTTP `200` dengan `status: "healthy"`, `maintenance_mode: false`, `checks.database.status: "up"` (`timezone: "+00:00"`), `checks.redis.status: "up"`, dan `checks.ml_model.status: "ready"`.
- **Backup Berkala**:
  - **MySQL**: `mysqldump --single-transaction --routines --triggers --hex-blob <db_name> > backup_$(date +%F).sql`
  - **Volume Lampiran (`uploads_data`)**:
    ```bash
    docker run --rm -v backend-sistem-pengaduan-aspirasi-mahasiswa_uploads_data:/data:ro -v $(pwd)/backups:/backup alpine:3.21 tar czf /backup/uploads_$(date +%F).tar.gz -C /data .
    ```
