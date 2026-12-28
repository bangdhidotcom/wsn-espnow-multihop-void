# WSN Multi-hop berbasis ESP-NOW

**Penerapan Routing Multi-hop pada WSN Berbasis ESP-NOW dengan Penanganan Void Dua Mode**

Project ini mengimplementasikan jaringan sensor nirkabel multi-hop dengan topologi 3 node (source → relay → sink) menggunakan protokol ESP-NOW, tanpa koneksi internet. Data dikirim dengan beban kecil (misalnya suhu, cahaya, atau status sederhana) melalui jalur multi-hop di lingkungan terbuka (ruang kelas 3×3 m). Fokus penerapan adalah routing multihop dengan mechanisme deteksi void dan fallback L1–L4 di tingkat aplikasi firmware.

---

## 1. Ringkasan project

Project ini membangun WSN multi-hop dari 3 node berjalan pada ESP32 dengan ESP-NOW: **Source (Node2)** mengirim data setiap 10 detik, **Relay (Node1)** menyalurkan paket ke **Sink (Gateway)**, dan Sink merekam hasil ke database lokal. Komunikasi tanpa internet, hanya menggunakan frekuensi 2,4 GHz kanal 1 melalui ESP-NOW. Ukuran paket data 17 byte (nodeId, seq, sensor, battMv, awakeMs, origin, hop, srcMs) sesuai struktur `DataPacket` di `wsn_common.h`. Topologi rantai dimastak: source – 2–4 m – relay – 2–4 m – sink. Syarat kelayakan S1–S5 (RSSI, gradient, baterai, dedup, hop) dan mesin fallback L1–L4 memastikan paket terus sampai meskipun ada void di jalur utama.

---

## 2. Opsi cara menjalankan demo

Minimal 3 opsi pengjalankan:

| Opsi | Deskripsi |
|------|-----------|
| **(a) Double‑click `Demo.bat`** | Jaluran live: otomatis mendeteksi port COM, membuka browser ke `http://127.0.0.1:8777`. Dikombosikan dari baris `python -X utf8 wsn_web.py --port auto --baud 115200`. |
| **(b) Perintah manual** | `python -X utf8 wsn_web.py --port auto --baud 115200` (atau `--port COM7` jika port sudah diketahui). Browser akan terbuka di `http://127.0.0.1:8777`. |
| **(c) `Demo_Replay.bat` / `--replay`** | Menjalankan mode replay tanpa hardware: `python -X utf8 wsn_web.py --replay wsn_log_20261227_061953.csv`. Pakai file auto-log CSV untuk diverifikasi ulang skenario. |

**Prasyarat**: Python 3, `pip install pyserial` (untuk mode serial), browser modern. Buka `http://127.0.0.1:8777` setelah server mulai. Port default web server: **8777**.

---

## 3. Link Google Drive + syarat pengujian

**Link Google Drive**: `https://drive.google.com/file/d/1HPgGf_SKT0oob8E0eba9_TDYe5_6NSP_/view` (salin persis dari `data/LINK_DRIVE.txt`).

### 3.1 Skenario uji T1–T3

| Skenario | Deskripsi | Hasil dari `ringkasan_uji.csv` |
|----------|-----------|--------------------------------|
| **T1 normal** | Rantai source→relay→sink berjalan normal, semua link RSSI ≥ −45 dBm. | PDR 94.9% (37/39 diterima), hop_avg 1.0, rssi_avg −40.4 dBm, fallback 0, L1‑L4 semua 0, void_max 0. |
| **T2 void level‑1** | Relay dimatikan, source dipindahkan dekat sink sehingga RSSI source→sink ≥ −45 dBm, fallback L1 aktif. | PDR 90.0% (18/20 diterima), hop_avg 0.0, rssi_avg −42.2 dBm, fallback 18, L1=18, L2‑L4=0, void_max 1. |
| **T3 void level‑2** | Relay aktif tetapi link lemah (hamatan/obstruksi), fallback L1 sampai L4 tanpa next-hop layak. | PDR 88.9% (96/108 diterima), hop_avg 0.89, rssi_avg −55.6 dBm, fallback 90, L1=41, L2=28, L3=8, L4=13, void_max 2. |

### 3.2 Tabel syarat kelayakan S1–S5 (dari `wsn_common.h`)

| Syarat | Ambang | Catatan |
|--------|--------|---------|
| **S1** | RSSI ≥ −45 dBm | Ambang normal; L1 longgarkan ke −46..−49 |
| **S2** | gradient | Gradient keterdekatannya ke sink |
| **S3** | baterai ≥ 3300 mV | Tegangan minimum sink (`BATT_MIN_MV`) |
| **S4** | cache dup 32 | DUP_CACHE_LEN = 32 entri dedup |
| **S5** | hop < 3 | HOP_MAX = 3, paket dibuang jika hop ≥ 3 |

### 3.3 Tangga fallback L1–L4 (ambang RSSI relay→sink)

| Level | Pita RSSI relay→sink | Aksi minimal |
|-------|----------------------|--------------|
| **Normal** | ≥ −45 | Posisi terbuka (rantai T1, dekat) |
| **L1** | −46 … −49 | Obstruksi ringan (1 badan di jalur) |
| **L2** | −50 … −53 | +½ langkah menjauh / dinding tipis |
| **L3** | −54 … −56 | Makin jauh / 2 badan |
| **L4** | ≤ −57 | Obstruksi berat (mentok ± −59) |

