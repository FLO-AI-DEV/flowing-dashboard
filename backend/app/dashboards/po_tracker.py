"""Merchandiser PO tracker: the "PO Tracker (Easy Trade)" tab of the "Order Status (2026-2027)" workbook.

One row per PO line, filled from Easy Trade (order, delivery date, received qty, status). The page has two views:

- Operations - what to chase today: what is pending, what is past its delivery date, what lands this week, and the
  exceptions (rate 0, billed at another rate). Lines closed in Easy Trade are finished and are left out of this page entirely.
- Management - what to decide: a vendor scorecard, the month trend, what lands in which month (the season view) and
  the material mix (department, fabric, pattern).

Quantities are recomputed here from the raw columns, so a broken sheet formula never changes a total.
"""
from __future__ import annotations

import pandas as pd

from ..core import month_label, month_sort_key, norm_key, parse_dates, today_ist
from ..tables import kpi, notice, table

TAB = "PO Tracker (Easy Trade)"
LAST_COL = "AG"
NEEDED = {"PONO", "VENDORNAME", "ORDERQTY"}
SAMPLE_ROWS = 100          # fewer lines than this means the tab still holds only the sample rows
SOON_DAYS = 7              # "due soon" window
AGE_BUCKETS = [(1, 7, "1-7 days"), (8, 15, "8-15 days"), (16, 30, "16-30 days"), (31, 10 ** 6, "over 30 days")]
COLS = {"order": ("POORDERDATE",), "po": ("PONO",), "delivery": ("DELIVERYDATE",), "received": ("ACTUALRECEIVEDDATESTOCKENTRY", "ACTUALRECEIVEDDATE"),
        "vendor": ("VENDORNAME",), "city": ("CITY",), "item": ("ITEMDESCRIPTION",), "category": ("CATEGORY",), "sdno": ("SUPPLIERDNO",),
        "design": ("DESIGNNO",), "qty": ("ORDERQTY",), "rate": ("PORATE",), "arate": ("PURCHASERATEACTUALRATE",), "recv": ("RECEIVEDQTY",),
        "dept": ("DEPARTMENT",), "fabric": ("FABRIC",), "pattern": ("PATTERN",), "status": ("EASYTRADELINESTATUS",), "line": ("EASYTRADELINEID",)}


def _n(s):
    return pd.to_numeric(s.astype(str).str.replace(r"[^\d.\-]", "", regex=True), errors="coerce").fillna(0.0)


def _short(v: str) -> str:
    """Vendor name without the bracketed city / MSME tail, so tables and bars stay readable."""
    return str(v).split("(")[0].strip().title() or str(v)


