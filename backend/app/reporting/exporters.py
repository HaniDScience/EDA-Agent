"""Report exporters: HTML (self-contained), Markdown (zip with figures) and PDF (reportlab)."""
from __future__ import annotations

import base64
import html
import io
import re
import zipfile
from pathlib import Path

from app.reporting.builder import Block, Report

_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _inline_html(text: str) -> str:
    t = html.escape(text)
    t = _BOLD.sub(r"<strong>\1</strong>", t)
    return t.replace("  \n", "<br>").replace("\n", "<br>")


# ------------------------------------------------------------------------------------ HTML
CSS = """
:root{--ink:#1d2433;--muted:#5c667a;--line:#e3e7ee;--bg:#fff;--accent:#2f5bd8;--soft:#f5f7fb}
*{box-sizing:border-box}body{font:14px/1.6 -apple-system,'Segoe UI',Inter,Roboto,sans-serif;color:var(--ink);background:#fff;margin:0}
main{max-width:920px;margin:0 auto;padding:48px 28px 80px}
header{border-bottom:2px solid var(--ink);padding-bottom:18px;margin-bottom:28px}
header h1{font-size:28px;line-height:1.2;margin:0 0 6px;letter-spacing:-.01em}header p{margin:0;color:var(--muted)}
h1.s{font-size:19px;margin:40px 0 10px;padding-top:14px;border-top:1px solid var(--line);letter-spacing:-.005em}
h2{font-size:16px;margin:26px 0 8px}h3{font-size:14px;margin:18px 0 6px}
p{margin:8px 0}ul,ol{margin:8px 0 8px 22px;padding:0}li{margin:3px 0}
table{border-collapse:collapse;width:100%;margin:12px 0 4px;font-size:12.5px;font-variant-numeric:tabular-nums}
th{text-align:left;background:var(--soft);font-weight:600;border-bottom:1px solid #cfd6e2}
th,td{padding:6px 9px;border-bottom:1px solid var(--line);vertical-align:top}
.cap{font-size:12px;color:var(--muted);margin:0 0 14px}
figure{margin:16px 0}figure img{max-width:100%;border:1px solid var(--line);border-radius:4px}figcaption{font-size:12px;color:var(--muted);margin-top:6px}
.callout{border-left:3px solid var(--accent);background:var(--soft);padding:9px 14px;margin:12px 0;font-size:13px}.callout.warn{border-color:#c2410c;background:#fff6f0}
@media print{main{padding:0}h1.s{break-after:avoid}figure,table{break-inside:avoid}}
"""


def to_html(rep: Report) -> str:
    out = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{html.escape(rep.title)}</title><style>{CSS}</style></head><body><main>"]
    out.append(f"<header><h1>{html.escape(rep.title)}</h1><p>{html.escape(rep.subtitle)} · generated {html.escape(str(rep.meta['generated']))} · {rep.meta['rows']:,} rows × {rep.meta['columns']} columns"
               + (" · filtered view" if rep.meta.get("filtered") else "") + "</p></header>")
    for b in rep.blocks:
        k = b.kind
        if k == "h1":
            out.append(f"<h1 class='s'>{html.escape(b.text)}</h1>")
        elif k in {"h2", "h3"}:
            out.append(f"<{k}>{html.escape(b.text)}</{k}>")
        elif k == "p":
            out.append(f"<p>{_inline_html(b.text)}</p>")
        elif k in {"ul", "ol"}:
            out.append(f"<{k}>" + "".join(f"<li>{_inline_html(i)}</li>" for i in b.items) + f"</{k}>")
        elif k == "callout":
            out.append(f"<div class='callout {b.tone}'>{_inline_html(b.text)}</div>")
        elif k == "table":
            out.append("<table><thead><tr>" + "".join(f"<th>{html.escape(h)}</th>" for h in b.header) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in b.rows) + "</tbody></table>")
            if b.caption:
                out.append(f"<p class='cap'>{html.escape(b.caption)}</p>")
        elif k == "fig" and b.png:
            out.append(f"<figure><img alt='{html.escape(b.caption)}' src='data:image/png;base64,{base64.b64encode(b.png).decode()}'><figcaption>{html.escape(b.caption)}</figcaption></figure>")
    out.append("</main></body></html>")
    return "".join(out)


# ------------------------------------------------------------------------------------ Markdown
def _md_cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def to_markdown(rep: Report) -> str:
    L = [f"# {rep.title}", "", f"*{rep.subtitle} · generated {rep.meta['generated']} · {rep.meta['rows']:,} rows × {rep.meta['columns']} columns*", ""]
    for b in rep.blocks:
        k = b.kind
        if k == "h1":
            L += ["", f"## {b.text}", ""]
        elif k in {"h2", "h3"}:
            L += ["", f"{'###' if k == 'h2' else '####'} {b.text}", ""]
        elif k == "p":
            L += [b.text.replace("  \n", "  \n"), ""]
        elif k == "ul":
            L += [f"- {i}" for i in b.items] + [""]
        elif k == "ol":
            L += [f"{n}. {i}" for n, i in enumerate(b.items, 1)] + [""]
        elif k == "callout":
            L += [f"> **{'Note' if b.tone == 'info' else 'Warning'}:** {b.text}", ""]
        elif k == "table":
            L += ["| " + " | ".join(_md_cell(h) for h in b.header) + " |", "|" + "|".join(["---"] * len(b.header)) + "|"]
            L += ["| " + " | ".join(_md_cell(c) for c in r) + " |" for r in b.rows]
            L += ["", f"*{b.caption}*" if b.caption else "", ""]
        elif k == "fig" and b.png:
            L += [f"![{b.caption}](figures/{b.name})", "", f"*{b.caption}*", ""]
    return "\n".join(L)


