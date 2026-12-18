"""Stock questions for the chatbot, answered straight from the Inventory report (Easy Trade).

"kitna stock hai", "navya ka stuck stock", "cordset fast movers", "what to repeat from flo", "stock outfit wise",
"maal jo 90 din se nahi bika". The general rules match one figure by its label, which is fine for most pages but
here picks "Stock value" for "how much stock" and can't apply a vendor named in passing, so stock questions come
here first. "Stuck" on its own still means orders waiting (the pipeline), as before.

fetch(filters, idle) -> the Inventory report payload (the same function the page calls, so the chat and the page
always agree). filters = {"vendor": [...], "outfit": [...], "fabric": [...]}.
"""
from __future__ import annotations

import re
from typing import Callable
from urllib.parse import urlencode

from .fmt import fmt_int, inr_short

STOCK = re.compile(r"\b(stock|stocks|inventory|inventry|maal|maal|godown|warehouse|fast[ -]?mov\w*|slow[ -]?mov\w*|"
                   r"dead ?stock|re-?order\w*|top[ -]?up|what to repeat|designs? to repeat|repeat (designs?|kar\w*|order)|"
                   r"best[ -]?sell\w*|selling fast|sold out|nahi bik\w*|nhi bik\w*|not selling|ageing|aging)\b", re.I)
REPEAT = re.compile(r"\b(fast[ -]?mov\w*|repeat\w*|re-?order\w*|top[ -]?up|best[ -]?sell\w*|selling fast|sold out|"
                    r"hot|chal raha|bik raha)\b", re.I)
STUCK = re.compile(r"\b(stuck|dead|slow[ -]?mov\w*|not selling|nahi bik\w*|nhi bik\w*|pada|padi|pade|atka\w*|ageing|aging|"
                   r"old stock|purana)\b", re.I)
RETURNS = re.compile(r"\b(return\w*|sent back|wapas|vapas|back %)\b", re.I)
BREAKDOWN = {"outfit": re.compile(r"\b(outfit|category|categories|type)[ -]?(wise|wice|vise)?\b|\bby outfits?\b", re.I),
             "vendor": re.compile(r"\b(vendor|supplier|party)[ -]?(wise|wice|vise)\b|\bby (vendors?|suppliers?)\b|\bvendors\b", re.I),
             "fabric": re.compile(r"\b(fabric|kapda|material)[ -]?(wise|wice|vise)?\b|\bby fabrics?\b", re.I)}
DAYS = re.compile(r"\b(\d{2,3})\s*\+?\s*(days?|din|dino)\b", re.I)
VALUE = re.compile(r"\b(value|worth|amount|rupees?|rs|₹|kitne ka|kitne paise|cost)\b", re.I)

# How people write the outfit names of the Inventory report (lower case, letters and digits only).
OUTFIT_WORDS = {"coord": "Co-ord set", "cordset": "Co-ord set", "cordsets": "Co-ord set", "coordset": "Co-ord set",
                "coordsets": "Co-ord set", "3pc": "3 pc suit", "3piece": "3 pc suit", "threepiece": "3 pc suit",
                "suit": "3 pc suit", "suits": "3 pc suit", "kurtis": "Kurti", "kurti": "Kurti", "gowns": "Gown",
                "sarees": "Saree", "saree": "Saree", "sari": "Saree", "kaftans": "Kaftan", "jackets": "Jacket",
                "tops": "Top", "dress": "Western dress", "dresses": "Western dress", "unstitched": "Fabric / unstitched"}
NOISE = {"stock", "stocks", "inventory", "what", "which", "kitna", "kitne", "kitni", "how", "much", "many", "have",
         "with", "from", "repeat", "stuck", "fast", "movers", "moving", "slow", "designs", "design", "outfit", "fabric",
         "vendor", "vendors", "wise", "total", "show", "list", "batao", "bata", "dikhao", "abhi", "pieces", "value",
         "sold", "sell", "selling", "days", "more", "than", "should", "need", "order", "orders", "maal", "kaun", "konsa",
         "konse", "kaunse", "best", "top", "aaj", "today", "this", "that", "there", "their", "they", "jaipur", "kolkata",
         "surat", "delhi", "mumbai", "ahmedabad", "creation", "creations", "fashion", "fashions", "textile", "textiles",
         "private", "limited", "apparels", "enterprises", "prints", "ethnic", "house"}


