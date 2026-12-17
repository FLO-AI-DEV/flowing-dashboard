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
from .chase import _digits, band, days_between, groups, phone_of

OWN = "FLO WING"                 # our own vehicle: no bilty
BILTY_BOXES = [("0-3", "0–3 days", 0, 3), ("4-7", "4–7 days", 4, 7), ("8-15", "8–15 days", 8, 15), ("16+", "16+ days", 16, None)]
BOX_KEYS = [k for k, *_ in BILTY_BOXES]
PARCEL_WINDOWS = {"7d": ("Last 7 days", 7), "30d": ("Last 30 days", 30), "90d": ("Last 90 days", 90), "all": ("Everything in the sheet", None)}
DEFAULT_PARCEL_WINDOW = "30d"
MAX_PARCELS_PER_ENTRY = 100      # a bigger number in "no of parcel" is a typed bilty / phone number, not a parcel count

DATA_TAB, PENDING_PARCEL_TAB, PENDING_BILTY_TAB = "data sheet", "pending parcel", "PENDING BILTY"
DISPATCHED_TAB, CONTACT_TAB = "Dispatch parcel", "ALL CONTACT"
FUNNEL_TAB = "Funnel"           # written by the office-PC sync: per bill date, bills / scanned / handed over / LR in Easy Trade (history, Oct 2026 onward)
TRACKER_TAB = "Bill tracker"    # written by the office-PC sync: one row per OPEN bill, with its stage (Easy Trade scan / LR + the team's Dispatch parcel tab)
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
DISPATCH_BANDS = [("s", "Waiting for scan", "warn"), ("d0", "Scanned today, waiting", "good"), ("d1", "Scanned yesterday, waiting", "warn"), ("d2", "Scanned 2+ days ago, waiting", "bad")]
BILTY_TONE = {"0-3": "good", "4-7": "warn", "8-15": "bad", "16+": "bad"}
NO_TRANSPORT = "(transport not written)"


def parse_funnel(grid: list[list] | None) -> pd.DataFrame:
    """Funnel tab -> one row per bill date: bills, scanned, handed, lr, hand, own and (newer sync) how scanned / handed split by hand and FLO WING."""
    cols = ["date", "bills", "scanned", "handed", "lr", "hand", "own", "s_hand", "s_own", "h_hand", "h_own"]
    if not grid or len(grid) < 2:
        return pd.DataFrame(columns=cols)
    f = pd.DataFrame(_cells(grid, 11), columns=cols)
    f["date"] = parse_dates(f["date"]).dt.normalize()
    f = f[f["date"].notna()].copy()
    for k in cols[1:]:
        f[k] = _num(f[k])
    f.attrs["split"] = len(grid[0]) >= 11                                   # an older sync has no split columns
    return f.reset_index(drop=True)


def parse_tracker(grid: list[list] | None) -> pd.DataFrame:
    """Bill tracker tab -> one row per open bill. Empty frame when the tab is missing."""
    cols = ["bill", "date", "party", "mobile", "transport", "tphone", "qty", "amount", "boxes", "scanned", "picked", "picked_on", "lr", "lr_date", "lr_at", "stage", "days", "hold", "bilty"]
    if not grid or len(grid) < 2:
        return pd.DataFrame(columns=cols)
    t = pd.DataFrame(_cells(grid, 19), columns=cols)
    t["bill"] = _clean(t["bill"])
    t = t[t["bill"] != ""].copy()
    t["date"] = parse_dates(t["date"]).dt.normalize()
    t = t[t["date"].notna()].copy()
    for k in ("party", "transport", "scanned", "picked", "lr", "stage", "hold", "bilty"):
        t[k] = _clean(t[k])
    t["picked_on"] = parse_dates(t["picked_on"]).dt.normalize()
    for k in ("qty", "amount", "boxes", "days"):
        t[k] = _num(t[k])
    return t.reset_index(drop=True)


def parse_dispatch(data_grid: list[list], parcel_grid: list[list], bilty_grid: list[list], today=None, dispatched_grid: list[list] | None = None,
                   tracker_grid: list[list] | None = None, funnel_grid: list[list] | None = None) -> dict:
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
            "dispatched": dd.reset_index(drop=True), "tracker": parse_tracker(tracker_grid), "funnel": parse_funnel(funnel_grid), "issues": issues}


