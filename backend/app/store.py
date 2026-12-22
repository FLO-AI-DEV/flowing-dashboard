"""Data store: reads the sheets through a source, caches the grids for LIVE_TTL seconds, parses them once per change.

- Only one request per sheet tab is in flight at a time (others wait for it), so a burst of users costs Google
  one read per minute, not one per user.
- If Google fails and an older copy exists, the older copy is served and the dataset is marked stale.
- Parsed datasets are cached by the version (hash) of the grids they came from.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pandas as pd

from .config import LOGISTICS_SHEETS, SHEET_REGISTRY, Settings
from .core import parse_dates, parse_log_dates, today_ist
from .dashboards import orders as ords
from .dashboards import enquiries as enqs
from .dashboards import payments as pays
from .dashboards import returns as rets
from .dashboards import vendors as vends
from .dashboards import po_tracker as potr
from .dashboards import bills_no_po as bnp
from .dashboards import purchase as purch
from .dashboards import logistics as logi
from .dashboards import chase
from .sources.google import SheetAccessError
from .tables import notice

KINDS = ["orders", "payments"]
REFRESH_AHEAD = 0.5          # a cached read older than half its life is re-read in the background
OLD_TAB_TTL = 6 * 3600      # month tabs older than last month are re-read every 6 hours, not every few minutes


# The PO log has ~12,000 rows (and keeps growing). The dashboard reads only the rows of the chosen time window:
# column A (the order date, one cheap read) tells which rows are in the window, then only those rows are read.
PO_WINDOWS = {"30d": ("Last 30 days", 30), "60d": ("Last 60 days", 60), "90d": ("Last 90 days", 90),
              "fy": ("This financial year", None)}
DEFAULT_PO_WINDOW = "60d"
RET_WINDOWS = {"30d": ("Last 30 days", 30), "90d": ("Last 90 days", 90), "fy": ("This financial year", None), "all": ("Everything in the sheet", None)}
DEFAULT_RET_WINDOW = "fy"
RET_LAST_COL = "T"
PO_LAST_COL = "V"            # A..T is the form; two spare columns


def po_window_start(window: str, today=None) -> pd.Timestamp:
    label, days = PO_WINDOWS.get(window, PO_WINDOWS[DEFAULT_PO_WINDOW])
    today = pd.Timestamp(today) if today is not None else today_ist()
    return pays.FY_START if days is None else max(today.normalize() - pd.Timedelta(days=days), pays.FY_START)


def _now() -> float:
    return time.time()


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None


def _digest(obj) -> str:
    return hashlib.sha1(json.dumps(obj, default=str, separators=(",", ":")).encode()).hexdigest()[:12]


@dataclass
class Entry:
    value: object
    fetched_at: float
    expires_at: float
    version: str = ""
    error: str | None = None


@dataclass
class Dataset:
    kind: str
    data: object | None
    fetched_at: float | None
    version: str
    error: str | None = None
    stale: bool = False
    tabs: list = field(default_factory=list)


SHARED_KINDS = ("tabs", "grid", "part")      # sheet reads worth sharing between servers (see sharedcache.py)


class TTLCache:
    def __init__(self, shared=None):
        self._data: dict = {}
        self._locks: dict = {}
        self._guard = threading.Lock()
        self.shared = shared                  # SharedCache or None
        self._shared_floor = 0.0              # copies read before this (a forced refresh) are not taken from Redis
        self._threads: set = set()

    def _lock(self, key):
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    def _from_shared(self, key, ttl, versioned) -> Entry | None:
        """A server with nothing in memory takes the copy another server saved; it is re-read from Google in the
        background as usual when it is getting old."""
        if self.shared is None or key[0] not in SHARED_KINDS:
            return None
        with self._lock(key):
            e = self._data.get(key)
            if e is not None:
                return e
            hit = self.shared.get(key)
            if hit is None or hit[0] <= self._shared_floor:
                return None
            fetched_at, value = hit
            e = Entry(value, fetched_at, _now() + ttl, _digest(value) if versioned else "")
            self._data[key] = e
            return e

    def get(self, key, ttl: float, loader, versioned=False) -> Entry:
        e = self._data.get(key)
        if e is None:
            e = self._from_shared(key, ttl, versioned)
        if e is not None and e.expires_at > _now():
            if _now() - e.fetched_at > REFRESH_AHEAD * ttl:      # getting old: re-read in the background, serve this now
                self._reload_async(key, ttl, loader, versioned)
            return e
        with self._lock(key):
            return self._reload(key, ttl, loader, versioned)

    def _reload(self, key, ttl, loader, versioned) -> Entry:
        """Call with the key's lock held. Keeps the last good copy when Google fails."""
        e = self._data.get(key)
        if e is not None and e.expires_at > _now() and _now() - e.fetched_at <= REFRESH_AHEAD * ttl:
            return e                                              # someone else just did it
        try:
            value = loader()
        except Exception as ex:
            if e is not None:              # serve the last good copy, retry soon
                stale = Entry(e.value, e.fetched_at, _now() + min(ttl, 20), e.version, str(ex))
                self._data[key] = stale
                return stale
            raise
        t = _now()
        fresh = Entry(value, t, t + ttl, _digest(value) if versioned else "")
        self._data[key] = fresh
        if self.shared is not None and key[0] in SHARED_KINDS:
            self.shared.put(key, t, value, fresh.version)
        return fresh

    def _reload_async(self, key, ttl, loader, versioned):
        lock = self._lock(key)
        if not lock.acquire(blocking=False):                      # already being re-read
            return

        def run():
            try:
                self._reload(key, ttl, loader, versioned)
            except Exception:
                pass
            finally:
                lock.release()
        th = threading.Thread(target=run, daemon=True)
        with self._guard:
            self._threads = {x for x in self._threads if x.is_alive()} | {th}
        th.start()

    def wait_idle(self, timeout: float = 60.0):
        """Waits for the background re-reads under way (the warm-up call does, so their fresh copies are saved)."""
        end = _now() + timeout
        with self._guard:
            running = list(self._threads)
        for th in running:
            th.join(max(0.0, end - _now()))

    def clear_live(self, keep):
        """Drops cached entries except those `keep(key)` says to keep (old month tabs are not worth re-reading)."""
        with self._guard:
            self._shared_floor = _now()       # a forced refresh must reach Google, not another server's copy
            for k in [k for k in self._data if not keep(k)]:
                del self._data[k]

    def clear(self):
        with self._guard:
            self._data.clear()


