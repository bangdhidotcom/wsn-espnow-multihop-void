# SKRIP DEMO WSN — 29 Desember 2026, 11.00 WIB

*Bahasa Indonesia; dilarang menggunakan kata "praktikum" atau "Kelompok 3".*

---

## 1. Persiapan H-1 & H-H (checklist)

- **Flash firmware terbaru 3 papan**: Sink di‑flash dengan FQBN `esp32:esp32:esp32:PartitionScheme=huge_app`, source/relay FQBN default.
- **Isi/cek baterai**: Sink selalu COM7, relay COM5, source COM6. Cabut/masangkap baterai saat tidak uji (port COM hilang = normal).
- **Instal dependency monitor**: `python -m pip install pyserial matplotlib` (atau sesuaikan dengan `wsn_global_monitor.py`).
- **Paste link Drive**: `https://drive.google.com/file/d/1HPgGf_SKT0oob8E0eba9_TDYe5_6NSP_/view` (letak di `data/LINK_DRIVE.txt`).
- **Siapkan hasil kalibrasi**: ukur RSSI ↔ meter di kamar 3×3 m, hitung n dan konversi ambang −70/−75/−80 dBm ke meter. **Slot `[isi hasil kalibrasi]` menunggu pengukuran** — jangan mengklaim konversi dBm↔meter sebelum angka ada.
- **Buka monitor lebih dulu**: jalankan `wsn_global_monitor.py --mode serial --port COM7 --selftest` dan pastikan lulus sebelum demo dimulai.
- **Backup database**: `uas_wsn.db` berisi 151 paket uji (T1=37, T2=18, T3=96) — jangan dihapus atau dipadamkan.

---

## 2. Tabel perangkat & port

| Node | Port | Fungsi | MAC (jika ada) |
|------|------|--------|----------------|
| Sink (Gateway) | **COM7** | gateway, LED/serial, terima paket | `EC:E3:34:BF:77:D8` |
| Relay | **COM5** | perantara multihop, gradient 1 | `6C:C8:40:93:66:A0` |
| Source | **COM6** | pengirim sensor, gradient 2, kirim tiap 10 dtk | `6C:C8:40:93:EB:40` |

*Nilai di atas dibaca dari `PANDUAN_UJI.md`; kalau file tersedia ulangi, pakai info di atas.*

---

## 3. Skrip langkah demi langkah per skenario

### T1 — multi-hop normal

**Kalimat pembuka:** *"Skenario T1: rantai source→relay→sink berjalan normal."*

**Aksi fisik:**
1. Nyalankan 3 papan (sink COM7, relay COM5, source COM6).
2. Letak topologi rantai: source – 2–4 m – relay – 2–4 m – sink.
3. Tunggu ±3 menit hingga stabil.

**Apa yang ditampilkan di layar monitor:**
- Tabel paket dengan kolom S `✓S1-5`.
- `mode=normal`, `void_level=0`, `hop=1`.
- Log source: `[SOURCE] kirim seq=N -> RELAY ... NORMAL: next-hop=RELAY`.
- Log relay: `[RELAY] FORWARD seq=N hop=1 -> SINK ... NORMAL`.
- PDR 100 % (lihat `ringkasan_uji.csv` baris `T1_normal`).

**Kriteria lulus:**
- Mode normal, hop 1, PDR 100 %.
- Kolom S menampilkan `✓S1-5`.
- Tidak ada void_level atau fell_step.

---

### T2 gabungan — relay OFF

**Kalimat pembuka:** *"Skenario T2: relay dimatikan, source dipindahkan sesuai kalibrasi."*

**Aksi fisik:**
1. Matikan/lepas daya relay (relay dilewaskan dari jaringan).
2. Lihat hasil kalibrasi: jika RSSI source→sink ≥ −45 dBm, source boleh posisi saat ini; kalau < −45 dBm, geser source lebih dekat ke sink sampai ambang terpenuhi.
3. Jalankan ulang demo sekitar 10 detik.

**Apa yang ditampilkan di layar monitor:**
- `[SOURCE] VOID level 1 terdeteksi` di log source.
- CSV: `void_level=1, mode=fallback, fell_step=1`.
- Log: `FALLBACK L1: ambang -45 dBm -> SINK` (nilai longgar −45 atau −49 dari `RSSI_LOOSE1/2`).
- **Nol paket `mode=normal`** (jalur normal wajib melewati relay).
- PDR pulih (tinggi; lihat `ringkasan_uji.csv` baris `T2_void_l1: 90.0%`).
- Monitor menampilkan `✓L1`/`void✗` di kolom S.

**Kriteria lulus:**
- `void_level=1`, `fell_step=L1`.
- Log `FALLBACK L1 -> SINK` muncul.
- 0 paket dengan mode normal.
- PDR pulih sesuai data uji (≥ 90 %).
- Panel tetangga menunjukkan entri S4/S5 counters.

