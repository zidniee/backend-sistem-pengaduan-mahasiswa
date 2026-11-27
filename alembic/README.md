# Alembic Database Migrations

Direktori ini berisi konfigurasi dan skrip migrasi database MySQL untuk **Sistem Pengaduan dan Aspirasi Mahasiswa**.

## Perintah Penting Alembic

### 1. Membuat Migrasi Baru Secara Otomatis (Autogenerate dari Model SQLAlchemy)
```bash
alembic revision --autogenerate -m "keterangan_migrasi"
```

### 2. Menerapkan Migrasi ke Database MySQL
```bash
alembic upgrade head
```

### 3. Memeriksa Versi Migrasi Saat Ini di Database
```bash
alembic current
```

### 4. Melihat Riwayat Migrasi
```bash
alembic history --verbose
```

### 5. Rollback Satu Langkah Mundur
```bash
alembic downgrade -1
```

> **Catatan**: Alembic akan membaca URL koneksi basis data dari variabel lingkungan `DATABASE_URL` yang didefinisikan pada file `.env` di root direktori project.
