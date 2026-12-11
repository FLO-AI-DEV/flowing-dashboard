"""Logistics: two sheets the dispatch and GR teams keep.

1. "Dispatch tracker dk": what the bills of each day are doing after billing.
   * tab "data sheet"     one row per sales bill (gate pass, bill no., date, party, transport, pieces, amount, boxes);
   * tab "pending parcel" bills that are billed but not dispatched yet (a note may say CANCEL / BY HAND);
   * tab "PENDING BILTY"  bills dispatched whose bilty (the transporter's receipt) has not come back yet.
   The team's own "Dashbord" tab counts the same way, so the headline numbers match it:
       created = rows of the data sheet in the period; dispatched = created - pending parcel rows of the period;
       bilty received = created (without FLO WING) - pending bilty rows (without FLO WING).
   FLO WING is our own vehicle: it has no bilty, so it is left out of every bilty figure.
   The data sheet repeats some bills (an import ran twice); a bill counts once here.

2. "Parcel Inward OutWard Sheet": the form the gate fills when a parcel arrives (sender, station, transport, bilty no.,
   number of parcels, type: Goods return / Purchase / Other / Transfer out, and "Received in" = GR DEPARTMENT once the GR team
   has taken it). Timestamps are month-first (12/11/2026 = 11 Dec).
"""
from __future__ import annotations

import re

import pandas as pd

from ..core import parse_dates, today_ist
from ..tables import kpi, notice, table
from .chase import band, days_between, groups, phone_of

OWN = "FLO WING"                 # our own vehicle: no bilty
BILTY_BOXES = [("0-3", "0–3 days", 0, 3), ("4-7", "4–7 days", 4, 7), ("8-15", "8–15 days", 8, 15), ("16+", "16+ days", 16, None)]
BOX_KEYS = [k for k, *_ in BILTY_BOXES]
PARCEL_WINDOWS = {"7d": ("Last 7 days", 7), "30d": ("Last 30 days", 30), "90d": ("Last 90 days", 90), "all": ("Everything in the sheet", None)}
DEFAULT_PARCEL_WINDOW = "30d"
MAX_PARCELS_PER_ENTRY = 100      # a bigger number in "no of parcel" is a typed bilty / phone number, not a parcel count

DATA_TAB, PENDING_PARCEL_TAB, PENDING_BILTY_TAB = "data sheet", "pending parcel", "PENDING BILTY"
DISPATCHED_TAB, CONTACT_TAB = "Dispatch parcel", "ALL CONTACT"
PARCEL_TAB = "Form Responses 1"
PARCEL_LAST_COL = "K"


def _pct(a: float, b: float) -> float:
    return round(a / b * 100, 1) if b else 0.0


def _lakh(x: float) -> str:
    return f"₹{x / 1e5:.1f} L" if x >= 1e5 else f"₹{x:,.0f}"


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(r"[^\d.\-]", "", regex=True), errors="coerce").fillna(0.0)


def _clean(s: pd.Series) -> pd.Series:
    return s.astype(str).str.replace(r"\s+", " ", regex=True).str.strip()


def _is_own(s: pd.Series) -> pd.Series:
    return s.astype(str).str.upper().str.contains(OWN, regex=False)


def _cells(grid: list[list], width: int, start: int = 1) -> list[list]:
    """Rows below the heading, padded to `width` cells, rows that are empty throughout dropped."""
    out = []
    for r in grid[start:]:
        row = [("" if c is None else str(c).strip()) if not isinstance(c, (int, float)) else c for c in list(r)[:width]]
        row += [""] * (width - len(row))
        if any(str(c).strip() for c in row):
            out.append(row)
    return out


def _age_box(days: int) -> str:
    return next(k for k, _l, lo, hi in BILTY_BOXES if days >= lo and (hi is None or days <= hi))


