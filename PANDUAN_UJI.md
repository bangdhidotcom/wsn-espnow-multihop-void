# PANDUAN UJI — Siap Colok (T1, T2 gabungan, T3, T5)
> Untuk hari H: flash 3 board → jalankan urutan ini. Target: bukti untuk
> laporan + demo 29 Des (11.00 WIB). Estimasi total ±45 menit.

## 0. Persiapan sekali (10 menit)

```powershell
# Flash (Arduino CLI). SINK WAJIB huge_app:
arduino-cli upload --fqbn esp32:esp32:esp32 -p COMx "E:\wsn-praktikum\UAS\Node2_Source"
arduino-cli upload --fqbn esp32:esp32:esp32 -p COMx "E:\wsn-praktikum\UAS\Node1_Relay"
arduino-cli upload --fqbn "esp32:esp32:esp32:PartitionScheme=huge_app" -p COMx "E:\wsn-praktikum\UAS\Sink_Gateway"
```

Atau lewat Arduino IDE (Sink: Tools → Partition Scheme → Huge App).

**Cek MAC sekali** (sekali saja, MAC sudah diketahui):
`tools\get_mac` → harus Source `6C:C8:40:93:EB:40`, Relay `6C:C8:40:93:66:A0`, Sink `EC:E3:34:BF:77:D8`.

**Posisi awal topologi T1 (rantai):**
```
[Node2 SOURCE] --dekat--> [Node1 RELAY] --dekat--> [SINK]
```
Ambang normal firmware **S1 = −45 dBm**, jadi SETIAP hop harus terukur
**≥ −45 dBm** (target ideal ≥ −40) — verifikasi live dengan `_zona.py`
sebelum rekam. Jarak source↔sink JANGAN terlalu dekat (hindari jalur
langsung di mode normal).

**Rekam serial sink** (3 terminal / 1 dengan filter):
```powershell
python E:\wsn-praktikum\UAS\tools\wsn_db.py --port COMx --scenario T1_normal
```
atau pakai monitor: `python wsn_global_monitor.py --mode serial --port COMx --autolog --export-dir E:\wsn-praktikum\UAS\data`

---

## T1 — NORMAL (multi-hop bekerja) · 5 menit
| | |
|---|---|
| **Aksi** | Topologi rantai seperti di atas; pastikan `_zona.py` menunjukkan semua link ≥ −45 dBm, lalu biarkan ±3 menit (±18 paket) |
| **Ekspektasi** | Sink CSV: `mode=normal`, `void_level=0`, `fell_step=0`, `hop=1` |
| **Log source** | `[SOURCE] kirim seq=N -> RELAY ... NORMAL: next-hop=RELAY` |
| **Log relay** | `[RELAY] FORWARD seq=N hop=1 -> SINK ... NORMAL` |
| **Bukti** | PDR tinggi (≥90%), kolom `origin=2`, latensi puluhan ms |

## T2 — GABUNGAN: relay mati + source dekat sink · 10 menit
| | |
|---|---|
| **Aksi** | Matikan RELAY (cabut power), lalu geser SOURCE dekat ke SINK sehingga terhubung langsung |
| **Ekspektasi** | 5 bukti: (1) normal (relay ON, posisi rantai) terisolasi → source TIDAK mengirim paket ke sink (bukti: butuh relay); (2) relay OFF → void L1 terdeteksi di source; (3) fallback L1 aktif otomatis; (4) source didekatkan ke sink → paket sampai langsung ke sink (hop 0, mode fallback); (5) PDR pulih ke ≥90% |
| **Sink** | `mode=fallback`, `void_level=1`, `hop=0`, `origin=2` |
| **Bukti** | Urutan 5 bukti di atas membuktikan logika routing & fallback bekerja |
| **Spesifikasi teknis** | RSSI source→sink harus ≥ −45 dBm (target ideal ≥ −40). Jika terukur < −45 dBm, geser source lebih dekat ke sink lalu ulangi uji — jika tidak, pemulihan jatuh ke L2/L3/L4, bukan L1. |
| **Catatan** | Nyalakan kembali RELAY → kembali ke mode normal melalui relay. |

