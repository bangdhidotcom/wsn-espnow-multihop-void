/*
  Node1_Relay.ino — UAS WSN Multi-hop ESP-NOW (3 node)
  -------------------------------------------------------
  Peran (§3.1): node PERANTARA. Menerima paket dari Source,
  mengevaluasi kelayakan next-hop (menuju Sink), lalu meneruskan
  ke NEXT-HOP TERPILIH (bukan hardcode sink — lihat audit).

  Deteksi VOID LEVEL 2 (§3.6) — PASSIVE:
    - Tabel tetangga diisi dari beacon masuk + paket yang lewat
      (dengan aging 30 dtk), tanpa harus scan aktif.
    - Saat akan meneruskan paket: evaluasi S1..S5 atas seluruh
      tetangga; tidak ada yang layak = VOID di relay.
    - Pemulihan: L1 longgarkan ambang -> L2 naik TX power ->
      L3 jalur alternatif -> L4 broadcast hop-limit (§3.5).

  Aturan penting (hasil audit):
    - TIDAK mengirim ESP-NOW dari dalam recv callback (deadlock
      risk). Scan-reply & forward status diantri, diproses di loop().
    - StatusPacket dari Source DITERUSKAN ke sink (source mungkin
      di luar jangkauan sink langsung).
    - Forward dikirim ke mac next-hop terpilih + peer didaftarkan.

  MAC: Node1 6C:C8:40:93:66:A0 | Sink EC:E3:34:BF:77:D8 | Kanal 1
*/

#include "wsn_common.h"

// ================= KONFIGURASI =================
#define SENSOR_PIN   34
#define BATT_PIN     35
#define BATT_DIV     2.0f

#define MY_ID        ID_NODE1
#define MY_GRADIENT  1        // relay: peringkat 1 (source=2, sink=0)

// ================= PROTOTIPE (jangan andalkan auto-prototype) ===
void kirimBeacon(uint8_t jenis);
uint16_t bacaTegangan();
void kirimStatus(uint8_t mode, uint8_t voidLevel, uint8_t fellStep,
                 uint8_t origin, uint8_t failCode);
const char *namaNode(uint8_t id);
void ensurePeer(const uint8_t *mac);
// NeighborReport (A4): dedup lokal + kirim periodik dari loop()
void nbrDedupTouch(uint8_t nodeId, uint8_t reportSeq);
void kirimNbr();

// ================= STATE =================
uint32_t lastBeaconMs = 0;
int8_t   myTxLevel = 0;       // level daya pancar awal

// Permintaan balasan scan dari callback -> diproses di loop()
// (TIDAK kirim ESP-NOW dari dalam recv callback).
volatile bool scanReplyPending = false;
volatile uint32_t lastAliveMs = 0;   // terakhir kali radio ESP-NOW "berisik"
                                     // (onDataSent). 0 = belum di-init.

// Antrean paket masuk: data MAUPUN status (diteruskan ke sink)
typedef struct {
  uint8_t     kind;           // 'D' = data, 'S' = status
  DataPacket  pkt;
  StatusPacket status;
  uint8_t     srcMac[6];
  int8_t      rssi;
} QueuedItem;
QueueHandle_t rxQueue = nullptr;

// NeighborReport dedup lokal (relay): (nodeId, reportSeq) — jangan teruskan
// laporan yang sama dua kali ke sink.
#define NBR_DEDUP_LEN 8
typedef struct { bool valid; uint8_t nodeId; uint8_t reportSeq; } NbrDedupEntry;
NbrDedupEntry g_nbrDedup[NBR_DEDUP_LEN] = {};
uint32_t lastNbrMs = 0;   // timer kirim NBR sendiri tiap 5 dtk (dari loop)

