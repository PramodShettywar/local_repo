"""PDF and CSV reports."""
import csv
import io
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Image, KeepTogether, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle

from app.agents.columns import fmt
from app.viz.render import render_png

INK, SOFT, LINE, NAVY = colors.HexColor("#191919"), colors.HexColor("#5b6470"), colors.HexColor("#d9dee5"), colors.HexColor("#12233d")
S = dict(
    title=ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=NAVY, spaceAfter=4), meta=ParagraphStyle("m", fontName="Helvetica", fontSize=8.5, leading=12, textColor=SOFT),
    h=ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=11.5, leading=15, textColor=NAVY, spaceBefore=12, spaceAfter=4), p=ParagraphStyle("p", fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=INK, spaceAfter=3),
    b=ParagraphStyle("b", fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=INK, leftIndent=10, bulletIndent=0, spaceAfter=2), code=ParagraphStyle("c", fontName="Courier", fontSize=7, leading=9, textColor=INK),
    cell=ParagraphStyle("ce", fontName="Helvetica", fontSize=7.5, leading=9.5, textColor=INK), cap=ParagraphStyle("cap", fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=INK, spaceAfter=3))
WIDTH = A4[0] - 36 * mm


def P(text, style="p", **kw):
    # Built-in PDF fonts lack a few symbols
    t = str(text).replace("−", "-").replace("“", '"').replace("”", '"').replace("’", "'").replace("²", "2").replace("×", "x")
    return Paragraph(escape(t), S[style], **kw)


def bullets(items):
    return [P(i, "b", bulletText="•") for i in items]


def table(head: list[str], rows: list[list[str]]):
    t = Table([[P(h, "cell") for h in head], *[[P(c, "cell") for c in r] for r in rows]], colWidths=[WIDTH / len(head)] * len(head), repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7")), ("LINEBELOW", (0, 0), (-1, -1), .4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def figure(spec: dict):
    png = io.BytesIO(render_png(spec))
    w, h = ImageReader(png).getSize()
    png.seek(0)
    iw = WIDTH if spec["type"] != "pie" else WIDTH * .7
    return KeepTogether([P(spec["title"], "cap"), Image(png, iw, iw * h / w)])


def _build(path: Path, title: str, story: list) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)

    def footer(c, d):
        c.setFont("Helvetica", 7.5)
        c.setFillColor(SOFT)
        c.drawString(18 * mm, 10 * mm, "Banking Data Copilot. Synthetic data for demonstration.")
        c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {d.page}")

    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm, title=title, author="Banking Data Copilot").build(story, onFirstPage=footer, onLaterPages=footer)
    return path


def stamp() -> str:
    return datetime.now(UTC).strftime("%d %b %Y, %H:%M UTC")


def query_report(m: dict, folder: Path) -> Path:
    """Report for one answered question."""
    a, n = m["analysis"], m["narrative"]
    who = {"rules": "the rule-based engine (no LLM)", "llm": "an LLM", "user": "the user"}
    st = [P(m["question"], "title"), P(f"Generated {stamp()}. SQL written by {who[m['sql_source']]}; narrative by {who[m['narrative_source']]}.", "meta"), P("Answer", "h"), P(m["answer"])]
    if m["chart"]:
        st += [Spacer(1, 6), figure(m["chart"])]
    for typ, head in (("observed", "Key findings (observed facts)"), ("estimate", "Statistical observations (estimates)")):
        items = [f["text"] for f in a["findings"] if f["type"] == typ]
        if items:
            st += [P(head, "h"), *bullets(items)]
    if n["hypotheses"]:
        st += [P("Possible explanations (hypotheses, not proven by this data)", "h"), *bullets(n["hypotheses"])]
    if n["recommendations"]:
        st += [P("Recommendations", "h"), *bullets(n["recommendations"])]
    st += [P("Data summary", "h"), P(f"{m['row_count']} rows from {', '.join(m['tables'])}, returned in {m['elapsed_ms']:.0f} ms.")]
    if a["summary"]:
        st.append(table(["Measure", "Rows", "Average", "Median", "Lowest", "Highest", "Total"], [[s["label"], str(s["count"]), *(fmt(s[k], s["unit"]) for k in ("mean", "median", "min", "max")), fmt(s["total"], s["unit"]) if s["total"] is not None else "n/a"] for s in a["summary"][:8]]))
    cols = m["columns"][:8]
    st += [P("Result" + (f" (first 25 of {m['row_count']} rows)" if m["row_count"] > 25 else ""), "h"), table([c["label"] for c in cols], [[fmt(v, c["unit"]) if c["kind"] == "measure" else str(v if v is not None else "") for v, c in zip(r, cols)] for r in m["rows"][:25]])]
    st += [P("Limitations", "h"), *bullets(m["limitations"]), P("Generated SQL", "h"), P(m["sql_explanation"]), Preformatted(re.sub(r"(?m)^(.{118}).+$", r"\1 ...", m["sql"]), S["code"])]
    return _build(folder / f"{uuid.uuid4()}.pdf", m["question"], st)


def portfolio_report(sections: list[dict], as_of, folder: Path) -> Path:
    """Executive report. Each section: title, findings, chart, optional table."""
    st = [P("Bank performance report", "title"), P(f"Data to {as_of:%d %b %Y}. Generated {stamp()}. All figures are calculated from the synthetic dataset; no LLM was used.", "meta")]
    for s in sections:
        st += [P(s["title"], "h"), *bullets(s["findings"])]
        if s.get("chart"):
            st += [Spacer(1, 4), figure(s["chart"])]
        if s.get("table"):
            st += [Spacer(1, 4), table(*s["table"])]
    return _build(folder / f"{uuid.uuid4()}.pdf", "Bank performance report", st)


def to_csv(columns: list[str], rows: list[list]) -> str:
    """CSV text. Cells that a spreadsheet would run as a formula are neutralised."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(columns)
    for r in rows:
        w.writerow(["'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" and v else v for v in r])
    return buf.getvalue()