def parse_tracker(grid: list[list], today=None) -> dict:
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    issues = []
    hi = next((i for i, r in enumerate(grid[:10]) if NEEDED <= {norm_key(c) for c in r}), None)
    if hi is None:
        return {"lines": pd.DataFrame(), "issues": [notice("The PO Tracker tab has no heading row with PO NO, VENDOR NAME and ORDER QTY.", "warning")]}
    head = [norm_key(c) for c in grid[hi]]
    ix = {k: next((head.index(n) for n in names if n in head), None) for k, names in COLS.items()}
    rows = []
    for r in grid[hi + 1:]:
        g = lambda k: (str(r[ix[k]]).strip() if ix[k] is not None and ix[k] < len(r) and r[ix[k]] is not None else "")
        if not g("po") or not g("vendor"):
            continue
        rows.append({k: g(k) for k in ix})
    if not rows:
        return {"lines": pd.DataFrame(), "issues": issues}
    d = pd.DataFrame(rows)
    for k in ("order", "delivery", "received"):
        d[k] = parse_dates(d[k]).dt.normalize()
    blank_rate = d["arate"].str.strip() == ""
    for k in ("qty", "rate", "recv"):
        d[k] = _n(d[k])
    d["arate"] = _n(d["arate"]).mask(blank_rate)
    for k, blank in (("city", "(no city)"), ("dept", "(no department)"), ("fabric", "(no fabric)"), ("pattern", "(no pattern)"), ("category", "(no category)")):
        d[k] = d[k].str.strip().str.title().replace("", blank)
    d["vendor"] = d["vendor"].str.replace(r"\s+", " ", regex=True).str.strip()
    d["short"] = d["vendor"].map(_short)
    d["closed"] = d["status"].str.strip().str.lower().str.startswith("closed")
    d["pending"] = (d["qty"] - d["recv"]).clip(lower=0).where(~d["closed"], 0.0)
    d["order_amt"] = d["qty"] * d["rate"]
    d["recv_amt"] = d["recv"] * d["arate"].fillna(d["rate"])
    d["pending_amt"] = d["pending"] * d["rate"]
    d["open"] = d["pending"] > 0
    d["late"] = (today - d["delivery"]).dt.days.where(d["open"]).fillna(0).clip(lower=0).astype(int)
    d["overdue"] = d["open"] & d["delivery"].notna() & (d["delivery"] < today)
    d["due_in"] = (d["delivery"] - today).dt.days.where(d["open"])
    d["due_soon"] = d["due_in"].between(0, SOON_DAYS)
    d["lead"] = (d["delivery"] - d["order"]).dt.days
    d["omonth"] = month_label(d["order"])
    d["dmonth"] = month_label(d["delivery"])
    d["rate0"] = d["rate"] == 0
    d["ratediff"] = d["arate"].notna() & (d["arate"] != d["rate"]) & ~d["rate0"]
    # A line closed in Easy Trade (line or whole PO) has been checked and settled by the merch head, so it never needs checking here,
    # whatever its rate or received qty. Only open lines are flagged.
    d["closed_pending"] = False
    n_closed = int(d["closed"].sum())
    # A PO line closed in Easy Trade is finished: it leaves the PO tracker altogether (orders, totals, Needs checking). Whatever stock
    # did arrive on it is still counted on the Purchase tracker, which reads the bills.
    closed_lines = d[d["closed"]].reset_index(drop=True)      # kept only so Vendor visits can still see that a PO exists
    d = d[~d["closed"]].copy()
    if d.empty:
        return {"lines": d.reset_index(drop=True), "closed_lines": closed_lines, "issues": issues}
    issues.append(notice("Received and pending come from Easy Trade bills that are linked to a PO line. Most bills are entered without that link, "
                         "so received is understated and pending / past-delivery are overstated until bills are matched to their PO.", "warning"))
    if len(d) + n_closed < SAMPLE_ROWS:
        issues.append(notice(f"The tab holds only {len(d) + n_closed} line(s), so these figures are a sample, not the real order book. "
                             "Import the Easy Trade export into the PO Tracker tab to see everything from 1 Oct.", "warning"))
    if n_closed:
        issues.append(notice(f"{n_closed} PO line(s) closed in Easy Trade are left out here. Any stock that came in on them is on the Purchase tracker.", "info"))
    if d["rate0"].any():
        issues.append(notice(f"{int(d['rate0'].sum())} line(s) have a PO rate of 0 in Easy Trade, so their value is understated.", "info"))
    if d["delivery"].isna().any():
        issues.append(notice(f"{int(d['delivery'].isna().sum())} line(s) have no delivery date, so they can never show as late.", "info"))
    return {"lines": d.reset_index(drop=True), "closed_lines": closed_lines, "issues": issues}


FILTERS = [("vendor", "short", "Vendor"), ("city", "city", "City"), ("omonth", "omonth", "Order month"),
           ("dmonth", "dmonth", "Delivery month"), ("dept", "dept", "Department"), ("fabric", "fabric", "Fabric"),
           ("pattern", "pattern", "Cut / pattern")]
MONTH_KEYS = {"omonth", "dmonth"}


def options(d: pd.DataFrame, f: dict | None = None) -> dict:
    """What the team can pick in each box: the values that exist among the lines the OTHER boxes leave. Choose Jaipur and the
    vendor box lists only Jaipur vendors. A box never narrows by its own choice (or the choice could not be changed), and a
    value already chosen always stays in its list."""
    out = {}
    for key, col, _label in FILTERS:
        rest = {k: v for k, v in (f or {}).items() if k != key}
        vals = (set(apply_filters(d, rest)[col].dropna()) | {v for v in (f or {}).get(key, []) if v}) - {""}
        out[key] = [str(v) for v in sorted(vals, key=month_sort_key if key in MONTH_KEYS else str.lower)]
    return out


def apply_filters(d: pd.DataFrame, f: dict) -> pd.DataFrame:
    for key, col, _label in FILTERS:
        want = [v for v in (f or {}).get(key, []) if v]
        if want:
            d = d[d[col].isin(want)]
    return d.copy()


# ------------------------------------------------------------------------------------------------- shared helpers
def _slices(g: pd.Series, n=8):
    return [{"label": str(k), "value": float(v)} for k, v in g.sort_values(ascending=False).head(n).items()]


