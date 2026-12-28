# RENCANA DEMO — Selasa, 29 Desember 2026, 11.00 WIB
> Dibuat: 26 Des 2026. Dokumen kerja TUNGGAL untuk persiapan demo.
> Status: PERENCANAAN — eksekusi menunggu perintah.

---

## 1. KEPUTUSAN DISKUSI 26-12-2026

### K1 — T4 (kontrol relay mati → PDR 0%) DIBUANG
- Alasan: **kontradiktif** dengan klaim utama "fallback over-power".
  - Kalau fallback selalu tembus → T4 tidak pernah 0%.
  - Kalau dipaksa 0% via jarak/halangan → justru membuktikan fallback TIDAK over-power.
- Bukti "data lewat perantara" diambil alih oleh **T2 gabungan** (K2) + bukti T1
  (`hop=1`, log relay `FORWARD -> SINK`).
- Data T4 lama di `uas_wsn.db` **TIDAK dihapus** (riwayat) — dikeluarkan dari
  narasi, grafik PPT/dokumen, dan ringkasan.

### K2 — T2 menjadi T2 GABUNGAN (void level-1 + kontrol kebijakan multi-hop)
- **Aksi:** matikan daya RELAY (tata letak T1, source & sink menyala).
- **Alur sesuai kode:** scan → tinggal sink → mode normal tak punya kandidat
  non-sink → VOID LEVEL 1 → L1 (−45 dBm, sink diizinkan) → `-> SINK` → paket sampai.
- **5 bukti:**
  1. log `[SOURCE] VOID level 1 terdeteksi`
  2. CSV: `void_level=1, mode=fallback, fell_step=1`
  3. log `FALLBACK L1: ambang -75 dBm -> SINK`
  4. **nol paket `mode=normal`** meski jalur langsung tersedia
  5. PDR pulih (tinggi)
- **Klaim final:**
  > Saat relay dimatikan, source mendeteksi void level-1 — tidak ada node
  > terdekat yang layak. Mode normal tidak mengirim satu paket pun langsung ke
  > sink, membuktikan jalur normal wajib melewati node perantara. Fallback L1
  > aktif dengan ambang longgar dan menyelamatkan paket langsung ke sink —
  > membuktikan pemulihan bekerja ketika node terdekat tak terdeteksi.

### K3 — Syarat teknis T2 (ditentukan hasil kalibrasi A1; diselaraskan firmware final)
- RSSI beacon sink di posisi source:
  - **≥ −45 dBm** → cukup matikan relay (tanpa geser apa pun) → pemulihan L1.
  - **< −45 dBm** → matikan relay + geser source mendekati sink (target ≥ −45).
- Jika tetap di bawah −49 → pemulihan turun ke L2/L3/L4 (`fell_step` 2–4) — tidak fatal,
  tapi narasi jadi "L2/L3/L4" bukan "L1".
- Kode terverifikasi 26-12: sink `battMv=0` → **lolos S3 otomatis**
  (`Sink_Gateway.ino:186` + `wsn_common.cpp:139`); loop L1 TIDAK mengecualikan sink.

### K4 — Varian T2 lama TETAP VALID sebagai data
- T2 lama (relay dijauhkan → pulih via relay di ambang longgar −75/−80):
  46 void level-1 + fb L1×15 sudah di db → dikutip sebagai bukti
  "longgarkan ambang", TIDAK perlu diulang kecuali sempat.

### K5 — T1 & T3 tidak berubah.

---

## 2. SKENARIO FINAL

| ID | Aksi | Ekspektasi bukti |
|---|---|---|
| **T1** normal | Rantai source—relay—sink, 2–4 m, ±3 menit | `mode=normal, void=0, hop=1`; PDR 100%; log relay `FORWARD -> SINK` |
| **T2 gabungan** | **Relay OFF** (+ geser source bila kalibrasi minta) | `void_level=1, fell_step=L1`; log `FALLBACK L1 -> SINK`; **0 paket mode=normal**; PDR pulih |
| **T3** void L2 | Relay ON kembali; hambat relay→sink (jarak/toples) | `void_level=2`; log relay `VOID level 2`; fallback s/d L4; sebagian paket selamat |
| **T0-K** kalibrasi | Ukur 1 m / 2 m / 3 m / non-LOS | Tabel dBm ↔ meter (A & n), konversi ambang −70/−75/−80 |

**Urutan demo (usulan):** T1 → T2 gabungan → T3 → tutup: kalibrasi + database + Drive.
**Pengaman:** skenario gagal terpicu → langsung lanjut berikutnya; bukti utama sudah
tercatat di db dari uji sebelumnya.

---

## 3. PEKERJAAN (belum dikerjakan)

### A4 — failCode + tabel tetangga realtime (disetujui 26-12, "Opsi B") — lihat §6

