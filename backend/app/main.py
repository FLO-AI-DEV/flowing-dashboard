"""Flo-Wing Operations API (read-only).

Every dashboard is one GET endpoint that takes its filters as query parameters (repeat a parameter to select
several values: ?month=April-26&month=May-26) and returns ready-to-draw JSON: KPIs, tables and chart series.
GET /api/alerts returns the WhatsApp messages built from the same numbers (for the Iris trigger tab).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import queue
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from typing import Annotated

import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from .config import SHEET_REGISTRY, get_settings
from .core import FY_LABEL, FY_MONTH_LABELS, MONTHNO_TO_LABEL, now_ist, today_ist
from .assistant import Assistant
from .assistant import glossary
from .assistant import merch
from .assistant.analyst import GeminiAnalyst, build_facts, wants_analysis
from .assistant.datatools import DataTools
from .assistant import stock
from .assistant.gemini import GeminiInterpreter
from .assistant.memory import AnswerCache, ChatMemory
from .assistant.fmt import value as fmt_value
from .dashboards import enquiries as enqs
from .dashboards import orders as ords
from .dashboards import payments as pays
from .dashboards import returns as rets
from .dashboards import logistics as logi
from .dashboards import vendors as vends
from .dashboards import po_tracker as potr
from .dashboards import bills_no_po as bnp
from .dashboards import purchase as purch
from .dashboards import inventory as inv
from .dashboards import inventory_pdf as inv_pdf
from .dashboards import inventory_xlsx as inv_xlsx
from .inventory_feed import InventoryFeed
from . import nudges
from .store import DEFAULT_PO_WINDOW, DEFAULT_RET_WINDOW, PO_WINDOWS, RET_WINDOWS, Dataset, DataStore, meta

API_VERSION = "1.4.0-po"


@lru_cache(maxsize=1)
def get_store() -> DataStore:
    settings = get_settings()
    if settings.data_source == "google":
        from .sources.google import GoogleSheetSource
        from .sharedcache import SharedCache
        return DataStore(GoogleSheetSource(settings.service_account_info), settings, shared=SharedCache.from_env())
    from .sources.demo import DemoSheetSource
    return DataStore(DemoSheetSource(), settings)


@asynccontextmanager
async def lifespan(_app):
    if os.getenv("SERVE_FRONTEND") == "1" or os.getenv("KEEP_WARM") == "1":    # a long-running local server
        get_store().keep_warm()
    if os.getenv("WARM_UP", "on").strip().lower() not in ("off", "0", "false", "no"):
        threading.Thread(target=_warm_up, daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan, title="Flo-Wing Operations API", version=API_VERSION, docs_url="/api/docs", openapi_url="/api/openapi.json")
app.add_middleware(GZipMiddleware, minimum_size=1024)
_origins = get_settings().cors_origins
if _origins:
    app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["GET", "POST"],
                       allow_headers=["Authorization", "Content-Type"])


@app.middleware("http")
async def no_store(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/inventory/photo/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# ------------------------------------------------------------------------------------------------ auth
def _sign(payload: str) -> str:
    key = get_settings().token_secret.encode()
    return base64.urlsafe_b64encode(hmac.new(key, payload.encode(), hashlib.sha256).digest()).decode().rstrip("=")


def make_token() -> str:
    exp = int(time.time()) + get_settings().token_hours * 3600
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"{payload}.{_sign(payload)}"


def check_token(token: str) -> bool:
    try:
        payload, sig = token.split(".", 1)
        if not hmac.compare_digest(sig, _sign(payload)):
            return False
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return int(data.get("exp", 0)) > time.time()
    except Exception:
        return False


def require_auth(authorization: str | None = Header(default=None)):
    if not get_settings().passcode:
        return
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not token or not check_token(token):
        raise HTTPException(status_code=401, detail="Sign in required.")


class Login(BaseModel):
    passcode: str


@app.get("/api/auth/status")
def auth_status(authorization: str | None = Header(default=None)):
    required = bool(get_settings().passcode)
    token = (authorization or "").removeprefix("Bearer ").strip()
    return {"required": required, "signed_in": (not required) or (bool(token) and check_token(token))}


_failed_logins: dict[str, list[float]] = {}


@app.post("/api/auth/login")
def login(body: Login):
    passcode = get_settings().passcode
    if not passcode:
        return {"token": "", "required": False}
    now = time.time()
    recent = [t for t in _failed_logins.get("all", []) if now - t < 60]
    if len(recent) >= 10:
        raise HTTPException(status_code=429, detail="Too many attempts. Wait a minute and try again.")
    if not hmac.compare_digest(body.passcode.encode(), passcode.encode()):
        _failed_logins["all"] = recent + [now]
        raise HTTPException(status_code=401, detail="That passcode is not right.")
    return {"token": make_token(), "required": True, "expires_in_hours": get_settings().token_hours}


# ------------------------------------------------------------------------------------------------ helpers
def _need(ds: Dataset):
    if ds.data is None:
        raise HTTPException(status_code=503, detail=ds.error or f"{SHEET_REGISTRY[ds.kind]['name']} is unavailable.")
    return ds.data


def _envelope(body: dict, *datasets: Dataset) -> dict:
    s = get_settings()
    metas = [meta(d) for d in datasets]
    synced = [m["synced_at"] for m in metas if m["synced_at"]]
    return {"meta": {"fy": FY_LABEL, "fy_months": FY_MONTH_LABELS, "source": s.data_source, "ttl": s.live_ttl,
                     "server_time": now_ist().isoformat(), "synced_at": min(synced) if synced else None,
                     "version": "-".join(m["version"] for m in metas), "stale": any(m["stale"] for m in metas),
                     "sources": metas},
            **body}


_built: "dict[tuple, dict]" = {}
_built_lock = threading.Lock()


def _memo(name: str, datasets: tuple, params, build) -> dict:
    """A page built from the same data version (and filters) as before is served as it was built: the Merchandise
    pages take seconds of pandas work per build on Vercel, and their sheets change far less often than they are opened."""
    key = (name, tuple(d.version for d in datasets), json.dumps(params, sort_keys=True, default=str))
    with _built_lock:
        hit = _built.get(key)
    if hit is not None:
        return hit
    body = build()
    with _built_lock:
        if len(_built) > 400:
            _built.clear()
        _built[key] = body
    return body


def _clean(values: list[str] | None) -> list[str]:
    return [v for v in (values or []) if v not in ("", "All")]


# One Query() per parameter (a shared Query instance would bind every list parameter to the first one's name).
Multi = Annotated[list[str], Query()]


# ------------------------------------------------------------------------------------------------ routes
@app.get("/api/health")
def health():
    s = get_settings()
    return {"ok": True, "version": API_VERSION, "source": s.data_source, "ttl": s.live_ttl,
            "auth_required": bool(s.passcode), "assistant": _assistant_mode()}


@app.get("/api/status", dependencies=[Depends(require_auth)])
def status():
    s = get_settings()
    return {"source": s.data_source, "ttl": s.live_ttl, "fy": FY_LABEL, "server_time": now_ist().isoformat(),
            "sources": get_store().status()}


@app.post("/api/refresh", dependencies=[Depends(require_auth)])
def refresh():
    done = get_store().refresh()
    if done:
        with _fetched_lock:
            _fetched.clear()          # the assistant's copies of the pages too
    return {"refreshed": done, "cooldown": get_settings().refresh_cooldown}


def _orders():
    ds = get_store().dataset("orders")
    return _need(ds), ds


@app.get("/api/home", dependencies=[Depends(require_auth)])
def home(month: Multi = [], channel: Multi = [], sales_person: Multi = []):
    """Four numbers, where orders are waiting, and who must act — the owner's one screen."""
    store = get_store()
    both = store.datasets(["orders", "payments", "enquiries"])
    ds, pds, eds = both["orders"], both["payments"], both["enquiries"]
    d = _need(ds)
    f = {"month": _clean(month), "channel": _clean(channel), "sales_person": _clean(sales_person)}
    body = ords.home_dashboard(d, f)
    extra, used = [], [ds]
    if eds.data is not None:      # customer care and payments join "Needs action"; Today still works if either sheet is down
        extra += enqs.enquiry_actions(eds.data)
    if pds.data is not None:
        extra += pays.po_actions(pds.data)
        body["notices"] = body["notices"] + [n for n in pds.data.get("issues", []) if n["kind"] != "info"]
        used.append(pds)
    else:
        body["notices"] = body["notices"] + [{"kind": "warning", "text": f"Payment follow-up not loaded: {pds.error}"}]
    rank = {"bad": 0, "warn": 1, "good": 2}
    body["actions"] = sorted(body["actions"] + extra, key=lambda r: (rank[r["tone"]], -r["late"], -r["oldest_days"]))
    return _envelope(body, *used)


