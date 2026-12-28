#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wsn_web.py — Monitor WSN versi Web (pengganti TUI Textual yang bermasalah).
Satu file Python, stdlib ONLY (flask TIDAK terpasang), offline, Windows + Python 3.

Arsitektur:
  * ThreadingHTTPServer di port --web-port (default 8777).
  * MonitorState (thread-safe via Lock): semua state + logika ported dari
    wsn_global_monitor.py (parse_payload, parse_sink_csv, NodeRecord, _zona_rssi,
    _fail_display, _RE_SINK_STATUS, _fmt, _fmt_umur, _nama_node, RATE_WINDOW,
    HISTORY_LEN, wsn_db ingest, dll.).
  * Thread pembaca serial (pyserial): DTR/RTS=False (aturan empiris project),
    baca baris -> state.handle_line("serial", text, None).
  * Mode REPLAY (--replay FILE): baca file CSV auto-log (header time,source,payload)
    atau file payload mentah per baris; --replay-speed baris/detik, loop default.
  * Endpoint: GET /, /api/state, /api/ports, POST /api/connect, /api/disconnect,
    /api/scenario, /api/autolog, GET /api/export.
  * HTML/CSS/JS embedded (tanpa CDN/eksternal), tema gelap, font monospace,
    semua panel selalu terlihat (scroll vertikal, tidak terpotong horizontal).
