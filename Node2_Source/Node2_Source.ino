/*
  Node2_Source.ino — UAS WSN Multi-hop ESP-NOW (3 node)
  -------------------------------------------------------
  Peran (§3.1): sumber data (LDR tiap 10 dtk), SELALU MENYALA
  (tidak deep-sleep — agar void terdeteksi sebelum tiap kirim).

  Deteksi VOID LEVEL 1 (§3.6) — ACTIVE SCAN:
    - Sebelum kirim data, Source broadcast SCAN_REQ lalu menunggu
      balasan beacon (150 ms) -> tabel tetangga segar + RSSI.
    - Evaluasi S1..S5 atas tetangga yang balas.
    - Tidak ada yang layak = VOID di source.

  2 MODE (§3.3):
    - NORMAL : kirim hanya ke next-hop layak penuh (gradient ketat).
    - FALLBACK: perluasan pencarian bertingkat L1->L4 (§3.5),
      setiap langkah & hasil dicatat (bukti ke mode fallback).

  MAC: Node2 6C:C8:40:93:EB:40 | Relay 6C:C8:40:93:66:A0 |
       Sink EC:E3:34:BF:77:D8  | Kanal 1
*/

#include "wsn_common.h"

// ================= KONFIGURASI =================
#define SENSOR_PIN   34
#define BATT_PIN     35
#define BATT_DIV     2.0f
#define LDR_THRESHOLD 1880
#define LDR_TERANG_IS_HIGH false

#define MY_ID        ID_NODE2
#define MY_GRADIENT  2        // source: peringkat tertinggi (jauh dari sink)

// ================= STATE =================
uint32_t seqCounter   = 0;
uint32_t lastSendMs   = 0;
uint32_t lastBeaconMs = 0;
uint32_t lastNbrMs    = 0;      // timer NeighborReport (5 dtk, dari loop)
int8_t   myTxLevel    = 0;

volatile bool sendDone = false;
volatile esp_now_send_status_t lastSendStatus = ESP_NOW_SEND_FAIL;
uint32_t lastAliveMs = 0;   // terakhir kali radio ESP-NOW "berisik" (callback onDataSent).
                           // 0 = belum di-init (belum esp_now_init sukses) -> watchdog diam.

typedef struct {
  DataPacket pkt;
  uint8_t    dstMac[6];
} QueuedData;
QueueHandle_t rxQueue = nullptr;

// ================= CALLBACK =================
void onDataSent(const wifi_tx_info_t *info, esp_now_send_status_t status) {
  lastSendStatus = status;
  sendDone = true;
  lastAliveMs = millis();   // callback terpanggil = radio ESP-NOW masih hidup (unicast & broadcast)
}

void OnDataRecv(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  if (len == (int)PKT_BEACON_LEN) {
    BeaconPacket b;
    memcpy(&b, data, PKT_BEACON_LEN);
    if (b.nodeId == MY_ID) return;
    // Relay meneruskan jam sink -> source sinkron untuk latensi (audit #5)
    if (b.flags & BEACON_TIME_SINKCLK) sinkClockSync(b.uptimeMs);
    neighborUpsert(info->src_addr, b.nodeId, info->rx_ctrl->rssi,
                   (b.nodeId == ID_SINK) ? 0 : b.gradient, b.battMv,
                   b.mode, b.voidLevel, b.txPower);
    return;
  }
  // paket data / status diterima source? (source bukan penerus) -> abaikan
}

// ================= UTIL =================
uint16_t bacaTegangan() {
  uint16_t mv = (uint16_t)(analogReadMilliVolts(BATT_PIN) * BATT_DIV);
  // GPIO35 tanpa rangkaian pembagi baterai = bacaan ADC liar. Bila di luar
  // rentang wajar, laporkan 4200 mV (board USB-powered = aman) agar nilai
  // ini tidak merusak penilaian S3 di node lain.
  if (mv < 2500 || mv > 4300) return 4200;
  return mv;
}

const char *namaNode(uint8_t id) {
  switch (id) {
    case ID_SINK:  return "SINK";
    case ID_NODE1: return "RELAY";
    case ID_NODE2: return "SOURCE";
    default:       return "???";
  }
}

