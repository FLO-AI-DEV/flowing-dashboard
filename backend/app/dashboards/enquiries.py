"""Flo-Wing customer-care enquiries (ENQUIRY SHEET 2025-2026).

Three tabs are read, all written by the customer-care team:
  * "daily enquiry update"   - enquiries that arrive by call (DATE & TIME, DATE, CLIENT NAME, Number, ENQUIRY ABOUT,
                                REMARK, SOLVE/ PENDING, FOLLOW UP, Client reply);
  * "BILL T LOGISTIC ENQUIRY" - parcel / transport cases the team picks from a WhatsApp group;
  * "PARTY BILLING ISSUE"     - billing cases picked from the other WhatsApp group.
"NEW DATA", "OLD DATA" and the other tabs are not used.

The dashboard shows the sheet as it is recorded (same rule as Orders): an enquiry is SOLVED when the sheet says so
(any spelling of "solve" / "solved"); every other row is open, whatever the team wrote ("Pending", "in process", or
nothing yet). What an enquiry is about is the team's own text, only tidied for capitals and spaces, so a typo stays a
separate group. Old pending items are not "late": some are lost-parcel claims the team keeps open on purpose, so they
simply show their age and sit under "Older than 30 days".
"""
from __future__ import annotations

import re

import pandas as pd

from ..core import clean_text, norm_key, parse_dates, today_ist
from ..locate import Col, SheetLayoutError, read_table
from ..tables import kpi, notice, table
from .orders import PERF_PERIODS, RANGES, in_range, perf_window

# tab (as named in the sheet) -> label shown on the dashboard
# The real sheet is read through the Flo-Wing Data Mirror (IMPORTRANGE), like the orders: tab in the mirror -> label.
TABS = [
    ("ENQ CALLS", "Calls"),                    # = 'daily enquiry update'
    ("ENQ LOGISTICS", "Logistics group"),      # = 'BILL T LOGISTIC ENQUIRY'
    ("ENQ BILLING", "Billing group"),          # = 'PARTY BILLING ISSUE'
]

ENQ_COLS = [
    Col("created", "DATE & TIME", "TIMESTAMP", required=False),
    Col("date", "DATE", "ENQUIRY DATE", required=False),   # the calls tab has only DATE & TIME
    Col("client", "CLIENT NAME", "PARTY NAME", "CLIENT", expect="text"),
    Col("number", "NUMBER", "PHONE", "CONTACT NO", required=False),
    Col("about", "ENQUIRY ABOUT", "ENQUIRY", "ENQUIRY TYPE"),
    Col("remark", "REMARK", "REMARKS", required=False),
    Col("given", "GIVEN", "GIVEN TO", required=False),
    # The calls tab's status heading has been blanked before now. When no heading matches, take the column right after
    # REMARK if its cells read like Solved / Pending / In process, so one cleared heading never drops the whole tab.
    Col("status", "SOLVE/ PENDING", "SOLVE / PENDING", "STATUS",
        after="remark", expect=("SOLVED", "SOLVE", "PENDING", "IN PROCESS", "PROCESS", "DONE")),
    Col("follow", "FOLLOW UP", "FOLLOW UP -1", "FOLLOW UP 1", required=False),
    Col("reply", "CLIENT REPLY", required=False),
    # added by the team in Nov 2026 (dropdown / typed / filled by script); all optional so old layouts still load
    Col("category", "CATEGORY", required=False),
    Col("assigned", "ASSIGNED TO", "ASSIGNED", required=False),
    Col("bill_no", "BILL NO", "BILL NUMBER", "BILL NO.", required=False),
    Col("solved_on", "SOLVED DATE", "SOLVED ON", required=False),
]

SOLVED, IN_PROCESS, PENDING, NOT_MARKED = "Solved", "In process", "Pending", "Not marked yet"
STATUS_ORDER = [PENDING, IN_PROCESS, NOT_MARKED, SOLVED]
OLD_DAYS = 30
OTHER_KEY = "other"
NOT_CATEGORISED = "Not categorised yet"
TOP_ABOUT = 10