"""

from __future__ import annotations

import argparse
import csv
import html as html_mod
import json
import os
import re
import sys
import threading
import time
import webbrowser
from collections import deque
from dataclasses import dataclass, field
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from typing import Any, Deque, Dict, List, Optional, Tuple

# --------------------------------------------------------------------------
#  Impor modul monitor TUI (logika dipakai ulang; TUI itu sendiri tidak dijalankan)
# --------------------------------------------------------------------------
_HERE = os.path.dirname(os.path.abspath(__file__))          # E:\wsn-praktikum\UAS
_ROOT = os.path.dirname(_HERE)                              # E:\wsn-praktikum
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
import wsn_global_monitor as mon  # noqa: E402

_TOOLS_DIR = os.path.join(_HERE, "tools")
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)
try:
    import wsn_db as _wsn_db  # noqa: E402
    WSNDB_OK = True
except Exception:                                           # pragma: no cover
    WSNDB_OK = False
    _wsn_db = None

try:
    import serial as _serial_mod
    from serial.tools import list_ports
    PYSERIAL_OK = True
except Exception:                                           # pragma: no cover
    PYSERIAL_OK = False
    _serial_mod = None
    list_ports = None

try:
    from bleak import BleakScanner, BleakClient
    BLEAK_OK = True
except Exception:                                           # pragma: no cover
    BLEAK_OK = False
    BleakScanner = None
    BleakClient = None

DB_PATH = os.path.join(_HERE, "data", "uas_wsn.db")
DEFAULT_WEB_PORT = 8777
DEFAULT_BAUD = 115200
LOG_MAX = 500
REPLAY_DEFAULT_SPEED = 50.0  # baris/detik
SCENARIO_OPTIONS = [
    ("(DB mati)", "off"),
    ("T1_normal", "T1_normal"),
    ("T2_void_l1", "T2_void_l1"),
    ("T3_void_l2", "T3_void_l2"),
    ("T1_run2", "T1_run2"),
    ("T2_void_l1_run2", "T2_void_l1_run2"),
    ("T3_void_l2_run2", "T3_void_l2_run2"),
]


# ==========================================================================
#  STATE (thread-safe) — port logika murni dari wsn_global_monitor.py
# ==========================================================================
class MonitorState:
    """Semua state monitor WSN, aman diakses dari banyak thread (HTTP +
    worker serial/replay) melalui self._lock."""

    def __init__(self, db_path: str = DB_PATH) -> None:
        self._lock = threading.Lock()
        self.db_path = db_path

        # --- node state ---
        self.nodes: Dict[str, mon.NodeRecord] = {}
        self._filter: str = ""

        # --- log (ringbuffer 500 terakhir) ---
        self._log: List[Dict[str, Any]] = []
        self._log_seq = 0  # counter monoton naik untuk dedup log di client

        # --- statistik ringkas ---
        self._stat: Dict[str, Any] = {
            "normal": 0, "fallback": 0,
            "void1": 0, "void2": 0,
            "L1": 0, "L2": 0, "L3": 0, "L4": 0,
            "via_relay": 0, "via_direct": 0,
            "lats": deque(maxlen=500), "rssis": deque(maxlen=500),
        }
        self._last_seq_seen: Dict[str, int] = {}
        self._last_status_key: Dict[str, Tuple] = {}
        self._events: Deque[str] = deque(maxlen=50)

        # --- [NBR] tetangga ---
        self._neighbors: Dict[int, Dict[str, Any]] = {}

        # --- anti-banjir baris sampah ---
        self._junk_total = 0
        self._junk_window = 0
        self._junk_last_report = 0.0
        self._last_unparse = ""
        self._last_unparse_t = 0.0

        # --- DB (scenario) ---
        self.scenario = ""
        self._db_conn = None
        self._db_n = 0
        self._db_err = 0

        # --- auto-log CSV ---
        self._autolog_fh = None
        self._autolog_path: Optional[str] = None

        # --- koneksi / mode ---
        self._connected = False
        self._active_mode = "-"
        self._active_target = "-"
        self._total_packets = 0
        self._arrivals: Deque[float] = deque(maxlen=512)
        self._started_at = time.time()

        # --- serial worker ---
        self._serial_port_obj = None
        self._serial_thread: Optional[threading.Thread] = None
        self._serial_stop: Optional[threading.Event] = None

        # --- BLE worker ---
        self._ble_thread: Optional[threading.Thread] = None
        self._ble_stop: Optional[threading.Event] = None

    # ------------------------------------------------------------------
    #  Entry point utama: satu baris masuk dari serial / replay
    # ------------------------------------------------------------------
    def handle_line(self, source: str, text: Optional[str],
                    rssi: Optional[int]) -> None:
        with self._lock:
            self._handle_line_impl(source, text, rssi)

    def _now_str(self) -> str:
        return time.strftime("%H:%M:%S")

    # ------------------------------------------------------------------
    #  logging internal (level info/ok/warn/err/packet)
    # ------------------------------------------------------------------
    def _log_add(self, level: str, msg: str) -> None:
        entry = {"seq": self._log_seq, "t": self._now_str(), "level": level, "msg": msg}
        self._log_seq += 1
        self._log.append(entry)
        if len(self._log) > LOG_MAX:
            self._log = self._log[-LOG_MAX:]

    def log_info(self, m: str) -> None:
        self._log_add("info", m)

    def log_ok(self, m: str) -> None:
        self._log_add("ok", m)

    def log_warn(self, m: str) -> None:
        self._log_add("warn", m)

    def log_err(self, m: str) -> None:
        self._log_add("err", m)

    def log_packet(self, m: str) -> None:
        self._log_add("packet", m)

    # ------------------------------------------------------------------
    #  Ported _handle_line_impl — state murni, TANPA panggilan widget
    # ------------------------------------------------------------------
    def _handle_line_impl(self, source: str, text: Optional[str],
                          rssi: Optional[int]) -> None:
        # Guard byte kotor serial (◆◆◆ saat boot/reset sink).
        cleaned = re.sub(r"[^\x20-\x7E]", "", text or "")
        if cleaned != (text or ""):
            if not cleaned.strip():
                return                      # baris murni sampah -> buang
            text = cleaned

        # Guard sumber aktif: abaikan baris dari sumber yang tidak aktif.
        aktif = self._active_mode
        if aktif in ("ble", "serial") and source != aktif:
            return

        # Tulis ke DB uji bila scenario aktif (serial & replay sama).
        self._db_ingest(text)

        # --- Baris [NBR] tabel tetangga (JSON) ---
        if text.startswith("[NBR] "):
            self._autolog_row(source, text)
            self._handle_nbr(text[len("[NBR] "):], source)
            return

        # --- Baris event [SINK] STATUS (fallback) -> riwayat ---
        m = mon._RE_SINK_STATUS.search(text) if text else None
        if m and m.group(4) == "FALLBACK":
            self._autolog_row(source, text)
            self._push_event(
                f"{mon._nama_node(m.group(1))} · VOID level-{m.group(3)} → "
                f"fallback L{m.group(5)} · tx={m.group(6)}")
            self.log_warn(f"[{source.upper()}] {text}")
            return

        rec = mon.parse_payload(text, source=source, rssi=rssi)
        if rec is None:
            rec = mon.parse_sink_csv(text)
        if rec is None:
            # Bukan data. Klasifikasi dulu, baru tampilkan (anti banjir sampah).
            self._junk_total += 1
            self._junk_window += 1
            nowu = time.time()
            if text.startswith("[") or text.startswith("ms,"):
                if (text != self._last_unparse
                        or nowu - self._last_unparse_t >= 1.0):
                    self.log_info(f"[{source.upper()}] {text}")
                    self._last_unparse = text
                    self._last_unparse_t = nowu
                    self._junk_window = 0
            else:
                if nowu - self._junk_last_report >= 5.0:
                    self.log_warn(
                        f"[SERIAL] {self._junk_window} baris sampah/s fragment "
                        f"dibuang (kumulatif {self._junk_total})")
                    self._junk_last_report = nowu
                    self._junk_window = 0
            return

        now = time.time()
        self._arrivals.append(now)
        self._total_packets += 1
        # Auto-log semua baris (data + event).
        self._autolog_row(source, text)

        # Dedup seq via _last_seq_seen (L4 broadcast bisa dobel per seq).
        seq_key = rec.raw.split(",")[2] if "," in rec.raw else None
        uniq = True
        if seq_key is not None and seq_key.isdigit():
            okey = rec.origin if rec.origin != "-" else rec.node_id
            if self._last_seq_seen.get(okey) == int(seq_key):
                uniq = False
            else:
                self._last_seq_seen[okey] = int(seq_key)

        if uniq:
            s = self._stat
            if rec.mode == "fallback":
                s["fallback"] += 1
                if rec.void_level == "1":
                    s["void1"] += 1
                elif rec.void_level == "2":
                    s["void2"] += 1
                step = rec.fell_step
                if step in ("1", "2", "3", "4"):
                    s[f"L{step}"] += 1
            else:
                s["normal"] += 1
            if rec.via == "1" or rec.hop == "1":
                s["via_relay"] += 1
            else:
                s["via_direct"] += 1
            try:
                lat = int(float(rec.latency_ms))
                if 0 <= lat <= 60000:
                    s["lats"].append(lat)
            except (ValueError, TypeError):
                pass
            if rec.rssi is not None:
                s["rssis"].append(rec.rssi)

            # Deteksi perubahan status -> event riwayat.
            okey = rec.origin if rec.origin != "-" else rec.node_id
            st_key = (rec.mode, rec.void_level, rec.fell_step)
            if self._last_status_key.get(okey) != st_key:
                self._last_status_key[okey] = st_key
                if rec.mode == "fallback":
                    via_txt = ("langsung (tanpa relay)"
                               if rec.via in ("2", rec.origin)
                               else f"via {mon._nama_node(rec.via)}")
                    self._push_event(
                        f"{mon._nama_node(okey)} · VOID level-{rec.void_level} → "
                        f"fallback L{rec.fell_step} · {via_txt}")

        # Merge record lama vs baru (L1532-1580 monitor).
        key = rec.node_id
        existing = self.nodes.get(key)
        if existing is None:
            rec.packets = 1
            rec.first_seen = now
            rec.last_seen = now
            rec.arrivals.append(now)
            if rec.numeric is not None:
                rec.history.append(rec.numeric)
            self.nodes[key] = rec
            self.log_packet(
                f"[{source.upper()}] {mon._nama_node(key)} MUNCUL -> "
                f"{rec.sensor_type}={rec.value}")
        else:
            existing.value = rec.value
            existing.sensor_type = rec.sensor_type
            existing.mode = rec.mode
            existing.timestamp = rec.timestamp
            existing.numeric = rec.numeric
            existing.last_seen = now
            existing.packets += 1
            existing.source = source
            existing.raw = rec.raw
            existing.arrivals.append(now)
            if rec.origin != "-":
                existing.origin = rec.origin
            if rec.hop != "-":
                existing.hop = rec.hop
            if rec.void_level != "-":
                existing.void_level = rec.void_level
            if rec.fell_step != "-":
                existing.fell_step = rec.fell_step
            if rec.tx_power != "-":
                existing.tx_power = rec.tx_power
            if rec.latency_ms != "-":
                existing.latency_ms = rec.latency_ms
            if rec.route != "-":
                existing.route = rec.route
            if rec.via != "-":
                existing.via = rec.via
            if rec.batt != "-":
                existing.batt = rec.batt
            if rec.recv >= 0:
                existing.recv = rec.recv
            if rec.lost >= 0:
                existing.lost = rec.lost
            if rec.numeric is not None:
                existing.history.append(rec.numeric)
            if rec.rssi is not None:
                existing.rssi = rec.rssi
            self.log_packet(
                f"[{source.upper()}] {mon._nama_node(key)} | "
                f"{existing.sensor_type}={existing.value} | "
                f"mode={existing.mode} | via "
                f"{mon._nama_node(existing.via) if existing.via in ('1', '2') else existing.via}")

    # ------------------------------------------------------------------
    #  [NBR]
    # ------------------------------------------------------------------
    def _handle_nbr(self, payload: str, source: str) -> None:
        try:
            obj = json.loads(payload)
        except Exception as e:
            self.log_err(f"[NBR] gagal parse JSON ({type(e).__name__}): "
                         f"{payload[:80]}")
            return
        if not isinstance(obj, dict):
            self.log_err("[NBR] payload bukan objek JSON")
            return
        reporter = obj.get("node")
        if reporter is None:
            self.log_err("[NBR] field 'node' hilang")
            return
        seq = obj.get("seq")
        dup = obj.get("dup", 0)
        hop = obj.get("hop", 0)
        entries = obj.get("n", [])
        if not isinstance(entries, list):
            entries = []
        now = time.time()
        norm = []
        for e in entries:
            if not isinstance(e, (list, tuple)) or len(e) < 7:
                continue
            norm.append((e[0], e[1], e[2], e[3], e[4], e[5], e[6], now))
        self._neighbors[int(reporter)] = {
            "seq": seq, "dup": dup, "hop": hop,
            "entries": norm, "updated_at": now,
        }
        # Simpan ke DB (tabel neighbor_report) bila DB aktif.
        con = self._db_con()
        if con is not None:
            try:
                _wsn_db.ingest_nbr(con, reporter, seq, dup, hop,
                                   [e[:7] for e in norm])
            except Exception as e:  # pragma: no cover
                self.log_warn(f"[DB] gagal simpan neighbor_report: {e}")
            finally:
                con.close()
        self.log_packet(f"[NBR] pelapor={reporter} seq={seq} dup={dup} "
                        f"hop={hop} entri={len(norm)}")

    def _nbr_rssi(self, pendengar: int, didengar: int):
        d = self._neighbors.get(pendengar)
        if not d:
            return None, None
        ent = next((e for e in d["entries"]
                    if isinstance(e, (list, tuple)) and e[0] == didengar), None)
        if not ent:
            return None, None
        umur = float(ent[4]) + (time.time() - ent[7]) * 1000
        return int(ent[1]), umur

    def _relay_hidup(self, batas_s: float = 15.0) -> bool:
        d = self._neighbors.get(1)
        if not d:
            return False
        return (time.time() - float(d.get("updated_at") or 0)) <= batas_s

    def _push_event(self, text: str) -> None:
        self._events.append(f"{self._now_str()}  {text}")

    # ------------------------------------------------------------------
    #  DB (scenario) — port _db_open/_db_ingest/_db_close/_db_con
    # ------------------------------------------------------------------
    def _db_con(self):
        if not WSNDB_OK:
            return None
        try:
            return _wsn_db.get_db(self.db_path)
        except Exception as e:  # pragma: no cover
            self.log_warn(f"[DB] gagal buka database: {type(e).__name__}: {e}")
            return None

    def db_open(self, scenario: str) -> None:
        """Buka/tutup DB sesuai scenario. 'off' = DB tertutup."""
        with self._lock:
            self.db_open_locked(scenario)

    def db_open_locked(self, scenario: str) -> None:
        if self._db_conn is not None:
            try:
                self._db_conn.close()
            except Exception:
                pass
            self._db_conn = None
        self.scenario = scenario or ""
        self._db_n = 0
        self._db_err = 0
        if not self.scenario or self.scenario == "off":
            self.log_info("[DB] Tulis DB dimatikan.")
            return
        if not WSNDB_OK:
            self.log_err("[DB] wsn_db tidak tersedia, DB tidak bisa dibuka.")
            return
        try:
            self._db_conn = _wsn_db.get_db(self.db_path)
            self._db_n = 0
            self.log_ok(f"[DB] Aktif: scenario='{self.scenario}' -> {self.db_path}")
        except Exception as e:
            self._db_conn = None
            self.log_err(f"[DB] GAGAL buka ({type(e).__name__}: {e}) — lanjut tanpa DB")

    def _db_ingest(self, text: str) -> None:
        if self._db_conn is None or not text or not WSNDB_OK:
            return
        try:
            if text.startswith("[NBR] "):
                obj = json.loads(text[6:])
                _wsn_db.ingest_nbr(
                    self._db_conn, obj.get("node"), obj.get("seq"),
                    obj.get("dup"), obj.get("hop"), obj.get("n") or [])
            else:
                r = _wsn_db.ingest_line(self._db_conn, text, self.scenario)
                if r == "packet":
                    self._db_n += 1
        except Exception as e:
            self._db_err += 1
            if self._db_err <= 3 or self._db_err % 100 == 0:
                self.log_err(f"[DB] gagal tulis ({type(e).__name__}: {e}) "
                             f"— total {self._db_err}x")

    def db_close(self) -> None:
        with self._lock:
            if self._db_conn is None:
                return
            try:
                self._db_conn.close()
            except Exception:
                pass
            self._db_conn = None
            if self.scenario:
                self.log_ok(f"[DB] Ditutup: scenario='{self.scenario}' — "
                            f"{self._db_n} paket tersimpan ({self._db_err} galat)")
                self.scenario = ""

    # ------------------------------------------------------------------
    #  Auto-log CSV
    # ------------------------------------------------------------------
    def autolog_set(self, on: bool) -> None:
        with self._lock:
            if on and not self._autolog_fh:
                self._autolog_open_locked()
            elif not on and self._autolog_fh:
                self._autolog_close_locked()

    def _autolog_open_locked(self) -> None:
        try:
            os.makedirs(_HERE, exist_ok=True)
            self._autolog_path = os.path.join(
                _HERE, f"wsn_log_{time.strftime('%Y%m%d_%H%M%S')}.csv")
            self._autolog_fh = open(self._autolog_path, "w", newline="",
                                    encoding="utf-8")
            w = csv.writer(self._autolog_fh)
            w.writerow(["time", "source", "payload"])
            self._autolog_fh.flush()
            self.log_ok(f"[CSV] Auto-log aktif: {self._autolog_path}")
        except Exception as e:
            self._autolog_fh = None
            self.log_err(f"[CSV] Gagal buka auto-log: {e}")

    def _autolog_close_locked(self) -> None:
        if self._autolog_fh:
            try:
                self._autolog_fh.close()
            except Exception:
                pass
            self._autolog_fh = None
        self.log_info("[CSV] Auto-log dimatikan.")

    def _autolog_row(self, source: str, text: str) -> None:
        if not self._autolog_fh:
            return
        try:
            csv.writer(self._autolog_fh).writerow(
                [time.strftime("%Y-%m-%d %H:%M:%S"), source, text])
            self._autolog_fh.flush()
        except Exception:
            pass

    # ------------------------------------------------------------------
    #  Serial connect / disconnect
    # ------------------------------------------------------------------
    def _serial_teardown(self) -> None:
        """Lepas port serial yang sedang aktif.

        Varian dari serial_disconnect TANPA mengambil _lock di awal supaya
        aman dipanggil dari serial_connect; pengambilan lock hanya untuk
        mereset state, join thread worker terjadi SETELAH lock dilepas.
        """
        with self._lock:
            stop = self._serial_stop
            port_obj = self._serial_port_obj
            self._serial_stop = None
            self._serial_port_obj = None
            self._connected = False
            self._active_mode = "-"
            self._active_target = "-"
        if stop is not None:
            stop.set()
        th = self._serial_thread
        if th is not None and th.is_alive():
            th.join(timeout=3.0)
        self._serial_thread = None
        if port_obj is not None:
            try:
                if port_obj.is_open:
                    port_obj.close()
            except Exception:
                pass

    def serial_connect(self, port: str, baud: int) -> bool:
        if not PYSERIAL_OK:
            self.log_err("pyserial tidak terpasang. pip install pyserial")
            return False
        if not port:
            self.log_err("Port serial belum dipilih.")
            return False
        # Lepas koneksi lama TERLEBIH DULU, di luar blok lock: _lock bukan
        # RLock dan join thread worker tidak boleh terjadi sambil memegang lock
        # (worker menulis log -> butuh lock yang sama = deadlock).
        self._serial_teardown()
        with self._lock:
            self.log_info(f"[SERIAL] Membuka {port} @ {baud} baud ...")
            self._active_mode = "serial"
            self._active_target = port
        try:
            # DTR/RTS = False WAJIB (aturan empiris 2026-12-26):
            # DTR/RTS=True membuat output ESP32 korup (NUL + baris terpotong,
            # bahkan banner boot ikut korup) dan bisa mereset sink via
            # sirkuit auto-reset (pin EN/IO0). Tanpa reset, statistik PDR
            # sink tetap utuh selama sesi demo. (Pola sama monitor L1318-1356.)
            ser = _serial_mod.Serial()
            ser.port = port
            ser.baudrate = baud
            ser.timeout = 1.0
            ser.dtr = False
            ser.rts = False
            ser.open()
        except Exception as e:
            with self._lock:
                self.log_err(f"[SERIAL] Gagal membuka {port}: {type(e).__name__}: {e}")
                self._active_mode = "-"
                self._active_target = "-"
            return False

        with self._lock:
            self._serial_port_obj = ser
            self._serial_stop = threading.Event()
            self._connected = True
        self._serial_thread = threading.Thread(
            target=self._serial_worker, args=(port,), daemon=True)
        self._serial_thread.start()
        self.log_ok(f"[SERIAL] Terbuka {port}. Menunggu data...")
        return True

    def serial_disconnect(self) -> None:
        self._serial_teardown()
        self.log_warn("Koneksi dihentikan user.")

    def _serial_worker(self, port: str) -> None:
        stop = self._serial_stop
        ser = self._serial_port_obj
        try:
            while stop is not None and not stop.is_set():
                try:
                    raw = ser.readline()
                except Exception as e:
                    self.log_err(f"[SERIAL] Error baca: {e}")
                    break
                if raw:
                    txt = raw.decode("utf-8", errors="replace").rstrip()
                    if txt:
                        self.handle_line("serial", txt, None)
        finally:
            try:
                if ser is not None and ser.is_open:
                    ser.close()
            except Exception:
                pass
            self.log_info(f"[SERIAL] Worker {port} berhenti.")

    # ------------------------------------------------------------------
    #  BLE connect / disconnect / worker (mirip pola serial, pakai bleak)
    # ------------------------------------------------------------------
    def ble_connect(self) -> bool:
        """Mulai worker BLE di thread terpisah (loop asyncio sendiri)."""
        if not BLEAK_OK:
            self.log_err("bleak tidak terpasang — pip install bleak")
            return False
        with self._lock:
            self.ble_disconnect_locked()
            self._active_mode = "ble"
            self._active_target = "ESP32_WSN_Sink"
            self._connected = False
            self._ble_stop = threading.Event()
        self.log_info("[BLE] Menghubungkan ke 'ESP32_WSN_Sink' ...")
        self._ble_thread = threading.Thread(
            target=self._ble_worker, daemon=True)
        self._ble_thread.start()
        return True

    def ble_disconnect_locked(self) -> None:
        """Hentikan worker BLE (diambil kunci sudah dipanggil)."""
        stop = self._ble_stop
        th = self._ble_thread
        self._ble_stop = None
        self._ble_thread = None
        self._connected = False
        self._active_mode = "-"
        self._active_target = "-"
        if stop is not None:
            stop.set()
        if th is not None and th.is_alive():
            th.join(timeout=5.0)
        self._ble_thread = None

    def ble_disconnect(self) -> None:
        with self._lock:
            self.ble_disconnect_locked()
        self.log_warn("Koneksi BLE dihentikan user.")

    def _ble_worker(self) -> None:
        stop = self._ble_stop
        try:
            asyncio.run(self._ble_async(stop))
        finally:
            self.log_info("[BLE] Worker berhenti.")

    async def _ble_async(self, stop: threading.Event) -> None:
        from bleak import BleakScanner, BleakClient  # type: ignore
        retries = 0
        max_retries = 3
        while not stop.is_set() and retries <= max_retries:
            try:
                target = None
                rssi = None
                self.log_info("[BLE] Scanning (maks 8 detik)...")
                found = await BleakScanner.discover(timeout=8.0,
                                                      return_adv=True)
                for addr, (dev, adv) in found.items():
                    name = dev.name or adv.local_name or ""
                    if "ESP32_WSN_Sink" in name:
                        target = addr
                        rssi = getattr(adv, "rssi", None)
                        self.log_ok(f"[BLE] Ditemukan: {name} ({addr}) "
                                    f"RSSI={rssi}")
                        break
                if not target:
                    self.log_err("[BLE] 'ESP32_WSN_Sink' tidak ditemukan. "
                                 "Pastikan sink menyala.")
                    retries += 1
                    if stop.is_set() or retries > max_retries:
                        break
                    await asyncio.sleep(2)
                    continue

                async with BleakClient(target) as client:
                    with self._lock:
                        self._connected = True
                        self._active_target = f"ESP32_WSN_Sink ({target})"
                    self.log_ok(f"[BLE] Terhubung ke {target}")

                    notify_char = None
                    for service in client.services:
                        for char in service.characteristics:
                            if "notify" in char.properties:
                                notify_char = char
                                break
                        if notify_char is not None:
                            break
                    if notify_char is None:
                        self.log_err("[BLE] Tidak ada characteristic notify.")
                        with self._lock:
                            self._connected = False
                        break

                    self.log_info(f"[BLE] Subscribe: {notify_char.uuid} "
                                  f"(props={notify_char.properties})")

                    def _cb(_s: Any, data: bytearray) -> None:
                        line = bytes(data).decode("utf-8",
                                                  errors="replace").strip()
                        if line:
                            self.handle_line("ble", line, rssi)

                    await client.start_notify(notify_char, _cb)
                    self.log_ok("[BLE] Notifikasi aktif. Menunggu data...")

                    while not stop.is_set() and client.is_connected:
                        await asyncio.sleep(0.5)

                if not stop.is_set():
                    self.log_warn("[BLE] Koneksi terputus.")
                    retries += 1
                    with self._lock:
                        self._connected = False
                    if stop.is_set() or retries > max_retries:
                        break
                    await asyncio.sleep(2)

            except asyncio.CancelledError:
                self.log_info("[BLE] Dibatalkan.")
                raise
            except Exception as e:
                self.log_err(f"[BLE] ERROR: {type(e).__name__}: {e}")
                retries += 1
                with self._lock:
                    self._connected = False
                if stop.is_set() or retries > max_retries:
                    break
                await asyncio.sleep(2)

        with self._lock:
            self._connected = False
            self._active_mode = "-"
            self._active_target = "-"

    def disconnect_transport(self) -> None:
        """Hentikan transport yang sedang aktif (serial atau BLE)."""
        with self._lock:
            mode = self._active_mode
        if mode == "ble":
            self.ble_disconnect()
        else:
            self.serial_disconnect()

    # ------------------------------------------------------------------
    #  Port scan
    # ------------------------------------------------------------------
    def scan_ports(self) -> List[Tuple[str, str]]:
        if not PYSERIAL_OK:
            return []
        out: List[Tuple[str, str]] = []
        try:
            for p in list_ports.comports():
                out.append((p.description or "Serial", p.device))
        except Exception:
            pass
        return out

    # ------------------------------------------------------------------
    #  Overall rate
    # ------------------------------------------------------------------
    def overall_rate(self) -> float:
        now = time.time()
        while self._arrivals and (now - self._arrivals[0]) > mon.RATE_WINDOW:
            self._arrivals.popleft()
        return len(self._arrivals) / mon.RATE_WINDOW if self._arrivals else 0.0

    # ------------------------------------------------------------------
    #  Snapshot state untuk /api/state (thread-safe)
    # ------------------------------------------------------------------
    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return self._get_state_locked()

    def _get_state_locked(self) -> Dict[str, Any]:
        status = self._render_status_locked()
        nodes = self._nodes_json_locked()
        rssi = self._rssi_json_locked()
        statusuji = self._status_uji_json_locked()
        beacon = self._beacon_json_locked()
        detail = self._detail_json_locked()
        log_tail = self._log[-200:] if len(self._log) > 200 else list(self._log)
        events = list(self._events)
        db = self._db_json_locked()
        rate = self.overall_rate()
        return {
            "status": status,
            "nodes": nodes,
            "rssi": rssi,
            "statusuji": statusuji,
            "beacon": beacon,
            "detail": detail,
            "log": log_tail,
            "events": events,
            "db": db,
            "rate": round(rate, 3),
            "connected": self._connected,
            "mode": self._active_mode,
        }

    # ------------------------------------------------------------------
    #  Renderers (JSON) — port dari monitor
    # ------------------------------------------------------------------
    def _render_status_locked(self) -> Dict[str, Any]:
        up = int(time.time() - self._started_at)
        state_text = "TERSAMBUNG" if self._connected else "PUTUS"
        s = self._stat
        n_void = s["void1"] + s["void2"]
        tot_recv = sum(r.recv for r in self.nodes.values() if r.recv >= 0)
        tot_lost = sum(r.lost for r in self.nodes.values() if r.lost >= 0)
        tot_sent = tot_recv + tot_lost
        pdrs = [r.pdr_pct() for r in self.nodes.values()
                if r.pdr_pct() is not None]
        pdr_txt = f"{sum(pdrs) / len(pdrs):.0f}%" if pdrs else "-"
        al = "ON" if self._autolog_fh else "off"
        db_txt = (f"DB: {self.scenario} ({self._db_n} pkt)"
                  if self.scenario else "")
        return {
            "mode": self._active_mode,
            "target": self._active_target,
            "connected": self._connected,
            "state_text": state_text,
            "sent": tot_sent,
            "recv": tot_recv,
            "lost": tot_lost,
            "pdr": pdr_txt,
            "void": n_void,
            "fallback": s["fallback"],
            "up_s": up,
            "autolog": al,
            "db": db_txt,
            "rate": round(self.overall_rate(), 3),
        }

    def _nodes_json_locked(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for nid, rec in self.nodes.items():
            pdr = rec.pdr_pct()
            age = int(time.time() - rec.last_seen)
            via = mon._nama_node(rec.via) if rec.via in ("1", "2") else rec.via
            sumber = mon._nama_node(rec.origin if rec.origin != "-"
                                        else rec.node_id)
            rows.append({
                "node_id": rec.node_id,
                "sumber": sumber,
                "nilai": rec.value,
                "mode": rec.mode,
                "void": rec.void_level,
                "L": rec.fell_step,
                "S": mon._fail_display(rec),
                "hop": rec.hop,
                "via": via,
                "lat": rec.latency_ms,
                "pkt": rec.packets,
                "pdr": f"{pdr:.0f}" if pdr is not None else "-",
                "seen": f"{age}s lalu",
                "rssi": rec.rssi,
                "sensor_type": rec.sensor_type,
                "source": rec.source,
                "route": rec.route,
                "origin": rec.origin,
                "batt": rec.batt,
                "tx_power": rec.tx_power,
                "fail_code": rec.fail_code,
                "recv": rec.recv,
                "lost": rec.lost,
            })
        return rows

    def _rssi_json_locked(self) -> Dict[str, Any]:
        """Matriks RSSI LINK 3x3 sebagai JSON terstruktur.

        Baris = MENDENGAR, kolom = DIDENGAR. Diagonal "—", kosong "?".
        Baris SOURCE selalu struktural ada (bug utama TUI yang diperbaiki).
        """
        nama = {0: "SINK", 1: "RELAY", 2: "SOURCE"}
        rows: List[Dict[str, Any]] = []
        for p in (0, 1, 2):
            cells: List[Dict[str, Any]] = []
            for dd in (0, 1, 2):
                if p == dd:
                    cells.append({"rssi": None, "zone": None, "stale": False,
                                  "label": "—"})
                    continue
                r, umur = self._nbr_rssi(p, dd)
                if r is None:
                    cells.append({"rssi": None, "zone": None, "stale": False,
                                  "label": "?"})
                    continue
                z = mon._zona_rssi(r)
                stale = umur is not None and umur > 15000
                t = "!" if stale else " "
                cells.append({"rssi": r, "zone": z, "stale": stale,
                              "label": f"{r:>4}{t}{z:<3}"})
            rows.append({"label": nama[p], "cells": cells})
        return {
            "header": "RSSI LINK (patokan T1–T3): baris=MENDENGAR, kolom=DIDENGAR",
            "columns": ["SINK", "RELAY", "SOURCE"],
            "rows": rows,
            "legend": ("N ≥ -45 · L1 -46..-49 · L2 -50..-53 · L3 -54..-56 · "
                       "L4 ≤ -57 · ! = basi >15 dtk"),
        }

    def _status_uji_json_locked(self) -> Dict[str, Any]:
        rs, _ = self._nbr_rssi(1, 0)    # relay dengar sink
        sr, _ = self._nbr_rssi(2, 1)    # source dengar relay
        ss, _ = self._nbr_rssi(2, 0)    # source dengar sink
        hidup = self._relay_hidup()

        def v(x: Optional[int], lo: Optional[int],
              hi: Optional[int] = None) -> Dict[str, Any]:
            if x is None:
                return {"value": None, "ket": "? belum ada", "ok": False}
            if lo is None:
                ok = x <= hi
                ket = f"≤{hi}"
            elif hi is None:
                ok = x >= lo
                ket = f"≥{lo}"
            else:
                ok = lo <= x <= hi
                ket = f"({mon._zona_rssi(x)})"
            return {"value": x, "ket": ket, "ok": ok}

        def relay_ok(perlu_hidup: bool) -> Dict[str, Any]:
            ok = hidup == perlu_hidup
            return {"hidup": hidup, "ok": ok}

        t1 = (hidup and rs is not None and rs >= -45
              and sr is not None and sr >= -45)
        t2 = ((not hidup) and ss is not None and ss >= -45)
        # T3 = VOID level-2 di relay: relay hidup, link relay->sink
        # terdegradasi DI BAWAH ambang normal (masuk tangga fallback
        # L1..L4 — uji live 28/12 mencatat L1..L4, jadi SEMUA pita sah,
        # bukan hanya L1), dan source->relay tetap normal (≥ -45).
        t3 = (hidup and rs is not None and rs <= -46
              and sr is not None and sr >= -45)

        items = [
            {"kode": "T1", "label": "normal·hop1", "ok": t1,
             "syarat": [{"nama": "R", **v(rs, -45)},
                        {"nama": "Sr", **v(sr, -45)}],
             "relay": relay_ok(True)},
            {"kode": "T2", "label": "void1·hop0", "ok": t2,
             "syarat": [{"nama": "Ss", **v(ss, -45)}],
             "relay": relay_ok(False)},
            {"kode": "T3", "label": "void2·L1-L4·hop1", "ok": t3,
             "syarat": [{"nama": "R", **v(rs, None, -46)},
                        {"nama": "Sr", **v(sr, -45)}],
             "relay": relay_ok(True)},
        ]
        cocok = [it["kode"] for it in items if it["ok"]]
        if cocok:
            kepala = ("POSISI SAAT INI cocok: " + " ".join(cocok)
                      + " — jalankan skenario itu")
        else:
            kepala = "belum ada skenario yang cocok — cek posisi board"
        return {"kepala_verdict": kepala, "cocok": cocok, "items": items}

    def _beacon_json_locked(self) -> Dict[str, Any]:
        if not self._neighbors:
            return {"message": "belum ada laporan [NBR]"}
        now = time.time()
        peran = {0: "SINK", 1: "RELAY", 2: "SOURCE"}
        reporters: List[Dict[str, Any]] = []
        for reporter in sorted(self._neighbors, key=str):
            d = self._neighbors[reporter]
            role = peran.get(reporter, mon._nama_node(reporter))
            entries: List[Dict[str, Any]] = []
            for (nid, rssi, grd, batt, age_ms, mode, vlevel,
                 reported_at) in d["entries"]:
                umur = mon._fmt_umur(age_ms)
                eff_ms = age_ms + (now - reported_at) * 1000
                stale = eff_ms > 15000
                entries.append({
                    "nid": nid,
                    "nama": mon._nama_node(nid),
                    "rssi": rssi,
                    "grd": grd,
                    "umur": umur + ("!" if stale else ""),
                    "vlevel": vlevel,
                    "stale": stale,
                })
            reporters.append({
                "reporter": reporter,
                "role": role,
                "dup": d.get("dup", 0),
                "hop": d.get("hop", 0),
                "entries": entries,
            })
        return {"reporters": reporters}

    def _detail_json_locked(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for nid, rec in self.nodes.items():
            hist = list(rec.history)
            pdr = rec.pdr_pct()
            out[nid] = {
                "title": f"{mon._nama_node(rec.node_id)} ({rec.sensor_type})",
                "history": hist,
                "stats": {
                    "min": mon._fmt(rec.stat_min()),
                    "avg": mon._fmt(rec.stat_avg()),
                    "max": mon._fmt(rec.stat_max()),
                    "rate": round(rec.rate(), 3),
                },
                "pdr": (f"{pdr:.1f}%  ({rec.recv} terima / {rec.lost} hilang)"
                        if pdr is not None else "-"),
                "packets": rec.packets,
                "rssi": rec.rssi,
                "raw": rec.raw[:200],
                "mode": rec.mode,
                "void_level": rec.void_level,
                "fell_step": rec.fell_step,
                "via": rec.via,
                "hop": rec.hop,
                "latency_ms": rec.latency_ms,
                "batt": rec.batt,
                "fail_code": rec.fail_code,
                "route": rec.route,
                "source": rec.source,
            }
        return out

    def _db_json_locked(self) -> Dict[str, Any]:
        return {
            "scenario": self.scenario or "off",
            "active": self._db_conn is not None,
            "n_pkt": self._db_n,
            "err": self._db_err,
        }


# ==========================================================================
#  REPLAY (baca file tanpa hardware)
# ==========================================================================
class ReplayThread:
    def __init__(self, state: MonitorState, path: str, speed: float,
                 once: bool, log_cb) -> None:
        self.state = state
        self.path = path
        self.speed = speed
        self.once = once
        self.log_cb = log_cb
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._running = False

    def start(self) -> None:
        if self._running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._running = True

    def stop(self) -> None:
        self._stop.set()
        th = self._thread
        if th is not None and th.is_alive():
            th.join(timeout=3.0)
        self._thread = None
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def _run(self) -> None:
        try:
            lines = self._read_lines()
        except Exception as e:
            self.log_cb(f"[REPLAY] gagal baca file {self.path}: {e}")
            self._running = False
            return
        if not lines:
            self.log_cb(f"[REPLAY] file kosong: {self.path}")
            self._running = False
            return
        self.log_cb(f"[REPLAY] memutar {len(lines)} baris dari {self.path}"
                    f" (speed={self.speed} baris/detik, "
                    f"{'once' if self.once else 'loop'})")
        interval = 1.0 / self.speed if self.speed > 0 else 0.02
        while not self._stop.is_set():
            for line in lines:
                if self._stop.is_set():
                    break
                line = line.rstrip("\n")
                if not line:
                    continue
                self.state.handle_line("serial", line, None)
                time.sleep(interval)
            if self.once:
                break
        self.log_cb("[REPLAY] selesai.")
        self._running = False

    def _read_lines(self) -> List[str]:
        with open(self.path, "r", encoding="utf-8", errors="replace") as fh:
            first = fh.readline()
            fh.seek(0)
            if first.lstrip().startswith("time,source,payload"):
                # CSV auto-log: ambil kolom payload (terakhir, quoted)
                out: List[str] = []
                reader = csv.reader(fh)
                header = next(reader, None)
                if header is None:
                    return out
                payload_idx = len(header) - 1
                for row in reader:
                    if not row:
                        continue
                    if payload_idx < len(row):
                        out.append(row[payload_idx])
                    else:
                        out.append(",".join(row))
                return out
            else:
                # Setiap baris = payload mentah, source="serial"
                return [l.rstrip("\n") for l in fh]


# ==========================================================================
#  HTTP SERVER
# ==========================================================================
STATE: Optional[MonitorState] = None
REPLAY: Optional[ReplayThread] = None
WEB_PORT = DEFAULT_WEB_PORT
BAUD = DEFAULT_BAUD


class WSNHandler(BaseHTTPRequestHandler):
    """Handler sederhana untuk endpoint monitor WSN."""

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        # Matikan log HTTP default agar tidak berisau di konsol.
        pass

    def _send_json(self, obj: Any, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, body: str, code: int = 200) -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: str, code: int = 200) -> None:
        with open(path, "rb") as fh:
            data = fh.read()
        self.send_response(code)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(path)}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self) -> Optional[Dict[str, Any]]:
        try:
            length = int(self.headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            return None
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return None

    # ------------------------------------------------------------------
    #  GET
    # ------------------------------------------------------------------
    def do_GET(self) -> None:
        from urllib.parse import urlparse, parse_qs
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/":
            self._send_html(PAGE_HTML)
            return
        if path == "/api/state":
            st = STATE.get_state() if STATE else {}
            self._send_json(st)
            return
        if path == "/api/ports":
            ports = STATE.scan_ports() if STATE else []
            self._send_json({"ports": [{"desc": d, "device": dv}
                                       for d, dv in ports]})
            return
        if path == "/api/export":
            self._do_export()
            return
        self.send_response(404)
        self.end_headers()

    def _do_export(self) -> None:
        if not STATE or not STATE.nodes:
            self._send_json({"error": "belum ada data"}, 400)
            return
        path = os.path.join(
            _HERE, f"wsn_export_{time.strftime('%Y%m%d_%H%M%S')}.csv")
        try:
            with open(path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["node_id", "sensor", "value", "numeric", "mode",
                            "packets", "rate_per_s", "min", "max", "avg",
                            "rssi", "source", "timestamp", "last_seen", "raw"])
                for nid, r in STATE.nodes.items():
                    w.writerow([
                        nid, r.sensor_type, r.value, r.numeric, r.mode,
                        r.packets, round(r.rate(), 3),
                        mon._fmt(r.stat_min()), mon._fmt(r.stat_max()),
                        mon._fmt(r.stat_avg()),
                        r.rssi if r.rssi is not None else "",
                        r.source, r.timestamp,
                        time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r.last_seen)),
                        r.raw,
                    ])
            self._send_file(path)
        except Exception as e:
            self._send_json({"error": str(e)}, 500)

    # ------------------------------------------------------------------
    #  POST
    # ------------------------------------------------------------------
    def do_POST(self) -> None:
        from urllib.parse import urlparse
        path = urlparse(self.path).path
        body = self._read_body() or {}

        if path == "/api/connect":
            self._api_connect(body)
        elif path == "/api/disconnect":
            self._api_disconnect()
        elif path == "/api/scenario":
            self._api_scenario(body)
        elif path == "/api/autolog":
            self._api_autolog(body)
        else:
            self.send_response(404)
            self.end_headers()

    def _api_connect(self, body: Dict[str, Any]) -> None:
        mode = str(body.get("mode", "serial")).strip()
        port = str(body.get("port", "")).strip()
        baud = int(body.get("baud", BAUD))
        if STATE is None:
            self._send_json({"ok": False, "mode": mode, "port": port})
            return
        if mode == "ble":
            ok = STATE.ble_connect()
        else:
            ok = STATE.serial_connect(port, baud)
        self._send_json({"ok": bool(ok), "mode": mode, "port": port})

    def _api_disconnect(self) -> None:
        if STATE:
            STATE.disconnect_transport()
        self._send_json({"ok": True})

    def _api_scenario(self, body: Dict[str, Any]) -> None:
        scenario = str(body.get("scenario", "off")).strip()
        if STATE:
            STATE.db_open(scenario)
        self._send_json({"ok": True, "scenario": scenario})

    def _api_autolog(self, body: Dict[str, Any]) -> None:
        on = bool(body.get("on", False))
        if STATE:
            STATE.autolog_set(on)
        self._send_json({"ok": True, "on": on})


# ==========================================================================
#  HALAMAN HTML (embedded, offline, tanpa CDN)
# ==========================================================================
PAGE_HTML = r"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>WSN Monitor Web</title>
<link rel="icon" href="data:,">
<style>
  /* Arah: hitam DOMINAN (~80%), aksen biru/kuning/merah. Tanpa hijau.
     Tiga peran teks: primary/muted/dim. Font Georgia seluruh UI. */
  :root {
    --bg:#000000;
    --panel:#0a0a0b;
    --raise:#111113;
    --border:rgba(255,255,255,.09);
    --text:#e9e9eb;
    --muted:#8d8d93;
    --dim:#7a7a81;
    --blue:#4f8ff7;
    --blue-text:#7fb3ff;
    --yellow:#f5c518;
    --red:#e2564f;
    --ok:var(--blue);
    --warn:var(--yellow);
    --bad:var(--red);
    --zN:var(--blue);
    --zL1:#8fc2ff;
    --zL2:var(--yellow);
    --zL3:var(--yellow);
    --zL4:var(--red);
  }
  * { box-sizing: border-box; }
  html { overflow-x: hidden; }
  body {
    margin:0;
    font-family: Georgia, "Times New Roman", serif;
    background:var(--bg);
    color:var(--text);
    font-size:13px;
    line-height:1.5;
    min-width:0;
    overflow-x:hidden;
  }
  .bar { padding:8px 16px; border-bottom:1px solid var(--border);
         display:flex; align-items:center; gap:12px; flex-wrap:wrap;
         font-weight:500; font-size:13px; background:#000; }
  .bar b { color:var(--muted); font-weight:500; }
  .val { color:var(--blue-text); font-variant-numeric:tabular-nums lining-nums; }
  .conn-ok { color:var(--blue); } .conn-bad { color:var(--red); }
  .controls { padding:10px 16px; border-bottom:1px solid var(--border);
              display:flex; gap:10px; align-items:center; flex-wrap:wrap;
              background:var(--panel); }
  .controls > div { margin-bottom:4px; }
  .controls b { color:var(--text); font-weight:500; }
  label { font-size:12px; color:var(--muted); margin-right:6px;
          white-space:nowrap; }
  select, input {
    font-family:inherit; font-size:12px; padding:6px 8px;
    background:#000; border:1px solid var(--border);
    color:var(--text); border-radius:6px;
  }
  select {
    -webkit-appearance:none; -moz-appearance:none; appearance:none;
    background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 16 16'%3E%3Cpath fill='%23f5c518' d='M4 6l4 4 4-4'/%3E%3C/svg%3E");
    background-repeat:no-repeat;
    background-position:right 10px center;
    background-size:14px 14px;
    padding-right:34px;
  }
  select:focus, input:focus {
    outline:none; border-color:rgba(255,255,255,.35);
    box-shadow:0 0 0 2px rgba(255,255,255,.10);
  }
  select option { background:#0a0a0b; color:var(--text); }
  button {
    font-family:inherit; font-size:12px; padding:6px 12px;
    border:1px solid var(--border); border-radius:6px;
    background:var(--raise); color:var(--text); cursor:pointer;
    transition:border-color .15s, background-color .15s, color .15s;
  }
  button:hover { border-color:rgba(255,255,255,.30); background:#17171a; }
  button:active { background:#0d0d0f; }
  button:focus-visible { outline:2px solid rgba(255,255,255,.45);
           outline-offset:1px; }
  button.primary {
    background:var(--yellow); color:#000; border-color:var(--yellow);
    font-weight:500;
  }
  button.primary:hover { background:#ffd23c; border-color:#ffd23c; }
  button.secondary {
    background:transparent; color:var(--text);
    border-color:var(--border);
  }
  button.secondary:hover { border-color:rgba(255,255,255,.30); background:#17171a; }
  button.warning {
    background:transparent; color:var(--red);
    border-color:rgba(226,86,79,.45);
  }
  button.warning:hover { border-color:var(--red);
           background:rgba(226,86,79,.08); }
  .switch { position:relative; display:inline-block; width:44px; height:24px;
            vertical-align:middle; }
  .switch input { opacity:0; width:0; height:0; }
  .slider { position:absolute; cursor:pointer; top:0; left:0; right:0; bottom:0;
            background:#26262a; border-radius:12px;
            transition:background-color .15s; }
  .slider:before { position:absolute; content:""; height:18px; width:18px;
            left:3px; bottom:3px; background:#f2f2f2; border-radius:50%;
            transition:transform .15s; }
  input:checked + .slider { background:var(--blue); }
  input:checked + .slider:before { transform:translateX(20px); }
  .main { display:grid; grid-template-columns: minmax(0,1fr) 360px;
          gap:14px; padding:14px; min-width:0; }
  @media (max-width: 1000px) { .main { grid-template-columns: 1fr; gap:12px; padding:12px; } }
  @media (max-width: 640px) { .main { gap:10px; padding:10px; } }
  @media (max-width: 420px) { .main { gap:8px; padding:8px; } }
  .panel { border:1px solid var(--border); border-radius:8px;
           background:var(--panel); display:flex; flex-direction:column;
           min-width:0; max-width:100%; }
  .panel h2 { margin:0; padding:8px 12px; border-bottom:1px solid var(--border);
              font-size:12px; font-weight:500; color:var(--text);
              background:var(--raise);
              border-top-left-radius:7px; border-top-right-radius:7px; }
  .panel .body { padding:12px 16px; overflow:auto; min-height:0; }
  table { width:100%; border-collapse:collapse; font-size:12px; max-width:100%; }
  th, td { border:1px solid var(--border); padding:6px 8px; text-align:left;
           white-space:nowrap; font-size:12px; }
  th { background:var(--raise); color:var(--muted); font-size:12px;
       font-weight:500; position:sticky; top:0; z-index:2; }
  tr:nth-child(even) { background:#0d0d0e; }
  tr:hover { background:#151517; }
  .node-row { cursor:pointer; }
  .node-row.selected { background:#1a1a1d !important; }
  .zone-N { color:var(--zN); font-weight:500; }
  .zone-L1 { color:var(--zL1); font-weight:500; }
  .zone-L2 { color:var(--zL2); font-weight:500; }
  .zone-L3 { color:var(--zL3); font-weight:500; }
  .zone-L4 { color:var(--zL4); font-weight:500; }
  .subgrid { display:grid;
             grid-template-columns: repeat(auto-fit, minmax(min(300px,100%),1fr));
             gap:12px; padding:12px 16px 16px; }
  @media (max-width: 640px) {
    .subgrid { grid-template-columns: 1fr; padding:10px 16px 14px; }
  }
  .mini-panel { border:1px solid var(--border); border-radius:6px;
                background:#000; padding:8px 12px 12px;
                display:flex; flex-direction:column; min-width:0; max-width:100%; }
  .mini-panel h3 { margin:0 0 8px 0; font-size:12px; font-weight:500;
                   color:var(--text); border-bottom:1px solid var(--border);
                   padding-bottom:6px; }
  .rssi-table { width:100%; border-collapse:collapse; font-size:12px; table-layout:fixed; }
  .rssi-table th { background:var(--raise); color:var(--muted); font-size:12px;
                   padding:5px 2px; text-align:center; font-weight:500; }
  .rssi-table td { border:1px solid var(--border); padding:6px 2px;
                   text-align:center; font-weight:500;
                   font-variant-numeric:tabular-nums lining-nums; }
  .rssi-table td.blank { color:var(--dim); }
  .rssi-table td.cell-N { background:rgba(79,143,247,.12); color:var(--zN); }
  .rssi-table td.cell-L1 { background:rgba(143,194,255,.12); color:var(--zL1); }
  .rssi-table td.cell-L2 { background:rgba(245,197,24,.12); color:var(--zL2); }
  .rssi-table td.cell-L3 { background:rgba(245,197,24,.12); color:var(--zL3); }
  .rssi-table td.cell-L4 { background:rgba(226,86,79,.12); color:var(--zL4); }
  .rssi-table td.cell-unknown { color:var(--dim); background:transparent; }
  .rssi-label-col { width:70px; text-align:left; padding-left:6px;
                    font-weight:500; color:var(--muted); font-size:12px; }
  .legenda { font-size:12px; color:var(--muted); margin-top:8px; }
  .beacon-empty { color:var(--muted); padding:6px 0; }
  .beacon-line { font-size:12px; margin:4px 0; padding:6px 8px;
                 background:var(--raise); border-radius:4px;
                 border-left:2px solid #333338; }
  .beacon-role { color:var(--text); font-weight:500; }
  .beacon-entry { margin-left:8px; color:var(--muted); }
  .beacon-entry.stale { color:var(--red); }
  .detail { display:flex; flex-direction:column; gap:8px; min-width:0; max-width:100%; }
  .detail .title { font-weight:500; color:var(--text); font-size:13px;
                   padding-bottom:6px; border-bottom:1px solid var(--border); }
  .detail .kv { font-size:12px; line-height:1.5; color:var(--text); }
  .detail .kv b { color:var(--muted); font-weight:500; }
  .detail .raw { font-size:12px; color:var(--muted); word-break:break-all;
                 margin-top:4px; padding:8px; background:#000;
                 border-radius:4px; border:1px dashed rgba(255,255,255,.14); }
  .canvas-wrap { border:1px solid var(--border); border-radius:6px;
                 background:#000; height:70px; width:100%; }
  canvas { width:100%; height:70px; display:block; }
  .stats-row { display:flex; gap:8px; flex-wrap:wrap; margin-top:8px; }
  .stat { background:var(--raise); border:1px solid var(--border);
          border-radius:6px; padding:8px; flex:1; min-width:110px; }
  .stat .n { font-size:12px; color:var(--muted); }
  .stat .v { font-size:13px; font-weight:500; color:var(--text);
             font-variant-numeric:tabular-nums lining-nums; }
  .logwrap { border:1px solid var(--border); border-radius:8px;
             background:var(--panel); display:flex; flex-direction:column;
             margin:0 16px 16px; max-width:100%; }
  .logwrap .head { padding:8px 12px; border-bottom:1px solid var(--border);
                   font-size:12px; color:var(--text); font-weight:500;
                   background:var(--raise); border-radius:7px 7px 0 0;
                   display:flex; justify-content:space-between; align-items:center; }
  .logwrap .head span { color:var(--muted); font-variant-numeric:tabular-nums lining-nums; }
  #log { height:200px; overflow-y:auto; padding:8px 12px; font-size:12px;
         background:#000; }
  #log .entry { margin:2px 0; white-space:pre-wrap; word-wrap:break-word; }
  #log .info { color:var(--dim); }
  #log .ok { color:var(--blue); }
  #log .warn { color:var(--yellow); }
  #log .err { color:var(--red); font-weight:500; }
  #log .packet { color:var(--muted); }
  #banner { position:fixed; top:0; left:0; right:0; background:var(--red);
            color:#000; padding:8px 12px; font-size:13px; text-align:center;
            z-index:50; display:none; }
  .okmark { color:var(--blue); } .badmark { color:var(--red); }
  .dim { color:var(--dim); }
  .verdict-ok { color:var(--blue); font-weight:500; }
  .verdict-bad { color:var(--yellow); }

  /* Scrollbar ikut tema (Webkit) */
  ::-webkit-scrollbar { width: 12px; height: 12px; }
  ::-webkit-scrollbar-track { background: #0a0a0b; }
  ::-webkit-scrollbar-thumb { background: #3a3a3f; border-radius: 6px;
                              border: 3px solid #0a0a0b; }
  ::-webkit-scrollbar-thumb:hover { background: #525259; }
  ::-webkit-scrollbar-corner { background: #000; }
  /* Firefox */
  html { scrollbar-width: thin; scrollbar-color: #3a3a3f #0a0a0b; }
  #log, .panel .body, #beaconBody { scrollbar-width: thin;
      scrollbar-color: #3a3a3f #0a0a0b; }
</style>
</head>
<body>
<div id="banner">Server tidak terjangkau — coba kembali dalam beberapa detik.</div>

<div class="bar" id="statusBar">
  <span><b>Mode:</b> <span id="sMode" class="val">-</span></span>
  <span><b>Target:</b> <span id="sTarget" class="val">-</span></span>
  <span><b>Link:</b> <span id="sLink" class="val conn-bad">PUTUS</span></span>
  <span><b>Dikirim:</b> <span id="sSent" class="val">0</span></span>
  <span><b>Terima:</b> <span id="sRecv" class="val">0</span></span>
  <span><b>Hilang:</b> <span id="sLost" class="val">0</span></span>
  <span><b>PDR:</b> <span id="sPdr" class="val">-</span></span>
  <span><b>Void:</b> <span id="sVoid" class="val">0</span></span>
  <span><b>Fallback:</b> <span id="sFb" class="val">0</span></span>
  <span><b>Up:</b> <span id="sUp" class="val">0s</span></span>
  <span><b>AutoLog:</b> <span id="sAl" class="val">off</span></span>
  <span id="sDb" class="val"></span>
  <span id="sRate" class="val">rate 0/s</span>
</div>

<div class="controls">
  <div>
    <button id="btnConn" class="primary">USB Serial</button>
    <button id="btnBle" class="secondary">BLE</button>
    <button id="btnDisc" class="warning">Stop</button>
  </div>
  <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
    <label>Port:</label>
    <select id="portSel"></select>
    <input id="portIn" placeholder="COM7" style="width:110px;">
    <button id="btnRefresh">Refresh</button>
  </div>
  <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
    <label>Filter node:</label>
    <input id="filterIn" placeholder="Filter node" style="width:170px;">
    <button id="btnExport" class="success">Export CSV</button>
    <label style="margin-left:8px;">Auto-log <input type="checkbox" id="swAuto" class="switch-input"></label>
  </div>
  <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
    <label><b>Scenario DB:</b></label>
    <select id="scenSel" style="width:210px;"></select>
  </div>
</div>

<div class="main">
  <div class="panel" style="flex-direction:column; min-width:0;">
    <h2>Tabel node</h2>
    <div class="body" style="overflow:auto; min-height:0;">
      <table id="tblNodes">
        <thead>
          <tr>
            <th>Sumber</th><th>Nilai</th><th>Mode</th><th>Void</th>
            <th>L</th><th>S</th><th>Hop</th><th>Via</th>
            <th>Lat(ms)</th><th>Pkt</th><th>PDR%</th><th>Seen</th>
          </tr>
        </thead>
        <tbody id="tblNodesBody"></tbody>
      </table>
    </div>
    <div class="subgrid">
      <div class="mini-panel">
        <h3>RSSI link (Sink/Relay/Source)</h3>
        <div class="body" style="padding:0;">
          <table class="rssi-table" id="tblRssi"></table>
          <div class="legenda" id="rssiLegend"></div>
        </div>
      </div>
      <div class="mini-panel">
        <h3>Status uji</h3>
        <div class="body" id="statusUjiBody" style="font-size:12px; line-height:1.5; color:var(--text);"></div>
      </div>
      <div class="mini-panel">
        <h3>Beacon (realtime)</h3>
        <div class="body" id="beaconBody" style="font-size:12px; line-height:1.4; max-height:220px; overflow-y:auto;"></div>
      </div>
    </div>
  </div>

  <div class="panel detail">
    <h2>Detail node</h2>
    <div class="body" style="overflow:auto; min-height:0;">
      <div id="detailTitle" class="title">Pilih node di tabel...</div>
      <div class="canvas-wrap"><canvas id="sparkCanvas"></canvas></div>
      <div class="stats-row" id="detailStats"></div>
      <div class="kv" id="detailKv"></div>
      <div id="detailRaw" class="raw"></div>
    </div>
  </div>
</div>

<div class="logwrap">
  <div class="head">Riwayat log <span id="logCount">0</span></div>
  <div id="log"></div>
</div>

<script>
const API = location.protocol + "//" + location.hostname + ":" + location.port;
let state = null;
let selectedNode = null;
let logScrolledToBottom = true;
let lastStateTime = 0;
let lastSeq = -1;  // terakhir seq log yang sudah dirender (dedup)

const el = id => document.getElementById(id);
const $ = s => document.querySelector(s);

function fmtNum(v, nd=2){
  if(v===null||v===undefined||v==="-") return "-";
  if(typeof v==="number") return v.toFixed(nd);
  return String(v);
}

function zoneClass(z){ return z?"zone-"+z:""; }
function cellClass(z){
  if(!z) return "cell-unknown";
  return "cell-"+z;
}

async function fetchJSON(path, opts){
  try{
    const r = await fetch(API+path, opts);
    if(!r.ok) return {error:"HTTP "+r.status};
    const ct = r.headers.get("content-type")||"";
    if(ct.includes("application/json")) return await r.json();
    return {text: await r.text()};
  }catch(e){ return {error: String(e)}; }
}

function renderStatus(st){
  el("sMode").textContent = st.mode||"-";
  el("sTarget").textContent = st.target||"-";
  const link = el("sLink");
  link.textContent = st.state_text||(st.connected?"TERSAMBUNG":"PUTUS");
  link.className = "val " + (st.connected?"conn-ok":"conn-bad");
  el("sSent").textContent = st.sent;
  el("sRecv").textContent = st.recv;
  el("sLost").textContent = st.lost;
  el("sPdr").textContent = st.pdr;
  el("sVoid").textContent = st.void;
  el("sFb").textContent = st.fallback;
  el("sUp").textContent = st.up_s+"s";
  el("sAl").textContent = st.autolog;
  el("sDb").textContent = st.db?(" | "+st.db):"";
  el("sRate").textContent = "rate "+st.rate+"/s";
  const connected = !!st.connected;
  el("btnConn").disabled = connected;
  el("btnBle").disabled = connected;
  el("btnDisc").disabled = !connected;
}

function renderNodes(nodes){
  const tb = el("tblNodesBody");
  tb.innerHTML = "";
  nodes.forEach(n=>{
    const tr = document.createElement("tr");
    tr.className = "node-row" + (selectedNode===n.node_id?" selected":"");
    tr.onclick = () => { selectedNode = n.node_id; renderDetail(state.detail); renderNodes(nodes); };
    const pdrCls = (n.pdr!=="-" && parseFloat(n.pdr)>=80)? "okmark" : (n.pdr==="-"?"dim":"badmark");
    tr.innerHTML =
      `<td>${htmlEsc(n.sumber)}</td>
       <td>${htmlEsc(n.nilai)}</td>
       <td>${htmlEsc(n.mode)}</td>
       <td>${htmlEsc(n.void)}</td>
       <td>${htmlEsc(n.L)}</td>
       <td class="${pdrCls}">${htmlEsc(n.S)}</td>
       <td>${htmlEsc(n.hop)}</td>
       <td>${htmlEsc(n.via)}</td>
       <td>${htmlEsc(n.lat)}</td>
       <td>${htmlEsc(n.pkt)}</td>
       <td>${htmlEsc(n.pdr)}</td>
       <td>${htmlEsc(n.seen)}</td>`;
    tb.appendChild(tr);
  });
}

function htmlEsc(s){
  if(s==null) return "";
  return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
}

function renderRssi(rssi){
  const t = el("tblRssi");
  t.innerHTML = "";
  const thead = document.createElement("thead");
  const hrow = document.createElement("tr");
  hrow.innerHTML = `<th class="rssi-label-col"></th>
                    <th>${rssi.columns[0]}</th>
                    <th>${rssi.columns[1]}</th>
                    <th>${rssi.columns[2]}</th>`;
  thead.appendChild(hrow);
  t.appendChild(thead);
  const bdy = document.createElement("tbody");
  rssi.rows.forEach(row=>{
    const tr = document.createElement("tr");
    const tdLabel = document.createElement("td");
    tdLabel.className = "rssi-label-col";
    tdLabel.textContent = row.label;
    tr.appendChild(tdLabel);
    row.cells.forEach(cell=>{
      const td = document.createElement("td");
      if(cell.rssi===null){
        td.className = "blank";
        td.textContent = cell.label;
      } else {
        const staleCls = cell.stale?" stale":"";
        td.className = cellClass(cell.zone);
        td.textContent = (cell.label||"") + (cell.stale?"!":"");
      }
      tr.appendChild(td);
    });
    bdy.appendChild(tr);
  });
  t.appendChild(bdy);
  el("rssiLegend").textContent = rssi.legend + "  (diagonal '—', kosong '?')";
}

function renderStatusUji(su){
  const b = el("statusUjiBody");
  let out = `<div style="font-weight:500; margin-bottom:6px;">
               ${su.kepala_verdict}
             </div>
             <div style="font-size:11px; color:var(--muted); margin-bottom:6px;">Cocok: ${su.cocok.length? su.cocok.join(", "): "—"}</div>`;
  su.items.forEach(it=>{
    const cls = it.ok?"okmark":"badmark";
    out += `<div style="margin-bottom:8px; border:1px solid var(--border); border-radius:6px; padding:8px; background:#0d0d0e;">
              <div style="font-weight:500; color:var(--text);">${it.kode} — ${it.label} <span class="${cls}">${it.ok?"✓ cocok":"✗ tidak cocok"}</span></div>
              <div style="margin-top:4px;">Relay: ${it.relay.hidup?"hidup":"mati"} <span class="${it.relay.ok?'okmark':'badmark'}">${it.relay.ok?"✓":"✗"}</span></div>
              <div style="margin-top:4px; font-size:11px;">
                ${it.syarat.map(s=>{
                  const c = s.ok===false?"badmark":(s.value===null?"dim":"okmark");
                  const v = s.value===null?"?":s.value;
                  return `<span style="margin-right:8px;">${s.nama}=${htmlEsc(String(v))} ${s.ket} <span class="${c}">${s.ok===false?"✗":"✓"}</span></span>`;
                }).join("")}
              </div>
            </div>`;
  });
  b.innerHTML = out;
}

function renderBeacon(beacon){
  const b = el("beaconBody");
  if(beacon.message){
    b.innerHTML = `<div class="beacon-empty">${htmlEsc(beacon.message)}</div>`;
    return;
  }
  let out = "";
  beacon.reporters.forEach(rep=>{
    out += `<div class="beacon-line"><span class="beacon-role">${htmlEsc(rep.role)}</span>(${rep.reporter}) dup${rep.dup} hop${rep.hop}`;
    rep.entries.forEach(e=>{
      const staleCls = e.stale?" stale":"";
      out += `<span class="beacon-entry ${staleCls}">· ${htmlEsc(e.nama)} ${e.rssi}·g${e.grd}·${e.umur}·v${e.vlevel}</span>`;
    });
    out += `</div>`;
  });
  b.innerHTML = out;
}

function renderDetail(detail){
  const d = el("detailTitle");
  const kv = el("detailKv");
  const raw = el("detailRaw");
  const stats = el("detailStats");
  const canvas = el("sparkCanvas");
  if(!selectedNode || !detail[selectedNode]){
    d.textContent = "Pilih node di tabel...";
    kv.innerHTML = "";
    raw.innerHTML = "";
    stats.innerHTML = "";
    canvas.width = canvas.offsetWidth || 300;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0,0,canvas.width,canvas.height);
    return;
  }
  const node = detail[selectedNode];
  d.textContent = node.title;
  kv.innerHTML = `
    <div><b>Rute</b> : ${htmlEsc(node.route)}</div>
    <div><b>Diteruskan</b> : ${htmlEsc(mon_nama(node.via))} (hop=${htmlEsc(node.hop)})</div>
    <div><b>Nilai</b> : ${htmlEsc(node.raw? "": "")}</div>
    <div><b>Mode</b> : ${htmlEsc(node.mode)}</div>
    <div><b>Void level</b> : ${htmlEsc(node.void_level)}</div>
    <div><b>Fallback</b> : ${node.fell_step && node.fell_step!="-" && node.fell_step!="0"?"L"+node.fell_step:"—"}</div>
    <div><b>RSSI</b> : ${node.rssi===null?"-":node.rssi} dBm</div>
    <div><b>TX power</b> : ${htmlEsc(node.tx_power)}</div>
    <div><b>Fail code</b> : ${htmlEsc(node.fail_code)}</div>
    <div><b>Latensi</b> : ${htmlEsc(node.latency_ms)} ms</div>
    <div><b>Baterai</b> : ${htmlEsc(node.batt)} mV</div>
    <div><b>PDR</b> : ${htmlEsc(node.pdr)}</div>
    <div><b>Paket</b> : ${node.packets}</div>
    <div><b>Min/Avg/Max</b> : ${node.stats.min} / ${node.stats.avg} / ${node.stats.max}</div>
    <div><b>Rate</b> : ${node.stats.rate} /s</div>
    <div><b>Kanal</b> : ${htmlEsc(node.source)}</div>
  `;
  raw.innerHTML = htmlEsc(node.raw);
  // stats row
  stats.innerHTML = `
    <div class="stat"><div class="n">Min</div><div class="v">${node.stats.min}</div></div>
    <div class="stat"><div class="n">Avg</div><div class="v">${node.stats.avg}</div></div>
    <div class="stat"><div class="n">Max</div><div class="v">${node.stats.max}</div></div>
    <div class="stat"><div class="n">Rate</div><div class="v">${node.stats.rate}/s</div></div>
    <div class="stat"><div class="n">Paket</div><div class="v">${node.packets}</div></div>
    <div class="stat"><div class="n">PDR</div><div class="v">${node.pdr}</div></div>
  `;
  drawSpark(canvas, node.history);
}

function mon_nama(nid){
  const m={"0":"Sink","1":"Relay","2":"Source"};
  return m[String(nid)]!==undefined? m[String(nid)]: String(nid);
}

function drawSpark(canvas, history){
  const ctx = canvas.getContext("2d");
  const w = canvas.offsetWidth || 300;
  const h = canvas.offsetHeight || 70;
  canvas.width = w;
  canvas.height = h;
  ctx.clearRect(0,0,w,h);
  const pts = history.slice(-120);
  if(pts.length===0){ return; }
  let mn = Math.min(...pts), mx = Math.max(...pts);
  if(mn===mx){ mn-=1; mx+=1; }
  ctx.strokeStyle = "#38bdf8";
  ctx.lineWidth = 2;
  ctx.beginPath();
  const step = w / Math.max(1, pts.length-1);
  for(let i=0;i<pts.length;i++){
    const x = i*step;
    const y = h - (pts[i]-mn)/(mx-mn)*(h-4) - 2;
    if(i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
  }
  ctx.stroke();
}

function renderLog(log){
  const lg = el("log");
  const wasBottom = logScrolledToBottom && (lg.scrollTop + lg.clientHeight >= lg.scrollHeight - 2);
  const frag = document.createDocumentFragment();
  let appended = 0;
  log.forEach(e=>{
    const seq = e.seq;
    if(seq === undefined || seq <= lastSeq) return;  // dedup: lewatkan yang sudah dirender
    lastSeq = seq;
    const div = document.createElement("div");
    div.className = "entry "+(e.level||"info");
    div.textContent = "["+e.t+"] "+e.msg;
    frag.appendChild(div);
    appended++;
  });
  if(appended > 0){
    lg.appendChild(frag);
    // Cap DOM: hapus anak paling awal selama melebihi batas 500 (mencegah memory leak)
    const MAX_LOG_DOM = 500;
    while(lg.children.length > MAX_LOG_DOM){
      lg.removeChild(lg.firstElementChild);
    }
    el("logCount").textContent = lg.children.length;
  }
  if(wasBottom) lg.scrollTop = lg.scrollHeight;
}

function render(state){
  if(!state) return;
  renderStatus(state.status);
  renderNodes(state.nodes);
  renderRssi(state.rssi);
  renderStatusUji(state.statusuji);
  renderBeacon(state.beacon);
  renderDetail(state.detail);
  renderLog(state.log);
}

async function poll(){
  const r = await fetchJSON("/api/state");
  if(r.error){
    el("banner").style.display = "block";
    return;
  }
  el("banner").style.display = "none";
  state = r;
  render(r);
}

async function loadPorts(){
  const r = await fetchJSON("/api/ports");
  const sel = el("portSel");
  sel.innerHTML = "";
  if(r.ports && r.ports.length){
    r.ports.forEach(p=>{
      const o = document.createElement("option");
      o.value = p.device;
      o.textContent = p.desc + " (" + p.device + ")";
      sel.appendChild(o);
    });
  } else {
    const o = document.createElement("option");
    o.value = "";
    o.textContent = "(tidak ada port)";
    sel.disabled = true;
    sel.appendChild(o);
  }
}

async function connectSerial(){
  const port = el("portIn").value.trim() || el("portSel").value;
  if(!port){ alert("Pilih atau ketik port serial."); return; }
  const r = await fetchJSON("/api/connect", {method:"POST", body: JSON.stringify({port})});
  if(r.ok){ el("btnConn").disabled = true; el("btnDisc").disabled = false; }
  else { alert("Gagal connect: "+JSON.stringify(r)); }
  poll();
  loadPorts();
}

async function connectBle(){
  const r = await fetchJSON("/api/connect", {method:"POST",
                body: JSON.stringify({mode:"ble"})});
  if(!r.ok){ alert("Gagal connect BLE: "+JSON.stringify(r)); }
  poll();
}

async function disconnect(){
  await fetchJSON("/api/disconnect", {method:"POST"});
  poll();
}

async function setScenario(){
  const v = el("scenSel").value;
  await fetchJSON("/api/scenario", {method:"POST", body: JSON.stringify({scenario:v})});
  poll();
}

async function setAutolog(){
  const on = el("swAuto").checked;
  await fetchJSON("/api/autolog", {method:"POST", body: JSON.stringify({on})});
  poll();
}

async function exportCSV(){
  const r = await fetchJSON("/api/export");
  if(r.error){ alert("Gagal export: "+JSON.stringify(r)); return; }
  // server langsung kirim file
  window.location = API + "/api/export";
}

el("btnConn").onclick = connectSerial;
el("btnBle").onclick = connectBle;
el("btnDisc").onclick = disconnect;
el("btnRefresh").onclick = async () => { await loadPorts(); poll(); };
el("btnExport").onclick = exportCSV;
el("filterIn").oninput = async () => {
  // filter dilakukan sisi server via state? Tidak ada endpoint filter; sederhanakan: sisa tampil semua.
  // (Filter klien bisa ditambahkan nanti bila perlu.)
};
el("swAuto").onchange = setAutolog;
el("scenSel").onchange = setScenario;

// Inisialisasi opsi scenario
(function initScenarios(){
  const sel = el("scenSel");
  const opts = [["(DB mati)","off"],["T1_normal","T1_normal"],["T2_void_l1","T2_void_l1"],["T3_void_l2","T3_void_l2"],["T1_run2","T1_run2"],["T2_void_l1_run2","T2_void_l1_run2"],["T3_void_l2_run2","T3_void_l2_run2"]];
  opts.forEach(([label,val])=>{
    const o = document.createElement("option");
    o.value = val; o.textContent = label;
    sel.appendChild(o);
  });
})();

// Scroll log deteksi
(function initLogScroll(){
  const lg = el("log");
  lg.onscroll = () => {
    logScrolledToBottom = (lg.scrollTop + lg.clientHeight >= lg.scrollHeight - 10);
  };
})();

// Mulai
(async function main(){
  await loadPorts();
  await poll();
  setInterval(poll, 1000);
})();
</script>
</body>
</html>"""