def _po(window: str):
    if window not in PO_WINDOWS:
        window = DEFAULT_PO_WINDOW
    ds = get_store().payments_dataset(window)
    return _need(ds), ds


@app.get("/api/po", dependencies=[Depends(require_auth)])
def po_overview(window: str = DEFAULT_PO_WINDOW, range: str = "", bucket: str = ""):
    """PO follow-up: how many POs are on track / due / overdue, and one row per caller and per sales person.
    Only the rows of `window` are read from the (very long) PO log."""
    d, ds = _po(window)
    body = pays.po_overview(d, period=range, bucket=bucket)
    body["windows"] = [{"key": k, "label": v[0]} for k, v in PO_WINDOWS.items()]
    return _envelope(body, ds)


@app.get("/api/po/person", dependencies=[Depends(require_auth)])
def po_person(role: str, name: str, window: str = DEFAULT_PO_WINDOW, range: str = "", bucket: str = "", order: str = "", focus: str = ""):
    """One caller's (role=crm) or sales person's (role=sp) open POs with what to do about each."""
    d, ds = _po(window)
    try:
        return _envelope(pays.person_dashboard(d, role, name, period=range, bucket=bucket, order=order, focus=focus), ds)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown person.")


@app.get("/api/po/report", dependencies=[Depends(require_auth)])
def po_report(role: str, name: str, window: str = DEFAULT_PO_WINDOW):
    """A small performance report for one sales person (role=sp) or caller (role=crm)."""
    d, ds = _po(window)
    try:
        return _envelope(pays.person_report(d, role, name), ds)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown person.")


@app.get("/api/vendors", dependencies=[Depends(require_auth)])
def vendor_orders():
    """Vendor visits: how far each supplier visit has got (selected, PO details, order, PO issued, PO sent), what is
    stuck, and which sent-to-vendor suppliers have turned into purchase orders in Easy Trade."""
    store = get_store()
    both = store.datasets(["vendors", "po_tracker"])      # both sheets at once
    ds = both["vendors"]
    d = _need(ds)
    pds = both["po_tracker"]               # the PO tracker is optional here: without it the handover is just empty
    return _envelope(_memo("vendors", (ds, pds), None, lambda: vends.vendors_dashboard(d, pds.data)), ds)


@app.get("/api/po-tracker", dependencies=[Depends(require_auth)])
def po_tracker(vendor: Multi = [], city: Multi = [], omonth: Multi = [], dmonth: Multi = [], dept: Multi = [],
               fabric: Multi = [], pattern: Multi = [], age: Multi = [], week: Multi = []):
    """Merchandiser PO tracker: ordered / received / pending by vendor, city, month, department, fabric and pattern,
    plus the call list of lines past their delivery date. Every filter narrows both views."""
    ds = get_store().po_tracker_dataset()
    d = _need(ds)
    f = {"vendor": _clean(vendor), "city": _clean(city), "omonth": _clean(omonth), "dmonth": _clean(dmonth),
         "dept": _clean(dept), "fabric": _clean(fabric), "pattern": _clean(pattern),
         "age": _clean(age), "week": _clean(week)}
    return _envelope(_memo("po_tracker", (ds,), f, lambda: potr.po_tracker_dashboard(d, f)), ds)


@app.get("/api/bills-no-po", dependencies=[Depends(require_auth)])
def bills_no_po():
    """Merchandise: purchase bills that are not linked to a PO (so the team can link them), and how much of the purchase a PO covers."""
    ds = get_store().bills_dataset()
    d = _need(ds)
    return _envelope(_memo("bills_no_po", (ds,), None, lambda: bnp.bills_dashboard(d["bills"], pd.DataFrame())), ds)


@app.get("/api/purchase", dependencies=[Depends(require_auth)])
def purchase(vendor: Multi = [], city: Multi = [], month: Multi = [], dept: Multi = [], fabric: Multi = [], pattern: Multi = [], mode: str = "total"):
    """Merchandise purchase tracker: everything bought, with and without a PO, by vendor, month and mix. mode = total | with | without."""
    ds = get_store().purchase_dataset()
    d = _need(ds)
    f = {"vendor": _clean(vendor), "city": _clean(city), "month": _clean(month), "dept": _clean(dept), "fabric": _clean(fabric), "pattern": _clean(pattern)}
    return _envelope(_memo("purchase", (ds,), [f, mode], lambda: purch.purchase_dashboard(d, f, mode)), ds)


