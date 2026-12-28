#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wsn_db.py — Database SQLite untuk project UAS WSN
===================================================
Menangkap baris CSV serial sink + event fallback -> tabel SQLite
`uas_wsn.db` (§3.9 RENCANA_KERJA).

Cara pakai:
  # 1) Rekam langsung dari port serial sink (otomatis parse CSV):
  python wsn_db.py --port COM7 --scenario T1_normal

  # 2) Impor dari file CSV hasil auto-log/copy serial:
  python wsn_db.py --csv data/sink_T1.csv --scenario T1_normal

Skema tabel:
  packets(id, ts_ms, scenario, origin, seq, node, sensor, batt_mv, awake_ms,
          hop, mode, void_level, rssi_dbm, tx_power, fell_step, latency_ms,
          diterima, hilang, received_at)
  events (id, ts, scenario, node, event, detail, received_at)

Dipakai oleh db_stats.py (ringkasan) & upload_drive.py (unggah).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
import time

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uas_wsn.db")

# Header CSV sink (Sink_Gateway.ino) — kolom lama dulu, fail_code (baru) di belakang
CSV_HEADER = [
    "ms", "origin", "seq", "node", "sensor", "batt_mV", "awake_ms", "hop",
    "mode", "void_level", "rssi_dbm", "tx_power", "fell_step", "latency_ms",
    "diterima", "hilang", "fail_code",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS packets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts_ms      INTEGER,
  scenario   TEXT,
  origin     INTEGER,
  seq        INTEGER,
  node       INTEGER,
  sensor     INTEGER,
  batt_mv    INTEGER,
  awake_ms   INTEGER,
  hop        INTEGER,
  mode       TEXT,
  void_level INTEGER,
  rssi_dbm   INTEGER,
  tx_power   INTEGER,
  fell_step  INTEGER,
  latency_ms INTEGER,
  diterima   INTEGER,
  hilang     INTEGER,
  received_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts         TEXT,
  scenario   TEXT,
  node       INTEGER,
  event      TEXT,
  detail     TEXT,
  received_at TEXT
);
CREATE TABLE IF NOT EXISTS neighbor_report(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT, reporter INTEGER, seq INTEGER,
  dup_dropped INTEGER, hop_dropped INTEGER, entries_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_packets_scenario ON packets(scenario);
CREATE INDEX IF NOT EXISTS idx_packets_origin_seq ON packets(origin, seq);
"""


def get_db(path: str = DB_PATH) -> sqlite3.Connection:
    # check_same_thread=False: koneksi dibuka di thread main/API tetapi
    # baris masuk ditulis dari thread serial/replay (wsn_web.py). Tanpa ini
    # muncul "SQLite objects created in a thread can only be used in that
    # same thread" dan paket T3 tidak pernah tersimpan. Akses tetap satu
    # transport aktif pada satu waktu + kemutakhiran data dijaga lock monitor.
    con = sqlite3.connect(path, check_same_thread=False)
    con.executescript(SCHEMA)
    _migrate(con)
    return con


def _migrate(con: sqlite3.Connection) -> None:
    """Migrasi idempoten: tambah kolom fail_code ke packets bila belum ada.

    Baris lama dibiarkan (nilai baru diisi DEFAULT '-', tidak di-update
    secara manual) dan tidak ada data lama yang dihapus/diubah.
    """
    cols = {r[1] for r in con.execute("PRAGMA table_info(packets)")}
    if "fail_code" not in cols:
        con.execute("ALTER TABLE packets ADD COLUMN fail_code TEXT DEFAULT '-'")
        con.commit()


def ingest_nbr(con: sqlite3.Connection, reporter, seq, dup, hop,
               entries: list) -> None:
    """Simpan satu laporan tabel tetangga [NBR] ke tabel neighbor_report."""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    con.execute(
        "INSERT INTO neighbor_report (ts,reporter,seq,dup_dropped,hop_dropped,entries_json) "
        "VALUES (?,?,?,?,?,?)",
        (now, _num(reporter), _num(seq), _num(dup), _num(hop), json.dumps(entries)),
    )
    con.commit()


def _num(v: str, default=0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def parse_csv_line(line: str) -> dict | None:
    """Parse satu baris CSV sink (16 kolom lama / 17 kolom baru) -> dict.

    Baris lama (tanpa fail_code) tetap valid; fail_code diisi '-' untuknya.
    None bila bukan data paket.
    """
    line = line.strip()
    if not line or line.startswith("ms,") or line.startswith("["):
        return None
    parts = next(csv.reader([line]))
    if len(parts) < 16:        # minimal kolom lama; 17 = dengan fail_code
        return None
    row = dict(zip(CSV_HEADER, parts[: len(CSV_HEADER)]))
    # validasi minimal: origin & seq harus angka
    if not row["origin"].isdigit() or not row["seq"].isdigit():
        return None
    # fail_code hanya ada pada baris baru (17 kolom); kolom lama -> '-'
    fc = parts[16] if len(parts) > 16 else "-"
    row["fail_code"] = fc if fc else "-"
    return row


RE_STATUS = re.compile(
    r"\[SINK\] STATUS: node (\d+) mode=FALLBACK void_level=(\d+) fell_step=L(\d+) tx=(-?\d+)"
)
RE_ANY = re.compile(r"\[(SOURCE|RELAY|SINK)\]\s+(.*)")


def ingest_line(con: sqlite3.Connection, line: str, scenario: str) -> str | None:
    """Simpan satu baris serial sink. Return 'packet'/'event'/None."""
    now = time.strftime("%Y-%m-%d %H:%M:%S")

    row = parse_csv_line(line)
    if row:
        con.execute(
            "INSERT INTO packets (ts_ms,scenario,origin,seq,node,sensor,batt_mv,"
            "awake_ms,hop,mode,void_level,rssi_dbm,tx_power,fell_step,latency_ms,"
            "diterima,hilang,fail_code,received_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                _num(row["ms"]), scenario, _num(row["origin"]), _num(row["seq"]),
                _num(row["node"]), _num(row["sensor"]), _num(row["batt_mV"]),
                _num(row["awake_ms"]), _num(row["hop"]), row["mode"],
                _num(row["void_level"]), _num(row["rssi_dbm"]),
                _num(row["tx_power"]), _num(row["fell_step"]),
                _num(row["latency_ms"]), _num(row["diterima"]),
                _num(row["hilang"]), row.get("fail_code", "-"), now,
            ),
        )
        con.commit()
        return "packet"

    m = RE_STATUS.search(line)
    if m:
        con.execute(
            "INSERT INTO events (ts,scenario,node,event,detail,received_at) "
            "VALUES (?,?,?,?,?,?)",
            (now, scenario, _num(m.group(1)), "fallback_status",
             f"void_level={m.group(2)} fell_step=L{m.group(3)} tx={m.group(4)}", now),
        )
        con.commit()
        return "event"

    m = RE_ANY.search(line)
    if m and ("VOID" in line or "FALLBACK" in line or "L4" in line):
        con.execute(
            "INSERT INTO events (ts,scenario,node,event,detail,received_at) "
            "VALUES (?,?,?,?,?,?)",
            (now, scenario, 0, m.group(1).lower(), m.group(2)[:200], now),
        )
        con.commit()
        return "event"

    return None


def ingest_csv_file(path: str, scenario: str, db: str = DB_PATH) -> tuple[int, int]:
    con = get_db(db)
    npack = nev = 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            r = ingest_line(con, line, scenario)
            if r == "packet":
                npack += 1
            elif r == "event":
                nev += 1
    con.close()
    return npack, nev


def ingest_serial(port: str, baud: int, scenario: str, db: str = DB_PATH,
                  duration: float = 0.0) -> None:
    try:
        import serial  # pyserial
    except ImportError:
        print("pyserial belum terpasang: pip install pyserial", file=sys.stderr)
        sys.exit(1)
    con = get_db(db)
    print(f"Membuka {port} @ {baud} (scenario={scenario}, db={db})...")
    print("Tekan Ctrl+C untuk berhenti." if duration <= 0 else
          f"Rekam {duration} detik...")
    t0 = time.time()
    npack = nev = 0
    ser = serial.Serial()
    ser.port = port; ser.baudrate = baud; ser.timeout = 1.0
    ser.dtr = False; ser.rts = False   # jangan reset sink / korup output
    ser.open()
    with ser:
        try:
            while True:
                if duration > 0 and time.time() - t0 >= duration:
                    break
                raw = ser.readline()
                if not raw:
                    continue
                line = raw.decode("utf-8", errors="replace").rstrip()
                if not line:
                    continue
                r = ingest_line(con, line, scenario)
                if r == "packet":
                    npack += 1
                    print(f"  [pkt] {line}")
                elif r == "event":
                    nev += 1
                    print(f"  [evt] {line}")
        except KeyboardInterrupt:
            pass
    con.close()
    print(f"Selesai: {npack} paket, {nev} event -> {db}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Rekam data sink UAS WSN ke SQLite.")
    ap.add_argument("--port", help="port serial sink, mis. COM7")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--csv", help="impor dari file CSV serial sink")
    ap.add_argument("--scenario", required=True,
                    help="label skenario uji, mis. T1_normal / T2_void_l1")
    ap.add_argument("--db", default=DB_PATH, help="path database SQLite")
    ap.add_argument("--duration", type=float, default=0,
                    help="lama rekam serial (detik, 0 = terus menerus)")
    args = ap.parse_args()

    if args.csv:
        npack, nev = ingest_csv_file(args.csv, args.scenario, args.db)
        print(f"Impor {args.csv}: {npack} paket, {nev} event -> {args.db}")
    elif args.port:
        ingest_serial(args.port, args.baud, args.scenario, args.db, args.duration)
    else:
        ap.error("butuh --port atau --csv")


if __name__ == "__main__":
    main()
