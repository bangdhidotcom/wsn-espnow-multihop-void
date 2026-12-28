# -*- coding: utf-8 -*-
"""
Generator DOCX — Dokumen Pendukung Demo UAS WSN
=================================================
Membuat dokumen dengan DIAGRAM & GRAFIK berbentuk SHAPES vektor asli
Word (DrawingML prstGeom) — tidak pecah saat dicetak/di-zoom, bisa
diedit di Word. Lalu dikonversi ke PDF via Word COM.

Pakai:  python buat_dokumen_uas.py   ->  Dokumen_Pendukung_Demo_UAS.docx
"""
import os
from docx import Document
from docx.shared import Pt, Mm, RGBColor, Emu
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn, nsmap
from docx.oxml import OxmlElement
from docx.enum.table import WD_TABLE_ALIGNMENT

# Namespace shape Word (wps) belum ada di nsmap python-docx -> daftarkan
nsmap.setdefault(
    "wps", "http://schemas.microsoft.com/office/word/2010/wordprocessingShape")

OUT_DIR = r"E:\wsn-praktikum\UAS\dokumen"
OUT_DOCX = os.path.join(OUT_DIR, "Dokumen_Pendukung_Demo_UAS.docx")

# ================= PALET WARNA (konsisten lembar judul) =================
NAVY   = "12264F"
BLUE   = "1D5FD6"
BLUE_L = "D6E2FF"      # lebih pekat agar kontras dgn kertas putih
GREEN  = "17945C"
GREEN_L= "CFEFDF"
AMBER  = "E8820C"
AMBER_L= "FFE4B8"
RED    = "D93A3A"
RED_L  = "FAD4D8"
INK    = "22304F"
GRAY   = "54648A"
LINE   = "C9D4E8"
PAPER  = "E4EAF6"      # isi tabel: abu-biru jelas (bukan nyaris putih)

MM = 36000  # EMU per mm

# ==========================================================================
#  HELPER SHAPES (DrawingML anchor absolute relativeFrom=page)
# ==========================================================================
_SHAPE_ID = [1000]


def _next_id():
    _SHAPE_ID[0] += 1
    return _SHAPE_ID[0]