// Antrean teruskan NBR ke sink: diisi di recv callback, DIKIRIM dari loop()
// (gotcha proyek: dilarang esp_now_send dari dalam recv callback).
#define NBR_FWD_LEN 4
#define NBR_FWD_MAX 128          // NeighborReport maks 7 + 12*8 = 103 byte
typedef struct { bool valid; uint8_t len; uint8_t data[NBR_FWD_MAX]; } NbrFwdSlot;
NbrFwdSlot g_nbrFwd[NBR_FWD_LEN] = {};

// Log NBR tertunda dari recv callback — dicetak oleh loop(), bukan callback
// (Serial.printf dari WiFi task menabrak print loop -> byte NUL/baris rusak).
typedef struct {
  volatile bool pending;
  uint8_t nodeId, reportSeq, count;
} NbrFwdLog;
NbrFwdLog g_nbrFwdLog = {false, 0, 0, 0};

// ================= CALLBACK ESP-NOW =================
void OnDataRecv(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  if (len == (int)PKT_DATA_LEN) {
    QueuedItem q;
    memset(&q, 0, sizeof(q));
    q.kind = 'D';
    memcpy(&q.pkt, data, PKT_DATA_LEN);
    memcpy(q.srcMac, info->src_addr, 6);
    q.rssi = info->rx_ctrl->rssi;
    if (rxQueue) xQueueSend(rxQueue, &q, 0);
    return;
  }

  if (len == (int)PKT_STATUS_LEN) {
    // Status dari Source -> ANTRIKAN untuk diteruskan ke sink
    QueuedItem q;
    memset(&q, 0, sizeof(q));
    q.kind = 'S';
    memcpy(&q.status, data, PKT_STATUS_LEN);
    memcpy(q.srcMac, info->src_addr, 6);
    q.rssi = info->rx_ctrl->rssi;
    if (rxQueue) xQueueSend(rxQueue, &q, 0);
    return;
  }

  if (len == (int)PKT_BEACON_LEN) {
    // Passive: perbarui tabel tetangga dari beacon (§3.6 level 2)
    BeaconPacket b;
    memcpy(&b, data, PKT_BEACON_LEN);
    if (b.nodeId == MY_ID) return;   // jangan catat diri sendiri
    if (b.flags & BEACON_TIME_SINKCLK) sinkClockSync(b.uptimeMs);
    neighborUpsert(info->src_addr, b.nodeId, info->rx_ctrl->rssi,
                   (b.nodeId == ID_SINK) ? 0 : b.gradient, b.battMv,
                   b.mode, b.voidLevel, b.txPower);
    return;
  }

  if (len == (int)PKT_SCAN_LEN) {
    // Source active scan (level 1) -> minta balasan beacon dari loop()
    ScanPacket s;
    memcpy(&s, data, PKT_SCAN_LEN);
    if (s.type == 0xA1 && s.nodeId == ID_NODE2) scanReplyPending = true;
  }

  // NeighborReport dari node lain -> dedup (nodeId,reportSeq), lalu ANTRE
  // untuk diteruskan ke sink OLEH loop() — dilarang esp_now_send dari
  // dalam recv callback (gotcha proyek).
  if (len >= (int)PKT_NBR_MIN_LEN) {
    NeighborReportPacket nr;
    memset(&nr, 0, sizeof(nr));
    int cp = len < (int)sizeof(nr) ? len : (int)sizeof(nr);
    memcpy(&nr, data, cp);
    uint8_t count = nr.count;
    if (count > 8) count = 8;
    if (7 + 12 * count > (uint16_t)len) return;
    if (nr.nodeId == MY_ID) return;   // jangan proses laporan sendiri
    // Dedup lokal: (nodeId, reportSeq) — jangan teruskan dua kali
    bool sudah = false;
    for (uint8_t i = 0; i < NBR_DEDUP_LEN; i++) {
      if (g_nbrDedup[i].valid && g_nbrDedup[i].nodeId == nr.nodeId &&
          g_nbrDedup[i].reportSeq == nr.reportSeq) { sudah = true; break; }
    }
    if (sudah) return;
    nbrDedupTouch(nr.nodeId, nr.reportSeq);
    // Catat ringkas untuk dicetak di loop() — jangan Serial dari recv callback
    // (tabrakan ring buffer UART dengan print loop -> output rusak).
    g_nbrFwdLog.nodeId = nr.nodeId;
    g_nbrFwdLog.reportSeq = nr.reportSeq;
    g_nbrFwdLog.count = count;
    g_nbrFwdLog.pending = true;
    if (len <= NBR_FWD_MAX) {
      for (uint8_t i = 0; i < NBR_FWD_LEN; i++) {
        if (g_nbrFwd[i].valid) continue;
        memcpy(g_nbrFwd[i].data, data, len);
        g_nbrFwd[i].len = (uint8_t)len;
        __sync_synchronize();          // data & len tervalidasi sebelum valid=true
        g_nbrFwd[i].valid = true;
        break;
      }
    }
  }
}

