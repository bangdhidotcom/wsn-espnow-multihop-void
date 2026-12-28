# -*- coding: utf-8 -*-
"""
buat_ppt.py — Slide presentasi demo UAS WSN
- Font Georgia di seluruh slide
- Warna colorfull (palet dokumen: navy/biru/hijau/oranye/merah)
- Transisi MORPH antar slide (PowerPoint 2019+/365)
- Diagram & grafik = shapes native PPT (vektor, bisa diedit)
Ukuran: widescreen 16:9 (33.87 x 19.05 cm)
"""
import os
from pptx import Presentation
from pptx.util import Cm, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.oxml.ns import qn
from lxml import etree

OUT = r"E:\wsn-praktikum\UAS\dokumen\Presentasi_UAS_WSN.pptx"

# ================= PALET (konsisten dokumen) =================
NAVY   = RGBColor(0x12, 0x26, 0x4F)
BLUE   = RGBColor(0x1D, 0x5F, 0xD6)
BLUE_L = RGBColor(0xD6, 0xE2, 0xFF)
GREEN  = RGBColor(0x17, 0x94, 0x5C)
GREEN_L= RGBColor(0xCF, 0xEF, 0xDF)
AMBER  = RGBColor(0xE8, 0x82, 0x0C)
AMBER_L= RGBColor(0xFF, 0xE4, 0xB8)
RED    = RGBColor(0xD9, 0x3A, 0x3A)
RED_L  = RGBColor(0xFA, 0xD4, 0xD8)
INK    = RGBColor(0x22, 0x30, 0x4F)
GRAY   = RGBColor(0x54, 0x64, 0x8A)
PAPER  = RGBColor(0xE4, 0xEA, 0xF6)
WHITE  = RGBColor(0xFF, 0xFF, 0xFF)

FONT = "Georgia"
SW, SH = Cm(33.87), Cm(19.05)   # 16:9

# ================= UTIL =================
def set_font(run, size, color=INK, bold=False, italic=False):
    f = run.font
    f.name = FONT
    f.size = Pt(size)
    f.color.rgb = color
    f.bold = bold
    f.italic = italic
    # pastikan font juga berlaku utk east-asian/complex (Georgia)
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:latin", "a:cs", "a:ea"):
        el = rPr.find(qn(tag))
        if el is None:
            el = rPr.makeelement(qn(tag), {})
            rPr.append(el)
        el.set("typeface", FONT)


def kotak(slide, x, y, w, h, fill, line=None, radius=None,
          shape=MSO_SHAPE.ROUNDED_RECTANGLE):
    s = slide.shapes.add_shape(shape, Cm(x), Cm(y), Cm(w), Cm(h))
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(1.25)
    s.shadow.inherit = False
    if radius is not None and shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        try:
            s.adjustments[0] = radius
        except Exception:
            pass
    return s


