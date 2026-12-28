#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
upload_drive.py — Unggah hasil rekaman UAS WSN ke Google Drive (§3.9)
=======================================================================
Dua jalur:

  JALUR A (otomatis, butuh sekali setup kredensial):
    python upload_drive.py --zip            # pakai pydrive2 + token
    Setup sekali:
      pip install pydrive2
      python upload_drive.py --auth         # buka browser, login Google,
                                            # simpan token ke drive_token.json
    Butuh file client_secret (OAuth Client ID, tipe "Desktop app") dari
    Google Cloud Console -> disimpan sebagai client_secret.json di folder ini.

  JALUR B (tanpa kredensial, selalu bisa jalan):
    python upload_drive.py --zip-only
      -> membuat uas_wsn_rekaman_<tanggal>.zip berisi:
           uas_wsn.db, semua CSV, ringkasan stats CSV, README_link.txt
      -> Anda tinggal drag ke Google Drive, klik "Bagikan" -> "Salin link",
         lalu tempel link itu ke README_link.txt / laporan / slide demo.

Syarat demo: link Google Drive berisi database hasil rekaman.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
UAS_ROOT = os.path.dirname(HERE)                 # E:\\wsn-praktikum\\UAS
DATA_DIR = os.path.join(UAS_ROOT, "data")
DB_PATH = os.path.join(DATA_DIR, "uas_wsn.db")

TOKEN_FILE = os.path.join(HERE, "drive_token.json")
CLIENT_SECRET = os.path.join(HERE, "client_secret.json")
FOLDER_NAME = "UAS WSN Rekaman"


def collect_files() -> list[str]:
    """Kumpulkan semua bukti rekaman yang tersedia."""
    out = []
    if os.path.exists(DB_PATH):
        out.append(DB_PATH)
    if os.path.isdir(DATA_DIR):
        for name in sorted(os.listdir(DATA_DIR)):
            if name.lower().endswith((".csv", ".txt", ".png")):
                out.append(os.path.join(DATA_DIR, name))
    # ringkasan stats terbaru (jika ada di tools/)
    tools = os.path.join(HERE)
    for name in sorted(os.listdir(tools)):
        if name.startswith("ringkas") and name.endswith(".csv"):
            out.append(os.path.join(tools, name))
    return out


def make_zip() -> str:
    os.makedirs(DATA_DIR, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    zpath = os.path.join(DATA_DIR, f"uas_wsn_rekaman_{stamp}.zip")
    files = collect_files()
    if not files:
        print("Belum ada file rekaman di data/. Jalankan uji dulu "
              "(wsn_db.py / monitor --autolog).", file=sys.stderr)
        sys.exit(1)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, arcname=os.path.relpath(f, UAS_ROOT))
        readme = (
            "UAS WSN - Rekaman Hasil Uji\n"
            "============================\n"
            f"Dibuat : {dt.datetime.now():%Y-%m-%d %H:%M:%S}\n"
            "Isi    : uas_wsn.db (SQLite), CSV serial sink, ringkasan statistik.\n"
            "\n"
            "Buka database:\n"
            "  sqlite3 uas_wsn.db\n"
            "  atau DB Browser for SQLite\n"
            "Ringkasan (PDR, latensi, fallback L1-L4):\n"
            "  python tools/db_stats.py --db data/uas_wsn.db --events\n"
            "\n"
            "LINK GOOGLE DRIVE: tempel di sini setelah file diunggah & dibagikan.\n"
            "  https://drive.google.com/...\n"
        )
        z.writestr("README_link.txt", readme)
    print(f"ZIP dibuat: {zpath}")
    for f in files:
        print(f"  + {os.path.relpath(f, UAS_ROOT)}")
    return zpath