# --------------------------------------------------------------------------------------------------- dispatch tracker
DISPATCH_BANDS = [("d0", "Billed today, not sent yet", "good"), ("d1", "Waiting 1 day", "warn"), ("d2", "Waiting 2+ days", "bad")]
BILTY_TONE = {"0-3": "good", "4-7": "warn", "8-15": "bad", "16+": "bad"}
NO_TRANSPORT = "(transport not written)"


def parse_dispatch(data_grid: list[list], parcel_grid: list[list], bilty_grid: list[list], today=None, dispatched_grid: list[list] | None = None) -> dict:
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    issues = []
    head = [str(c).strip().lower() for c in (data_grid[0] if data_grid else [])]
    if "voucherno" not in head or "date" not in head:
        return {"bills": pd.DataFrame(), "pending_parcel": pd.DataFrame(), "pending_bilty": pd.DataFrame(), "dispatched": pd.DataFrame(),
                "issues": [notice("The 'data sheet' tab of the Dispatch tracker has no VoucherNo / Date headings.", "warning")]}
    rows = _cells(data_grid, 9)
    b = pd.DataFrame(rows, columns=["gate", "vtype", "bill", "date", "party", "transport", "qty", "amount", "boxes"])
    b["bill"] = _clean(b["bill"])
    b = b[b["bill"] != ""].copy()
    before = len(b)
    b = b.drop_duplicates(subset="bill", keep="first")
    if before - len(b):
        issues.append(notice(f"{before - len(b)} bills appear twice on the data sheet (the same gate pass imported twice). Each is counted once here, "
                             "so these totals are lower than the Dashbord tab of the sheet.", "info"))
    b["date"] = parse_dates(b["date"]).dt.normalize()
    bad = int(b["date"].isna().sum())
    if bad:
        issues.append(notice(f"{bad} rows of the data sheet have no readable date and are left out.", "warning"))
    b = b[b["date"].notna()].copy()
    for k in ("qty", "amount", "boxes"):
        b[k] = _num(b[k])
    for k in ("party", "transport"):
        b[k] = _clean(b[k])
    b["own"] = _is_own(b["transport"])

    def pend(grid):
        r = pd.DataFrame(_cells(grid, 5), columns=["date", "bill", "client", "transport", "note"])
        r["bill"] = _clean(r["bill"])
        r = r[r["bill"] != ""].copy()
        r["date"] = parse_dates(r["date"]).dt.normalize()
        for k in ("client", "transport", "note"):
            r[k] = _clean(r[k])
        r = r.drop_duplicates(subset="bill", keep="first")
        r["days"] = (today - r["date"]).dt.days.clip(lower=0)
        return r

    pp = pend(parcel_grid)
    pp["cancel"] = pp["client"].str.upper().eq("CANCEL") | pp["note"].str.upper().str.contains("CANCEL", regex=False)
    pb = pend(bilty_grid)
    pb["own"] = _is_own(pb["transport"])
    # "Dispatch parcel" tab: bill no. and the day it went out (the other columns are formulas)
    dd = pd.DataFrame(columns=["bill", "sent"])
    if dispatched_grid:
        x = pd.DataFrame(_cells(dispatched_grid, 2, start=0), columns=["bill", "sent"])
        x["bill"] = _clean(x["bill"])
        x = x[x["bill"].str.upper().str.startswith("FW")].drop_duplicates("bill")
        x["sent"] = parse_dates(x["sent"]).dt.normalize()
        dd = x[x["sent"].notna()]
    return {"bills": b.reset_index(drop=True), "pending_parcel": pp.reset_index(drop=True), "pending_bilty": pb.reset_index(drop=True),
            "dispatched": dd.reset_index(drop=True), "issues": issues}


def _month_key(ts) -> str:
    return ts.strftime("%Y-%m")


def _month_label(key: str) -> str:
    return pd.Timestamp(key + "-01").strftime("%b-%Y")