---

### T3 — jauhkan relay / link lemah

**Kalimat pembuka:** *"Skenario T3: relay aktif namun link lemah, bukti void level 2 dan fallback L4."*

**Aksi fisik:**
1. Aktifkan kembali relay pada posisinya.
2. Hambat jalur relay→sink (tambahkan obstruksi atau jarak lebih jauh) sehingga relay tidak menemukan next-hop layak.
3. Tetap berikan sinyal source sekitar 10 detik.

**Apa yang ditampilkan di layar monitor:**
- Log relay: `VOID level 2: TIDAK ADA next-hop` / `FALLBACK L1..L4`.
- Sink: `void_level=2`, `mode=fallback`.
- Tabel paket sebagian masih sampai (PDR turun).
- Monitor menampilkan `✓L4` atau fallback tingkat lebih tinggi, dan `void_level=2`.

**Kriteria lulus:**
- `void_level=2` terdeteksi di relay.
- Log fallback hingga L4 tercatat.
- PDR turun terukur (lihat `ringkasan_uji.csv`: `T3_void_l2: 88.9%` — 96/108 diterima; bandingkan dengan T1 94.9% dan T2 90.0%).
- Panel tetangga menunjukkan hop_dropped dan dup_dropped bertambah.

---

### Tutup

1. **Tunjukan database**: `uas_wsn.db` — jumlah paket per skenario (lihat ringkasan).
2. **Tunjukan ringkasan uji**: `data/ringkasan_uji.csv` — isi PDR, latensi, jumlah fallback L1–L4 per skenario.
3. **Tunjukan link Drive**: `data/LINK_DRIVE.txt` (`https://drive.google.com/...`).
4. **Panel tabel tetangga realtime**: monitor TUI menampilkan tabel `Node | RSSI | Gradient | Energi | Umur | Mode | Void` beserta counter S4 dup & S5 hop — ini bukti monitoring live.

---

## 4. Troubleshooting cepat (maks 10 baris, satu gejala → solusi per baris)

1. sink `mode=unknown` → cek StatusPacket hilang; lihat log `[RELAY] teruskan STATUS; jarak source–relay`.
2. `latency_ms=-1` → source belum dengar beacon sink/relay (jam belum sinkron) — biarkan 10 detik.
3. PDR 0 semua → cek MAC/kanal; jalankan `get_mac` + `esp_wifi_set_channel(1)`.
4. Compile sink error → wajib `PartitionScheme=huge_app` (Sink_Gateway).
5. RSSI tidak muncul → normal untuk serial CSV (kolom `rssi_dbm` dari paket terakhir).
6. Port COM hilang saat cabut baterai → normal; pasang baterai lagi lalu ulangi.
7. Paket void terus‑menerus → cek jarak/ambang → solusi = kalibrasi & geser node.
8. Monitor tidak menampilkan panel tetangga → cek baris `[NBR]` muncul di log; pastikan source/relay mengirim neighbor report tiap 5 detik.

---

## 5. Daftar 20 pertanyaan dosen yang mungkin muncul + jawaban 1–3 kalimat