def _months(d: pd.DataFrame, col: str, value: str):
    g = d.groupby(col)[value].sum()
    g = g[[i for i in g.index if i != "(NO DATE)"]]
    return sorted(g.index, key=month_sort_key), g


def _lakh(v: float) -> str:
    v = float(v or 0)
    return f"Rs {v / 1e7:,.2f} crore" if abs(v) >= 1e7 else f"Rs {v / 1e5:,.1f} lakh"


def _hl(text: str, tone: str | None = None) -> dict:
    """One line of the briefing band at the top of a view: a whole sentence, not a number on its own."""
    return {"text": text, "tone": tone}


def _empty_chart():
    return {"categories": [], "series": []}


BREAK_FMT = {"Share %": "pct", "Order Value": "inr", "Rec. Value": "inr", "Pend. Value": "inr", "Fulfilled %": "pct"}


def _breakdown(d: pd.DataFrame, col: str, name: str, total: float, months=False, extra=None, top=None):
    """One breakdown table in the shape the team already reads on the Procurement Dashboard: share, ordered,
    received and pending, in pieces and in rupees."""
    if d.empty:
        return table(pd.DataFrame())
    g = d.groupby(col).agg(Pcs=("qty", "sum"), Val=("order_amt", "sum"), RPcs=("recv", "sum"),
                           RVal=("recv_amt", "sum"), PPcs=("pending", "sum"), PVal=("pending_amt", "sum"))
    g = g.loc[sorted(g.index, key=month_sort_key)] if months else g.sort_values("Val", ascending=False)
    if top:
        g = g.head(top)
    out = pd.DataFrame({name: [str(i) for i in g.index],
                        "Share %": (g["Val"] / total * 100).round(1) if total else 0.0,
                        "Order Pcs": g["Pcs"].astype(int), "Order Value": g["Val"].round(0),
                        "Rec. Pcs": g["RPcs"].astype(int), "Rec. Value": g["RVal"].round(0),
                        "Pend. Pcs": g["PPcs"].astype(int), "Pend. Value": g["PVal"].round(0)})
    if extra is not None:
        out["Fulfilled %"] = (g["RPcs"] / g["Pcs"].where(g["Pcs"] > 0) * 100).round(1).fillna(0.0).values
        out.insert(1, "City", [extra.get(i, "") for i in g.index])
    return table(out, sort=False, fmt={name: "text", "City": "text"} | BREAK_FMT)


# ------------------------------------------------------------------------------------------------- operations view
def _week_label(w: int) -> str:
    return "This week" if w == 0 else f"+{w} wk"


def _po_cards(op: pd.DataFrame, today) -> list[dict]:
    """One card per open PO (late or not) for the chase map, vendor chips and the click-through detail."""
    out = []
    for po, g in op.groupby("po"):
        late = g[g["overdue"]]
        nxt = g["delivery"].min()
        out.append({
            "po": po, "vendor": g["short"].iloc[0], "city": g["city"].iloc[0],
            "status": "late" if len(late) else ("soon" if g["due_soon"].any() else "ok"),
            "days_late": int(late["late"].max()) if len(late) else 0,
            "due_in": int(g["due_in"].min()) if g["due_in"].notna().any() else None,
            "promised": nxt.strftime("%d %b %Y") if pd.notna(nxt) else "",
            "ordered": int(g["qty"].sum()), "received": int(g["recv"].sum()), "pending": int(g["pending"].sum()),
            "value": round(float(g["pending_amt"].sum())), "lines": int(len(g)), "lines_late": int(len(late)),
            "designs": [{"design": r.design, "dept": r.dept, "ordered": int(r.qty), "received": int(r.recv), "pending": int(r.pending),
                         "promised": r.delivery.strftime("%d %b") if pd.notna(r.delivery) else "", "late": int(r.late) if r.overdue else 0}
                        for r in g.sort_values("late", ascending=False).itertuples()],
        })
    return sorted(out, key=lambda x: (-x["days_late"], x["due_in"] if x["due_in"] is not None else 999))


def _exceptions_grouped(ex: pd.DataFrame) -> list[dict]:
    """Lines that need a second look, grouped vendor -> PO -> design, biggest vendor first."""
    out = []
    for v, g in ex.groupby("short"):
        pos = []
        for po, h in g.groupby("po"):
            pos.append({"po": po, "lines": [{"design": r.design, "issue": r.Issue, "rate": float(r.rate), "billed": None if pd.isna(r.arate) else float(r.arate),
                                              "ordered": int(r.qty), "received": int(r.recv)} for r in h.itertuples()]})
        out.append({"vendor": v, "count": int(len(g)), "pos": sorted(pos, key=lambda x: -len(x["lines"]))})
    return sorted(out, key=lambda x: -x["count"])