// ================= ACTIVE SCAN (void level 1) =================
// Broadcast SCAN_REQ, kumpulkan balasan beacon selama SCAN_WAIT_MS.
// Tabel tetangga yang sudah ada tetap dipakai (digabur dengan yang baru).
void activeScan() {
  ScanPacket s;
  s.nodeId  = MY_ID;
  s.type    = 0xA1;      // SCAN_REQ
  s.seqHint = (uint16_t)(seqCounter & 0xFFFF);
  esp_now_send(macBcast, (uint8_t *)&s, PKT_SCAN_LEN);

  uint32_t t0 = millis();
  while (millis() - t0 < SCAN_WAIT_MS) {
    delay(5);   // balasan beacon masuk lewat OnDataRecv (task Wi-Fi)
  }
  neighborAge(millis());
}

// ================= STATUS + KIRIM DATA =================
// Status dikirim ke NEXT-HOP (relay) yang meneruskan ke sink —
// source bisa di luar jangkauan sink langsung (audit #3).
// Bila void total (tak ada next-hop), status dibroadcast agar relay
// tetap meneruskan bukti void ke sink.
// failCode = hasil evaluasi yang menentukan pengiriman paket ini
// (0=lolos S1..S5, 254=void/tidak ada next-hop pasti, 255=tidak ada evaluasi).
void kirimStatus(uint8_t mode, uint8_t voidLevel, uint8_t fellStep,
                 const uint8_t *dst, uint8_t failCode) {
  StatusPacket s;
  s.nodeId    = MY_ID;
  s.mode      = mode;
  s.voidLevel = voidLevel;
  s.fellStep  = fellStep;
  s.txPower   = g_status.txPower;   // daya NYATA (termasuk boost L2) — audit #7
  s.origin    = MY_ID;
  s.failCode  = failCode;
  esp_now_send(dst ? dst : macBcast, (uint8_t *)&s, PKT_STATUS_LEN);
}

bool tungguTerkirim(uint32_t timeoutMs) {
  uint32_t t0 = millis();
  while (!sendDone && millis() - t0 < timeoutMs) delay(1);
  return sendDone;
}

