# PANDUAN JALUR A — Unggah Otomatis ke Google Drive (sekali setup)

> Setup hanya SEKALI (±10 menit). Setelah itu cukup:
> `python upload_drive.py --zip` → link otomatis tersimpan ke `data\LINK_DRIVE.txt`.

## Kenapa perlu ini?
Script memakai **Google Drive API** resmi (via `pydrive2`) untuk mengunggah +
membuat link share otomatis. API Google butuh **OAuth Client ID** milik Anda
(pribadi, gratis, tidak memerlukan kartu kredit / verifikasi app).

---

## LANGKAH 1 — Buat Project & OAuth Client (Google Cloud Console)

1. Buka **https://console.cloud.google.com/** → login akun Google Anda
   (pakai akun yang sama dengan Drive tujuan).

2. Di bar atas, klik **Select a project ▾ → NEW PROJECT**.
   - Nama: `wsn-uas-upload` → **CREATE** → tunggu → **OPEN**.

3. Aktifkan Drive API:
   - Menu ☰ → **APIs & Services → Library**.
   - Cari **"Google Drive API"** → klik → **ENABLE**.
   - (Selesai; tidak perlu membuat credentials key biasa.)

4. Setujui layar consent (wajib untuk OAuth pribadi):
   > CATATAN TAMPILAN BARU ("Google Auth Platform", 2026): menu kiri kini
   > Overview / **Branding** / **Audience** / **Clients** / **Data Access** /
   > Verification Center / Settings. Pemetaan ke panduan lama:
   > "OAuth consent screen" → **Branding** · **Scopes** → **Data Access** ·
   > **Test users** → **Audience** · **Credentials** → **Clients**.
   - **Branding**: App name `WSN Upload` + User support email = email Anda → **SAVE**.
   - User Type: **External** → **CREATE** (bila diminta pilih dulu).
   - **Data Access → + ADD SCOPES** → cari `drive.file` → centang
     `.../auth/drive.file` ("See, edit, create, and delete only the specific
     files your app created using Google Drive API") → **UPDATE** → **SAVE**.
   - **Audience → Test users → + ADD USERS** → masukkan **alamat email Anda** → **ADD** → **SAVE**.
   > Catatan: scope `drive.file` SAJA sudah cukup — ZIP rekaman memang dibuat
   > oleh app ini. Scope `drive` penuh JANGAN dipakai (butuh verifikasi Google).
   > Test users WAJIB — tanpa ini `--auth` gagal "Access blocked: app has not
   > completed verification". Status "Testing" cukup untuk pemakaian pribadi
   > (Verification status: not required).

5. Buat kredensial:
   - **Clients (bukan "Credentials") → + CREATE → OAuth client ID**.
   - Application type: **Desktop app** ← WAJIB pilih ini (bukan Web app).
   - Name: `wsn-desktop` → **CREATE**.
   - Klik **DOWNLOAD JSON** (file ~client_secret_xxx.json).

6. Simpan file hasil unduh:
   - **Rename** file itu jadi **`client_secret.json`**
   - Taruh di folder: **`E:\wsn-praktikum\UAS\tools\`**
   - (File ini bersifat rahasia milik Anda — jangan dibagikan/di-commit ke publik.
     Cukup dipakai lokal di laptop ini.)

---

## LANGKAH 2 — Install dependensi (sekali)

```powershell
pip install pydrive2
```

## LANGKAH 3 — Login sekali (membuat token)

```powershell
python E:\wsn-praktikum\UAS\tools\upload_drive.py --auth
```

- Browser terbuka otomatis → login → **Allow/IZINKAN** (muncul peringatan
  "Google hasn't verified this app" → klik **Advanced → Go to WSN Upload (unsafe)** —
  normal untuk app pribadi yang belum diverifikasi Google).
- Jika sukses: muncul `Token tersimpan: ...\drive_token.json`
  (file ini = sesi login Anda; jangan hapus, jangan dibagikan).

> Jika muncul error `Access blocked: app has not completed verification` →
> pastikan email Anda sudah masuk **Test users** di Langkah 4.

---

## LANGKAH 4 — Pakai setelah uji (tinggal 1 perintah)

```powershell
# setelah T1–T5 selesai & database terisi:
python E:\wsn-praktikum\UAS\tools\upload_drive.py --zip
```

Output:
- ZIP berisi `uas_wsn.db` + CSV + `README_link.txt`
- Diunggah otomatis ke folder **"UAS WSN Rekaman"** di Drive Anda
- Link tersimpan ke **`data\LINK_DRIVE.txt`** → salin ke laporan/slide demo.

---

## Troubleshooting

| Gejala | Penyebab / solusi |
|---|---|
| `Token Drive belum ada` | Langkah 3 belum jalan (`--auth`) |
| `invalid_client: Wrong origin` / redirect | Pakai file JSON tipe **Desktop app**, bukan Web |
| Browser tidak terbuka | Buka manual link yang tercetak di terminal (localhost) |
| `access_denied` / "has not completed verification" | Email Anda belum ada di **Test users** (menu **Audience**) |
| `pydrive2 belum terpasang` | `pip install pydrive2` |
| Token expired | Otomatis refresh saat `--zip`; kalau gagal → hapus `drive_token.json`, ulangi `--auth` |
| Salah Drive tujuan | Login browser saat `--auth` harus akun Drive yang diinginkan |

## Alternatif (kalau malas OAuth)
`python upload_drive.py --zip-only` → drag manual ZIP ke drive.google.com.
(Selalu bisa dipakai, tanpa setup apa pun.)