def _timeline(op: pd.DataFrame, today, weeks: int = 10) -> dict:
    """Week-by-week blocks of what vendors promised: already late, each coming week, later. Each block lists vendor -> PO."""
    op = op[op["pending"] > 0]
    def block(label, sub, sel, key):
        vend = []
        for v, g in sel.groupby("short"):
            pos = [{"po": po, "pcs": int(h["pending"].sum()), "value": round(float(h["pending_amt"].sum())),
                    "date": h["delivery"].min().strftime("%d %b")} for po, h in g.groupby("po")]
            vend.append({"vendor": v, "pcs": int(g["pending"].sum()), "value": round(float(g["pending_amt"].sum())), "pos": sorted(pos, key=lambda x: -x["pcs"])})
        return {"key": key, "label": label, "sub": sub, "pcs": int(sel["pending"].sum()), "orders": int(sel["po"].nunique()),
                "value": round(float(sel["pending_amt"].sum())), "vendors": sorted(vend, key=lambda x: -x["pcs"])}
    out = [block("Already late", "past the promised date", op[op["delivery"] < today], "late")]
    for w in range(weeks):
        a = today + pd.Timedelta(days=7 * w)
        b = a + pd.Timedelta(days=6)
        sel = op[(op["delivery"] >= a) & (op["delivery"] <= b + pd.Timedelta(hours=23))]
        name = "This week" if w == 0 else ("Next week" if w == 1 else f"Week of {a.day} {a.strftime('%b')}")
        out.append(block(name, f"{a.day} {a.strftime('%b')} to {b.day} {b.strftime('%b')}", sel, f"w{w}"))
    out.append(block("Later", "after that", op[op["delivery"] >= today + pd.Timedelta(days=7 * weeks)], "later"))
    return {"buckets": out}


