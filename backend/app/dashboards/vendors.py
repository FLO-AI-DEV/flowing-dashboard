"""Vendor visits: the "Purchase visits to vendors" log (tab "25-26" of the "Order to vendors" sheet).

One row per supplier visit or contact. The merchants mark each row: Selected (Yes / No / Reworking), then for a selected
supplier the steps PO DETAILS RECEIVED, Order Placed, PO ISSUED, PO SENT TO VENDOR (YES / NO / PENDING), and the pieces.
The page has two views:

- Operations - how far each supplier has got, who is stuck at which step, what is being reworked, and which suppliers
  were sent a PO but have no purchase order in Easy Trade yet.
- Management - which cities and which ways of finding a supplier actually convert into orders, the pieces promised
  against the pieces really ordered, and the month trend.

Once PO SENT TO VENDOR is Yes the supplier's work moves to the PO tracker, so this page matches each sent supplier
against the Easy Trade order book and shows the handover.
"""
from __future__ import annotations

import pandas as pd

from ..core import month_label, month_sort_key, norm_key, parse_dates, today_ist
from ..tables import kpi, notice, table

TAB = "25-26"
STAGES = [("details", "PO details received"), ("order", "Order placed"), ("issued", "PO issued"), ("sent", "PO sent to vendor")]
STAGE_COL = {"details": "PODETAILSRECEIVED", "order": "ORDERPLACED", "issued": "POISSUED", "sent": "POSENTTOVENDOR"}
LAST_COL = "K"


def _flag(v) -> str:
    t = str(v or "").strip().lower()
    return t if t in ("yes", "no", "pending") else ("yes" if t in ("y", "done", "ok") else "")


def parse_visits(grid: list[list], today=None) -> dict:
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    issues = []
    hi = next((i for i, r in enumerate(grid[:15]) if {"SUPPLIERNAME", "SELECTED"} <= {norm_key(c) for c in r}), None)
    if hi is None:
        issues.append(notice("The Order to vendors tab has no heading row with SUPPLIER NAME and SELECTED, so nothing could be read.", "warning"))
        return {"visits": pd.DataFrame(), "issues": issues}
    head = [norm_key(c) for c in grid[hi]]
    ix = lambda *names: next((head.index(n) for n in names if n in head), None)
    c = {"date": ix("DATE"), "city": ix("CITY"), "supplier": ix("SUPPLIERNAME"), "via": ix("SELECTIONVIA"), "selected": ix("SELECTED"),
         "pcs": ix("NOOFPCS"), "remarks": ix("REMARKS")} | {k: ix(v) for k, v in STAGE_COL.items()}
    rows = []
    for r in grid[hi + 1:]:
        get = lambda k: (str(r[c[k]]).strip() if c.get(k) is not None and c[k] < len(r) and r[c[k]] is not None else "")
        if not get("supplier") or not get("date"):
            continue
        rows.append({k: get(k) for k in c})
    if not rows:
        return {"visits": pd.DataFrame(), "issues": issues}
    d = pd.DataFrame(rows)
    d["date"] = parse_dates(d["date"]).dt.normalize()
    bad = int(d["date"].isna().sum())
    d = d[d["date"].notna()].copy()
    if bad:
        issues.append(notice(f"{bad} row(s) have no readable date and are left out.", "info"))
    d["city"] = d["city"].str.strip().str.title().replace("", "(no city)").replace({"Ahemdabad": "Ahmedabad"})
    d["supplier"] = d["supplier"].str.replace(r"\s+", " ", regex=True).str.strip()
    s = d["selected"].str.strip().str.lower()
    d["sel"] = s.where(s.isin(["yes", "no", "reworking", "pending"]), "")
    for k in STAGE_COL:
        d[k] = d[k].map(_flag)
    d["pcs_n"] = pd.to_numeric(d["pcs"].str.replace(r"[^\d.]", "", regex=True), errors="coerce").fillna(0)
    d["waiting"] = (today - d["date"]).dt.days.clip(lower=0).astype(int)

    def next_step(r):
        if r["sel"] != "yes":
            return ""
        return next((label for k, label in STAGES if r[k] != "yes"), "")

    d["next"] = d.apply(next_step, axis=1)
    d["stuck"] = d["next"] != ""
    d["via_tidy"] = d["via"].map(_via)
    d["month"] = month_label(d["date"])
    unmarked = int(((d["sel"] == "") & (d["date"] >= today - pd.Timedelta(days=60))).sum())
    if unmarked:
        issues.append(notice(f"{unmarked} recent row(s) have no Selected value, so they show as Pending.", "info"))
    return {"visits": d.sort_values("date").reset_index(drop=True), "issues": issues}