// Callback kirim ESP-NOW: dipanggil untuk unicast & broadcast setelah
// radio selesai mentransmisi. Digunakan watchdog self-healing (loop()).
void onDataSent(const wifi_tx_info_t *info, esp_now_send_status_t status) {
  lastAliveMs = millis();   // radio ESP-NOW masih hidup (callback terpanggil)
}

// ================= BEACON RELAY =================
uint16_t bacaTegangan() {
  uint16_t mv = (uint16_t)(analogReadMilliVolts(BATT_PIN) * BATT_DIV);
  // GPIO35 tanpa rangkaian pembagi baterai = bacaan ADC liar (bisa ~500 mV
  // sampai >6000 mV). Bila di luar rentang wajar Li-ion/USB, laporkan
  // 4200 mV (board di-supply USB = tegangan dianggap aman) agar S3 tidak
  // memicu VOID PALSU. Pasang pembagi baterai asli bila ingin S3 diuji
  // dengan tegangan nyata.
  if (mv < 2500 || mv > 4300) return 4200;
  return mv;
}

void kirimBeacon(uint8_t jenis) {
  BeaconPacket b;
  b.nodeId     = MY_ID;
  b.gradient   = MY_GRADIENT;
  b.battMv     = bacaTegangan();
  b.mode       = g_status.mode;
  b.voidLevel  = g_status.voidLevel;
  b.txPower    = (uint8_t)g_status.txPower;
  // Teruskan jam sink (offset dari beacon sink) agar source bisa
  // menstempel srcMs dalam jam sink -> latensi end-to-end valid.
  if (g_sinkTimeValid) {
    b.uptimeMs = sinkClockNow();
    b.flags    = BEACON_TIME_SINKCLK;
  } else {
    b.uptimeMs = millis();
    b.flags    = 0;
  }
  if (jenis == 0xA2) b.flags |= BEACON_KIND_SCANREP;  // balasan scan
  esp_now_send(macBcast, (uint8_t *)&b, PKT_BEACON_LEN);
}

// ================= STATUS (dikirim sebelum paket data) =================
// txPower memakai g_status.txPower (sudah di-update txPowerBoost/Reset)
// -> mencerminkan daya nyata saat fallback L2 (temuan audit #7).
void kirimStatus(uint8_t mode, uint8_t voidLevel, uint8_t fellStep,
                 uint8_t origin, uint8_t failCode) {
  StatusPacket s;
  s.nodeId    = MY_ID;
  s.mode      = mode;
  s.voidLevel = voidLevel;
  s.fellStep  = fellStep;
  s.txPower   = g_status.txPower;
  s.origin    = origin;
  s.failCode  = failCode;   // failCode dari evaluasi pengiriman; diteruskan apa adanya ke sink
  esp_now_send(macSink, (uint8_t *)&s, PKT_STATUS_LEN);
}

