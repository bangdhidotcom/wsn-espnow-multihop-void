# -*- coding: utf-8 -*-
"""
build_v2.py — Dokumen Pendukung Demo UAS WSN (redesain total)
Prinsip: (1) tinggi shape dihitung otomatis dari teks, (2) konten teks
memakai tabel/paragraf Word (auto-height), (3) shape hanya di halaman
khusus diagram, (4) jarak lega & terukur.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _docx_shapes import *          # helper shapes, warna, tabel, styling
from _docx_shapes import _cell_fill  # underscore tidak ikut import *
from docx import Document
from docx.shared import Pt, Mm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

OUT = os.path.join(OUT_DIR, "Dokumen_Pendukung_Demo_UAS.docx")

# ================= DATA (hasil uji authoritative: ringkasan_uji.csv) =================
HASIL = [
    ("T1 normal",         39,  37,  2, 94.9, 1.0, -40.4, 15.5, 0,  "0/0/0/0 · void_max 0"),
    ("T2 void L1",        20,  18,  2, 90.0, 0.0, -42.2,  7.3, 18, "18/0/0/0 · void_max 1"),
    ("T3 void L2",       108,  96, 12, 88.9, 0.89, -55.6, 14.2, 90, "41/28/8/13 · void_max 2"),
]
DISTRIBUSI = [("L1", 41, GREEN), ("L2", 28, BLUE),
              ("L3", 8, AMBER), ("L4", 13, RED)]
VOID_LEVEL = [("Level 1 (Source)", 18, BLUE), ("Level 2 (Relay)", 90, AMBER)]

# ================= KALIBRASI RSSI → JARAK (terverifikasi 27-12-2026) ========
# Pengukuran kalibrasi di lingkungan uji nyata (kamar 3×3 m), 3 ronde
# ulangan per jarak, monotonik: 1 m -> -53.8, 2 m -> -55.5, 3 m -> -57.5 dBm.
# Fit log-distance RSSI = A - 10*n*log10(d): A = -53.6 dBm, n = 0.75 (R2 0.96).
# KAL_TABEL = konversi ambang tangga fallback ke meter (d = 10^((A-RSSI)/(10n))):
#   -45 -> 0.07 m | -49 -> 0.24 m | -53 -> 0.83 m | -56 -> 2.09 m | -57 -> 2.84 m
KAL_A = -53.6       # RSSI referensi pada jarak 1 meter (dBm)
KAL_N = 0.75        # exponent lingkungan log-distance
KAL_TABEL = [       # daftar (dBm, meter) — ambang firmware -> jarak ekuivalen
    ("\u221245", "0,07"),    # Normal (S1)
    ("\u221249", "0,24"),    # batas bawah L1
    ("\u221253", "0,83"),    # batas bawah L2
    ("\u221256", "2,09"),    # batas bawah L3
    ("\u221257", "2,84"),    # L4 (<= \u221257 -> >= 2,84 m)
]


# ================= HELPER BARU =================
def est_tinggi(teks, lebar_mm, size_pt, pad=3.0, safety=1.5):
    """Tinggi shape (mm) yang dibutuhkan untuk sebuah teks.
    safety 1.5 agar TIDAK PERNAH kekecil (Word menambah jarak baris)."""
    if not teks:
        return pad + 3
    # perkiraan lebar karakter Segoe UI ≈ 0.185 × ukuran font (mm per pt)
    per_baris = max(4, int(lebar_mm / (size_pt * 0.185)))
    baris = 0
    for seg in str(teks).split("\n"):
        baris += max(1, -(-len(seg) // per_baris))
    tinggi = baris * (size_pt * 0.42) * safety + pad
    return round(tinggi + 0.5, 1)


def shape_t(doc, x, y, w, teks, *, size=8, pad=2.4, **kw):
    """Shape dengan tinggi OTOMATIS mengikuti teks (tidak pernah kekecil)."""
    h = est_tinggi(teks, w - 3, size, pad)
    add_shape(doc, x, y, w, h, text=teks, size=size, **kw)
    return y + h


def pita(doc, teks, warna=NAVY, ukuran=12, tinggi=10, x=16, w=178):
    """Pita judul = paragraf ber-shading (auto lebar, tidak mungkin
    menimpa elemen lain karena mengalir)."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(0)
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), warna)
    pPr.append(shd)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(teks)
    r.bold = True; r.font.name = "Segoe UI"
    r.font.size = Pt(ukuran)
    r.font.color.rgb = RGBColor.from_string("FFFFFF")
    return p


def kartu_tabel(doc, daftar, lebar_total=178, font=8, isi_font=7.5):
    """Kartu horizontal (header warna + isi) sebagai TABEL — auto-height,
    sejajar, tidak mungkin tumpang tindih.
    daftar = [(judul, warna_header, isi), ...]"""
    n = len(daftar)
    t = doc.add_table(rows=2, cols=n)
    t.alignment = 1
    t.autofit = False
    lebar = lebar_total // n
    for j, (judul, warna, isi) in enumerate(daftar):
        # header
        c = t.rows[0].cells[j]
        c.text = ""
        pp = c.paragraphs[0]; pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        rr = pp.add_run(judul); rr.bold = True; rr.font.name = "Segoe UI"
        rr.font.size = Pt(font); rr.font.color.rgb = RGBColor.from_string("FFFFFF")
        _cell_fill(c, warna)
        # isi
        c2 = t.rows[1].cells[j]
        c2.text = ""
        pp2 = c2.paragraphs[0]; pp2.alignment = WD_ALIGN_PARAGRAPH.LEFT
        rr2 = pp2.add_run(isi); rr2.font.name = "Segoe UI"
        rr2.font.size = Pt(isi_font)
        rr2.font.color.rgb = RGBColor.from_string(INK)
        _cell_fill(c2, PAPER)
        c.width = Mm(lebar); c2.width = Mm(lebar)
    _spasi_tabel(t, 60)
    return t


def _spasi_tabel(t, twips):
    """Padding seluruh sel tabel (biar lega)."""
    for row in t.rows:
        for cell in row.cells:
            tcPr = cell._tc.get_or_add_tcPr()
            mar = OxmlElement("w:tcMar")
            for sisi, val in (("top", twips), ("bottom", twips),
                              ("left", 90), ("right", 90)):
                e = OxmlElement(f"w:{sisi}")
                e.set(qn("w:w"), str(val)); e.set(qn("w:type"), "dxa")
                mar.append(e)
            tcPr.append(mar)


