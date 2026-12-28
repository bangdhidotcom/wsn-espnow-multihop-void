# RENCANA KERJA PROJECT UAS
## Penerapan Routing Multi-hop pada WSN Berbasis ESP-NOW dengan Penanganan Void Dua Mode

- **Mata kuliah:** Jaringan Sensor Nirkabel (WSN) — Praktikum
- **Dosen pengampu:** Dr. Diah Risqiwati, S.T., M.T.
- **Kelompok:** Jimmy Candra Prayoga (202310370311146), Hadrian Rakha Khosyi Javier (202310370311483), Bambang Adhi Nurbiyanto (202310370311484)
- **Deadlines:** Lembar judul **Kamis 17 Des 2026** · Demo **Kamis 24 Des 2026, 12.30 di kelas**
- **Dokumen ini:** panduan internal pengerjaan (bukan dokumen pengumpulan).

---

## 1. Ringkasan Project

Membangun WSN **multi-hop 3 node** berbasis ESP-NOW (tanpa internet/router/Wi-Fi/cloud):

```
Node 2 (SOURCE)  ──hop 1──▶  Node 1 (RELAY)  ──hop 2──▶  SINK  ──USB/BLE──▶  PC (monitor + database)
MAC ...:EB:40                 MAC ...:66:A0               MAC EC:E3:34:BF:77:D8
```

**Fokus penerapan: Routing** — khususnya penerapan gaya **GBR (Gradient-Based Routing)** dan penanganan **masalah void** pada GBR.

**Inti solusi yang diuji:** GBR/greedy lemah terhadap void (tidak ada tetangga yang lebih dekat ke sink → paket mentok). Solusinya adalah **mekanisme pemulihan void di lapisan aplikasi** — logika firmware node, **tanpa hardware tambahan, ESP-NOW tetap** — melalui:
1. **Deteksi void yang nyata** (beacon + tabel tetangga + syarat kelayakan), bukan pemberitahuan luar;
2. **Pemulihan bertingkat** (perluasan pencarian) saat void terdeteksi.

Diuji dalam **2 mode** × **2 level deteksi**, dengan skenario **normal** dan **void**.

---

## 2. Batasan Masalah

1. **Jumlah node terbatas: 3** (1 source, 1 relay, 1 sink) — sesuai ketentuan minimum. Konsekuensinya:
   - Void didefinisikan dan diuji **dalam skala 3 node**; pemulihan dibatasi pada kandidat yang tersedia di skala ini.
   - Tidak ada topologi alternatif/backup path selain yang bisa dibentuk dari 3 node tersebut.
2. **Void = "tidak ada next-hop yang LAYAK", bukan "tidak ada sinyal sama sekali."** Void dibangun dari kegagalan memenuhi **syarat kelayakan next-hop**, bukan dari putusnya sinyal total — agar void pasti terjadi (terkontrol) DAN pasti ada jalur pemulihan.
3. Medium nirkabel 2,4 GHz ESP-NOW, kanal WiFi tetap **channel 1**, enkripsi off, komunikasi antar-node tanpa infrastruktur.
4. Data berbeban kecil (payload ≤ 32 byte), interval kirim 10 detik.
5. Lingkungan uji: dalam ruang/kelas — bukan WSN bawah air, bukan WSN berskala luas.
6. Sumber daya: hanya 3 board ESP32 DevKit yang tersedia (tanpa board cadangan).

---

## 3. Desain Teknis

### 3.1 Peran node

| Node | Peran | Firmware | Keterangan |
|---|---|---|---|
| Node 2 | **Source** | `Node2_Source.ino` | Generate data LDR tiap 10 s, scan void level-1 sebelum kirim, kirim ke next-hop layak |
| Node 1 | **Relay** | `Node1_Relay.ino` | Terima → deteksi void level-2 → teruskan ke sink; juga bisa jadi sumber data cadangan |
| Sink | **Sink/Gateway** | `Sink_Gateway.ino` | Terima, validasi, hitung PDR/latensi/mode, output CSV + JSON BLE |

### 3.2 GBR untuk 3 node (gradient)

- Gradient = **peringkat keterdekatannya ke sink**: `Source (tinggi) → Relay (sedang) → Sink (0)`.
- Nilai gradient divalidasi/di-update dari **RSSI beacon** tiap node ke sink (bukan sekadar konfigurasi statis).
- **Aturan forwarding mode normal:** paket hanya diteruskan ke tetangga yang **lebih dekat ke sink** dari pengirim DAN memenuhi seluruh syarat kelayakan (§3.4).

### 3.3 Dua mode

| | **MODE NORMAL** (GBR greedy) | **MODE FALLBACK** (pemulihan void) |
|---|---|---|
| Aktivasi | Ada next-hop layak penuh | Void terdeteksi (tidak ada next-hop layak) |
| Aturan | Teruskan hanya ke tetangga **lebih dekat ke sink** + semua syarat lolos | **Perluasan pencarian bertingkat** (lihat 3.5) |
| Tujuan | Efisien, minim transmisi | Mempertahankan pengiriman (PDR) saat void |