// ================= PENCARIAN NEXT-HOP + FALLBACK (level 1) =================
// Sama seperti relay tapi voidLevel = 1 (deteksi di source).
int8_t cariNextHop(uint8_t hop, bool isDup, uint8_t senderGradient,
                   uint8_t *fellStep, uint8_t *voidLevel, uint8_t *failCode,
                   char *logBuf, size_t logLen) {
  char detail[64];
  uint8_t fc;                       // hasil evaluasi per kandidat (diabaikan;
                                    // failCode ditetapkan dari outcome di bawah)
  EvalContext ctx;
  ctx.senderGradient = senderGradient;
  ctx.relaxGradient  = false;

  // ---- MODE NORMAL ----
  // Catatan: mode normal source TIDAK memilih sink langsung walau layak —
  // ketentuan UAS mewajibkan minimal 1 perantara (multi-hop). Jalur
  // langsung ke sink hanya melalui fallback L3 (fitur pemulihan).
  ctx.rssiLimit = RSSI_THRESHOLD_DBM;
  int8_t best = -1; int16_t bestRssi = -999;
  for (uint8_t i = 0; i < g_neighborCount; i++) {
    if (g_neighbors[i].nodeId == ID_SINK) continue;   // wajib lewat relay
    if (!evaluateCandidate(&g_neighbors[i], &ctx, hop, isDup, detail, sizeof(detail), &fc))
      continue;
    if (g_neighbors[i].rssi > bestRssi) { bestRssi = g_neighbors[i].rssi; best = (int8_t)i; }
  }
  if (best >= 0) {
    *fellStep = FALLBACK_NONE; *voidLevel = 0; *failCode = 0;
    snprintf(logBuf, logLen, "NORMAL: next-hop=%s (%s)", namaNode(g_neighbors[best].nodeId), detail);
    return best;
  }

  // ---- VOID (level 1) ----
  *voidLevel = 1;
  // Log alasan: utk source kandidat non-sink hanya relay, jadi `detail`
  // = kenapa relay dinilai TIDAK layak (S1..S5) — bahan bukti laporan.
  LOGF("[SOURCE] VOID level 1 terdeteksi: %s", detail);

  // L1: longgarkan ambang RSSI
  const int16_t loose[2] = {RSSI_LOOSE1_DBM, RSSI_LOOSE2_DBM};
  for (uint8_t l = 0; l < 2; l++) {
    ctx.rssiLimit = loose[l];
    best = -1; bestRssi = -999;
    for (uint8_t i = 0; i < g_neighborCount; i++) {
      if (!evaluateCandidate(&g_neighbors[i], &ctx, hop, isDup, detail, sizeof(detail), &fc))
        continue;
      if (g_neighbors[i].rssi > bestRssi) { bestRssi = g_neighbors[i].rssi; best = (int8_t)i; }
    }
    if (best >= 0) {
      *fellStep = FALLBACK_L1; *failCode = 0;
      snprintf(logBuf, logLen, "FALLBACK L1: ambang %d dBm -> %s", loose[l], namaNode(g_neighbors[best].nodeId));
      return best;
    }
  }

  // L2: naikkan daya pancar
  int16_t before = txPowerBoost();
  LOGF("[SOURCE] L2: TX power %d -> 78 (0.25dBm unit)", before);
  ctx.rssiLimit = RSSI_LOOSE3_DBM;
  best = -1; bestRssi = -999;
  for (uint8_t i = 0; i < g_neighborCount; i++) {
    if (!evaluateCandidate(&g_neighbors[i], &ctx, hop, isDup, detail, sizeof(detail), &fc))
      continue;
    if (g_neighbors[i].rssi > bestRssi) { bestRssi = g_neighbors[i].rssi; best = (int8_t)i; }
  }
  if (best >= 0) {
    *fellStep = FALLBACK_L2; *failCode = 0;
    snprintf(logBuf, logLen, "FALLBACK L2: TX power naik -> %s", namaNode(g_neighbors[best].nodeId));
    return best;
  }

  // L3: jalur alternatif (gradient dilonggarkan — boleh termasuk sink langsung)
  ctx.rssiLimit = RSSI_LOOSE4_DBM;
  ctx.relaxGradient = true;
  best = -1; bestRssi = -999;
  for (uint8_t i = 0; i < g_neighborCount; i++) {
    if (!evaluateCandidate(&g_neighbors[i], &ctx, hop, isDup, detail, sizeof(detail), &fc))
      continue;
    if (g_neighbors[i].rssi > bestRssi) { bestRssi = g_neighbors[i].rssi; best = (int8_t)i; }
  }
  if (best >= 0) {
    *fellStep = FALLBACK_L3; *failCode = 0;
    snprintf(logBuf, logLen, "FALLBACK L3: jalur alternatif -> %s", namaNode(g_neighbors[best].nodeId));
    return best;
  }

  // L4: broadcast terbatas hop-limit (tak ada next-hop pasti)
  *fellStep = FALLBACK_L4; *failCode = FAILCODE_VOID;
  snprintf(logBuf, logLen, "FALLBACK L4: broadcast hop-limit");
  return -1;
}

