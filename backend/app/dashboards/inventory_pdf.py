"""The Inventory report as a PDF to keep or send: what to buy, what to skip, for the filters picked on the page.

Laid out like the buying reports the team already uses (the Devanshi Sarees report): a one-page summary, Buy these
(series with photos), the re-order list, the new lot, Don't buy these (slow band, stuck stock, lots sent back, designs
shops return), what sells with bars, who buys, and the rules to remember. Everything is worked out from the live
Easy Trade stock for the filters picked on the page. The Inter font is bundled in app/fonts (SIL Open Font License).
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as _canvas
from reportlab.platypus import Flowable, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import inventory as inv

# ------------------------------------------------------------------------------------------------ look
_FONTS = Path(__file__).resolve().parent.parent / "fonts"


def _register_fonts() -> tuple[str, str, str, bool]:
    try:
        for name, file in (("Inter", "Inter-Regular"), ("Inter-Medium", "Inter-Medium"), ("Inter-SemiBold", "Inter-SemiBold"),
                           ("Inter-Bold", "Inter-Bold")):
            pdfmetrics.registerFont(TTFont(name, str(_FONTS / f"{file}.ttf")))
        pdfmetrics.registerFontFamily("Inter", normal="Inter", bold="Inter-Bold", italic="Inter", boldItalic="Inter-Bold")
        return "Inter", "Inter-SemiBold", "Inter-Bold", True
    except Exception:  # noqa: BLE001 - without the font files the report still builds, in Helvetica with "Rs"
        return "Helvetica", "Helvetica-Bold", "Helvetica-Bold", False


F, FS, FB, HAS_INTER = _register_fonts()
RUPEE = "₹" if HAS_INTER else "Rs "
DOT = "·"
DASH = "–"

NAVY = colors.HexColor("#161d3b")
BLUE = colors.HexColor("#2b3a8f")
INK = colors.HexColor("#1c2333")
MUTED = colors.HexColor("#6b7385")
LINE = colors.HexColor("#e2e6ef")
SOFT = colors.HexColor("#f3f5fa")
TRACK = colors.HexColor("#e6e9f2")
RED = colors.HexColor("#b3261e")
AMBER = colors.HexColor("#a5640c")
HEX = {"blue": "#2b3a8f", "red": "#b3261e", "amber": "#a5640c", "muted": "#6b7385", "ink": "#1c2333"}

W, H = A4
MARGIN = 12.7 * mm
BODY_W = W - 2 * MARGIN


def _style(name, font=F, size=9.5, color=INK, leading=None, **kw):
    return ParagraphStyle(name, fontName=font, fontSize=size, textColor=color, leading=leading or size * 1.45, **kw)


_s = {
    "head": _style("head", size=8, color=MUTED),
    "title": _style("title", FB, 27, NAVY, 31, spaceAfter=6),
    "lead": _style("lead", size=11, leading=16),
    "h2": _style("h2", FB, 12.5, BLUE, 16, spaceBefore=10, spaceAfter=3),
    "h2r": _style("h2r", FB, 12.5, RED, 16, spaceBefore=12, spaceAfter=3),
    "h2a": _style("h2a", FB, 12.5, AMBER, 16, spaceBefore=12, spaceAfter=3),
    "sec": _style("sec", FB, 19, NAVY, 23, spaceBefore=4),
    "boxt": _style("boxt", FB, 13, NAVY, 17, spaceAfter=4),
    "note": _style("note", size=9, color=MUTED, leading=13, spaceAfter=4),
    "body": _style("body", size=9.6, leading=14, spaceAfter=4),
    "bullet": _style("bullet", size=9.6, leading=14.2, leftIndent=14, bulletIndent=0, spaceAfter=4),
    "cell": _style("cell", size=8.6, leading=10.5),
    "cellr": _style("cellr", size=8.6, leading=10.5, alignment=TA_RIGHT),
    "th": _style("th", FS, 7.6, MUTED, 9.5),
    "thr": _style("thr", FS, 7.6, MUTED, 9.5, alignment=TA_RIGHT),
    "kpi": _style("kpi", FB, 20, NAVY, 23),
    "kpil": _style("kpil", size=7.8, color=MUTED, leading=10),
    "card": _style("card", FB, 8.6, NAVY, 10.5),
    "cards": _style("cards", size=7.2, color=MUTED, leading=9.2),
    "cardl": _style("cardl", FB, 7.8, BLUE, 9.6),
    "boxh": _style("boxh", FS, 9.8, NAVY, 13, spaceAfter=3),
    "box": _style("box", size=8.8, leading=12.6),
    "tiny": _style("tiny", size=7.8, color=MUTED, leading=11),
}


def _p(text, style="cell"):
    return Paragraph(text, _s[style])


def _e(v) -> str:
    return escape(str(v if v is not None else ""))


def _c(text, color: str) -> str:
    return f"<font color='{HEX[color]}'><b>{text}</b></font>"


def rs(v) -> str:
    return f"{RUPEE}{float(v or 0):,.0f}"


def rs_k(v) -> str:
    """The way the sample report shows money in a table: Rs 197k, Rs 28.6 L."""
    v = float(v or 0)
    return f"{RUPEE}{v / 1e5:,.1f} L" if abs(v) >= 1e6 else f"{RUPEE}{v / 1e3:,.0f}k"


def lakh(v) -> str:
    v = float(v or 0)
    return f"{RUPEE}{v / 1e7:,.2f} crore" if abs(v) >= 1e7 else f"{RUPEE}{v / 1e5:,.1f} lakh"


def pct(a, b) -> float:
    return float(a) / float(b) * 100 if b else 0.0


def band_label(b: str) -> str:
    b = str(b)
    if b.startswith("Under "):
        return f"Under {RUPEE}{b[6:]}"
    if b.endswith(" and up"):
        return f"{RUPEE}{b}"
    return f"{RUPEE}{b.replace('-', DASH)}"


def series_of(text: str) -> str:
    m = re.match(r"[A-Za-z]+", str(text or "").strip())
    return m.group(0).upper() if m else "Other"


def title_of(r) -> str:
    return r["desc"] if r["desc"] and r["desc"] != r["code"] else r["code"]


def sub_of(r) -> str:
    return f"{r['code']}" if title_of(r) != r["code"] else (r["colour"] or "")


# ------------------------------------------------------------------------------------------------ flowables
class _RoundImg(Flowable):
    """A photo filling its frame (cropped like the sample), with rounded corners; a plain box when there is no photo."""

    def __init__(self, data: bytes | None, w: float, h: float, r: float = 4):
        super().__init__()
        self.data, self.width, self.height, self.r = data, w, h, r

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        c = self.canv
        c.saveState()
        p = c.beginPath()
        p.roundRect(0, 0, self.width, self.height, self.r)
        c.clipPath(p, stroke=0, fill=0)
        drawn = False
        if self.data:
            try:
                img = ImageReader(io.BytesIO(self.data))
                iw, ih = img.getSize()
                s = max(self.width / iw, self.height / ih)
                c.drawImage(img, (self.width - iw * s) / 2, (self.height - ih * s) / 2, iw * s, ih * s, mask="auto")
                drawn = True
            except Exception:  # noqa: BLE001 - a broken picture must not break the report
                drawn = False
        if not drawn:
            c.setFillColor(SOFT)
            c.rect(0, 0, self.width, self.height, fill=1, stroke=0)
            c.setFillColor(MUTED)
            c.setFont(F, 6.5 if self.width > 40 else 4.5)
            c.drawCentredString(self.width / 2, self.height / 2 - 2, "no photo" if self.width > 40 else "none")
        c.restoreState()


class _Bar(Flowable):
    def __init__(self, frac: float, color, w: float, h: float = 7):
        super().__init__()
        self.frac, self.color, self.width, self.height = max(0.0, min(1.0, frac)), color, w, h

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        c = self.canv
        c.setFillColor(TRACK)
        c.roundRect(0, 0, self.width, self.height, 1.5, fill=1, stroke=0)
        c.setFillColor(self.color)
        c.roundRect(0, 0, max(self.width * self.frac, 2), self.height, 1.5, fill=1, stroke=0)


class _Section(Flowable):
    """A page heading with its coloured dot."""

    def __init__(self, text: str, color=BLUE):
        super().__init__()
        self.text, self.color, self.width, self.height = text, color, BODY_W, 24

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        c = self.canv
        c.setFillColor(self.color)
        c.circle(5, 8, 4.2, fill=1, stroke=0)
        c.setFillColor(NAVY)
        c.setFont(FB, 19)
        c.drawString(17, 2, self.text)


class _Canvas(_canvas.Canvas):
    """Counts the pages so every footer can say 'page 2 of 9'."""

    def __init__(self, *a, footer: str = "", **k):
        super().__init__(*a, **k)
        self._pages: list[dict] = []
        self._footer_text = footer

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        n = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            self.setFont(F, 7.4)
            self.setFillColor(MUTED)
            self.drawCentredString(W / 2, 9 * mm, f"{self._footer_text} {DOT} page {self._pageNumber} of {n}")
            super().showPage()
        super().save()


# ------------------------------------------------------------------------------------------------ building blocks
def _cards(items: list[dict], photo, per_row: int = 5, ratio: float = 1.3):
    """Photo cards in a grid: photo, design, colour and rate, then one coloured line about how it did."""
    if not items:
        return []
    cw = BODY_W / per_row
    pw = cw - 5
    cells = []
    for it in items:
        cells.append([_RoundImg(photo(it["id"]), pw, pw * ratio), Spacer(1, 3), _p(_e(it["title"]), "card"), _p(_e(it["sub"]), "cards"),
                      Paragraph(it["line"], _s["cardl"])])
    rows = [cells[i:i + per_row] for i in range(0, len(cells), per_row)]
    rows[-1] = rows[-1] + [""] * (per_row - len(rows[-1]))
    t = Table(rows, colWidths=[cw] * per_row)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                           ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
    return [t]


def _table(header: list[str], rows: list[list], widths: list[float], photo=None, ids: list[int] | None = None, left_cols: int = 1):
    """A table like the sample: thumbnail, design (code over our code and colour), then right-aligned figures."""
    thumb = photo is not None
    head = ([""] if thumb else []) + [_p(_e(h), "th" if i < left_cols else "thr") for i, h in enumerate(header)]
    data = [head]
    for n, r in enumerate(rows):
        cells = [c if isinstance(c, Paragraph) else _p(_e(c), "cell" if i < left_cols else "cellr") for i, c in enumerate(r)]
        data.append(([_RoundImg(photo(ids[n]), 8 * mm, 10.5 * mm, 2)] if thumb else []) + cells)
    cw = ([12 * mm] if thumb else []) + [w * (BODY_W - (12 * mm if thumb else 0)) for w in widths]
    t = Table(data, colWidths=cw, repeatRows=1)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, 0), 0.9, NAVY),
                           ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                           ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _design_cell(r) -> Paragraph:
    return _p(f"<b>{_e(title_of(r))}</b><br/><font size=7.2 color='{HEX['muted']}'>{_e(sub_of(r) or '-')}</font>")


def _box(content: list, w: float) -> Table:
    t = Table([[content]], colWidths=[w])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.7, LINE), ("ROUNDEDCORNERS", [6, 6, 6, 6]), ("LEFTPADDING", (0, 0), (-1, -1), 9),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


def _plain(cells: list, widths: list[float]) -> Table:
    t = Table([cells], colWidths=widths)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    return t


def scope_name(filters: dict) -> str:
    vend = filters.get("vendor") or []
    if len(vend) == 1:
        name = vend[0]
    elif vend:
        name = f"{len(vend)} vendors"
    else:
        name = "All vendors"
    extra = [", ".join(filters[k]) for k in ("city", "month", "outfit", "fabric", "dept", "band") if filters.get(k)]
    return name + (f" ({'; '.join(extra)})" if extra else "")


# ------------------------------------------------------------------------------------------------ what the report shows
def _plan(d: pd.DataFrame, stuck_opts: dict) -> dict:
    """Everything the report shows, picked once, so the photos can be fetched before the PDF is built."""
    p: dict = {}
    d = d.assign(series=[series_of(r["desc"] or r["code"]) for _, r in d.iterrows()])
    p["d"] = d
    good = d[(d["sold"] >= inv.REPEAT_MIN_SOLD) & (d["sold_pct"] >= 70) & (d["back_pct"] <= 10)]
    groups = []
    for s, g in good.groupby("series"):
        if len(g) >= 2:
            groups.append({"series": s, "g": g.sort_values(["s90", "sold"], ascending=False)})
    groups.sort(key=lambda x: -float(x["g"]["s90"].sum()))
    p["groups"] = groups[:4]
    taken = {int(i) for x in p["groups"] for i in x["g"].head(5)["id"]}
    rep = inv.repeat_list(d)
    p["rep"] = rep
    p["singles"] = rep[~rep["id"].isin(taken)].head(10)
    new = d[d["p30"] > 0].sort_values(["p30", "s30"], ascending=False)
    p["new"] = new.head(28)
    p["new_all"] = new
    stuck = inv.stuck_list(d, stuck_opts["idle"], stuck_opts.get("from_ts"), stuck_opts.get("to_ts")).sort_values("left", ascending=False)
    p["stuck"] = stuck
    p["slow"] = inv.slowest_band_designs(d, stuck, lambda _i: None)
    bought = d["bought"].clip(lower=1)
    p["sent"] = d[(d["pr"] >= 20) & (d["pr"] / bought >= 0.3)].sort_values("pr", ascending=False).head(10)
    p["shop_back"] = d[(d["sl"] >= 50) & (d["sr"] / d["sl"].clip(lower=1) >= 0.15)].sort_values("sr", ascending=False).head(5)
    left = d[d["left"] > 0]
    p["left"] = left
    return p


SCORE_ROWS = 20
TAG_NAMES = [("low", "Under 30% sold", "last lot over 30 days old, less than 30% of it sold"),
             ("good", "Selling well", "20+ sold, 70%+ of what we had, a sale in the last 60 days"),
             ("zero", "0% sold", "nothing sold since it came in"),
             ("stuck60", "No sale for 60+ days", "pieces in stock, no sale for 60 days or more"),
             ("piling", "Piling up", "20+ pieces, more than 3 months of what it sells"),
             ("new", "New (last 30 days)", "too early to judge")]


def _score(left: pd.DataFrame) -> dict:
    """The analyst view of the designs in stock: how each is doing, the least sold with stock to worry about, and the best sellers."""
    tags = [inv.design_tags(r) for _, r in left.iterrows()]
    left = left.assign(_tags=tags)
    old = inv.stuck_now(left)
    worst = old.sort_values(["sold_pct", "value"], ascending=[True, False]).head(SCORE_ROWS)
    best = left[left["sold"] >= inv.REPEAT_MIN_SOLD].sort_values(["sold", "sold_pct"], ascending=False).head(SCORE_ROWS)
    return {"left": left, "worst": worst, "best": best, "stuck": old}


def report_photo_ids(data: dict, filters: dict, stuck_opts: dict) -> list[int]:
    """The designs whose photos the PDF shows (fetched before it is built, 10 per call)."""
    d = inv.apply_filters(data["designs"], filters)
    if d.empty:
        return []
    p = _plan(d, stuck_opts)
    ids: list[int] = [int(i) for i in p["rep"].head(10)["id"]]  # the re-order list's first photos are fetched before anything else
    for x in p["groups"]:
        ids += [int(i) for i in x["g"].head(5)["id"]]
    sc = _score(p["left"])
    ids += [int(i) for i in sc["worst"]["id"]] + [int(i) for i in sc["best"]["id"]]
    ids += [int(i) for i in p["singles"]["id"]] + [int(i) for i in p["rep"].head(30)["id"]] + [int(i) for i in p["new"]["id"]]
    if p["slow"]:
        ids += [c["id"] for c in p["slow"]["cards"]]
    ids += [int(i) for i in p["stuck"].head(30)["id"]] + [int(i) for i in p["sent"]["id"]] + [int(i) for i in p["shop_back"]["id"]]
    return list(dict.fromkeys(ids))


def _mix_rows(x: pd.DataFrame, col: str, order=None, top=None, labeler=str) -> list[dict]:
    if x.empty:
        return []
    g = x.groupby(col).agg(designs=("id", "count"), bought=("bought", "sum"), kept=("kept", "sum"), sold=("sold", "sum"),
                           speed=("speed", "mean"), back=("pr", "sum"), ret=("sr", "sum"))
    g = g.loc[[o for o in order if o in g.index]] if order else g.sort_values("speed", ascending=False)
    if top:
        g = g.head(top)
    return [{"label": labeler(k), "speed": float(r["speed"]), "back": min(100.0, pct(r["back"] + r["ret"], r["bought"])), "bought": int(r["bought"])}
            for k, r in g.iterrows()]


def _mix_table(title: str, rows: list[dict], width: float, first: str) -> list:
    if not rows:
        return []
    top = max(r["speed"] for r in rows) or 1
    lw, bw, sw, kw, pw = width * 0.30, width * 0.30, width * 0.13, width * 0.12, width * 0.15
    data = [[_p(f"<b>{_e(first)}</b>", "th"), "", _p("Speed", "thr"), _p("Back", "thr"), _p("Pcs bought", "thr")]]
    for r in rows:
        tone = "red" if r["back"] >= 25 else "amber" if r["back"] >= 13 else None
        col = RED if tone == "red" else AMBER if tone == "amber" else BLUE
        back = f"{r['back']:.0f}%"
        data.append([_p(_e(r["label"]), "cell"), _Bar(r["speed"] / top, col, bw - 8), _p(f"{r['speed']:.0f}/mo", "cellr"),
                     _p(_c(back, tone) if tone else back, "cellr"), _p(f"{r['bought']:,}", "cellr")])
    t = Table(data, colWidths=[lw, bw, sw, kw, pw])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 2.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.6),
                           ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2)]))
    return [_p(f"<b>{_e(title)}</b>", "h2"), t]


# ------------------------------------------------------------------------------------------------ the report
def build_pdf(data: dict, filters: dict, stuck_opts: dict, photo, shops: list[dict] | None, read_at: datetime | None) -> bytes:
    d_all: pd.DataFrame = data["designs"]
    d = inv.apply_filters(d_all, filters)
    today: pd.Timestamp = data["today"]
    scope = scope_name(filters)
    vend = filters.get("vendor") or []
    short = re.split(r"[ (]", vend[0].strip().title())[0] if len(vend) == 1 and vend[0].strip() else ""
    date_s = today.strftime("%d %B %Y")
    buf = io.BytesIO()
    footer = f"{scope} inventory report"[:90]
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=13 * mm, bottomMargin=17 * mm,
                            title=f"{scope} - inventory report", author="Flo-Wing")

    def canvasmaker(*a, **k):
        return _Canvas(*a, footer=footer, **k)

    story: list = [_p(f"Inventory report {DOT} Flo-Wing {DOT} {date_s}", "head"), Spacer(1, 3), _p(f"{_e(scope)}: what to buy, what to skip", "title")]
    if d.empty:
        story.append(_p("Nothing matches the filters picked on the page.", "lead"))
        doc.build(story, canvasmaker=canvasmaker)
        return buf.getvalue()

    P = _plan(d, stuck_opts)
    d = P["d"]
    left, rep, stuck, new = P["left"], P["rep"], P["stuck"], P["new_all"]
    kept, sold, bought = float(d["kept"].sum()), float(d["sold"].sum()), float(d["bought"].sum())
    sold_pct, back_pct, shop_ret = pct(sold, kept), pct(d["pr"].sum(), bought), pct(d["sr"].sum(), d["sl"].sum())
    stuck_pcs, stuck_val = int(stuck["left"].sum()), float(stuck["value"].sum())

    # ---- page 1: summary
    best = rep.head(3).apply(title_of, axis=1).tolist() or d.sort_values("sold", ascending=False).head(3).apply(title_of, axis=1).tolist()
    lead = f"{_e(scope)} sold <b>{sold_pct:.0f} of every 100 pieces we kept</b>, and {back_pct:.1f}% of the lot went back to the vendor. "
    if best:
        lead += f"Re-order the money-makers: <b>{', '.join(_e(b) for b in best)}</b>. "
    if len(stuck):
        lead += f"Ask for an exchange of the <b>{stuck_pcs:,} stuck pieces ({lakh(stuck_val)})</b> before the next order."
    story += [_p(lead, "lead"), Spacer(1, 10)]
    kp = [(lakh(d["puv"].sum()).replace(" crore", " Cr"), "bought this year"), (f"{int(bought):,}", "pieces bought (incl. opening stock)"),
          (f"{sold_pct:.0f}%", "of kept pieces sold"), (f"{back_pct:.1f}%", "sent back to the vendor"), (f"{shop_ret:.1f}%", "returned by shops"),
          (f"{int(left['left'].sum()):,}", f"pieces in stock now (~{lakh(left['value'].sum())})")]
    gap = 7
    kw = (BODY_W - gap * 5) / 6
    cols, row1, row2 = [], [], []
    for i, (v, lab) in enumerate(kp):
        row1 += [_p(_e(v), "kpi")] + ([""] if i < 5 else [])
        row2 += [_p(_e(lab), "kpil")] + ([""] if i < 5 else [])
        cols += [kw] + ([gap] if i < 5 else [])
    kt = Table([row1, row2], colWidths=cols)
    kt.setStyle(TableStyle([("LINEABOVE", (i * 2, 0), (i * 2, 0), 1.3, NAVY) for i in range(6)] +
                           [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                            ("TOPPADDING", (0, 0), (-1, 0), 6), ("BOTTOMPADDING", (0, 0), (-1, 0), 2)]))
    story += [kt, Spacer(1, 12)]

    bullets = []
    groups = P["groups"]
    if groups:
        names = ", ".join(x["series"] for x in groups[:3])
        pcs = int(sum(x["g"]["s90"].sum() for x in groups[:3]))
        bullets.append(f"<b>Buy:</b> {_e(names)} designs. They sold {pcs:,} pieces in the last 3 months with very few coming back.")
    elif len(rep):
        bullets.append(f"<b>Buy:</b> the {len(rep):,} designs on the re-order list sell fast with little stock left.")
    if len(rep):
        r5 = rep.head(5)
        bullets.append(f"<b>Re-order now:</b> {', '.join(_e(title_of(r)) for _, r in r5.iterrows())} sell {r5['speed'].min():.0f}-{r5['speed'].max():.0f} "
                       f"pieces a month with little left. {len(rep):,} designs in all need about {int(rep['topup'].sum()):,} pcs (see the re-order list).")
    slow = P["slow"]
    if slow:
        bullets.append(f"<b>Skip:</b> the {_e(band_label(slow['band']))} price band. It sold {slow['sold_pct']:.0f}% of what we kept against "
                       f"{slow['best_pct']:.0f}% for {_e(band_label(slow['best_band']))}, and holds {lakh(slow['value'])} of our stock.")
    if len(stuck):
        bullets.append(f"<b>Exchange first:</b> {stuck_pcs:,} pieces (about {lakh(stuck_val)}) in {len(stuck):,} designs have had no sale for "
                       f"{stuck_opts['idle']}+ days. Ask the vendor to swap them before ordering.")
    if len(new):
        fast = int((new["sold_pct"] >= 70).sum())
        bullets.append(f"<b>New lot:</b> {len(new):,} designs came in during the last 30 days and {fast:,} are selling fast. Top up only what moves.")
    inner = [_p("In one minute", "boxt")] + [Paragraph(b, _s["bullet"], bulletText=f"{n}.") for n, b in enumerate(bullets, 1)]
    story += [_box(inner, BODY_W), Spacer(1, 8)]
    first = d["first_in"].min()
    when = read_at.strftime("%d %b %Y %H:%M") if read_at else date_s
    since = f" bought from {first.strftime('%d %b %Y')}" if pd.notna(first) else ""
    story.append(_p(f"Covers {len(d):,} designs{since} to {date_s}. Source: Easy Trade stock ledger, read on {when}. "
                    f"Photos from the Easy Trade design master. Rates are purchase rates.", "note"))

    # ---- buy these
    story += [PageBreak(), _Section("Buy these"), Spacer(1, 4), _p("Fast sellers, many shops, very few returns. Each photo shows how that design did.", "note")]
    if groups:
        for n, x in enumerate(groups, 1):
            g, s = x["g"], x["series"]
            back = pct(g["pr"].sum() + g["sr"].sum(), g["bought"].sum())
            so = int((g["left"] == 0).sum())
            txt = (f"{len(g)} {_e(s)} designs sold {int(g['s90'].sum()):,} pieces in the last 3 months to {int(g['shops'].min())}-{int(g['shops'].max())} shops, "
                   f"with {back:.0f}% coming back." + (f" {so} are sold out." if so else "") +
                   f" <b>Ask for new {_e(s)} designs and more colours of the best ones.</b>")
            items = [{"id": int(r["id"]), "title": title_of(r), "sub": f"{sub_of(r)} {DOT} {rs(r['rate'])}",
                      "line": f"sold out, {int(r['sold'])} pcs" if r["left"] == 0 else f"{int(r['sold'])} of {int(r['kept'])} sold"} for _, r in g.head(5).iterrows()]
            story.append(KeepTogether([_p(f"{n}. {_e(s)} sets, {rs(g['rate'].min())}{DASH}{int(g['rate'].max()):,}", "h2"), _p(txt, "body")] + _cards(items, photo)))
    sg = P["singles"]
    if len(sg):
        story += [_p("Proven single designs to repeat", "h2"), _p("Sold fast to many shops with very few returns. Ask for these again or close lookalikes.", "body")]
        story += _cards([{"id": int(r["id"]), "title": title_of(r), "sub": f"{sub_of(r)} {DOT} {rs(r['rate'])}",
                          "line": ("sold out" if r["left"] == 0 else f"{int(r['left'])} left") + f", {int(r['sold'])} sold"} for _, r in sg.iterrows()], photo)
    if not groups and not len(sg):
        story.append(_p("No design sold well enough yet to recommend.", "note"))

    # ---- re-order list
    story += [PageBreak(), _Section("Re-order list", NAVY), Spacer(1, 4),
              _p('Selling now with little stock left. "Top up about" = two months of that design\'s own speed minus stock in hand, rounded to 10 and '
                 "capped at what we kept last time. A starting point, not a fixed order.", "note")]
    if len(rep):
        r30 = rep.head(30)
        rows = [[_design_cell(r), rs(r["rate"]), f"{int(r['s30']):,}", f"{int(r['s90']):,}", f"{int(r['shops'])}", f"{int(r['left'])}",
                 _p(f"<font color='{HEX['blue']}'><b>{int(r['topup'])}</b></font>", "cellr")] for _, r in r30.iterrows()]
        story.append(_table(["Design", "Rate", "Sold, last 30 days", "Sold, last 90 days", "Shops", "In stock", "Top up about"], rows,
                            [0.26, 0.11, 0.15, 0.15, 0.08, 0.1, 0.15], photo, [int(i) for i in r30["id"]]))
        if len(rep) > 30:
            story.append(_p(f"Top 30 of {len(rep):,} designs shown; the full list is on the dashboard.", "note"))
    else:
        story.append(_p("Nothing to re-order: no design is selling fast with little left.", "note"))

    # ---- the new lot
    if len(new):
        lot = new["lpu"].max()
        days = max((today - new["lpu"].min()).days, 1)
        nb = int(new["p30"].sum())
        nsold = int(new["sold"].sum())
        fastn, okn, slown = int((new["sold_pct"] >= 70).sum()), int(((new["sold_pct"] >= 30) & (new["sold_pct"] < 70)).sum()), int((new["sold_pct"] < 30).sum())
        story += [PageBreak(), _Section(f"The new lot (bought {lot.strftime('%d %b') if pd.notna(lot) else 'last 30 days'})", NAVY), Spacer(1, 4),
                  _p(f"We bought <b>{nb:,} pieces in {len(new):,} designs</b> ({lakh((new['p30'] * new['rate']).sum())}), the last on "
                     f"{lot.strftime('%d %b') if pd.notna(lot) else 'the last lot date'}. In the first {days} days {nsold:,} pieces sold ({pct(nsold, new['kept'].sum()):.0f}%). "
                     f"<b>{fastn} designs are selling fast, {okn} are okay and {slown} have a slow start.</b> Top up the fast ones; hold the slow ones until they move.", "body")]
        items = []
        for _, r in P["new"].iterrows():
            st, col = ("Selling fast", "blue") if r["sold_pct"] >= 70 else ("Okay", "amber") if r["sold_pct"] >= 30 else ("Slow start", "red")
            items.append({"id": int(r["id"]), "title": title_of(r), "sub": f"{sub_of(r)} {DOT} {rs(r['rate'])}",
                          "line": f"<font color='{HEX[col]}'>{int(r['sold'])} of {int(r['kept'])} sold {DOT}<br/>{st}</font>"})
        story += _cards(items, photo, per_row=7)

    # ---- don't buy these
    story += [PageBreak(), _Section("Don't buy these", RED), Spacer(1, 4),
              _p("The range to skip, stock that is stuck, lots we sent back, and designs shops return.", "note")]
    slow = P["slow"]
    if slow:
        story += [_p(f"A. The slowest price band: {_e(band_label(slow['band']))}", "h2r"),
                  _p(f"It sold {slow['sold_pct']:.0f}% of what we kept against {slow['best_pct']:.0f}% for {_e(band_label(slow['best_band']))}, and holds "
                     f"{lakh(slow['value'])} of our stock. <b>Go easy on this band.</b> The designs with the most money left in it:", "body")]
        items = []
        for c in slow["cards"]:
            own = bool(c["vno"] and c["vno"] != c["code"])
            items.append({"id": c["id"], "title": c["vno"] if own else c["code"], "sub": f"{c['code'] if own else c['colour'] or '-'} {DOT} {rs(c['rate'])}",
                          "line": f"<font color='{HEX['red']}'>{c['stock']} pcs left, {c['idle']} days idle</font>"})
        story += _cards(items, photo)
    period = f"no sale for {stuck_opts['idle']}+ days"
    if stuck_opts.get("from") or stuck_opts.get("to"):
        period += f", last arrival {stuck_opts.get('from') or '...'} to {stuck_opts.get('to') or 'today'}"
    story.append(_p(f"{'B' if slow else 'A'}. Stuck in our godown now: ask {_e(short) if short else 'the vendor'} to exchange", "h2r"))
    if len(stuck):
        cg = stuck[stuck["colour_group"] != ""]["colour_group"].value_counts().head(3).index.tolist()
        most = f" Most are {', '.join(c.lower() for c in cg[:-1])} or {cg[-1].lower()}." if len(cg) >= 2 else ""
        story.append(_p(f"{len(stuck):,} designs with {inv.STUCK_MIN_LEFT}+ pieces left and {_e(period)}: <b>{stuck_pcs:,} pieces, about {lakh(stuck_val)}</b> "
                        f"at purchase rate. Don't re-order these. Ask the vendor to swap them for fast sellers before you place the new order.{_e(most)}", "body"))
        s30 = stuck.head(30)
        rows = []
        for _, r in s30.iterrows():
            s60 = DASH if pd.isna(r["s60"]) else f"{int(r['s60']):,}"
            rows.append([_design_cell(r), rs(r["rate"]), f"{int(r['bought']):,}", f"{int(r['sold']):,}", f"{int(r['s30']):,}", s60,
                         _p(f"<font color='{HEX['red']}'><b>{int(r['left'])}</b></font>", "cellr"), rs_k(r["value"]), f"{int(r['age'])}"])
        story.append(_table(["Design", "Rate", "Bought", "Sold", "Sold, last 30 days", "Sold, last 60 days", "Left", "Value", "Days since bought"], rows,
                            [0.22, 0.09, 0.08, 0.07, 0.12, 0.12, 0.07, 0.09, 0.14], photo, [int(i) for i in s30["id"]]))
        if len(stuck) > 30:
            story.append(_p(f"Top 30 of {len(stuck):,} stuck designs (by pieces left) shown; the full list is on the dashboard.", "note"))
    else:
        story.append(_p("Nothing is stuck for this period.", "body"))
    sent = P["sent"]
    story.append(_p(f"{'C' if slow else 'B'}. Other lots we had to send back", "h2r"))
    if len(sent):
        story.append(_p("These designs had big parts of the lot returned to the vendor. <b>Don't take these designs or this look again.</b>", "body"))
        rows = [[_design_cell(r), rs(r["rate"]), f"{int(r['bought']):,}", _p(f"<font color='{HEX['red']}'><b>{int(r['pr'])}</b></font>", "cellr"),
                 f"{pct(r['pr'], r['bought']):.0f}%", f"{int(r['sold']):,}"] for _, r in sent.iterrows()]
        story.append(_table(["Design", "Rate", "Bought", "Sent back", "Share", "Sold"], rows, [0.30, 0.13, 0.13, 0.16, 0.13, 0.15], photo, [int(i) for i in sent["id"]]))
    else:
        story.append(_p("No design had 30% or more of the lot sent back.", "note"))
    sb = P["shop_back"]
    story.append(_p(f"{'D' if slow else 'C'}. They sell, but shops return them", "h2a"))
    if len(sb):
        story.append(_p("Good sales, but too many come back from shops. <b>Buy only with an exchange promise from the vendor.</b>", "body"))
        story += _cards([{"id": int(r["id"]), "title": title_of(r), "sub": f"{sub_of(r)} {DOT} {rs(r['rate'])}",
                          "line": f"<font color='{HEX['amber']}'>{int(r['sr'])} of {int(r['sl'])} came back</font>"} for _, r in sb.iterrows()], photo)
    else:
        story.append(_p("No design with 50+ sales had 15% or more come back from shops.", "note"))

    # ---- what sells
    half = (BODY_W - 14) / 2
    story += [PageBreak(), _p("What sells: price, product, colour, series", "sec"),
              _p('"Speed" is how many pieces a typical design in the group sells a month. "Back" is the share of pieces sent back to the vendor or '
                 f"returned by shops ({_c('red 25%+', 'red')}, {_c('amber 13%+', 'amber')}).", "note")]
    price = _mix_rows(d, "band", order=inv.BAND_ORDER, labeler=band_label)
    outfit = _mix_rows(d, "outfit")
    colour = _mix_rows(d[d["colour_group"] != ""], "colour_group")
    ser = d.groupby("series").filter(lambda g: len(g) >= 3 and g["bought"].sum() >= 100)
    ser_rows = _mix_rows(ser, "series")
    ser_rows = ser_rows[:10] + [r for r in ser_rows[-3:] if r not in ser_rows[:10]]
    lcol = _mix_table("By price", price, half, "Price") + [Spacer(1, 6)] + _mix_table("By product", outfit, half, "Product")
    rcol = _mix_table("By colour", colour, half, "Colour")
    story += [_plain([lcol, "", rcol], [half, 14, half]), Spacer(1, 10)]
    fastp = sorted(price, key=lambda r: -r["speed"])
    fastc = sorted(colour, key=lambda r: -r["speed"])
    says = []
    if fastp:
        says.append(f"{_e(fastp[0]['label'])} sells fastest ({fastp[0]['speed']:.0f}/mo).")
    if len(fastc) >= 2:
        says.append(f"{_e(fastc[0]['label'])} and {_e(fastc[1]['label'])} sell fastest; {_e(fastc[-1]['label'])} is the slowest colour.")
    if len(ser_rows) >= 2:
        says.append(f"{_e(ser_rows[0]['label'])} is the best series and {_e(ser_rows[-1]['label'])} the weakest.")
    how = _box([_p("<b>How to read:</b> \"Speed\" is how many pieces a typical design in that group sells a month. \"Back\" is the share of pieces "
                   "sent back to the vendor or returned by shops.", "box"), Spacer(1, 4), _p("<b>What it says:</b> " + " ".join(says), "box")], half)
    if ser_rows:
        story.append(_plain([_mix_table("By series (best 10 and slowest 3)", ser_rows, half, "Series"), "", how], [half, 14, half]))
    else:
        story.append(how)

    # ---- who buys
    if shops:
        rows_s = inv.shops_table(shops) or []
        story += [Spacer(1, 12), _p(f"Who buys {_e(short) + ' ' if short else ''}designs from us", "sec"), _p("The shops that bought the most of these designs this year, by pieces.", "note")]
        rows = [[_p(_e(x["shop"]).upper(), "cell"), f"{x['pcs']:,}", rs_k(x["value"]), f"{x['designs']:,}", x["last_bought"],
                 _p(_c(f"{x['returned']:,}", "red") if x["returned"] >= max(100, 0.3 * x["pcs"]) else f"{x['returned']:,}", "cellr")] for x in rows_s[:12]]
        story.append(_table(["Shop", "Pieces", "Value", "Designs", "Last bought", "Returned"], rows, [0.36, 0.11, 0.14, 0.11, 0.15, 0.13]))

    # ---- design scorecard: how every design in stock is doing, least sold first, best sellers
    sc = _score(left)
    sl = sc["left"]
    if len(sl):
        total_v = float(sl["value"].sum()) or 1.0
        rows = []
        for key, name, hint in TAG_NAMES:
            part = sl[[key in t for t in sl["_tags"]]]
            rows.append([_p(f"<b>{name}</b><br/><font size=7.2 color='{HEX['muted']}'>{hint}</font>"), f"{len(part):,}", f"{int(part['left'].sum()):,}",
                         rs_k(part["value"].sum()), f"{part['value'].sum() / total_v * 100:.0f}%"])
        rest = sl[[not t for t in sl["_tags"]]]
        rows.append([_p(f"<b>Slow, but not stuck</b><br/><font size=7.2 color='{HEX['muted']}'>none of the above</font>"), f"{len(rest):,}",
                     f"{int(rest['left'].sum()):,}", rs_k(rest["value"].sum()), f"{rest['value'].sum() / total_v * 100:.0f}%"])
        story += [PageBreak(), _Section("Design scorecard", NAVY), Spacer(1, 4),
                  _p("How each design in stock is doing. A design can sit in more than one row (for example 0% sold and piling up), so the rows add up to more "
                     "than the stock. Sold of had = pieces sold out of the pieces we had to sell: 998 of 1,000 is a proven seller, 5 of 5 is too few to tell. "
                     "% of stock = the share of all pieces in stock that the design holds.", "note"),
                  _table(["How it is doing", "Designs", "Pieces left", "Stock value", "Share of value"], rows, [0.46, 0.12, 0.14, 0.14, 0.14])]

        def score_rows(part: pd.DataFrame) -> list:
            return [[_design_cell(r), f"{int(r['sold']):,} of {int(r['kept']):,}", f"{r['sold_pct']:.0f}%", f"{int(r['s30']):,}", f"{int(r['left']):,}",
                     f"{r['left'] / stock_pcs * 100:.1f}%", rs_k(r["value"]), f"{int(r['idle'])}", f"{int(r['age'])}"] for _, r in part.iterrows()]

        stock_pcs = float(sl["left"].sum()) or 1.0
        heads = ["Design", "Sold of had", "% sold", "Last 30 days", "Left", "% of stock", "Value", "No sale for (days)", "Lot age (days)"]
        wts = [0.22, 0.12, 0.08, 0.1, 0.08, 0.09, 0.09, 0.12, 0.10]
        w = sc["worst"]
        story += [_p("Least sold first", "h2r"),
                  _p(f"The {len(w)} lowest-% designs among the stuck stock: last lot over {inv.NEW_DAYS} days old, 2+ pieces left, and either under {inv.LOW_SOLD_PCT}% sold or "
                     f"no sale for {inv.IDLE_DAYS}+ days (new designs are left out: too early to judge). {len(sc['stuck']):,} designs are stuck in all, "
                     f"{int(sc['stuck']['left'].sum()):,} pieces, {rs_k(sc['stuck']['value'].sum())}. Lowest % first, then the most money tied up.", "note")]
        story.append(_table(heads, score_rows(w), wts, photo, [int(i) for i in w["id"]]) if len(w) else _p("No design in stock fits this.", "note"))
        b = sc["best"]
        story += [_p("Best sellers", "h2"), _p(f"The {len(b)} designs with the most pieces sold (at least {inv.REPEAT_MIN_SOLD} sold). Look at Left and No sale for: "
                                               "a best seller with stock and no recent sale has stopped selling.", "note")]
        story.append(_table(heads, score_rows(b), wts, photo, [int(i) for i in b["id"]]) if len(b) else _p("No design has sold enough yet.", "note"))

    # ---- movement: month by month, and by vendor
    pcs_chart, _val, _partial = inv._months_view(data.get("months"), filters)
    cats = pcs_chart["categories"]
    mv: list = []
    if cats:
        bo, so_ = (pcs_chart["series"][0]["values"], pcs_chart["series"][1]["values"])
        rows = [[c, f"{int(b):,}", f"{int(x):,}", _p(f"{b - x:+,.0f}", "cellr")] for c, b, x in zip(cats, bo, so_)]
        mv += [_p("Came in and went out, month by month", "h2"),
               _p("Pieces bought against pieces sold (after shop returns) in each month this year. Sold above bought means the stock is shrinking.", "note"),
               _table(["Month", "Bought", "Sold", "Stock change"], rows, [0.34, 0.22, 0.22, 0.22])]
    if len(set(d["vendor"])) > 1:
        sv = stuck.groupby("vendor")["value"].sum()
        g = d.groupby("vendor").agg(designs=("id", "count"), bought=("bought", "sum"), kept=("kept", "sum"), sold=("sold", "sum"), s30=("s30", "sum"),
                                    left=("left", "sum"), value=("value", "sum")).sort_values("sold", ascending=False).head(15)
        rows = [[_p(_e(v), "cell"), f"{int(r['designs']):,}", f"{int(r['bought']):,}", f"{int(r['sold']):,}", f"{pct(r['sold'], r['kept']):.0f}%",
                 f"{int(r['s30']):,}", f"{int(r['left']):,}", rs_k(r["value"]), _p(_c(rs_k(sv.get(v, 0)), "red") if sv.get(v, 0) > 0 else "-", "cellr")]
                for v, r in g.iterrows()]
        mv += [_p("Movement by vendor", "h2"), _p("Top 15 vendors by pieces sold: what came in, what sold, what is still here and how much of it is stuck.", "note"),
               _table(["Vendor", "Designs", "Bought", "Sold", "Sold %", "Sold, last 30 days", "In stock", "Stock value", "Stuck value"], rows,
                      [0.25, 0.08, 0.09, 0.08, 0.08, 0.11, 0.09, 0.11, 0.11])]
    if mv:
        story += [PageBreak(), _Section("Movement", NAVY), Spacer(1, 4)] + mv

    # ---- rules to remember
    advice = []
    if len(fastp) >= 2:
        advice.append(("Stay in the fast price bands", f"{_e(fastp[0]['label'])} is the fastest band at {fastp[0]['speed']:.0f} pieces a month. Be choosy at "
                       f"{_e(fastp[-1]['label'])}, which is the slowest."))
    if len(fastc) >= 2:
        advice.append(("Bright and dark colours", f"{_e(', '.join(r['label'] for r in fastc[:3]))} sell fastest. {_e(fastc[-1]['label'])} is the slowest colour; "
                       "keep light shades small."))
    if len(outfit) >= 2:
        advice.append((f"Back the {_e(outfit[0]['label'])}", f"{_e(outfit[0]['label'])} sells {outfit[0]['speed']:.0f}/mo against {outfit[-1]['speed']:.0f}/mo for "
                       f"{_e(outfit[-1]['label'])} ({outfit[-1]['back']:.0f}% back)."))
    if len(rep):
        advice.append(("Top up small", f"{len(rep):,} designs need about {int(rep['topup'].sum()):,} pcs in all. Second and third lots sell slower, so re-order "
                       "20-40 pieces, not a full lot."))
    if len(stuck):
        advice.append(("Exchange before ordering", f"{stuck_pcs:,} pieces ({lakh(stuck_val)}) are stuck. Use the stuck-stock list to ask for a swap before "
                       "placing the new order."))
    if len(new):
        advice.append(("Watch new lots for 3 weeks", f"Of {len(new):,} designs bought in the last 30 days, {int((new['sold_pct'] >= 70).sum()):,} are selling fast. Top up "
                       "only what moves in the first 3 weeks."))
    story += [PageBreak(), _p(f"Rules to remember{' at ' + _e(short) if short else ''}", "sec"), Spacer(1, 6)]
    if advice:
        bw = (BODY_W - 10) / 2
        cells = [_box([_p(f"{n}. {t}", "boxh"), _p(x, "box")], bw) for n, (t, x) in enumerate(advice, 1)]
        for i in range(0, len(cells), 2):
            pair = cells[i:i + 2] + [""] * (2 - len(cells[i:i + 2]))
            story += [_plain([pair[0], "", pair[1]], [bw, 10, bw]), Spacer(1, 8)]
    terms = " ".join(f"<b>{_e(r['title'])}:</b> {_e(r['text'])}" for r in inv.report_rules())
    story += [Spacer(1, 6), _p(f"<b>Terms.</b> {terms} Stock is as of {date_s} from the Easy Trade stock register. Data was only read from Easy Trade; "
                               "nothing was changed.", "tiny")]
    doc.build(story, canvasmaker=canvasmaker)
    return buf.getvalue()