# ------------------------------------------------------------------------------------------------ inventory (Easy Trade)
@lru_cache(maxsize=1)
def get_feed() -> InventoryFeed:
    store = get_store()
    return InventoryFeed(shared=getattr(store.raw, "shared", None))


def _photo_url(design_id: int) -> str:
    """<img> cannot send the sign-in token, so each photo address carries its own signature (it opens that photo only)."""
    # v=2: new address, so blanks browsers kept from before photos worked are not reused
    return f"/api/inventory/photo/{design_id}?s={_sign(f'photo:{design_id}')[:22]}&v=2"


def datetime_from_ts(ts: float | None) -> datetime | None:
    return datetime.fromtimestamp(ts, tz=now_ist().tzinfo) if ts else None


_inv_parsed: dict = {}
_inv_lock = threading.Lock()
_inv_parse_lock = threading.Lock()


def _inventory_data() -> tuple[dict, Dataset]:
    """The parsed snapshot (designs with every derived field) for the current Easy Trade read, plus its Dataset for the
    page envelope. Fabric names come from the purchase sheet when it is already in memory."""
    snap = get_feed().get()
    if snap.raw is None:
        raise HTTPException(status_code=503, detail=snap.error or "Easy Trade could not be read.")
    purchase = get_store().peek("purchase") or {}
    key = (snap.version, bool(purchase), str(now_ist().date()))
    with _inv_lock:
        hit = _inv_parsed.get("data")
    if hit is None or hit[0] != key:
        with _inv_parse_lock:                  # parse once: requests arriving together wait for the same parse
            with _inv_lock:
                hit = _inv_parsed.get("data")
            if hit is None or hit[0] != key:
                lines = purchase.get("lines")
                fabrics = inv.fabric_lookup(lines) if lines is not None else {}
                data = inv.parse_snapshot(snap.raw, fabrics)
                with _inv_lock:
                    _inv_parsed["data"] = hit = (key, data)
    version = hashlib.sha1(json.dumps(key, default=str).encode()).hexdigest()[:12]
    ds = Dataset("inventory", hit[1], snap.fetched_at, version, error=snap.error, stale=snap.stale)
    return hit[1], ds


def _inv_filters(vendor, outfit, fabric, dept, band, month=None, city=None) -> dict:
    return {"vendor": _clean(vendor), "city": _clean(city), "outfit": _clean(outfit), "fabric": _clean(fabric), "dept": _clean(dept), "band": _clean(band),
            "month": _clean(month)}


@app.get("/api/inventory", dependencies=[Depends(require_auth)])
def inventory(vendor: Multi = [], city: Multi = [], outfit: Multi = [], fabric: Multi = [], dept: Multi = [], band: Multi = [],
              idle: str = "", since: str = "", until: str = "", month: Multi = []):
    """Merchandise inventory report from Easy Trade: live stock (operations) and what to repeat / what is stuck
    (management). idle = days without a sale for the stuck list; since / until = last arrival between these dates."""
    data, ds = _inventory_data()
    f = _inv_filters(vendor, outfit, fabric, dept, band, month, city)
    so = inv.stuck_options(idle, since, until)
    params = [f, {k: so[k] for k in ("idle", "from", "to")}]
    body = _memo("inventory", (ds,), params, lambda: inv.inventory_dashboard(data, f, so, _photo_url))
    return _envelope(body, ds)


@app.get("/api/inventory/report.pdf", dependencies=[Depends(require_auth)])
def inventory_report(vendor: Multi = [], city: Multi = [], outfit: Multi = [], fabric: Multi = [], dept: Multi = [], band: Multi = [],
                     idle: str = "", since: str = "", until: str = "", month: Multi = []):
    """The inventory report as a PDF for the chosen filters (what to buy, what to skip)."""
    data, ds = _inventory_data()
    f = _inv_filters(vendor, outfit, fabric, dept, band, month, city)
    so = inv.stuck_options(idle, since, until)
    feed = get_feed()
    feed.photos.prefetch(inv_pdf.report_photo_ids(data, f, so), limit_seconds=60)

    def photo(i: int):
        found, p = feed.photos.cached(i)
        return p[0] if found and p else None

    d = inv.apply_filters(data["designs"], f)
    sups = sorted({int(x) for x in d["sup"].unique()}) if (f["vendor"] or f["city"]) else []
    shops = feed.top_shops(sups) if (sups or not (f["vendor"] or f["city"])) and len(d) else None
    read_at = datetime_from_ts(ds.fetched_at)
    pdf = inv_pdf.build_pdf(data, f, so, photo, shops, read_at)
    name = re.sub(r"[^A-Za-z0-9]+", "_", inv_pdf.scope_name(f)).strip("_")[:60] or "All_vendors"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="Inventory_{name}_{now_ist():%d-%b-%Y}.pdf"'})


@app.get("/api/inventory/shops", dependencies=[Depends(require_auth)])
def inventory_shops(vendor: Multi = [], city: Multi = [], outfit: Multi = [], fabric: Multi = [], dept: Multi = [], band: Multi = [], month: Multi = []):
    """The shops that bought the most of the filtered designs this year (read from Easy Trade on its own, so the page opens without waiting)."""
    data, ds = _inventory_data()
    f = _inv_filters(vendor, outfit, fabric, dept, band, month, city)
    d = inv.apply_filters(data["designs"], f)
    sups = sorted({int(x) for x in d["sup"].unique()}) if (f["vendor"] or f["city"]) else []
    rows = get_feed().top_shops(sups) if (sups or not (f["vendor"] or f["city"])) and len(d) else None
    return _envelope({"shops": inv.shops_table(rows)}, ds)