def complete_upto(d: pd.DataFrame):
    """The last date before the oldest selected supplier that still has a step open (everything up to it is complete)."""
    if d.empty:
        return None
    open_ = d[d["stuck"]]
    if open_.empty:
        return d["date"].max()
    return open_["date"].min() - pd.Timedelta(days=1)


def _pct(a, b):
    return round(a / b * 100, 1) if b else 0.0


VIA = {"factory visited": "Factory visited", "in-house": "In-house", "in house": "In-house", "whatsapp": "WhatsApp",
       "samples received": "Samples received", "samples rec": "Samples received"}


def _via(v: str) -> str:
    t = " ".join(str(v or "").split()).strip().lower()
    return VIA.get(t, (t[:1].upper() + t[1:]) if t else "(not written)")


def _key(name: str) -> str:
    """Vendor names are typed by hand here and in Easy Trade, so match on letters only, without the bracketed tail."""
    import re
    return re.sub(r"[^A-Z]", "", re.sub(r"\(.*?\)", "", str(name).upper()))[:14]


def _first(name: str) -> str:
    """First word of the name, letters only: the sheet says 'Sajni' where Easy Trade says 'SAJNI (KOLKATA) MSME'."""
    import re
    w = re.split(r"[\s(]+", str(name).strip().upper(), maxsplit=1)[0]
    return re.sub(r"[^A-Z]", "", w)


def handover(d: pd.DataFrame, po: pd.DataFrame | None) -> tuple[pd.DataFrame, dict]:
    """One row per supplier whose PO was sent, with the POs Easy Trade has for it since that visit."""
    sent = d[(d["sel"] == "yes") & (d["sent"] == "yes")].copy()
    if sent.empty:
        return pd.DataFrame(), {"sent": 0, "with_po": 0, "pcs": 0, "value": 0.0, "po_pcs": 0}
    sent["key"] = sent["supplier"].map(_key)
    sent["first"] = sent["supplier"].map(_first)
    rows, with_po, po_pcs, value = [], 0, 0, 0.0
    lines = po.copy() if po is not None and not po.empty else pd.DataFrame()
    if len(lines):
        lines["key"] = lines["vendor"].map(_key)
        lines["first"] = lines["vendor"].map(_first)
    for _, r in sent.sort_values("date").iterrows():
        if len(lines):
            city = str(r["city"]).strip().lower()
            ok_city = lines.apply(lambda x: city in ("", "(no city)") or str(x["city"]).strip().lower() in ("", "(no city)", city)
                                  or city in str(x["vendor"]).lower(), axis=1)
            same = (lines["key"] == r["key"]) | ((lines["first"] == r["first"]) & (len(r["first"]) >= 4) & ok_city)
            mine = lines[same & (lines["order"] >= r["date"] - pd.Timedelta(days=7))]
        else:
            mine = lines
        n_po = int(mine["po"].nunique()) if len(mine) else 0
        pcs = int(mine["qty"].sum()) if len(mine) else 0
        val = float(mine["order_amt"].sum()) if len(mine) else 0.0
        pend = int(mine["pending"].sum()) if len(mine) else 0
        if n_po:
            with_po += 1
            po_pcs += pcs
            value += val
        rows.append({"Supplier": r["supplier"], "City": r["city"], "PO sent on": r["date"].strftime("%d %b %Y"),
                     "Pcs promised": int(r["pcs_n"]), "POs in Easy Trade": n_po, "Pcs ordered": pcs,
                     "Order value": round(val), "Still pending": pend,
                     "Handover": "In the PO tracker" if n_po else "No PO in Easy Trade yet"})
    return pd.DataFrame(rows), {"sent": len(sent), "with_po": with_po, "pcs": int(sent["pcs_n"].sum()),
                                "value": value, "po_pcs": po_pcs}