def wants(message: str) -> bool:
    return bool(STOCK.search(message or ""))


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _words(message: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", message.lower()) if len(w) >= 3 and w not in NOISE]


def pick_filters(message: str, options: dict) -> dict:
    """Vendor, outfit and fabric named in the question, as the page's own option values."""
    q = _squash(message)
    words = _words(message)
    out: dict[str, list[str]] = {}
    outfits = options.get("outfit") or []
    got = [o for o in outfits if len(_squash(o)) >= 4 and _squash(o) in q]
    got += [v for w, v in OUTFIT_WORDS.items() if w in q and v in outfits and v not in got]
    if "Kurta pant set" in got or "Kurta palazzo set" in got or "Kurta dupatta set" in got:
        got = [g for g in got if g != "Kurti"]
    if got:
        out["outfit"] = got
    fabrics = [f for f in options.get("fabric") or [] if f != "Not recorded" and _squash(f) in q]
    if fabrics:
        out["fabric"] = fabrics
    vendors = []
    for v in options.get("vendor") or []:
        name = re.sub(r"\(.*?\)", "", v).lower()
        first = [t for t in re.findall(r"[a-z0-9]+", name) if len(t) >= 3 and t not in NOISE]
        if first and any(w == first[0] or (len(w) >= 4 and first[0].startswith(w)) for w in words):
            vendors.append(v)
    if 0 < len(vendors) <= 6:
        out["vendor"] = vendors
    return out


def _kpis(body: dict) -> dict:
    return {k["id"]: k for k in (body.get("ops") or {}).get("kpis", []) + (body.get("mgmt") or {}).get("kpis", [])}


def _scope(f: dict) -> str:
    bits = [", ".join(f[k]) for k in ("outfit", "fabric", "vendor") if f.get(k)]
    return f" ({' · '.join(bits)})" if bits else ""


def _link(f: dict, idle: int | None) -> str:
    q = [(k, v) for k in ("vendor", "outfit", "fabric") for v in f.get(k, [])]
    if idle:
        q.append(("idle", str(idle)))
    return "/inventory" + ("?" + urlencode(q) if q else "")


def _pcs(n) -> str:
    return f"{fmt_int(n)} pcs"


def _top(chart: dict, n: int = 6) -> tuple[str, list[tuple[str, float]]]:
    """(what the chart measures: "Pieces" or "Value", its biggest rows)."""
    cats = chart.get("categories") or []
    series = (chart.get("series") or [{}])[0]
    return series.get("name") or "Pieces", sorted(zip(cats, series.get("values") or []), key=lambda x: -x[1])[:n]


def answer(message: str, fetch: Callable[[dict, int | None], dict]) -> dict | None:
    if not wants(message):
        return None
    base = fetch({}, None)
    f = pick_filters(message, base.get("options") or {})
    m = DAYS.search(message)
    idle = max(0, min(int(m.group(1)), 3650)) if m else None
    body = fetch(f, idle) if (f or idle) else base
    ops, mg, k = body.get("ops") or {}, body.get("mgmt") or {}, _kpis(body)
    scope = _scope(f)
    pcs = (k.get("pcs") or {}).get("value") or 0
    if not pcs and f:
        return _reply(f"Nothing in stock{scope} right now.", f, idle, "stock")

    if STUCK.search(message):
        so = mg.get("stuck_options") or {}
        days = so.get("idle", idle or 60)
        lines = [f"**Stuck stock{scope}**: **{inr_short(mg.get('stuck_value', 0))}** in **{fmt_int(mg.get('stuck_count', 0))} designs** "
                 f"({_pcs(mg.get('stuck_pcs', 0))}) with 10+ pcs left and no sale for {days}+ days."]
        for c in (mg.get("stuck") or [])[:6]:
            lines.append(f"• {c['code']}: {_pcs(c['stock'])}, {inr_short(c['value'])}, no sale for {c['idle']} days ({c['vendor']})")
        if mg.get("stuck_count", 0) > 6:
            lines.append("Exchange or discount the biggest ones first; the full list is on the Inventory report.")
        return _reply("\n".join(lines), f, idle, "stuck", body.get("meta"))

    if RETURNS.search(message):
        lines = [f"**Returns{scope}**: shops sent back **{(k.get('shopret') or {}).get('value', 0)}%** of what they bought, "
                 f"and we sent **{(k.get('sentback') or {}).get('value', 0)}%** back to vendors."]
        for c in (mg.get("returns") or [])[:6]:
            lines.append(f"• {c['code']}: {c['back_pct']}% came back of {_pcs(c['bought'])} ({c['vendor']})")
        return _reply("\n".join(lines), f, idle, "returns", body.get("meta"))

    if REPEAT.search(message):
        n = mg.get("repeat_count", 0)
        if not n:
            return _reply(f"No design{scope} is selling out right now (sold 20+, 80%+ of what we kept, 10+ in the last 30 days).",
                          f, idle, "repeat")
        lines = [f"**{fmt_int(n)} designs to repeat{scope}**: top-up about **{_pcs(mg.get('repeat_topup', 0))}** in all. Fastest:"]
        for c in (mg.get("repeat") or [])[:8]:
            lines.append(f"• {c['code']}: {fmt_int(c['speed'])} pcs a month, {c['sold_pct']}% sold, {c['stock']} left → "
                         f"top up **{_pcs(c.get('topup', 0))}** ({c['vendor']})")
        return _reply("\n".join(lines), f, idle, "repeat", body.get("meta"))

    for dim, rx in BREAKDOWN.items():
        if rx.search(message) and not f.get(dim):
            chart = ops.get(f"by_{dim}") or {}
            measure, rows = _top(chart, 8)
            if rows:
                money = measure.lower() == "value"
                lines = ([f"**Stock by {dim}{scope}** ({'value at purchase rate' if money else 'pieces'}, biggest first):"]
                         + [f"• {name}: {inr_short(v) if money else _pcs(v)}" for name, v in rows])
                if dim == "fabric":
                    lines.append("Easy Trade has no fabric field: it is read from the product name and the purchase sheet, "
                                 "so most designs show as Not recorded.")
                return _reply("\n".join(lines), f, idle, "breakdown", body.get("meta"))

    val = (k.get("value") or {}).get("value") or 0
    s30 = (k.get("s30") or {}).get("value") or 0
    cover = (k.get("cover") or {}).get("value")
    stuck = (k.get("stuck") or {}).get("value") or 0
    lead = (f"**{inr_short(val)}** of stock{scope}, **{_pcs(pcs)}**" if VALUE.search(message)
            else f"**{_pcs(pcs)}** in stock{scope}, worth **{inr_short(val)}** at purchase rate")
    text = (f"{lead} ({(k.get('pcs') or {}).get('hint', '')}). Sold {_pcs(s30)} in the last 30 days"
            + (f", so about **{fmt_int(cover)} days** of cover" if cover else "")
            + f"; {_pcs(stuck)} stuck ({(k.get('stuck') or {}).get('hint', '')}): no sale for 60+ days or under 30% sold.")
    return _reply(text, f, idle, "stock", body.get("meta"))


def _when(iso: str | None) -> str:
    try:
        from datetime import datetime, timedelta, timezone
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(timezone(timedelta(hours=5, minutes=30)))
        return f"{t.day} {t.strftime('%b')}, {t.strftime('%I:%M %p').lstrip('0')}"
    except (TypeError, ValueError):
        return "earlier"


UNAVAILABLE = ("I can't read the stock from Easy Trade right now (the connection to it is down), so I won't guess. "
               "Please try again in a few minutes; the Inventory report shows the last copy when there is one.")


def unavailable() -> dict:
    return _reply(UNAVAILABLE, {}, None, "unavailable") | {"understood": False}


def _reply(text: str, f: dict, idle: int | None, intent: str, meta: dict | None = None) -> dict:
    if meta and meta.get("stale"):
        text += ("\n\n_Easy Trade could not be re-read just now, so this is the last copy, read "
                 f"{_when(meta.get('synced_at'))}._")
    return {"answer": text, "page": _link(f, idle), "page_label": "Inventory report", "context": {},
            "understood": True, "intent": f"inventory_{intent}", "engine": "rules"}