def status_word(raw: str) -> str:
    """The team's own status word, with only the spelling folded ('solve', 'SOLVED ' -> Solved)."""
    s = str(raw or "").upper()
    if "SOLV" in s:
        return SOLVED
    if "PEND" in s:
        return PENDING
    if "PROCESS" in s:
        return IN_PROCESS
    return NOT_MARKED


def tidy_about(raw: str) -> str:
    """'Parcel  track ' / 'PARCEL TRACK' -> 'Parcel track'. Capitals and spaces only; spelling is left as written."""
    t = re.sub(r"\s+", " ", str(raw or "").strip())
    return (t[:1].upper() + t[1:].lower()) if t else "(not written)"


def slug(label: str) -> str:
    return norm_key(label).lower() or "blank"


def parse_enquiries(tab_grids: list[tuple[str, str, list]], today=None) -> dict:
    """[(tab, label, grid), ...] -> {"enquiries": DataFrame, "issues": [...]} (one row per enquiry)."""
    frames, issues = [], []
    for tab, label, grid in tab_grids:
        try:
            df, _lay = read_table(grid, ENQ_COLS, tab=tab, key_fields=["client", "about"])
        except SheetLayoutError as e:
            issues.append(notice(f"{tab}: layout changed - {', '.join(e.missing)} not found. "
                                 "That tab is left out until it is fixed.", "warning"))
            continue
        if "status" in _lay.inferred:
            issues.append(notice(f"{tab}: the heading over the Solve / Pending column is blank in the sheet. It is being read "
                                 "by position for now - type the heading back so it cannot be read wrongly.", "info"))
        df["source"] = label
        frames.append(df)
    cols = [c.field for c in ENQ_COLS] + ["source"]
    if not frames:
        return {"enquiries": pd.DataFrame(columns=cols), "issues": issues}
    d = pd.concat(frames, ignore_index=True)
    for c in [c.field for c in ENQ_COLS]:
        d[c] = clean_text(d[c])
    day = parse_dates(d["date"]).dt.normalize()
    made = parse_dates(d["created"].str.split(" ").str[0]).dt.normalize()
    d["date"] = day.where(day.notna(), made)
    d = d[d["date"].notna()].copy()                       # a row with no date anywhere cannot be placed
    d["status_word"] = d["status"].map(status_word)
    d["solved"] = d["status_word"] == SOLVED
    d["about_tidy"] = d["about"].map(tidy_about)
    # Group by the team's CATEGORY when the row has one; until a row is categorised, by what was typed.
    # The groups are the team's own CATEGORY values from the sheet, nothing guessed. A row with no category yet is
    # listed under "Not categorised yet" so it is easy to find and fill in.
    cat = d["category"].str.replace(r"\s+", " ", regex=True).str.strip()
    d["category"] = cat
    d["group_label"] = cat.map(lambda t: (t[:1].upper() + t[1:]) if t else NOT_CATEGORISED)
    d["about_key"] = d["group_label"].map(slug)
    d["solved_on_dt"] = parse_dates(d["solved_on"]).dt.normalize()
    d["client_tidy"] = d["client"].str.strip()
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    d["days_open"] = (today - d["date"]).dt.days.clip(lower=0).astype(int)
    return {"enquiries": d.reset_index(drop=True), "issues": issues}


# ----------------------------------------------------------------------------------------------- pages
DETAIL_COLUMNS = [("Client", "client_tidy"), ("Date", "date"), ("Days open", "days_open"), ("Source", "source"),
                  ("Category", "category"), ("About", "about_tidy"), ("Status", "status_word"), ("Assigned to", "assigned"),
                  ("Bill no", "bill_no"), ("Remark", "remark"), ("Follow up", "follow"),
                  ("Client reply", "reply"), ("Given to", "given")]


def _open(d: pd.DataFrame) -> pd.DataFrame:
    return d[~d["solved"]]