def add_shape(doc, x_mm, y_mm, w_mm, h_mm, *, prst="roundRect",
              fill=BLUE, line=None, line_w=12700, dash=None,
              text=None, size=9, color="FFFFFF", bold=True,
              align="center", font="Segoe UI", valign_mid=True,
              z=1000, adj=None, para_space=0):
    """Tambah satu shape vektor (autoshape + teks) pada posisi absolut
    halaman (mm dari kiri-atas kertas A4)."""
    x, y = int(x_mm * MM), int(y_mm * MM)
    cx, cy = int(w_mm * MM), int(h_mm * MM)
    sid = _next_id()

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(para_space)
    p.paragraph_format.line_spacing = Pt(1)
    run = p.add_run()
    r = run._r

    drawing = OxmlElement("w:drawing")
    anchor = OxmlElement("wp:anchor")
    anchor.set("distT", "0"); anchor.set("distB", "0")
    anchor.set("distL", "0"); anchor.set("distR", "0")
    anchor.set("simplePos", "0")
    anchor.set("relativeHeight", str(z))
    anchor.set("behindDoc", "0")
    anchor.set("locked", "0")
    anchor.set("layoutInCell", "1")
    anchor.set("allowOverlap", "1")

    simplePos = OxmlElement("wp:simplePos")
    simplePos.set("x", "0"); simplePos.set("y", "0")
    anchor.append(simplePos)

    posH = OxmlElement("wp:positionH")
    posH.set("relativeFrom", "page")
    ph = OxmlElement("wp:posOffset"); ph.text = str(x)
    posH.append(ph); anchor.append(posH)

    posV = OxmlElement("wp:positionV")
    posV.set("relativeFrom", "page")
    pv = OxmlElement("wp:posOffset"); pv.text = str(y)
    posV.append(pv); anchor.append(posV)

    extent = OxmlElement("wp:extent")
    extent.set("cx", str(cx)); extent.set("cy", str(cy))
    anchor.append(extent)

    effect = OxmlElement("wp:effectExtent")
    effect.set("l", "0"); effect.set("t", "0")
    effect.set("r", "0"); effect.set("b", "0")
    anchor.append(effect)

    wrap_none = OxmlElement("wp:wrapNone")
    anchor.append(wrap_none)

    docPr = OxmlElement("wp:docPr")
    docPr.set("id", str(sid)); docPr.set("name", f"Shape {sid}")
    anchor.append(docPr)

    cNvGraphicFramePr = OxmlElement("wp:cNvGraphicFramePr")
    anchor.append(cNvGraphicFramePr)

    graphic = OxmlElement("a:graphic")
    gdata = OxmlElement("a:graphicData")
    gdata.set("uri", "http://schemas.microsoft.com/office/word/2010/"
                     "wordprocessingShape")
    wsp = OxmlElement("wps:wsp")

    # nvSpPr — persis pola Word (tanpa cNvPr)
    cnvsp = OxmlElement("wps:cNvSpPr")
    wsp.append(cnvsp)

    # spPr: posisi + geometri + fill + line + effect (urut persis Word)
    spPr = OxmlElement("wps:spPr")
    xfrm = OxmlElement("a:xfrm")
    off = OxmlElement("a:off"); off.set("x", "0"); off.set("y", "0")
    ext = OxmlElement("a:ext"); ext.set("cx", str(cx)); ext.set("cy", str(cy))
    xfrm.append(off); xfrm.append(ext)
    spPr.append(xfrm)

    prstgeom = OxmlElement("a:prstGeom")
    prstgeom.set("prst", prst)
    av = OxmlElement("a:avLst")
    if adj is not None:
        g = OxmlElement("a:gd")
        g.set("name", "adj"); g.set("fmla", f"val {int(adj)}")
        av.append(g)
    prstgeom.append(av)
    spPr.append(prstgeom)

    if fill is None:
        nf = OxmlElement("a:noFill")
        spPr.append(nf)
    else:
        sf = OxmlElement("a:solidFill")
        clr = OxmlElement("a:srgbClr"); clr.set("val", fill)
        sf.append(clr); spPr.append(sf)

    ln = OxmlElement("a:ln")
    ln.set("w", str(line_w)); ln.set("cap", "flat")
    ln.set("cmpd", "sng"); ln.set("algn", "ctr")
    if line is None:
        ln.append(OxmlElement("a:noFill"))
    else:
        sf2 = OxmlElement("a:solidFill")
        c2 = OxmlElement("a:srgbClr"); c2.set("val", line)
        sf2.append(c2); ln.append(sf2)
    d = OxmlElement("a:prstDash")
    d.set("val", dash if dash else "solid")
    ln.append(d)
    miter = OxmlElement("a:miter"); miter.set("lim", "800000")
    ln.append(miter)
    spPr.append(ln)
    spPr.append(OxmlElement("a:effectLst"))     # wajib ada (kosong)
    wsp.append(spPr)

    # wps:style — pola Word (referensi warna/font default)
    style = OxmlElement("wps:style")
    lnRef = OxmlElement("a:lnRef"); lnRef.set("idx", "2")
    c = OxmlElement("a:schemeClr"); c.set("val", "accent1")
    sh = OxmlElement("a:shade"); sh.set("val", "50000")
    c.append(sh); lnRef.append(c); style.append(lnRef)
    fillRef = OxmlElement("a:fillRef"); fillRef.set("idx", "1")
    c2f = OxmlElement("a:schemeClr"); c2f.set("val", "accent1")
    fillRef.append(c2f); style.append(fillRef)
    effRef = OxmlElement("a:effectRef"); effRef.set("idx", "0")
    c2e = OxmlElement("a:schemeClr"); c2e.set("val", "accent1")
    effRef.append(c2e); style.append(effRef)
    fontRef = OxmlElement("a:fontRef"); fontRef.set("idx", "minor")
    c2ft = OxmlElement("a:schemeClr"); c2ft.set("val", "lt1")
    fontRef.append(c2ft); style.append(fontRef)
    wsp.append(style)

    # teks di dalam shape (urut persis pola Word)
    if text is not None:
        txbx = OxmlElement("wps:txbx")
        txbxC = OxmlElement("w:txbxContent")
        for line_txt in text.split("\n"):
            wp = OxmlElement("w:p")
            wpPr = OxmlElement("w:pPr")
            # JANGAN pakai line spacing exact (memotong teks vertikal) —
            # biarkan auto agar font besar aman tampil penuh.
            jc = OxmlElement("w:jc")
            jc.set(qn("w:val"), {"left": "left", "center": "center",
                                 "right": "right"}[align])
            wpPr.append(jc)
            # rPr paragraf (default run) — selalu di akhir pPr
            # CATATAN: atribut ber-namespace w: wajib qn("w:val") — tanpa
            # ini XML invalid & Word mengabaikan (teks jadi putih).
            pRPr = OxmlElement("w:rPr")
            rf0 = OxmlElement("w:rFonts")
            rf0.set("ascii", font); rf0.set("hAnsi", font)
            pRPr.append(rf0)
            if bold:
                pRPr.append(OxmlElement("w:b"))
            col0 = OxmlElement("w:color"); col0.set(qn("w:val"), color)
            pRPr.append(col0)
            sz0 = OxmlElement("w:sz"); sz0.set(qn("w:val"), str(int(size * 2)))
            pRPr.append(sz0)
            sz0c = OxmlElement("w:szCs")
            sz0c.set(qn("w:val"), str(int(size * 2)))
            pRPr.append(sz0c)
            wpPr.append(pRPr)
            wp.append(wpPr)

            wr = OxmlElement("w:r")
            wrPr = OxmlElement("w:rPr")
            rf = OxmlElement("w:rFonts")
            rf.set("ascii", font); rf.set("hAnsi", font)
            wrPr.append(rf)
            if bold:
                wrPr.append(OxmlElement("w:b"))
            col = OxmlElement("w:color"); col.set(qn("w:val"), color)
            wrPr.append(col)
            sz = OxmlElement("w:sz"); sz.set(qn("w:val"), str(int(size * 2)))
            wrPr.append(sz)
            szcs = OxmlElement("w:szCs")
            szcs.set(qn("w:val"), str(int(size * 2)))
            wrPr.append(szcs)
            wr.append(wrPr)
            wt = OxmlElement("w:t")
            wt.set(qn("xml:space"), "preserve")
            wt.text = line_txt
            wr.append(wt)
            wp.append(wr)
            txbxC.append(wp)
        txbx.append(txbxC)
        wsp.append(txbx)
        # bodyPr dibuat SETELAH blok ini (lihat bawah — selalu ada)

    gdata.append(wsp)

    # bodyPr SELALU dibuat (wajib schema wps — penyebab Word menolak
    # shape tanpa teks bila elemen ini absen)
    bodyPr = OxmlElement("wps:bodyPr")
    for k, v in (("rot", "0"), ("spcFirstLastPara", "0"),
                 ("vertOverflow", "overflow"), ("horzOverflow", "overflow"),
                 ("vert", "horz"), ("wrap", "square"),
                 ("lIns", str(int(1.5 * MM))), ("tIns", "0"),
                 ("rIns", str(int(1.5 * MM))), ("bIns", "0"),
                 ("numCol", "1"), ("spcCol", "0"), ("rtlCol", "0"),
                 ("fromWordArt", "0"), ("anchor", "ctr"),
                 ("anchorCtr", "0"), ("forceAA", "0"),
                 ("compatLnSpc", "1")):
        bodyPr.set(k, v)
    warp = OxmlElement("a:prstTxWarp")
    warp.set("prst", "textNoShape")
    warp.append(OxmlElement("a:avLst"))
    bodyPr.append(warp)
    bodyPr.append(OxmlElement("a:noAutofit"))
    wsp.append(bodyPr)
    graphic.append(gdata)
    anchor.append(graphic)
    drawing.append(anchor)
    r.append(drawing)
    return p


