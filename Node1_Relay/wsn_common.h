/*
  wsn_common.h — Modul bersama Firmware UAS WSN Multi-hop (ESP-NOW)
  ---------------------------------------------------------------
  Dipakai bersama oleh: Node2_Source, Node1_Relay, Sink_Gateway.
  (salin file ini ke folder masing-masing sketch — Arduino IDE
   hanya membaca header yang satu folder dengan .ino)

  Isi modul:
    1. Konstanta topologi (MAC, kanal, ambang)      -> §3.2, §3.4 RENCANA_KERJA
    2. Struktur paket 17 byte                       -> §3.8
    3. Paket BEACON (discovery + gradient)          -> §3.6
    4. Tabel tetangga + cache duplikat (S4)         -> §3.4
    5. Evaluasi syarat kelayakan S1..S5             -> §3.4
    6. Mesin fallback L1..L4 (2 mode)               -> §3.5
    7. Util: RSSI EMA, encode status, log

  Desain void (§2 batasan masalah):
    VOID = "tidak ada next-hop yang LAYAK" — bukan sinyal hilang total.
    Dibangun dari 5 syarat kelayakan; pemulihan murni di application
    layer (logika firmware), tanpa hardware tambahan, ESP-NOW tetap.
*/

#ifndef WSN_COMMON_H
#define WSN_COMMON_H

#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

// ============================================================
// 1. KONSTANTA TOPOLOGI & KONFIGURASI
// ============================================================

// --- MAC address ketiga board (dari UTS, diverifikasi via get_mac) ---
#define MAC_SINK   0xEC,0xE3,0x34,0xBF,0x77,0xD8
#define MAC_NODE1  0x6C,0xC8,0x40,0x93,0x66,0xA0   // RELAY
#define MAC_NODE2  0x6C,0xC8,0x40,0x93,0xEB,0x40   // SOURCE
#define MAC_BCAST  0xFF,0xFF,0xFF,0xFF,0xFF,0xFF

static const uint8_t macSink[6]  = {MAC_SINK};
static const uint8_t macNode1[6] = {MAC_NODE1};
static const uint8_t macNode2[6] = {MAC_NODE2};
static const uint8_t macBcast[6] = {MAC_BCAST};

// --- Kanal WiFi TETAP (§2 batasan: tanpa infrastruktur) ---
#define WIFI_CHANNEL      1
#define SECOND_CHAN       WIFI_SECOND_CHAN_NONE

// --- Node ID ---
#define ID_SINK   0
#define ID_NODE1  1
#define ID_NODE2  2

// --- Interval ---
#define INTERVAL_DATA_MS     10000UL   // kirim data tiap 10 dtk (§2)
#define INTERVAL_BEACON_MS    5000UL   // beacon periodik tiap 5 dtk
#define NEIGHBOR_TIMEOUT_MS  30000UL   // aging tabel tetangga (30 dtk)
#define SCAN_WAIT_MS           150     // tunggu balasan active scan L1 (§3.6)

// --- Syarat kelayakan (§3.4) ---
#define RSSI_THRESHOLD_DBM   (-45)     // S1 ambang normal (selaras K3: syarat T2)
#define RSSI_LOOSE1_DBM      (-45)     // L1 longgar level 1
#define RSSI_LOOSE2_DBM      (-49)     // L1 longgar level 2  -> pita L1: -46..-49
#define RSSI_LOOSE3_DBM      (-53)     // L2 (TX boost)       -> pita L2: -50..-53
#define RSSI_LOOSE4_DBM      (-56)     // L3 (gradient longgar)-> pita L3: -54..-56
                                       // L4 (broadcast)      -> pita L4: <= -57
#define BATT_MIN_MV          3300      // S3
#define HOP_MAX              3         // S5  (hop < 3)
#define DUP_CACHE_LEN        32        // S4  (cache 32 entri)

// --- Level fallback (§3.5) ---
#define FALLBACK_NONE  0
#define FALLBACK_L1    1   // longgarkan ambang RSSI
#define FALLBACK_L2    2   // naikkan daya pancar
#define FALLBACK_L3    3   // jalur alternatif (longgar + gradient dilonggarkan)
#define FALLBACK_L4    4   // broadcast terbatas hop-limit

// --- Daya pancar (satuan 0.25 dBm untuk esp_wifi_set_max_tx_power) ---
// Default DITURUNKAN ke 60 (15 dBm) agar boost L2 ke 78 (19,5 dBm)
// punya efek nyata & terlihat di log/CSV — bukti fallback L2.
#define TXP_DEFAULT   60
#define TXP_MAX       78

// --- Mode (§3.3) ---
#define MODE_NORMAL   0
#define MODE_FALLBACK 1