def to_markdown_zip(rep: Report) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.md", to_markdown(rep))
        for f in rep.figures():
            z.writestr(f"figures/{f.name}", f.png)
    return buf.getvalue()


# ------------------------------------------------------------------------------------ PDF
def _register_fonts() -> tuple[str, str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    import matplotlib
    d = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
    try:
        for name, f in [("DV", "DejaVuSans.ttf"), ("DV-B", "DejaVuSans-Bold.ttf"), ("DV-I", "DejaVuSans-Oblique.ttf")]:
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, str(d / f)))
        from reportlab.pdfbase.pdfmetrics import registerFontFamily
        registerFontFamily("DV", normal="DV", bold="DV-B", italic="DV-I", boldItalic="DV-B")
        return "DV", "DV-B", "DV-I"
    except Exception:
        return "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"


def _inline_pdf(text: str) -> str:
    t = html.escape(text, quote=False)
    t = _BOLD.sub(r"<b>\1</b>", t)
    return t.replace("  \n", "<br/>").replace("\n", "<br/>")


def to_pdf(rep: Report) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import (HRFlowable, Image, KeepTogether, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

    reg, bold, ital = _register_fonts()
    INK, MUTED, LINE, SOFT, ACC = colors.HexColor("#1d2433"), colors.HexColor("#5c667a"), colors.HexColor("#e3e7ee"), colors.HexColor("#f5f7fb"), colors.HexColor("#2f5bd8")
    S = {
        "title": ParagraphStyle("t", fontName=bold, fontSize=20, leading=25, textColor=INK, spaceAfter=4),
        "sub": ParagraphStyle("s", fontName=reg, fontSize=9, leading=12, textColor=MUTED, spaceAfter=10),
        "h1": ParagraphStyle("h1", fontName=bold, fontSize=13.5, leading=17, textColor=INK, spaceBefore=16, spaceAfter=6, keepWithNext=1),
        "h3": ParagraphStyle("h3", fontName=bold, fontSize=10, leading=13, textColor=INK, spaceBefore=8, spaceAfter=3, keepWithNext=1),
        "p": ParagraphStyle("p", fontName=reg, fontSize=9, leading=13.2, textColor=INK, spaceAfter=5, alignment=TA_LEFT),
        "cell": ParagraphStyle("c", fontName=reg, fontSize=7.6, leading=9.8, textColor=INK),
        "cellh": ParagraphStyle("ch", fontName=bold, fontSize=7.6, leading=9.8, textColor=INK),
        "cap": ParagraphStyle("cap", fontName=ital, fontSize=7.8, leading=10, textColor=MUTED, spaceAfter=8),
        "call": ParagraphStyle("call", fontName=reg, fontSize=8.6, leading=12, textColor=INK, backColor=SOFT, borderPadding=(5, 6, 5, 8), spaceBefore=4, spaceAfter=8),
    }
    W = A4[0] - 36 * mm
    story: list = [Paragraph(html.escape(rep.title), S["title"]),
                   Paragraph(html.escape(f"{rep.subtitle} · generated {rep.meta['generated']} · {rep.meta['rows']:,} rows × {rep.meta['columns']} columns" + (" · filtered view" if rep.meta.get("filtered") else "")), S["sub"]),
                   HRFlowable(width="100%", thickness=1.2, color=INK, spaceAfter=6)]
    for b in rep.blocks:
        k = b.kind
        if k == "h1":
            story += [Paragraph(html.escape(b.text), S["h1"]), HRFlowable(width="100%", thickness=0.5, color=LINE, spaceAfter=4)]
        elif k in {"h2", "h3"}:
            story.append(Paragraph(html.escape(b.text), S["h3"]))
        elif k == "p":
            story.append(Paragraph(_inline_pdf(b.text), S["p"]))
        elif k in {"ul", "ol"}:
            story.append(ListFlowable([ListItem(Paragraph(_inline_pdf(i), S["p"]), leftIndent=12) for i in b.items], bulletType="bullet" if k == "ul" else "1", bulletFontName=reg, bulletFontSize=8, leftIndent=12, start=None if k == "ul" else 1))
            story.append(Spacer(1, 3))
        elif k == "callout":
            story.append(Paragraph(("<b>Note.</b> " if b.tone == "info" else "<b>Warning.</b> ") + _inline_pdf(b.text), S["call"]))
        elif k == "table":
            ncol = len(b.header)
            lens = [max([len(b.header[j])] + [min(len(r[j]), 40) for r in b.rows[:60]]) for j in range(ncol)]
            lens = [max(l, len(b.header[j])) + 4 for j, l in enumerate(lens)]
            tot = sum(lens)
            widths = [W * l / tot for l in lens]
            scale = W / sum(widths)
            widths = [w * scale for w in widths]
            data = [[Paragraph(html.escape(h), S["cellh"]) for h in b.header]] + [[Paragraph(html.escape(c), S["cell"]) for c in r] for r in b.rows]
            t = Table(data, colWidths=widths, repeatRows=1)
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), SOFT), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
            story.append(t)
            story.append(Paragraph(html.escape(b.caption), S["cap"]) if b.caption else Spacer(1, 8))
        elif k == "fig" and b.png:
            w_px, h_px = ImageReader(io.BytesIO(b.png)).getSize()
            w = min(W, w_px * 0.2645 * mm * 0.62)
            w = max(w, W * 0.55)
            w = min(w, W)
            story.append(KeepTogether([Image(io.BytesIO(b.png), width=w, height=w * h_px / w_px), Paragraph(html.escape(b.caption), S["cap"])]))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(reg, 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, rep.title[:90])
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm, title=rep.title, author="EDA Analyst").build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
