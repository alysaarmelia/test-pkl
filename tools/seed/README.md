# Seeder database

Mengisi Firestore dan Firebase Auth dengan akun uji dan data contoh agar aplikasi tidak kosong saat dicoba.

## Yang dibuat

| Data | Isi |
|---|---|
| Akun (Auth + `users` + `pins`) | 5 akun, email sudah terverifikasi, profil lengkap |
| `attendance_windows` | Hari ini sampai 6 hari ke depan (kecuali Minggu), 08:30–09:30 WITA |
| Riwayat absensi | 5 hari kerja terakhir untuk 4 karyawan (`users/{uid}/attendance` + `attendance_feed`) |
| `leave_requests` | 3 pengajuan: cuti menunggu, izin disetujui, cuti ditolak |
| `material_requests` | 2 permintaan: menunggu dan disetujui |
| `calendar_events` | 4 acara mendatang |
| `chats` | 1 percakapan Admin ↔ Budi dengan 3 pesan |
| `company_profiles` | 1 profil perusahaan |

## Akun uji

Kata sandi semua akun: `CvmDemo123!` (ubah dengan `--password`).

| Email | Divisi | Peran |
|---|---|---|
| admin@cvm.test | Head Officer | Super admin (semua peran) |
| budi@cvm.test | Project Officer | Karyawan |
| sari@cvm.test | Finance | Karyawan |
| andi@cvm.test | Purchasing and Logistik | Karyawan |
| rina@cvm.test | Administrations | Karyawan |

Domain `cvm.test` tidak bisa menerima email, jadi fitur lupa kata sandi tidak berlaku untuk akun ini.

## Cara menjalankan

1. Firebase console → Project settings → **Service accounts** → **Generate new private key**. Simpan berkasnya di folder ini sebagai `serviceAccountKey.json`. Berkas ini rahasia dan sudah di-`.gitignore`; jangan di-commit.
2. Pastikan aturan Firestore (`firestore.rules`) sudah dipublikasikan dan Email/Password aktif di Authentication.
3. Jalankan:

```bash
cd tools/seed
npm install
npm run seed      # isi data
npm run clean     # hapus semua data seed + akun uji
```

Aman dijalankan berulang: ID dokumen tetap (awalan `seed-`), jadi data diperbarui, tidak digandakan. Seeder menolak berjalan ke proyek dummy `demo-cvm`.