@app.get("/api/inventory/designs", dependencies=[Depends(require_auth)])
def inventory_designs(kind: str = "biggest", rank: str = "pieces", table: int = 1, vendor: Multi = [], city: Multi = [], outfit: Multi = [], fabric: Multi = [],
                      dept: Multi = [], band: Multi = [], month: Multi = []):
    """The Biggest stock / Stuck stock list, loaded when it is opened: for "stuck" the photo cards (ranked by pieces or by the
    least sold), and every other design as a row (table=1, only asked for one vendor)."""
    data, ds = _inventory_data()
    f = _inv_filters(vendor, outfit, fabric, dept, band, month, city)
    kind = "stuck" if kind == "stuck" else "biggest"
    return _envelope({"kind": kind, "rank": "sold" if rank == "sold" else "pieces",
                      **inv.design_list(inv.apply_filters(data["designs"], f), kind, "sold" if rank == "sold" else "pieces", _photo_url, bool(table))}, ds)


@app.get("/api/inventory/designs.xlsx", dependencies=[Depends(require_auth)])
def inventory_designs_xlsx(kind: str = "biggest", rank: str = "pieces", vendor: Multi = [], city: Multi = [], outfit: Multi = [], fabric: Multi = [],
                           dept: Multi = [], band: Multi = [], month: Multi = []):
    """One of the design lists (Biggest stock / Stuck stock) as an Excel file with a tiny photo on each row."""
    data, ds = _inventory_data()
    f = _inv_filters(vendor, outfit, fabric, dept, band, month, city)
    kind = "stuck" if kind == "stuck" else "biggest"
    rank = "sold" if rank == "sold" else "pieces"
    d = inv.apply_filters(data["designs"], f)
    feed = get_feed()
    feed.photos.prefetch(inv_xlsx.photo_ids(d, kind, rank), limit_seconds=60)

    def photo(i: int):
        found, p = feed.photos.cached(i)
        return p[0] if found and p else None

    scope = inv_pdf.scope_name(f)
    body = inv_xlsx.build_xlsx(d, kind, rank, scope, photo)
    name = re.sub(r"[^A-Za-z0-9]+", "_", scope).strip("_")[:50] or "All_vendors"
    return Response(body, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{"Stuck_stock" if kind == "stuck" else "Biggest_stock"}_{name}_{now_ist():%d-%b-%Y}.xlsx"'})


@app.get("/api/inventory/design/{design_id}", dependencies=[Depends(require_auth)])
def inventory_design(design_id: int):
    """One design with all its figures and its photo (what opens when a row of a table is clicked)."""
    data, ds = _inventory_data()
    d = data["designs"]
    hit = d[d["id"] == design_id]
    if hit.empty:
        raise HTTPException(status_code=404, detail="That design is not in the stock read.")
    return _envelope({"card": inv.design_card(hit.iloc[0], _photo_url)}, ds)


_NO_PHOTO = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 150">'
             '<path d="M44 58h32l6 8h10v40H28V66h10z" fill="none" stroke="#a3abbb" stroke-width="3"/>'
             '<circle cx="60" cy="86" r="11" fill="none" stroke="#a3abbb" stroke-width="3"/>'
             '<text x="60" y="128" font-family="sans-serif" font-size="11" fill="#7b8395" text-anchor="middle">No photo</text></svg>')


@app.get("/api/inventory/photo/{design_id}")
def inventory_photo(design_id: int, s: str = ""):
    """One design's photo from Easy Trade (signed address; kept by the browser for a week)."""
    if not hmac.compare_digest(s, _sign(f"photo:{design_id}")[:22]):
        raise HTTPException(status_code=403, detail="Not allowed.")
    store = get_feed().photos
    photo = store.get(design_id)
    if photo is None:
        # Keep the blank only when Easy Trade said "no photo". If Easy Trade was not set up, failed or was slow,
        # the browser must ask again next time instead of showing a blank for an hour.
        confirmed = store.cached(design_id)[0]
        cache = "private, max-age=3600" if confirmed else "no-store"
        return Response(_NO_PHOTO, media_type="image/svg+xml", headers={"Cache-Control": cache})
    return Response(photo[0], media_type=photo[1], headers={"Cache-Control": "private, max-age=604800, immutable",
                                                            "X-Content-Type-Options": "nosniff"})


def _inventory_default():
    """Warm-up: the page as it opens (no filters), so the first visitor does not wait."""
    inventory()


def _inventory_photos_warm(limit_seconds: float = 40.0):
    """Warm-up: photos of the designs the opening page shows (fetched once, then kept in Redis for 60 days)."""
    try:
        data, ds = _inventory_data()
        so = inv.stuck_options(None, None, None)
        body = _memo("inventory", (ds,), [_inv_filters([], [], [], [], []), {k: so[k] for k in ("idle", "from", "to")}],
                     lambda: inv.inventory_dashboard(data, {}, so, _photo_url))
        ids = [c["id"] for c in body["ops"].get("biggest_stock", {}).get("top", [])[:12] + body["ops"].get("trending", [])[:12] + body["ops"].get("arrivals", [])[:12]
               + body["mgmt"].get("repeat", [])[:24] + body["mgmt"].get("stuck", [])[:24]]
        ids += [fam["lead"]["id"] for fam in body["mgmt"].get("families", [])]
        get_feed().photos.prefetch(ids, limit_seconds=limit_seconds)
    except Exception:  # noqa: BLE001 - best effort
        pass


@app.get("/api/returns", dependencies=[Depends(require_auth)])
def sales_returns(window: str = DEFAULT_RET_WINDOW, box: str = "", client: str = ""):
    """Sales returns (GR): QC pass / fail, calls still to be made, the 90-day policy, months, clients and reasons."""
    if window not in RET_WINDOWS:
        window = DEFAULT_RET_WINDOW
    store = get_store()
    ds, cs = store.returns_dataset(window), store.contacts_dataset()
    d = _need(ds)
    def build():
        body = rets.returns_dashboard(d, box=box, client=client, contacts=cs.data)
        body["windows"] = [{"key": k, "label": v[0]} for k, v in RET_WINDOWS.items()]
        return body
    return _envelope(_memo("returns", (ds, cs), [window, box, client], build), ds)


@app.get("/api/logistics/dispatch", dependencies=[Depends(require_auth)])
def logistics_dispatch(month: str = ""):
    """Dispatch tracker. Operations: bills billed but not sent, and bilty still owed, by transporter. Management: months, speed, transporter report."""
    store = get_store()
    ds, cs = store.dispatch_dataset(), store.contacts_dataset()
    d = _need(ds)
    return _envelope(_memo("dispatch", (ds, cs), [month], lambda: logi.dispatch_dashboard(d, month=month, contacts=cs.data)), ds)