*Catatan: fluktuasi RSSI 3–4 dB antar level normal; catat level yang muncul pada paket yang direkam.*

### 3.4 Angka hasil uji dari `data/ringkasan_uji.csv`

```
scenario,origin,terkirim,diterima,hilang,pdr_pct,hop_avg,rssi_avg,lat_avg_ms,lat_max_ms,fallback_n,L1,L2,L3,L4,void_max_level
T1_normal,2,39,37,2,94.9,1.0,-40.4,15.5,32,0,0,0,0,0,0
T2_void_l1,2,20,18,2,90.0,0.0,-42.2,7.3,14,18,18,0,0,0,1
T3_void_l2,2,108,96,12,88.9,0.89,-55.6,14.2,23,90,41,28,8,13,2
```

- **T1_normal**: 39 dikirim, 37 diterima, 2 hilang, PDR 94.9%, hop 1, RSSI rata‑40.4 dBm, fallback 0, semua L‑level nol, void_max 0.
- **T2_void_l1**: 20 dikirim, 18 diterima, 2 hilang, PDR 90.0%, hop 0 (direct), RSSI −42.2 dBm, fallback 18 paket, L1=18, void_max 1.
- **T3_void_l2**: 108 dikirim, 96 diterima, 12 hilang, PDR 88.9%, hop 0.89, RSSI −55.6 dBm, fallback 90 paket, L1=41, L2=28, L3=8, L4=13, void_max 2. (151 paket total; angka dihitung dari seluruh `uas_wsn.db`, bukan potongan 15 paket.)

---

## 4. Cara membaca data di dashboard (wsn_web.py)

Panel‑panel di halaman utama (port 8777):

- **Tabel RSSI matriks**: Baris = node yang mendengar, kolom = node yang didengar. Zona warna: N ≥ −45 biru (lolos), L1 −46..−49 kuning, L2 −50..−53 orange, L3 −54..−56 merah, L4 ≤ −57 merah tua. Diagonal "—", kosong "?". Label format: `{rssi:>4}{zone:<3}` dengan tanda `!` jika entri usia >15 dtk.
- **STATUS uji T1/T2/T3**: Judik otomatis berdasarkan syarat R (RSSI sink), Sr (RSSI source→relay), dll. T1 = normal·hop1, T2 = void1·hop0, T3 = void2·L1‑L4·hop1. Tanda ✓/✗ menunjukkan apakah syarat terpenuhi.
- **BEACON realtime**: Umur entri < 15 dtk. Panel menampilkan daftar penasihat (reporter) per role (Sink/Relay/Source) beserta RSSI, gradient, energi, umur, mode, void level, counter dup & hop.
- **Kolom S pada tabel paket**: Kode kelayakan per paket. `✓S1-5` = lolos semua S1‑S5; `S1✗` = RSSI gagal; `void✗` = kandidat kosong; `✓L1` = fallback level 1 aktif; nilai numerik menunjukkan kode kegagalan spesifik.
- **Log level**: info, packet, ok, err — filter melalui tombol di UI.
- **Pemilih scenario DB**: Dropdown pilihan skenario (T1_normal, T2_void_l1, T3_void_l2, off, dll.). Aktifkan untuk membuka `uas_wsn.db` dan menyimpan log uji.
- **Autolog CSV**: Tombol ON/OFF menyimpan aliran serial ke `wsn_log_YYYYMMDD_HHMMSS.csv` di folder project.
- **Tombol Koneksi/Serial/BLE/Stop**: Koneksi ke port serial (DTR/RTS=False), putus, atau koneksi BLE ke sink `ESP32_WSN_Sink`. Stop menghentikan transport aktif.

### 4.1 Struktur tabel `uas_wsn.db` (packets)

| Kolom | Tipe | Deskripsi |
|-------|------|-----------|
| scenario | text | Label skenario (T1_normal, T2_void_l1, T3_void_l2, dll.) |
| seq | integer | Nomor urut paket |
| node | text | ID node pengirim (Sink/Relay/Source) |
| mode | text | normal / fallback |
| void_level | text | 0, 1, atau 2 |
| fell_step | text | L1, L2, L3, L4, atau None |
| hop | integer | Jumlah perantara |
| rssi_dbm | integer | Nilai RSSI dBm terakhir |
| latency_ms | integer | Latensi akhir‑akhiran (ms) |
| diterima | integer | Jumlah paket diterima |
| hilang | integer | Jumlah paket hilang |

Akses database: **DB Browser for SQLite** atau perintah `python tools/db_stats.py --events --csv-out data/ringkasan_uji.csv`.

### 4.2 Reproducibility

1. Clone repository ini.
2. `pip install pyserial` (untuk mode serial).
3. Flash firmware ke 3 papan melalui **Arduino IDE**: FQBN `esp32:esp32:esp32` untuk Source dan Relay; untuk **Sink_Gateway** wajib FQBN `esp32:esp32:esp32:PartitionScheme=huge_app` (cek `SKRIP_DEMO`). Partisi lain akan menyebabkan compile error atau `mode=unknown` di sink.
4. Jalankan `python -X utf8 wsn_web.py --port auto --baud 115200`.
5. Buka `http://127.0.0.1:8777` di browser.
6. Pilih skenario dari dropdown atau klik `Demo.bat` untuk jaluran lengkap.

---

*File ini dibuat untuk repo GitHub publik sebagai panduan demo. Semua angka dan opsi diambil dari file sumber project (ketentuan, skrip demo, panduan uji, data uji, dan kode firmware).*