### 3.4 Syarat kelayakan next-hop (syarat khusus — "relay/next-hop harus layak")

Sebuah node dianggap **layak** menjadi next-hop JIKA memenuhi SEMUA:

| # | Syarat | Implementasi | Nilai awal (bisa dikalibrasi) |
|---|---|---|---|
| S1 | **Kualitas link** | RSSI paket/beacon ≥ ambang | ≥ −70 dBm |
| S2 | **Gradient lebih baik** | Lebih dekat ke sink dari pengirim | peringkat relay < source |
| S3 | **Energi cukup** | `battMv` ≥ ambang | ≥ 3300 mV |
| S4 | **Bukan duplikat** | cache `(origin, seq)` | cache 32 entri |
| S5 | **Anti-loop** | `hop < HOP_MAX` | HOP_MAX = 3 |

> **Void terjadi** ketika source/relay mengevaluasi seluruh tetangganya dan **tidak ada satu pun yang lolos semua syarat**.

### 3.5 Pemulihan bertingkat (perluasan area pencarian) — urutan fallback

Saat void terdeteksi, dicoba berurutan (berhenti di langkah yang berhasil):

1. **L1 — Longgarkan ambang kelayakan:** turunkan ambang RSSI bertahap (−70 → −75 → −80 dBm).
2. **L2 — Naikkan daya pancar:** `esp_wifi_set_max_tx_power()` naik ke level maksimal (mutlak di sisi TX, **bukan hardware tambahan**).
3. **L3 — Jalur alternatif:** jika ada tetangga lain (termasuk sink langsung) yang lolos versi longgar, pakai.
4. **L4 — Broadcast terbatas:** broadcast ber-hop-limit (maks 1 pengulangan) sebagai usaha terakhir — **bukan flooding bebas**.

Setiap percobaan & hasilnya **dicatat ke database** (bukti mode fallback bekerja).

### 3.6 Dua level deteksi void (tanpa oracle)

| Level | Node | Kapan | Mekanisme |
|---|---|---|---|
| **Level 1** | **Source** | Sebelum kirim paket data | **Active scan:** kirim BEACON ringan → tunggu balasan (timeout 100–200 ms) → kumpulkan RSSI tetangga → evaluasi syarat S1–S5 → tidak ada yang layak = **void di source** |
| **Level 2** | **Relay** | Saat akan meneruskan paket | **Passive cache + beacon periodik:** tabel tetangga diisi dari paket yang lewat & beacon masuk (dengan aging/timeout) → evaluasi syarat → tidak ada penerus layak = **void di relay** |

### 3.7 Skenario pengujian

| # | Kondisi | Aksi fisik | Ekspektasi | Yang dibuktikan |
|---|---|---|---|---|
| T1 | **Normal** | Topologi rantai, jarak wajar | `mode=normal`, paket S→R→Sink, PDR tinggi | Multi-hop 2 hop bekerja |
| T2 | **Void level-1 (source)** | Source **dijauhkan** hingga RSSI ke relay < −70 dBm (sinyal masih ada, gagal syarat) | Deteksi void di source → fallback L1/L2 → paket tetap sampai | Deteksi + pemulihan di source |
| T3 | **Void level-2 (relay)** | Obstruksi/jarak pada jalur relay→sink sehingga relay tak punya penerus layak | Deteksi void di relay → fallback → paket sampai | Deteksi + pemulihan di relay |
| T4 | **Kontrol: relay mati** | Relay dimatikan total | Paket source **hilang** | Bukti data source **memang melalui** relay (bukan langsung) |
| T5 | **Ulangi T1–T3** | n kali (mis. 3×30 paket per kondisi) | Statistik PDR, latensi, jumlah fallback per mode | Data kuantitatif laporan/demo |

> Catatan T3: jika obstruksi tidak konsisten, fallback ke varian jarak pada jalur relay→sink.

### 3.8 Format paket (perluasan dari 11 byte UTS → 17 byte)

```
nodeId(u8) | seq(u32) | sensor(u16) | battMv(u16) | awakeMs(u16) | origin(u8) | hop(u8) | srcMs(u32)
```
- `origin` = pengirim asal (source), `hop` = jumlah perantara dilalui, `srcMs` = timestamp asal → sink hitung latensi end-to-end.
- Field tambahan di JSON sink: `mode` (normal/fallback), `void_level` (0/1/2), `rssI`, `tx_power`, `fell_step` (langkah fallback L1–L4 yang berhasil).

### 3.9 Database & monitoring

- **Sink** tetap output CSV serial + JSON BLE (kompatibel monitor lama, field bertambah).
- **`wsn_global_monitor.py`** di-update: tampil `mode`, `void_level`, hop, RSSI; tabel per jalur; auto-log CSV.
- **Database SQLite** (`uas_wsn.db`): tabel `packets(origin, seq, hop, mode, void_level, rssi, tx_power, latency_ms, ts, ...)` + tabel `events` (deteksi void, fallback step).
- **Upload ke Google Drive** → link share untuk dosen (syarat demo).