@app.get("/api/logistics/parcels", dependencies=[Depends(require_auth)])
def logistics_parcels(window: str = logi.DEFAULT_PARCEL_WINDOW):
    """Parcel inward log: what arrived at the gate, by type, transport and sender, and goods returns not yet marked received."""
    ds = get_store().parcels_dataset()
    d = _need(ds)
    return _envelope(_memo("parcels", (ds,), [window], lambda: logi.parcels_dashboard(d, window=window)), ds)


@app.get("/api/payments", dependencies=[Depends(require_auth)])
def payments(owner: Multi = [], sales_person: Multi = []):
    """Pending payments, who has not followed up, and collections — from the CRM payment follow-up sheet."""
    ds = get_store().dataset("payments")
    d = _need(ds)
    return _envelope(pays.payments_dashboard(d, {"owner": _clean(owner), "sales_person": _clean(sales_person)}), ds)


@app.get("/api/orders", dependencies=[Depends(require_auth)])
def orders(month: Multi = [], channel: Multi = [], sales_person: Multi = [], stage: Multi = [],
           late_only: bool = False, days: int = 0, range: str = "", order: str = "newest"):
    d, ds = _orders()
    f = {"month": _clean(month), "channel": _clean(channel), "sales_person": _clean(sales_person),
         "stage": _clean(stage), "late_only": late_only, "days": max(0, days), "range": range, "order": order}
    return _envelope(_memo("orders", (ds,), f, lambda: ords.orders_dashboard(d, f)), ds)


@app.get("/api/orders/performance", dependencies=[Depends(require_auth)])
def orders_performance(period: str = "week", channel: Multi = []):
    """The order sheet's KPI page: headline numbers, sales person KRA, what is pending after Mona's reply, who did what."""
    d, ds = _orders()
    f = {"period": period, "channel": _clean(channel)}
    return _envelope(_memo("orders_perf", (ds,), f, lambda: ords.performance_dashboard(d, f)), ds)


@app.get("/api/cause/{key}", dependencies=[Depends(require_auth)])
def cause(key: str, range: str = "", order: str = "oldest"):
    d, ds = _orders()
    try:
        return _envelope(ords.cause_dashboard(d, key, period=range, order=order), ds)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown cause.")


# ------------------------------------------------------------------------------------------------ enquiries
def _enquiries():
    ds = get_store().dataset("enquiries")
    return _need(ds), ds


@app.get("/api/enquiries", dependencies=[Depends(require_auth)])
def enquiries():
    """Customer-care enquiries: today's counts, and what is still open grouped by what it is about."""
    d, ds = _enquiries()
    return _envelope(enqs.home_dashboard(d), ds)


@app.get("/api/enquiries/performance", dependencies=[Depends(require_auth)])
def enquiries_performance(period: str = "today"):
    """The Enquiries page: done-of-total cards, the list behind each, one line per sheet tab and per topic."""
    d, ds = _enquiries()
    return _envelope(_memo("enq_perf", (ds,), [period, str(today_ist().date())], lambda: enqs.performance_dashboard(d, period)), ds)



@app.get("/api/enquiries/cause/{key}", dependencies=[Depends(require_auth)])
def enquiry_cause(key: str, range: str = "", order: str = "oldest", status: str = ""):
    d, ds = _enquiries()
    try:
        return _envelope(enqs.cause_dashboard(d, key, period=range, order=order, status=status), ds)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown enquiry group.")


# ------------------------------------------------------------------------------------------------ nudges
class NudgeBody(BaseModel):
    cause: str
    scope: str = "today"            # today / week / month / older / custom
    min_days: int = 0               # for scope=custom: waiting this many days or more
    force: bool = False             # send again although the same list went out recently
    group: str = "all"              # cause "enquiry": what the enquiries are about; cause "payment": "crm:Kiran" / "sp:Piyush"


def _nudge(body: NudgeBody, send: bool):
    box = nudges.get_outbox(get_settings())
    if box is None:
        raise HTTPException(status_code=404, detail="WhatsApp sending is not set up. Add NUDGE_SHEET_ID to the dashboard settings.")
    if body.cause == "enquiry":
        view, _ds = _enquiries()
    elif body.cause == "payment":
        view, _ds = _po(DEFAULT_PO_WINDOW)
    else:
        d, _ds = _orders()
        view = ords.stage_view(d["orders"])
    try:
        if send:
            return nudges.send(box, view, body.cause, body.scope, body.min_days, body.force, body.group)
        return nudges.preview(box, view, body.cause, body.scope, body.min_days, body.group)
    except nudges.NudgeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:     # the nudges sheet could not be reached
        raise HTTPException(status_code=502, detail=f"Could not reach the nudges sheet: {e}")


class NudgeAllBody(BaseModel):
    role: str = "crm"               # crm = calling team, sp = sales people, kavita = escalation digest
    scope: str = "todo"             # todo / escalated / overdue / all
    force: bool = False


def _nudge_all(body: NudgeAllBody, send: bool):
    box = nudges.get_outbox(get_settings())
    if box is None:
        raise HTTPException(status_code=404, detail="WhatsApp sending is not set up. Add NUDGE_SHEET_ID to the dashboard settings.")
    view, _ds = _po(DEFAULT_PO_WINDOW)
    try:
        return (nudges.send_all if send else nudges.preview_all)(box, view, body.role, body.scope, *([body.force] if send else []))
    except nudges.NudgeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not reach the nudges sheet: {e}")


@app.post("/api/nudge/all/preview", dependencies=[Depends(require_auth)])
def nudge_all_preview(body: NudgeAllBody):
    return _nudge_all(body, send=False)


@app.post("/api/nudge/all/send", dependencies=[Depends(require_auth)])
def nudge_all_send(body: NudgeAllBody):
    return _nudge_all(body, send=True)


@app.get("/api/nudge/who", dependencies=[Depends(require_auth)])
def nudge_who():
    """Whether sending is set up, and who each cause goes to (for the button label)."""
    box = nudges.get_outbox(get_settings())
    if box is None:
        return {"enabled": False, "test_mode": False, "who": {}}
    try:
        return {"enabled": True, "test_mode": box.test_mode, "who": nudges.who(box)}
    except Exception as e:
        return {"enabled": False, "test_mode": box.test_mode, "who": {}, "error": str(e)}


@app.post("/api/nudge/preview", dependencies=[Depends(require_auth)])
def nudge_preview(body: NudgeBody):
    return _nudge(body, send=False)


@app.post("/api/nudge/send", dependencies=[Depends(require_auth)])
def nudge_send(body: NudgeBody):
    return _nudge(body, send=True)


