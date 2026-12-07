"""The Inventory report as a PDF to keep or send: what to buy, what to skip, for the filters picked on the page.

Same shape as the buying reports the team already uses: a one-page summary (title, figures, "in one minute"), then
the designs to buy (with photos), the re-order list, the designs not to buy (stuck, slow price band, returns), what
sells by price / outfit / colour / fabric, who buys, and the rules the numbers follow.
"""
from __future__ import annotations

import io
from datetime import datetime
from xml.sax.saxutils import escape

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (Flowable, Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from . import inventory as inv

NAVY = colors.HexColor("#1f2d4d")
INK = colors.HexColor("#1c2333")
MUTED = colors.HexColor("#6b7385")
LINE = colors.HexColor("#d5dae4")
SOFT = colors.HexColor("#f3f5f9")
GREEN = colors.HexColor("#1e7f4f")
RED = colors.HexColor("#b3261e")
AMBER = colors.HexColor("#a5640c")

W, H = A4
MARGIN = 16 * mm
BODY_W = W - 2 * MARGIN

_s = {
    "head": ParagraphStyle("head", fontName="Helvetica", fontSize=7.5, textColor=MUTED, leading=10),
    "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=19, textColor=NAVY, leading=23, spaceAfter=4),
    "lead": ParagraphStyle("lead", fontName="Helvetica", fontSize=9.5, textColor=INK, leading=13.5),
    "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=13.5, textColor=NAVY, leading=17, spaceBefore=10, spaceAfter=2),
    "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10.5, textColor=NAVY, leading=13, spaceBefore=6, spaceAfter=2),
    "note": ParagraphStyle("note", fontName="Helvetica", fontSize=7.5, textColor=MUTED, leading=10, spaceAfter=4),
    "bullet": ParagraphStyle("bullet", fontName="Helvetica", fontSize=8.8, textColor=INK, leading=12.5, leftIndent=8,
                             bulletIndent=0, spaceAfter=2.5),
    "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=7.8, textColor=INK, leading=9.6),
    "cellb": ParagraphStyle("cellb", fontName="Helvetica-Bold", fontSize=7.8, textColor=INK, leading=9.6),
    "th": ParagraphStyle("th", fontName="Helvetica-Bold", fontSize=7.4, textColor=colors.white, leading=9),
    "kpi": ParagraphStyle("kpi", fontName="Helvetica-Bold", fontSize=15, textColor=NAVY, leading=18, alignment=TA_CENTER),
    "kpil": ParagraphStyle("kpil", fontName="Helvetica", fontSize=6.8, textColor=MUTED, leading=8.5, alignment=TA_CENTER),
    "card": ParagraphStyle("card", fontName="Helvetica-Bold", fontSize=6.6, textColor=INK, leading=8, alignment=TA_CENTER),
    "cards": ParagraphStyle("cards", fontName="Helvetica", fontSize=6.2, textColor=MUTED, leading=7.6, alignment=TA_CENTER),
    "box": ParagraphStyle("box", fontName="Helvetica", fontSize=8, textColor=INK, leading=10.5),
    "boxh": ParagraphStyle("boxh", fontName="Helvetica-Bold", fontSize=8.6, textColor=NAVY, leading=11, spaceAfter=2),
}


def _p(text, style="cell"):
    return Paragraph(text, _s[style])


def _e(v) -> str:
    return escape(str(v if v is not None else ""))


def _rs(v: float) -> str:
    return f"Rs {float(v or 0):,.0f}"


def _lakh(v: float) -> str:
    v = float(v or 0)
    return f"Rs {v / 1e7:,.2f} crore" if abs(v) >= 1e7 else f"Rs {v / 1e5:,.2f} lakh"


def _pct(a, b) -> float:
    return float(a) / float(b) * 100 if b else 0.0


class _NoPhoto(Flowable):
    def __init__(self, w, h):
        super().__init__()
        self.width, self.height = w, h

    def draw(self):
        c = self.canv
        c.setFillColor(SOFT)
        c.setStrokeColor(LINE)
        c.rect(0, 0, self.width, self.height, fill=1, stroke=1)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 6.5)
        c.drawCentredString(self.width / 2, self.height / 2 - 2, "no photo")