TRACKER_SCOPES = [("open", "All open bills"), ("today", "Today"), ("7d", "Last 7 days"), ("14d", "Last 14 days")]


def tracker_block(t: pd.DataFrame, scope: str = "open", today=None) -> dict | None:
    """The current picture, straight from the Bill tracker tab (every open bill, whatever day it was billed): four steps and one alert.
    Billed -> scanned for dispatch (Easy Trade) -> handed over to logistics (the team's Dispatch parcel tab) -> bilty received (LR in Easy Trade, or the bilty tab).
    A bill leaves the tracker a week after its LR, so these are open bills only."""
    if t is None or t.empty:
        return None
    t = t[t["stage"] != "Cancelled"]
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    allt = t
    if scope == "today":
        t = t[t["date"] == t.loc[t["date"] <= today, "date"].max()]            # the latest billing day (a Sunday shows Saturday)
    elif scope in ("7d", "14d"):
        t = t[t["date"] > today - pd.Timedelta(days=int(scope[:-1]))]
    if t.empty:
        return None
    n = len(t)
    own = t["transport"].str.upper().eq(OWN)
    hand = t["stage"].eq("By hand (no LR)")
    sent = ~own & ~hand                                                     # goes by transport: it is handed over and gets a bilty
    scanned = t["scanned"] != ""
    got = (t["lr"] != "") | t["bilty"].str.lower().eq("yes")
    handed = t["picked"].str.lower().eq("yes") | got                        # an LR or bilty means it left, even if nobody typed it on the Dispatch parcel tab
    unscanned = handed & ~scanned & sent
    n_sent = int(sent.sum())
    hand_only = hand & ~own
    s_nh_sent, s_nh_other, h_ns_all = int((scanned & ~handed & ~hand_only).sum()), int((scanned & ~handed & hand_only).sum()), int((handed & ~scanned).sum())
    recon = (f"Scanned {int(scanned.sum()):,} − handed over {int(handed.sum()):,} = {int(scanned.sum() - handed.sum()):,}: {s_nh_sent} scanned and waiting for pickup, "
             f"{s_nh_other} by hand (never picked up), less {h_ns_all} handed over without a scan.")
    to_logistics = int((handed & sent).sum())                              # bilty comes only for parcels a transporter has; by hand and FLO WING have none
    recon += (f"\nBilty received {int((got & sent).sum()):,} of {to_logistics:,} handed over to logistics (by hand and FLO WING have no bilty): "
              f"{int((sent & handed & ~got).sum())} still to come.")
    # the handover rhythm, always over every open bill: what is waiting for pickup now, and what went out today / yesterday
    a_own = allt["transport"].str.upper().eq(OWN)
    a_hand = allt["stage"].eq("By hand (no LR)") & ~a_own
    a_got = (allt["lr"] != "") | allt["bilty"].str.lower().eq("yes")
    a_handed = allt["picked"].str.lower().eq("yes") | a_got
    wait_pick = (allt["scanned"] != "") & ~a_handed & ~a_hand
    scan_day = parse_dates(allt["scanned"].str.slice(0, 10)).dt.normalize()
    wp_today = int((wait_pick & (allt["date"] == today)).sum())
    done_today, done_yday = int((allt["picked_on"] == today).sum()), int((allt["picked_on"] == today - pd.Timedelta(days=1)).sum())
    left_yday = int((wait_pick & (scan_day < today)).sum())                  # scanned by yesterday and still not out: what yesterday did not manage
    todo_today = done_today + int(wait_pick.sum())
    todo_yday = done_yday + left_yday
    handover = [
        kpi("Handed over today", f"{done_today} / {todo_today}", fmt="text", hint=f"estimate: {todo_today - done_today} still to go · {wp_today} billed today + {int(wait_pick.sum()) - wp_today} older, scanned and waiting",
            tone="warn" if todo_today - done_today else None, id="h_today"),
        kpi("Handed over yesterday", f"{done_yday} / {todo_yday}", fmt="text", hint=f"{left_yday} of yesterday's still waiting" if left_yday else "everything ready yesterday went out", tone="warn" if left_yday else None, id="h_yday"),
    ]
    x = t[unscanned].sort_values(["date", "bill"], ascending=[False, False])
    d = pd.DataFrame({"Bill": x["bill"], "Bill date": x["date"].dt.strftime("%d %b"), "Party": x["party"], "Transport": x["transport"], "Boxes": x["boxes"].astype(int), "Stage": x["stage"]})
    byhand = hand & ~own

    def split(mask: pd.Series) -> list[dict]:
        """Where a count goes: to a logistics transporter, by hand, or on our own FLO WING vehicle."""
        return [{"label": "Logistics", "value": int((mask & ~own & ~byhand).sum())}, {"label": "By hand", "value": int((mask & byhand).sum())}, {"label": "FLO WING", "value": int((mask & own).sum())}]

    kpis = [
        kpi("Billed", n, hint="open bills", id="f_billed"),
        kpi("Scanned for dispatch", int(scanned.sum()), hint=f"{_pct(int(scanned.sum()), n)}% of billed · Easy Trade", id="f_scanned"),
        kpi("Handed over to logistics", int(handed.sum()), hint=f"{_pct(int(handed.sum()), n)}% of billed · Dispatch parcel tab or LR", id="f_handed"),
        kpi("Bilty received", int((got & sent).sum()), hint=f"{_pct(int((got & sent).sum()), int((handed & sent).sum()))}% of the {int((handed & sent).sum()):,} handed over to logistics", id="f_bilty"),
    ]
    for k, m in zip(kpis, (pd.Series(True, index=t.index), scanned, handed)):
        k["parts"] = split(m)
    return {"kpis": kpis, "recon": recon, "handover": handover, "unscanned": {"count": int(unscanned.sum()), "table": table(d.reset_index(drop=True), sort=False, title="Handed over, not scanned", fmt={c: "text" for c in d.columns if c != "Boxes"})}}