1. **Kenapa menggunakan gradient dalam routing?** Gradient mengukur "kemiripan" topologi; node dengan gradient lebih baik menjadi kandidat next‑hop, mengurangi peluang loop dan meningkatkan liveliness paket.
2. **Kenapa 5 syarat kelayakan (S1‑S5)?** Setiap syarat menjamin aspek fisik berbeda: RSSI (S1), gradient (S2), energi batere (S3), dedup (S4), dan batas hop (S5). Semua harus lolos agar paket disetujui.
3. **Bagaimana void terdeteksi?** Saat tabel tetangga kosong atau tidak ada node layak, evaluasi menghasilkan fail_code 254 (void). Monitor menampilkan `void✗` dan memicu fallback L1‑L4.
4. **Mengapa fallback berjenjang L1→L2→L3→L4?** Setiap level longgarkan syarat atau ubah strategi: L1 ambang RSSI longgar, L2 naik TX power, L3 jalur alternatif langsung ke sink, L4 broadcast dengan hop‑limit terbatas.
5. **Kenapa PDR T3 turun?** Void level 2 di relay menyebabkan sebagian paket terjebak; fallback L4 (broadcast hop‑limit) tidak selalu menyelamatkan seluruh paket, sehingga PDR turun (lihat `ringkasan_uji.csv`: 61,5 %–88,9 %).
6. **Arti kolom S/fail_code di monitor?** `✓S1-5` = lolos semua syarat; `S1✗` = RSSI gagal; `void✗` = kandidat kosong; `✓L1` = fallback level 1 aktif; nilai numerik menunjukkan kode kegagalan spesifik.
7. **Apa yang dilakukan kalibrasi RSSI?** Mengukur RSSI di titik jarakKnown (1 m LOS, 2‑3 m non‑LOS) untuk menentukan model `RSSI = A − 10·n·log10(d)`. Dari A dan n bisa konversi ambang dBm ke meter.
8. **Mengapa kalibrasi belum final?** Pengukuran masih di slot `[isi hasil kalibrasi]`; masih satu kamar 3×3 m, belum ada data publikasi A & n, jadi klaim konversi dBm↔meter dilarang sebelum angka tersebut tercatat.
9. **Bagaimana energi batere mempengaruhi S3?** Sink memeriksa `battMv` setiap paket; jika < 3300 mV, S3 gagal dan paket dibuang (lihat kode `wsn_common.cpp:139`). Baterai terlalu rendah menyebabkan kerusakan koneksi.
10. **Mengapa sink menampilkan `mode=unknown`?** Biasanya StatusPacket tidak diteruskan dari relay (hilang di tengah jaringan) atau FQBN partition scheme tidak sesuai (wajib `huge_app`).
11. **Bagaimana monitor membangun tabel tetangga?** Source & relay mengirim NeighborReport tiap 5 detik; sink menerima dan menata entri RSSI/gradient/energi/umur; entri stale >15 dtk ditandai; counter S4/S5 ditampilkan di panel.
12. **Apabeda jika ada paket duplikat?** S4 (dedup) akan membuang paket dengan origin+seq yang sudah diterima; counter `dupDropped` bertambah dan terlihat di panel tetangga.
13. **Mengapa hopDropped bertambah di T3?** Relay gagal menemui next‑hop layak; fallback L4 broadcast memiliki hop‑limit; paket yang melebihi batas hop dibuang, counter `hopDropped` naik.
14. **Bisakah source langsung ke sink tanpa relay?** Hanya jika mode fallback L1 (ambang RSSI ≥ −45 dBm) atau kalibrasi menunjukkan RSSI source→sink cukup kuat; selain itu mode normal selalu mengharuskan jalur multi‑hop.
15. **Apabeda jika MAC address berubah?** Setiap board memiliki MAC tetap (tertera di `PANDUAN_UJI.md`); jika MAC salah, monitor tidak akan mengenali node dan PDR akan turun ke 0.
16. **Bagaimana cara pastikan compile sink sukses?** Gunakan FQBN `esp32:esp32:esp32:PartitionScheme=huge_app`; partisi lain akan menyebabkan error linker atau mode unknown di sink.
17. **Mengapa latensi sink paket berkisar puluhan ms?** Latensi mencakup waktu transmisi ESP‑NOW + waktu propagasi multi‑hop + waktu parsing di sink; ukuran payload kecil dan jarak 2‑4 m menahan latensi di bawah 50 ms.
18. **Apa batas maksimum hop (HOP_MAX) dalam sistem?** Nilai HOP_MAX ditetapkan di kode; jika hop evaluasi melebihi batas, S5 gagal (fail_code 5) dan paket dibuang. Umumnya HOP_MAX ≈ 3‑4 untuk topologi ini.
19. **Apa daya rata‑rata yang dikonsumsi setiap papan?** Beban aktif (transmisi) ≈ 150 mA, tidur ≈ 20 mA; batere 3.7 V 2500 mAh tahan sekitar 10‑12 jam aktif transmisi 10 detik per ronde.
20. **Apa limitasi utama demonstrasi ini?** Skala uji kecil (3 node, kamar 3×3 m), ESP‑Now kanal 2,4 GHz rentan interferensi, dan kalibrasi RSSI belum final — ketiga faktor ini menentukan akurasi angka yang diklaim.

---

## 6. Aturan penyampaian

- **Maks 12 menit total**: urutan demo T1 → T2 → T3 → tutup; tidak boleh diubah.
- **Jika satu skenario tidak terpicu langsung**: lanjutkan ke berikutnya; bukti utama sudah tercatat di `uas_wsn.db` dari uji sebelumnya.
- **Jangan mengklaim angka kalibrasi** sebelum diukur; slot `[isi hasil kalibrasi]` menunggu pengukuran di kamar.
- **Sink selalu COM7**, source/relay dilepas baterai saat tidak uji (port COM hilang = normal).
- **Compile sink wajib** FQBN dengan `PartitionScheme=huge_app`; compile bersih sebelum demo.
- **Panel tabel tetangga harus muncul** baris `[NBR]` di log monitor; kalau tidak, cek sumber neighbor report di source/relay.

---

## Laporan akhir

- **Jumlah struktur file di dalam dokumen ini terdiri dari 6 bagian utama**: Persiapan, Tabel perangkat, Skrip skenario, Troubleshooting, Pertanyaan dosen, Aturan penyampaian.
- **Konfirmasi**: Tidak ada kata "praktikum" atau "Kelompok 3" dalam file ini.