---

## 4. Struktur File / Deliverable Kode

```
E:\wsn-praktikum\UAS\
├── ketentuan.txt                  (sudah ada)
├── RENCANA_KERJA.md               (dokumen ini)
├── Node2_Source\Node2_Source.ino   (source: scan level-1, 2 mode, kirim)
├── Node1_Relay\Node1_Relay.ino     (relay: deteksi level-2, forward, fallback)
├── Sink_Gateway\Sink_Gateway.ino   (sink: terima, hitung, log mode/void)
├── tools\
│   ├── get_mac\get_mac.ino         (salinan dari UTS)
│   ├── upload_drive.py             (upload database/CSV → Google Drive)
│   └── db_stats.py                 (ringkasan statistik dari SQLite)
├── data\                           (CSV log + uas_wsn.db)
├── gambar\                         (sketsa topologi, foto, screenshot)
└── dokumen\                        (lembar judul, laporan/presentasi)
```

---

## 5. Jadwal Pengerjaan

| Tanggal | Fase | Target | Status |
|---|---|---|---|
| **16 Des (hari ini)** | **A** | **Lembar judul 1 halaman** (judul + sketsa topologi + 3 nama/NIM) → siap cetak | ✅ SELESAI (audit visual 10/10) |
| 17 Des | B0 | Modul bersama: beacon, tabel tetangga, RSSI, syarat kelayakan S1–S5 | ✅ `firmware/wsn_common.h/.cpp` (komponen bersama di tiap folder sketch) |
| 17–18 Des | B1 | `Node1_Relay.ino` + `Sink_Gateway.ino` (inti penerima/forward) | ✅ compile bersih + audit reviewer LULUS 8/10 |
| 18–19 Des | B2 | `Node2_Source.ino` (scan level-1 + 2 mode) | ✅ compile bersih + audit LULUS |
| 19–20 Des | B3 | Integrasi end-to-end: bukti T1 (S→R→Sink, 2 hop) | ✅ SELESAI — flash3 board + T1 terbukti |
| 20–21 Des | C1 | Update monitor (`mode`, `void_level`, RSSI, hop) | ✅ kolom Void/Fell/Hop/Lat + selftest LULUS |
| 21 Des | C2 | Database SQLite + `db_stats.py` + `upload_drive.py` → link Drive | ✅ teruji + **upload Drive SUKSES** (link di `data\LINK_DRIVE.txt`) |
| 21–22 Des | D | Pengujian T1–T5, ulangi ≥3×, kumpulkan CSV/bukti/screenshot | ✅ **SELESAI 19 Des** — T1×2, T2×2, T3×2, T4, T5 rekap → `ringkasan_uji.csv` |
| 23 Des | D+ | Simulasi kering: cek alur demo, siapkan skrip urutan demo, cadangan | |
| **24 Des 12.30** | **E** | **DEMO** — bukti data sampai lewat perantara + tampilan database | |

> Aturan: kalau satu fase molor, **demo (E) tidak digeser** — pangkas pengulangan T5, bukan pengujian inti T1–T4.

---

## 6. Risiko & Mitigasi

| # | Risiko | Mitigasi |
|---|---|---|
| 1 | Void terlalu ekstrem → putus total, fallback percuma | Void dikontrol via **ambang RSSI**, bukan putus sinyal; kalibrasi jarak sebelum rekam data |
| 2 | Board hanya 3, tanpa cadangan | Backup `.ino` sebelum modifikasi; hati-hati upload; get_mac disiapkan |
| 3 | MAC salah / peer tidak terdaftar | Verifikasi MAC di menit awal (MAC UTS sudah tercatat) |
| 4 | RSSI tidak konsisten di ruang kelas | Threshold longgar + pengulangan uji; catat RSSI mentah ke DB |
| 5 | TX power naik tapi pengaruhnya kecil | Uji jarak A/B (daya rendah vs maks) sebelum T2; kalau perlu kombinasikan dengan ambang |
| 6 | Monitor lama error karena format paket baru | Sink pertahankan kolom CSV lama, tambah kolom baru di ujung |
| 7 | Waktu habis untuk fitur tambahan | Urutan prioritas: T1 (wajib) → T2 → T4 → T3 → T5. T4 = bukti inti "lewat perantara" |

---

## 7. Checklist Kelengkapan Ketentuan

- [ ] Multi-hop, source → **minimal 1 perantara** → sink (3 node) ✔ terpenuhi desain
- [ ] Satu fokus penerapan: **Routing (GBR + void handling)** — ada penjelasan "mengapa & bagaimana"
- [ ] Tanpa internet: ESP-NOW kanal 1, murni antar-node ✔
- [ ] Data berbeban kecil: paket 17 byte, LDR ✔
- [ ] Lembar judul tercetak **17 Des** (judul + sketsa + nama/NIM)
- [ ] Demo **24 Des 12.30**: data sampai ke sink lewat perantara
- [ ] **Link Google Drive** berisi database hasil rekaman