def history_months(f: pd.DataFrame | None) -> list[tuple[str, str]]:
    if f is None or f.empty:
        return []
    return [(k, _month_label(k)) for k in sorted(f["date"].dt.strftime("%Y-%m").unique(), reverse=True)]


PERIODS = [("today", "Today"), ("yesterday", "Yesterday"), ("7d", "Last 7 days"), ("30d", "Last 30 days"), ("all", "All since October")]


def _select_days(f: pd.DataFrame, period: str, today) -> tuple[pd.DataFrame, str]:
    today = pd.Timestamp(today).normalize()
    d = f["date"]
    if period == "today":
        day = d[d <= today].max()
        return f[d == day], ("Today" if day == today else f"Latest billing day, {day.strftime('%d %b')}")
    if period == "yesterday":
        y = today - pd.Timedelta(days=1)
        return f[d == y], f"Yesterday, {y.strftime('%d %b')}"
    if period in ("7d", "30d"):
        n = int(period[:-1])
        return f[d > today - pd.Timedelta(days=n)], f"Last {n} days"
    if period == "all":
        return f, "All since October"
    if "_" in period:                                                      # a custom range: 2026-12-01_2026-12-10
        try:
            a, b = (pd.Timestamp(x) for x in period.split("_", 1))
            return f[(d >= a) & (d <= b)], f"{a.strftime('%d %b')} – {b.strftime('%d %b %Y')}"
        except Exception:                                                  # noqa: BLE001
            pass
    return f[d.dt.strftime("%Y-%m") == period], _month_label(period) if len(period) == 7 else period