def _photo(photo_bytes, w, h):
    if not photo_bytes:
        return _NoPhoto(w, h)
    try:
        img = ImageReader(io.BytesIO(photo_bytes))
        iw, ih = img.getSize()
        scale = min(w / iw, h / ih)
        return Image(io.BytesIO(photo_bytes), width=iw * scale, height=ih * scale)
    except Exception:  # noqa: BLE001 - a broken picture must not break the report
        return _NoPhoto(w, h)


def _cards(items: list[dict], photo, per_row: int = 5):
    """Photo cards in a grid: photo, design, colour and rate, the selling line, shops."""
    if not items:
        return []
    cw = BODY_W / per_row
    ph_w, ph_h = cw - 10, 30 * mm
    cells = []
    for it in items:
        cells.append([_photo(photo(it["id"]), ph_w, ph_h), Spacer(1, 2), _p(_e(it["title"]), "card"),
                      _p(_e(it["sub"]), "cards"), _p(it["line"], "cards"), _p(_e(it.get("foot", "")), "cards")])
    rows = [cells[i:i + per_row] for i in range(0, len(cells), per_row)]
    rows[-1] = rows[-1] + [""] * (per_row - len(rows[-1]))
    t = Table(rows, colWidths=[cw] * per_row)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return [t]


def _table(header: list[str], rows: list[list], widths: list[float], num_from: int = 1, tones: dict | None = None):
    data = [[_p(_e(h), "th") for h in header]]
    for r in rows:
        data.append([c if isinstance(c, Paragraph) else _p(_e(c), "cell") for c in r])
    t = Table(data, colWidths=[w * BODY_W for w in widths], repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE), ("BOX", (0, 0), (-1, -1), 0.4, LINE),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
             ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fafbfd")])]
    t.setStyle(TableStyle(style))
    return t


def _design_cell(r) -> Paragraph:
    sub = " · ".join(x for x in [r["colour"], f"vendor no. {r['desc']}" if r["desc"] and r["desc"] != r["code"] else ""] if x)
    return _p(f"<b>{_e(r['code'])}</b><br/><font size=6.3 color='#6b7385'>{_e(sub)}</font>")


def _tone(v: float, good: float, bad: float, higher_is_good=True) -> Paragraph:
    if higher_is_good:
        col = "#1e7f4f" if v >= good else ("#b3261e" if v < bad else "#a5640c")
    else:
        col = "#1e7f4f" if v <= good else ("#b3261e" if v >= bad else "#a5640c")
    return _p(f"<font color='{col}'><b>{v:.0f}%</b></font>")


def scope_name(filters: dict) -> str:
    vend = filters.get("vendor") or []
    if len(vend) == 1:
        name = vend[0]
    elif vend:
        name = f"{len(vend)} vendors"
    else:
        name = "All vendors"
    extra = [", ".join(filters[k]) for k in ("month", "outfit", "fabric", "dept", "band") if filters.get(k)]
    return name + (f" ({'; '.join(extra)})" if extra else "")