// ================= SIKLUS KIRIM =================
void kirimSekarang() {
  // 1. Baca sensor & baterai
  uint16_t nilaiAdc = (uint16_t)analogRead(SENSOR_PIN);
  uint16_t battMv   = bacaTegangan();

  // 2. ACTIVE SCAN — deteksi void LEVEL 1 sebelum kirim (§3.6)
  activeScan();

  // 3. Evaluasi next-hop (5 syarat) + fallback
  char log[128];
  uint8_t fellStep = FALLBACK_NONE, voidLevel = 0, failCode = FAILCODE_NONE;
  int8_t next = cariNextHop(0, false, MY_GRADIENT, &fellStep, &voidLevel,
                            &failCode, log, sizeof(log));

  uint8_t mode = (fellStep == FALLBACK_NONE) ? MODE_NORMAL : MODE_FALLBACK;
  g_status.mode = mode;
  g_status.voidLevel = voidLevel;
  g_status.fellStep = fellStep;

  // 4. Susun paket 17 byte
  DataPacket p;
  p.nodeId  = MY_ID;
  p.seq     = ++seqCounter;
  p.sensor  = nilaiAdc;
  p.battMv  = battMv;
  p.awakeMs = 0;                 // source always-on
  p.origin  = MY_ID;
  p.hop     = 0;                 // belum melewati perantara
  // srcMs DALAM JAM SINK (sinkron dari beacon sink lewat relay) —
  // selisih millis lintas papan bukan latensi (audit #5).
  p.srcMs   = g_sinkTimeValid ? sinkClockNow() : 0;  // 0 = jam belum sinkron

  bool terkirim = false;
  const char *namaTujuan = "NONE";
  const uint8_t *statusDst = (next >= 0) ? g_neighbors[next].mac : macBcast;

  if (next >= 0) {
    // ---- STATUS mendahului data, dikirim ke next-hop ----
    kirimStatus(mode, voidLevel, fellStep, statusDst, failCode);
    delay(5);

    esp_now_peer_info_t peer = {};
    memcpy(peer.peer_addr, g_neighbors[next].mac, 6);
    peer.channel = 0; peer.encrypt = false;
    esp_now_add_peer(&peer);     // aman dipanggil ulang (sudah ada = ignore)

    sendDone = false;
    esp_err_t err = esp_now_send(g_neighbors[next].mac, (uint8_t *)&p, PKT_DATA_LEN);
    terkirim = tungguTerkirim(150) && lastSendStatus == ESP_NOW_SEND_SUCCESS;
    namaTujuan = namaNode(g_neighbors[next].nodeId);
    LOGF("[SOURCE] kirim seq=%lu -> %s | hop=0 | err=%d | %s",
         (unsigned long)p.seq, namaTujuan, (int)err, log);
  } else if (fellStep == FALLBACK_L4) {
    // L4: broadcast terbatas hop-limit (bukan flooding bebas)
    kirimStatus(mode, voidLevel, fellStep, macBcast, failCode);
    delay(5);
    p.hop = 0;   // penerima (relay) akan menaikkan hop; HOP_MAX membatasi
    sendDone = false;
    esp_err_t err = esp_now_send(macBcast, (uint8_t *)&p, PKT_DATA_LEN);
    terkirim = tungguTerkirim(150) && lastSendStatus == ESP_NOW_SEND_SUCCESS;
    LOGF("[SOURCE] L4 broadcast seq=%lu err=%d | %s", (unsigned long)p.seq, (int)err, log);
  } else {
    // Void total: tak ada jalur sama sekali — status tetap dibroadcast
    // agar relay (bila masih terdengar) meneruskan bukti void ke sink.
    kirimStatus(MODE_FALLBACK, voidLevel, fellStep, macBcast, failCode);
    LOGF("[SOURCE] VOID level 1: paket seq=%lu TIDAK terkirim | %s",
         (unsigned long)p.seq, log);
  }

  // 5. Catat bukti mode ke serial (ringkas untuk laporan)
  LOGF("[SOURCE] MODE=%s void_level=%u fell_step=L%u terkirim=%d rssi_relay=%d",
       mode == MODE_FALLBACK ? "FALLBACK" : "NORMAL",
       voidLevel, fellStep, terkirim,
       (next >= 0) ? g_neighbors[next].rssi : 0);

  // L2: kembalikan daya pancar
  if (fellStep >= FALLBACK_L2) txPowerReset(myTxLevel);

  // Hybrid: catat kespasian radio saat data terkirim (selain via callback onDataSent).
  // Terjadi untuk path unicast ke next-hop yang menunggu sendDone.
  if (terkirim) lastAliveMs = millis();
}

// ================= SETUP =================
void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println();
  Serial.println("============================================");
  Serial.println("  UAS NODE 2 - SOURCE (void level 1, kirim)");
  Serial.println("============================================");

  rxQueue = xQueueCreate(10, sizeof(QueuedData));

  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  delay(100);
  esp_wifi_set_channel(WIFI_CHANNEL, SECOND_CHAN);

  Serial.print("MAC Source : "); Serial.println(WiFi.macAddress());
  Serial.print("Kanal      : "); Serial.println(WIFI_CHANNEL);

  if (esp_now_init() != ESP_OK) {
    Serial.println("ERROR: esp_now_init gagal -> reboot dalam 3 dtk");
    Serial.flush();
    delay(3000);
    esp_restart();          // JANGAN return senyap: loop() tetap dipanggil
                            // Arduino tanpa radio -> semua send gagal diam
                            // selamanya & watchdog diam (lastAliveMs == 0).
  }
  lastAliveMs = millis();   // watchdog siap hanya setelah esp_now_init sukses
  esp_now_register_send_cb(onDataSent);
  esp_now_register_recv_cb(OnDataRecv);

  // Peer tetap: Relay, Sink (fallback L3/L4), broadcast (scan/beacon)
  const uint8_t *peers[3] = {macNode1, macSink, macBcast};
  for (uint8_t i = 0; i < 3; i++) {
    esp_now_peer_info_t peer = {};
    memcpy(peer.peer_addr, peers[i], 6);
    peer.channel = 0; peer.encrypt = false;
    esp_now_add_peer(&peer);
  }

  // Turunkan daya default ke 60 (15 dBm) supaya fallback L2 (boost ke
  // 78 = 19,5 dBm) punya efek NYATA & terlihat di log/CSV.
  esp_wifi_set_max_tx_power(TXP_DEFAULT);
  esp_wifi_get_max_tx_power(&myTxLevel);
  g_status.txPower = (int16_t)myTxLevel;
  g_status.mode = MODE_NORMAL;

  LOGF("[SOURCE] Siap. Gradient=%d, ambang=%d dBm, TX default=%d -> L2 boost %d",
       MY_GRADIENT, RSSI_THRESHOLD_DBM, myTxLevel, TXP_MAX);
}