// Daftarkan peer (unicast) bila belum ada — aman dipanggil ulang.
void ensurePeer(const uint8_t *mac) {
  if (esp_now_is_peer_exist(mac)) return;
  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, mac, 6);
  peer.channel = 0; peer.encrypt = false;
  esp_now_add_peer(&peer);
}

// ================= PENCARIAN NEXT-HOP + FALLBACK =================
int8_t cariNextHop(uint8_t hop, bool isDup, uint8_t senderGradient,
                   const uint8_t *excludeMac,
                   uint8_t *fellStep, uint8_t *voidLevel, uint8_t *failCode,
                   char *logBuf, size_t logLen) {
  char detail[64];
  uint8_t fc;                       // hasil evaluateCandidate per kandidat
  EvalContext ctx;
  ctx.senderGradient = senderGradient;
  ctx.relaxGradient  = false;

  // Helper lokal: cari kandidat terbaik dgn konteks ctx
  // (kecuali excludeMac — cegah paket dipantulkan ke pengirim)
  auto cari = [&](const EvalContext &c) -> int8_t {
    int8_t best = -1; int16_t bestRssi = -999;
    for (uint8_t i = 0; i < g_neighborCount; i++) {
      if (excludeMac && memcmp(g_neighbors[i].mac, excludeMac, 6) == 0)
        continue;
      if (!evaluateCandidate(&g_neighbors[i], &c, hop, isDup,
                             detail, sizeof(detail), &fc)) continue;
      if (g_neighbors[i].rssi > bestRssi) {
        bestRssi = g_neighbors[i].rssi; best = (int8_t)i;
      }
    }
    return best;
  };

  // ---- MODE NORMAL: ambang standar, gradient ketat ----
  ctx.rssiLimit = RSSI_THRESHOLD_DBM;
  int8_t best = cari(ctx);
  if (best >= 0) {
    *fellStep = FALLBACK_NONE; *voidLevel = 0; *failCode = 0;
    snprintf(logBuf, logLen, "NORMAL: next-hop=%s (%s)",
             namaNode(g_neighbors[best].nodeId), detail);
    return best;
  }

  // ---- VOID: tidak ada next-hop layak -> MODE FALLBACK ----
  *voidLevel = 2;   // deteksi level 2 (di relay)
  LOGF("[RELAY] VOID level 2 terdeteksi: %s", detail);

  // L1: longgarkan ambang RSSI (-45 lalu -49), gradient tetap ketat
  const int16_t loose[2] = {RSSI_LOOSE1_DBM, RSSI_LOOSE2_DBM};
  for (uint8_t l = 0; l < 2; l++) {
    ctx.rssiLimit = loose[l];
    best = cari(ctx);
    if (best >= 0) {
      *fellStep = FALLBACK_L1; *failCode = 0;
      snprintf(logBuf, logLen, "FALLBACK L1: ambang longgar %d dBm -> %s",
               loose[l], namaNode(g_neighbors[best].nodeId));
      return best;
    }
  }

  // L2: naikkan daya pancar (mutlak di sisi TX, tanpa hardware tambahan)
  int16_t before = txPowerBoost();
  LOGF("[RELAY] L2: TX power %d -> %d (0.25dBm unit)", before, g_status.txPower);
  ctx.rssiLimit = RSSI_LOOSE3_DBM;
  best = cari(ctx);
  if (best >= 0) {
    *fellStep = FALLBACK_L2; *failCode = 0;
    snprintf(logBuf, logLen, "FALLBACK L2: TX power naik -> %s",
             namaNode(g_neighbors[best].nodeId));
    return best;
  }

  // L3: jalur alternatif — longgarkan juga gradient (termasuk sink langsung)
  ctx.rssiLimit     = RSSI_LOOSE4_DBM;
  ctx.relaxGradient = true;
  best = cari(ctx);
  if (best >= 0) {
    *fellStep = FALLBACK_L3; *failCode = 0;
    snprintf(logBuf, logLen, "FALLBACK L3: jalur alternatif -> %s",
             namaNode(g_neighbors[best].nodeId));
    return best;
  }

  // L4: broadcast terbatas hop-limit (usaha terakhir, bukan flooding)
  *fellStep = FALLBACK_L4; *failCode = FAILCODE_VOID;
  snprintf(logBuf, logLen, "FALLBACK L4: broadcast hop-limit");
  return -1;
}