def _group(d: pd.DataFrame, col: str, name: str) -> pd.DataFrame:
    """Contacted / selected / PO sent and the two conversion rates, for a city or a way of finding the supplier."""
    g = d.groupby(col).apply(lambda x: pd.Series({
        "Contacted": len(x),
        "Selected": int((x["sel"] == "yes").sum()),
        "Reworking": int((x["sel"] == "reworking").sum()),
        "PO sent": int(((x["sel"] == "yes") & (x["sent"] == "yes")).sum()),
        "Pcs promised": int(x.loc[x["sent"] == "yes", "pcs_n"].sum()),
    }), include_groups=False).reset_index()
    g["Selected %"] = (g["Selected"] / g["Contacted"] * 100).round(1)
    g["PO sent %"] = (g["PO sent"] / g["Selected"].where(g["Selected"] > 0) * 100).round(1).fillna(0.0)
    g = g.sort_values("Contacted", ascending=False).rename(columns={col: name})
    return g[[name, "Contacted", "Selected", "Selected %", "Reworking", "PO sent", "PO sent %", "Pcs promised"]]


GROUP_FMT = {"Selected %": "pct", "PO sent %": "pct"}


def _hl(text: str, tone: str | None = None) -> dict:
    return {"text": text, "tone": tone}


def _suppliers(d: pd.DataFrame, hand: pd.DataFrame) -> list[dict]:
    """Every visit as one record, so the page can show who is in which state and open any slice of the donut."""
    et = {}
    if len(hand):
        for r in hand.itertuples(index=False):
            et[(r[0], r[2])] = {"pos": int(r[4]), "pcs": int(r[5]), "value": int(r[6]), "pending": int(r[7])}
    out = []
    for r in d.itertuples():
        if r.sel == "yes":
            status = "waiting" if r.stuck else "sent"
        else:
            status = {"reworking": "rework", "no": "no"}.get(r.sel, "pending")
        lab = r.date.strftime("%d %b %Y")
        out.append({"supplier": r.supplier, "city": r.city, "date": r.date.strftime("%Y-%m-%d"), "visited": lab, "days": int(r.waiting),
                    "status": status, "step": r.next, "remarks": r.remarks, "pcs": int(r.pcs_n), "via": r.via_tidy,
                    "et": et.get((r.supplier, lab)) if status == "sent" else None})
    return out


def _convert(d: pd.DataFrame, col: str) -> dict:
    g = d.groupby(col).apply(lambda x: pd.Series({"Contacted": len(x), "Selected": int((x["sel"] == "yes").sum()),
                                                  "PO sent": int(((x["sel"] == "yes") & ~x["stuck"]).sum())}), include_groups=False)
    g = g.sort_values("Contacted", ascending=False).head(8)
    return {"categories": [str(i) for i in g.index], "series": [{"name": n, "values": [float(v) for v in g[n]]} for n in ("Contacted", "Selected", "PO sent")]}