def _speed(b: pd.DataFrame, dd: pd.DataFrame) -> pd.DataFrame:
    """Bills that have a dispatch day, with the days between billing and dispatch (a negative gap is a typing error and is left out)."""
    if b.empty or dd.empty:
        return pd.DataFrame(columns=["bill", "date", "lag"])
    m = b[["bill", "date"]].merge(dd, on="bill")
    m["lag"] = (m["sent"] - m["date"]).dt.days
    return m[m["lag"] >= 0]


def _speed_row(g: pd.DataFrame) -> dict:
    n = len(g)
    return {"n": n, "same_day": _pct(int((g["lag"] == 0).sum()), n), "next_day": _pct(int((g["lag"] == 1).sum()), n),
            "slow": _pct(int((g["lag"] >= 2).sum()), n), "avg_days": round(float(g["lag"].mean()), 1) if n else 0.0}


def _bill_line(date, qty, boxes) -> str:
    bits = [date.strftime("%d %b") if pd.notna(date) else ""]
    if qty and pd.notna(qty):
        bits.append(f"{int(qty)} pcs")
    if boxes and pd.notna(boxes):
        bits.append(f"{int(boxes)} box")
    return " · ".join(b for b in bits if b)


def dispatch_dashboard(data: dict, today=None, month: str = "", contacts: dict | None = None) -> dict:
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    b, pp, pb, dd = data["bills"], data["pending_parcel"], data["pending_bilty"], data.get("dispatched", pd.DataFrame())
    base = {"title": "Dispatch & bilty", "notices": list(data.get("issues", []))}
    if b.empty:
        empty = table(pd.DataFrame())
        return base | {"months_options": [], "month": "", "ops": {"dispatch": {"bands": [], "groups": [], "total": 0}, "bilty": {"bands": [], "groups": [], "total": 0}, "speed": None},
                       "mgmt": {"kpis": [], "trend": {"categories": [], "series": []}, "months": empty, "transports": empty, "clients": empty, "speed": empty}}
    info = b.set_index("bill")[["qty", "boxes", "amount", "party"]].to_dict("index")
    info = {k: v for k, v in info.items()}

    def item(r, band_key, days):
        meta = info.get(r["bill"], {})
        client = r["client"] if r["client"] and r["client"].upper() != "CANCEL" else meta.get("party", "")
        line = _bill_line(r["date"], meta.get("qty"), meta.get("boxes"))
        note = r.get("note", "")
        return {"group": r["transport"] or NO_TRANSPORT, "ref": r["bill"], "line": client, "detail": line + (f" · {note}" if note else ""), "days": int(days),
                "band": band_key, "amount": float(meta.get("amount") or 0), "phone": phone_of(contacts, client)}

    # ---- operations: what is open today, whatever month the bill is from
    live = pp[~pp["cancel"]]
    d_items = [item(r, "d0" if r["days"] <= 0 else "d1" if r["days"] == 1 else "d2", r["days"]) for _, r in live.iterrows()]
    open_pb = pb[~pb["own"]]
    b_items = [item(r, _age_box(int(r["days"])), r["days"]) for _, r in open_pb.iterrows()]
    ops = {
        "dispatch": {"bands": [band(k, label, tone, d_items) for k, label, tone in DISPATCH_BANDS], "groups": groups(d_items, False), "total": len(d_items),
                     "cancelled": int(pp["cancel"].sum())},
        "bilty": {"bands": [band(k, label, BILTY_TONE[k], b_items) for k, label, _lo, _hi in BILTY_BOXES], "groups": groups(b_items, False), "total": len(b_items),
                  "own_left_out": int(pb["own"].sum())},
    }
    sp = _speed(b, dd)
    recent = sp[sp["date"] >= today - pd.Timedelta(days=30)]
    ops["speed"] = (_speed_row(recent) | {"label": "bills of the last 30 days"}) if len(recent) else None

    # ---- management: by month
    keys = sorted({_month_key(d) for d in b["date"]}, reverse=True)
    options = [{"key": "all", "label": "All months"}] + [{"key": k, "label": _month_label(k)} for k in keys]
    month = month if month in {o["key"] for o in options} else keys[0]
    in_p = (lambda s: pd.Series(True, index=s.index)) if month == "all" else (lambda s: s.dt.strftime("%Y-%m") == month)
    bp, ppp, pbp = b[in_p(b["date"])], pp[in_p(pp["date"])], pb[in_p(pb["date"])]
    created, pending = len(bp), len(ppp)
    dispatched = created - pending
    base_bilty = int((~bp["own"]).sum())
    pend_bilty = int((~pbp["own"]).sum())
    received = base_bilty - pend_bilty
    cancelled = int(ppp["cancel"].sum())
    kpis = [
        kpi("Bills created", created, hint=f"{_lakh(float(bp['amount'].sum()))} · {int(bp['qty'].sum()):,} pieces", id="created"),
        kpi("Dispatched", dispatched, hint=f"{_pct(dispatched, created)}% of the bills", id="dispatched"),
        kpi("Pending dispatch", pending, hint=(f"{cancelled} marked cancel" if cancelled else "billed, not sent yet"), tone="warn" if pending else None, id="pending_dispatch"),
        kpi("Bilty received", received, hint=f"{_pct(received, base_bilty)}% of bills sent by transport", id="bilty_received"),
        kpi("Pending bilty", pend_bilty, hint=f"{int(pbp['own'].sum())} FLO WING left out", tone="alert" if pend_bilty else None, id="pending_bilty"),
    ]
    days = sorted(b["date"].unique())[-14:]
    open_by_day = pp.groupby("date").size()
    cat, ok_v, open_v = [], [], []
    for d in days:
        n = int((b["date"] == d).sum())
        o = int(open_by_day.get(d, 0))
        cat.append(pd.Timestamp(d).strftime("%d %b"))
        ok_v.append(float(max(n - o, 0)))
        open_v.append(float(o))
    trend = {"categories": cat, "series": [{"name": "Dispatched", "values": ok_v}, {"name": "Pending dispatch", "values": open_v}]}
    mrows, srows = [], []
    for k in keys:
        sel = lambda s, k=k: s.dt.strftime("%Y-%m") == k
        n, p = int(sel(b["date"]).sum()), int(sel(pp["date"]).sum())
        nb = int((sel(b["date"]) & ~b["own"]).sum())
        q = int((sel(pb["date"]) & ~pb["own"]).sum())
        mrows.append({"Month": _month_label(k), "Bills": n, "Dispatched": n - p, "Pending dispatch": p, "Bilty received": nb - q, "Pending bilty": q})
        g = sp[sel(sp["date"])] if len(sp) else sp
        if len(g):
            s = _speed_row(g)
            srows.append({"Month": _month_label(k), "Bills sent": s["n"], "Same day %": s["same_day"], "Next day %": s["next_day"], "2+ days %": s["slow"], "Average days": s["avg_days"]})
    # report card per transport (selected month)
    tg = bp[bp["transport"] != ""].groupby("transport").agg(Bills=("bill", "count"), Pieces=("qty", "sum"), Boxes=("boxes", "sum")).reset_index().rename(columns={"transport": "Transport"})
    tg["% share"] = tg["Bills"].map(lambda v: _pct(v, created))
    tg["Pieces per box"] = (tg["Pieces"] / tg["Boxes"].where(tg["Boxes"] > 0)).round(1).fillna(0)
    pend_t = pbp[~pbp["own"]].groupby("transport").agg(n=("bill", "count"), oldest=("days", "max"))
    tg["Bilty pending"] = tg["Transport"].map(lambda t: int(pend_t["n"].get(t, 0)))
    tg["Bilty back %"] = [(_pct(r["Bills"] - r["Bilty pending"], r["Bills"]) if OWN not in r["Transport"].upper() else None) for _, r in tg.iterrows()]
    tg["Oldest pending (days)"] = tg["Transport"].map(lambda t: int(pend_t["oldest"].get(t, 0)))
    tg = tg.sort_values("Bills", ascending=False).head(25)
    cg = bp.groupby("party").agg(Bills=("bill", "count"), Pieces=("qty", "sum"), Value=("amount", "sum")).reset_index().rename(columns={"party": "Client", "Value": "Value ₹"})
    cg["% of value"] = cg["Value ₹"].map(lambda v: _pct(v, float(bp["amount"].sum())))
    cg = cg.sort_values("Value ₹", ascending=False).head(25)
    mgmt = {
        "kpis": kpis, "trend": trend,
        "months": table(pd.DataFrame(mrows), sort=False, title="By month", fmt={"Month": "text"}),
        "speed": table(pd.DataFrame(srows), sort=False, title="How fast bills are dispatched", fmt={"Month": "text", "Same day %": "pct", "Next day %": "pct", "2+ days %": "pct", "Average days": "dec"}) if srows else table(pd.DataFrame()),
        "transports": table(tg, sort=False, title="Transporter report", fmt={"Transport": "text", "% share": "pct", "Pieces per box": "dec", "Bilty back %": "pct"}),
        "clients": table(cg, sort=False, title="Biggest clients by bill value", fmt={"Client": "text", "Value ₹": "inr", "% of value": "pct"}),
    }
    return base | {"months_options": options, "month": month, "ops": ops, "mgmt": mgmt}


