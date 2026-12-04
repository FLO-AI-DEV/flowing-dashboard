"""Bills without a PO: the "Bills without PO (Easy Trade)" and "Purchase by month (Easy Trade)" tabs of the
"Order Status (2026-2027)" workbook, both written by the Easy Trade sync.

- Operations: bills the team has to deal with. "PO exists - link it" (a matching open PO line exists, the bill only needs
  linking) and "No PO found" (needs a reason or a PO). FLO (Jaipur) is the own unit and is kept apart.
- Management: how much of what we buy is covered by a PO, month by month, and which vendors have the most uncovered.
"""
from __future__ import annotations

import pandas as pd

from ..core import norm_key, parse_dates, today_ist
from ..tables import notice

BILL_TAB = "Bills without PO (Easy Trade)"
MONTH_TAB = "Purchase by month (Easy Trade)"
BILL_LAST_COL = "W"
MONTH_LAST_COL = "J"
OWN_MARK = "FLO (JAIPUR)"
BILL_COLS = {"entry": ("ENTRYDATE",), "pno": ("EASYTRADEPURCHASENO",), "vbill": ("VENDORBILLNO",), "vendor": ("VENDORNAME",), "city": ("CITY",),
             "item": ("ITEMDESCRIPTION",), "design": ("DESIGNNO",), "qty": ("QTY",), "rate": ("RATE",), "amount": ("AMOUNT",),
             "dept": ("DEPARTMENT",), "status": ("STATUS",), "po": ("MATCHINGPO",), "days": ("DAYSSINCEENTRY",)}
MONTH_COLS = {"month": ("MONTH",), "vendor": ("VENDORNAME",), "city": ("CITY",), "bills": ("BILLS",), "po_pcs": ("WITHPOPCS",), "po_val": ("WITHPOVALUE",),
              "link_pcs": ("POEXISTSNOTLINKEDPCS",), "link_val": ("POEXISTSNOTLINKEDVALUE",), "no_pcs": ("NOPOPCS",), "no_val": ("NOPOVALUE",)}


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(r"[^\d.\-]", "", regex=True), errors="coerce").fillna(0.0)


def _short(v: str) -> str:
    return str(v).split("(")[0].strip().title() or str(v)


def _is_own(v: str) -> bool:
    return OWN_MARK in str(v).upper()


def _rows(grid, cols, need):
    hi = next((i for i, r in enumerate(grid[:5]) if need <= {norm_key(c) for c in r}), None)
    if hi is None:
        return None
    head = [norm_key(c) for c in grid[hi]]
    ix = {k: next((head.index(n) for n in names if n in head), None) for k, names in cols.items()}
    out = []
    for r in grid[hi + 1:]:
        g = lambda k: (str(r[ix[k]]).strip() if ix[k] is not None and ix[k] < len(r) and r[ix[k]] is not None else "")
        if not g("vendor"):
            continue
        out.append({k: g(k) for k in ix})
    return out


def parse_bills(grid: list[list]) -> dict:
    rows = _rows(grid, BILL_COLS, {"VENDORNAME", "QTY", "STATUS"})
    if rows is None:
        return {"lines": pd.DataFrame(), "issues": [notice("The Bills without PO tab has no heading row. Run the Easy Trade sync once.", "warning")]}
    if not rows:
        return {"lines": pd.DataFrame(), "issues": []}
    d = pd.DataFrame(rows)
    d["entry"] = parse_dates(d["entry"]).dt.normalize()
    for k in ("qty", "rate", "amount", "days"):
        d[k] = _num(d[k])
    d["vendor"] = d["vendor"].str.replace(r"\s+", " ", regex=True).str.strip()
    d["short"] = d["vendor"].map(_short)
    d["own"] = d["vendor"].map(_is_own)
    d["link"] = d["status"].str.lower().str.startswith("po exists")
    d["city"] = d["city"].str.title().replace("", "(no city)")
    return {"lines": d.reset_index(drop=True), "issues": []}


def parse_months(grid: list[list]) -> pd.DataFrame:
    rows = _rows(grid, MONTH_COLS, {"MONTH", "VENDORNAME", "NOPOVALUE"})
    if not rows:
        return pd.DataFrame()
    d = pd.DataFrame(rows)
    for k in ("bills", "po_pcs", "po_val", "link_pcs", "link_val", "no_pcs", "no_val"):
        d[k] = _num(d[k])
    d["when"] = pd.to_datetime(d["month"].str.strip(), format="%b%Y", errors="coerce")
    d["own"] = d["vendor"].map(_is_own)
    d["short"] = d["vendor"].map(_short)
    return d[d["when"].notna()].reset_index(drop=True)