def vendors_dashboard(data, po_data=None, today=None) -> dict:
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    d = data["visits"]
    empty = table(pd.DataFrame())
    base = {"title": "Vendor visits", "notices": data.get("issues", []), "stages": [l for _, l in STAGES]}
    if d.empty:
        blank_chart = {"categories": [], "series": []}
        return base | {"complete_upto": None, "latest": None,
                       "ops": {"kpis": [], "highlights": [], "funnel": blank_chart, "stuck": blank_chart, "pending": empty,
                               "rework": empty, "nopo": empty, "suppliers": []},
                       "mgmt": {"kpis": [], "highlights": [], "months": blank_chart, "cities": [], "by_city": empty, "by_via": empty,
                                "handover": empty, "convert_via": blank_chart, "convert_city": blank_chart, "sent_stats": {"sent": 0, "with_po": 0}}}
    po = po_data["lines"] if po_data and "lines" in po_data else None
    if po is not None and po_data.get("closed_lines") is not None and len(po_data["closed_lines"]):
        po = pd.concat([po, po_data["closed_lines"]], ignore_index=True)    # a closed PO is still a PO that reached Easy Trade
    hand, hs = handover(d, po)
    sel, rew = d[d["sel"] == "yes"], d[d["sel"] == "reworking"]
    stuck, done = sel[sel["stuck"]], sel[~sel["stuck"]]
    upto = complete_upto(d)

    # ---- operations ------------------------------------------------------------------------------------------
    ops_kpis = [
        kpi("Suppliers contacted", len(d), hint=f"{d['city'].nunique()} cities", id="visits"),
        kpi("Selected", len(sel), hint=f"{_pct(len(sel), len(d))}% of those contacted", id="selected"),
        kpi("Waiting on a step", len(stuck), hint="selected, but a step is still open",
            tone="alert" if len(stuck) else None, id="stuck"),
        kpi("Being reworked", len(rew), hint="samples or colour chart not final", id="rework"),
        kpi("PO sent", len(done), hint=f"{int(done['pcs_n'].sum()):,} pieces, now the PO tracker's work", id="sent"),
    ]
    ops_hl = []
    if len(stuck):
        oldest = stuck.sort_values("date").iloc[0]
        ops_hl.append(_hl(f"{len(stuck)} selected suppliers are waiting on us. The oldest is {oldest['supplier']}, "
                          f"{int(oldest['waiting'])} days at '{oldest['next']}'.", "alert"))
        top_step = stuck["next"].value_counts()
        ops_hl.append(_hl(f"Most of them are stuck at the same step: {top_step.index[0]} ({int(top_step.iloc[0])} suppliers)."))
    else:
        ops_hl.append(_hl("No selected supplier is waiting on a step.", "good"))
    gap = hs["sent"] - hs["with_po"]
    if gap:
        ops_hl.append(_hl(f"{gap} of {hs['sent']} suppliers marked PO sent have no purchase order in Easy Trade yet.", "alert"))
    elif hs["sent"]:
        ops_hl.append(_hl(f"All {hs['sent']} sent POs have turned into purchase orders in Easy Trade.", "good"))
    if len(rew):
        ops_hl.append(_hl(f"{len(rew)} suppliers are reworking samples or a colour chart."))
    stuck_counts = stuck["next"].value_counts()
    funnel_cats = ["Contacted", "Selected", "PO details", "Order placed", "PO issued", "PO sent"]
    funnel_vals = [len(d), len(sel)] + [int((sel[k] == "yes").sum()) for k, _ in STAGES]
    pt = stuck.sort_values("date")
    pending = pd.DataFrame({"Supplier": pt["supplier"], "City": pt["city"], "Visited": pt["date"].dt.strftime("%d %b %Y"),
                            "Days waiting": pt["waiting"], "Waiting for": pt["next"], "Remarks": pt["remarks"]}) if len(pt) else pd.DataFrame()
    rw = rew.sort_values("date")
    rework = pd.DataFrame({"Supplier": rw["supplier"], "City": rw["city"], "Visited": rw["date"].dt.strftime("%d %b %Y"),
                           "Days waiting": rw["waiting"], "Remarks": rw["remarks"]}) if len(rw) else pd.DataFrame()
    nopo = hand[hand["POs in Easy Trade"] == 0].drop(columns=["Pcs ordered", "Order value", "Still pending"]) if len(hand) else pd.DataFrame()
    txt = {c: "text" for c in ("Supplier", "City", "Visited", "Waiting for", "Remarks", "PO sent on", "Handover")}
    t = lambda df, title, fmt=None: table(df, sort=False, title=title, fmt=txt | (fmt or {})) if len(df) else empty

    # ---- management ------------------------------------------------------------------------------------------
    months = {}
    for m, g in d.groupby("month"):
        months[m] = (int((g["sel"] == "yes").sum()), int((g["sel"] == "reworking").sum()), int((g["sel"] == "no").sum()))
    order = sorted(months, key=month_sort_key)
    mgmt_kpis = [
        kpi("Selected", _pct(len(sel), len(d)), fmt="pct", unit="%", hint=f"{len(sel)} of {len(d)} suppliers contacted", id="conv"),
        kpi("Reached a PO", _pct(len(done), len(sel)), fmt="pct", unit="%", hint=f"{len(done)} of {len(sel)} selected suppliers", id="reach"),
        kpi("Pieces promised", hs["pcs"], unit="pcs", hint="on the visits where a PO was sent", id="promised"),
        kpi("Ordered in Easy Trade", round(hs["value"]), fmt="inr", hint=f"{hs['po_pcs']:,} pcs on those suppliers' POs", id="ordered"),
        kpi("Sent, no PO found", hs["sent"] - hs["with_po"], hint="PO sent but nothing in Easy Trade yet",
            tone="alert" if hs["sent"] - hs["with_po"] else None, id="gap"),
    ]
    via = _group(d, "via_tidy", "Found through")
    mgmt_hl = [_hl(f"{len(sel)} of {len(d)} suppliers contacted were selected ({_pct(len(sel), len(d))}%), "
                   f"and {len(done)} of those reached a sent PO ({_pct(len(done), len(sel))}%).")]
    if len(via):
        best = via.sort_values("Selected %", ascending=False).iloc[0]
        mgmt_hl.append(_hl(f"{best['Found through']} works best: {best['Selected %']:.0f}% of those suppliers get "
                           f"selected, against {_pct(len(sel), len(d))}% overall."))
    if hs["sent"]:
        mgmt_hl.append(_hl(f"{hs['pcs']:,} pieces were promised on the sent POs; Easy Trade shows {hs['po_pcs']:,} "
                           f"pieces actually ordered, worth {'Rs %.1f lakh' % (hs['value'] / 1e5)}."))
    cities = _group(d, "city", "City")
    if len(cities) > 1:
        top_city = cities.iloc[0]
        mgmt_hl.append(_hl(f"{top_city['City']} carries {top_city['Contacted']} of {len(d)} visits and "
                           f"{top_city['PO sent']} of the sent POs."))
    return base | {
        "complete_upto": upto.strftime("%d %b %Y") if upto is not None and pd.notna(upto) else None,
        "latest": d["date"].max().strftime("%d %b %Y"),
        "ops": {
            "kpis": ops_kpis,
            "highlights": ops_hl,
            "funnel": {"categories": funnel_cats, "series": [{"name": "Suppliers", "values": [float(v) for v in funnel_vals]}]},
            "stuck": {"categories": [l for _, l in STAGES],
                      "series": [{"name": "Pending", "values": [float(stuck_counts.get(l, 0)) for _, l in STAGES]}]},
            "pending": t(pending, "Selected suppliers with a step still open"),
            "rework": t(rework, "Being reworked"),
            "nopo": t(nopo, "PO sent, but no purchase order in Easy Trade"),
            "suppliers": _suppliers(d, hand),
        },
        "mgmt": {
            "kpis": mgmt_kpis,
            "highlights": mgmt_hl,
            "months": {"categories": order, "series": [
                {"name": "Selected", "values": [float(months[m][0]) for m in order]},
                {"name": "Reworking", "values": [float(months[m][1]) for m in order]},
                {"name": "Not selected", "values": [float(months[m][2]) for m in order]}]},
            "cities": [{"label": k, "value": int(v)} for k, v in d["city"].value_counts().head(8).items()],
            "by_city": table(cities, sort=False, title="By city", fmt={"City": "text"} | GROUP_FMT),
            "by_via": table(via, sort=False, title="By how the supplier was found",
                            fmt={"Found through": "text"} | GROUP_FMT),
            "handover": t(hand, "Every supplier whose PO was sent", {"Order value": "inr"}),
            "convert_via": _convert(d, "via_tidy"), "convert_city": _convert(d, "city"),
            "sent_stats": {"sent": hs["sent"], "with_po": hs["with_po"]},
        },
    }