// ================= LOOP =================
void loop() {
  uint32_t now = millis();

  // Watchdog self-healing: bila 2 menit tanpa satu pun callback ESP-NOW
  // (onDataSent) berarti radio mati. Restart agar setup() jalankan ulang
  // dan esp_now_init() mencoba kembali. Diam selama setup (lastAliveMs == 0).
  if (lastAliveMs != 0 && now - lastAliveMs > 120000UL) {
    LOGF("[SOURCE] WATCHDOG: %lu ms tanpa callback ESP-NOW -> restart",
         (unsigned long)(now - lastAliveMs));
    Serial.flush();
    esp_restart();
  }

  // Beacon periodik source (gradient=2) — menjaga relay tahu keberadaannya
  if (now - lastBeaconMs >= INTERVAL_BEACON_MS) {
    lastBeaconMs = now;
    BeaconPacket b;
    b.nodeId = MY_ID; b.gradient = MY_GRADIENT; b.battMv = bacaTegangan();
    b.mode = g_status.mode; b.voidLevel = g_status.voidLevel;
    b.txPower = (uint8_t)g_status.txPower;
    b.uptimeMs = millis(); b.flags = 0;   // jam source sendiri, bukan jam sink
    esp_now_send(macBcast, (uint8_t *)&b, PKT_BEACON_LEN);
  }

  // NeighborReport tiap 5 dtk (broadcast, dari loop — TIDAK dari recv callback)
  if (now - lastNbrMs >= INTERVAL_BEACON_MS) {
    lastNbrMs = now;
    kirimNbr();
  }

  // Siklus data tiap 10 dtk
  if (now - lastSendMs >= INTERVAL_DATA_MS) {
    lastSendMs = now;
    kirimSekarang();
  }
}

// ================= NEIGHBOR REPORT (A4) =================
// Kirim tabel tetangga lokal ke semua pendengar (broadcast). Panjang payload
// = 7 + 12*count. SEMUA entri dalam g_neighborCount valid — termasuk sink
// (nodeId 0): di T2 gabungan (relay OFF) sink adalah SATU-SATUNYA tetangga
// source, jadi wajib dilaporkan (bukti langsung ke monitor).
void kirimNbr() {
  NeighborReportPacket nr;
  memset(&nr, 0, sizeof(nr));
  static uint8_t nbrSeq = 0;
  nr.nodeId    = MY_ID;
  nr.reportSeq = (uint8_t)(++nbrSeq);   // naik tiap kirim (wrap OK)
  nr.dupDropped = g_dupDropped;
  nr.hopDropped = g_hopDropped;

  uint8_t count = 0;
  for (uint8_t i = 0; i < g_neighborCount && count < 8; i++) {
    NbrEntryRep *e = &nr.entries[count++];
    e->nodeId   = g_neighbors[i].nodeId;
    e->rssi     = g_neighbors[i].rssi;
    e->gradient = g_neighbors[i].gradient;
    e->battMv   = g_neighbors[i].battMv;
    e->ageMs    = millis() - g_neighbors[i].lastSeenMs;
    e->mode     = g_neighbors[i].mode;
    e->voidLevel= g_neighbors[i].voidLevel;
  }
  nr.count = count;

  size_t len = PKT_NBR_MIN_LEN + 12u * count;
  esp_now_send(macBcast, (uint8_t *)&nr, len);
  LOGF("[SOURCE] NBR broadcast seq=%u count=%u len=%u dup=%u hop=%u",
       nr.reportSeq, count, (unsigned)len,
       (unsigned)nr.dupDropped, (unsigned)nr.hopDropped);
}