def period_block(f: pd.DataFrame | None, period: str, today, tracker: pd.DataFrame | None) -> dict | None:
    """From bill to transport for the bills made in the chosen period (read from the sync's per-day Funnel tab, which keeps closed bills too):
    billed -> scanned for dispatch -> handed over to logistics -> bilty received, each split Logistics | By hand | FLO WING.
    The handover strip and the 'handed over without a scan' list come from the Bill tracker (open bills)."""
    if f is None or f.empty:
        return None
    sel, label = _select_days(f, period, today)
    tb = tracker_block(tracker, "open", today) if tracker is not None and not tracker.empty else None
    months_tbl = _funnel_months(f)
    out = {"title": f"Where the bills are · {label}", "months": months_tbl, "handover": tb["handover"] if tb else None, "unscanned": tb["unscanned"] if tb else {"count": 0, "table": table(pd.DataFrame())},
           "note": "Bills made in this period and how far they have got, closed bills included (Easy Trade scans and LRs, the Dispatch parcel tab for hand-overs). History starts October 2026, when scanning began.",
           "kpis": [], "recon": ""}
    if sel.empty:
        return out
    n = int(sel["bills"].sum())
    sc, hd, lr = (int(sel[k].sum()) for k in ("scanned", "handed", "lr"))
    hand, own = int(sel["hand"].sum()), int(sel["own"].sum())
    split = f.attrs.get("split", False)

    def parts(total: int, h: int, o: int):
        return [{"label": "Logistics", "value": total - h - o}, {"label": "By hand", "value": h}, {"label": "FLO WING", "value": o}] if split else None

    s_h, s_o, h_h, h_o = (int(sel[k].sum()) for k in ("s_hand", "s_own", "h_hand", "h_own"))
    to_log = hd - h_h - h_o if split else max(hd - hand - own, lr)         # parcels a transporter has: only these get a bilty
    kpis = [
        kpi("Billed", n, hint=f"{int(sel['date'].nunique())} billing day{'s' if sel['date'].nunique() != 1 else ''}", id="f_billed"),
        kpi("Scanned for dispatch", sc, hint=f"{_pct(sc, n)}% of billed · Easy Trade", id="f_scanned"),
        kpi("Handed over to logistics", hd, hint=f"{_pct(hd, n)}% of billed · Dispatch parcel tab or LR", id="f_handed"),
        kpi("Bilty received", lr, hint=f"{_pct(lr, to_log)}% of the {to_log:,} handed over to logistics", id="f_bilty"),
    ]
    for k, (t, h, o) in zip(kpis, ((n, hand, own), (sc, s_h, s_o), (hd, h_h, h_o), (0, 0, 0))):
        if k["id"] != "f_bilty" and (p := parts(t, h, o)):
            k["parts"] = p
    out["kpis"] = kpis
    gap = sc - hd
    line = ""
    if tracker is not None and not tracker.empty and gap > 0:               # where the scanned-but-not-handed-over bills of this period are now, by when they were scanned
        t = tracker[~tracker["stage"].str.startswith("Cancel")]
        t = t[t["date"].isin(sel["date"])]
        out_ = t["picked"].str.lower().eq("yes") | (t["lr"] != "") | t["bilty"].str.lower().eq("yes")
        w = t[(t["scanned"] != "") & ~out_ & ~(t["stage"].eq("By hand (no LR)") & ~t["transport"].str.upper().eq(OWN))]
        sd = (pd.Timestamp(today).normalize() - parse_dates(w["scanned"].str.slice(0, 10)).dt.normalize()).dt.days
        a, b, c = int((sd <= 0).sum()), int((sd == 1).sum()), int((sd >= 2).sum())
        rest = gap - (a + b + c)
        line = (f"Scanned {sc:,} − handed over {hd:,} = {gap:,}: {a} scanned today and waiting for pickup, {b} scanned yesterday, {c} scanned earlier"
                + (f", {rest} by hand or otherwise not in the list." if rest > 0 else f", less {-rest} handed over without being scanned." if rest < 0 else ".") + "\n")
    out["recon"] = line + f"Bilty received {lr:,} of {to_log:,} handed over to logistics (by hand and FLO WING have no bilty): {max(to_log - lr, 0):,} still to come."
    return out


def _funnel_months(f: pd.DataFrame) -> dict:
    g = f.assign(m=f["date"].dt.strftime("%Y-%m")).groupby("m").sum(numeric_only=True).sort_index(ascending=False)
    rows = pd.DataFrame({"Month": [_month_label(k) for k in g.index], "Billed": g["bills"].astype(int).values, "Scanned": g["scanned"].astype(int).values,
                         "Handed over": g["handed"].astype(int).values, "Bilty received": g["lr"].astype(int).values,
                         "By hand": g["hand"].astype(int).values, "FLO WING": g["own"].astype(int).values})
    tot = {"Month": "All since October"} | {c: int(rows[c].sum()) for c in rows.columns if c != "Month"}
    return table(pd.concat([rows, pd.DataFrame([tot])], ignore_index=True), sort=False, title="Month by month", fmt={"Month": "text"})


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