def teks(slide, x, y, w, h, isi, size=14, color=INK, bold=False,
         align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, italic=False,
         line_spacing=1.0):
    tb = slide.shapes.add_textbox(Cm(x), Cm(y), Cm(w), Cm(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Cm(0.1)
    tf.margin_top = tf.margin_bottom = Cm(0.05)
    baris = isi.split("\n")
    for i, b in enumerate(baris):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_spacing
        r = p.add_run()
        r.text = b
        set_font(r, size, color, bold, italic)
    return tb


def teks_shape(shape, isi, size=12, color=WHITE, bold=True,
               align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE):
    tf = shape.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Cm(0.12)
    tf.margin_top = tf.margin_bottom = Cm(0.06)
    baris = isi.split("\n")
    for i, b in enumerate(baris):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        r = p.add_run()
        r.text = b
        set_font(r, size, color, bold)
    return shape


def pita_judul(slide, nomor, judul):
    """Pita judul konsisten di tiap slide (objek sama → Morph bekerja)."""
    b = kotak(slide, 0, 0, 33.87, 2.1, NAVY, radius=None,
              shape=MSO_SHAPE.RECTANGLE)
    teks_shape(b, judul, size=20, color=WHITE, bold=True,
               align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.MIDDLE)
    b.text_frame.margin_left = Cm(1.0)
    # aksen oranye di kanan pita
    a = kotak(slide, 31.6, 0, 2.27, 2.1, AMBER, radius=None,
              shape=MSO_SHAPE.RECTANGLE)
    teks_shape(a, f"{nomor}", size=16, color=WHITE, bold=True)
    # garis bawah tipis
    kotak(slide, 0, 2.1, 33.87, 0.12, AMBER, radius=None,
          shape=MSO_SHAPE.RECTANGLE)


def footer(slide, teks_kiri="Demo · Jaringan Sensor Nirkabel · "
                            "Penerapan Routing Multi-hop ESP-NOW"):
    teks(slide, 1.0, 18.35, 24, 0.6, teks_kiri, size=9, color=GRAY,
         italic=True)


def add_morph(slide, durasi=900):
    """Transisi Morph PowerPoint (namespace p159 = office/powerpoint/2015/09)
    + fallback fade utk PowerPoint yang tidak mendukung morph."""
    sld = slide._element
    ns_p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    ns_p14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
    ns_p159 = "http://schemas.microsoft.com/office/powerpoint/2015/09/main"
    ns_mc = "http://schemas.openxmlformats.org/markup-compatibility/2006"
    xml = (
        f'<mc:AlternateContent xmlns:mc="{ns_mc}">'
        f'<mc:Choice xmlns:p159="{ns_p159}" Requires="p159">'
        f'<p:transition xmlns:p="{ns_p}" xmlns:p14="{ns_p14}" '
        f'spd="slow" p14:dur="{durasi}">'
        f'<p159:morph option="byObject"/>'
        f'</p:transition></mc:Choice>'
        f'<mc:Fallback>'
        f'<p:transition xmlns:p="{ns_p}" xmlns:p14="{ns_p14}" '
        f'spd="med" p14:dur="{durasi}"><p:fade/></p:transition>'
        f'</mc:Fallback></mc:AlternateContent>'
    )
    elem = etree.fromstring(xml)
    # urutan wajib di p:sld: cSld → clrMapOvr → transition → timing
    clr = sld.find(qn("p:clrMapOvr"))
    if clr is not None:
        clr.addnext(elem)
    else:
        csld = sld.find(qn("p:cSld"))
        csld.addnext(elem)


def bg(slide, warna=WHITE):
    """Background slide penuh."""
    r = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SW, SH)
    r.fill.solid()
    r.fill.fore_color.rgb = warna
    r.line.fill.background()
    r.shadow.inherit = False
    # paling belakang
    sp = r._element
    sp.getparent().remove(sp)
    slide.shapes._spTree.insert(2, sp)
    return r


# ================= DATA =================
HASIL = [
    ("T1 normal", 94.9), ("T2 void L1", 90.0), ("T3 void L2", 88.9),
]


# ==========================================================================
def slide_sampul(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg(s, WHITE)
    # latar gradasi sederhana: blok navy besar kiri
    kotak(s, 0, 0, 33.87, 19.05, NAVY, radius=None,
          shape=MSO_SHAPE.RECTANGLE)
    # pita oranye aksen
    kotak(s, 0, 13.6, 33.87, 0.18, AMBER, radius=None,
          shape=MSO_SHAPE.RECTANGLE)
    # chip kecil
    c = kotak(s, 2.0, 2.4, 10.6, 1.1, AMBER, radius=0.5)
    teks_shape(c, "DEMO PROYEK · 29 DESEMBER 2026", size=11, color=WHITE)
    # judul
    teks(s, 2.0, 4.2, 30, 3.2, "PENERAPAN ROUTING MULTI-HOP",
         size=40, color=WHITE, bold=True)
    teks(s, 2.0, 7.3, 30, 3.4,
         "pada WSN Berbasis ESP-NOW\n dengan Penanganan Void Dua Mode",
         size=22, color=RGBColor(0x9F, 0xC0, 0xFF), bold=True,
         line_spacing=1.15)
    # identitas
    teks(s, 2.0, 11.2, 19, 2.2,
         "Mata Kuliah : Jaringan Sensor Nirkabel (WSN)\n"
         "Dosen Pengampu : Dr. Diah Risqiwati, S.T., M.T.",
         size=13, color=WHITE, line_spacing=1.3)
    teks(s, 2.0, 14.4, 30, 3.6,
         "Jimmy Candra Prayoga (202310370311146)\n"
         "Hadrian Rakha Khosyi Javier (202310370311483)\n"
         "Bambang Adhi Nurbiyanto (202310370311484)",
         size=13, color=RGBColor(0xCF, 0xEF, 0xDF), line_spacing=1.3)
    add_morph(s)
    return s


def slide_fokus(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg(s, WHITE)
    pita_judul(s, "1", "Mengapa Fokus Penerapan Routing?")
    teks(s, 1.4, 2.7, 31, 1.7,
         "Routing menentukan bagaimana paket berpindah dari sumber ke sink "
         "melalui perantara. Pada multi-hop, salah pilih next-hop = paket "
         "hilang — routing adalah lapisan paling menentukan keberhasilan.",
         size=13.5, color=INK, line_spacing=1.15)
    #3 kartu alasan
    kartu = [
        ("TANTANGAN INTI", BLUE, BLUE_L,
         "Multi-hop = masalah routing.\nDengan 3 node, keputusan next-hop "
         "dapat diobservasi langsung per paket."),
        ("GBR: SEDERHANA & TERUKUR", GREEN, GREEN_L,
         "Gradient-Based Routing transparan: peringkat keterdekat ke "
         "sink — Source 2 → Relay 1 → Sink 0."),
        ("VOID = MASALAH NYATA", AMBER, AMBER_L,
         "Tidak ada next-hop layak = paket mentok. Inilah kelemahan GBR "
         "yang jadi objek penanganan kita."),
    ]
    x = 1.4
    for judul, col, bgc, isi in kartu:
        k = kotak(s, x, 5.2, 10.1, 6.4, bgc, line=col, radius=0.08)
        h = kotak(s, x + 0.35, 5.55, 9.4, 1.35, col, radius=0.4)
        teks_shape(h, judul, size=12)
        teks(s, x + 0.55, 7.2, 9.0, 4.2, isi, size=12, color=INK,
             line_spacing=1.18)
        x += 10.65
    # highlight solusi
    sol = kotak(s, 1.4, 12.4, 31.1, 4.9, GREEN_L, line=GREEN, radius=0.06)
    teks_shape(sol,
               "SOLUSI KAMI — Deteksi Void di Application Layer\n"
               "Void dideteksi lewat beacon + tabel tetangga, lalu "
               "dipulihkan bertingkat L1 → L2 → L3 → L4\n"
               "tanpa hardware tambahan, tanpa internet — ESP-NOW tetap.",
               size=14, color=INK, bold=False, align=PP_ALIGN.LEFT,
               anchor=MSO_ANCHOR.MIDDLE)
    footer(s)
    add_morph(s)
    return s


def slide_topologi(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg(s, WHITE)
    pita_judul(s, "2", "Topologi Jaringan & Gradient (3 Node)")

    # gradient bar
    gb = kotak(s, 1.4, 2.7, 31.1, 1.5, PAPER, line=RGBColor(0xC9, 0xD4, 0xE8),
               radius=0.3)
    teks(s, 2.0, 2.95, 7.5, 1.0, "GRADIENT → SINK:", size=12, color=NAVY,
         bold=True, anchor=MSO_ANCHOR.MIDDLE)
    for i, (t, col) in enumerate([("Source = 2", RED), ("Relay = 1", AMBER),
                                  ("Sink = 0", GREEN)]):
        b = kotak(s, 10.2 + i * 5.4, 2.95, 4.6, 1.0, col, radius=0.4)
        teks_shape(b, t, size=11)
    b = kotak(s, 27.0, 2.95, 5.0, 1.0, None, line=NAVY, radius=0.4)
    teks_shape(b, "ESP-NOW kanal 1", size=10, color=NAVY)

    # tiga node
    node = [
        (1.4, "NODE 2 · SOURCE", BLUE, BLUE_L,
         "Penghasil data LDR (10 dtk)\nMAC 6C:C8:40:93:EB:40",
         "Deteksi VOID level-1 — active scan"),
        (12.4, "NODE 1 · RELAY", AMBER, AMBER_L,
         "Node perantara (2 hop)\nMAC 6C:C8:40:93:66:A0",
         "Deteksi VOID level-2 — passive cache"),
        (23.4, "SINK · GATEWAY", GREEN, GREEN_L,
         "Terima, hitung PDR, log\nMAC EC:E3:34:BF:77:D8",
         "CSV serial + JSON BLE → database"),
    ]
    for x, judul, col, bgc, isi, badge in node:
        kotak(s, x, 5.0, 9.1, 7.6, bgc, line=col, radius=0.06)
        h = kotak(s, x + 0.3, 5.3, 8.5, 1.3, col, radius=0.35)
        teks_shape(h, judul, size=13)
        teks(s, x + 0.5, 6.9, 8.1, 2.6, isi, size=12, color=INK,
             align=PP_ALIGN.CENTER, line_spacing=1.2)
        bd = kotak(s, x + 0.5, 10.6, 8.1, 1.6, col, radius=0.4)
        teks_shape(bd, badge, size=10.5)

    # panah hop
    for x, t, col in [(10.5, "HOP 1", BLUE), (21.5, "HOP 2", GREEN)]:
        a = kotak(s, x, 8.0, 1.9, 1.4, col,
                  shape=MSO_SHAPE.RIGHT_ARROW)
        lab = kotak(s, x - 0.2, 6.2, 2.3, 1.2, col, radius=0.4)
        teks_shape(lab, t, size=10.5)
    # RSSI di bawah panah
    teks(s, 9.6, 9.7, 3.8, 0.9, "RSSI −40,4 dBm", size=9.5, color=BLUE,
         bold=True, align=PP_ALIGN.CENTER)
    teks(s, 20.6, 9.7, 3.8, 0.9, "RSSI −55,6 dBm*", size=9.5, color=GREEN,
         bold=True, align=PP_ALIGN.CENTER)

    # panel mode (2 kotak sama)
    for x, judul, col, bgc, isi in [
        (1.4, "MODE NORMAL (GBR GREEDY)", BLUE, BLUE_L,
         "Kirim hanya ke next-hop LAYAK penuh (S1–S5) & lebih dekat ke "
         "sink. Source wajib lewat Relay."),
        (17.3, "MODE FALLBACK (PEMULIHAN VOID)", AMBER, AMBER_L,
         "Saat void: L1 longgarkan ambang → L2 naik daya → L3 jalur "
         "alternatif → L4 broadcast — semua tercatat."),
    ]:
        kotak(s, x, 13.4, 15.2, 3.6, bgc, line=col, radius=0.07)
        h = kotak(s, x + 0.3, 13.7, 14.6, 1.2, col, radius=0.4)
        teks_shape(h, judul, size=11.5)
        teks(s, x + 0.5, 15.1, 14.2, 1.8, isi, size=11, color=INK,
             line_spacing=1.15)

    teks(s, 1.4, 17.4, 31, 0.9,
         "*RSSI relay–sink saat skenario T3 (terhalang).  "
         "Alur data: Source → Relay → Sink — tanpa router/Wi-Fi/internet.",
         size=9.5, color=GRAY, italic=True)
    footer(s)
    add_morph(s)
    return s


def slide_alur(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg(s, WHITE)
    pita_judul(s, "4", "Alur Keputusan Routing & Pemulihan Void")

    # kolom kiri: alur
    langkah = [
        ("PAKET DATA MASUK", NAVY, WHITE, 0),
        ("S4 duplikat? (cache origin,seq) → buang", AMBER_L, INK, 0),
        ("S5 hop ≥ 3? (anti-loop) → buang", PAPER, NAVY, 0),
        ("Evaluasi S1–S5 tiap tetangga", BLUE_L, INK, 0),
        ("ADA next-hop LAYAK?", WHITE, NAVY, 0),
    ]
    y = 2.7
    for t, fillc, txt, _ in langkah:
        w = 14.6
        if t == "ADA next-hop LAYAK?":
            sh = kotak(s, 1.4, y, w, 1.4, WHITE, line=NAVY, radius=0.3)
            teks_shape(sh, t, size=12, color=NAVY, bold=True)
        else:
            sh = kotak(s, 1.4, y, w, 1.4, fillc, radius=0.3)
            teks_shape(sh, t, size=12, color=txt, bold=True)
        if t != "ADA next-hop LAYAK?":
            kotak(s, 8.2, y + 1.4, 1.0, 0.5, GRAY,
                  shape=MSO_SHAPE.DOWN_ARROW)
        y += 2.05
    # cabang normal
    n = kotak(s, 1.4, y + 0.2, 14.6, 1.4, BLUE, radius=0.3)
    teks_shape(n, "YA → MODE NORMAL — kirim via Relay", size=12)
    # cabang void
    v = kotak(s, 1.4, y + 1.7, 14.6, 1.4, RED, radius=0.3)
    teks_shape(v, "TIDAK → VOID TERDETEKSI", size=12)

    # kolom kanan: fallback L1..L4
    teks(s, 17.3, 2.7, 15.5, 0.9, "PEMULIHAN BERTINGKAT (dipilih otomatis)",
         size=13, color=NAVY, bold=True)
    fb = [
        ("L1", "Longgarkan ambang RSSI", "−45 → −49 dBm", GREEN, GREEN_L),
        ("L2", "Naikkan daya pancar TX", "19,5 dBm · ambang −53 dBm", BLUE, BLUE_L),
        ("L3", "Jalur alternatif", "gradient longgar · ambang −56 dBm", AMBER, AMBER_L),
        ("L4", "Broadcast hop-limit", "≤ −57 dBm · dibatasi HOP_MAX", RED, RED_L),
    ]
    y = 3.9
    for kode, judul, ket, col, bgc in fb:
        k = kotak(s, 17.3, y, 1.7, 1.7, col, radius=0.25)
        teks_shape(k, kode, size=15)
        box = kotak(s, 19.3, y, 13.7, 1.7, bgc, line=col, radius=0.3)
        tf = box.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        r = p.add_run(); r.text = judul + "  —  "
        set_font(r, 12, col, True)
        r2 = p.add_run(); r2.text = ket
        set_font(r2, 11.5, INK, False)
        if kode != "L4":
            kotak(s, 17.9, y + 1.7, 0.6, 0.5, GRAY,
                  shape=MSO_SHAPE.DOWN_ARROW)
        y += 2.45
    nb = kotak(s, 17.3, y + 0.1, 15.7, 1.5, NAVY, radius=0.3)
    teks_shape(nb, "Setiap percobaan & hasilnya DICATAT (bukti)",
               size=11.5)

    # 2 level deteksi
    for x, judul, col, bgc, isi in [
        (1.4, "LEVEL 1 — DI SOURCE (active scan)", BLUE, BLUE_L,
         "SCAN_REQ → balasan beacon 150 ms → evaluasi S1–S5"),
        (17.3, "LEVEL 2 — DI RELAY (passive)", AMBER, AMBER_L,
         "Tabel tetangga dari beacon + paket (aging 30 dtk) → evaluasi"),
    ]:
        kotak(s, x, y + 3.3, 15.2, 1.8, bgc, line=col, radius=0.1)
        teks(s, x + 0.4, y + 3.5, 14.4, 0.7, judul, size=11, color=col,
             bold=True)
        teks(s, x + 0.4, y + 4.25, 14.4, 0.75, isi, size=10, color=INK)
    footer(s)
    add_morph(s)
    return s


def slide_syarat(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg(s, WHITE)
    pita_judul(s, "5", "Lima Syarat Kelayakan Next-Hop (S1–S5)")
    teks(s, 1.4, 2.6, 31, 1.1,
         "Sebuah node LAYAK menjadi next-hop hanya jika memenuhi SEMUA "
         "syarat. Void = seluruh tetangga gagal salah satu syarat.",
         size=13, color=INK)
    #5 chip kartu
    syarat = [
        ("S1", "Kualitas link", "RSSI ≥ −45 dBm", BLUE, BLUE_L),
        ("S2", "Gradient lebih baik", "relay 1 < source 2", GREEN, GREEN_L),
        ("S3", "Energi cukup", "≥ 3300 mV", AMBER, AMBER_L),
        ("S4", "Bukan duplikat", "cache (origin,seq) 32", RED, RED_L),
        ("S5", "Anti-loop", "hop < 3", NAVY, PAPER),
    ]
    x = 1.4
    for kode, judul, ket, col, bgc in syarat:
        kotak(s, x, 4.6, 5.9, 5.4, bgc, line=col, radius=0.08)
        k = kotak(s, x + 0.35, 4.95, 5.2, 1.5, col, radius=0.35)
        teks_shape(k, kode, size=17)
        teks(s, x + 0.45, 6.7, 5.0, 1.4, judul, size=12.5, color=col,
             bold=True, align=PP_ALIGN.CENTER, line_spacing=1.1)
        teks(s, x + 0.45, 8.3, 5.0, 1.4, ket, size=11.5, color=INK,
             align=PP_ALIGN.CENTER)
        x += 6.3
    # bukti nyata
    teks(s, 1.4, 11.0, 31, 0.9, "Bukti nyata pada skenario uji:",
         size=14, color=NAVY, bold=True)
    bukti = [
        ("VOID level-1 (Source)", "deteksi via active scan",
         "PDR tetap 100% — pulih di L1", BLUE, BLUE_L),
        ("VOID level-2 (Relay)", "RSSI −55,6 dBm (terhalang)",
         "pulih hingga L4 broadcast", AMBER, AMBER_L),
        ("Kontrol: relay mati", "source lt4 ↔ sink lt1",
         "PDR 0% — bukti data lewat relay", RED, RED_L),
    ]
    x = 1.4
    for judul, sub, hasil, col, bgc in bukti:
        kotak(s, x, 12.2, 10.1, 4.6, bgc, line=col, radius=0.07)
        teks(s, x + 0.5, 12.6, 9.1, 1.0, judul, size=13, color=col,
             bold=True, align=PP_ALIGN.CENTER)
        teks(s, x + 0.5, 13.7, 9.1, 0.9, sub, size=11, color=GRAY,
             align=PP_ALIGN.CENTER, italic=True)
        teks(s, x + 0.5, 14.8, 9.1, 1.7, hasil, size=12, color=INK,
             bold=True, align=PP_ALIGN.CENTER, line_spacing=1.1)
        x += 10.65
    footer(s)
    add_morph(s)
    return s


def slide_hasil(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg(s, WHITE)
    pita_judul(s, "6", "Hasil Pengujian — PDR per Skenario (%)")
    teks(s, 1.4, 2.6, 31, 1.0,
         "Total 151 paket (T1–T3) · database uas_wsn.db · "
         "PDR = paket sampai ke sink / paket terkirim.",
         size=12.5, color=INK)

    # area grafik
    kotak(s, 1.4, 3.9, 31.1, 10.6, PAPER, line=RGBColor(0xC9, 0xD4, 0xE8),
          radius=0.04)
    # sumbu & gridline
    X0, Y0, W, H = 4.2, 4.7, 27.0, 8.4
    for pct in (0, 25, 50, 75, 100):
        yy = Y0 + H - pct / 100 * H
        kotak(s, X0, yy, W, 0.04, GRAY if pct == 0 else
              RGBColor(0xC9, 0xD4, 0xE8), radius=None,
              shape=MSO_SHAPE.RECTANGLE)
        teks(s, X0 - 1.6, yy - 0.35, 1.3, 0.7, str(pct), size=9.5,
             color=GRAY, align=PP_ALIGN.RIGHT)
    slot = W / len(HASIL)
    bw = slot * 0.5
    for i, (label, pdr) in enumerate(HASIL):
        cx = X0 + slot * i + (slot - bw) / 2
        bh = max(pdr / 100 * H, 0.12)
        col = GREEN if pdr >= 95 else (AMBER if pdr >= 60 else RED)
        kotak(s, cx, Y0 + H - bh, bw, bh, col, radius=0.12)
        teks(s, cx - 0.8, Y0 + H - bh - 0.85, bw + 1.6, 0.75,
             f"{pdr:g}%", size=11.5, color=col, bold=True,
             align=PP_ALIGN.CENTER)
        teks(s, cx - 1.0, Y0 + H + 0.15, bw + 2.0, 1.3, label, size=9.5,
             color=INK, align=PP_ALIGN.CENTER, line_spacing=1.0)

    # legenda
    leg = [(GREEN, "PDR ≥ 95%"), (AMBER, "60–94%"), (RED, "< 60% / 0%")]
    x = 2.0
    for col, t in leg:
        b = kotak(s, x, 15.1, 5.4, 1.1, col, radius=0.4)
        teks_shape(b, t, size=10.5)
        x += 5.9
    b = kotak(s, 20.0, 15.1, 12.4, 1.1, BLUE_L, line=BLUE, radius=0.4)
    teks_shape(b, "T2 gabungan: relay OFF → fallback L1 → paket langsung",
               size=9, color=BLUE)

    teks(s, 1.4, 16.6, 31, 1.6,
         "T1 (normal): 94,9% lewat Relay, hop 1 · T2 (void L1): pulih di L1, "
         "90,0% · T3 (void L2, −55,6 dBm): 88,9%, 90 void dipulihkan L1=41, "
         "L2=28, L3=8, L4=13 · T2 gabungan (relay OFF + src dekat sink): "
         "normal gagal → void L1 terdeteksi → fallback L1 aktif → paket "
         "langsung ke sink. Syarat: RSSI source→sink ≥ −45 dBm.",
         size=11, color=INK, line_spacing=1.15)
    footer(s)
    add_morph(s)
    return s


def slide_kesimpulan(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg(s, WHITE)
    pita_judul(s, "7", "Kesimpulan & Database Hasil Rekaman")
    poin = [
        ("Multi-hop terbukti.",
         "PDR 94,9% dengan hop rata-rata 1,0 pada mode normal.", BLUE),
        ("Void terdeteksi & dipulihkan.",
         "L1 menyelamatkan void level-1 (PDR tetap 100%); void level-2 "
         "berat naik hingga L4 broadcast — tanpa hardware tambahan.",
         GREEN),
        ("T2 gabungan — bukti utama routing & fallback.",
         "Relay OFF + source dekat sink: normal gagal → void L1 terdeteksi "
         "→ fallback L1 aktif → paket langsung ke sink. Syarat: RSSI "
         "source→sink ≥ −45 dBm.", AMBER),
        ("Sesuai ketentuan demo.",
         "Fokus routing diterapkan murni di firmware di atas ESP-NOW — "
         "tanpa internet, tanpa router.", NAVY),
    ]
    y = 2.8
    for i, (judul, isi, col) in enumerate(poin, 1):
        o = kotak(s, 1.4, y, 1.3, 1.3, col, shape=MSO_SHAPE.OVAL)
        teks_shape(o, str(i), size=15)
        teks(s, 3.1, y - 0.05, 13.0, 1.4, judul, size=14.5, color=NAVY,
             bold=True)
        teks(s, 3.1, y + 1.15, 14.6, 2.4, isi, size=12, color=INK,
             line_spacing=1.15)
        y += 3.7
    # panel Drive
    kotak(s, 17.6, 2.8, 14.9, 8.6, GREEN_L, line=GREEN, radius=0.06)
    h = kotak(s, 18.0, 3.2, 14.1, 1.4, GREEN, radius=0.4)
    teks_shape(h, "DATABASE HASIL REKAMAN — GOOGLE DRIVE", size=12)
    teks(s, 18.3, 5.0, 13.5, 3.4,
         "• uas_wsn.db —151 paket + event void/fallback\n"
         "• ringkasan_uji.csv — PDR, latensi, distribusi L1–L4\n"
         "• CSV log lengkap tiap skenario (T1–T3)",
         size=12, color=INK, line_spacing=1.35)
    lk = kotak(s, 18.3, 9.0, 13.5, 1.9, WHITE, line=GREEN, radius=0.3)
    teks_shape(lk, "Klik untuk membuka Drive →", size=12.5, color=BLUE)
    # hyperlink di textbox terpisah (bisa diklik)
    tb = teks(s, 18.3, 11.6, 13.5, 2.6,
              "https://drive.google.com/file/d/\n"
              "1HPgGf_SKT0oob8E0eba9_TDYe5_6NSP_/view",
              size=11, color=BLUE, bold=True, line_spacing=1.2)

    # kalibrasi RSSI → jarak (panel kanan bawah)
    kotak(s, 17.6, 14.6, 14.9, 3.4, BLUE_L, line=BLUE, radius=0.06)
    hc = kotak(s, 18.0, 15.0, 14.1, 1.0, BLUE, radius=0.4)
    teks_shape(hc, "KALIBRASI RSSI → JARAK", size=10.5)
    teks(s, 18.3, 16.1, 14.3, 1.7,
         "Model log-distance: RSSI = A − 10·n·log10(d) (A = RSSI @1 m, "
         "n = exponent lingkungan). Ukur 3 ronde di kamar 3×3 m: "
         "1 m = −53,8 · 2 m = −55,5 · 3 m = −57,5 dBm → A = −53,6 dBm, "
         "n = 0,75 (R² = 0,96). Konversi ambang: −45 dBm ≈ 0,07 m · "
         "−53 ≈ 0,83 m · −56 ≈ 2,09 m · −57 ≈ 2,84 m.",
         size=9, color=INK, line_spacing=1.15)

    # jadwal demo di baris bawah (tanpa kartu — diminta dihapus)
    footer(s, "DEMO : Selasa, 29 Desember 2026 · 11.00 WIB ·  "
              "Fokus: Routing (GBR + penanganan void dua mode)")
    add_morph(s)
    return s


def slide_tabel_tetangga(prs):
    """Slide TABEL TETANGGA REALTIME: 3 baris data (Source/Relay/Sink),
    kolom Node|RSSI|Grd|Umur|Mode|Void, semua bentuk vektor (kotak), +
    keterangan realtime. Tidak ada raster."""
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg(s, WHITE)
    pita_judul(s, "3", "Tabel Tetangga Realtime — 3 Node")
    teks(s, 1.4, 2.5, 31, 0.9,
         "Setiap node memelihara tabel tetangga terupdate dari beacon "
         "periodik dan paket yang lewat (RSSI, gradient ke sink, umur entri, "
         "mode, status void). Landasan deteksi void L1 (source) & L2 (relay).",
         size=12, color=INK, line_spacing=1.15)

    cols = [("Node", 4.0), ("RSSI", 4.0), ("Grd", 3.6), ("Umur", 4.2),
            ("Mode", 6.6), ("Void", 7.0)]
    x0, y0 = 2.2, 3.9
    hh = 1.0
    rh = 1.15
    cx = x0
    for nama, cw in cols:
        b = kotak(s, cx, y0, cw, hh, NAVY, radius=0.12)
        teks_shape(b, nama, size=11, color=WHITE, bold=True)
        cx += cw
    data = [
        ("Source", "−55", "2", "12 dtk", "normal", "—"),
        ("Relay",  "−91", "1", "8 dtk",  "normal", "—"),
        ("Sink",   "0",   "0", "—",     "gateway","—"),
    ]
    for r, baris in enumerate(data):
        ry = y0 + hh + r * rh
        fillc = WHITE if r % 2 == 0 else PAPER
        cx = x0
        for c, (nama, cw) in enumerate(cols):
            bold = (c == 0)
            colr = NAVY if c == 0 else INK
            b = kotak(s, cx, ry, cw, rh, fillc, line=RGBColor(0xC9, 0xD4, 0xE8),
                      radius=0.10)
            teks_shape(b, baris[c], size=10.5, color=colr, bold=bold)
            cx += cw
    # keterangan realtime
    ket = ("Keterangan realtime: RSSI & gradient dari beacon tiap detik; umur "
           "dari last-seen beacon; mode = normal/fallback; void = fail_code "
           "per paket (0=LOLOS, 1..5=syarat gagal, 254=void). Counter S4 "
           "duplikat & S5 hop-habis dipantau per node.")
    teks(s, 1.4, y0 + hh + len(data) * rh + 0.5, 31, 1.6, ket, size=10.5,
         color=GRAY, italic=True, line_spacing=1.2)
    footer(s)
    add_morph(s)
    return s


# ==========================================================================
def build():
    prs = Presentation()
    prs.slide_width = SW
    prs.slide_height = SH

    slide_sampul(prs)
    slide_fokus(prs)
    slide_topologi(prs)
    slide_tabel_tetangga(prs)
    slide_alur(prs)
    slide_syarat(prs)
    slide_hasil(prs)
    slide_kesimpulan(prs)

    prs.save(OUT)
    print("PPTX dibuat:", OUT)


if __name__ == "__main__":
    build()