def _groups(op: pd.DataFrame) -> list[tuple[str, str, pd.DataFrame]]:
    """The open enquiries grouped by what they are about: the biggest groups, the rest as one 'Other'."""
    counts = op["about_key"].value_counts()
    keys = sorted(counts.index, key=lambda k: (op.loc[op["about_key"] == k, "group_label"].iloc[0] == NOT_CATEGORISED, -counts[k]))
    return [(k, op.loc[op["about_key"] == k, "group_label"].iloc[0], op[op["about_key"] == k]) for k in keys]   # every category


def home_dashboard(data, today=None) -> dict:
    d = data["enquiries"]
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    day = d[d["date"] == today]
    op = _open(d)
    counts = {w: int((day["status_word"] == w).sum()) for w in STATUS_ORDER}
    where = " · ".join(f"{s} {int((op['source'] == s).sum())}" for _t, s in TABS)
    no_follow = op["follow"].astype(str).str.strip() == ""
    kpis = [
        kpi("Enquired today", len(day), hint=f"{counts[SOLVED]} solved, {len(day) - counts[SOLVED]} still open", id="today"),
        kpi("Total open", len(op), hint=where, id="open"),
        kpi("Not picked up yet", int(((op["status_word"] == NOT_MARKED) & (op["days_open"] <= OLD_DAYS)).sum()),
            hint=f"no status chosen yet, last {OLD_DAYS} days", id="notpicked"),
        kpi("No follow-up written", int(no_follow.sum()), hint=f"of {len(op)} open: nobody has noted a follow-up", id="nofollow",
            tone="alert" if no_follow.any() else "good"),
        kpi("Waiting over a week", int((op["days_open"] > 7).sum()), hint="open for more than 7 days", id="week"),
        kpi("Older than 30 days", int((op["days_open"] > OLD_DAYS).sum()), hint="still open", id="old"),
    ]
    causes = []
    for key, label, rows in _groups(op):
        causes.append({"key": key, "label": label, "open": len(rows), "today": int((rows["date"] == today).sum()),
                       "older": int((rows["days_open"] > OLD_DAYS).sum()), "oldest_days": int(rows["days_open"].max())})
    by_source = [{"source": s, "open": int((op["source"] == s).sum()), "total": int((d["source"] == s).sum())}
                 for _t, s in TABS]
    auto = int((op["group_label"] == NOT_CATEGORISED).sum())      # open enquiries whose CATEGORY is still blank
    return {"auto_categorised": auto, "kpis": kpis, "today": {"received": len(day), "status": counts}, "causes": causes, "by_source": by_source,
            "total_open": len(op), "notices": data.get("issues", [])}