def build_pdf(data: dict, filters: dict, stuck_opts: dict, photo, shops: list[dict] | None, read_at: datetime | None) -> bytes:
    d_all: pd.DataFrame = data["designs"]
    d = inv.apply_filters(d_all, filters)
    today: pd.Timestamp = data["today"]
    scope = scope_name(filters)
    date_s = today.strftime("%d %B %Y")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=14 * mm, bottomMargin=16 * mm,
                            title=f"{scope} - inventory report", author="Flo-Wing")

    def footer(c, _doc):
        c.saveState()
        c.setStrokeColor(LINE)
        c.line(MARGIN, 12 * mm, W - MARGIN, 12 * mm)
        c.setFont("Helvetica", 6.8)
        c.setFillColor(MUTED)
        c.drawString(MARGIN, 8.5 * mm, f"{scope} inventory report  ·  Flo-Wing  ·  {date_s}"[:150])
        c.drawRightString(W - MARGIN, 8.5 * mm, f"page {c.getPageNumber()}")
        c.restoreState()

    story = [_p(f"Inventory report · Flo-Wing · {date_s}", "head"), Spacer(1, 3),
             _p(f"{_e(scope)}: what to buy, what to skip", "title")]
    if d.empty:
        story.append(_p("Nothing matches the filters picked on the page.", "lead"))
        doc.build(story, onFirstPage=footer, onLaterPages=footer)
        return buf.getvalue()

    kept, sold, bought = float(d["kept"].sum()), float(d["sold"].sum()), float(d["bought"].sum())
    sold_pct = _pct(sold, kept)
    back_pct = _pct(d["pr"].sum(), bought)
    shop_ret = _pct(d["sr"].sum(), d["sl"].sum())
    left = d[d["left"] > 0]
    rep = inv.repeat_list(d)
    stuck = inv.stuck_list(d, stuck_opts["idle"], stuck_opts.get("from_ts"), stuck_opts.get("to_ts"))
    ret = inv.returns_list(d)
    fam = inv.families(d, 10)
    samples = int(((d["bought"] > 0) & (d["bought"] <= 2)).sum())

    best = rep.head(3)["code"].tolist() or d.sort_values("sold", ascending=False).head(3)["code"].tolist()
    lead = (f"{_e(scope)} sold {sold_pct:.0f} of every 100 pieces we kept, and {back_pct:.0f}% of the lot went back to the "
            f"vendor. ")
    if best:
        lead += f"The money-makers are <b>{', '.join(_e(b) for b in best)}</b> - re-order those. "
    last_in = d["lpu"].max()
    if pd.notna(last_in):
        lead += f"The last lot came in on {last_in.strftime('%d %b')}. "
    if len(stuck):
        lead += (f"Ask for an exchange of the <b>{int(stuck['left'].sum()):,} stuck pieces ({_rs(stuck['value'].sum())})</b> "
                 f"before the next order.")
    story += [_p(lead, "lead"), Spacer(1, 8)]

    kp = [(_lakh(d["puv"].sum()), "bought this year"), (f"{int(bought):,}", "pieces bought (incl. opening stock)"),
          (f"{sold_pct:.0f}%", "of kept pieces sold"), (f"{back_pct:.1f}%", "sent back to vendor"),
          (f"{shop_ret:.1f}%", "returned by shops"), (f"{int(left['left'].sum()):,}", f"pieces in stock ({_lakh(left['value'].sum())})")]
    kt = Table([[_p(v, "kpi") for v, _l in kp], [_p(_e(l), "kpil") for _v, l in kp]], colWidths=[BODY_W / 6] * 6)
    kt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SOFT), ("BOX", (0, 0), (-1, -1), 0.5, LINE),
                            ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.white), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("TOPPADDING", (0, 0), (-1, 0), 8), ("BOTTOMPADDING", (0, -1), (-1, -1), 7)]))
    story += [kt, Spacer(1, 6), _p("In one minute", "h1")]

    bullets = []
    if len(fam):
        top_f = fam.head(3)
        bullets.append(f"<b>Buy:</b> {', '.join(_e(i) for i in top_f.index)}. These design families sold "
                       f"{int(top_f['sold'].sum()):,} pieces, {top_f['sold_pct'].min():.0f}-{top_f['sold_pct'].max():.0f}% of what we kept.")
    if len(rep):
        r5 = rep.head(5)
        bullets.append(f"<b>Re-order now:</b> {', '.join(_e(c) for c in r5['code'])} - selling "
                       f"{r5['speed'].min():.0f}-{r5['speed'].max():.0f} pieces a month with little left. "
                       f"{len(rep):,} designs in all need about {int(rep['topup'].sum()):,} pcs (see the re-order list).")
    bands = d.groupby("band").agg(kept=("kept", "sum"), sold=("sold", "sum"), left=("left", "sum"), value=("value", "sum"),
                                  speed=("speed", "mean"))
    bands = bands[bands["kept"] >= 30]
    slow = None
    if len(bands) >= 2:
        bands["pct"] = bands["sold"] / bands["kept"] * 100
        slow = bands.sort_values("pct").index[0]
        fast = bands.sort_values("pct", ascending=False).index[0]
        b, f = bands.loc[slow], bands.loc[fast]
        bullets.append(f"<b>Go easy:</b> the Rs {_e(slow)} band. It sold {b['pct']:.0f}% of what we kept against {f['pct']:.0f}% "
                       f"for Rs {_e(fast)}, and holds {_rs(b['value'])} of our stock.")
    if len(stuck):
        bullets.append(f"<b>Exchange first:</b> {len(stuck):,} designs ({int(stuck['left'].sum()):,} pieces, {_rs(stuck['value'].sum())}) "
                       f"have had no sale for {stuck_opts['idle']}+ days. Ask for a swap before ordering.")
    if len(ret):
        bullets.append(f"<b>Watch returns:</b> {len(ret):,} designs had a fifth or more of the lot come back. "
                       f"Take these only with an exchange promise.")
    if samples:
        bullets.append(f"<b>Note:</b> {samples:,} designs were only 1-2 piece samples; they are left out of the re-order list.")
    story += [Paragraph(b, _s["bullet"], bulletText="•") for b in bullets]
    first = d["first_in"].min()
    when = read_at.strftime("%d %b %Y %H:%M") if read_at else date_s
    since = f" in stock or bought from {first.strftime('%d %b %Y')}" if pd.notna(first) else ""
    story.append(_p(f"Covers {len(d):,} designs{since} to {date_s}. Source: Easy Trade stock ledger, read on {when}. "
                    f"Photos from the Easy Trade design master. Rates are purchase rates.", "note"))

    # ---- buy these
    story += [PageBreak(), _p("Buy these", "h1"),
              _p("Design families (one design in its colours) that sold out or nearly. The photo is the best-selling colour.", "note")]
    fam_items = []
    for key, g in fam.iterrows():
        m = d[d["family"] == key].sort_values("sold", ascending=False)
        r = m.iloc[0]
        line = (f"<font color='#1e7f4f'><b>sold out, {int(g['sold'])} pcs</b></font>" if g["left"] == 0
                else f"<font color='#1e7f4f'><b>{int(g['sold'])} of {int(m['kept'].sum())} sold</b></font>")
        fam_items.append({"id": int(r["id"]), "title": key, "sub": f"{int(g['colours'])} colours · {_rs(r['rate'])}",
                          "line": line, "foot": f"{int(g['shops'])} shops"})
    story += _cards(fam_items, photo) or [_p("No design family sold well enough yet.", "note")]
    singles = rep[~rep["family"].isin(fam.index)].head(10)
    if len(singles):
        story += [_p("Proven single designs to repeat", "h2")]
        items = [{"id": int(r["id"]), "title": r["code"], "sub": f"{r['colour'] or '-'} · {_rs(r['rate'])}",
                  "line": (f"<font color='#1e7f4f'><b>{'sold out' if r['left'] == 0 else str(int(r['left'])) + ' left'}, "
                           f"{int(r['sold'])} sold</b></font>"),
                  "foot": f"{int(r['shops'])} shops"} for _, r in singles.iterrows()]
        story += _cards(items, photo)

    # ---- re-order list
    story += [_p("Re-order list", "h1"),
              _p('Selling, with little or no stock left. "Top up about" = two months of that design\'s own speed minus stock in '
                 "hand, rounded to 10 and capped at what we kept last time. A starting point, not a fixed order.", "note")]
    if len(rep):
        rows = [[_design_cell(r), _rs(r["rate"]), f"{int(r['sold']):,}", f"{r['speed']:.0f}/mo", f"{int(r['s90']):,}",
                 f"{int(r['shops'])}", f"{int(r['left'])}", _p(f"<b>{int(r['topup'])} pcs</b>")] for _, r in rep.head(30).iterrows()]
        story.append(_table(["Design", "Rate", "Sold total", "Speed", "Sold last 90 days", "Shops", "In stock", "Top up about"],
                            rows, [0.27, 0.1, 0.09, 0.09, 0.13, 0.08, 0.09, 0.15]))
        if len(rep) > 30:
            story.append(_p(f"Top 30 of {len(rep):,} designs shown; the full list is on the dashboard.", "note"))
    else:
        story.append(_p("Nothing to re-order: no design is selling fast with little left.", "note"))

    # ---- don't buy these
    story += [PageBreak(), _p("Don't buy these", "h1")]
    if slow is not None:
        sb = stuck[stuck["band"] == slow].head(5)
        if not len(sb):
            sb = d[(d["band"] == slow) & (d["left"] > 0)].sort_values("value", ascending=False).head(5)
        story += [_p(f"A. The slowest price band: Rs {_e(slow)}", "h2"),
                  _p("Its designs sell the least of what we keep. Biggest money left in them:", "note")]
        story += _cards([{"id": int(r["id"]), "title": r["code"], "sub": f"{r['colour'] or '-'} · {_rs(r['rate'])}",
                          "line": f"<font color='#b3261e'><b>{int(r['left'])} pcs left, {int(r['idle'])} days idle</b></font>",
                          "foot": f"{_rs(r['value'])} stuck"} for _, r in sb.iterrows()], photo)
    period = f"no sale for {stuck_opts['idle']}+ days"
    if stuck_opts.get("from") or stuck_opts.get("to"):
        period += f", last arrival {stuck_opts.get('from') or '...'} to {stuck_opts.get('to') or 'today'}"
    story += [_p(f"B. Stuck stock ({period})", "h2"),
              _p(f"{inv.STUCK_MIN_LEFT} or more pieces left and {period}. Ask the vendor to exchange these before the next order.", "note")]
    if len(stuck):
        rows = [[_design_cell(r), _rs(r["rate"]), f"{int(r['bought']):,}", f"{int(r['sold']):,}", _tone(r["sold_pct"], 70, 40),
                 f"{int(r['left'])}", _rs(r["value"]), f"{int(r['idle'])} days"] for _, r in stuck.head(40).iterrows()]
        story.append(_table(["Design", "Rate", "Bought", "Sold", "Sold %", "Left", "Value stuck", "Idle since last sale"],
                            rows, [0.27, 0.1, 0.08, 0.08, 0.08, 0.08, 0.15, 0.16]))
        if len(stuck) > 40:
            story.append(_p(f"Top 40 of {len(stuck):,} stuck designs (by money stuck) shown.", "note"))
    else:
        story.append(_p("Nothing is stuck for this period.", "note"))
    story += [_p("C. Designs that come back", "h2"),
              _p(f"{inv.RETURN_PCT:.0f}% or more of the lot came back (sent back to the vendor + returned by shops).", "note")]
    if len(ret):
        rows = [[_design_cell(r), f"{int(r['bought']):,}", f"{int(r['pr']):,}", f"{int(r['sr']):,}",
                 _tone(r["back_pct"], 10, 20, higher_is_good=False), f"{int(r['shops'])}"] for _, r in ret.head(25).iterrows()]
        story.append(_table(["Design", "Bought", "Sent back to vendor", "Returned by shops", "Total back", "Shops"],
                            rows, [0.34, 0.11, 0.17, 0.16, 0.11, 0.11]))
    else:
        story.append(_p("No design had a fifth or more of the lot come back.", "note"))

    # ---- what sells
    story += [PageBreak(), _p("What sells: price, outfit, colour, fabric", "h1"),
              _p('"Speed" is how many pieces a typical design in the group sells a month. "Back" is the share of the lot sent '
                 "back to the vendor or returned by shops.", "note")]

    def mix(col, label, order=None, top=None, data=None):
        x = data if data is not None else d
        g = x.groupby(col).agg(designs=("id", "count"), bought=("bought", "sum"), kept=("kept", "sum"), sold=("sold", "sum"),
                               speed=("speed", "mean"), back=("pr", "sum"), ret=("sr", "sum"), left=("left", "sum"))
        g = g.loc[[o for o in order if o in g.index]] if order else g.sort_values("speed", ascending=False)
        if top:
            g = g.head(top)
        rows = [[str(k), f"{int(r['designs']):,}", f"{int(r['bought']):,}", f"{int(r['sold']):,}",
                 _tone(_pct(r["sold"], r["kept"]), 70, 50), f"{r['speed']:.0f}/mo",
                 _tone(min(100.0, _pct(r["back"] + r["ret"], r["bought"])), 10, 20, higher_is_good=False), f"{int(r['left']):,}"]
                for k, r in g.iterrows()]
        return [_p(label, "h2"), _table([label.replace("By ", "").capitalize(), "Designs", "Bought", "Sold", "Sold %", "Speed",
                                         "Back", "In stock"], rows, [0.28, 0.1, 0.11, 0.11, 0.1, 0.1, 0.1, 0.1])]

    story += mix("band", "By price", order=inv.BAND_ORDER)
    story += mix("outfit", "By outfit")
    story += mix("colour_group", "By colour", data=d[d["colour_group"] != ""])
    known = d[d["fabric"] != inv.NO_FABRIC]
    if len(known) >= 5:
        story += mix("fabric", "By fabric", data=known)
        story.append(_p(f"Fabric is known for {len(known):,} of {len(d):,} designs (from the purchase sheet and design names).", "note"))

    # ---- who buys
    if shops:
        story += [_p("Who buys", "h1"), _p("The shops that bought the most of these designs this year.", "note")]
        rows = []
        for s in shops[:15]:
            lb = str(s.get("last_bought") or "").strip()
            try:
                lb = datetime.strptime(lb, "%Y%m%d").strftime("%d %b %Y")
            except ValueError:
                pass
            rows.append([_p(f"<b>{_e(inv.clean_vendor(s.get('shop', '')))}</b>"), f"{int(float(s.get('pcs') or 0)):,}",
                         _rs(s.get("value") or 0), f"{int(float(s.get('designs') or 0)):,}", lb, f"{int(float(s.get('returned') or 0)):,}"])
        story.append(_table(["Shop", "Pieces", "Value", "Designs", "Last bought", "Returned"], rows,
                            [0.36, 0.11, 0.15, 0.11, 0.15, 0.12]))

    # ---- rules
    rules = [
        ("Sold %", "Pieces sold (sales minus shop returns) out of the pieces we kept (opening stock + purchases - sent back)."),
        ("Speed", "Pieces sold a month over the last 90 days, or since the design came in if that is shorter (at least a month)."),
        ("Re-order", f"Sold {inv.REPEAT_MIN_SOLD}+ pieces, {inv.REPEAT_MIN_PCT:.0f}%+ of what we kept, {inv.REPEAT_MIN_S30}+ in the "
                     "last 30 days, and short of two months' stock."),
        ("Stuck", f"{inv.STUCK_MIN_LEFT}+ pieces left and no sale for the chosen period (never sold: counted from when it came in)."),
        ("Returns", f"Designs with {inv.RETURN_PCT:.0f}%+ of the lot back from shops or sent back to the vendor need an exchange promise."),
        ("Value", "Stock is valued at the purchase rate in Easy Trade, not the selling price."),
    ]
    cells = [[_p(_e(t), "boxh"), _p(_e(x), "box")] for t, x in rules]
    grid = [[cells[i], cells[i + 1], cells[i + 2]] for i in (0, 3)]
    rt = Table(grid, colWidths=[BODY_W / 3] * 3)
    rt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SOFT), ("BOX", (0, 0), (-1, -1), 0.5, LINE),
                            ("INNERGRID", (0, 0), (-1, -1), 3, colors.white), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story += [Spacer(1, 6), KeepTogether([_p("Rules to remember", "h1"), rt]),
              _p("Terms: numbers cover this financial year's stock ledger in Easy Trade (opening stock on 1 April 2026 onwards). "
                 "Live: the dashboard reads Easy Trade every half hour in working hours.", "note")]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def report_photo_ids(data: dict, filters: dict, stuck_opts: dict) -> list[int]:
    """The designs whose photos the PDF shows (fetched before it is built, 10 per call)."""
    d = inv.apply_filters(data["designs"], filters)
    if d.empty:
        return []
    ids = []
    fam = inv.families(d, 10)
    for key in fam.index:
        ids.append(int(d[d["family"] == key].sort_values("sold", ascending=False).iloc[0]["id"]))
    rep = inv.repeat_list(d)
    ids += [int(i) for i in rep[~rep["family"].isin(fam.index)].head(10)["id"]]
    stuck = inv.stuck_list(d, stuck_opts["idle"], stuck_opts.get("from_ts"), stuck_opts.get("to_ts"))
    bands = d.groupby("band").agg(kept=("kept", "sum"), sold=("sold", "sum"))
    bands = bands[bands["kept"] >= 30]
    if len(bands) >= 2:
        slow = (bands["sold"] / bands["kept"]).sort_values().index[0]
        sb = stuck[stuck["band"] == slow].head(5)
        if not len(sb):
            sb = d[(d["band"] == slow) & (d["left"] > 0)].sort_values("value", ascending=False).head(5)
        ids += [int(i) for i in sb["id"]]
    return list(dict.fromkeys(ids))