// ============================================================
// 2. STRUKTUR PAKET DATA (17 byte, packed)  -> §3.8
//    nodeId(u8) seq(u32) sensor(u16) battMv(u16) awakeMs(u16)
//    origin(u8) hop(u8) srcMs(u32)
// ============================================================
typedef struct __attribute__((packed)) {
  uint8_t  nodeId;    // pengirim paket INI (2=source, 1=relay)
  uint32_t seq;       // nomor urut paket data (dari source)
  uint16_t sensor;    // ADC mentah 0..4095
  uint16_t battMv;    // tegangan pengirim (mV)
  uint16_t awakeMs;   // lama aktif (0 = always-on)
  uint8_t  origin;    // sumber asal data (nodeId asal)
  uint8_t  hop;       // jumlah perantara dilalui
  uint32_t srcMs;     // timestamp asal -> sink hitung latensi
} DataPacket;          // total 17 byte

// ============================================================
// 3. PAKET BEACON (discovery + gradient + laporan mode)
//    Ukuran 12 byte — beda dengan DataPacket (17), StatusPacket (8),
//    ScanPacket (4) sehingga penerima bisa membedakan lewat dataLen.
// ============================================================
#define BEACON_TIME_SINKCLK 0x01   // flags: bit0 = uptimeMs dalam JAM SINK
#define BEACON_KIND_SCANREP 0x02   // flags: bit1 = balasan active scan

typedef struct __attribute__((packed)) {
  uint8_t  nodeId;      // pengirim beacon
  uint8_t  gradient;    // peringkat keterdekatannya ke sink (sink=0)
  uint16_t battMv;      // energi pengirim (S3)
  uint8_t  mode;        // MODE_NORMAL / MODE_FALLBACK (laporan status)
  uint8_t  voidLevel;   // 0 / 1 / 2
  uint8_t  txPower;     // level daya pancar saat ini (dBm*4)
  uint32_t uptimeMs;    // jam pengirim; bila flags bit0: jam SINK
  uint8_t  flags;       // BEACON_TIME_SINKCLK (lihat di atas)
} BeaconPacket;          // total 12 byte

// Scan request level-1 (active scan dari source) — 4 byte
typedef struct __attribute__((packed)) {
  uint8_t nodeId;       // pengirim scan
  uint8_t type;         // 0xA1 = SCAN_REQ, 0xA2 = SCAN_REP
  uint16_t seqHint;
} ScanPacket;

// Paket STATUS (8 byte) — dikirim TEPAT SEBELUM paket data oleh node
// yang mengirimnya, berisi hasil keputusan routing paket tersebut
// (mode, void_level, fell_step, tx_power) -> sink menempelkannya ke
// baris CSV/JSON berikutnya. Sengaja terpisah agar DataPacket tetap
// 17 byte sesuai §3.8.
//   - Source mengirim status ke NEXT-HOP (relay) -> relay meneruskan
//     ke sink (source bisa di luar jangkauan sink langsung).
//   - origin membedakan status milik asal vs milik relay forwarder.
typedef struct __attribute__((packed)) {
  uint8_t  nodeId;      // pengirim status
  uint8_t  mode;        // MODE_NORMAL / MODE_FALLBACK
  uint8_t  voidLevel;   // 0 / 1 / 2
  uint8_t  fellStep;    // FALLBACK_NONE .. L4
  int16_t  txPower;     // level daya pancar (dBm*4)
  uint8_t  origin;      // asal data yang statusnya dilaporkan
  uint8_t  failCode;    // 0=lolos S1..S5, 1..5=gagal S1..S5,
                        // 254=void, 255=tidak diketahui (ganti reserved lama)
} StatusPacket;          // total 8 byte

static_assert(sizeof(StatusPacket) == 8,
              "StatusPacket harus tetap 8 byte (failCode menempel pada reserved)");

#define PKT_DATA_LEN   sizeof(DataPacket)   // 17
#define PKT_BEACON_LEN sizeof(BeaconPacket) // 12
#define PKT_SCAN_LEN   sizeof(ScanPacket)   // 4
#define PKT_STATUS_LEN sizeof(StatusPacket) // 8
#define PKT_NBR_MIN_LEN   7               // NeighborReportPacket (count=0)

// Hasil evaluasi S1..S5 disimpan di StatusPacket.failCode
#define FAILCODE_NONE 255   // tidak ada evaluasi / tidak diketahui (default lama)
#define FAILCODE_VOID   254 // void — tidak ada kandidat layak dievaluasi

// ============================================================
// 8. PAKET LAPORAN TETANGGA (NeighborReport, baru di A4)
//    7 + 12*count byte (<=103 byte), tidak bentrok dataLen 4/8/12/17.
//    Dikirim broadcast tiap 5 dtk oleh source & relay; sink hanya terima.
// ============================================================
typedef struct __attribute__((packed)) {   // 12 byte
  uint8_t  nodeId;     // tetangga yang dilaporkan
  int16_t  rssi;       // EMA RSSI (dBm)
  uint8_t  gradient;
  uint16_t battMv;
  uint32_t ageMs;      // umur entri dari lastSeen (millis - lastSeenMs)
  uint8_t  mode;       // status terakhir tetangga
  uint8_t  voidLevel;
} NbrEntryRep;         // total 12 byte