## T3 — VOID LEVEL-2 (di relay) · 10 menit
| | |
|---|---|
| **Aksi** | Kembalikan source dekat relay (source→relay ≥ −45 dBm, cek `_zona.py`). Hambat jalur RELAY→SINK (jarak/obstruksi) sehingga relay tak punya penerus layak |
| **Ekspektasi** | Log relay: `VOID level 2: TIDAK ADA next-hop` / `FALLBACK L1..L4` |
| **Sink** | `void_level=2`, `mode=fallback` |
| **Bukti** | Deteksi + pemulihan terjadi DI RELAY, bukan di source |
| **Catatan** | Kalau obstruksi tidak konsisten → varian jarak pada relay↔sink |

### Tangga fallback SEMPIT — cara cepat mencapai L1..L4 (firmware final)
Seluruh tangga hanya **12 dB** (dari −46 sampai −57), jadi obstruksi
sedikit saja sudah loncat level. Yang menentukan level adalah **RSSI yang
DIDENGAR relay terhadap sink** — pantau langsung dengan alat bantu:

```powershell
python -X utf8 E:\wsn-praktikum\UAS\_zona.py
```

Alat itu membaca CSV monitor (tanpa berebut port) dan mencetak zona per link
secara live — geser board sambil melihat angkanya, tanpa menebak.

| Level | Pita RSSI relay→sink | Aksi minimal |
|---|---|---|
| Normal | ≥ −45 | posisi terbuka (rantai T1, dekat) |
| **L1** | −46 … −49 | obstruksi ringan (1 badan di jalur) |
| **L2** | −50 … −53 | +½ langkah menjauh / dinding tipis |
| **L3** | −54 … −56 | makin jauh / 2 badan |
| **L4** | ≤ −57 | obstruksi berat (mentok ± −59) |

Catatan: RSSI di pita 3–4 dB bisa berfluktuasi antar 2 level tetangga — itu
normal; catat level yang muncul pada paket yang direkam. `fell_step` di data
adalah agregat terbesar antar node yang lapor.

## T5 — PENGULANGAN STATISTIK · 15 menit
Ulangi T1–T3, **3×** (atau minimal 2×), masing-masing ≥15 paket per kondisi.
```powershell
# Impor semua log ke database:
python E:\wsn-praktikum\UAS\tools\wsn_db.py --csv data\T1_run1.csv --scenario T1_normal
python E:\wsn-praktikum\UAS\tools\db_stats.py --events --csv-out E:\wsn-praktikum\UAS\data\ringkasan_uji.csv
```

## Fitur monitor baru — untuk laporan & demo
- **fail_code S1–S5 per paket**: 0=LOLOS, 1–5=syarat gagal, 254=void. Setiap paket diberi kode kegagalan spesifik, bukan hanya hitungan kosong.
- **Panel tabel tetangga realtime**: setiap node memantau RSSI, gradient ke sink, umur entri, mode, dan status void per tetangga; counter S4 (duplikat) & S5 (hop-habis) dipantau per node. Digunakan untuk deteksi void L1 (source) dan L2 (relay).

---

## Setelah uji — checklist bukti
- [ ] CSV per skenario tersimpan di `UAS\data\`
- [ ] `uas_wsn.db` terisi (cek: `python tools\db_stats.py`)
- [ ] `ringkasan_uji.csv` (PDR, latensi, jumlah fallback L1–L4 per skenario)
- [ ] Screenshot monitor TUI (tabel mode/void/hop) + screenshot terminal log VOID/FALLBACK
- [ ] Zip + upload Drive:
```powershell
python E:\wsn-praktikum\UAS\tools\upload_drive.py --zip-only   # lalu drag ke Drive
# atau jalur otomatis sekali setup: --auth lalu --zip
```

## Troubleshooting cepat
| Gejala | Cek |
|---|---|
| Sink dapat data tapi `mode=unknown` | StatusPacket hilang → lihat log `[RELAY] teruskan STATUS`; jarak source–relay |
| `latency_ms=-1` | Source belum dengar beacon sink/relay (jam belum sinkron) — biarkan 10 dtk |
| PDR 0 semua | MAC salah / kanal beda → get_mac + `esp_wifi_set_channel(1)` |
| Sink tidak compile di IDE | Partition Scheme → **Huge App** |
| RSSI tidak muncul | Normal untuk serial CSV (kolom rssi_dbm dari paket terakhir) |