const char *namaNode(uint8_t id) {
  switch (id) {
    case ID_SINK:  return "SINK";
    case ID_NODE1: return "RELAY";
    case ID_NODE2: return "SOURCE";
    default:       return "???";
  }
}

// ================= FORWARD =================
void teruskanPaket(const QueuedItem &q) {
  DataPacket p = q.pkt;
  char log[128];

  // S4: duplikat (origin,seq) -> buang
  if (dupCacheSeen(p.origin, p.seq)) {
    nbrCountDupDrop();   // counter S4 untuk NeighborReport
    LOGF("[RELAY] buang duplikat origin=%u seq=%lu",
         p.origin, (unsigned long)p.seq);
    return;
  }
  dupCachePush(p.origin, p.seq, millis());

  // S5: hop habis -> buang (anti-loop)
  if (p.hop >= HOP_MAX) {
    nbrCountHopDrop();   // counter S5 untuk NeighborReport
    LOGF("[RELAY] buang: hop %u >= %d", p.hop, HOP_MAX);
    return;
  }

  // Gradient pengirim: dari tabel tetangga bila ada
  uint8_t senderGrad = 2;   // default asumsi source
  int8_t si = neighborFind(q.srcMac);
  if (si >= 0 && g_neighbors[si].gradient != 0xFF)
    senderGrad = g_neighbors[si].gradient;

  uint8_t fellStep = FALLBACK_NONE, voidLevel = 0, failCode = FAILCODE_NONE;
  int8_t next = cariNextHop(p.hop, false, senderGrad, q.srcMac,
                            &fellStep, &voidLevel, &failCode, log, sizeof(log));

  // Siapkan paket: nodeId = kita, hop+1 (kita perantara)
  p.nodeId  = MY_ID;
  p.hop     = (uint8_t)(p.hop + 1);
  p.awakeMs = 0;              // relay always-on

  if (next >= 0) {
    uint8_t mode = (fellStep == FALLBACK_NONE) ? MODE_NORMAL : MODE_FALLBACK;
    g_status.mode      = mode;
    g_status.voidLevel = voidLevel;
    g_status.fellStep  = fellStep;

    // === KIRIM KE NEXT-HOP TERPILIH (bukan hardcode sink) — audit #1 ===
    const uint8_t *dst = g_neighbors[next].mac;
    ensurePeer(dst);

    kirimStatus(mode, voidLevel, fellStep, p.origin, failCode);
    delay(5);   // beri jarak agar status sampai lebih dulu

    esp_err_t err = esp_now_send(dst, (uint8_t *)&p, PKT_DATA_LEN);
    LOGF("[RELAY] FORWARD seq=%lu hop=%u -> %s (err_antre=%d) | %s",
         (unsigned long)p.seq, p.hop, namaNode(g_neighbors[next].nodeId),
         (int)err, log);

    if (fellStep >= FALLBACK_L2) txPowerReset(myTxLevel);
  } else if (fellStep == FALLBACK_L4) {
    // === L4: BROADCAST terbatas hop-limit (audit #1) ===
    g_status.mode      = MODE_FALLBACK;
    g_status.voidLevel = voidLevel;
    g_status.fellStep  = fellStep;

    kirimStatus(MODE_FALLBACK, voidLevel, fellStep, p.origin, failCode);
    delay(5);

    // hop sudah dinaikkan di atas -> penerima berikutnya tidak
    // meneruskan lagi bila hop >= HOP_MAX (dibatasi, bukan flooding)
    esp_err_t err = esp_now_send(macBcast, (uint8_t *)&p, PKT_DATA_LEN);
    LOGF("[RELAY] L4 BROADCAST seq=%lu hop=%u (err_antre=%d) | %s",
         (unsigned long)p.seq, p.hop, (int)err, log);

    txPowerReset(myTxLevel);
  } else {
    // Gagal total (bukan L4): paket tidak bisa diteruskan
    g_status.mode      = MODE_FALLBACK;
    g_status.voidLevel = voidLevel;
    g_status.fellStep  = fellStep;
    kirimStatus(MODE_FALLBACK, voidLevel, fellStep, p.origin, failCode);
    LOGF("[RELAY] VOID level 2: TIDAK ADA next-hop (seq=%lu) | %s",
         (unsigned long)p.seq, log);
    if (fellStep >= FALLBACK_L2) txPowerReset(myTxLevel);
  }
}