def _line(r) -> dict:
    return {"design": r["design"], "item": r["item"], "qty": int(r["qty"]), "rate": float(r["rate"]), "amount": float(r["amount"]),
            "po": r["po"] if r["link"] else "", "status": "link" if r["link"] else "nopo"}


def _vendors(d: pd.DataFrame) -> list[dict]:
    out = []
    for v, g in d.groupby("vendor", sort=False):
        bills = []
        for (pno, vb), b in g.groupby(["pno", "vbill"], sort=False):
            bills.append({"no": pno, "vbill": vb, "date": b["entry"].min().strftime("%d %b %Y") if b["entry"].notna().any() else "",
                          "days": int(b["days"].max()), "pcs": int(b["qty"].sum()), "value": float(b["amount"].sum()),
                          "po": next((p for p in b["po"] if p), ""), "lines": [_line(r) for _, r in b.iterrows()]})
        bills.sort(key=lambda x: -x["days"])
        out.append({"vendor": "FLO Jaipur" if _is_own(v) else g["short"].iloc[0], "full": v, "city": g["city"].iloc[0], "bills": bills, "pcs": int(g["qty"].sum()),
                    "value": float(g["amount"].sum()), "days": int(g["days"].max())})
    out.sort(key=lambda x: -x["days"])
    return out


def _tile(d: pd.DataFrame) -> dict:
    return {"lines": int(len(d)), "bills": int(d[["pno", "vbill"]].drop_duplicates().shape[0]) if len(d) else 0, "pcs": int(d["qty"].sum()),
            "value": float(d["amount"].sum()), "vendors": int(d["vendor"].nunique())}


def _operations(d: pd.DataFrame) -> dict:
    team = d[~d["own"]]
    link, nopo, own = team[team["link"]], team[~team["link"]], d[d["own"]]
    return {"tiles": {"link": _tile(link), "nopo": _tile(nopo), "own": _tile(own)},
            "vendors": {"link": _vendors(link), "nopo": _vendors(nopo), "own": _vendors(own)}}


def _blank_ops():
    z = {"lines": 0, "bills": 0, "pcs": 0, "value": 0.0, "vendors": 0}
    return {"tiles": {"link": z, "nopo": z, "own": z}, "vendors": {"link": [], "nopo": [], "own": []}}


def _split(m: pd.DataFrame) -> dict:
    po_v, li_v, no_v = float(m["po_val"].sum()), float(m["link_val"].sum()), float(m["no_val"].sum())
    po_p, li_p, no_p = float(m["po_pcs"].sum()), float(m["link_pcs"].sum()), float(m["no_pcs"].sum())
    tv, tp = po_v + li_v + no_v, po_p + li_p + no_p
    return {"po_val": po_v, "link_val": li_v, "no_val": no_v, "total_val": tv, "po_pcs": po_p, "link_pcs": li_p, "no_pcs": no_p, "total_pcs": tp,
            "pct_val": po_v / tv * 100 if tv else 0.0, "pct_pcs": po_p / tp * 100 if tp else 0.0}


def _management(m: pd.DataFrame) -> dict:
    if m.empty:
        return {"summary": None, "months": [], "vendors": [], "own": None}
    team, own = m[~m["own"]], m[m["own"]]
    months = []
    for w, g in sorted(team.groupby("when"), key=lambda x: x[0]):
        months.append({"month": w.strftime("%b %Y")} | _split(g))
    vend = []
    for v, g in team.groupby("short"):
        s = _split(g)
        s["vendor"], s["city"] = v, g["city"].iloc[0]
        if s["link_val"] + s["no_val"] > 0:
            vend.append(s)
    vend.sort(key=lambda x: -(x["link_val"] + x["no_val"]))
    return {"summary": _split(team), "months": months, "vendors": vend[:12], "own": _split(own) if len(own) else None}


def bills_dashboard(bills: dict, months: pd.DataFrame, today=None) -> dict:
    d = bills["lines"]
    notices = list(bills.get("issues", []))
    base = {"title": "Bills without PO", "notices": notices}
    if d.empty and months.empty:
        return base | {"loaded": None, "ops": _blank_ops(), "mgmt": _management(months)}
    ops = _blank_ops() if d.empty else _operations(d)
    first = d["entry"].min() if len(d) else None
    loaded = {"lines": int(len(d)), "first": first.strftime("%d %b %Y") if first is not None and pd.notna(first) else None}
    notices.append(notice("The sheet is refreshed from Easy Trade every 30 minutes. A bill leaves this list when it is linked to a PO in Easy Trade.", "info"))
    return base | {"loaded": loaded, "notices": notices, "ops": ops, "mgmt": _management(months)}