class DataStore:
    def __init__(self, source, settings: Settings, shared=None):
        self.source = source
        self.settings = settings
        self.raw = TTLCache(shared)
        self._parsed: dict = {}
        self._parsed_lock = threading.Lock()
        self._last_refresh = 0.0
        # Grid fetches (never wait on anything). A sheet Google has not opened for a while takes ~11 s to answer
        # the first read, however small; with fewer workers than tabs (the order sheet alone has 9) the last
        # tabs wait for a second ~11 s round. Reads are network-bound, so threads are cheap.
        self._pool = ThreadPoolExecutor(max_workers=24)
        self._outer = ThreadPoolExecutor(max_workers=5)   # datasets (wait on grid fetches)

    # -- low level ---------------------------------------------------------------------------------------------
    def tabs(self, sheet_id) -> list[tuple[str, int]]:
        return self.raw.get(("tabs", sheet_id), self.settings.tab_ttl,
                            lambda: self.source.list_tabs(sheet_id)).value

    def grid(self, sheet_id, tab, formatted=False, ttl=None) -> Entry:
        return self.raw.get(("grid", sheet_id, tab, formatted), ttl or self.settings.live_ttl,
                            lambda: self.source.get_values(sheet_id, tab, formatted), versioned=True)

    def part(self, sheet_id, tab, a1, ttl=None) -> Entry:
        """One A1 range of a tab (cached like a grid)."""
        return self.raw.get(("part", sheet_id, tab, a1), ttl or self.settings.live_ttl,
                            lambda: self.source.get_range(sheet_id, tab, a1), versioned=True)

    def formulas(self, sheet_id, tab, col_letter) -> Entry:
        def load():
            try:
                return self.source.get_formulas(sheet_id, tab, col_letter)
            except Exception:
                return []           # images are optional; the dashboard works without them
        return self.raw.get(("formulas", sheet_id, tab, col_letter), self.settings.live_ttl, load, versioned=True)

    def refresh(self) -> bool:
        """Drops cached grids so the next read goes to Google. Rate-limited by REFRESH_COOLDOWN_SECONDS."""
        if _now() - self._last_refresh < self.settings.refresh_cooldown:
            return False
        self._last_refresh = _now()
        orders_id = SHEET_REGISTRY["orders"]["id"]
        self.raw.clear_live(lambda k: k[0] == "grid" and k[1] == orders_id and not ords.is_recent_tab(k[2]))
        return True

    # -- tab choice --------------------------------------------------------------------------------------------
    def source_tabs(self, kind) -> list:
        cfg = SHEET_REGISTRY[kind]
        meta = self.tabs(cfg["id"])
        if not meta:
            raise SheetAccessError("No tabs found on the sheet.")
        if kind == "orders":
            tabs = [t for t, _ in meta if ords.is_order_tab(t)]
            if not tabs:
                raise SheetAccessError("No CREDIT / CASH / MUMBAI SALE tabs found on the order sheet.")
            return tabs
        if kind == "enquiries":
            names = {t.strip().lower(): t for t, _ in meta}
            found = [names[w.strip().lower()] for w, _label in enqs.TABS if w.strip().lower() in names]
            if not found or enqs.TABS[0][0].strip().lower() not in {f.strip().lower() for f in found}:
                raise SheetAccessError("The enquiry sheet has no 'daily enquiry update' tab.")
            return found
        if kind == "payments":
            want = cfg["tab"].strip().lower()
            names = [t for t, _ in meta]
            return [next((t for t in names if t.strip().lower() == want), names[0])]
        if kind == "vendors":
            want = cfg["tab"].strip().lower()
            hit = next((t for t, _ in meta if t.strip().lower() == want), None)
            if hit is None:
                raise SheetAccessError("The Order to vendors sheet has no '25-26' tab.")
            return [hit]
        if kind == "po_tracker":
            want = cfg["tab"].strip().lower()
            hit = next((t for t, _ in meta if t.strip().lower() == want), None)
            if hit is None:
                raise SheetAccessError("The Order Status workbook has no 'PO Tracker (Easy Trade)' tab.")
            return [hit]
        if kind == "returns":
            want = cfg["tab"].strip().lower()
            names = [t for t, _ in meta]
            hit = next((t for t in names if t.strip().lower() == want), None)
            if hit is None:
                raise SheetAccessError("The sales return sheet has no 'Quality Check Sheet' tab.")
            return [hit]
        raise KeyError(kind)

    def _entries(self, kind) -> tuple[list, list]:
        """Fetches every grid a dataset needs (in parallel). Returns (tabs, entries)."""
        sid = SHEET_REGISTRY[kind]["id"]
        tabs = self.source_tabs(kind)
        old_ttl = max(self.settings.live_ttl, OLD_TAB_TTL)
        entries = list(self._pool.map(
            lambda t: self.grid(sid, t, False, None if ords.is_recent_tab(t) else old_ttl), tabs))
        return tabs, entries

    def _parse(self, kind, tabs, entries):
        if kind == "orders":
            return ords.parse_orders([(t, e.value) for t, e in zip(tabs, entries)])
        if kind == "enquiries":
            label = {w.strip().lower(): l for w, l in enqs.TABS}
            return enqs.parse_enquiries([(t, label[t.strip().lower()], e.value) for t, e in zip(tabs, entries)])
        if kind == "payments":
            return pays.parse_payments(entries[0].value, tab=tabs[0])
        raise KeyError(kind)

    def payments_dataset(self, window: str = DEFAULT_PO_WINDOW) -> Dataset:
        """The payment follow-up page's data. Since Dec 2026 the CRM team works in PO_Master (one row per order) and Call_Log
        (one row per call) of the "New po sheet"; both are read from the sheet itself. Calls made before Call_Log began come
        from the old form log (read through its mirror, see _payments_old). If the new tabs cannot be read, the old log is
        shown, with a notice, so the page never goes blank."""
        window = window if window in PO_WINDOWS else DEFAULT_PO_WINDOW
        cid = SHEET_REGISTRY["payments"].get("source_id")
        old = self._payments_old(window)
        if self.settings.data_source == "demo" or not cid:        # the demo data only has the old form log
            return old
        try:
            master = self.part(cid, "PO_Master", "A1:T6000", ttl=120)
            calls = self.part(cid, "Call_Log", "A1:G9500", ttl=60)
        except Exception as e:
            if old.data is None:
                return old
            shown = dict(old.data)                       # a copy: the cached old data must not collect a notice per call
            shown["issues"] = [notice(f"The new PO_Master / Call_Log tabs could not be read ({type(e).__name__}); showing the old "
                                      "form log, which stopped on 19 Dec 2026.", "warning")] + list(old.data.get("issues", []))
            return Dataset(old.kind, shown, old.fetched_at, old.version, error=old.error, stale=old.stale, tabs=old.tabs)
        old_grid = old.data.get("grid") if old.data else None
        entries = [master, calls]
        version = _digest([e.version for e in entries] + [old.version or "", window, str(today_ist().date())])
        key = ("payments_crm", window)
        with self._parsed_lock:
            cached = self._parsed.get(key)
        if cached and cached[0] == version:
            data = cached[1]
        else:
            try:
                data = pays.parse_payments(pays.crm_grid(master.value, calls.value, old_grid), tab="PO_Master")
            except SheetAccessError as e:
                return Dataset("payments", None, min(x.fetched_at for x in entries), version, error=str(e), tabs=["PO_Master"])
            d = data["orders"]
            start = po_window_start(window)
            if len(d):
                older_open = int(((d["created"] < start) & (d["state"] == "pending")).sum())
                data["orders"] = d[d["created"].isna() | (d["created"] >= start) | (d["state"] == "pending")].reset_index(drop=True)
            else:
                older_open = 0
            if old.data is None:
                data["issues"] = list(data.get("issues", [])) + [notice(
                    "The old form log could not be read, so calls made before 21 Dec 2026 are not counted.", "warning")]
            data["window"] = {"key": window, "label": PO_WINDOWS[window][0], "start": start.strftime("%d %b %Y"),
                              "rows": int(len(data["orders"])), "log_rows": int(len(d)), "older_open": older_open}
            with self._parsed_lock:
                self._parsed[key] = (version, data)
        err = next((e.error for e in entries if e.error), None)
        return Dataset("payments", data, min(e.fetched_at for e in entries), version, error=err, stale=bool(err), tabs=["PO_Master", "Call_Log"])

    def _payments_old(self, window: str = DEFAULT_PO_WINDOW) -> Dataset:
        """The old PO log ("Form responses 1" through its mirror), but only the rows of `window` (see PO_WINDOWS). Rows are in
        time order, so the first row of the window is found from column A alone; the rest of the log is never downloaded."""
        window = window if window in PO_WINDOWS else DEFAULT_PO_WINDOW
        sid = SHEET_REGISTRY["payments"]["id"]
        extra, runs, old_open = [], [], 0
        try:
            tab = self.source_tabs("payments")[0]
            dates = self.part(sid, tab, "A:A")
            head = self.part(sid, tab, f"A1:{PO_LAST_COL}1")
            col = [r[0] if r else "" for r in dates.value]
            last = max((i for i, v in enumerate(col) if str(v).strip()), default=0) + 1      # last row with a date
            when = parse_log_dates(pd.Series(col[1:last]))
            start = po_window_start(window)
            hit = when.index[when >= start]
            if len(hit):
                first_row = max(2, int(hit[0]) + 2 - 25)         # row number of the first order in the window,
            else:                                                 # a little earlier in case rows are not in order
                first_row = last + 1
            body = self.part(sid, tab, f"A{first_row}:{PO_LAST_COL}{last}") if first_row <= last else None
            # Open POs older than the window: read the status column alone (cheap), then fetch just those rows.
            fy_hit = when.index[when >= pays.FY_START]
            fy_first = max(2, int(fy_hit[0]) + 2) if len(fy_hit) else first_row
            if fy_first < first_row:
                status_col = pays.status_column(head.value[0] if head.value else [])
                if status_col:
                    st = self.part(sid, tab, f"{status_col}{fy_first}:{status_col}{first_row - 1}")
                    extra.append(st)
                    opens = [fy_first + i for i in range(first_row - fy_first)
                             if str(col[fy_first + i - 1] if fy_first + i - 1 < len(col) else "").strip()
                             and not pays.is_closed_status(st.value[i][0] if i < len(st.value) and st.value[i] else "")]
                    old_open = len(opens)
                    for a, b in pays.row_runs(opens):
                        e = self.part(sid, tab, f"A{a}:{PO_LAST_COL}{b}")
                        extra.append(e)
                        runs.append(e)
        except SheetAccessError as e:
            return Dataset("payments", None, None, "", error=str(e))
        except Exception as e:
            return Dataset("payments", None, None, "", error=f"{type(e).__name__}: {e}")
        entries = [dates, head] + extra + ([body] if body is not None else [])
        grid = [list(head.value[0]) if head.value else []]
        for e in runs:                                  # older open POs first, then the window (keeps sheet order)
            grid += [list(r) for r in e.value]
        grid += [list(r) for r in body.value] if body is not None else []
        version = _digest([e.version for e in entries] + [window, str(today_ist().date())])
        stale_err = next((e.error for e in entries if e.error), None)
        fetched = min(e.fetched_at for e in entries)
        key = ("payments", window)
        with self._parsed_lock:
            cached = self._parsed.get(key)
        if cached and cached[0] == version:
            data = cached[1]
        else:
            try:
                data = pays.parse_payments(grid, tab=tab)
            except SheetAccessError as e:
                return Dataset("payments", None, fetched, version, error=str(e), tabs=[tab])
            data["window"] = {"key": window, "label": PO_WINDOWS[window][0], "start": start.strftime("%d %b %Y"),
                              "rows": max(0, last - first_row + 1) if body is not None else 0, "log_rows": last - 1,
                              "older_open": old_open}
            data["grid"] = grid                            # the new reader takes the old calls from here
            with self._parsed_lock:
                self._parsed[key] = (version, data)
        return Dataset("payments", data, fetched, version, error=stale_err, stale=bool(stale_err), tabs=[tab])

    def returns_dataset(self, window: str = DEFAULT_RET_WINDOW) -> Dataset:
        """The Quality Check Sheet, but only the rows of `window`. Rows are in date order, so column A alone (one cheap
        read) finds the first row of the window and the rest of the ~50,000 rows is never downloaded."""
        window = window if window in RET_WINDOWS else DEFAULT_RET_WINDOW
        sid = SHEET_REGISTRY["returns"]["id"]
        try:
            tab = self.source_tabs("returns")[0]
            dates = self.part(sid, tab, "A:A", ttl=300)
            head = self.part(sid, tab, f"A1:{RET_LAST_COL}3", ttl=300)
            col = [r[0] if r else "" for r in dates.value]
            last = max((i for i, v in enumerate(col) if str(v).strip()), default=0) + 1
            when = parse_dates(pd.Series(col[2:last]))             # rows 1-2 are the heading rows
            days = RET_WINDOWS[window][1]
            start = rets.FY_START if window == "fy" else (pd.Timestamp("2000-01-01") if window == "all"
                                                          else today_ist().normalize() - pd.Timedelta(days=days))
            hit = when.index[when >= start]
            first_row = max(3, int(hit[0]) + 3 - 25) if len(hit) else last + 1
            body = self.part(sid, tab, f"A{first_row}:{RET_LAST_COL}{last}", ttl=300) if first_row <= last else None
        except SheetAccessError as e:
            return Dataset("returns", None, None, "", error=str(e))
        except Exception as e:
            return Dataset("returns", None, None, "", error=f"{type(e).__name__}: {e}")
        entries = [dates, head] + ([body] if body is not None else [])
        grid = [list(r) for r in head.value[:2]] + ([list(r) for r in body.value] if body is not None else [])
        version = _digest([e.version for e in entries] + [window, str(today_ist().date())])
        stale_err = next((e.error for e in entries if e.error), None)
        fetched = min(e.fetched_at for e in entries)
        key = ("returns", window)
        with self._parsed_lock:
            cached = self._parsed.get(key)
        if cached and cached[0] == version:
            data = cached[1]
        else:
            data = rets.parse_returns(grid)
            data["window"] = {"key": window, "label": RET_WINDOWS[window][0], "start": start.strftime("%d %b %Y") if window != "all" else "the start",
                              "rows": max(0, last - first_row + 1) if body is not None else 0, "log_rows": last - 2}
            with self._parsed_lock:
                self._parsed[key] = (version, data)
        return Dataset("returns", data, fetched, version, error=stale_err, stale=bool(stale_err), tabs=[tab])

    def vendors_dataset(self) -> Dataset:
        """The purchase-visit log: a small tab, read in one go (columns A:K only, the summary cells beside it are ignored)."""
        sid = SHEET_REGISTRY["vendors"]["id"]
        try:
            tab = self.source_tabs("vendors")[0]
            body = self.part(sid, tab, f"A1:{vends.LAST_COL}3000", ttl=120)
        except SheetAccessError as e:
            return Dataset("vendors", None, None, "", error=str(e))
        except Exception as e:
            return Dataset("vendors", None, None, "", error=f"{type(e).__name__}: {e}")
        version = _digest([body.version, str(today_ist().date())])
        with self._parsed_lock:
            cached = self._parsed.get("vendors")
        if cached and cached[0] == version:
            data = cached[1]
        else:
            data = vends.parse_visits([list(r) for r in body.value])
            with self._parsed_lock:
                self._parsed["vendors"] = (version, data)
        return Dataset("vendors", data, body.fetched_at, version, error=body.error, stale=bool(body.error), tabs=[tab])

    def po_tracker_dataset(self) -> Dataset:
        """The PO tracker tab (one row per PO line, Oct 2026 onward): read in one go."""
        sid = SHEET_REGISTRY["po_tracker"]["id"]
        try:
            tab = self.source_tabs("po_tracker")[0]
            body = self.part(sid, tab, f"A1:{potr.LAST_COL}20000", ttl=120)
        except SheetAccessError as e:
            return Dataset("po_tracker", None, None, "", error=str(e))
        except Exception as e:
            return Dataset("po_tracker", None, None, "", error=f"{type(e).__name__}: {e}")
        version = _digest([body.version, str(today_ist().date())])
        with self._parsed_lock:
            cached = self._parsed.get("po_tracker")
        if cached and cached[0] == version:
            data = cached[1]
        else:
            data = potr.parse_tracker([list(r) for r in body.value])
            with self._parsed_lock:
                self._parsed["po_tracker"] = (version, data)
        return Dataset("po_tracker", data, body.fetched_at, version, error=body.error, stale=bool(body.error), tabs=[tab])

    def dispatch_dataset(self) -> Dataset:
        """Dispatch tracker: the sales-bill list plus the two pending lists (three small reads of one workbook)."""
        sid = LOGISTICS_SHEETS["dispatch"]["id"]
        try:
            entries = [self.part(sid, logi.DATA_TAB, "A1:I80000", ttl=120),
                       self.part(sid, logi.PENDING_PARCEL_TAB, "A1:E5000", ttl=120),
                       self.part(sid, logi.PENDING_BILTY_TAB, "A1:D10000", ttl=120),
                       self.part(sid, logi.DISPATCHED_TAB, "A1:B60000", ttl=120)]
        except SheetAccessError as e:
            return Dataset("dispatch", None, None, "", error=str(e))
        except Exception as e:
            return Dataset("dispatch", None, None, "", error=f"{type(e).__name__}: {e}")
        try:                                        # optional: the office-PC sync's "Bill tracker" (open bills and their stage); the page works without it
            entries.append(self.part(sid, logi.TRACKER_TAB, "A1:S5000", ttl=300))
        except Exception:                           # noqa: BLE001
            pass
        has_tracker = len(entries) == 5
        try:                                        # optional: the sync's per-day history (Oct 2026 onward), for months and the whole data
            entries.append(self.part(sid, logi.FUNNEL_TAB, "A1:K1000", ttl=300))
        except Exception:                           # noqa: BLE001
            pass
        has_funnel = len(entries) == (6 if has_tracker else 5)
        fi = len(entries) - 1
        version = _digest([e.version for e in entries] + [str(today_ist().date())])
        with self._parsed_lock:
            cached = self._parsed.get("dispatch")
        if cached and cached[0] == version:
            data = cached[1]
        else:
            g = [[list(r) for r in e.value] for e in entries]
            data = logi.parse_dispatch(g[0], g[1], g[2], dispatched_grid=g[3], tracker_grid=g[4] if has_tracker else None, funnel_grid=g[fi] if has_funnel else None)
            with self._parsed_lock:
                self._parsed["dispatch"] = (version, data)
        err = next((e.error for e in entries if e.error), None)
        return Dataset("dispatch", data, min(e.fetched_at for e in entries), version, error=err, stale=bool(err),
                       tabs=[logi.DATA_TAB, logi.PENDING_PARCEL_TAB, logi.PENDING_BILTY_TAB, logi.DISPATCHED_TAB] + ([logi.TRACKER_TAB] if has_tracker else []) + ([logi.FUNNEL_TAB] if has_funnel else []))

    def contacts_dataset(self) -> Dataset:
        """Client phone numbers (tab ALL CONTACT of the Dispatch tracker). Optional: when it cannot be read the lists simply have no call links."""
        sid = LOGISTICS_SHEETS["dispatch"]["id"]
        try:
            body = self.part(sid, logi.CONTACT_TAB, "A1:C40000", ttl=1800)
        except Exception as e:                      # noqa: BLE001 - never breaks a page
            return Dataset("contacts", {}, None, "", error=f"{type(e).__name__}: {e}")
        version = _digest([body.version])
        with self._parsed_lock:
            cached = self._parsed.get("contacts")
        if cached and cached[0] == version:
            data = cached[1]
        else:
            data = chase.parse_contacts([list(r) for r in body.value])
            with self._parsed_lock:
                self._parsed["contacts"] = (version, data)
        return Dataset("contacts", data, body.fetched_at, version, error=body.error, stale=bool(body.error), tabs=[logi.CONTACT_TAB])

    def parcels_dataset(self) -> Dataset:
        """Parcel inward log. The two image-link columns (H, I) are never read: they are long and not used."""
        sid = LOGISTICS_SHEETS["parcels"]["id"]
        try:
            left = self.part(sid, logi.PARCEL_TAB, "A1:G30000", ttl=300)
            right = self.part(sid, logi.PARCEL_TAB, "J1:K30000", ttl=300)
        except SheetAccessError as e:
            return Dataset("parcels", None, None, "", error=str(e))
        except Exception as e:
            return Dataset("parcels", None, None, "", error=f"{type(e).__name__}: {e}")
        version = _digest([left.version, right.version, str(today_ist().date())])
        with self._parsed_lock:
            cached = self._parsed.get("parcels")
        if cached and cached[0] == version:
            data = cached[1]
        else:
            n = max(len(left.value), len(right.value))
            grid = []
            for i in range(n):
                a = list(left.value[i]) if i < len(left.value) else []
                a += [""] * (7 - len(a)) + ["", ""]            # columns H and I (image links) are left empty
                b = list(right.value[i]) if i < len(right.value) else []
                grid.append(a + b)
            data = logi.parse_parcels(grid)
            with self._parsed_lock:
                self._parsed["parcels"] = (version, data)
        err = left.error or right.error
        return Dataset("parcels", data, min(left.fetched_at, right.fetched_at), version, error=err, stale=bool(err), tabs=[logi.PARCEL_TAB])

    def bills_dataset(self) -> Dataset:
        """Bills without a PO + purchase by month, both tabs written by the Easy Trade sync."""
        sid = SHEET_REGISTRY["bills_no_po"]["id"]
        try:
            bills = self.part(sid, bnp.BILL_TAB, f"A1:{bnp.BILL_LAST_COL}20000", ttl=120)
        except SheetAccessError as e:
            return Dataset("bills_no_po", None, None, "", error=str(e))
        except Exception as e:
            return Dataset("bills_no_po", None, None, "", error=f"{type(e).__name__}: {e}")
        version = _digest([bills.version, str(today_ist().date())])
        with self._parsed_lock:
            cached = self._parsed.get("bills_no_po")
        if cached and cached[0] == version:
            data = cached[1]
        else:
            data = {"bills": bnp.parse_bills([list(r) for r in bills.value])}
            with self._parsed_lock:
                self._parsed["bills_no_po"] = (version, data)
        return Dataset("bills_no_po", data, bills.fetched_at, version, error=bills.error, stale=bool(bills.error), tabs=[bnp.BILL_TAB])

    def peek(self, key: str):
        """Parsed data already in memory, or None. Never reads a sheet (the Inventory page uses it for fabric names
        and must not wait on Google for them)."""
        with self._parsed_lock:
            hit = self._parsed.get(key)
        return hit[1] if hit else None

    def purchase_dataset(self) -> Dataset:
        """Every purchase bill line since 1 Oct (tab written by the Easy Trade sync)."""
        sid = SHEET_REGISTRY["purchase"]["id"]
        try:
            if not any(t == purch.TAB for t, _ in self.tabs(sid)):
                return Dataset("purchase", None, None, "", error="The 'Purchase (Easy Trade)' tab is not in the sheet yet. Run the Easy Trade sync once (run_sync.bat on the office desktop).")
            body = self.part(sid, purch.TAB, f"A1:{purch.LAST_COL}40000", ttl=120)
        except SheetAccessError as e:
            return Dataset("purchase", None, None, "", error=str(e))
        except Exception as e:
            return Dataset("purchase", None, None, "", error=f"{type(e).__name__}: {e}")
        version = _digest([body.version, str(today_ist().date())])
        with self._parsed_lock:
            cached = self._parsed.get("purchase")
        if cached and cached[0] == version:
            data = cached[1]
        else:
            data = purch.parse_purchase([list(r) for r in body.value])
            with self._parsed_lock:
                self._parsed["purchase"] = (version, data)
        return Dataset("purchase", data, body.fetched_at, version, error=body.error, stale=bool(body.error), tabs=[purch.TAB])

    def dataset(self, kind) -> Dataset:
        if kind == "purchase":
            return self.purchase_dataset()
        if kind == "bills_no_po":
            return self.bills_dataset()
        if kind == "po_tracker":
            return self.po_tracker_dataset()
        if kind == "vendors":
            return self.vendors_dataset()
        if kind == "returns":
            return self.returns_dataset(DEFAULT_RET_WINDOW)
        if kind == "payments":
            return self.payments_dataset(DEFAULT_PO_WINDOW)
        try:
            tabs, entries = self._entries(kind)
        except SheetAccessError as e:
            return Dataset(kind, None, None, "", error=str(e))
        except Exception as e:
            return Dataset(kind, None, None, "", error=f"{type(e).__name__}: {e}")
        version = _digest([e.version for e in entries] + [str(today_ist().date())])
        # "Synced" time = when the live tabs (this and last month) were read. Older month tabs are re-read only
        # every 6 hours on purpose, so they must not make the dashboard look out of date.
        live = [e.fetched_at for t, e in zip(tabs, entries) if kind != "orders" or ords.is_recent_tab(t)]
        fetched = min(live) if live else max(e.fetched_at for e in entries)
        stale_err = next((e.error for e in entries if e.error), None)
        with self._parsed_lock:
            hit = self._parsed.get(kind)
        if hit and hit[0] == version:
            data = hit[1]
        else:
            try:
                data = self._parse(kind, tabs, entries)
            except SheetAccessError as e:
                return Dataset(kind, None, fetched, version, error=str(e), tabs=tabs)
            with self._parsed_lock:
                self._parsed[kind] = (version, data)
        return Dataset(kind, data, fetched, version, error=stale_err, stale=bool(stale_err), tabs=tabs)

    def keep_warm(self, every: float = 20.0):
        """Local server: read the sheets now and keep them fresh in the background, so no page waits on Google."""
        def loop():
            while True:
                try:
                    self.datasets(KINDS)
                except Exception:
                    pass
                try:
                    self.dataset("enquiries")     # optional sheet: a missing share never affects the other pages
                except Exception:
                    pass
                try:
                    self.vendors_dataset()
                except Exception:
                    pass
                try:
                    self.po_tracker_dataset()
                except Exception:
                    pass
                try:
                    self.returns_dataset(DEFAULT_RET_WINDOW)     # optional too: opens instantly, even right after a restart
                except Exception:
                    pass
                time.sleep(every)
        threading.Thread(target=loop, daemon=True, name="keep-warm").start()

    def datasets(self, kinds) -> dict:
        kinds = list(kinds)
        return dict(zip(kinds, self._outer.map(self.dataset, kinds)))

    def status(self) -> dict:
        """Per-source sync state for the header (does not fetch anything new beyond the normal cache)."""
        out = {}
        for kind, ds in self.datasets(KINDS).items():
            out[kind] = {"name": SHEET_REGISTRY[kind]["name"], "ok": ds.data is not None and not ds.stale,
                         "error": ds.error, "stale": ds.stale, "synced_at": _iso(ds.fetched_at),
                         "version": ds.version, "tabs": [t for t in ds.tabs if t]}
        return out


def meta(ds: Dataset) -> dict:
    return {"source": ds.kind, "synced_at": _iso(ds.fetched_at), "version": ds.version, "stale": ds.stale,
            "error": ds.error}