// ================= SETUP =================
void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println();
  Serial.println("============================================");
  Serial.println("  UAS NODE 1 - RELAY (void level 2, forward)");
  Serial.println("============================================");

  rxQueue = xQueueCreate(16, sizeof(QueuedItem));

  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  delay(100);
  esp_wifi_set_channel(WIFI_CHANNEL, SECOND_CHAN);

  Serial.print("MAC Relay : "); Serial.println(WiFi.macAddress());
  Serial.print("Kanal     : "); Serial.println(WIFI_CHANNEL);

  if (esp_now_init() != ESP_OK) {
    Serial.println("ERROR: esp_now_init gagal");
    Serial.flush();
    delay(3000);   // biarkan log kebaca sebelum reboot
    esp_restart(); // coba ulang via setup() — jangan diam senyap
  }
  lastAliveMs = millis();   // watchdog aktif hanya setelah esp_now_init sukses
  esp_now_register_send_cb(onDataSent);
  esp_now_register_recv_cb(OnDataRecv);

  // Peer: Sink (tujuan forward & status) + broadcast (beacon)
  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, macSink, 6);
  peer.channel = 0; peer.encrypt = false;
  esp_now_add_peer(&peer);
  memcpy(peer.peer_addr, macBcast, 6);
  esp_now_add_peer(&peer);

  int8_t tx0 = 0;
  // Turunkan daya default ke 60 (15 dBm) supaya fallback L2 (boost ke
  // 78 = 19,5 dBm) punya efek NYATA & terlihat di log/CSV.
  esp_wifi_set_max_tx_power(TXP_DEFAULT);
  esp_wifi_get_max_tx_power(&tx0);
  myTxLevel = tx0;
  g_status.txPower = (int16_t)tx0;
  g_status.mode = MODE_NORMAL;

  LOGF("[RELAY] Siap. Gradient=%d, ambang RSSI=%d dBm, TX default=%d -> L2 boost %d",
       MY_GRADIENT, RSSI_THRESHOLD_DBM, myTxLevel, TXP_MAX);
  LOGF("[RELAY] Beacon=%lums, timeout tetangga=%lums",
       (unsigned long)INTERVAL_BEACON_MS,
       (unsigned long)NEIGHBOR_TIMEOUT_MS);
}