def upload_drive(zip_path: str) -> None:
    """Jalur A: unggah via pydrive2 (butuh token OAuth sekali setup)."""
    if not os.path.exists(TOKEN_FILE):
        print("Token Drive belum ada.\n"
              "  1) pip install pydrive2\n"
              "  2) Siapkan client_secret.json (OAuth Desktop) di folder tools/\n"
              "  3) python upload_drive.py --auth\n"
              "Atau pakai jalur B: python upload_drive.py --zip-only",
              file=sys.stderr)
        sys.exit(1)
    try:
        from pydrive2.auth import GoogleAuth
        from pydrive2.drive import GoogleDrive
    except ImportError:
        print("pydrive2 belum terpasang: pip install pydrive2", file=sys.stderr)
        sys.exit(1)

    gauth = GoogleAuth()
    gauth.LoadCredentialsFile(TOKEN_FILE)
    if gauth.credentials is None:
        print("Token tidak valid, ulangi --auth.", file=sys.stderr); sys.exit(1)
    if gauth.access_token_expired:
        gauth.Refresh()
        gauth.SaveCredentialsFile(TOKEN_FILE)
    drive = GoogleDrive(gauth)

    # cari/buat folder tujuan
    folder_id = None
    for f in drive.ListFile(
            {"q": f"title='{FOLDER_NAME}' and mimeType='application/vnd.google-apps.folder' "
                  "and trashed=false"}).GetList():
        folder_id = f["id"]; break
    if not folder_id:
        nf = drive.CreateFile({"title": FOLDER_NAME,
                               "mimeType": "application/vnd.google-apps.folder"})
        nf.Upload(); folder_id = nf["id"]

    gfile = drive.CreateFile({"title": os.path.basename(zip_path),
                              "parents": [{"id": folder_id}]})
    gfile.SetContentFile(zip_path)
    gfile.Upload()
    link = f"https://drive.google.com/file/d/{gfile['id']}/view"
    print(f"Terunggah: {link}")
    # tulis link ke README agar tinggal salin
    with open(os.path.join(DATA_DIR, "LINK_DRIVE.txt"), "w", encoding="utf-8") as fh:
        fh.write(link + "\n")
    print(f"Link juga disimpan ke data/LINK_DRIVE.txt")


def do_auth() -> None:
    try:
        from pydrive2.auth import GoogleAuth
    except ImportError:
        print("pip install pydrive2", file=sys.stderr); sys.exit(1)
    gauth = GoogleAuth()
    if os.path.exists(CLIENT_SECRET):
        # pydrive2 membaca settings["client_config_file"] (BUKAN atribut
        # ClientConfigFile — itu diabaikan dan jatuh ke 'client_secrets.json')
        gauth.settings["client_config_file"] = CLIENT_SECRET
    # Minta HANYA scope drive.file (file yang dibuat app ini) — konsisten
    # dengan daftar scope di consent screen (Data Access).
    # Key pydrive2 = "oauth_scope" (bukan "scope").
    gauth.settings["oauth_scope"] = ["https://www.googleapis.com/auth/drive.file"]
    # WAJIB: tanpa ini token tanpa refresh_token -> upload berikutnya
    # gagal "No refresh_token found" saat access expired.
    gauth.settings["get_refresh_token"] = True
    gauth.LocalWebserverAuth()          # buka browser, login sekali
    gauth.SaveCredentialsFile(TOKEN_FILE)
    print(f"Token tersimpan: {TOKEN_FILE}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Unggah rekaman UAS WSN ke Google Drive.")
    ap.add_argument("--zip", action="store_true", help="buat ZIP lalu unggah (Jalur A)")
    ap.add_argument("--zip-only", action="store_true",
                    help="hanya buat ZIP (Jalur B, tanpa kredensial)")
    ap.add_argument("--auth", action="store_true",
                    help="sekali setup: login Google -> drive_token.json")
    args = ap.parse_args()

    if args.auth:
        do_auth(); return
    zpath = make_zip()
    if args.zip:
        upload_drive(zpath)
    else:
        print("\nJalur B (manual): drag ZIP di atas ke Google Drive, "
              "Bagikan -> Salin link, tempel ke README_link.txt.")


if __name__ == "__main__":
    main()