@app.get("/api/team", dependencies=[Depends(require_auth)])
def team(month: Multi = [], channel: Multi = []):
    d, ds = _orders()
    f = {"month": _clean(month), "channel": _clean(channel)}
    return _envelope(_memo("team", (ds,), f, lambda: ords.team_dashboard(d, f)), ds)


@app.get("/api/clients", dependencies=[Depends(require_auth)])
def clients(channel: Multi = [], sales_person: Multi = []):
    d, ds = _orders()
    f = {"channel": _clean(channel), "sales_person": _clean(sales_person)}
    return _envelope(_memo("clients", (ds,), f, lambda: ords.clients_dashboard(d, f)), ds)


@app.get("/api/alerts", dependencies=[Depends(require_auth)])
def alerts():
    """WhatsApp-ready messages: the owner's morning summary and one message per person with late work."""
    both = get_store().datasets(["orders", "payments"])
    ds, pds = both["orders"], both["payments"]
    body = ords.alerts(_need(ds))
    if pds.data is not None:
        body["employees"] = body["employees"] + pays.alerts(pds.data)
        stale = int(pds.data["orders"]["stale"].sum()) if not pds.data["orders"].empty else 0
        if stale:
            body["owner"] += f" Payments: {stale} pending payments not followed up for {pays.FOLLOWUP_DAYS}+ days."
        return _envelope(body, ds, pds)
    return _envelope(body, ds)


# ------------------------------------------------------------------------------------------------ assistant
_FETCH_TTL = 30          # seconds; the sheets themselves are re-read at most every LIVE_TTL (3 minutes)
_fetched: dict = {}
_fetched_lock = threading.Lock()


def _assistant_fetch(page: str, filters: dict) -> dict:
    """The assistant reads the dashboard only through the same read-only functions the pages call. A page it built in
    the last few seconds is reused, so each question does not rebuild all twelve pages."""
    key = (page, json.dumps(filters, sort_keys=True))
    now = time.time()
    with _fetched_lock:
        hit = _fetched.get(key)
    if hit and now - hit[0] < _FETCH_TTL:
        return hit[1]
    out = _assistant_page(page, filters)
    with _fetched_lock:
        if len(_fetched) > 300:
            _fetched.clear()
        _fetched[key] = (now, out)
    return out


def _assistant_page(page: str, filters: dict) -> dict:
    one = {k: (v[0] if v else "") for k, v in filters.items()}
    if page == "home":
        return home(**filters)
    if page == "orders":
        return orders(**filters)
    if page == "team":
        return team(**filters)
    if page == "clients":
        return clients(**filters)
    if page == "payments":
        return payments(**filters)
    if page == "po":
        return po_overview()
    if page == "enquiries":
        return enquiries()
    if page == "returns":
        return sales_returns(client=one.get("client", ""))
    if page == "vendors":
        return vendor_orders()
    if page == "po_tracker":
        return po_tracker(**filters)
    if page == "bills_no_po":
        return merch.bills_view(bills_no_po())
    if page == "purchase":
        return merch.purchase_view(purchase(**filters))
    if page == "inventory":
        return merch.inventory_view(inventory(vendor=filters.get("vendor") or []))
    raise KeyError(page)


@lru_cache(maxsize=1)
def get_assistant() -> Assistant:
    # GEMINI_MODE=labels: the older, stricter helper (sees only the question and label names)
    labels_mode = os.getenv("GEMINI_MODE", "analyst").strip().lower() == "labels"
    return Assistant(_assistant_fetch, today_month=lambda: MONTHNO_TO_LABEL.get(now_ist().month),
                     interpreter=GeminiInterpreter.from_env() if labels_mode else None)


@lru_cache(maxsize=1)
def get_datatools() -> DataTools:
    return DataTools(get_store(), extra={"inventory": lambda: _inventory_data()[1]})


@lru_cache(maxsize=1)
def get_analyst() -> GeminiAnalyst | None:
    return GeminiAnalyst.from_env(tools=get_datatools())


def _assistant_mode() -> str:
    if get_analyst() is not None:
        return f"rules + gemini analyst ({get_analyst().model})"
    if get_assistant().interpreter is not None:
        return "rules + gemini labels"
    return "rules"


# Chat memory and the answer cache live in this process only: they reset when the API restarts.
CHAT_MEMORY = ChatMemory()
ANSWER_CACHE = AnswerCache()

SHEET_PAGES = {"home": ("/", "Today"), "orders": ("/orders", "Orders"), "team": ("/team", "Team"),
               "clients": ("/clients", "Clients"), "payments": ("/payments", "SO follow-up"),
               "po": ("/payments", "SO follow-up"), "enquiries": ("/enquiries", "Enquiries"),
               "returns": ("/returns", "Sales returns"), "vendors": ("/vendors", "Vendor visits"),
               "po_tracker": ("/po-tracker", "PO tracker"), "bills_no_po": ("/bills-no-po", "Bills without PO"),
               "purchase": ("/purchase", "Purchase tracker"), "inventory": ("/inventory", "Inventory report")}


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    context: dict | None = None
    session_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]*$")


class ChatReset(BaseModel):
    session_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]*$")


def _analyst_reply(question: str, history: list, emit=None) -> dict | None:
    analyst = get_analyst()
    if analyst is None:
        return None
    started = time.monotonic()
    if emit:
        emit("status", "Reading the dashboard…")
    try:
        facts, page = build_facts(get_assistant(), question, MONTHNO_TO_LABEL.get(now_ist().month))
    except Exception:  # noqa: BLE001 - never break the chat because a sheet is down
        return None
    facts_s = time.monotonic() - started
    if emit:
        emit("status", "Thinking…")
    text = analyst.answer(question, facts, history, emit=emit)
    timing = {"facts_ms": round(facts_s * 1000), "gemini_ms": round((time.monotonic() - started - facts_s) * 1000)}
    print(f"chat analyst {'ok' if text else 'gave up'} {timing}", flush=True)       # Vercel runtime logs
    if not text:
        if emit:
            emit("reset", "")
        return None
    p = SHEET_PAGES.get(page) if page else None
    return {"answer": text, "page": p[0] if p else None, "page_label": p[1] if p else None, "context": {},
            "understood": True, "intent": "analysis", "engine": "gemini", "timing": timing}


