"""The Bills without PO and Purchase tracker pages draw their own tiles and cards instead of KPIs and tables. The
assistant reads pages through KPIs and tables, so these add both (same figures, nothing recomputed from the sheet).
"""
from __future__ import annotations

import pandas as pd

from ..tables import kpi, table


def _pcs(n) -> str:
    return f"{int(n):,} pcs"


def bills_view(d: dict) -> dict:
    tiles = (d.get("ops") or {}).get("tiles") or {}
    link, nopo, own = (tiles.get(k) or {} for k in ("link", "nopo", "own"))
    kpis = [
        kpi("Bills to link to a PO", link.get("bills", 0), hint=f"a PO exists in Easy Trade but the bill is not linked to it; "
            f"{_pcs(link.get('pcs', 0))} from {link.get('vendors', 0)} vendors", id="link_bills"),
        kpi("Value to link to a PO", round(link.get("value", 0)), fmt="inr", id="link_value"),
        kpi("Bills with no PO", nopo.get("bills", 0), hint=f"no PO in Easy Trade for this vendor and design; "
            f"{_pcs(nopo.get('pcs', 0))} from {nopo.get('vendors', 0)} vendors", id="nopo_bills"),
        kpi("Value with no PO", round(nopo.get("value", 0)), fmt="inr", id="nopo_value"),
        kpi("FLO Jaipur bills", own.get("bills", 0), hint=f"our own unit's bills, which need no PO; {_pcs(own.get('pcs', 0))}",
            id="own_bills"),
    ]
    rows = []
    vendors = (d.get("ops") or {}).get("vendors") or {}
    for key, what in (("link", "PO exists, not linked"), ("nopo", "No PO"), ("own", "FLO Jaipur")):
        for v in vendors.get(key) or []:
            rows.append({"Vendor": v["vendor"], "City": v["city"], "Status": what, "Bills": len(v["bills"]),
                         "Pieces": v["pcs"], "Value": round(v["value"]), "Oldest bill (days)": v["days"]})
    t = table(pd.DataFrame(rows), sort=False, title="Vendors with bills not linked to a PO",
              fmt={"Vendor": "text", "City": "text", "Status": "text", "Value": "inr"}) if rows else table(None)
    return d | {"kpis": kpis, "vendor_bills": t}


def _split_rows(rows: list[dict], first: str, key: str) -> pd.DataFrame:
    return pd.DataFrame([{first: r[key], "Purchase": r["total"]["value"], "With PO": r["with"]["value"],
                          "PO exists, not linked": r["link"]["value"], "Without PO": r["no"]["value"], "Pieces": r["total"]["pcs"]}
                         for r in rows])


def purchase_view(d: dict) -> dict:
    s = d.get("summary") or {}
    tot, w, li, no = (s.get(k) or {"value": 0, "pcs": 0} for k in ("total", "with", "link", "no"))
    covered = round(w["value"] / tot["value"] * 100, 1) if tot["value"] else 0
    kpis = [
        kpi("Total purchase", tot["value"], fmt="inr", hint=f"{_pcs(tot['pcs'])} on every purchase bill since 1 Oct", id="total"),
        kpi("Purchase with PO", w["value"], fmt="inr", hint=_pcs(w["pcs"]), id="with"),
        kpi("PO exists, not linked", li["value"], fmt="inr", hint=f"{_pcs(li['pcs'])}: a PO exists but the bill was not linked to it",
            id="link"),
        kpi("Purchase without PO", no["value"], fmt="inr", hint=_pcs(no["pcs"]), id="without"),
        kpi("Pieces purchased", tot["pcs"], unit="pcs", id="pcs"),
        kpi("Purchase covered by a PO", covered, fmt="pct", unit="%", id="covered"),
    ]
    rep = [{"Vendor": r["vendor"], "City": r["city"], "Purchase": r["value"], "Pieces": r["pcs"], "Share %": r["share"],
            "Bills": r["bills"], "With PO %": r["po_pct"], "Without PO value": r["gap_val"]} for r in d.get("report") or []]
    months = d.get("months") or []
    out = {"kpis": kpis,
           "vendor_report": table(pd.DataFrame(rep), sort=False, title="Purchase by vendor",
                                  fmt={"Vendor": "text", "City": "text", "Purchase": "inr", "Share %": "pct", "With PO %": "pct",
                                       "Without PO value": "inr"}) if rep else table(None),
           "by_month": table(_split_rows(months, "Month", "month"), sort=False, title="Purchase by month",
                             fmt={"Month": "text"} | {c: "inr" for c in ("Purchase", "With PO", "PO exists, not linked", "Without PO")})
           if months else table(None)}
    for key, label in (("dept", "Department"), ("fabric", "Fabric"), ("pattern", "Cut / pattern"), ("city", "City")):
        mix = (d.get("mix") or {}).get(key) or []
        out[f"by_{key}"] = table(pd.DataFrame([{label: m["name"], "Purchase": m["value"], "Pieces": m["pcs"], "Share %": m["share"]}
                                               for m in mix]), sort=False, title=f"Purchase by {label.lower()}",
                                 fmt={label: "text", "Purchase": "inr", "Share %": "pct"}) if mix else table(None)
    return d | out