### A1 — Kalibrasi RSSI (prioritas, kerjakan lebih dulu)
- `RSSI(d) = A − 10·n·log10(d)`; ukur A (1 m) + 2 m + 3 m + non-LOS.
- Hitung n → konversi −70/−75/−80 dBm → meter → paragraf "Kalibrasi lingkungan uji".
- Sekaligus menentukan varian T2 (K3) dan posisi T3.

### A2 — Uji ulang T1/T2/T3 → db
- Scenario baru: `T2_void1_relayoff` (dan `T1_*`, `T3_*` bila ulang).
- Tambah run → target tiap skenario ≥3× (rata-rata ± deviasi).
- **Data lama 81 paket jangan dihapus.**

### A3 — Revisi dokumen & PPT (`build_v2.py`, `buat_ppt.py`, `PANDUAN_UJI.md`)
- **(a)** Sketsa **tabel tetangga** (Node | RSSI EMA | Gradient | Energi | Terakhir
  terlihat + catatan aging 30 dtk, EMA) → dokumen (dekat panel LEVEL 2) + PPT slide 4.
- **(b)** Pisah kotak **S4 / S5** → PPT `slide_alur()` (dokumen sudah terpisah — cek ulang).
- **(c)** Paragraf **kalibrasi** + tabel dBm↔meter → dokumen + PPT slide 6.
- **(d)** **HAPUS T4**: PPT slide 5 (kartu "Kontrol: relay mati → 0%"), slide 6
  (bar T4, legenda "T4 = kontrol", paragraf ringkasan); dokumen (grafik PDR, tabel
  ringkasan, paragraf T4) → ganti klaim **T2 gabungan** (K2).
- **(e)** `PANDUAN_UJI.md`: hapus T4, tulis ulang T2 (aksi relay OFF + 5 bukti + syarat K3).
- Rebuild: PDF (`convert_pdf.ps1` + `_audit_dinamis.py` → overlap0) dan
  PPT (`buat_ppt.py` + cek morph COM EntryEffect=3954).

### B — Persiapan demo
- **B2** Skrip urutan demo / runbook (langkah, kalimat pembuka, troubleshooting).
- **B3** Rehearsal 2× (28 Des) + screenshot monitor sebagai bukti cetak.
- **B4** Cek konsistensi angka db ↔ dokumen ↔ PPT; upload Drive file terbaru.
- **B5** Lembar latihan tanya-jawab dosen (opsional).

---

## 4. JADWAL

| Tanggal | Fokus |
|---|---|
| Sabtu 26 (hari ini) | Diskusi selesai → eksekusi A1 kalibrasi bila diperintahkan |
| Minggu 27 | A2 uji ulang (T1/T2gab/T3) → db; A3 revisi dokumen+PPT |
| Senin 28 | B1 tambah run; B2 runbook; B3 rehearsal 2× |
| Selasa 29 pagi | B4 cek konsistensi akhir; siapkan alat, baterai, kabel |
| **Selasa 29, 11.00 WIB** | **DEMO** |

---

## 5. PENGINGAT TEKNIS
- PPT: Georgia, transisi Morph (namespace **p159**, verifikasi COM EntryEffect=3954).
- Dokumen: Segoe UI; audit `_audit_dinamis.py` harus overlap 0 / tanpa HILANG.
- Kata "praktikum" & "Kelompok 3" dilarang di dokumen.
- Sink selalu COM7; source/relay lepas baterai saat uji (port COM hilang = normal).
- Sumber edit: `dokumen/build_v2.py` (dokumen), `dokumen/buat_ppt.py` (PPT),
  `UAS/PANDUAN_UJI.md` (uji), `UAS/kerjaan-besok-21-12-2026.md` (riwayat rencana lama).

---

## 6. SPESIFIKASI A4 — failCode (S1–S5) + TABEL TETANGGA REALTIME
> Disetujui user 26-12-2026: **Opsi B** — monitor harus LENGKAP & REALTIME:
> (1) status S1–S5 per paket, (2) RSSI lengkap tiap device disertai status,
> (3) tabel tetangga realtime dari masing-masing device (source, relay, sink).
> Aturan: **ADDITIVE SAJA** — tidak mengubah logika routing/ambang/fallback.
> Data lama di `uas_wsn.db` tidak disentuh.

### 6.1 failCode — kolom CSV baru `fail_code` (di BELAKANG, kompatibel)
- `StatusPacket.reserved` → **`failCode`** (1 byte; ukuran struct tetap 8 → `PKT_STATUS_LEN` tetap 8, penerima lama tidak rusak).
- Nilai (desimal di CSV):
  | Nilai | Arti |
  |---|---|
  | `0` | LOLOS semua syarat (S1..S5) saat evaluasi pengirim |
  | `1` | S1 gagal — RSSI < ambang |
  | `2` | S2 gagal — gradient >= kirim |
  | `3` | S3 gagal — energi < 3300 mV |
  | `4` | S4 gagal — duplikat (origin,seq) |
  | `5` | S5 gagal — hop >= HOP_MAX |
  | `254` | void — tidak ada kandidat dievaluasi (tabel tetangga kosong/tak ada yang layak) |
  | `255` | tidak berlaku / tidak diketahui (default lama) |
