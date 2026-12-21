"""Easy Trade stock snapshot and design photos for the Inventory report, read as rarely as possible.

The tunnel has a monthly request limit, so:
- one snapshot = 6 queries (dashboards/inventory_sql.py), read at most every INVENTORY_REFRESH_MIN minutes in the
  day (08:00-22:00 IST) and every INVENTORY_NIGHT_MIN minutes at night;
- the snapshot is shared through Redis (sharedcache.py): a server that starts, or finds its copy old, first takes a
  newer copy another server read, and only one server at a time is let through to Easy Trade;
- pages are served from the copy in hand at once; an old copy is refreshed in the background (or by /api/warm);
- photos are asked 10 at a time, kept in memory and in Redis for 60 days, and only for designs the page shows.

Without ETRADE_MCP_URL / ETRADE_MCP_TOKEN the feed can read a saved snapshot (INVENTORY_SNAPSHOT_FILE) for local
work; photos then show as placeholders.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .core import now_ist
from .dashboards import inventory_sql as isql
from .sources.easytrade import EasyTradeError, EasyTradeMCP

log = logging.getLogger(__name__)

SNAP_KEY = ("etrade-inventory", 1)
# Bump when a stock read starts to carry something new (e.g. the vendor's city). A copy made by older code, in memory or in
# Redis, is then served only until Easy Trade has been read again (which happens at once), never kept as "fresh".
FORMAT = 3
FAIL_WAIT = 600         # after a failed read, wait this long (all servers) before trying again
CITY_KEEP = 24 * 3600   # city names change rarely: asked once a day (the tunnel counts every request)


def _current(raw) -> bool:
    return isinstance(raw, dict) and raw.get("format") == FORMAT
PHOTO_SIZE = "medium"
PHOTO_KEEP = 60 * 24 * 3600
NO_PHOTO_KEEP = 24 * 3600
PHOTO_BATCH = 10


def _minutes(name: str, default: float) -> float:
    try:
        return max(5.0, float(os.getenv(name, "") or default))
    except ValueError:
        return default


@dataclass
class Snapshot:
    raw: dict | None
    fetched_at: float | None
    version: str
    error: str | None = None
    stale: bool = False
    source: str = "easytrade"


class InventoryFeed:
    def __init__(self, shared=None, client_factory=EasyTradeMCP.from_env, snapshot_file: str | None = None):
        self.shared = shared
        self._factory = client_factory
        self._file = snapshot_file if snapshot_file is not None else os.getenv("INVENTORY_SNAPSHOT_FILE", "").strip()
        self._snap: Snapshot | None = None
        self._lock = threading.Lock()            # one refresh at a time on this server
        self._state = threading.Lock()
        self._bg: threading.Thread | None = None
        self._clients: list[EasyTradeMCP] = []
        self._next_try = 0.0                     # no Easy Trade read before this (after a failure, or while another server reads)
        self._shops: dict = {}
        self.photos = PhotoStore(self)

    # -- settings ---------------------------------------------------------------------------------------------
    @property
    def configured(self) -> bool:
        return bool(os.getenv("ETRADE_MCP_URL", "").strip() and os.getenv("ETRADE_MCP_TOKEN", "").strip())

    def interval(self) -> float:
        """Seconds a snapshot stays fresh (shorter in working hours)."""
        h = now_ist().hour
        day = 8 <= h < 22
        return 60 * (_minutes("INVENTORY_REFRESH_MIN", 30) if day else _minutes("INVENTORY_NIGHT_MIN", 180))

    def client(self, i: int = 0) -> EasyTradeMCP:
        with self._state:
            while len(self._clients) <= i:
                c = self._factory()
                if c is None:
                    raise EasyTradeError("Easy Trade is not set up (ETRADE_MCP_URL / ETRADE_MCP_TOKEN).")
                self._clients.append(c)
            return self._clients[i]

    # -- snapshot -----------------------------------------------------------------------------------------------
    @staticmethod
    def _version(raw: dict, fetched_at: float) -> str:
        h = hashlib.sha1(str(fetched_at).encode())
        for blob in raw.get("designs", []):
            h.update(str(len(blob)).encode())
        h.update(str(len(raw.get("months", ""))).encode())
        return h.hexdigest()[:12]

    def _adopt(self, raw: dict, fetched_at: float, source: str) -> Snapshot:
        snap = Snapshot(raw, fetched_at, self._version(raw, fetched_at), source=source)
        with self._state:
            if self._snap is None or self._snap.raw is None or (self._snap.fetched_at or 0) <= fetched_at:
                self._snap = snap
            return self._snap

    def _from_shared(self, newer_than: float, any_format: bool = False) -> Snapshot | None:
        if self.shared is None:
            return None
        got = self.shared.get(SNAP_KEY)
        if not got:
            return None
        t, raw = got
        if not isinstance(raw, dict) or t <= newer_than or not (any_format or _current(raw)):
            return None
        return self._adopt(raw, t, "easytrade")

    def _older_shared(self, why: str) -> Snapshot | None:
        """Nothing in memory and Easy Trade can't be read now: serve the last copy in Redis (kept 3 days), marked old."""
        got = self._from_shared(newer_than=0, any_format=True)
        if got is not None:
            with self._state:
                got.stale, got.error = True, why
        return got

    def _from_file(self) -> Snapshot | None:
        if not self._file or not os.path.isfile(self._file):
            return None
        with open(self._file, encoding="utf-8") as fh:
            raw = json.load(fh)
        return self._adopt(raw, float(raw.get("fetched_at") or os.path.getmtime(self._file)), "file")

    def fetch(self) -> dict:
        """Reads one snapshot from Easy Trade: 6 queries, 3 at a time (one MCP session each)."""
        sqls = [("d", i, isql.designs_sql(i)) for i in range(isql.DESIGN_PARTS)] + [("m", 0, isql.MONTHS_SQL), ("s", 0, isql.MASTERS_SQL)]
        clients = [self.client(i) for i in range(3)]

        def run(job):
            n, (kind, part, sql) = job
            rows = clients[n % len(clients)].query(sql)
            return kind, part, (rows[0].get("blob") if rows else "") or ""

        with ThreadPoolExecutor(max_workers=len(clients)) as ex:
            got = list(ex.map(run, enumerate(sqls)))
        designs = [""] * isql.DESIGN_PARTS
        raw = {"designs": designs, "months": "", "masters": "", "format": FORMAT}
        for kind, part, blob in got:
            if kind == "d":
                designs[part] = blob
            elif kind == "m":
                raw["months"] = blob
            else:
                raw["masters"] = blob
        if not any(designs):
            raise EasyTradeError("Easy Trade sent no stock rows.")
        raw["cities"] = self._cities(clients[0])
        return raw

    def _cities(self, client) -> str:
        """City names by id, kept a day. Never fails the stock read: on any trouble the last list (or none) is used."""
        when, blob = getattr(self, "_city_cache", (0.0, ""))
        if blob and time.time() - when < CITY_KEEP:
            return blob
        try:
            rows = client.query(isql.CITIES_SQL)
            got = (rows[0].get("blob") if rows else "") or ""
            if got:
                self._city_cache = (time.time(), got)
                return got
        except Exception as e:  # noqa: BLE001 - the city is a nice-to-have
            log.warning("city names not read: %s", e)
        return blob

    def _refresh(self) -> Snapshot | None:
        """Brings the snapshot up to date: a newer shared copy if there is one, else one read of Easy Trade
        (unless another server is reading it right now)."""
        with self._lock:
            have = self._snap
            fresh_after = time.time() - self.interval()
            if have and have.raw is not None and (have.fetched_at or 0) >= fresh_after and not have.error and _current(have.raw):
                return have
            got = self._from_shared(newer_than=max(fresh_after, (have.fetched_at or 0) if have else 0))
            if got is not None:
                return got
            if not self.configured:
                if have is None or have.raw is None:
                    got = self._from_file()
                    if got is not None:
                        return got
                    with self._state:
                        self._snap = Snapshot(None, None, "", error="Easy Trade is not set up yet: add ETRADE_MCP_URL "
                                              "and ETRADE_MCP_TOKEN to the server's settings.")
                return self._snap
            if time.time() < self._next_try:
                return have if have is not None and have.raw is not None else (self._older_shared(
                    "Easy Trade could not be read just now; showing the last copy.") or have)
            if self.shared is not None and not self.shared.claim(SNAP_KEY, 180):
                self._next_try = time.time() + 20     # another server is reading Easy Trade; its copy lands in Redis
                return have if have is not None and have.raw is not None else (self._older_shared(
                    "Easy Trade is being read; showing the last copy.") or have)
            started = time.time()
            try:
                raw = self.fetch()
            except Exception as e:  # noqa: BLE001 - keep serving the last good copy
                msg = str(e) if isinstance(e, EasyTradeError) else f"Easy Trade read failed ({type(e).__name__})."
                log.warning("inventory refresh failed: %s", msg)
                self._next_try = time.time() + FAIL_WAIT    # never hammer the tunnel (it has a monthly limit)
                if self.shared is not None:
                    self.shared.hold(SNAP_KEY, FAIL_WAIT)       # ... nor let every other server try again at once
                with self._state:
                    if self._snap is not None and self._snap.raw is not None:
                        self._snap.error, self._snap.stale = msg, True
                        return self._snap
                older = self._older_shared(msg)
                if older is not None:
                    return older
                with self._state:
                    self._snap = Snapshot(None, None, "", error=msg)
                    return self._snap
            snap = self._adopt(raw, started, "easytrade")
            if self.shared is not None:
                self.shared.put(SNAP_KEY, started, raw, digest=snap.version, keep=3 * 24 * 3600)
            return snap

    def _refresh_bg(self):
        with self._state:
            if self._bg is not None and self._bg.is_alive():
                return
            self._bg = threading.Thread(target=self._refresh, daemon=True, name="inventory-refresh")
            self._bg.start()

    def get(self, wait: bool = False) -> Snapshot:
        """The snapshot to serve now. An old copy is served at once and refreshed behind it (wait=True refreshes
        first: the warm-up call). With no copy at all, the first read is waited for."""
        with self._state:
            have = self._snap
        if (have is None or have.raw is None) and not wait and self.configured:
            # A server that just started: show the last copy in Redis at once (no ~10 s Easy Trade wait for the
            # first visitor), and read Easy Trade behind it when that copy is due.
            got = self._from_shared(newer_than=0, any_format=True)
            if got is not None:
                if time.time() - (got.fetched_at or 0) > self.interval() or not _current(got.raw):
                    with self._state:
                        got.stale = True
                    self._refresh_bg()
                return got
        if have is None or have.raw is None:
            got = self._refresh()             # waits; after a failure _refresh answers at once until the back-off ends
            return got or Snapshot(None, None, "", error="Easy Trade could not be read.")
        age = time.time() - (have.fetched_at or 0)
        if not _current(have.raw):
            age = float("inf")                # made by older code: read Easy Trade again (this copy is served meanwhile)
        if age > self.interval() or have.error:
            if wait:
                return self._refresh() or have
            self._refresh_bg()
            if age > self.interval():
                have.stale = True
        return have

    # -- top shops (asked for a report only) ----------------------------------------------------------------------
    def top_shops(self, supplier_ids: list[int]) -> list[dict] | None:
        key = tuple(sorted(set(int(s) for s in supplier_ids)))
        hit = self._shops.get(key)
        if hit and time.time() - hit[0] < 6 * 3600:
            return hit[1]
        if not self.configured:
            return None
        try:
            rows = self.client(0).query(isql.shops_sql(list(key)))
        except Exception as e:  # noqa: BLE001
            log.warning("top shops failed: %s", e)
            return None
        self._shops[key] = (time.time(), rows)
        return rows