def performance_dashboard(data, period: str = "today", today=None) -> dict:
    """The Enquiries page in the same shape as the Orders KPI page: every card is "done of total" with what is left, and
    tapping a card lists the enquiries behind it. Cards 1-3 follow the chosen period (enquiries received in it); cards
    4-6 are how things stand right now, whatever day the enquiry came in."""
    d = data["enquiries"]
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    start, end, key = perf_window(period, today)
    w = d[(d["date"] >= start) & (d["date"] <= end)]
    op = _open(d)
    no_follow = op["follow"].astype(str).str.strip() == ""
    unsolved = w[~w["solved"]]
    unpicked = w[w["status_word"] == NOT_MARKED]
    old = op[op["days_open"] > OLD_DAYS]

    def tone(left, bad_over=0):
        return "good" if left == 0 else "bad" if left > bad_over else "warn"

    where = " · ".join(f"{s} {int((op['source'] == s).sum())}" for _t, s in TABS)
    cards = [
        {"id": "received", "label": "Enquiries received", "value": len(w), "hint": f"{int(w['solved'].sum())} solved so far", "pick": "received"},
        {"id": "solved", "label": "Solved", "value": int(w["solved"].sum()), "of": len(w), "left": len(unsolved),
         "hint": f"{len(unsolved)} not solved yet", "tone": tone(len(unsolved)), "pick": "unsolved", "list": "Not solved yet"},
        {"id": "picked", "label": "Picked up (status chosen)", "value": len(w) - len(unpicked), "of": len(w), "left": len(unpicked),
         "hint": f"{len(unpicked)} with no status yet", "tone": tone(len(unpicked)), "pick": "nopick", "list": "No status chosen yet"},
        {"id": "open", "label": "Open right now", "value": len(op), "hint": where, "tone": "warn" if len(op) else "good",
         "pick": "open", "group": "all", "list": "Every open enquiry"},
        {"id": "follow", "label": "Follow-up written", "value": len(op) - int(no_follow.sum()), "of": len(op), "left": int(no_follow.sum()),
         "hint": f"{int(no_follow.sum())} open with no follow-up", "tone": tone(int(no_follow.sum()), 5), "pick": "nofollow",
         "group": "v-nofollow", "list": "Open, no follow-up written"},
        {"id": "old", "label": f"Open over {OLD_DAYS} days", "value": len(old), "hint": "still not solved", "tone": tone(len(old), 5),
         "pick": "old", "group": "v-old", "list": f"Open for more than {OLD_DAYS} days"},
    ]
    rows = pd.concat([w, op]).loc[lambda x: ~x.index.duplicated()]
    rows = rows.sort_values(["date", "source"], kind="stable")
    win, openset = set(w.index), set(op.index)
    unsolved_i, unpicked_i = set(unsolved.index), set(unpicked.index)
    nofollow_i, old_i = set(op.index[no_follow]), set(old.index)
    tags = []
    for i in rows.index:
        t = []
        if i in win:
            t.append("received")
        if i in unsolved_i:
            t.append("unsolved")
        if i in unpicked_i:
            t.append("nopick")
        if i in openset:
            t.append("open")
        if i in nofollow_i:
            t.append("nofollow")
        if i in old_i:
            t.append("old")
        tags.append(t)
    df = pd.DataFrame({name: rows[col] for name, col in DETAIL_COLUMNS})
    df["Date"] = rows["date"].dt.strftime("%d %b %Y").values
    for name in ("Category", "Assigned to", "Bill no", "Remark", "Follow up", "Client reply", "Given to"):
        if not (df[name].astype(str).str.strip() != "").any():
            df = df.drop(columns=name)
    fmt = {c: "text" for c in df.columns if c != "Days open"} | {"Days open": "int"}
    listing = table(df, fmt=fmt, sort=False)
    listing["tags"] = tags

    tabs = []                                  # one line per sheet tab: the three customer-care sheets
    for _t, label in TABS:
        a, o = w[w["source"] == label], op[op["source"] == label]
        tabs.append({"Sheet tab": label, "Received": len(a), "Solved": int(a["solved"].sum()),
                     "Open now": len(o), "No status yet": int((o["status_word"] == NOT_MARKED).sum()),
                     "No follow-up": int((o["follow"].astype(str).str.strip() == "").sum()),
                     "Over 30 days": int((o["days_open"] > OLD_DAYS).sum()), "Oldest (days)": int(o["days_open"].max()) if len(o) else 0})
    topics = [{"Topic": label, "Open": len(g), "Over 30 days": int((g["days_open"] > OLD_DAYS).sum()),
               "Oldest (days)": int(g["days_open"].max())} for _k, label, g in _groups(op)]
    return {"title": "Enquiries", "period": key, "periods": [{"key": k, "label": lab} for k, lab in PERF_PERIODS.items()],
            "window": {"start": start.strftime("%d %b"), "end": end.strftime("%d %b"), "days": (end - start).days + 1},
            "cards": cards, "list": listing, "tabs": table(pd.DataFrame(tabs), sort=False, fmt={"Sheet tab": "text"}) if tabs else None,
            "topics": table(pd.DataFrame(topics), sort=False, fmt={"Topic": "text"}) if topics else None,
            "uncategorised": int((op["group_label"] == NOT_CATEGORISED).sum()), "notices": data.get("issues", [])}


