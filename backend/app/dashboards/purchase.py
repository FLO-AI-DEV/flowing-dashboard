"""Purchase tracker: the "Purchase (Easy Trade)" tab of the "Order Status (2026-2027)" workbook (every purchase bill line since
1 October, with or without a PO, written by the Easy Trade sync).

One page, three switches: Total purchase / With PO / Without PO. It shows where the money stands, the vendors, month by month and the
mix (range, fabric, cut, city). FLO Jaipur is a vendor like any other, so it is part of every total and can be picked or unpicked.
"""
from __future__ import annotations

import pandas as pd

from ..core import month_label, month_sort_key, norm_key, parse_dates
from ..tables import notice

TAB = "Purchase (Easy Trade)"
LAST_COL = "Q"
NEEDED = {"VENDORNAME", "QTY", "POSTATUS"}
COLS = {"date": ("PURCHASEDATE",), "pno": ("EASYTRADEPURCHASENO",), "vbill": ("VENDORBILLNO",), "vendor": ("VENDORNAME",), "city": ("CITY",),
        "item": ("ITEMDESCRIPTION",), "category": ("CATEGORY",), "design": ("DESIGNNO",), "qty": ("QTY",), "rate": ("RATE",), "amount": ("AMOUNT",),
        "dept": ("DEPARTMENT",), "fabric": ("FABRIC",), "pattern": ("PATTERN",), "status": ("POSTATUS",), "po": ("PONO",)}
FILTERS = [("vendor", "short", "Vendor"), ("city", "city", "City"), ("month", "month", "Month"), ("dept", "dept", "Department"),
           ("fabric", "fabric", "Fabric"), ("pattern", "pattern", "Cut / pattern")]
MODES = ("total", "with", "without")


def _n(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(r"[^\d.\-]", "", regex=True), errors="coerce").fillna(0.0)


def _short(v: str) -> str:
    return str(v).split("(")[0].strip().title() or str(v)


def parse_purchase(grid: list[list]) -> dict:
    hi = next((i for i, r in enumerate(grid[:5]) if NEEDED <= {norm_key(c) for c in r}), None)
    if hi is None:
        return {"lines": pd.DataFrame(), "issues": [notice("The Purchase tab has no heading row. Run the Easy Trade sync once.", "warning")]}
    head = [norm_key(c) for c in grid[hi]]
    ix = {k: next((head.index(n) for n in names if n in head), None) for k, names in COLS.items()}
    rows = []
    for r in grid[hi + 1:]:
        g = lambda k: (str(r[ix[k]]).strip() if ix[k] is not None and ix[k] < len(r) and r[ix[k]] is not None else "")
        if not g("vendor"):
            continue
        rows.append({k: g(k) for k in ix})
    if not rows:
        return {"lines": pd.DataFrame(), "issues": []}
    d = pd.DataFrame(rows)
    d["date"] = parse_dates(d["date"]).dt.normalize()
    for k in ("qty", "rate", "amount"):
        d[k] = _n(d[k])
    d["month"] = month_label(d["date"])
    d["vendor"] = d["vendor"].str.replace(r"\s+", " ", regex=True).str.strip()
    d["short"] = d["vendor"].map(_short)
    for k, blank in (("city", "(no city)"), ("dept", "(no department)"), ("fabric", "(no fabric)"), ("pattern", "(no pattern)")):
        d[k] = d[k].str.strip().str.title().replace("", blank)
    s = d["status"].str.lower()
    d["kind"] = s.map(lambda x: "with" if x.startswith("with") else ("link" if x.startswith("po exists") else "no"))
    return {"lines": d.reset_index(drop=True), "issues": []}


def options(d: pd.DataFrame, f: dict | None = None) -> dict:
    """What can be picked in each box: the values among the lines the OTHER boxes leave (Jaipur chosen -> only Jaipur vendors).
    A box never narrows by its own choice, and a value already chosen stays in its list."""
    out = {}
    for key, col, _l in FILTERS:
        rest = {k: v for k, v in (f or {}).items() if k != key}
        vals = (set(apply_filters(d, rest)[col].dropna()) | {v for v in (f or {}).get(key, []) if v}) - {""}
        out[key] = [str(v) for v in sorted(vals, key=month_sort_key if key == "month" else str.lower)]
    return out


def apply_filters(d: pd.DataFrame, f: dict) -> pd.DataFrame:
    for key, col, _l in FILTERS:
        want = [v for v in (f or {}).get(key, []) if v]
        if want:
            d = d[d[col].isin(want)]
    return d.copy()


def _split(d: pd.DataFrame) -> dict:
    out = {}
    for k in ("with", "link", "no"):
        g = d[d["kind"] == k]
        out[k] = {"value": round(float(g["amount"].sum())), "pcs": int(g["qty"].sum())}
    out["total"] = {"value": round(float(d["amount"].sum())), "pcs": int(d["qty"].sum())}
    return out


