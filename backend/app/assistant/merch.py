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