class PhotoStore:
    """Design photos: memory, then Redis, then Easy Trade (asked 10 at a time; requests arriving together share a call)."""

    def __init__(self, feed: InventoryFeed):
        self.feed = feed
        self._mem: dict[int, tuple[bytes, str] | None] = {}
        self._when: dict[int, float] = {}
        self._lock = threading.Lock()
        self._wanted: dict[int, threading.Event] = {}
        self._worker: threading.Thread | None = None
        self.calls = 0

    def _remember(self, i: int, photo):
        with self._lock:
            if len(self._mem) > 3000:
                for k in list(self._mem)[:500]:
                    self._mem.pop(k, None)
                    self._when.pop(k, None)
            self._mem[i] = photo
            self._when[i] = time.time()

    def cached(self, i: int):
        """(found, photo) from memory or Redis without asking Easy Trade."""
        with self._lock:
            if i in self._mem:
                photo = self._mem[i]
                if photo is not None or time.time() - self._when.get(i, 0) < NO_PHOTO_KEEP:
                    return True, photo
        sh = self.feed.shared
        if sh is not None:
            got = sh.get(("photo", PHOTO_SIZE, i))
            if got:
                _t, v = got
                if isinstance(v, dict) and v.get("b64"):
                    import base64
                    photo = (base64.b64decode(v["b64"]), v.get("mime") or "image/jpeg")
                    self._remember(i, photo)
                    return True, photo
                if isinstance(v, dict) and v.get("none"):
                    self._remember(i, None)
                    return True, None
        return False, None

    def _store(self, got: dict):
        import base64
        sh = self.feed.shared
        for i, photo in got.items():
            self._remember(i, photo)
            if sh is not None:
                if photo is None:
                    sh.put(("photo", PHOTO_SIZE, i), time.time(), {"none": True}, keep=NO_PHOTO_KEEP)
                else:
                    sh.put(("photo", PHOTO_SIZE, i), time.time(), {"b64": base64.b64encode(photo[0]).decode(), "mime": photo[1]},
                           keep=PHOTO_KEEP)

    def _ask(self, ids: list[int]):
        try:
            client = self.feed.client(3)          # its own session, so photos never wait behind a snapshot read
            self.calls += 1
            got = client.photos(ids, PHOTO_SIZE)
        except Exception as e:  # noqa: BLE001 - a photo is never worth an error page
            log.warning("photos failed: %s", e)
            return
        self._store(got)

    def _run(self):
        while True:
            time.sleep(0.15)                      # let requests that arrive together join one call
            with self._lock:
                batch = list(self._wanted.items())[:PHOTO_BATCH]
            if not batch:
                with self._lock:
                    if not self._wanted:
                        self._worker = None
                        return
                continue
            self._ask([i for i, _e in batch])
            with self._lock:
                for i, ev in batch:
                    self._wanted.pop(i, None)
                    ev.set()

    def get(self, i: int, timeout: float = 25.0):
        """Photo of one design, or None (no photo / Easy Trade not set up / too slow)."""
        found, photo = self.cached(i)
        if found or not self.feed.configured:
            return photo
        with self._lock:
            ev = self._wanted.get(i)
            if ev is None:
                ev = self._wanted[i] = threading.Event()
            if self._worker is None:
                self._worker = threading.Thread(target=self._run, daemon=True, name="photo-batch")
                self._worker.start()
        ev.wait(timeout)
        with self._lock:
            return self._mem.get(i)

    def prefetch(self, ids, limit_seconds: float = 60.0) -> int:
        """Fetches the photos not held yet, 10 per call. Returns how many calls were made."""
        if not self.feed.configured:
            return 0
        need = []
        for i in dict.fromkeys(int(x) for x in ids):
            found, _p = self.cached(i)
            if not found:
                need.append(i)
        end = time.time() + limit_seconds
        calls = 0
        for k in range(0, len(need), PHOTO_BATCH):
            if time.time() > end:
                break
            self._ask(need[k:k + PHOTO_BATCH])
            calls += 1
        return calls