def _cards(cards: list[dict], cols: dict[str, str], n: int, title: str, fmt: dict) -> dict:
    rows = [{label: c.get(key) for key, label in cols.items()} for c in cards[:n]]
    return table(pd.DataFrame(rows), sort=False, title=title, fmt=fmt) if rows else table(None)


def inventory_view(d: dict) -> dict:
    """Inventory report (Easy Trade stock): the page draws photo cards; the assistant gets the same figures as KPIs
    and short tables (repeat, stuck, returns) plus the page's own mix and vendor tables."""
    ops, mg = d.get("ops") or {}, d.get("mgmt") or {}
    so = mg.get("stuck_options") or {}
    kpis = list(ops.get("kpis") or []) + list(mg.get("kpis") or []) + [
        kpi("Repeat top-up (pcs)", mg.get("repeat_topup", 0), unit="pcs",
            hint=f"about two months of selling for the {mg.get('repeat_count', 0)} designs to repeat", id="repeat_topup"),
        kpi("Stuck designs", mg.get("stuck_count", 0),
            hint=f"10+ pcs left and no sale for {so.get('idle', 60)}+ days; {int(mg.get('stuck_pcs', 0)):,} pcs", id="stuck_count"),
        kpi("Stuck pieces", mg.get("stuck_pcs", 0), unit="pcs", id="stuck_pcs"),
        kpi("Designs with high shop returns", mg.get("returns_count", 0), hint="10+ bought and 20%+ came back", id="returns_count"),
    ]
    card = {"code": "Design", "vendor": "Vendor", "outfit": "Outfit", "rate": "Rate"}
    money = {"Design": "text", "Vendor": "text", "Outfit": "text", "Rate": "inr", "Stock value": "inr", "Last arrival": "text",
             "Sold %": "pct", "Back %": "pct", "Speed /mo": "dec"}
    out = {
        "options": d.get("options") or {},
        "kpis": kpis,
        "highlights": [h.get("text", "") for h in (mg.get("highlights") or []) + (ops.get("highlights") or [])],
        "repeat": _cards(mg.get("repeat") or [], card | {"sold": "Sold", "sold_pct": "Sold %", "speed": "Speed /mo",
                                                         "stock": "In stock", "topup": "Top up pcs"},
                         15, "Fast movers to repeat (fastest first)", money),
        "stuck": _cards(mg.get("stuck") or [], card | {"stock": "In stock", "value": "Stock value", "idle": "Days without a sale",
                                                       "last_in": "Last arrival"},
                        15, f"Stuck stock (no sale for {so.get('idle', 60)}+ days, biggest value first)", money),
        "returns": _cards(mg.get("returns") or [], card | {"bought": "Bought", "back_pct": "Back %", "stock": "In stock"},
                          10, "Designs shops send back most", money),
        "biggest": _cards(ops.get("biggest") or [], card | {"stock": "In stock", "value": "Stock value", "sold_pct": "Sold %"},
                          10, "Biggest stock holdings", money),
        "by_vendor": mg.get("vendors") or table(None),
        "stock_by_outfit": ops.get("stock_table") or table(None),
    }
    for key, t in (mg.get("mix") or {}).items():
        out[f"mix_{key}"] = t
    return out