typedef struct __attribute__((packed)) {   // 7 + 12*count
  uint8_t  nodeId;      // pelapor (1=relay, 2=source)
  uint8_t  reportSeq;   // nomor urut laporan, naik tiap kirim
  uint8_t  count;       // jumlah entri valid (0..8)
  uint16_t dupDropped;  // counter S4 kumulatif, saturating 65535
  uint16_t hopDropped;  // counter S5 kumulatif, saturating 65535
  NbrEntryRep entries[8];
} NeighborReportPacket; // 7 + 12*count byte (header 7 byte; tidak bentrok dataLen 4/8/12/17)

// ============================================================
// 4. TABEL TETANGGA + CACHE DUPLIKAT
// ============================================================
typedef struct {
  uint8_t  mac[6];
  uint8_t  nodeId;
  int16_t  rssi;         // EMA RSSI (dBm)
  uint8_t  gradient;     // gradient hasil beacon
  uint16_t battMv;
  uint32_t lastSeenMs;
  uint8_t  mode;         // status terakhir
  uint8_t  voidLevel;
  uint8_t  txPower;
} NeighborEntry;

#define NEIGHBOR_MAX 8
extern NeighborEntry g_neighbors[NEIGHBOR_MAX];
extern uint8_t       g_neighborCount;

// Cache duplikat S4: (origin, seq)
typedef struct { uint8_t origin; uint32_t seq; uint32_t seenMs; } DupEntry;
extern DupEntry g_dupCache[DUP_CACHE_LEN];
extern uint8_t  g_dupHead;

// Counter pembuangan S4/S5 (per-node, untuk isi NeighborReport): saturating 65535.
// Di-increment di jalur penerimaan setiap .ino saat data diterima tapi dibuang.
extern uint16_t g_dupDropped;   // S4: duplikat (origin,seq) -> dibuang
extern uint16_t g_hopDropped;   // S5: hop >= HOP_MAX -> dibuang
void nbrCountDupDrop();         // g_dupDropped++ (saturating)
void nbrCountHopDrop();         // g_hopDropped++ (saturating)

// --- util tabel tetangga ---
int8_t  neighborFind(const uint8_t *mac);
void    neighborUpsert(const uint8_t *mac, uint8_t nodeId, int16_t rssi,
                       uint8_t gradient, uint16_t battMv,
                       uint8_t mode, uint8_t voidLevel, uint8_t txPower);
void    neighborAge(uint32_t nowMs);
void    dupCachePush(uint8_t origin, uint32_t seq, uint32_t nowMs);
bool    dupCacheSeen(uint8_t origin, uint32_t seq);

// --- Sinkronisasi jam sink (§3.8 latensi end-to-end) ---
// millis() tiap papan berbeda (boot beda waktu) -> selisih millis lintas
// papan BUKAN latensi. Solusi: beacon sink membawa jam sink; relay &
// source menyimpan offset-nya lalu srcMs dikirim DALAM JAM SINK.
extern int64_t g_sinkTimeOffset;    // jamSink - millis() lokal
extern bool    g_sinkTimeValid;
uint32_t sinkClockNow();            // jam sink versi lokal (ms)
void     sinkClockSync(uint32_t sinkMs);   // update offset dari beacon

// ============================================================
// 5. EVALUASI SYARAT KELAYAKAN S1..S5 (§3.4)
//    Kandidat LAYAK jika SEMUA syarat lolos.
//    rssiLimit diatur longgar oleh fallback L1.
// ============================================================
typedef struct {
  int16_t rssiLimit;      // S1 (default -70; L1: -75/-80)
  bool    relaxGradient;  // S2 dilonggarkan oleh L3
  uint8_t senderGradient; // gradient pengirim (untuk perbandingan)
} EvalContext;

// true = layak. detailDiisi (untuk log serial).
// failCode (out, boleh NULL): 0=lolos, 1..5=gagal S1..S5 pada return false;
// pemanggil yang tidak mengevaluasi candidate apa-apa menetapkan
// FAILCODE_NONE (255), void (tanpa next-hop) menetapkan FAILCODE_VOID (254).
bool evaluateCandidate(const NeighborEntry *cand, const EvalContext *ctx,
                       uint8_t hop, bool isDup, char *detail, size_t detailLen,
                       uint8_t *failCode);

// ============================================================
// 6. ENCODE STATUS PAKET (dibawa di byte terakhir? tidak —
//    status dikirim terpisah lewat field mode/void pada beacon,
//    dan di DataPacket tidak ada ruang; dipakai untuk log + JSON)
// ============================================================
typedef struct {
  uint8_t mode;        // MODE_NORMAL / MODE_FALLBACK
  uint8_t voidLevel;   // 0/1/2
  uint8_t fellStep;    // FALLBACK_NONE..L4
  int16_t txPower;     // dBm*4 (hasil esp_wifi_get_max_tx_power)
} NodeStatus;

extern NodeStatus g_status;

// Naikkan daya pancar ke maksimum (L2) — return level dBm*4 sebelumnya.
int16_t txPowerBoost();
// Kembalikan ke normal.
void    txPowerReset(int16_t level);

// ============================================================
// 7. LOG SERI (konsisten antar node)
// ============================================================
#define LOGF(fmt, ...) Serial.printf(fmt "\n", ##__VA_ARGS__)

#endif // WSN_COMMON_H