- `evaluateCandidate()` (wsn_common.cpp): tambah parameter out `uint8_t *failCode` diisi di tiap cabang return. **4 salinan wsn_common.h/.cpp wajib sinkron**: `Node2_Source/`, `Node1_Relay/`, `Sink_Gateway/`, induk `firmware/`.
- Node pengirim (source/relay) mengisi `failCode` dari evaluasi yang menentukan pengiriman paket itu; relay meneruskan StatusPacket source apa adanya (perilaku lama).
- Sink: `fail_code` → kolom CSV **paling belakang** (setelah `hilang`), log `STATUS` ditambah `fail=%u`, BLE JSON field `fail_code`.

### 6.2 NeighborReport — paket tabel tetangga (baru)
```c
typedef struct __attribute__((packed)) {   // 12 byte
  uint8_t  nodeId;     // tetangga yang dilaporkan
  int16_t  rssi;       // EMA RSSI (dBm)
  uint8_t  gradient;
  uint16_t battMv;
  uint32_t ageMs;      // umur entri (lastSeen)
  uint8_t  mode;       // status terakhir tetangga
  uint8_t  voidLevel;
} NbrEntryRep;

typedef struct __attribute__((packed)) {   // 7 + 12*count (<=103 byte, ESP-NOW max 250)
  uint8_t  nodeId;       // pelapor (2=source, 1=relay)
  uint8_t  reportSeq;    // nomor urut laporan (naik tiap kirim)
  uint8_t  count;        // jumlah entri (0..8)
  uint8_t  reserved;
  uint16_t dupDropped;   // counter S4 kumulatif (dibuang karena duplikat)
  uint16_t hopDropped;   // counter S5 kumulatif (dibuang karena hop habis)
  NbrEntryRep entries[8];
} NeighborReportPacket;
```
- Dikirim **tiap 5 detik** oleh source & relay (sink TIDAK kirim — pandangan sink dibangun lokal).
- Tujuan: **broadcast** (selalu jalan walau void/routing lumpuh); isi payload dibaca langsung oleh penerima.
- Relay **meneruskan** laporan non-miliknya ke sink, dengan dedup lokal `(nodeId, reportSeq)` supaya tidak berulang.
- Sink dedup per `node`, simpan laporan dengan `reportSeq` terbaru.
- Counter `dupDropped`/`hopDropped` = counter lokal node saat penerima membuang paket karena S4/S5 → **S4/S5 akhirnya terlihat di monitor** (per paket memang tak pernah sampai sink, by design).
- Output sink (bukan kolom CSV — jangan ganggu parser 16/17 kolom), satu baris JSON:
  ```
  [NBR] {"node":2,"seq":5,"dup":0,"hop":0,"n":[[1,-62,1,3720,1200,0,0],...]}
  ```
  urutan entri `n`: `[nodeId, rssi, gradient, battMv, ageMs, mode, voidLevel]`.
- Pandangan **sink sendiri** (lokal, dari beacon yang didengar + RSSI recv): sink juga cetak `[NBR]` berkala dengan `"node":<ID_SINK>` dan `dup/hop=0`.

### 6.3 Monitor (`E:\wsn-praktikum\wsn_global_monitor.py`)
- Parser CSV: baca kolom ke-17 `fail_code` (toleransi baris lama tanpa kolom → `-`).
- **Kolom tabel baru "S"** (setelah Void/L), display:
  `normal+0 → ✓S1-5` | `fallback+0 → ✓L{fell}` | `1..5 → S{n}✗` | `254 → void✗` | `255/- → —`
- Parser baris `[NBR]` → **panel baru "TABEL TETANGGA (REALTIME)"**: per pelapor (SOURCE/RELAY/SINK) tabel `Node | RSSI | Grd | Batt | Umur | Mode | Void`; entri stale >15 dtk ditandai; counter `S4 dup` / `S5 hop` ditampilkan di panel.
- Panel/kartu per-device: tambahkan `fail_code` + `tx_power` ke status yang sudah tampil (RSSI sudah ada).
- Selftest monitor wajib LULUS setelah perubahan.

### 6.4 Database (`UAS\tools\wsn_db.py`)
- Tabel paket: tambah kolom `fail_code` (default `'-'`); baris lama tidak diubah.
- Tabel baru `neighbor_report(ts, reporter, seq, dup_dropped, hop_dropped, entries_json)`.

### 6.5 Build & uji
- Compile 3 sketch (core `esp32:esp32 3.3.12`); **Sink wajib FQBN `esp32:esp32:esp32:PartitionScheme=huge_app`**; source/relay default. Compile harus bersih.
- Flash & uji = user (BOOT manual per papan). Uji cepat T1 dulu: pastikan `fail_code` muncul, baris `[NBR]` muncul, panel terisi → baru lanjut A2.
- Gotcha lama: jangan `esp_now_send` dari recv callback (pakai flag/antrean ke loop).