@app.post("/api/chat", dependencies=[Depends(require_auth)])
def chat(body: ChatIn):
    """Flo-Wing Assistant: answers a question from the dashboard's own data (read-only).

    Order (fastest first):
      1. meaning of a word ("GR kya hai")          -> glossary, instant
      2. the same question asked before            -> answer cache (same data version), instant
      3. calculations, look-ups of particular rows -> Gemini analyst with exact data tools (when a key is set)
      4. everything else                           -> the rules; what they can't place goes to the analyst
    The chat's earlier turns (session_id) are kept in memory so follow-ups work.
    """
    return _chat(body)


@app.post("/api/chat/stream", dependencies=[Depends(require_auth)])
def chat_stream(body: ChatIn):
    """The same answer as /api/chat, sent as it is made: one JSON object per line.
    {"t": "status", "text"} what is being looked up · {"t": "delta", "text"} words of the answer ·
    {"t": "reset"} drop the words shown so far · {"t": "done", "reply": {...the /api/chat reply}} (always last)."""
    events: "queue.Queue[dict | None]" = queue.Queue()

    def run():
        try:
            out = _chat(body, emit=lambda kind, text: events.put({"t": kind, "text": text}))
            events.put({"t": "done", "reply": out})
        except Exception:  # noqa: BLE001
            events.put({"t": "done", "reply": {"answer": "Something went wrong on the server. Please try again.",
                                                "page": None, "page_label": None, "context": {}, "understood": False,
                                                "intent": "error", "engine": "rules"}})
        finally:
            events.put(None)

    threading.Thread(target=run, daemon=True).start()

    def lines():
        while (ev := events.get()) is not None:
            yield json.dumps(ev, ensure_ascii=False, default=str) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no",
                                      "Content-Encoding": "identity"})   # gzip would hold lines back


def _chat(body: ChatIn, emit=None) -> dict:
    history = CHAT_MEMORY.history(body.session_id)
    out = glossary.answer(body.message)
    if out is None:
        out = _quick(body.message)       # greetings and short summaries read one or two sheets, not all eight
    key = None
    if out is None and not history:
        try:
            key = AnswerCache.key(body.message, body.context, get_datatools().version())
            out = ANSWER_CACHE.get(key)
        except Exception:  # noqa: BLE001 - the cache is only a shortcut
            key = None
    if out is None:
        out = _answer(body, history, emit)
        if key is not None and out.get("understood"):
            ANSWER_CACHE.put(key, out)
    CHAT_MEMORY.add(body.session_id, body.message, out.get("answer", ""))
    _log_question(body.message, out)
    return out


_HELLO = re.compile(r"^\s*(hi|hello|hey|help|madad|menu|what can you do|kya kar sakte ho)\s*[?!.]*\s*$", re.I)
_ATTENTION = re.compile(r"\b(needs? attention|attention|urgent|alerts?|what should i (check|look at)|who must act|"
                        r"kya dekhna|kya urgent|aaj ka summary|today'?s summary|summary of (everything|all)|"
                        r"sab ka summary|status report|kya chal raha|what happened today|aaj kya hua)\b", re.I)


def _attention_answer() -> dict | None:
    data = home()
    figs = ", ".join(f"{k['label'].lower()} **{fmt_value(k.get('value'), k.get('format'), k.get('unit') or '')}**"
                     for k in data.get("kpis", []))
    lines = [f"**Today**: {figs}." if figs else "**Today**"]
    acts = [a for a in data.get("actions", []) if a.get("tone") in ("bad", "warn")][:8]
    for a in acts:
        late = f", {a['late']} late" if a.get("late") else ""
        lines.append(f"• **{a['who']}** ({a['stage']}{late}): {a.get('what', '')}".rstrip(": "))
    for n in data.get("notices", [])[:3]:
        lines.append(f"• ⚠ {n.get('text', '') if isinstance(n, dict) else n}")
    if len(lines) == 1 and not figs:
        return None
    return {"answer": "\n".join(lines), "page": "/", "page_label": "Today", "context": {}, "understood": True,
            "intent": "overview", "engine": "rules"}


_PO_SPLIT = re.compile(r"\b(escalat\w*|l[123]|past (the )?limit|overdue pos?|due soon|on track|not sent|"
                       r"po (status|buckets?|split))\b", re.I)
# Purchase side (vendor POs, bills, the PO tracker): never the SO follow-up shortcut
_MERCH = re.compile(r"\b(vendors?|suppliers?|tracker|purchases?|bills?|delivery|received|merch\w*|easy ?trade)\b", re.I)
_PIPELINE = re.compile(r"\b(on hold|hold|pipeline|where are (the )?orders|waiting for (mona|po|billing)|"
                       r"kahan atke|kaha atke|stuck)\b", re.I)


def _money(v) -> str:
    return fmt_value(v, "inr")


def _po_split() -> dict:
    d = po_overview()
    lines = ["**SO follow-up** (open POs by days since the PO was sent):"]
    lines += [f"• {b['label']}: **{b['count']}** ({_money(b['amount'])})" for b in d.get("buckets", [])]
    lv = (d.get("escalation") or {}).get("levels") or []
    if lv:
        lines.append("Escalation: " + "; ".join(f"**{x['key']}** {x['count']} ({_money(x['amount'])})" for x in lv) + ".")
    return {"answer": "\n".join(lines), "page": "/payments", "page_label": "SO follow-up", "context": {},
            "understood": True, "intent": "summary", "engine": "rules"}


def _pipeline() -> dict:
    d = home()
    lines = ["**Where orders are waiting:**"]
    for p in d.get("pipeline", []):
        late = f", {p['late']} late" if p.get("late") else ""
        who = f" ({p['owner']})" if p.get("owner") else ""
        lines.append(f"• {p['label']}{who}: **{p['count']}**{late}")
    return {"answer": "\n".join(lines), "page": "/", "page_label": "Today", "context": {}, "understood": True,
            "intent": "summary", "engine": "rules"}


_DEEP = re.compile(r"\b(why|kyun|kyon|explain|compare|comparison|vs|versus|difference|ratio|insights?|analy\w*|"
                   r"calculate|per piece|average)\b|%", re.I)


def _stock_fetch(f: dict, idle: int | None) -> dict:
    return inventory(vendor=f.get("vendor") or [], outfit=f.get("outfit") or [], fabric=f.get("fabric") or [],
                     idle=str(idle or ""))


