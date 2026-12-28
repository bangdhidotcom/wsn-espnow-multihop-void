#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
db_stats.py — Ringkasan statistik dari uas_wsn.db (project UAS WSN)
====================================================================
Menghasilkan tabel ringkasan per skenario (T1..T5) untuk laporan/demo:
  - PDR per origin (paket diterima / seq terbesar)
  - Latensi end-to-end (min/avg/max)
  - Jumlah fallback & distribusi langkah L1..L4
  - Void level terdeteksi, RSSI rata-rata, hop rata-rata

Cara pakai:
  python db_stats.py                      # semua skenario
  python db_stats.py --scenario T1_normal # satu skenario
  python db_stats.py --csv-out ringkas.csv
  python db_stats.py --db E:\\wsn-praktikum\\UAS\\data\\uas_wsn.db
"""

from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import sys

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uas_wsn.db")


def _avg(vals):
    return sum(vals) / len(vals) if vals else 0


def scenario_summary(con: sqlite3.Connection, scenario: str) -> list[dict]:
    rows = []
    origins = [r[0] for r in con.execute(
        "SELECT DISTINCT origin FROM packets WHERE scenario=? ORDER BY origin",
        (scenario,))]
    for origin in origins:
        # DEDUP per (origin,seq): L4 broadcast bisa diterima sink 2×
        # (langsung via relay) — hitung tiap seq sekali saja.
        pkts = []
        seen_seq = set()
        for row in con.execute(
                "SELECT seq, hop, rssi_dbm, latency_ms, mode, void_level, "
                "fell_step, diterima, hilang, id FROM packets "
                "WHERE scenario=? AND origin=? ORDER BY id",
                (scenario, origin)):
            if row[0] in seen_seq:
                continue
            seen_seq.add(row[0])
            pkts.append(row)
        if not pkts:
            continue

        # PDR memakai jumlah baris BENAR-BENAR terekam di skenario ini
        # (bukan hitungan kumulatif sink — sink menghitung sejak boot,
        # bisa mencakup paket di luar jendela rekaman/impor).
        # hilang = kolom 'hilang' sink (loncatan seq dalam jendela).
        recv = len(pkts)
        lost = pkts[-1][8] if pkts[-1][8] is not None else 0
        sent = recv + lost
        pdr = 100.0 * recv / sent if sent else 0.0

        hops = [p[1] for p in pkts if p[1] is not None]
        rssis = [p[2] for p in pkts if p[2] is not None]
        lats = [p[3] for p in pkts if p[3] is not None]
        fb = [p for p in pkts if p[4] == "fallback"]
        steps = [p[6] for p in fb if p[6] is not None]
        voids = [p[5] for p in pkts if p[5]]

        rows.append({
            "scenario": scenario,
            "origin": origin,
            "terkirim": sent,
            "diterima": recv,
            "hilang": max(sent - recv, 0),
            "pdr_pct": round(pdr, 1),
            "hop_avg": round(_avg(hops), 2),
            "rssi_avg": round(_avg(rssis), 1) if rssis else "",
            "lat_avg_ms": round(_avg(lats), 1) if lats else "",
            "lat_max_ms": max(lats) if lats else "",
            "fallback_n": len(fb),
            "L1": steps.count(1), "L2": steps.count(2),
            "L3": steps.count(3), "L4": steps.count(4),
            "void_max_level": max(voids) if voids else 0,
        })
    return rows


def event_summary(con: sqlite3.Connection, scenario: str) -> list[tuple]:
    return list(con.execute(
        "SELECT ts, node, event, detail FROM events WHERE scenario=? "
        "ORDER BY id", (scenario,)))


def main() -> None:
    ap = argparse.ArgumentParser(description="Statistik uji UAS WSN dari SQLite.")
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--scenario", help="satu skenario saja (default: semua)")
    ap.add_argument("--csv-out", help="simpan ringkasan ke CSV")
    ap.add_argument("--events", action="store_true",
                    help="tampilkan juga log event (void/fallback)")
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print(f"Database tidak ada: {args.db}", file=sys.stderr)
        sys.exit(1)

    con = sqlite3.connect(args.db)
    scenarios = ([args.scenario] if args.scenario else
                 [r[0] for r in con.execute(
                     "SELECT DISTINCT scenario FROM packets ORDER BY scenario")])
    if not scenarios:
        print("Belum ada data paket di database.")
        sys.exit(0)

    all_rows: list[dict] = []
    for sc in scenarios:
        rows = scenario_summary(con, sc)
        all_rows.extend(rows)
        print(f"\n=== {sc} ===")
        if not rows:
            print("  (tidak ada paket)")
            continue
        hdr = ("origin | kirim | terima | hilang | PDR%  | hop  | RSSI  | "
               "lat_avg | lat_max | fb | L1 L2 L3 L4 | voidMax")
        print("  " + hdr)
        for r in rows:
            print(f"  {r['origin']:>6} | {r['terkirim']:>5} | {r['diterima']:>6} | "
                  f"{r['hilang']:>5} | {r['pdr_pct']:>5} | {r['hop_avg']:>4} | "
                  f"{str(r['rssi_avg']):>5} | {str(r['lat_avg_ms']):>7} | "
                  f"{str(r['lat_max_ms']):>7} | {r['fallback_n']:>2} | "
                  f"{r['L1']:>2} {r['L2']:>2} {r['L3']:>2} {r['L4']:>2} | "
                  f"{r['void_max_level']:>7}")
        if args.events:
            evs = event_summary(con, sc)
            if evs:
                print("  -- event --")
                for ts, node, ev, detail in evs:
                    print(f"    {ts} node={node} {ev}: {detail}")

    if args.csv_out and all_rows:
        with open(args.csv_out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(all_rows[0].keys()))
            w.writeheader()
            w.writerows(all_rows)
        print(f"\nRingkasan -> {args.csv_out}")

    con.close()


if __name__ == "__main__":
    main()
