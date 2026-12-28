/*
  Sink_Gateway.ino — UAS WSN Multi-hop ESP-NOW (3 node)
  -------------------------------------------------------
  Peran: menerima paket 17 byte, mengecek duplikat (S4), menghitung
  PDR/latensi, MENCATAT status mode/void/fell_step, lalu output
  CSV serial + JSON BLE untuk monitor PC.

  Alur (§3.9 RENCANA_KERJA):
    1. Callback ESP-NOW hanya menaruh paket ke antrean FreeRTOS.
    2. loop(): ambil paket -> dedup -> PDR per origin -> cetak CSV
       (kolom LAMA dipertahankan di depan, kolom BARU ditambah di belakang
        -> monitor lama tidak error, risiko #6 termitigasi).
    3. JSON BLE: field lama + mode, void_level, rssi, tx_power, fell_step.
    4. BEACON SINK: broadcast tiap 5 dtk berisi gradient=0 -> sumber data
       gradient seluruh jaringan (§3.2) + patokan sinkClock (latensi).

  MAC SINK: EC:E3:34:BF:77:D8   Kanal: 1
*/

#include "wsn_common.h"
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLEAdvertising.h>
#include <BLE2902.h>

// ================= KONFIGURASI =================
#define SERVICE_UUID        "12345678-1234-1234-1234-1234567890ab"
#define CHARACTERISTIC_UUID "abcdefab-1234-1234-1234-abcdefabcdef"
#define MAX_NODE            8
#define QUEUE_LEN           20

char jsonBuffer[256];   // diperbesar dari 96 (field bertambah)

// ================= ANTREAN =================
typedef struct {
  DataPacket pkt;
  uint8_t    srcMac[6];
  int8_t     rssi;        // RSSI paket terakhir (S1 mentah utk log)
  bool       isStatus;    // true = ini StatusPacket (bukan data)
  StatusPacket status;
} QueuedPacket;

QueueHandle_t rxQueue;

// statistik per origin (indeks 1..MAX_NODE)
uint32_t maxSeq[MAX_NODE + 1]   = {0};   // seq tertinggi (basis hitung hilang)
uint32_t received[MAX_NODE + 1] = {0};
uint32_t lost[MAX_NODE + 1]     = {0};

// status terakhir PER NODE (dari StatusPacket) + waktu terima
// (sink memilih baris: status origin (source) bila fallback, else forwarder)
typedef struct {
  uint8_t  mode;
  uint8_t  voidLevel;
  uint8_t  fellStep;
  uint8_t  failCode;  // failCode dari StatusPacket terbaru (A4)
  int16_t  txPower;
  uint32_t atMs;      // millis() sink saat status diterima
  bool     valid;
} StatusInfo;

StatusInfo lastStatus[MAX_NODE + 1];
#define STATUS_WINDOW_MS 8000UL   // status masih relevan bila < 8 dtk lalu
#define LATENCI_MAX_MS   60000UL  // latensi wajar < 60 dtk (deteksi jam liar)

uint32_t dupCount[MAX_NODE + 1] = {0};   // duplikat = BUKAN hilang (audit #6)

// ================= NEIGHBOR REPORT — sink lokal (A4) =================
// Tabel tetangga per pelapor (nodeId) dari NeighborReport, dedup per node
// (reportSeq tertinggi, wrap-safe via perbandingan bertanda).
#define NBR_SINK_NODES 8
typedef struct {
  bool        valid;
  bool        pernah;      // pernah terima laporan (penanda tabel terisi)
  uint8_t     nodeId;      // pelapor (1=source, 2=relay)
  uint8_t     reportSeq;   // seq tertinggi terbaru (wrap-safe)
  uint16_t    dupDropped;  // counter S4 kumulatif dari pelapor
  uint16_t    hopDropped;  // counter S5 kumulatif dari pelapor
  uint8_t     count;       // jumlah entri valid
  NbrEntryRep entries[8];
  uint32_t    lastMs;      // waktu terima
} NbrSinkNode;
NbrSinkNode g_nbrSink[NBR_SINK_NODES] = {};
uint32_t lastNbrPrintMs = 0;

// Prototipe
bool nbrSinkUpsert(uint8_t nodeId, uint8_t reportSeq, const NbrEntryRep *entries,
                   uint8_t count, uint16_t dupDropped, uint16_t hopDropped);
void nbrSinkPrint();

// ================= BLE =================
BLEServer *pServer = nullptr;
BLEService *pService = nullptr;
BLECharacteristic *pCharacteristic = nullptr;
bool klienTerhubung = false;

class MyServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer *) override { klienTerhubung = true; }
  void onDisconnect(BLEServer *) override {
    klienTerhubung = false;
    BLEDevice::startAdvertising();
  }
};

// ================= UTIL =================
void formatMac(const uint8_t *mac, char *out, size_t len) {
  snprintf(out, len, "%02X:%02X:%02X:%02X:%02X:%02X",
           mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

// ================= TABEL BEACON LOKAL SINK (A4) =================
// Pandangan sink sendiri: beacon yang didengar dari relay/source
// (RSSI dari info recv) — dilaporkan sebagai [NBR] "node":ID_SINK.
#define NBR_LOCAL_AGE_MS 30000UL
typedef struct {
  bool     valid;
  uint8_t  nodeId;
  int16_t  rssi;
  uint8_t  gradient;
  uint16_t battMv;
  uint8_t  mode;
  uint8_t  voidLevel;
  uint32_t lastMs;
} BeaconView;
BeaconView g_beaconView[MAX_NODE + 1];

void beaconViewUpsert(const BeaconPacket &b, int16_t rssi, uint32_t nowMs) {
  if (b.nodeId == ID_SINK || b.nodeId > MAX_NODE) return;
  BeaconView &v = g_beaconView[b.nodeId];
  v.valid     = true;
  v.nodeId    = b.nodeId;
  v.rssi      = rssi;
  v.gradient  = b.gradient;
  v.battMv    = b.battMv;
  v.mode      = b.mode;
  v.voidLevel = b.voidLevel;
  v.lastMs    = nowMs;
}

// ================= CALLBACK ESP-NOW =================
// --- Penundaan log dari callback (A4) ---
// Dilarang Serial.printf dari recv callback (WiFi task): menabrak print loop()
// di ring buffer UART -> byte NUL menyisip & baris JSON [NBR] rusak.
// Callback cukup menandai; loop() yang mencetak.
typedef struct {
  bool     pending;
  uint8_t  nodeId, reportSeq, count;
  uint16_t dupDropped, hopDropped;
} NbrLogPend;
volatile NbrLogPend g_nbrLogPend = {false, 0, 0, 0, 0, 0};

void OnDataRecv(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  if (len == (int)PKT_DATA_LEN) {
    QueuedPacket qp;
    memset(&qp, 0, sizeof(qp));
    memcpy(&qp.pkt, data, PKT_DATA_LEN);
    memcpy(qp.srcMac, info->src_addr, 6);
    qp.rssi = info->rx_ctrl->rssi;
    qp.isStatus = false;
    xQueueSend(rxQueue, &qp, 0);
  } else if (len == (int)PKT_STATUS_LEN) {
    // Status routing (mode/void/fell_step) dari node, dikirim sebelum data
    QueuedPacket qp;
    memset(&qp, 0, sizeof(qp));
    memcpy(&qp.status, data, PKT_STATUS_LEN);
    memcpy(qp.srcMac, info->src_addr, 6);
    qp.rssi = info->rx_ctrl->rssi;
    qp.isStatus = true;
    xQueueSend(rxQueue, &qp, 0);
  } else if (len == (int)PKT_BEACON_LEN) {
    // Catat pandangan lokal sink dari beacon (A4) — tanpa kirim apa pun
    // di callback (gotcha: dilarang esp_now_send dari recv callback).
    BeaconPacket b;
    memcpy(&b, data, PKT_BEACON_LEN);
    beaconViewUpsert(b, info->rx_ctrl->rssi, millis());
  } else if (len >= (int)PKT_NBR_MIN_LEN) {
    // NeighborReport dari source/relay -> dedup per node (reportSeq tertinggi,
    // wrap-safe), simpan ke tabel lokal, cetak [NBR] JSON tiap 5 dtk.
    NeighborReportPacket nr;
    memset(&nr, 0, sizeof(nr));
    int cp = len < (int)sizeof(nr) ? len : (int)sizeof(nr);
    memcpy(&nr, data, cp);
    uint8_t count = nr.count;
    if (count > 8) count = 8;
    if (7 + 12 * count > (uint16_t)len) return;
    if (nr.nodeId == ID_SINK) return;   // abaikan laporan dari diri sendiri
    // Hanya log bila update benar-benar tersimpan (true) — laporan duplikat
    // (langsung + forward relay) tidak lagi mencetak baris kembar.
    if (nbrSinkUpsert(nr.nodeId, nr.reportSeq, nr.entries, count,
                      nr.dupDropped, nr.hopDropped)) {
      // Tunda log ke loop() — jangan Serial dari recv callback (anti-NUL/rusak)
      g_nbrLogPend.nodeId    = nr.nodeId;
      g_nbrLogPend.reportSeq = nr.reportSeq;
      g_nbrLogPend.count     = count;
      g_nbrLogPend.dupDropped= nr.dupDropped;
      g_nbrLogPend.hopDropped= nr.hopDropped;
      g_nbrLogPend.pending   = true;
    }
  }
  // paket berukuran lain (scan request) diabaikan sink
}

// ================= SETUP =================
void setup() {
  Serial.begin(115200);
  delay(500);

  Serial.println();
  Serial.println("============================================");
  Serial.println("  UAS SINK/GATEWAY - ESP-NOW -> CSV + BLE");
  Serial.println("============================================");

  // Header CSV: kolom LAMA (monitor lama tetap jalan) + kolom BARU di belakang
  Serial.println("ms,origin,seq,node,sensor,batt_mV,awake_ms,hop,"
                 "mode,void_level,rssi_dbm,tx_power,fell_step,latency_ms,"
                 "diterima,hilang,fail_code");

  rxQueue = xQueueCreate(QUEUE_LEN, sizeof(QueuedPacket));

  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  delay(100);
  esp_wifi_set_channel(WIFI_CHANNEL, SECOND_CHAN);

  Serial.print("MAC Sink : ");  Serial.println(WiFi.macAddress());
  Serial.print("Kanal    : ");  Serial.println(WIFI_CHANNEL);

  // ---------- BLE ----------
  BLEDevice::init("ESP32_WSN_Sink");
  pServer = BLEDevice::createServer();
  pServer->setCallbacks(new MyServerCallbacks());
  pService = pServer->createService(SERVICE_UUID);
  pCharacteristic = pService->createCharacteristic(
      CHARACTERISTIC_UUID,
      BLECharacteristic::PROPERTY_READ | BLECharacteristic::PROPERTY_NOTIFY);
  BLE2902 *pCCCD = new BLE2902();
  pCCCD->setAccessPermissions(ESP_GATT_PERM_READ | ESP_GATT_PERM_WRITE);
  pCharacteristic->addDescriptor(pCCCD);
  pCharacteristic->setValue("Sink siap");
  pService->start();
  BLEAdvertising *pAdvertising = BLEDevice::getAdvertising();
  pAdvertising->addServiceUUID(SERVICE_UUID);
  pAdvertising->setScanResponse(true);
  pAdvertising->setMinInterval(0x20);
  pAdvertising->setMaxInterval(0x40);
  BLEDevice::startAdvertising();

  // ---------- ESP-NOW ----------
  if (esp_now_init() != ESP_OK) {
    Serial.println("ERROR: esp_now_init gagal -> reboot dalam 3 dtk");
    Serial.flush();
    delay(3000);
    esp_restart();          // JANGAN return senyap: sink tetap memanggil
                            // loop() tanpa ESP-NOW -> tidak pernah menerima
                            // apa pun selamanya tanpa jejak di log.
  }
  esp_now_register_recv_cb(OnDataRecv);

  // Sink juga kirim BEACON gradient=0 (§3.2) — perlu peer broadcast
  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, macBcast, 6);
  peer.channel = 0;
  peer.encrypt = false;
  esp_now_add_peer(&peer);

  Serial.println("[SINK] Siap. Menunggu paket (beacon gradient=0 aktif)...");
  Serial.println("============================================");
}

// ================= LOOP =================
uint32_t lastBeaconMs = 0;

void kirimBeaconSink() {
  BeaconPacket b;
  b.nodeId      = ID_SINK;
  b.gradient    = 0;                    // SINK = 0 (sumber gradient)
  b.battMv      = 0;                    // sink (USB) — tidak dievaluasi S3
  b.mode        = MODE_NORMAL;
  b.voidLevel   = 0;
  b.txPower     = 0;
  b.uptimeMs    = millis();             // JAM SINK (patokan latensi)
  b.flags       = BEACON_TIME_SINKCLK;  // beri tahu relay/source: ini jam sink
  esp_now_send(macBcast, (uint8_t *)&b, PKT_BEACON_LEN);
}

void loop() {
  // --- beacon sink tiap 5 dtk (gradient=0) ---
  if (millis() - lastBeaconMs >= INTERVAL_BEACON_MS) {
    lastBeaconMs = millis();
    kirimBeaconSink();
  }

  // Log NBR tertunda dari recv callback (dicetak di sini, bukan di callback)
  if (g_nbrLogPend.pending) {
    NbrLogPend lp;
    lp.nodeId = g_nbrLogPend.nodeId; lp.reportSeq = g_nbrLogPend.reportSeq;
    lp.count = g_nbrLogPend.count;   lp.dupDropped = g_nbrLogPend.dupDropped;
    lp.hopDropped = g_nbrLogPend.hopDropped;
    g_nbrLogPend.pending = false;
    LOGF("[SINK] NBR terima node=%u seq=%u count=%u dup=%u hop=%u",
         lp.nodeId, lp.reportSeq, lp.count, lp.dupDropped, lp.hopDropped);
  }

  // Cetak tabel tetangga lokal [NBR] JSON tiap 5 dtk (A4)
  if (millis() - lastNbrPrintMs >= INTERVAL_BEACON_MS) {
    lastNbrPrintMs = millis();
    nbrSinkPrint();
  }

  QueuedPacket qp;
  if (xQueueReceive(rxQueue, &qp, pdMS_TO_TICKS(10)) != pdTRUE) return;

  // ---- Paket STATUS: simpan keputusan routing per node pengirim ----
  if (qp.isStatus) {
    uint8_t id = qp.status.nodeId;
    if (id >= 1 && id <= MAX_NODE) {
      StatusInfo &s = lastStatus[id];
      s.mode      = qp.status.mode;
      s.voidLevel = qp.status.voidLevel;
      s.fellStep  = qp.status.fellStep;
      s.failCode  = qp.status.failCode;
      s.txPower   = qp.status.txPower;
      s.atMs      = millis();
      s.valid     = true;
      if (qp.status.mode == MODE_FALLBACK) {
        LOGF("[SINK] STATUS: node %u origin %u mode=FALLBACK void_level=%u fell_step=L%u fail=%u tx=%d",
             id, qp.status.origin, qp.status.voidLevel,
             qp.status.fellStep, qp.status.failCode, qp.status.txPower);
      }
    }
    return;
  }

  DataPacket p = qp.pkt;
  uint8_t origin = p.origin;
  if (origin < 1 || origin > MAX_NODE) origin = p.nodeId;
  if (origin < 1 || origin > MAX_NODE) {
    LOGF("[SINK] origin tidak valid: %u", p.origin);
    return;
  }

  // ---- S4: duplikat (origin,seq) -> buang, dihitung TERPISAH ----
  // (duplikat BUKAN paket hilang — audit #6)
  bool dup = dupCacheSeen(origin, p.seq);
  dupCachePush(origin, p.seq, millis());
  if (dup) dupCount[origin]++;

  // ---- PDR per origin: hilang = loncatan ke seq MAKSIMUM ----
  // Pakai maxSeq (bukan urutan terima) agar tahan out-of-order —
  // seq 5 tiba sebelum 4 tidak menghitung 4 sebagai hilang (audit C).
  if (!dup) {
    if (p.seq > maxSeq[origin]) {
      if (received[origin] > 0 && p.seq > maxSeq[origin] + 1)
        lost[origin] += p.seq - maxSeq[origin] - 1;
      maxSeq[origin] = p.seq;
    }
    received[origin]++;
  }

  // ---- latensi end-to-end HANYA bila srcMs dalam jam sink ----
  // (srcMs=0 berarti source belum sinkron beacon -> latensi tak valid;
  //  batas 60 dtk menangkap sisa jam liar — audit #5)
  int32_t latency = -1;
  if (p.srcMs != 0) {
    int32_t d = (int32_t)(millis() - p.srcMs);
    if (d >= 0 && d <= (int32_t)LATENCI_MAX_MS) latency = d;
  }

  // ---- pemilihan status utk baris ini ----
  // Kumpulkan status segar dari ORIGIN (source) & FORWARDER (p.nodeId).
  // ATURAN: FALLBACK MENANG — void di node mana pun (level 1 di source
  // ATAU level 2 di relay) tidak boleh tertimpa status normal node lain;
  // bila keduanya fallback, pakai void_level lalu fell_step terbesar
  // (pemulihan paling ekstrem = cerita jalur paket paling jujur).
  auto statusFresh = [&](uint8_t id) -> StatusInfo * {
    if (id < 1 || id > MAX_NODE) return nullptr;
    StatusInfo &s = lastStatus[id];
    if (!s.valid) return nullptr;
    if (millis() - s.atMs > STATUS_WINDOW_MS) return nullptr;
    return &s;
  };
  StatusInfo *stOrigin  = statusFresh(origin);
  StatusInfo *stForward = statusFresh(p.nodeId);
  StatusInfo *st = nullptr;
  if (stOrigin && stOrigin->mode == MODE_FALLBACK) st = stOrigin;
  if (stForward && stForward->mode == MODE_FALLBACK &&
      (!st || stForward->voidLevel > st->voidLevel ||
       (stForward->voidLevel == st->voidLevel &&
        stForward->fellStep > st->fellStep)))
    st = stForward;
  if (st == nullptr) st = stOrigin ? stOrigin : stForward;

  uint8_t vMode = st ? st->mode : 0xFF;      // 0xFF = belum diketahui
  uint8_t vVoid = st ? st->voidLevel : 0;
  uint8_t vFell = st ? st->fellStep : 0;
  uint8_t vFail = st ? st->failCode : FAILCODE_NONE;
  int16_t vTx   = st ? st->txPower : 0;
  const char *modeStr = (vMode == 0xFF) ? "unknown"
                     : (vMode == MODE_FALLBACK ? "fallback" : "normal");

  // ---- CSV: kolom lama dulu, kolom baru belakangan ----
  Serial.printf("%lu,%u,%u,%u,%u,%u,%u,%u,%s,%u,%d,%d,%u,%ld,%lu,%lu,%u\n",
                (unsigned long)millis(),
                (unsigned)origin, (unsigned)p.seq, (unsigned)p.nodeId,
                (unsigned)p.sensor, (unsigned)p.battMv, (unsigned)p.awakeMs,
                (unsigned)p.hop,
                modeStr, (unsigned)vVoid,
                (int)qp.rssi, (int)vTx, (unsigned)vFell,
                (long)latency,
                (unsigned long)received[origin],
                (unsigned long)lost[origin],
                (unsigned)vFail);

  // ---- JSON BLE (field lama + baru) ----
  snprintf(jsonBuffer, sizeof(jsonBuffer),
           "{\"node\":%u,\"origin\":%u,\"seq\":%u,\"val_ldr\":%u,"
           "\"batt_mV\":%u,\"awake_ms\":%u,\"hop\":%u,"
           "\"mode\":%s,\"void_level\":%u,\"rssi\":%d,"
           "\"tx_power\":%d,\"fell_step\":%u,\"latency_ms\":%ld,"
           "\"recv\":%lu,\"lost\":%lu,\"dup\":%lu,\"ts\":%lu,"
           "\"fail_code\":%u}",
           (unsigned)p.nodeId, (unsigned)origin, (unsigned)p.seq,
           (unsigned)p.sensor, (unsigned)p.battMv, (unsigned)p.awakeMs,
           (unsigned)p.hop,
           modeStr, (unsigned)vVoid, (int)qp.rssi,
           (int)vTx, (unsigned)vFell, (long)latency,
           (unsigned long)received[origin],
           (unsigned long)lost[origin],
           (unsigned long)dupCount[origin], (unsigned long)millis(),
           (unsigned)vFail);

  if (klienTerhubung) {
    pCharacteristic->setValue(jsonBuffer);
    pCharacteristic->notify();
  }
}

// ================= NEIGHBOR REPORT — sink (A4) =================
// Dedup per node: simpan hanya reportSeq TERBARU (wrap-safe). reportSeq
// uint8_t -> bandingkan dgn perbandingan bertanda: (int8_t)(baru - lama) > 0
// berarti `baru` lebih baru (tahan wrap 255->0).
bool nbrSinkUpsert(uint8_t nodeId, uint8_t reportSeq, const NbrEntryRep *entries,
                   uint8_t count, uint16_t dupDropped, uint16_t hopDropped) {
  // cari slot berdasarkan nodeId
  int8_t slot = -1;
  for (uint8_t i = 0; i < NBR_SINK_NODES; i++) {
    if (g_nbrSink[i].valid && g_nbrSink[i].nodeId == nodeId) { slot = (int8_t)i; break; }
  }
  if (slot < 0) {
    // cari slot kosong
    for (uint8_t i = 0; i < NBR_SINK_NODES; i++) {
      if (!g_nbrSink[i].valid) { slot = (int8_t)i; break; }
    }
    if (slot < 0) return false;   // tabel penuh
    g_nbrSink[slot].valid = true;
    g_nbrSink[slot].nodeId = nodeId;
  }
  NbrSinkNode &n = g_nbrSink[slot];
  // Laporan PERTAMA dari node ini selalu diterima apa pun seq-nya.
  // (Bug lama: (int8_t)(151-0) = -105 < 0 -> laporan pertama dengan seq>=128
  //  ditolak selamanya, tabel permanen seq=0 n=[].)
  bool pertama = !n.pernah;
  // Terima bila seq lebih baru (wrap-safe, hanya valid utk selisih <128;
  // jarak antar laporan berurutan hanya beberapa detik -> aman).
  bool terbaru = pertama || ((int8_t)(reportSeq - n.reportSeq) > 0);
  if (terbaru) {
    n.reportSeq = reportSeq;
    n.dupDropped = dupDropped;
    n.hopDropped = hopDropped;
    n.count = count;
    memcpy(n.entries, entries, sizeof(NbrEntryRep) * count);
    n.lastMs = millis();
    n.pernah = true;
  }
  // true = update tersimpan (caller mencetak log); false = dup/lama (senyap)
  return terbaru;
}

void nbrSinkPrint() {
  // Cetak laporan [NBR] — format KONTRAK monitor (A4), satu baris per pelapor:
  //   [NBR] {"node":N,"seq":S,"dup":D,"hop":H,
  //          "n":[[nodeId,rssi,gradient,battMv,ageMs,mode,voidLevel],...]}
  uint32_t now = millis();

  // 1) Laporan NeighborReport yang diterima dari source/relay
  for (uint8_t i = 0; i < NBR_SINK_NODES; i++) {
    if (!g_nbrSink[i].valid) continue;
    // Lewati entri basi (belum di-update laporan baru sejak NBR_LOCAL_AGE_MS)
    // agar [NBR] tidak mencetak seq beku seolah node masih hidup.
    if (now - g_nbrSink[i].lastMs > NBR_LOCAL_AGE_MS) continue;
    NbrSinkNode &n = g_nbrSink[i];
    Serial.print("[NBR] {\"node\":");
    Serial.print((unsigned)n.nodeId);
    Serial.print(",\"seq\":");
    Serial.print((unsigned)n.reportSeq);
    Serial.print(",\"dup\":");
    Serial.print((unsigned)n.dupDropped);
    Serial.print(",\"hop\":");
    Serial.print((unsigned)n.hopDropped);
    Serial.print(",\"n\":[");
    for (uint8_t e = 0; e < n.count; e++) {
      if (e) Serial.print(",");
      Serial.print("[");
      Serial.print((unsigned)n.entries[e].nodeId);
      Serial.print(",");
      Serial.print((int)n.entries[e].rssi);
      Serial.print(",");
      Serial.print((unsigned)n.entries[e].gradient);
      Serial.print(",");
      Serial.print((unsigned)n.entries[e].battMv);
      Serial.print(",");
      Serial.print((unsigned long)n.entries[e].ageMs);
      Serial.print(",");
      Serial.print((unsigned)n.entries[e].mode);
      Serial.print(",");
      Serial.print((unsigned)n.entries[e].voidLevel);
      Serial.print("]");
    }
    Serial.println("]}");
  }

  // 2) Pandangan LOKAL sink (beacon yang didengar, aging NBR_LOCAL_AGE_MS)
  bool adaLokal = false;
  for (uint8_t id = 0; id <= MAX_NODE; id++) {
    BeaconView &v = g_beaconView[id];
    if (!v.valid || v.nodeId == ID_SINK) continue;
    if (now - v.lastMs > NBR_LOCAL_AGE_MS) continue;   // basi -> jangan laporkan
    if (!adaLokal) {
      Serial.print("[NBR] {\"node\":");
      Serial.print((unsigned)ID_SINK);
      Serial.print(",\"seq\":0,\"dup\":0,\"hop\":0,\"n\":[");
      adaLokal = true;
    } else {
      Serial.print(",");
    }
    Serial.print("[");
    Serial.print((unsigned)v.nodeId);
    Serial.print(",");
    Serial.print((int)v.rssi);
    Serial.print(",");
    Serial.print((unsigned)v.gradient);
    Serial.print(",");
    Serial.print((unsigned)v.battMv);
    Serial.print(",");
    Serial.print((unsigned long)(now - v.lastMs));
    Serial.print(",");
    Serial.print((unsigned)v.mode);
    Serial.print(",");
    Serial.print((unsigned)v.voidLevel);
    Serial.print("]");
  }
  if (adaLokal) Serial.println("]}");
}