def add_page_break(doc):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.add_run().add_break(WD_BREAK.PAGE)


def set_page(doc):
    s = doc.sections[0]
    s.page_width = Mm(210)
    s.page_height = Mm(297)
    s.top_margin = Mm(15)
    s.bottom_margin = Mm(14)
    s.left_margin = Mm(18)
    s.right_margin = Mm(18)


def heading(doc, text, level=1, color=NAVY, size=None, after=6, before=10):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(before)
    p.paragraph_format.space_after = Pt(after)
    r = p.add_run(text)
    r.bold = True
    r.font.name = "Segoe UI"
    r.font.color.rgb = RGBColor.from_string(color)
    r.font.size = Pt(size or (15 if level == 1 else 12))
    return p


def body(doc, text, size=10, after=6, justify=True, bold=False,
         color=INK):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.line_spacing = 1.18
    if justify:
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    r = p.add_run(text)
    r.font.name = "Segoe UI"
    r.font.size = Pt(size)
    r.bold = bold
    r.font.color.rgb = RGBColor.from_string(color)
    return p


def rich(doc, parts, size=10, after=6, justify=True):
    """parts = [(teks, bold, color), ...]"""
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.line_spacing = 1.18
    if justify:
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    for txt, b, c in parts:
        r = p.add_run(txt)
        r.font.name = "Segoe UI"
        r.font.size = Pt(size)
        r.bold = b
        r.font.color.rgb = RGBColor.from_string(c or INK)
    return p


def spacer(doc, mm):
    """Ruang vertikal kosong (untuk memberi tempat kanvas shapes)."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(int(mm * 2.8346))
    r = p.add_run("")
    r.font.size = Pt(1)
    return p


def add_table(doc, headers, rows, widths=None, header_fill=NAVY,
              font_size=8.5, zebra=True):
    t = doc.add_table(rows=1 + len(rows), cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    # header
    for j, h in enumerate(headers):
        cell = t.rows[0].cells[j]
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(h)
        r.bold = True
        r.font.name = "Segoe UI"
        r.font.size = Pt(font_size)
        r.font.color.rgb = RGBColor.from_string("FFFFFF")
        _cell_fill(cell, header_fill)
        # pemisah bawah header tegas (garis putih tebal)
        tcPr = cell._tc.get_or_add_tcPr()
        borders = OxmlElement("w:tcBorders")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "18")
        bottom.set(qn("w:color"), "FFFFFF")
        borders.append(bottom)
        tcPr.append(borders)
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            cell = t.rows[i + 1].cells[j]
            cell.text = ""
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if j else \
                WD_ALIGN_PARAGRAPH.LEFT
            r = p.add_run(str(v))
            r.font.name = "Segoe UI"
            r.font.size = Pt(font_size)
            r.font.color.rgb = RGBColor.from_string(INK)
            if zebra and i % 2 == 1:
                _cell_fill(cell, PAPER)
    if widths:
        for j, w in enumerate(widths):
            for row in t.rows:
                row.cells[j].width = Mm(w)
    return t


def _cell_fill(cell, hexcolor):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hexcolor)
    tcPr.append(shd)


if __name__ == "__main__":
    print("helper siap — jalankan build_dokumen() dari berkas ini")