# ==========================================================================
#  SELFTEST
# ==========================================================================
def selftest() -> int:
    """Uji parser + render JSON tanpa server."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ok = True

    # --- parser JSON ---
    samples = [
        ('{"node_id": 3, "sensor_type": "temperature", "value": 27.5, "mode": "sleep"}',
         "3", "Temperature", "27.5", "sleep"),
        ('{"node_id": 4, "sensor_type": "humidity", "value": 61, "mode": "awake"}',
         "4", "Humidity", "61", "awake"),
        ('{"node": 1, "status_ldr": 1, "ts": 12345}', "1", "LDR", "1 (Terang)", "-"),
        ('{"node": 2, "val_ldr": 2450, "ts": 6789}', "2", "LDR", "2450", "-"),
        ('{"node":1,"origin":2,"seq":15,"val_ldr":1900,"batt_mV":3650,'
         '"awake_ms":0,"hop":1,"mode":"fallback","void_level":1,"rssi":-74,'
         '"tx_power":78,"fell_step":1,"latency_ms":42,"recv":14,"lost":1,"ts":90000}',
         "2", "LDR", "1900", "fallback"),
    ]
    for text, nid, sensor, value, mode in samples:
        rec = mon.parse_payload(text, source="test")
        good = (rec and rec.node_id == nid and rec.sensor_type == sensor
                and rec.value == value and rec.mode == mode
                and rec.numeric is not None)
        print(f"[{'OK ' if good else 'X  '}] JSON: {text[:60]}")
        if rec:
            print(f"        -> node={rec.node_id!r} sensor={rec.sensor_type!r} "
                  f"value={rec.value!r} numeric={rec.numeric} mode={rec.mode!r}")
        if not good:
            ok = False

    # --- parser CSV sink ---
    csv_samples = [
        ("1000,2,1,1,1900,3650,0,1,normal,0,-62,60,0,45,1,0",
         "2", "1900", "normal", "0", "1", 1, 0),
        ("60010,2,7,1,1500,3651,0,1,fallback,1,-76,78,1,52,6,1",
         "2", "1500", "fallback", "1", "1", 6, 1),
    ]
    for text, origin, value, mode, vlevel, hop, recv, lost in csv_samples:
        rec = mon.parse_sink_csv(text)
        good = (rec is not None and rec.origin == origin
                and rec.value == value and rec.mode == mode
                and rec.void_level == vlevel and rec.hop == hop
                and rec.recv == recv and rec.lost == lost
                and rec.pdr_pct() is not None)
        print(f"[{'OK ' if good else 'X  '}] CSV: {text}")
        if rec:
            print(f"        -> origin={rec.origin!r} via={rec.via!r} "
                  f"mode={rec.mode!r} void={rec.void_level!r} "
                  f"PDR={rec.pdr_pct():.0f}% route={rec.route!r}")
        if not good:
            ok = False
    if mon.parse_sink_csv("ms,origin,seq,node,sensor,...") is not None:
        print("[X  ] CSV header harus None"); ok = False
    else:
        print("[OK ] CSV header -> None")
    if mon.parse_payload("rst:0x5 (DEEPSLEEP_RESET),boot:0x13") is not None:
        print("[X  ] non-JSON harus None"); ok = False
    else:
        print("[OK ] non-JSON -> None")

    # fail_code
    csv_fail = [
        ("1000,2,1,1,1900,3650,0,1,normal,0,-62,60,0,45,1,0,0", "0"),
        ("60010,2,7,1,1500,3651,0,1,fallback,1,-76,78,1,52,6,1,3", "3"),
        ("1000,2,1,1,1900,3650,0,1,normal,0,-62,60,0,45,1,0", "-"),
    ]
    for text, expect in csv_fail:
        rec = mon.parse_sink_csv(text)
        good = rec is not None and rec.fail_code == expect
        print(f"[{'OK ' if good else 'X  '}] CSV fail_code={expect!r}: {text[:40]}...")
        if not good:
            ok = False

    # _fail_display
    def mk(fc, mode="-", fell="0"):
        r = mon.NodeRecord(node_id="2", sensor_type="LDR", value="1900")
        r.fail_code = fc; r.mode = mode; r.fell_step = fell
        return r
    for rec, expect in [
        (mk("0", "normal"), "✓S1-5"),
        (mk("0", "fallback", "2"), "✓L2"),
        (mk("1"), "S1✗"), (mk("3"), "S3✗"), (mk("5"), "S5✗"),
        (mk("254"), "void✗"), (mk("255"), "—"), (mk("-"), "—"), (mk(None), "—"),
    ]:
        got = mon._fail_display(rec)
        good = got == expect
        print(f"[{'OK ' if good else 'X  '}] _fail_display -> {got!r} (harapan {expect!r})")
        if not good:
            ok = False

    # --- State render JSON ---
    st = MonitorState(db_path=DB_PATH)
    # Simulasi beberapa baris
    st.handle_line("serial",
        '{"node":1,"origin":2,"seq":15,"val_ldr":1900,"batt_mV":3650,"awake_ms":0,"hop":1,"mode":"normal","void_level":0,"rssi":-36,"tx_power":78,"fell_step":0,"latency_ms":42,"recv":14,"lost":1,"ts":90000}', None)
    st.handle_line("serial",
        '{"node":1,"origin":2,"seq":16,"val_ldr":1500,"batt_mV":3651,"awake_ms":0,"hop":1,"mode":"fallback","void_level":1,"rssi":-76,"tx_power":78,"fell_step":1,"latency_ms":52,"recv":6,"lost":1,"ts":90010}', None)
    st.handle_line("serial",
        '[NBR] {"node":2,"seq":44,"dup":0,"hop":0,"n":[[1,-54,1,4200,2398,0,0],[0,-42,0,0,3075,0,0]]}', None)
    st.handle_line("serial",
        '[NBR] {"node":1,"seq":44,"dup":0,"hop":0,"n":[[0,-31,0,0,676,0,0],[2,-55,2,4200,2600,0,0]]}', None)
    st.handle_line("serial",
        '[NBR] {"node":0,"seq":0,"dup":0,"hop":0,"n":[[1,-35,1,4200,4329,0,0],[2,-47,2,4200,1931,0,0]]}', None)

    s = st.get_state()
    # nodes >= 3 (SINK/RELAY/SOURCE muncul via origin=2 dan [NBR] entries? Node record hanya dari data)
    nodes = s["nodes"]
    print(f"[{'OK ' if len(nodes)>=1 else 'X  '}] nodes count = {len(nodes)} (>=1 diharapkan)")
    if len(nodes) < 1:
        ok = False
    # rssi rows == 3 dan baris ketiga SOURCE
    rssi = s["rssi"]
    rows = rssi["rows"]
    print(f"[{'OK ' if len(rows)==3 else 'X  '}] rssi.rows == 3 (dapat {len(rows)})")
    if len(rows) != 3:
        ok = False
    labels = [r["label"] for r in rows]
    if "SOURCE" not in labels:
        print("[X  ] baris SOURCE hilang di rssi.rows"); ok = False
    else:
        print("[OK ] baris SOURCE ada di rssi.rows")
    # cell SOURCE structural
    src_row = next(r for r in rows if r["label"] == "SOURCE")
    print(f"[{'OK ' if len(src_row['cells'])==3 else 'X  '}] SOURCE cells == 3 (dapat {len(src_row['cells'])})")
    if len(src_row["cells"]) != 3:
        ok = False
    # status uji
    su = s["statusuji"]
    kode = [it["kode"] for it in su["items"]]
    print(f"[{'OK ' if kode==['T1','T2','T3'] else 'X  '}] statusuji.items = {kode}")
    if kode != ["T1", "T2", "T3"]:
        ok = False
    # beacon
    bc = s["beacon"]
    if "reporters" not in bc or len(bc["reporters"]) == 0:
        print(f"[X  ] beacon tidak memiliki pelapor: {bc}"); ok = False
    else:
        print(f"[OK ] beacon pelapor = {len(bc['reporters'])}")
    # log
    print(f"[{'OK ' if s['log'] else 'X  '}] log berisi {len(s['log'])} baris")
    if not s["log"]:
        ok = False

    print("\nHASIL SELFTEST:", "SEMUA LULUS" if ok else "ADA KEGAGALAN")
    return 0 if ok else 1


# ==========================================================================
#  ENTRY POINT
# ==========================================================================
def auto_detect_port() -> str:
    """Cari port serial WSN secara otomatis.

    Prioritas: CP210x (0x10C4) > CH34x (0x1A86) > FTDI (0x0403) >
    Arduino/CDC (0x2341) > perangkat USB-serial lain > port tanpa VID.
    Mengembalikan "" bila tidak ada atau pyserial tidak terpasang.
    """
    if not PYSERIAL_OK:
        return ""
    try:
        from serial.tools import list_ports
        prio = {0x10C4: 0, 0x1A86: 1, 0x0403: 2, 0x2341: 3}
        best, best_rank = "", 99
        for p in list_ports.comports():
            if p.vid is None:
                rank = 50          # port tanpa VID (mis. virtual) — paling akhir
            else:
                rank = prio.get(p.vid, 40)
            if rank < best_rank:
                best, best_rank = p.device, rank
        return best
    except Exception:
        return ""


def main() -> None:
    global STATE, REPLAY, WEB_PORT, BAUD

    ap = argparse.ArgumentParser(
        description="Monitoring jaringan WSN versi Web (stdlib only).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("Contoh:\n"
                "  python -X utf8 wsn_web.py --web-port 8777\n"
                "  python -X utf8 wsn_web.py --port COM7 --baud 115200 --scenario T1_normal\n"
                "  python -X utf8 wsn_web.py --replay UAS\\wsn_log_20261227_061953.csv --no-browser --web-port 8791\n"
                "  python -X utf8 wsn_web.py --selftest\n"))
    ap.add_argument("--port", default="",
                    help="port serial (mis. COM7), atau 'auto' untuk deteksi otomatis")
    ap.add_argument("--baud", type=int, default=DEFAULT_BAUD, help="baud rate serial")
    ap.add_argument("--scenario", default="off",
                    help="label skenario uji (off = DB mati; T1_normal, T2_void_l1, dst.)")
    ap.add_argument("--replay", default="", help="file untuk mode replay (tanpa hardware)")
    ap.add_argument("--replay-speed", type=float, default=REPLAY_DEFAULT_SPEED,
                    help="baris per detik untuk replay (default 50)")
    ap.add_argument("--replay-once", action="store_true",
                    help="putar replay sekali saja (default loop terus)")
    ap.add_argument("--web-port", type=int, default=DEFAULT_WEB_PORT,
                    help=f"port web server (default {DEFAULT_WEB_PORT})")
    ap.add_argument("--no-browser", action="store_true",
                    help="jangan buka browser otomatis")
    ap.add_argument("--selftest", action="store_true",
                    help="uji parser + render JSON lalu keluar (tanpa server)")
    args = ap.parse_args()

    if args.selftest:
        raise SystemExit(selftest())

    WEB_PORT = args.web_port
    BAUD = args.baud

    STATE = MonitorState(db_path=DB_PATH)

    # Terapkan scenario dari CLI (sebelumnya hanya bisa lewat /api/scenario).
    # Dibuka SEBELUM serial connect supaya baris pertama dari sink ikut tercatat.
    if args.scenario and args.scenario != "off":
        STATE.db_open(args.scenario)

    # Auto-connect serial bila --port diberikan ('auto' = deteksi otomatis)
    port = (args.port or "").strip()
    if port.lower() == "auto":
        port = auto_detect_port()
        if port:
            STATE.log_info(f"[SERIAL] Port terdeteksi otomatis: {port}")
        else:
            STATE.log_err("Auto-detect: tidak ada port serial terpasang "
                          "(cek kabel sink / driver CP210x).")
    if port:
        STATE.serial_connect(port, BAUD)

    # Replay
    if args.replay:
        REPLAY = ReplayThread(
            STATE, args.replay, args.replay_speed, args.replay_once,
            STATE.log_info)
        REPLAY.start()
        # Tandai aktif (mode serial agar guard sumber lolos)
        STATE._connected = True
        STATE._active_mode = "serial"
        STATE._active_target = f"replay:{args.replay}"

    # Buka browser
    if not args.no_browser:
        def _open_browser():
            time.sleep(1.0)
            try:
                webbrowser.open(f"http://127.0.0.1:{WEB_PORT}/")
            except Exception:
                pass
        threading.Thread(target=_open_browser, daemon=True).start()

    server = ThreadingHTTPServer(("127.0.0.1", WEB_PORT), WSNHandler)
    print(f"WSN Web Monitor berjalan di http://127.0.0.1:{WEB_PORT}/")
    print("Tekan Ctrl+C untuk berhenti.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if REPLAY:
            REPLAY.stop()
        if STATE:
            STATE.serial_disconnect()
            STATE.db_close()
        server.server_close()


if __name__ == "__main__":
    main()