def _operations(d: pd.DataFrame, today, picks=None) -> dict:
    """The charts always show the whole picture; clicking a bar narrows the lists underneath it, not the chart."""
    picks = picks or {}
    age_pick = [v for v in picks.get("age", []) if v]
    week_pick = [v for v in picks.get("week", []) if v]
    empty = table(pd.DataFrame())
    op, od_all = d[d["open"]], d[d["overdue"]]
    d = d.copy()
    d["bucket"] = ""
    for lo, hi, lab in AGE_BUCKETS:
        d.loc[d["overdue"] & d["late"].between(lo, hi), "bucket"] = lab
    d["week"] = ((d["delivery"] - today).dt.days // 7).where(d["open"] & d["due_in"].between(0, 41))
    od = d[d["overdue"]]
    if age_pick:
        od = od[od["bucket"].isin(age_pick)]
    soon = d[d["due_soon"]]
    if week_pick:
        wanted = {w for w in range(6) if _week_label(w) in week_pick}
        soon = d[d["week"].isin(wanted)]
    nodate = d[d["open"] & d["delivery"].isna()]
    landed = d[d["received"].notna() & (d["received"] >= today - pd.Timedelta(days=7))]
    kp = [
        kpi("Pending", int(d["pending"].sum()), unit="pcs", hint=f"₹{d['pending_amt'].sum()/1e5:,.1f} lakh on {op['po'].nunique()} POs", id="pending"),
        kpi("Late POs", int(od["po"].nunique()), unit="POs",
            hint=f"{od['short'].nunique()} vendors, {int(od['pending'].sum()):,} pcs on {len(od)} design lines",
            tone="alert" if len(od) else None, id="overdue"),
        kpi(f"Due in {SOON_DAYS} days", int(soon["po"].nunique()), unit="POs", hint=f"{int(soon['pending'].sum()):,} pcs to chase now", id="soon"),
        kpi("No delivery date", int(nodate["po"].nunique()), unit="POs", hint=f"{len(nodate)} design lines that can never show as late",
            tone="alert" if len(nodate) else None, id="nodate"),
        kpi("Landed in 7 days", int(landed["recv"].sum()), unit="pcs", hint=f"on {landed['po'].nunique()} POs", id="landed"),
    ]
    worst = od.sort_values("late", ascending=False).head(1)
    byv = od.groupby("short")["pending_amt"].sum().sort_values(ascending=False)
    soon_amt = float(op[op["due_in"].between(0, 14)]["pending_amt"].sum())
    exc_n = int((d["rate0"] | d["ratediff"] | d["closed_pending"]).sum())
    hl = []
    if len(od):
        hl.append(_hl(f"{_lakh(od['pending_amt'].sum())} is past its delivery date - {len(od)} lines across "
                      f"{od['short'].nunique()} vendors, {int(od['pending'].sum()):,} pieces.", "alert"))
        w = worst.iloc[0]
        hl.append(_hl(f"Longest wait: {w['short']} on PO {w['po']}, {int(w['late'])} days past {w['delivery'].strftime('%d %b')}."))
        if len(byv):
            hl.append(_hl(f"Most money stuck with one vendor: {byv.index[0]} at {_lakh(byv.iloc[0])}."))
    else:
        hl.append(_hl("Nothing is past its delivery date.", "good"))
    hl.append(_hl(f"{_lakh(soon_amt)} is due in the next two weeks - {int(op[op['due_in'].between(0, 14)]['pending'].sum()):,} pieces to receive."))
    if exc_n:
        hl.append(_hl(f"{exc_n} open lines need a second look: PO rate 0 or billed at another rate. Close a line in Easy Trade once it is settled."))
    aging = {"categories": [lab for _, _, lab in AGE_BUCKETS],
             "series": [{"name": "Lines", "values": [float(((od_all["late"] >= lo) & (od_all["late"] <= hi)).sum()) for lo, hi, _ in AGE_BUCKETS]}]}
    weeks, wvals = [], []
    for w in range(6):
        start = today + pd.Timedelta(days=7 * w)
        due = op[op["delivery"].between(start, start + pd.Timedelta(days=6))]
        weeks.append(_week_label(w))
        wvals.append(float(due["pending"].sum()))
    calendar = {"categories": weeks, "series": [{"name": "Pieces due", "values": wvals}]}
    lp = od.groupby("po").agg(Vendor=("short", "first"), City=("city", "first"), Lines=("po", "size"),
                              Pcs=("pending", "sum"), Value=("pending_amt", "sum"), Due=("delivery", "min"),
                              Late=("late", "max")).reset_index().sort_values("Late", ascending=False)
    late_pos = pd.DataFrame({"PO": lp["po"], "Vendor": lp["Vendor"], "City": lp["City"], "Lines late": lp["Lines"],
                             "Pending pcs": lp["Pcs"].astype(int), "Pending value": lp["Value"].round(0),
                             "Promised by": lp["Due"].dt.strftime("%d %b %Y"), "Days late": lp["Late"]}) if len(lp) else pd.DataFrame()
    cl = od.groupby("short").agg(City=("city", "first"), Lines=("po", "size"), POs=("po", "nunique"), Pcs=("pending", "sum"),
                                 Value=("pending_amt", "sum"), Oldest=("delivery", "min"), Late=("late", "max")).reset_index()
    cl = cl.sort_values("Late", ascending=False)
    call = pd.DataFrame({"Vendor": cl["short"], "City": cl["City"], "POs late": cl["POs"], "Lines": cl["Lines"], "Pending pcs": cl["Pcs"].astype(int),
                         "Pending value": cl["Value"].round(0), "Promised by": cl["Oldest"].dt.strftime("%d %b"), "Days late": cl["Late"]}) if len(cl) else pd.DataFrame()
    ol = od.sort_values("late", ascending=False)
    overdue = pd.DataFrame({"PO": ol["po"], "Vendor": ol["short"], "Design": ol["design"], "Dept": ol["dept"], "Ordered": ol["qty"].astype(int),
                            "Received": ol["recv"].astype(int), "Pending": ol["pending"].astype(int), "Promised by": ol["delivery"].dt.strftime("%d %b %Y"),
                            "Days late": ol["late"]}) if len(ol) else pd.DataFrame()
    sl = soon.sort_values("delivery")
    due_soon = pd.DataFrame({"PO": sl["po"], "Vendor": sl["short"], "Design": sl["design"], "Dept": sl["dept"], "Pending": sl["pending"].astype(int),
                             "Due on": sl["delivery"].dt.strftime("%d %b %Y"), "In days": sl["due_in"].astype(int)}) if len(sl) else pd.DataFrame()
    ex = d[d["rate0"] | d["ratediff"] | d["closed_pending"]].copy()
    ex["Issue"] = ["PO rate is 0" if r.rate0 else ("Billed at a different rate" if r.ratediff else "Closed in Easy Trade, short of order qty")
                   for r in ex.itertuples()]
    exc = pd.DataFrame({"PO": ex["po"], "Vendor": ex["short"], "Design": ex["design"], "PO rate": ex["rate"], "Billed rate": ex["arate"],
                        "Ordered": ex["qty"].astype(int), "Received": ex["recv"].astype(int), "Issue": ex["Issue"]}) if len(ex) else pd.DataFrame()
    txt = {c: "text" for c in ("Vendor", "City", "PO", "Design", "Dept", "Promised by", "Due on", "Issue")}
    t = lambda df, title, fmt=None: table(df, sort=False, title=title, fmt=txt | (fmt or {})) if len(df) else empty
    labels = {"soon": (", ".join(week_pick) if week_pick else f"the next {SOON_DAYS} days"),
              "overdue": (", ".join(age_pick) + " late" if age_pick else "")}
    pos = _po_cards(d[d["open"]], today)
    return {"exceptions_by_vendor": _exceptions_grouped(ex) if len(ex) else [], "timeline": _timeline(op, today),
            "kpis": kp, "highlights": hl, "labels": labels, "aging": aging, "calendar": calendar, "pos": pos,
            "late_pos": t(late_pos, "Late POs", {"Pending value": "inr"}),
            "call": t(call, "Vendors to call", {"Pending value": "inr"}),
            "overdue": t(overdue, "Lines past their delivery date"),
            "due_soon": t(due_soon, "Due soon"),
            "exceptions": t(exc, "Exceptions to check", {"PO rate": "dec", "Billed rate": "dec"})}


# ------------------------------------------------------------------------------------------------- management view
def _mgmt_extra(d: pd.DataFrame, today) -> dict:
    """Plain-language pieces for the owner view: where the money stands, a report card per vendor, the month-by-month arrivals and the mix."""
    late_val = float(d.loc[d["overdue"], "pending_amt"].sum())
    pend_val = float(d["pending_amt"].sum())
    summary = {"ordered": round(float(d["order_amt"].sum())), "arrived": round(float(d["recv_amt"].sum())),
               "late": round(late_val), "coming": round(pend_val - late_val),
               "pos": int(d["po"].nunique()), "vendors": int(d["short"].nunique()), "late_pos": int(d.loc[d["overdue"], "po"].nunique()),
               "ordered_pcs": int(d["qty"].sum()), "arrived_pcs": int(d["recv"].sum()),
               "late_pcs": int(d.loc[d["overdue"], "pending"].sum()), "coming_pcs": int(d.loc[d["open"] & ~d["overdue"], "pending"].sum())}
    total = float(d["order_amt"].sum()) or 1.0
    cards = []
    for v, g in d.groupby("short"):
        op = g[g["open"]]
        open_pos, late_pos = int(op["po"].nunique()), int(g.loc[g["overdue"], "po"].nunique())
        qty = float(g["qty"].sum()) or 1.0
        ratio = late_pos / open_pos if open_pos else 0.0
        verdict = "late" if ratio >= 0.6 else ("some" if ratio >= 0.2 else "ok")
        cards.append({"vendor": v, "city": g["city"].iloc[0], "value": round(float(g["order_amt"].sum())),
                      "share": round(float(g["order_amt"].sum()) / total * 100, 1),
                      "arrived_pct": round(float(g["recv"].sum()) / qty * 100), "pos": int(g["po"].nunique()),
                      "open_pos": open_pos, "late_pos": late_pos, "late_val": round(float(g.loc[g["overdue"], "pending_amt"].sum())),
                      "worst": int(g["late"].max()), "verdict": verdict})
    cards = sorted(cards, key=lambda c: -c["value"])[:12]
    dd = d[d["dmonth"].notna() & (d["dmonth"] != "(NO DATE)") & (d["dmonth"] != "")]
    months = sorted(set(dd["dmonth"]), key=month_sort_key)
    def pcs(mask, m):
        return float(dd.loc[mask & (dd["dmonth"] == m), "qty"].sum())
    arrived = [float(dd.loc[dd["dmonth"] == m, "recv"].sum()) for m in months]
    late = [float(dd.loc[(dd["dmonth"] == m) & dd["overdue"], "pending"].sum()) for m in months]
    coming = [float(dd.loc[(dd["dmonth"] == m) & dd["open"] & ~dd["overdue"], "pending"].sum()) for m in months]
    arrivals = {"categories": months, "series": [{"name": "Arrived", "values": arrived}, {"name": "Late, not arrived", "values": late},
                                                 {"name": "Coming on time", "values": coming}]}
    tot_pcs = float(d["qty"].sum()) or 1.0
    mix, mix_pcs = {}, {}
    for key, col in (("dept", "dept"), ("fabric", "fabric"), ("pattern", "pattern"), ("city", "city")):
        agg = d.groupby(col).agg(value=("order_amt", "sum"), pcs=("qty", "sum"))
        agg = agg[agg.index.map(lambda x: not str(x).startswith("(no"))]
        for out, by, tot in ((mix, "value", total), (mix_pcs, "pcs", tot_pcs)):
            g = agg.sort_values(by, ascending=False)
            row = lambda k, r: {"name": str(k), "value": round(float(r["value"])), "pcs": int(r["pcs"]), "share": round(float(r[by]) / tot * 100, 1)}
            rows = [row(k, r) for k, r in g.head(7).iterrows()]
            rest = g.iloc[7:]
            if len(rest) and float(rest[by].sum()) > 0:
                rows.append({"name": "Everything else", "value": round(float(rest["value"].sum())), "pcs": int(rest["pcs"].sum()),
                             "share": round(float(rest[by].sum()) / tot * 100, 1), "rest": [row(k, r) for k, r in rest.iterrows() if float(r[by]) > 0]})
            out[key] = rows
    return {"summary": summary, "report": cards, "arrivals": arrivals, "mix": mix, "mix_pcs": mix_pcs}


def _management(d: pd.DataFrame, today) -> dict:
    empty = table(pd.DataFrame())
    value = float(d["order_amt"].sum())
    pcs = float(d["qty"].sum())
    recv = float(d["recv"].sum())
    by_vendor = d.groupby("short")["order_amt"].sum().sort_values(ascending=False)
    top5 = float(by_vendor.head(5).sum())
    lead = d["lead"][d["lead"].between(0, 400)]
    kp = [
        kpi("Order value", round(value), fmt="inr", hint=f"{int(pcs):,} pcs on {d['po'].nunique()} POs", id="value"),
        kpi("Fulfilled", round(recv / pcs * 100, 1) if pcs else 0.0, fmt="pct", unit="%",
            hint=f"{int(recv):,} of {int(pcs):,} pcs received", id="fulfilled"),
        kpi("Pending value", round(float(d["pending_amt"].sum())), fmt="inr",
            hint=f"{int(d['pending'].sum()):,} pcs still to come", id="pendval"),
        kpi("Top 5 vendors", round(top5 / value * 100, 1) if value else 0.0, fmt="pct", unit="%",
            hint=f"of order value, out of {d['short'].nunique()} vendors", id="top5"),
        kpi("Promised lead time", round(float(lead.mean()), 1) if len(lead) else 0, fmt="dec", unit="days",
            hint="PO date to delivery date", id="lead"),
    ]
    omons, ovals = _months(d, "omonth", "order_amt")
    _, opcs = _months(d, "omonth", "qty")
    trend = {"categories": omons, "series": [{"name": "Order value", "values": [float(ovals.get(m, 0)) for m in omons]},
                                             {"name": "Pieces", "values": [float(opcs.get(m, 0)) for m in omons]}]}
    dmons, dpend = _months(d[d["open"]], "dmonth", "pending")
    _, dall = _months(d, "dmonth", "qty")
    season = {"categories": dmons, "series": [{"name": "Still to come", "values": [float(dpend.get(m, 0)) for m in dmons]},
                                              {"name": "Already in", "values": [float(dall.get(m, 0) - dpend.get(m, 0)) for m in dmons]}]}
    hrows = [str(x) for x in d.groupby("dept")["qty"].sum().sort_values(ascending=False).head(8).index]
    piv = d[d["dept"].isin(hrows)].pivot_table(index="dept", columns="dmonth", values="qty", aggfunc="sum", fill_value=0)
    hcols = sorted([c for c in piv.columns if c != "(NO DATE)"], key=month_sort_key)
    heat = {"rows": hrows, "columns": hcols,
            "values": [[float(piv.loc[r, c]) if r in piv.index and c in piv.columns else 0.0 for c in hcols] for r in hrows]}
    cityof = d.groupby("short")["city"].first().to_dict()
    hl = []
    if value:
        hl.append(_hl(f"{_lakh(value)} ordered in all - {int(pcs):,} pieces from {d['short'].nunique()} vendors "
                      f"across {d['city'].nunique()} cities."))
        hl.append(_hl(f"The top 5 vendors hold {top5 / value * 100:.0f}% of that. "
                      f"{by_vendor.index[0]} alone is {by_vendor.iloc[0] / value * 100:.0f}%.",
                      "alert" if top5 / value > 0.5 else None))
    if len(omons) >= 2:
        a, b = omons[0], omons[-1]
        ra = float(ovals.get(a, 0)) / float(opcs.get(a, 1) or 1)
        rb = float(ovals.get(b, 0)) / float(opcs.get(b, 1) or 1)
        if ra:
            move = (rb - ra) / ra * 100
            way = "up" if move > 0 else "down"
            hl.append(_hl(f"Average rate went {way} {abs(move):.0f}% from Rs {ra:,.0f} a piece in {a} to Rs {rb:,.0f} in {b}.",
                          "alert" if move > 10 else None))
    if dmons:
        worst_m = max(dmons, key=lambda m: float(dpend.get(m, 0)))
        if float(dpend.get(worst_m, 0)) > 0:
            hl.append(_hl(f"The heaviest month ahead is {worst_m}: {int(dpend.get(worst_m, 0)):,} pieces still to come in."))
    topd = d.groupby("dept")["order_amt"].sum().sort_values(ascending=False)
    if len(topd) and value:
        hl.append(_hl(f"{topd.index[0]} is {topd.iloc[0] / value * 100:.0f}% of what we buy; "
                      f"fulfilled {recv / pcs * 100:.0f}% of all pieces ordered so far."))
    breakdowns = [
        {"key": "vendor", "label": "Vendor", "table": _breakdown(d, "short", "Vendor", value, extra=cityof)},
        {"key": "city", "label": "City", "table": _breakdown(d, "city", "City", value)},
        {"key": "dept", "label": "Department", "table": _breakdown(d, "dept", "Department", value)},
        {"key": "omonth", "label": "Order month", "table": _breakdown(d, "omonth", "Order month", value, months=True)},
        {"key": "dmonth", "label": "Delivery month", "table": _breakdown(d, "dmonth", "Delivery month", value, months=True)},
        {"key": "fabric", "label": "Fabric", "table": _breakdown(d, "fabric", "Fabric", value)},
        {"key": "pattern", "label": "Cut / pattern", "table": _breakdown(d, "pattern", "Cut / pattern", value)},
    ]
    return {**_mgmt_extra(d, today), "kpis": kp, "highlights": hl, "trend": trend, "season": season, "heat": heat, "breakdowns": breakdowns,
            "cities": _slices(d.groupby("city")["order_amt"].sum()),
            "vendors": {"categories": [str(i) for i in by_vendor.head(12).index[::-1]],
                        "series": [{"name": "Order value", "values": [float(v) for v in by_vendor.head(12).values[::-1]]}]},
            "top": _breakdown(d, "short", "Vendor", value, extra=cityof, top=12) if len(d) else empty}


def po_tracker_dashboard(data, filters=None, today=None) -> dict:
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    all_lines = data["lines"]
    base = {"title": "PO tracker", "notices": data.get("issues", [])}
    if all_lines.empty:
        blank = table(pd.DataFrame())
        return base | {"loaded": None, "options": {k: [] for k, _c, _l in FILTERS},
                       "ops": {"kpis": [], "highlights": [], "labels": {"soon": "", "overdue": ""}, "aging": _empty_chart(), "calendar": _empty_chart(), "pos": [], "exceptions_by_vendor": [], "timeline": {"buckets": []}, "call": blank, "late_pos": blank,
                               "overdue": blank, "due_soon": blank, "exceptions": blank},
                       "mgmt": {"summary": None, "report": [], "arrivals": _empty_chart(), "mix": {}, "mix_pcs": {}, "kpis": [], "highlights": [], "trend": _empty_chart(), "season": _empty_chart(),
                                "heat": {"rows": [], "columns": [], "values": []}, "breakdowns": [],
                                "cities": [], "vendors": _empty_chart(), "top": blank}}
    d = apply_filters(all_lines, filters or {})
    dates = all_lines["order"].dropna()
    loaded = {"lines": len(all_lines), "pos": int(all_lines["po"].nunique()), "shown": len(d),
              "first": dates.min().strftime("%d %b %Y") if len(dates) else None,
              "last": dates.max().strftime("%d %b %Y") if len(dates) else None,
              "sample": len(all_lines) < SAMPLE_ROWS}
    notices = list(base["notices"])
    if d.empty:
        notices = notices + [notice("Nothing matches the filters you picked. Clear one of them to see lines again.", "info")]
    return base | {"loaded": loaded, "options": options(all_lines, filters), "notices": notices,
                   "ops": _operations(d, today, filters or {}), "mgmt": _management(d, today)}