def _mix(d: pd.DataFrame) -> tuple[dict, dict]:
    mix, mix_pcs = {}, {}
    tot_v, tot_p = float(d["amount"].sum()) or 1.0, float(d["qty"].sum()) or 1.0
    for key, col in (("dept", "dept"), ("fabric", "fabric"), ("pattern", "pattern"), ("city", "city")):
        agg = d.groupby(col).agg(value=("amount", "sum"), pcs=("qty", "sum"))
        blank = agg[agg.index.map(lambda x: str(x).startswith("(no"))]
        agg = agg[agg.index.map(lambda x: not str(x).startswith("(no"))]
        for out, by, tot in ((mix, "value", tot_v), (mix_pcs, "pcs", tot_p)):
            g = agg.sort_values(by, ascending=False)
            row = lambda k, r: {"name": str(k), "value": round(float(r["value"])), "pcs": int(r["pcs"]), "share": round(float(r[by]) / tot * 100, 1)}
            rows = [row(k, r) for k, r in g.head(7).iterrows()]
            rest = g.iloc[7:]
            if len(rest) and float(rest[by].sum()) > 0:
                rows.append({"name": "Everything else", "value": round(float(rest["value"].sum())), "pcs": int(rest["pcs"].sum()),
                             "share": round(float(rest[by].sum()) / tot * 100, 1), "rest": [row(k, r) for k, r in rest.iterrows() if float(r[by]) > 0]})
            # purchase lines whose design has no fabric / cut / range in Easy Trade: shown as one grey piece so the strip adds up to 100%
            for k, r in blank.iterrows():
                if float(r[by]) > 0:
                    rows.append(row(k, r))
            out[key] = rows
    return mix, mix_pcs


MISSING = (("fabric", "(no fabric)"), ("pattern", "(no pattern)"), ("dept", "(no department)"))
MISSING_CAP = 300


def _missing(d: pd.DataFrame) -> dict:
    """Designs whose fabric / cut / range is empty in Easy Trade, with the bills and POs they were bought on, biggest first.
    The fix is made once per design in the Easy Trade design master, so one row per design."""
    out = {}
    for key, blank in MISSING:
        g = d[d[key] == blank]
        rows = []
        if len(g):
            g = g.assign(_k=g["design"].where(g["design"] != "", g["item"]))
            for k, x in g.groupby("_k"):
                bills = []
                for pno, b in x.groupby("pno", sort=False):
                    kind = b["kind"].iloc[0]
                    bills.append({"bill": b["vbill"].iloc[0], "et": pno, "po": b["po"].iloc[0] if kind == "with" else "", "kind": kind,
                                  "date": b["date"].iloc[0].strftime("%d %b") if pd.notna(b["date"].iloc[0]) else ""})
                rows.append({"design": str(k), "item": x["item"].iloc[0], "vendor": x["short"].iloc[0], "qty": int(x["qty"].sum()),
                             "amount": round(float(x["amount"].sum())), "n_bills": len(bills), "bills": bills[:4]})
            rows.sort(key=lambda r: -r["amount"])
        out[key] = {"designs": len(rows), "value": round(float(g["amount"].sum())) if len(g) else 0, "pcs": int(g["qty"].sum()) if len(g) else 0,
                    "rows": rows[:MISSING_CAP]}
    return out


def purchase_dashboard(data: dict, filters: dict | None = None, mode: str = "total") -> dict:
    mode = mode if mode in MODES else "total"
    all_lines = data["lines"]
    base = {"title": "Purchase tracker", "mode": mode, "notices": list(data.get("issues", []))}
    empty_split = {k: {"value": 0, "pcs": 0} for k in ("with", "link", "no", "total")}
    if all_lines.empty:
        return base | {"loaded": None, "options": {k: [] for k, _c, _l in FILTERS}, "summary": empty_split, "report": [], "months": [], "mix": {}, "mix_pcs": {}, "missing": {}}
    f = apply_filters(all_lines, filters or {})
    d = f if mode == "total" else (f[f["kind"] == "with"] if mode == "with" else f[f["kind"] != "with"])
    notices = list(base["notices"])
    if f.empty:
        notices.append(notice("Nothing matches the filters you picked. Clear one of them to see purchases again.", "info"))
    dates = all_lines["date"].dropna()
    loaded = {"lines": int(len(all_lines)), "shown": int(len(f)), "bills": int(all_lines["pno"].nunique()),
              "first": dates.min().strftime("%d %b %Y") if len(dates) else None, "last": dates.max().strftime("%d %b %Y") if len(dates) else None}
    report = []
    tot = float(d["amount"].sum()) or 1.0
    for v, g in d.groupby("short"):
        fv = f[f["short"] == v]
        allv = float(fv["amount"].sum()) or 1.0
        report.append({"vendor": v, "city": g["city"].iloc[0], "value": round(float(g["amount"].sum())), "pcs": int(g["qty"].sum()),
                       "share": round(float(g["amount"].sum()) / tot * 100, 1), "bills": int(g["pno"].nunique()),
                       "po_pct": round(float(fv.loc[fv["kind"] == "with", "amount"].sum()) / allv * 100),
                       "gap_val": round(float(fv.loc[fv["kind"] != "with", "amount"].sum())), "gap_pcs": int(fv.loc[fv["kind"] != "with", "qty"].sum())})
    report.sort(key=lambda r: -r["value"])
    months = []
    for m in sorted(set(d["month"]) - {"(NO DATE)"}, key=month_sort_key):
        g = d[d["month"] == m]
        months.append({"month": m} | {k: v for k, v in _split(g).items()})
    mix, mix_pcs = _mix(d)
    return base | {"loaded": loaded, "options": options(all_lines, filters), "notices": notices, "summary": _split(f), "mode_summary": _split(d),
                   "report": report[:15], "months": months, "mix": mix, "mix_pcs": mix_pcs, "missing": _missing(d)}