def _quick(message: str) -> dict | None:
    """Greetings, stock questions, 'what needs attention', the PO split and the order pipeline: answered without parsing."""
    if stock.wants(message) and not (_DEEP.search(message) and get_analyst() is not None):
        try:
            out = stock.answer(message, _stock_fetch)
            if out is not None:
                return out
        except Exception:  # noqa: BLE001 - Easy Trade down and no saved copy: say so, never answer from orders
            return stock.unavailable()
    try:
        if _PO_SPLIT.search(message) and not _MERCH.search(message) and len(message.split()) <= 10:
            return _po_split()
        if _PIPELINE.search(message) and not _MERCH.search(message) and len(message.split()) <= 10:
            return _pipeline()
    except Exception:  # noqa: BLE001 - a sheet that can't be read: fall through to the rules
        pass
    if _HELLO.match(message):
        out = get_assistant().answer("what can you do", None)
        out["answer"] = out["answer"] + "\n\nYou can also ask what any word means, e.g. \"GR kya hai\" or \"what is L3 escalation\"."
        return out
    if _ATTENTION.search(message) and len(message.split()) <= 8:
        try:
            return _attention_answer()
        except Exception:  # noqa: BLE001 - fall back to the rules
            return None
    return None


def _answer(body: ChatIn, history: list, emit=None) -> dict:
    follow_up = bool(history) and len(body.message.split()) <= 4      # "and late?", "uska total?"
    if get_analyst() is not None and (wants_analysis(body.message) or follow_up):
        out = _analyst_reply(body.message, history, emit)
        if out is not None:
            return out
        rules = get_assistant().answer(body.message, body.context)
        return rules | {"answer": rules.get("answer", "") + _QUICK_NOTE}
    rules = get_assistant().answer(body.message, body.context)
    if not rules.get("understood"):
        return _analyst_reply(body.message, history, emit) or rules
    return rules


_QUICK_NOTE = ("\n\n_The detailed look-up took too long, so this is the quick answer. Ask a narrower question, or open the "
               "page for the full list._")


def _build_defaults():
    """Reads every sheet, builds the assistant's tables, and builds the slowest pages as they open (no filters).
    All at once: each sheet's first read can take ~11 s at Google, so one after another took ~45 s, together ~13 s."""
    def run(build):
        try:
            build()
        except Exception:  # noqa: BLE001 - warming up is best effort
            pass
    builds = (home, purchase, vendor_orders, po_tracker, bills_no_po, sales_returns, enquiries, po_overview)
    with ThreadPoolExecutor(max_workers=len(builds)) as ex:
        list(ex.map(run, builds))
    # After purchase: the stock is parsed with its fabric names once, not once without and again with them.
    for build in (_inventory_default, team, orders, clients):      # orders data as home: quick once home has read it
        run(build)


_last_warm = [0.0]
_warm_lock = threading.Lock()
_photos_warmed = [""]


@app.get("/api/warm")
def warm():
    """Keeps the data ready. A free scheduler (e.g. cron-job.org) calls this every 5 minutes: it re-reads the sheets that
    are getting old, saves them to the shared cache and rebuilds the slow pages, so people rarely wait on Google.
    No sign-in needed: it returns no data, runs at most once every 4 minutes (all servers together) and once an hour at night."""
    hour = now_ist().hour
    if (hour >= 22 or hour < 8) and now_ist().minute >= 5:
        return {"ok": True, "skipped": "night: runs once an hour"}       # nobody reads the dashboard at night
    with _warm_lock:
        if time.time() - _last_warm[0] < 240:
            return {"ok": True, "skipped": "ran less than 4 minutes ago"}
        _last_warm[0] = time.time()
    store = get_store()
    if store.raw.shared is not None and not store.raw.shared.claim(("warm",), 240):
        return {"ok": True, "skipped": "another server warmed up less than 4 minutes ago"}
    started = time.monotonic()
    try:
        snap = get_feed().get(wait=True)   # Easy Trade stock: re-read here when due (never more often than INVENTORY_REFRESH_MIN)
    except Exception:  # noqa: BLE001
        snap = None
    _build_defaults()                  # starts background re-reads of whatever is getting old
    store.raw.wait_idle(120)           # let them finish, so the next visitor (and the shared copy) gets fresh data
    _build_defaults()                  # pages for the fresh data (pages whose data did not change are not rebuilt)
    if snap is not None and snap.version and snap.version != _photos_warmed[0]:
        _inventory_photos_warm()       # photos only for a new stock read
        _photos_warmed[0] = snap.version
    if store.raw.shared is not None:
        store.raw.shared.flush(30)
    return {"ok": True, "seconds": round(time.monotonic() - started, 1), "shared_cache": store.raw.shared is not None}


def _warm_up():
    """At start: the Today page, which nearly everyone opens first. Every other page is built when it is first opened
    (building all of them on every start cost tens of seconds of CPU per new server on Vercel)."""
    try:
        home()
    except Exception:  # noqa: BLE001
        pass


@app.post("/api/chat/reset", dependencies=[Depends(require_auth)])
def chat_reset(body: ChatReset):
    """Forget one chat's history (the reset button in the chat window)."""
    CHAT_MEMORY.clear(body.session_id)
    return {"ok": True}


_CHAT_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "chat_questions.log")


def _log_question(question: str, out: dict):
    """Keeps a local list of questions (not answers or figures) so missed ones can be taught to the assistant.
    Turn off with CHAT_LOG=off. On Vercel the disk is read-only, so nothing is written there."""
    if os.getenv("CHAT_LOG", "on").strip().lower() in ("off", "0", "false", "no"):
        return
    try:
        status = "MISSED" if not out.get("understood") else ("GEMINI" if out.get("engine") == "gemini" else "ok")
        with open(_CHAT_LOG, "a", encoding="utf-8") as fh:
            fh.write(f"{now_ist():%Y-%m-%d %H:%M}\t{status}\t{question.strip()[:300]}\n")
    except OSError:
        pass


# ------------------------------------------------------------------------------------------------ static (optional)
_dist = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "frontend", "dist")
if os.getenv("SERVE_FRONTEND") == "1" and os.path.isdir(_dist):
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    app.mount("/assets", StaticFiles(directory=os.path.join(_dist, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        # Real files (logo, favicon) as they are; every page address (/orders, /team, ...) gets the app.
        f = os.path.join(_dist, path)
        if path and not path.startswith("api") and os.path.isfile(f):
            return FileResponse(f)
        return FileResponse(os.path.join(_dist, "index.html"))


@app.exception_handler(Exception)
async def unhandled(request, exc):
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on the server."})