def spacer(doc, mm):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(max(1, int(mm * 2.8346)))
    r = p.add_run(""); r.font.size = Pt(1)
    return p


def hyperlink(paragraph, url, teks, warna=BLUE, size=9, bold=True):
    """Tambahkan hyperlink yang bisa diklik di PDF."""
    part = paragraph.part
    r_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/"
        "relationships/hyperlink",
        is_external=True)
    hl = OxmlElement("w:hyperlink")
    hl.set(qn("r:id"), r_id)
    r = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    rf = OxmlElement("w:rFonts")
    rf.set("ascii", "Segoe UI"); rf.set("hAnsi", "Segoe UI")
    rPr.append(rf)
    if bold:
        rPr.append(OxmlElement("w:b"))
    col = OxmlElement("w:color"); col.set(qn("w:val"), warna)
    rPr.append(col)
    u = OxmlElement("w:u"); u.set(qn("w:val"), "single")
    rPr.append(u)
    sz = OxmlElement("w:sz"); sz.set(qn("w:val"), str(int(size * 2)))
    rPr.append(sz)
    r.append(rPr)
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = teks
    r.append(t)
    hl.append(r)
    paragraph._p.append(hl)
    return paragraph


def paragraf_warna(doc, judul, isi, warna=GREEN_L, garis=GREEN):
    """Paragraf ber-shading dengan judul tebal (pengganti shape kotak)."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.15
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), warna)
    pPr.append(shd)
    r1 = p.add_run(judul + "  ")
    r1.bold = True; r1.font.name = "Segoe UI"; r1.font.size = Pt(9.5)
    r1.font.color.rgb = RGBColor.from_string(garis)
    r2 = p.add_run(isi)
    r2.font.name = "Segoe UI"; r2.font.size = Pt(9)
    r2.font.color.rgb = RGBColor.from_string(INK)
    return p


# ==========================================================================
def build():
    doc = Document()
    set_page(doc)
    st = doc.styles["Normal"]
    st.font.name = "Segoe UI"
    st.font.size = Pt(10)

    h_sampul(doc)
    h_mengapa(doc)
    h_topologi(doc)          # halaman khusus diagram
    h_alur(doc)              # halaman khusus diagram
    h_syarat(doc)
    h_monitoring(doc)        # halaman khusus diagram (sketsa tabel tetangga)
    h_kalibrasi(doc)         # kalibrasi RSSI → jarak (parameterisasi)
    h_grafik_pdr(doc)        # halaman khusus diagram
    h_distribusi(doc)        # halaman khusus diagram
    h_tabel_hasil(doc)
    h_kesimpulan(doc)
    h_lampiran(doc)

    os.makedirs(OUT_DIR, exist_ok=True)
    doc.save(OUT)
    print("DOCX v2 dibuat:", OUT)


# ==========================================================================
# H1 — SAMPUL (semua mengalir; hanya pita ber-shading + tabel)
# ==========================================================================
def h_sampul(doc):
    pita(doc, "DOKUMEN PENDUKUNG DEMO  ·  JARINGAN SENSOR NIRKABEL",
         NAVY, ukuran=12.5)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(3)
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), AMBER)
    pPr.append(shd)
    r = p.add_run("Penerapan Routing Multi-hop pada WSN Berbasis ESP-NOW "
                  "— Penanganan Void Dua Mode")
    r.bold = True; r.font.name = "Segoe UI"; r.font.size = Pt(10)
    r.font.color.rgb = RGBColor.from_string("FFFFFF")

    p1 = doc.add_paragraph()
    p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p1.paragraph_format.space_before = Pt(24)
    p1.paragraph_format.space_after = Pt(2)
    r = p1.add_run("PENERAPAN ROUTING MULTI-HOP")
    r.bold = True; r.font.name = "Segoe UI"; r.font.size = Pt(24)
    r.font.color.rgb = RGBColor.from_string(NAVY)

    p2 = doc.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p2.paragraph_format.space_after = Pt(10)
    r = p2.add_run("pada WSN Berbasis ESP-NOW dengan Penanganan Void Dua Mode")
    r.bold = True; r.font.name = "Segoe UI"; r.font.size = Pt(14)
    r.font.color.rgb = RGBColor.from_string(BLUE)

    body(doc,
         "Dokumen ini menjawab ketentuan demo: (1) mengapa kelompok memilih "
         "fokus penerapan Routing, (2) bagaimana fokus tersebut diterapkan "
         "pada jaringan multi-hop yang dibangun, serta (3) hasil pengujian "
         "nyata pada 3 node ESP32 berbasis ESP-NOW tanpa internet.",
         size=10, after=10)

    # 3 chip ringkas = tabel (auto-height, sejajar)
    kartu_tabel(doc, [
        ("3 NODE · MULTI-HOP", BLUE,
         "Source → Relay → Sink (minimal 1 perantara)"),
        ("FOKUS: ROUTING", GREEN,
         "GBR greedy + penanganan void dua mode"),
        ("TANPA INTERNET", AMBER,
         "ESP-NOW kanal 1 · paket 17 byte"),
    ], font=9, isi_font=8.5)

    heading(doc, "Identitas", level=2, before=14)
    add_table(doc,
              ["Mata Kuliah", "Dosen Pengampu", "Anggota Kelompok"],
              [["Jaringan Sensor Nirkabel (WSN)",
                "Dr. Diah Risqiwati, S.T., M.T.",
                "Jimmy Candra Prayoga (202310370311146)"],
               ["Fokus Penerapan: Routing",
                "Demo: 29 Desember 2026, 11.00 WIB",
                "Hadrian Rakha Khosyi Javier (202310370311483)"],
               ["Medium: ESP-NOW (tanpa internet)", "",
                "Bambang Adhi Nurbiyanto (202310370311484)"]],
              widths=[55, 55, 68], font_size=8.5)

    heading(doc, "Ringkasan Hasil", level=2, before=14)
    rich(doc, [
        ("Jaringan teruji pada skenario uji (T1–T3), total ", False, INK),
        ("151 paket", True, BLUE),
        ("): mode normal PDR ", False, INK),
        ("94,9% lewat perantara", True, GREEN),
        ("; void level-1 di source dipulihkan L1, PDR ",
         False, INK),
        ("90,0%", True, GREEN),
        ("; void level-2 di relay dipulihkan hingga L4 broadcast, PDR ",
         False, INK),
        ("88,9%", True, GREEN),
        (". T2 gabungan (bukti utama): relay dimatikan + source didekatkan ke "
         "sink → mode normal gagal (normal mewajibkan lewat relay) → void "
         "level-1 terdeteksi → fallback L1 aktif → paket sampai lewat jalur "
         "langsung. Syarat: RSSI source→sink ≥ −45 dBm.", False, INK),
    ], size=10)

    add_page_break(doc)


# ==========================================================================
# H2 — MENGAPA ROUTING (semua mengalir: paragraf + tabel kartu)
# ==========================================================================
def h_mengapa(doc):
    heading(doc, "1.  Mengapa Memilih Fokus Penerapan Routing?", level=1,
            before=0)
    body(doc,
         "Routing menentukan bagaimana paket data berpindah dari sumber ke "
         "sink melalui node perantara. Pada jaringan multi-hop, kegagalan "
         "memilih next-hop yang tepat langsung membuat paket hilang — "
         "sehingga routing adalah lapisan paling menentukan keberhasilan "
         "pengiriman. Karena ketentuan mata kuliah menuntut minimal satu "
         "perantara pada 3 node, fokus ini terasa paling langsung dapat "
         "diuji dan didemonstrasikan.", after=10)

    heading(doc, "1.1  Alasan Pemilihan", level=2, before=2)
    kartu_tabel(doc, [
        ("TANTANGAN INTI", BLUE,
         "Multi-hop = masalah routing. Dengan 3 node, keputusan next-hop "
         "dapat diobservasi langsung per paket."),
        ("RUMIT TAPI TERUKUR", GREEN,
         "Gradient-Based Routing (GBR) sederhana, transparan, dan nilainya "
         "jelas: peringkat keterdekatan ke sink."),
        ("VOID = MASALAH NYATA", AMBER,
         "Ketika tidak ada next-hop layak, paket mentok. Inilah kelemahan "
         "GBR yang menjadi objek penanganan."),
        ("TANPA HARDWARE TAMBAHAN", RED,
         "Deteksi & pemulihan void diselesaikan murni di logika firmware, "
         "ESP-NOW tetap dipakai."),
    ], font=8, isi_font=7.5)

    heading(doc, "1.2  Masalah yang Dibangun: VOID pada GBR", level=2,
            before=14)
    body(doc,
         "GBR meneruskan paket hanya ke tetangga yang lebih dekat ke sink "
         "(gradient lebih rendah) DAN memenuhi syarat kelayakan. Void "
         "didefinisikan sebagai kondisi “tidak ada next-hop yang layak” — "
         "bukan sinyal hilang total — sehingga void dapat dibangun secara "
         "terkontrol lewat jarak/ambang RSSI, sekaligus selalu menyisakan "
         "jalur pemulihan yang bisa diuji.", after=8)

    paragraf_warna(doc, "GBR BIASA — LEMAH VOID:",
                   "jika seluruh tetangga gagal memenuhi syarat kelayakan, "
                   "tak ada next-hop → paket mentok & hilang.",
                   RED_L, RED)
    paragraf_warna(doc, "SOLUSI KAMI — DETEKSI + PEMULIHAN:",
                   "void dideteksi lewat beacon & tabel tetangga, lalu "
                   "dipulihkan bertingkat L1→L4 tanpa hardware tambahan.",
                   GREEN_L, GREEN)

    add_page_break(doc)


# ==========================================================================
# H3 — GAMBAR 1: TOPOLOGI (halaman KHUSUS — tidak ada teks lain)
# ==========================================================================
def h_topologi(doc):
    heading(doc, "2.  Bagaimana Fokus Routing Diterapkan", level=1, before=0)
    body(doc,
         "Routing diterapkan pada jaringan multi-hop 3 node berbasis "
         "ESP-NOW. Data (sensor cahaya/LDR, 10 detik sekali) berjalan dari "
         "Source melewati Relay sebelum mencapai Sink — tanpa router, "
         "Wi-Fi, maupun internet.", after=4)
    heading(doc, "Gambar 1.  Topologi Jaringan & Gradient", level=2,
            before=2, after=4)

    # ---- gradient bar (teks pendek agar tidak terpotong) ----
    y = 56
    add_shape(doc, 16, y, 178, 10, prst="roundRect", fill=PAPER,
              line=LINE, z=20)
    add_shape(doc, 18, y + 2.2, 34, 5.6, prst="roundRect", fill=NAVY,
              text="GRADIENT → SINK:", size=7.5, z=21)
    add_shape(doc, 55, y + 2.2, 26, 5.6, prst="roundRect", fill=RED,
              text="Source = 2", size=7.5, z=21)
    add_shape(doc, 83, y + 2.2, 5, 5.6, prst="rightArrow", fill=GRAY, z=21)
    add_shape(doc, 90, y + 2.2, 26, 5.6, prst="roundRect", fill=AMBER,
              text="Relay = 1", size=7.5, z=21)
    add_shape(doc, 118, y + 2.2, 5, 5.6, prst="rightArrow", fill=GRAY, z=21)
    add_shape(doc, 125, y + 2.2, 24, 5.6, prst="roundRect", fill=GREEN,
              text="Sink = 0", size=7.5, z=21)
    add_shape(doc, 152, y + 2.2, 40, 5.6, prst="roundRect", fill=None,
              line=NAVY, line_w=9525, dash="dash",
              text="ESP-NOW kanal 1", size=7, color=NAVY, z=21)
    y += 16

    # ---- tiga node: judul DI DALAM kotak, badan lebih besar ----
    ny = y
    isi_src = "Penghasil data LDR\nMAC 6C:C8:40:93:EB:40"
    isi_rly = "Node perantara (2 hop)\nMAC 6C:C8:40:93:66:A0"
    isi_snk = "Terima, hitung PDR, log\nMAC EC:E3:34:BF:77:D8"
    h_judul = 8.5
    h_badan = est_tinggi(isi_src, 46, 8, pad=7) + 6   # + ruang judul
    h_badge = 10
    h_node = h_judul + h_badan + h_badge + 5           # margin bawah

    def node(x, judul, warna_bg, warna_hdr, isi, badge):
        # kotak penampung (judul + isi + badge semuanya DI DALAM)
        add_shape(doc, x, ny, 54, h_node, prst="roundRect", fill=warna_bg,
                  line=warna_hdr, line_w=25400, z=30)
        # judul di dalam, jarak2mm dari tepi atas
        add_shape(doc, x + 2.5, ny + 2.5, 49, h_judul, prst="roundRect",
                  fill=warna_hdr, text=judul, size=9, z=31)
        # isi (nama + MAC)
        add_shape(doc, x + 3, ny + 2.5 + h_judul + 1.5, 48, h_badan - 4,
                  prst="roundRect", fill=None, text=isi, size=8,
                  color=INK, bold=False, z=31)
        # badge void di dalam, jarak dari tepi bawah
        add_shape(doc, x + 3, ny + h_node - h_badge - 2.5, 48, h_badge,
                  prst="roundRect", fill=warna_hdr, text=badge, size=7,
                  z=31)

    node(16, "NODE 2 · SOURCE", BLUE_L, BLUE, isi_src,
         "Deteksi VOID level-1 (active scan)")
    node(78, "NODE 1 · RELAY", AMBER_L, AMBER, isi_rly,
         "Deteksi VOID level-2 (passive)")
    node(140, "SINK · GATEWAY", GREEN_L, GREEN, isi_snk,
         "CSV serial + JSON BLE → database")

    # panah di celah + label jelas "HOP 1"/"HOP 2" (RSSI di catatan kaki)
    my = ny + h_node / 2 - 3
    add_shape(doc, 71, my, 6, 5.5, prst="rightArrow", fill=BLUE, z=32)
    add_shape(doc, 68.5, ny + 1.5, 11, 7, prst="roundRect", fill=BLUE,
              text="HOP 1", size=6, z=33)
    add_shape(doc, 133, my, 6, 5.5, prst="rightArrow", fill=GREEN, z=32)
    add_shape(doc, 130.5, ny + 1.5, 11, 7, prst="roundRect", fill=GREEN,
              text="HOP 2", size=6, z=33)

    # ---- panel mode (DUA-DUANYA ukuran sama) ----
    py = ny + h_node + 14
    isi1 = ("Teruskan hanya ke next-hop LAYAK penuh (S1–S5) dan lebih "
            "dekat ke sink. Source wajib melewati Relay.")
    isi2 = ("Saat void terdeteksi: L1 longgarkan ambang → L2 naik daya → "
            "L3 jalur alternatif → L4 broadcast. Setiap langkah tercatat "
            "sebagai bukti.")
    h1 = est_tinggi(isi1, 76, 7.5) + 10.5
    h2 = est_tinggi(isi2, 80, 7.5) + 10.5
    hP = max(h1, h2)                 # ukuran disamakan
    add_shape(doc, 16, py, 84, hP, prst="roundRect", fill=BLUE_L,
              line=BLUE, line_w=15875, z=40)
    add_shape(doc, 19, py + 2, 78, 6, prst="roundRect", fill=BLUE,
              text="MODE NORMAL (GBR GREEDY)", size=8, z=41)
    add_shape(doc, 19, py + 9.5, 78, hP - 11, prst="roundRect", fill=None,
              text=isi1, size=7.5, color=INK, bold=False, z=42)

    add_shape(doc, 106, py, 88, hP, prst="roundRect", fill=AMBER_L,
              line=AMBER, line_w=15875, z=40)
    add_shape(doc, 109, py + 2, 82, 6, prst="roundRect", fill=AMBER,
              text="MODE FALLBACK (PEMULIHAN VOID)", size=8, z=41)
    add_shape(doc, 109, py + 9.5, 82, hP - 11, prst="roundRect", fill=None,
              text=isi2, size=7.5, color=INK, bold=False, z=42)

    # catatan kaki (tinggi otomatis) — sertakan arti HOP & RSSI
    cy = py + hP + 8
    cat = ("Alur data: Source → (HOP 1) → Relay → (HOP 2) → Sink — ESP-NOW "
           "kanal 1, tanpa router/Wi-Fi/internet.  Uji jarak: RSSI rata-rata "
           "T1 = −40,4 dBm (normal); T3 = −55,6 dBm (terhalang).")
    shape_t(doc, 16, cy, 178, cat, fill=PAPER, line=LINE, size=7.5,
            color=GRAY, bold=False, z=45)

    add_page_break(doc)


# ==========================================================================
# H4 — GAMBAR 2: ALUR KEPUTUSAN (halaman KHUSUS, stacking otomatis)
# ==========================================================================
def h_alur(doc):
    heading(doc, "Gambar 2.  Alur Keputusan Routing & Pemulihan Void",
            level=1, before=0)
    body(doc,
         "Setiap paket yang diterima node menempuh alur evaluasi di bawah. "
         "Bila tidak ada next-hop yang lolos seluruh syarat, void "
         "terdeteksi dan paket dipulihkan melalui langkah L1–L4 secara "
         "berurutan.", after=6)

    # "Dua Level Deteksi" DI ATAS (mengalir biasa) — diagram shapes
    # diletakkan SETELAHNYA → tidak perlu spacer raksasa
    heading(doc, "Dua Level Deteksi Void (tanpa oracle)", level=2,
            before=4, after=4)
    kartu_tabel(doc, [
        ("LEVEL 1 — DI SOURCE (active scan)", BLUE,
         "Sebelum kirim: broadcast SCAN_REQ → tunggu balasan beacon 150 ms "
         "→ kumpulkan RSSI → evaluasi S1–S5. Kosong = void di source."),
        ("LEVEL 2 — DI RELAY (passive)", AMBER,
         "Tabel tetangga terisi dari beacon periodik & paket yang lewat "
         "(aging 30 dtk). Saat akan meneruskan: evaluasi → kosong = void "
         "di relay."),
    ], font=8.5, isi_font=8)

    # ===== kolom kiri: alur evaluasi (stacking otomatis) =====
    y = 92
    L, W = 16, 86

    def blokL(teks, prst, fill, **kw):
        nonlocal y
        h = est_tinggi(teks, W - 12, kw.get("size", 8), pad=4)
        add_shape(doc, L, y, W, h, prst=prst, fill=fill, text=teks, **kw)
        y += h + 5

    blokL("PAKET DATA MASUK", "flowChartTerminator", NAVY,
          size=9, color="FFFFFF")
    blokL("S4: duplikat (origin, seq)?", "hexagon", AMBER_L,
          line=AMBER, line_w=15875, size=8, color=INK, bold=True)
    blokL("S5: hop ≥ 3 (anti-loop)?", "hexagon", AMBER_L,
          line=AMBER, line_w=15875, size=8, color=INK, bold=True)
    blokL("Evaluasi tiap tetangga:  S1 RSSI ≥ −45 dBm  ·  S2 gradient "
          "lebih baik  ·  S3 energi ≥ 3300 mV", "flowChartProcess",
          BLUE_L, line=BLUE, line_w=12700, size=7.5, color=INK)
    blokL("ADA next-hop LAYAK?", "hexagon", "FFFFFF",
          line=NAVY, line_w=19050, size=8.5, color=NAVY, bold=True)
    blokL("MODE NORMAL — kirim ke next-hop (via Relay)",
          "flowChartProcess", BLUE, size=8)

    # ===== kolom kanan: void + L1..L4 (stacking) =====
    ry = 92
    RL, RW = 108, 86

    def blokR(teks, prst, fill, **kw):
        nonlocal ry
        h = est_tinggi(teks, RW - 5, kw.get("size", 8), pad=5)
        add_shape(doc, RL, ry, RW, h, prst=prst, fill=fill, text=teks, **kw)
        ry += h + 4

    blokR("TIDAK ADA YANG LAYAK = VOID TERDETEKSI", "roundRect", RED,
          size=8.5)
    for kode, judul, ket, col, bg in [
        ("L1", "Longgarkan ambang RSSI", "−45 → −49 dBm",
         GREEN, GREEN_L),
        ("L2", "Naikkan daya pancar (TX)", "19,5 dBm · ambang −53 dBm",
         BLUE, BLUE_L),
        ("L3", "Jalur alternatif", "gradient longgar · ambang −56 dBm",
         AMBER, AMBER_L),
        ("L4", "Broadcast hop-limit", "≤ −57 dBm · dibatasi HOP_MAX",
         RED, RED_L),
    ]:
        teks = f"{kode} · {judul}\n{ket}"
        h = est_tinggi(teks, RW - 20, 7.5, pad=5)
        add_shape(doc, RL, ry, 14, h, prst="flowChartProcess", fill=col,
                  text=kode, size=10, z=30)
        add_shape(doc, RL + 16, ry, RW - 16, h, prst="roundRect", fill=bg,
                  line=col, line_w=12700, text=teks, size=7.5, color=INK,
                  z=30)
        ry += h + 4
    blokR("Setiap percobaan & hasilnya DICATAT (bukti mode fallback "
          "bekerja)", "roundRect", NAVY, size=7.5)

    # tidak ada konten setelah diagram di halaman ini → aman
    add_page_break(doc)


# ==========================================================================
# H5 — SYARAT KELAYAKAN + DUA MODE (semua mengalir)
# ==========================================================================
def h_syarat(doc):
    heading(doc, "2.1  Lima Syarat Kelayakan Next-Hop", level=1, before=0)
    body(doc,
         "Sebuah node dianggap LAYAK menjadi next-hop hanya jika memenuhi "
         "SEMUA syarat berikut. Void terjadi ketika seluruh tetangga gagal "
         "salah satu syarat.", after=8)
    add_table(doc,
              ["#", "Syarat", "Implementasi", "Nilai ambang"],
              [["S1", "Kualitas link",
                "RSSI beacon/paket ≥ ambang (dilonggarkan oleh L1)",
                "≥ −45 dBm"],
               ["S2", "Gradient lebih baik",
                "Peringkat keterdekatan ke sink < pengirim",
                "relay 1 < source 2"],
               ["S3", "Energi cukup", "Tegangan baterai node ≥ ambang",
                "≥ 3300 mV"],
               ["S4", "Bukan duplikat",
                "Cache (origin, seq) 32 entri per node", "sekali paket"],
               ["S5", "Anti-loop", "Jumlah hop < HOP_MAX", "< 3 hop"]],
              widths=[10, 38, 90, 40], font_size=9)

    heading(doc, "2.2  Dua Mode Operasi", level=2, before=14)
    body(doc,
         "Penerapan nyata pada skenario uji: void level-1 (source) pulih "
         "pada langkah L1 dengan PDR tetap 100%, sedangkan void level-2 "
         "yang berat (relay terhalang) memaksa pemulihan hingga L4 broadcast.",
         size=9.5, after=8)
    kartu_tabel(doc, [
        ("MODE NORMAL (GBR GREEDY)", BLUE,
         "• Teruskan hanya ke next-hop layak penuh (S1–S5)\n"
         "• Gradient harus lebih rendah dari pengirim\n"
         "• Source wajib melewati Relay\n"
         "• Efisien, minim transmisi"),
        ("MODE FALLBACK (PEMULIHAN VOID)", AMBER,
         "• Aktif saat void terdeteksi (tidak ada yang layak)\n"
         "• Perluasan pencarian bertingkat L1→L4\n"
         "• Dipilih otomatis, tanpa campur tangan manual\n"
         "• Setiap langkah tercatat sebagai bukti"),
    ], font=9, isi_font=8.5)

    add_page_break(doc)


# ==========================================================================
# H3b — MONITORING & TABEL TETANGGA REALTIME (halaman KHUSUS, sketsa vektor)
# ==========================================================================
def _sketsa_tabel_tetangga(doc, x, y, w):
    """Sketsa tabel tetangga sebagai bentuk vektor (shapes), bukan raster.
    Setiap baris = satu shape penuh lebar dengan teks utuh (tidak terpecah
    per sel) sehingga teks yang diekstrak PDF tetap cocok dengan shape-nya.
    Kolom: Node | RSSI | Grd | Umur | Mode | Void."""
    header_h = 7
    row_h = 11
    gap = 1.2
    teks_hdr = "Node   |   RSSI   |   Grd   |   Umur   |   Mode   |   Void"
    data = [
        ["Source   |   −55   |   2   |   12 dtk   |   normal   |   —"],
        ["Relay    |   −91   |   1   |   8 dtk    |   normal   |   —"],
        ["Sink     |   0     |   0   |   —        |   gateway  |   —"],
    ]
    total_h = header_h + len(data) * row_h + (len(data) - 1) * gap
    # kotak penampung
    add_shape(doc, x, y, w, total_h, prst="roundRect", fill=PAPER,
              line=LINE, line_w=9525, z=100)
    # header bar
    add_shape(doc, x, y, w, header_h, prst="roundRect", fill=NAVY,
              text=teks_hdr, size=6.5, color="FFFFFF", bold=True, z=101)
    # baris data
    for r, teks_baris in enumerate(data):
        ry = y + header_h + r * (row_h + gap)
        fillc = "FFFFFF" if r % 2 == 0 else PAPER
        add_shape(doc, x, ry, w, row_h, prst="roundRect", fill=fillc,
                  line=LINE, line_w=6350, text=teks_baris[0], size=6.5,
                  color=INK, bold=False, z=102 + r)


def h_monitoring(doc):
    heading(doc, "3.  Monitoring & Tabel Tetangga Realtime", level=1,
            before=0, after=6)
    body(doc,
         "Setiap node memelihara tabel tetangga yang diisi secara realtime "
         "dari beacon periodik dan paket yang lewat (RSSI, gradient ke sink, "
         "umur entri, mode operasi, dan status void). Tabel ini adalah "
         "landasan deteksi void level-1 (di source) dan level-2 (di relay) "
         "serta dasar pemilihan next-hop pada mode normal dan fallback.",
         size=9.5, after=8)
    _sketsa_tabel_tetangga(doc, 16, 64, 178)
    # keterangan di bawah sketsa
    ket = ("Tabel diisi secara realtime dari tiap node. RSSI dan gradient "
           "dari beacon; umur dari last-seen beacon; mode = normal atau "
           "fallback; void = status S1–S5 (0=LOLOS, 1..5=syarat gagal, "
           "254=void). Satu baris = satu tetangga yang diketahui node.")
    shape_t(doc, 16, 118, 178, ket, size=7.5, fill=PAPER, line=LINE,
            color=INK, bold=False, z=104)
    add_page_break(doc)


def h_kalibrasi(doc):
    heading(doc, "3.1  Kalibrasi RSSI → Jarak", level=2, before=0, after=6)
    if KAL_A is None or KAL_N is None or not KAL_TABEL:
        body(doc,
             "Kalibrasi RSSI→jarak dilakukan di lingkungan uji nyata (kamar "
             "3×3 m) dengan model log-distance RSSI = A − 10·n·log10(d), di "
             "mana A = RSSI pada 1 m dan n = exponent lingkungan. Hasil "
             "kalibrasi dipakai untuk mengonversi ambang tangga fallback (−45…−57 dBm) ke "
             "meter. Parameter A dan n belum diisi; pengukuran kalibrasi "
             "dijadwalkan sebelum hari demo.", size=9.5, after=8)
    else:
        body(doc,
             "Kalibrasi RSSI→jarak dilakukan di lingkungan uji nyata (kamar "
             "3×3 m) dengan model log-distance RSSI = A − 10·n·log10(d), di "
             "mana A = RSSI pada 1 m dan n = exponent lingkungan. Pengukuran "
             "3 ronde per jarak (1 m, 2 m, 3 m) menghasilkan RSSI rata-rata "
             "−53,8 / −55,5 / −57,5 dBm — monotonik melemah seiring jarak. "
             f"Fit terbaik: A = {KAL_A} dBm, n = {KAL_N} (R² = 0,96); "
             "hasilnya dipakai untuk mengonversi ambang tangga fallback "
             "(−45…−57 dBm) ke meter pada tabel berikut.", size=9.5,
             after=8)
        rows = [[f"{d}", f"{m}"] for d, m in KAL_TABEL]
        add_table(doc, ["Ambang RSSI (dBm)", "Jarak ekuivalen (meter)"], rows,
                  widths=[60, 118], font_size=9)
        body(doc,
             "Catatan: rentang ukur valid model adalah 1–3 m; nilai di bawah "
             "1 m (ambang ≤ −53 dBm) adalah ekstrapolasi log-distance yang "
             "dipakai sebagai skala relatif, bukan jarak absolut.", size=8.5,
             after=8)
    add_page_break(doc)


# ==========================================================================
# H6 — GAMBAR 3: GRAFIK BATANG PDR (halaman KHUSUS)
# ==========================================================================
def h_grafik_pdr(doc):
    heading(doc, "4.  Hasil Pengujian", level=1, before=0)
    body(doc,
         "Pengujian dilakukan pada skenario uji T1–T3 dengan total "
         "151 paket terekam di database (uas_wsn.db). Grafik berikut "
         "menunjukkan Packet Delivery Ratio (PDR) — persentase paket yang "
         "berhasil sampai ke sink — pada tiap skenario.", after=6)
    heading(doc, "Gambar 3.  PDR per Skenario Uji (%)", level=2,
            before=2, after=4)
    # bacaan diletakkan DI ATAS (mengalir biasa) — grafik shapes
    # diletakkan setelahnya, tanpa spacer raksasa
    body(doc,
         "Bacaan: T1 normal (relay hidup) PDR 94,9% dengan hop rata-rata 1,0 "
         "— paket selalu melewati perantara. T2 (void level-1 di source) PDR "
         "90,0%, pulih melalui L1. T3 (void level-2 di relay, terhalang) PDR "
         "88,9% — 90 kejadian void dipulihkan bertingkat: L1=41, L2=28, "
         "L3=8, L4=13. Syarat pemulihan & normal: RSSI ≥ −45 dBm.", size=9.5,
         after=4)

    # area plot (konservatif: di bawah paragraf yang diperkirakan ~90mm)
    X0, Y0, W, H = 30, 106, 152, 64
    # kotak cukup tinggi agar legenda TIDAK keluar & tidak mepet bawah
    add_shape(doc, 16, 100, 178, 108, prst="roundRect", fill=PAPER,
              line=LINE, z=20)

    # gridline + label sumbu
    for pct in (0, 25, 50, 75, 100):
        yy = Y0 + H - (pct / 100.0) * H
        add_shape(doc, X0, yy, W, 0.3, prst="rect",
                  fill=(GRAY if pct == 0 else LINE), z=21)
        add_shape(doc, X0 - 11, yy - 2, 9, 4, prst="roundRect", fill=None,
                  text=f"{pct}", size=6.5, color=GRAY, bold=False,
                  align="right", z=21)

    n = len(HASIL)
    slot = W / n
    bw = slot * 0.5
    for i, h in enumerate(HASIL):
        label, kirim, terima, hilang, pdr, hop, rssi, lat, fb, bukti = h
        cx = X0 + slot * i + (slot - bw) / 2
        bh = max((pdr / 100.0) * H, 1.4)
        by = Y0 + H - bh
        col = GREEN if pdr >= 95 else (AMBER if pdr >= 60 else RED)
        add_shape(doc, cx, by, bw, bh, prst="roundRect", fill=col, z=22)
        add_shape(doc, cx - 3, by - 5.4, bw + 6, 4.8, prst="roundRect",
                  fill=None, text=f"{pdr:g}%", size=7.5, color=col, z=23)
        add_shape(doc, cx - 4, Y0 + H + 2, bw + 8, 10, prst="roundRect",
                  fill=(BLUE_L if i % 2 == 0 else "FFFFFF"),
                  line=LINE, line_w=6350, text=label, size=6, color=INK,
                  z=23)

    # legenda
    ly = Y0 + H + 16
    add_shape(doc, 24, ly, 34, 6, prst="roundRect", fill=GREEN,
              text="PDR ≥ 95% (sangat baik)", size=6.5, z=24)
    add_shape(doc, 61, ly, 40, 6, prst="roundRect", fill=AMBER,
              text="60–94% (terpengaruh void)", size=6.5, z=24)
    add_shape(doc, 104, ly, 28, 6, prst="roundRect", fill=RED,
              text="< 60% / hilang", size=6.5, z=24)
    # tidak ada konten setelah grafik di halaman ini → aman
    add_page_break(doc)


# ==========================================================================
# H7 — GAMBAR 4: DISTRIBUSI VOID & FALLBACK (halaman KHUSUS)
# ==========================================================================
def h_distribusi(doc):
    heading(doc, "Gambar 4.  Distribusi Deteksi Void & Langkah "
                 "Pemulihan yang Berhasil", level=1, before=0, after=6)
    # paragraf penutup DI ATAS (mengalir biasa) — panel shapes diletakkan
    # SETELAHNYA. Tidak ada spacer raksasa → jarak pasti rapat & aman.
    body(doc,
         "Kolom kiri: 108 kejadian void tercatat — mayoritas terdeteksi di "
         "Relay lewat passive cache. Kolom kanan: saat void, pemulihan "
         "paling sering berhasil di langkah L1 (ambang longgar), namun "
         "pada kondisi terhalang sistem naik hingga L4 broadcast "
         "sebagai penyelamat terakhir.", size=9.5, after=4)

    isi_k = ("Level 1 = deteksi di Source (active scan).\n"
             "Level 2 = deteksi di Relay (passive cache).\n"
             "Total 18 + 90 = 108 kejadian void tercatat pada database.")
    isi_r = ("L1 = ambang longgar (41 kejadian).\n"
             "L2 = naik daya pancar (28 kejadian).\n"
             "L3 = jalur alternatif (8 kejadian).\n"
             "L4 = broadcast hop-limit (13 kejadian).")

    # ---- hitung tinggi kedua panel (keterangan termasuk DI DALAM) ----
    h_ket_k = est_tinggi(isi_k, 74, 7, pad=7)
    h_ket_r = est_tinggi(isi_r, 74, 7, pad=7)
    # judul: top 6mm, tinggi 6.5, gap 4 ke baris, gap 3 ke keterangan, bawah 5
    h_k = 6 + 6.5 + 4 + len(VOID_LEVEL) * 11 + 3 + h_ket_k + 5
    h_r = 6 + 6.5 + 4 + len(DISTRIBUSI) * 11 + 3 + h_ket_r + 5
    hP = max(h_k, h_r)            # ukuran kedua panel DISAMAKAN

    y = 62   # di bawah paragraf penutup (mengalir ~46-52mm)

    # ===== panel kiri =====
    add_shape(doc, 16, y, 88, hP, prst="roundRect", fill=PAPER,
              line=LINE, z=20)
    # judul di dalam: margin 6mm atas, lebar 74 (sisi longgar)
    add_shape(doc, 23, y + 6, 74, 6.5, prst="roundRect", fill=NAVY,
              text="VOID TERDETEKSI PER LEVEL", size=8.5, z=21)
    by = y + 17
    maxv = max(v for _n, v, _c in VOID_LEVEL)
    for nama, v, col in VOID_LEVEL:
        add_shape(doc, 22, by, 50, 7.5, prst="roundRect", fill="FFFFFF",
                  line=LINE, line_w=6350, z=21)
        add_shape(doc, 22, by, max(50 * v / maxv, 8), 7.5,
                  prst="roundRect", fill=col, text=f"{v}", size=8, z=22)
        add_shape(doc, 74, by + 1, 30, 5.6, prst="roundRect", fill=None,
                  text=nama, size=7, color=INK, z=22)
        by += 11
    # keterangan MASUK ke dalam panel (kotak warna muda, jarak lega)
    add_shape(doc, 20, by + 3, 80, h_ket_k, prst="roundRect",
              fill=BLUE_L, line=BLUE, line_w=6350,
              text=isi_k, size=7, color=INK, bold=False, align="left",
              z=22)

    # ===== panel kanan =====
    add_shape(doc, 106, y, 88, hP, prst="roundRect", fill=PAPER,
              line=LINE, z=20)
    add_shape(doc, 113, y + 6, 74, 6.5, prst="roundRect", fill=NAVY,
              text="LANGKAH PEMULIHAN (FALLBACK) YANG BERHASIL",
              size=8.5, z=21)
    by = y + 17
    maxf = max(v for _c, v, _k in DISTRIBUSI)
    for kode, v, col in DISTRIBUSI:
        add_shape(doc, 110, by, 14, 7.5, prst="roundRect", fill=col,
                  text=kode, size=7.5, z=21)
        add_shape(doc, 126, by, 44, 7.5, prst="roundRect", fill="FFFFFF",
                  line=LINE, line_w=6350, z=21)
        if v > 0:
            add_shape(doc, 126, by, max(44 * v / maxf, 7), 7.5,
                      prst="roundRect", fill=col, text=f"{v}", size=7.5,
                      z=22)
        else:
            add_shape(doc, 128, by + 0.8, 40, 5.9, prst="roundRect",
                      fill=None, text="0 — tidak terpakai",
                      size=6.5, color=GRAY, bold=False, z=22)
        by += 11
    add_shape(doc, 110, by + 3, 80, h_ket_r, prst="roundRect",
              fill=AMBER_L, line=AMBER, line_w=6350,
              text=isi_r, size=7, color=INK, bold=False, align="left",
              z=22)

    # tidak ada konten setelah panel di halaman ini → aman
    add_page_break(doc)


# ==========================================================================
# H8 — TABEL RINGKASAN HASIL
# ==========================================================================
def h_tabel_hasil(doc):
    heading(doc, "Tabel 1.  Ringkasan Hasil Uji T1–T3", level=1, before=0)
    body(doc,
         "Total 151 paket (setelah dedup broadcast L4) tersimpan pada "
         "uas_wsn.db beserta log event void/fallback — tersedia di Google "
         "Drive (lihat Bagian 4).", after=8)

    rows = []
    for label, kirim, terima, hilang, pdr, hop, rssi, lat, fb, bukti in HASIL:
        rows.append([
            label, kirim, terima, hilang, f"{pdr:g}%",
            ("—" if hop is None else f"{hop:.2f}"),
            f"{rssi:g}",
            ("—" if lat is None else f"{lat:g}"),
            fb, bukti,
        ])
    add_table(doc,
              ["Skenario", "Kirim", "Terima", "Hilang", "PDR", "Hop",
               "RSSI", "Lat(ms)", "Fallback", "Bukti utama"],
              rows,
              widths=[26, 12, 13, 12, 12, 11, 14, 13, 16, 49],
              font_size=8)

    paragraf_warna(doc, "CATATAN:",
                   "T2 & T3 memakai L4 broadcast sehingga satu seq "
                   "bisa diterima 2× (langsung + via relay) — sudah "
                   "dideduplikasi pada hitungan di atas.",
                   BLUE_L, BLUE)

    add_page_break(doc)


# ==========================================================================
# H9 — KESIMPULAN (murni mengalir — mustahil tumpang tindih)
# ==========================================================================
def h_kesimpulan(doc):
    heading(doc, "5.  Kesimpulan", level=1, before=0)
    poin = [
        ("Multi-hop terbukti.",
         "Paket Source → Relay → Sink berjalan pada mode normal dengan "
         "PDR 94,9% dan hop rata-rata 1,0 (T1 normal)."),
        ("Void terdeteksi & dipulihkan tanpa hardware tambahan.",
         "Void level-1 di source dipulihkan L1 (PDR 90,0%); void "
         "level-2 di relay dipulihkan hingga L4 broadcast (PDR 88,9%). Semua langkah "
         "tercatat di database."),
        ("T2 gabungan — bukti utama routing & fallback.",
         "Relay dimatikan + source didekatkan ke sink: mode normal gagal "
         "(normal mewajibkan lewat relay), void level-1 terdeteksi, "
         "fallback L1 aktif, paket sampai lewat jalur langsung. Syarat: "
         "RSSI source→sink ≥ −45 dBm."),
        ("Fokus routing sesuai ketentuan.",
         "Seluruh mekanisme (gradient GBR, 5 syarat kelayakan, 2 level "
         "deteksi, 4 langkah fallback) diterapkan murni di lapisan "
         "aplikasi/firmware di atas ESP-NOW — tanpa internet, tanpa "
         "router, tanpa perangkat tambahan."),
    ]
    for i, (judul, isi) in enumerate(poin, 1):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.line_spacing = 1.15
        r0 = p.add_run(f"{i}.  ")
        r0.bold = True; r0.font.name = "Segoe UI"; r0.font.size = Pt(10.5)
        r0.font.color.rgb = RGBColor.from_string((BLUE, GREEN, AMBER, NAVY)[i-1])
        r1 = p.add_run(judul + "  ")
        r1.bold = True; r1.font.name = "Segoe UI"; r1.font.size = Pt(10)
        r1.font.color.rgb = RGBColor.from_string(NAVY)
        r2 = p.add_run(isi)
        r2.font.name = "Segoe UI"; r2.font.size = Pt(9.5)
        r2.font.color.rgb = RGBColor.from_string(INK)

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.line_spacing = 1.15
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), GREEN_L)
    pPr.append(shd)
    r1 = p.add_run("DATABASE HASIL REKAMAN — GOOGLE DRIVE:  ")
    r1.bold = True; r1.font.name = "Segoe UI"; r1.font.size = Pt(9.5)
    r1.font.color.rgb = RGBColor.from_string(GREEN)
    hyperlink(p,
              "https://drive.google.com/file/d/"
              "1HPgGf_SKT0oob8E0eba9_TDYe5_6NSP_/view",
              "https://drive.google.com/file/d/"
              "1HPgGf_SKT0oob8E0eba9_TDYe5_6NSP_/view",
              warna=BLUE, size=9)

    add_page_break(doc)


# ==========================================================================
# H10 — LAMPIRAN
# ==========================================================================
def h_lampiran(doc):
    heading(doc, "Lampiran — Berkas Project", level=1, before=0)
    add_table(doc, ["Berkas", "Keterangan"],
              [["Node2_Source.ino",
                "Source: active scan (void level-1), 2 mode"],
               ["Node1_Relay.ino",
                "Relay: passive cache (void level-2), forward"],
               ["Sink_Gateway.ino",
                "Sink: CSV + JSON BLE + beacon gradient 0"],
               ["wsn_common.h/.cpp",
                "5 syarat S1–S5, tabel tetangga, fallback L1–L4"],
               ["uas_wsn.db",
                "Database 151 paket + event void (di Google Drive)"],
               ["ringkasan_uji.csv",
                "Rekap PDR/latensi/fallback per skenario"]],
              widths=[48, 130], font_size=9)

    spacer(doc, 6)
    body(doc,
         "Dokumen disusun sebagai bahan pendukung demo Jaringan Sensor "
         "Nirkabel — Penerapan Jaringan Multi-hop pada WSN (fokus: Routing), "
         "Selasa, 29 Desember 2026 pukul 11.00 WIB.",
         size=8.5, color=GRAY, after=0)


if __name__ == "__main__":
    build()