// ================= LOOP =================
void loop() {
  uint32_t now = millis();

  // Watchdog self-healing: bila 2 menit tanpa satu pun callback ESP-NOW
  // (onDataSent) berarti radio mati. Restart agar setup() jalankan ulang
  // dan esp_now_init() mencoba kembali. Diam selama setup (lastAliveMs == 0).
  if (lastAliveMs != 0 && now - lastAliveMs > 120000UL) {
    LOGF("[RELAY] WATCHDOG: %lu ms tanpa callback ESP-NOW -> restart",
         (unsigned long)(now - lastAliveMs));
    Serial.flush();
    esp_restart();
  }

  // Balasan active scan source — dari loop(), BUKAN dari callback
  if (scanReplyPending) {
    scanReplyPending = false;
    kirimBeacon(0xA2);
  }

  // Beacon periodik (gradient=1) -> Source pakai utk evaluasi S1/S2
  if (now - lastBeaconMs >= INTERVAL_BEACON_MS) {
    lastBeaconMs = now;
    kirimBeacon(0);
    neighborAge(now);     // buang tetangga yang expired
  }

  // NeighborReport sendiri tiap 5 dtk (broadcast, dari loop — bukan callback)
  if (now - lastNbrMs >= INTERVAL_BEACON_MS) {
    lastNbrMs = now;
    kirimNbr();
  }

  // Teruskan NBR terantre dari recv callback ke sink (DIKIRIM dari loop)
  if (g_nbrFwdLog.pending) {
    g_nbrFwdLog.pending = false;
    LOGF("[RELAY] NBR terima node=%u seq=%u count=%u -> diantre ke loop",
         g_nbrFwdLog.nodeId, g_nbrFwdLog.reportSeq, g_nbrFwdLog.count);
  }
  for (uint8_t i = 0; i < NBR_FWD_LEN; i++) {
    if (!g_nbrFwd[i].valid) continue;
    uint8_t buf[NBR_FWD_MAX];
    uint8_t l = g_nbrFwd[i].len;
    memcpy(buf, g_nbrFwd[i].data, l);
    g_nbrFwd[i].valid = false;
    __sync_synchronize();
    ensurePeer(macSink);
    esp_now_send(macSink, buf, l);
  }

  // Proses antrean: data (forward) & status (teruskan ke sink)
  QueuedItem q;
  if (rxQueue && xQueueReceive(rxQueue, &q, pdMS_TO_TICKS(10)) == pdTRUE) {
    if (q.kind == 'D') {
      teruskanPaket(q);
    } else if (q.kind == 'S') {
      // StatusPacket dari source -> teruskan ke sink (audit #3)
      if (q.status.nodeId != MY_ID) {
        ensurePeer(macSink);
        esp_now_send(macSink, (uint8_t *)&q.status, PKT_STATUS_LEN);
        LOGF("[RELAY] teruskan STATUS node %u (origin %u, mode %u, L%u) ke sink",
             q.status.nodeId, q.status.origin, q.status.mode,
             q.status.fellStep);
      }
    }
  }
}

// ================= NEIGHBOR REPORT — relay (A4) =================
// Dedup lokal: simpan (nodeId, reportSeq) terakhir agar laporan yang sama
// tidak diteruskan ke sink dua kali.
void nbrDedupTouch(uint8_t nodeId, uint8_t reportSeq) {
  for (uint8_t i = 0; i < NBR_DEDUP_LEN; i++) {
    if (g_nbrDedup[i].valid && g_nbrDedup[i].nodeId == nodeId &&
        g_nbrDedup[i].reportSeq == reportSeq)
      return;   // sudah tercatat
  }
  for (uint8_t i = 0; i < NBR_DEDUP_LEN; i++) {
    if (!g_nbrDedup[i].valid) {
      g_nbrDedup[i].valid = true;
      g_nbrDedup[i].nodeId = nodeId;
      g_nbrDedup[i].reportSeq = reportSeq;
      return;
    }
  }
  // Tabel penuh: timpa slot pertama (sederhana, lalu-laluan kecil)
  g_nbrDedup[0].valid = true;
  g_nbrDedup[0].nodeId = nodeId;
  g_nbrDedup[0].reportSeq = reportSeq;
}

// Kirim tabel tetangga relay ke semua pendengar (broadcast). Panjang = 7+12*count.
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
    // Sink (nodeId 0) ikut dilaporkan — bukti link relay<->sink di monitor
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
  LOGF("[RELAY] NBR broadcast seq=%u count=%u len=%u dup=%u hop=%u",
       nr.reportSeq, count, (unsigned)len,
       (unsigned)nr.dupDropped, (unsigned)nr.hopDropped);
}