# --------------------------------------------------------------------------------------------------- parcel inward log
STATION_ALIAS = {"AHEMDABAD": "AHMEDABAD", "AHMADABAD": "AHMEDABAD", "BANGLORE": "BANGALORE", "BENGALURU": "BANGALORE", "CALCUTTA": "KOLKATA"}


def _form_time(v) -> pd.Timestamp:
    """The form's timestamp: a sheet serial, or month-first text ('12/11/2026 13:01:26', sometimes without the time)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return pd.Timestamp("1899-12-30") + pd.to_timedelta(float(v), unit="D") if 20000 < v < 80000 else pd.NaT
    t = str(v).strip()
    for f in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y"):
        try:
            return pd.Timestamp(pd.to_datetime(t, format=f))
        except (ValueError, TypeError):
            continue
    return pd.NaT


def parse_parcels(grid: list[list]) -> dict:
    head = [str(c).strip().upper() for c in (grid[0] if grid else [])]
    if "TIMESTAMP" not in head or "SENDER NAME" not in head:
        return {"lines": pd.DataFrame(), "issues": [notice("The parcel sheet has no Timestamp / SENDER NAME headings.", "warning")]}
    ix = {k: head.index(n) for k, n in (("ts", "TIMESTAMP"), ("sender", "SENDER NAME"), ("station", "SENDER STATION"), ("location", "RECEIVE LOCATION"),
                                         ("bilty", "BILTY NO"), ("transport", "TRANSPORT NAME"), ("n", "NO OF PARCEL"), ("type", "TYPE OF PARCEL"),
                                         ("recv", "RECIEVED IN")) if n in head}
    out = []
    for r in grid[1:]:
        g = lambda k: (r[ix[k]] if k in ix and ix[k] < len(r) and r[ix[k]] is not None else "")
        if not str(g("ts")).strip() and not str(g("sender")).strip():
            continue
        out.append({k: g(k) for k in ("ts", "sender", "station", "location", "bilty", "transport", "n", "type", "recv")})
    d = pd.DataFrame(out, columns=["ts", "sender", "station", "location", "bilty", "transport", "n", "type", "recv"])
    issues = []
    if d.empty:
        return {"lines": d, "issues": issues}
    d["time"] = d["ts"].map(_form_time)
    bad = int(d["time"].isna().sum())
    if bad:
        issues.append(notice(f"{bad} rows of the parcel sheet have no readable time and are left out.", "warning"))
    d = d[d["time"].notna()].copy()
    d["date"] = d["time"].dt.normalize()
    for k in ("sender", "station", "location", "bilty", "transport", "type", "recv"):
        d[k] = _clean(d[k])
    n = pd.to_numeric(d["n"].astype(str).str.extract(r"(\d+)")[0], errors="coerce")
    odd = int((n > MAX_PARCELS_PER_ENTRY).sum() + n.isna().sum())
    if odd:
        issues.append(notice(f"{odd} entries have a parcel count that is missing or over {MAX_PARCELS_PER_ENTRY} (a bilty number typed in the wrong box); each is counted as 1 parcel.", "info"))
    d["parcels"] = n.where(n.between(1, MAX_PARCELS_PER_ENTRY), 1).fillna(1).astype(int)
    d["sender"] = d["sender"].str.title().where(d["sender"].str.contains(r"[A-Za-z0-9]"), "(Sender Not Written)")
    st = d["station"].str.upper().str.replace(r"[^A-Z ]", "", regex=True).str.strip()
    d["station"] = st.replace(STATION_ALIAS).replace("", "(not written)").str.title()
    d["transport"] = d["transport"].str.upper().replace("", "(not written)").str.title()
    d["type"] = d["type"].str.upper().replace({"": "(not written)", "X": "(not written)"}).str.title()
    d["received"] = d["recv"].str.upper().str.contains("GR DEPARTMENT", regex=False)
    return {"lines": d.sort_values("time").reset_index(drop=True), "issues": issues}


GR_BANDS = [("g0", "Arrived 0–1 days ago", "good", 0, 1), ("g2", "2–3 days", "warn", 2, 3), ("g4", "4–7 days", "bad", 4, 7), ("g8", "8+ days", "bad", 8, None)]
GR_LOOKBACK = 30        # older goods-return entries were never marked in the sheet, so only the last 30 days are chased


def _gr_band(days: int) -> str:
    return next(k for k, _l, _t, lo, hi in GR_BANDS if days >= lo and (hi is None or days <= hi))


def parcels_dashboard(data: dict, today=None, window: str = DEFAULT_PARCEL_WINDOW) -> dict:
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    window = window if window in PARCEL_WINDOWS else DEFAULT_PARCEL_WINDOW
    label, days = PARCEL_WINDOWS[window]
    d = data["lines"]
    base = {"title": "Parcels inward", "notices": list(data.get("issues", [])), "window": {"key": window, "label": label},
            "windows": [{"key": k, "label": v[0]} for k, v in PARCEL_WINDOWS.items()]}
    if d.empty:
        empty = table(pd.DataFrame())
        return base | {"ops": {"bands": [], "groups": [], "total": 0, "older": 0, "today": {"parcels": 0, "entries": 0, "by_type": [], "table": empty}},
                       "mgmt": {"kpis": [], "trend": {"categories": [], "series": []}, "types": [], "transports": [], "stations": [], "senders": empty, "latest": empty}}
    cols = lambda x: pd.DataFrame({"Time": x["time"].dt.strftime("%d %b %H:%M"), "Sender": x["sender"], "Station": x["station"], "Transport": x["transport"],
                                   "Bilty no.": x["bilty"], "Parcels": x["parcels"], "Type": x["type"], "Received in": x["recv"]})
    txt = {c: "text" for c in ("Time", "Sender", "Station", "Transport", "Bilty no.", "Type", "Received in", "Mostly")}
    # ---- operations: goods returns the GR department has not taken, and what is at the gate today
    gr_all = d[(d["type"].str.upper() == "GOODS RETURN") & ~d["received"]]
    recent = gr_all[gr_all["date"] >= today - pd.Timedelta(days=GR_LOOKBACK - 1)]
    items = []
    for _, r in recent.iterrows():
        age = int(max((today - r["date"]).days, 0))
        items.append({"group": r["sender"] or "(sender not written)", "ref": r["bilty"] or "no bilty no.", "line": f"{r['station']} · {r['transport']}",
                      "detail": f"{r['time'].strftime('%d %b %H:%M')} · {int(r['parcels'])} parcel{'s' if r['parcels'] != 1 else ''}", "days": age,
                      "band": _gr_band(age), "amount": 0.0, "pcs": int(r["parcels"]), "phone": ""})
    t_today = d[d["date"] == today]
    by_type = [{"label": k, "value": int(v)} for k, v in t_today.groupby("type")["parcels"].sum().sort_values(ascending=False).items()]
    ops = {"bands": [band(k, lab, tone, items) for k, lab, tone, _lo, _hi in GR_BANDS], "groups": groups(items), "total": len(items),
           "older": int((gr_all["date"] < today - pd.Timedelta(days=GR_LOOKBACK - 1)).sum()),
           "today": {"parcels": int(t_today["parcels"].sum()), "entries": len(t_today), "by_type": by_type,
                     "table": table(cols(t_today.sort_values("time", ascending=False)), sort=False, title="At the gate today", fmt=txt) if len(t_today) else table(pd.DataFrame())}}
    # ---- management: the chosen period
    start = today - pd.Timedelta(days=days - 1) if days else d["date"].min()
    w = d[(d["date"] >= start) & (d["date"] <= today)]
    gr = w[w["type"].str.upper() == "GOODS RETURN"]
    pur = w[w["type"].str.upper() == "PURCHASE"]
    kpis = [
        kpi("Parcels in period", int(w["parcels"].sum()), hint=f"{len(w)} entries · {w['transport'].nunique()} transports", id="period"),
        kpi("Goods returns", int(gr["parcels"].sum()), hint=f"{len(gr)} entries · {_pct(int(gr['parcels'].sum()), int(w['parcels'].sum()))}% of parcels", id="goods_return"),
        kpi("Purchase", int(pur["parcels"].sum()), hint=f"{len(pur)} entries from vendors", id="purchase"),
        kpi("Parcels per working day", round(float(w.groupby("date")["parcels"].sum().mean()), 1) if len(w) else 0, hint="average of the days with entries", fmt="dec", id="per_day"),
    ]
    day_list = [today - pd.Timedelta(days=i) for i in range(min(days or 14, 14) - 1, -1, -1)]
    kinds = ["Goods Return", "Purchase", "Other"]
    series = [{"name": kd, "values": [float(w.loc[(w["date"] == x) & (w["type"] == kd), "parcels"].sum()) for x in day_list]} for kd in kinds]
    rest = [float(w.loc[(w["date"] == x) & ~w["type"].isin(kinds), "parcels"].sum()) for x in day_list]
    if any(rest):
        series.append({"name": "Transfer out / other kinds", "values": rest})
    top = lambda df, col, n=10: [{"label": k, "value": int(v)} for k, v in df.groupby(col)["parcels"].sum().sort_values(ascending=False).head(n).items()]
    sg = w.groupby("sender").agg(Entries=("bilty", "count"), Parcels=("parcels", "sum")).reset_index().rename(columns={"sender": "Sender"})
    sg["Goods returns"] = sg["Sender"].map(gr.groupby("sender")["parcels"].sum()).fillna(0).astype(int)
    sg["Purchase"] = sg["Sender"].map(pur.groupby("sender")["parcels"].sum()).fillna(0).astype(int)
    sg = sg.sort_values("Parcels", ascending=False).head(25)
    mgmt = {
        "kpis": kpis, "trend": {"categories": [x.strftime("%d %b") for x in day_list], "series": series},
        "types": top(w, "type"), "transports": top(w, "transport"), "stations": top(w[w["station"] != "(Not Written)"], "station"),
        "senders": table(sg, sort=False, title="Senders with the most parcels", fmt=txt),
        "latest": table(cols(w.sort_values("time", ascending=False).head(150)), sort=False, title="Latest entries", fmt=txt) if len(w) else table(pd.DataFrame()),
    }
    return base | {"ops": ops, "mgmt": mgmt}