def enquiry_actions(data, today=None) -> list[dict]:
    """Today page 'Needs action': one line for customer care. Nobody is named in the sheet's ASSIGNED column yet, so the
    line is for the team; it is red when something has waited more than 30 days or has no status."""
    d = data["enquiries"]
    if d.empty:
        return []
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    op = _open(d)
    old = int((op["days_open"] > OLD_DAYS).sum())
    unpicked = int(((op["status_word"] == NOT_MARKED) & (op["days_open"] <= OLD_DAYS)).sum())
    nofol = int((op["follow"].astype(str).str.strip() == "").sum())
    parts = []
    if unpicked:
        parts.append(f"{unpicked} not picked up")
    if old:
        parts.append(f"{old} open over {OLD_DAYS} days")
    if not parts and len(op):
        parts.append(f"{len(op)} open")
    if not len(op):
        return [{"who": "Customer care", "stage": "Enquiries", "late": 0, "due": 0, "tone": "good", "oldest_days": 0,
                 "what": "no open enquiries"}]
    if nofol and len(op) - nofol < len(op) * 0.5:
        parts.append(f"{nofol} with no follow-up written")
    return [{"who": "Customer care", "stage": "Enquiries", "late": old + unpicked, "due": 0,
             "tone": "bad" if (old or unpicked) else "warn", "oldest_days": int(op["days_open"].max()), "what": " · ".join(parts)}]


def open_rows(data, key: str, period: str = "", status: str = "") -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """(rows after the period/status choice, every open row of the group, group title). KeyError for an unknown group."""
    op = _open(data["enquiries"])
    if key == "v-today":                       # everything received today, solved or not
        rows, title = data["enquiries"][data["enquiries"]["days_open"] == 0], "Enquiries received today"
    elif key == "v-old":
        rows, title = op[op["days_open"] > OLD_DAYS], f"Open for more than {OLD_DAYS} days"
    elif key == "v-notpicked":
        rows, title = op[(op["status_word"] == NOT_MARKED) & (op["days_open"] <= OLD_DAYS)], f"Not picked up (no status yet, last {OLD_DAYS} days)"
    elif key == "v-nofollow":
        rows, title = op[op["follow"].astype(str).str.strip() == ""], "Open, with no follow-up written"
    elif key == "v-week":
        rows, title = op[op["days_open"] > 7], "Open for more than 7 days"
    elif key.startswith("src:"):                # one of the three sheet tabs: Calls / Logistics group / Billing group
        label = key[4:]
        if label not in {s for _t, s in TABS}:
            raise KeyError(key)
        rows, title = op[op["source"] == label], f"Open: {label}"
    elif key == "all":
        rows, title = op, "All open enquiries"
    elif key == OTHER_KEY:
        top = {k for k, _l, _r in _groups(op) if k != OTHER_KEY}
        rows, title = op[~op["about_key"].isin(top)], "Other topics"
    else:
        rows = op[op["about_key"] == key]
        if rows.empty:
            raise KeyError(key)
        title = rows["group_label"].iloc[0]
    total = rows
    if status in STATUS_ORDER:
        rows = rows[rows["status_word"] == status]
    rows = rows[in_range(rows["days_open"], period)] if period in RANGES else rows
    return rows, total, title


def cause_dashboard(data, key: str, today=None, period: str = "", order: str = "oldest", status: str = "") -> dict:
    rows, whole, title = open_rows(data, key, period, status)
    total = len(whole)
    rows = rows.sort_values("date", ascending=(order != "newest"), kind="stable")
    df = pd.DataFrame({name: rows[col] for name, col in DETAIL_COLUMNS})
    df["Date"] = rows["date"].dt.strftime("%d %b %Y").values
    for name in ("Category", "Assigned to", "Bill no", "Remark", "Follow up", "Client reply", "Given to"):     # blank columns say nothing: leave them out
        if not (df[name].astype(str).str.strip() != "").any():
            df = df.drop(columns=name)
    fmt = {c: "text" for c in df.columns if c != "Days open"} | {"Days open": "int"}
    tbl = table(df, fmt=fmt, sort=False, title=title)
    return {"title": title, "table": tbl, "count": len(rows), "total": total}