def _tracker_chase(t: pd.DataFrame, contacts: dict | None, today):
    """Who to chase, from the Bill tracker. "Billed, not dispatched": every bill not handed over yet: not scanned yet, or scanned and waiting for pickup (by age).
    "Bilty still to come": handed over, no bilty yet, counted from the day it was handed over. By hand and FLO WING bills are never chased."""
    cancelled = int((t["stage"] == "Cancelled").sum())
    own = t["transport"].str.upper().eq(OWN)
    hand_only = t["stage"].eq("By hand (no LR)") & ~own                      # hand delivery: no pickup, no bilty
    live = t[(t["stage"] != "Cancelled") & ~hand_only]
    own_left = int((t["stage"].eq("By hand (no LR)")).sum())               # by hand + FLO WING: no bilty to chase

    def item(r, band_key, days, extra=""):
        phone = _digits(r["mobile"]) or phone_of(contacts, r["party"])
        bits = [_bill_line(r["date"], r["qty"], r["boxes"])]
        if extra:
            bits.append(extra)
        return {"group": r["transport"] or NO_TRANSPORT, "ref": r["bill"], "line": r["party"], "detail": " · ".join(b for b in bits if b), "days": int(days),
                "band": band_key, "amount": float(r["amount"] or 0), "phone": phone, "kind": "FLO WING" if r["transport"].upper() == "FLO WING" else "Logistics"}

    d_items, b_items = [], []
    for _, r in live.iterrows():
        not_out = r["picked"].lower() != "yes" and r["lr"] == "" and r["stage"] in ("Billed, not scanned", "Scanned, pending pickup", "By hand (no LR)")
        if not_out:                                                        # not handed over yet (FLO WING bills are in the By hand stage, so look at the scan itself)
            unscanned = r["scanned"] == ""
            since = r["date"] if unscanned else pd.to_datetime(r["scanned"][:10], dayfirst=True, errors="coerce")   # a scanned bill waits from its scan, not from its bill date
            days = max((today - (r["date"] if pd.isna(since) else since)).days, 0)
            key = "s" if unscanned else "d0" if days == 0 else "d1" if days == 1 else "d2"
            d_items.append(item(r, key, days, " · ".join(x for x in (("not scanned yet" if unscanned else "scanned"), r["hold"]) if x)))
        elif r["stage"] == "Picked up, awaiting bilty":
            days = int(r["days"])
            b_items.append({k: v for k, v in item(r, _age_box(days), days, "handed over, no bilty yet").items() if k != "kind"})
    return d_items, b_items, cancelled, own_left, int(hand_only.sum())


