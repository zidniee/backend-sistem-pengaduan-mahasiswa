# backend-sistem-pengaduan-mahasiswa

Backend API **Sistem Manajemen Aspirasi Mahasiswa DPM UMS (Komisi I Advokasi dan Pengawasan)** berbasis FastAPI, MySQL 8 (SQLAlchemy Async + Alembic), Redis (Rate Limiting *fail-closed*), dan pipeline Machine Learning `LinearSVC` + `TfidfVectorizer`.

## Menjalankan dengan Docker

Konfigurasi Docker dipisahkan antara **Produksi** dan **Test**:

### 1. Produksi (`compose.yaml`)
```powershell
Copy-Item .env.docker.example .env.docker
# Isi kredensial MySQL eksternal, Redis eksternal, secret keamanan, dan TUNNEL_TOKEN
docker compose --env-file .env.docker --profile migrate run --rm migrate
docker compose --env-file .env.docker --profile tunnel up -d --build
```
- `docker compose --env-file .env.docker up -d --build` menjalankan API saja di port `8000`.
- `--profile tunnel` mengaktifkan Named Cloudflare Tunnel (membaca `TUNNEL_TOKEN` dari `.env.docker`).
- `--profile tunnel-quick` mengaktifkan Cloudflare Quick Tunnel (`trycloudflare.com`) tanpa token.

### 2. Test Terisolasi (`compose.test.yaml`)
```powershell
Copy-Item .env.docker.test.example .env.docker.test
docker compose -f compose.test.yaml --env-file .env.docker.test up --build --abort-on-container-exit --exit-code-from test
docker compose -f compose.test.yaml --env-file .env.docker.test down -v
```

> **Catatan Artefak ML**: File biner model (`app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib`) dan dataset (`dataset_aspirasi_ums_full.csv`) diabaikan oleh `.gitignore`; siapkan artefak pada jalur tersebut sebelum deployment produksi agar status `ml_model` bernilai `ready`.

## Dokumentasi Teknis
- Peta dokumentasi: [docs/README.md](./docs/README.md)
- Spesifikasi kontrak API: [requirement_api.md](./requirement_api.md)
