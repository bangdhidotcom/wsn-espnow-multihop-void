/*
  wsn_common.cpp — implementasi modul bersama (lihat wsn_common.h)
  Diproses otomatis oleh Arduino IDE bila file berada di folder sketch.
*/

#include "wsn_common.h"

NeighborEntry g_neighbors[NEIGHBOR_MAX];
uint8_t       g_neighborCount = 0;

DupEntry g_dupCache[DUP_CACHE_LEN];
uint8_t  g_dupHead = 0;

// Counter pembuangan S4/S5 (per-node, untuk isi NeighborReport), saturating 65535.
uint16_t g_dupDropped = 0;
uint16_t g_hopDropped = 0;

void nbrCountDupDrop() {   // S4: data diterima tapi dibuang (duplikat)
  if (g_dupDropped < 65535) g_dupDropped++;
}

void nbrCountHopDrop() {   // S5: data diterima tapi dibuang (hop habis)
  if (g_hopDropped < 65535) g_hopDropped++;
}

NodeStatus g_status = {MODE_NORMAL, 0, FALLBACK_NONE, 0};

// Sinkronisasi jam sink (latensi end-to-end valid)
int64_t g_sinkTimeOffset = 0;
bool    g_sinkTimeValid  = false;

uint32_t sinkClockNow() {
  return (uint32_t)((int64_t)millis() + g_sinkTimeOffset);
}

void sinkClockSync(uint32_t sinkMs) {
  // offset = jamSink - jamLokal (satu arah, delay ~1 ms -> cukup praktikum)
  g_sinkTimeOffset = (int64_t)sinkMs - (int64_t)millis();
  g_sinkTimeValid  = true;
}

// ============================================================
// Tabel tetangga
// ============================================================
int8_t neighborFind(const uint8_t *mac) {
  for (uint8_t i = 0; i < g_neighborCount; i++) {
    if (memcmp(g_neighbors[i].mac, mac, 6) == 0) return (int8_t)i;
  }
  return -1;
}

void neighborUpsert(const uint8_t *mac, uint8_t nodeId, int16_t rssi,
                    uint8_t gradient, uint16_t battMv,
                    uint8_t mode, uint8_t voidLevel, uint8_t txPower) {
  int8_t idx = neighborFind(mac);
  uint32_t now = millis();

  if (idx < 0) {
    if (g_neighborCount >= NEIGHBOR_MAX) {
      // buang yang paling tua
      uint8_t oldest = 0;
      for (uint8_t i = 1; i < NEIGHBOR_MAX; i++)
        if (g_neighbors[i].lastSeenMs < g_neighbors[oldest].lastSeenMs) oldest = i;
      idx = (int8_t)oldest;
    } else {
      idx = (int8_t)g_neighborCount++;
    }
    memset(&g_neighbors[idx], 0, sizeof(NeighborEntry));
    memcpy(g_neighbors[idx].mac, mac, 6);
    g_neighbors[idx].nodeId = nodeId;
    g_neighbors[idx].rssi   = rssi;          // bacaan pertama langsung pakai
  } else {
    // EMA: rssi = 0.75*lama + 0.25*baru (stabil di ruang kelas)
    g_neighbors[idx].rssi = (int16_t)((g_neighbors[idx].rssi * 3 + rssi) / 4);
  }

  g_neighbors[idx].lastSeenMs    = now;
  if (battMv)            g_neighbors[idx].battMv = battMv;
  if (gradient != 0xFF)  g_neighbors[idx].gradient = gradient;
  g_neighbors[idx].mode        = mode;
  g_neighbors[idx].voidLevel   = voidLevel;
  g_neighbors[idx].txPower     = txPower;
}

void neighborAge(uint32_t nowMs) {
  for (uint8_t i = 0; i < g_neighborCount; i++) {
    if (nowMs - g_neighbors[i].lastSeenMs > NEIGHBOR_TIMEOUT_MS) {
      // swap with last
      g_neighbors[i] = g_neighbors[g_neighborCount - 1];
      g_neighborCount--;
      i--;
    }
  }
}

// ============================================================
// Cache duplikat S4
// ============================================================
void dupCachePush(uint8_t origin, uint32_t seq, uint32_t nowMs) {
  g_dupCache[g_dupHead].origin  = origin;
  g_dupCache[g_dupHead].seq     = seq;
  g_dupCache[g_dupHead].seenMs  = nowMs;
  g_dupHead = (uint8_t)((g_dupHead + 1) % DUP_CACHE_LEN);
}

bool dupCacheSeen(uint8_t origin, uint32_t seq) {
  for (uint8_t i = 0; i < DUP_CACHE_LEN; i++) {
    if (g_dupCache[i].seq == seq && g_dupCache[i].origin == origin &&
        g_dupCache[i].seenMs != 0) {
      return true;
    }
  }
  return false;
}

// ============================================================
// Evaluasi 5 syarat kelayakan (S1..S5)
// ============================================================
bool evaluateCandidate(const NeighborEntry *cand, const EvalContext *ctx,
                       uint8_t hop, bool isDup, char *detail, size_t detailLen,
                       uint8_t *failCode) {
  auto setCode = [&](uint8_t code) {
    if (failCode != nullptr) *failCode = code;
  };

  // S5: anti-loop — hop < HOP_MAX
  if (hop >= HOP_MAX) {
    snprintf(detail, detailLen, "S5 gagal: hop %u >= %u", hop, HOP_MAX);
    setCode(5);
    return false;
  }

  // S4: bukan duplikat
  if (isDup) {
    snprintf(detail, detailLen, "S4 gagal: duplikat (origin,seq)");
    setCode(4);
    return false;
  }

  // S1: kualitas link — RSSI >= ambang (ambang bisa dilonggarkan L1)
  if (cand->rssi < ctx->rssiLimit) {
    snprintf(detail, detailLen, "S1 gagal: RSSI %d < %d",
             cand->rssi, ctx->rssiLimit);
    setCode(1);
    return false;
  }

  // S2: gradient lebih baik (lebih dekat ke sink dari pengirim)
  //     -> hanya dibatalkan oleh fallback L3
  if (!ctx->relaxGradient && cand->gradient >= ctx->senderGradient) {
    snprintf(detail, detailLen, "S2 gagal: gradient %u >= kirim %u",
             cand->gradient, ctx->senderGradient);
    setCode(2);
    return false;
  }

  // S3: energi cukup — battMv >= 3300 (0 = belum diketahui -> dianggap lolos
  //     agar node yang belum sempat beacon tidak langsung divoid-kan)
  if (cand->battMv != 0 && cand->battMv < BATT_MIN_MV) {
    snprintf(detail, detailLen, "S3 gagal: energi %u mV < %d",
             cand->battMv, BATT_MIN_MV);
    setCode(3);
    return false;
  }

  setCode(0);
  snprintf(detail, detailLen, "LOLOS semua (S1..S5)");
  return true;
}

// ============================================================
// Daya pancar (L2)
// ============================================================
int16_t txPowerBoost() {
  int8_t before = 0;
  esp_wifi_get_max_tx_power(&before);
  esp_wifi_set_max_tx_power(78);   // 78 * 0.25 dBm = 19.5 dBm (maks ESP32)
  g_status.txPower = 78;
  return before;
}

void txPowerReset(int16_t level) {
  if (level > 0) esp_wifi_set_max_tx_power((int8_t)level);
  g_status.txPower = level;
}