def dispatch_dashboard(data: dict, today=None, month: str = "", contacts: dict | None = None) -> dict:
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    b, pp, pb, dd = data["bills"], data["pending_parcel"], data["pending_bilty"], data.get("dispatched", pd.DataFrame())
    base = {"title": "Dispatch & bilty", "notices": list(data.get("issues", []))}
    if b.empty:
        empty = table(pd.DataFrame())
        return base | {"funnel": None, "history_months": [], "months_options": [], "month": "", "ops": {"dispatch": {"bands": [], "groups": [], "total": 0}, "bilty": {"bands": [], "groups": [], "total": 0}, "speed": None},
                       "mgmt": {"kpis": [], "trend": {"categories": [], "series": []}, "charts": {}, "months": empty, "transports": empty, "clients": empty, "speed": empty}}
    info = b.set_index("bill")[["qty", "boxes", "amount", "party"]].to_dict("index")
    info = {k: v for k, v in info.items()}

    def item(r, band_key, days):
        meta = info.get(r["bill"], {})
        client = r["client"] if r["client"] and r["client"].upper() != "CANCEL" else meta.get("party", "")
        line = _bill_line(r["date"], meta.get("qty"), meta.get("boxes"))
        note = r.get("note", "")
        return {"group": r["transport"] or NO_TRANSPORT, "ref": r["bill"], "line": client, "detail": line + (f" · {note}" if note else ""), "days": int(days),
                "band": band_key, "amount": float(meta.get("amount") or 0), "phone": phone_of(contacts, client)}

    # ---- operations: what is open today, whatever month the bill is from. Read from the Bill tracker (Easy Trade + the Dispatch parcel tab),
    # not from the hand-kept pending tabs; those are only the fallback when the tracker tab is missing.
    tr = data.get("tracker")
    if tr is not None and not tr.empty:
        d_items, b_items, cancelled, own_left, hand_left = _tracker_chase(tr, contacts, today)
    else:
        live = pp[~pp["cancel"]]
        d_items = [item(r, "d0" if r["days"] <= 0 else "d1" if r["days"] == 1 else "d2", r["days"]) for _, r in live.iterrows()]
        open_pb = pb[~pb["own"]]
        b_items = [item(r, _age_box(int(r["days"])), r["days"]) for _, r in open_pb.iterrows()]
        cancelled, own_left, hand_left = int(pp["cancel"].sum()), int(pb["own"].sum()), 0
    ops = {
        "dispatch": {"bands": [band(k, label, tone, d_items) for k, label, tone in DISPATCH_BANDS], "groups": groups(d_items, False), "total": len(d_items),
                     "cancelled": cancelled, "hand_left_out": hand_left},
        "bilty": {"bands": [band(k, label, BILTY_TONE[k], b_items) for k, label, _lo, _hi in BILTY_BOXES], "groups": groups(b_items, False), "total": len(b_items),
                  "own_left_out": own_left},
    }
    sp = _speed(b, dd)
    recent = sp[sp["date"] >= today - pd.Timedelta(days=30)]
    ops["speed"] = (_speed_row(recent) | {"label": "bills of the last 30 days"}) if len(recent) else None

    # ---- management: by month
    keys = sorted({_month_key(d) for d in b["date"]}, reverse=True)
    options = [{"key": "all", "label": "All months"}] + [{"key": k, "label": _month_label(k)} for k in keys]
    month_in = month
    scope = month if month in dict(TRACKER_SCOPES) else "open"                 # Operations passes its period here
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
    def hb(df: pd.DataFrame, name: str, val: str, n: int = 10) -> dict:
        d = df.sort_values(val, ascending=False).head(n).iloc[::-1]
        return {"categories": [str(x) for x in d[name]], "series": [{"name": val, "values": [float(v) for v in d[val]]}]}

    mm = pd.DataFrame(mrows).head(6).iloc[::-1] if mrows else pd.DataFrame(columns=["Month", "Dispatched", "Pending dispatch", "Bilty received", "Pending bilty"])
    charts = {
        "months": {"categories": list(mm["Month"]), "series": [{"name": "Dispatched", "values": [float(v) for v in mm["Dispatched"]]}, {"name": "Pending dispatch", "values": [float(v) for v in mm["Pending dispatch"]]}]},
        "carriers": hb(tg, "Transport", "Bills") if len(tg) else {"categories": [], "series": []},
        "clients": hb(cg, "Client", "Value ₹") if len(cg) else {"categories": [], "series": []},
        "pending_bilty": hb(tg[tg["Bilty pending"] > 0], "Transport", "Bilty pending") if len(tg[tg["Bilty pending"] > 0]) else {"categories": [], "series": []},
        "speed": {"categories": [r["Month"] for r in srows[:6]][::-1], "series": [{"name": nm, "values": [float(r[k]) for r in srows[:6]][::-1]} for nm, k in (("Same day", "Same day %"), ("Next day", "Next day %"), ("2+ days", "2+ days %"))]},
    }
    mgmt = {
        "kpis": kpis, "trend": trend, "charts": charts,
        "months": table(pd.DataFrame(mrows), sort=False, title="By month", fmt={"Month": "text"}),
        "speed": table(pd.DataFrame(srows), sort=False, title="How fast bills are dispatched", fmt={"Month": "text", "Same day %": "pct", "Next day %": "pct", "2+ days %": "pct", "Average days": "dec"}) if srows else table(pd.DataFrame()),
        "transports": table(tg, sort=False, title="Transporter report", fmt={"Transport": "text", "% share": "pct", "Pieces per box": "dec", "Bilty back %": "pct"}),
        "clients": table(cg, sort=False, title="Biggest clients by bill value", fmt={"Client": "text", "Value ₹": "inr", "% of value": "pct"}),
    }
    return base | {"months_options": options, "month": month, "ops": ops, "mgmt": mgmt, "history_months": [{"key": k, "label": l} for k, l in history_months(data.get("funnel"))], "funnel": period_block(data.get("funnel"), month_in or "7d", today, data.get("tracker")) or tracker_block(data.get("tracker"), "open", today), "scope": scope}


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
