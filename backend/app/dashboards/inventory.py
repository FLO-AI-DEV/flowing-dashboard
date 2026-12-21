"""Inventory report (Merchandise): live stock straight from Easy Trade, one row per design.

The snapshot (see inventory_sql.py and inventory_feed.py) is a handful of packed text blobs. parse_snapshot turns them
into one DataFrame of designs with everything the page needs worked out once (outfit, fabric, colour, vendor, ages,
speed, sell-through, stock value); inventory_dashboard then builds the two views for the chosen filters:

- Operations - the stock as it is now: how much, where it sits (outfit, range, fabric, vendor, godown), how old it is,
  what came in and what went out by month, and the designs holding the most pieces, with photos.
- Management - what to decide: what to repeat (fast movers, with a top-up quantity), what is stuck (no sale for a
  chosen period, bought between chosen dates), what sells by outfit / fabric / price / colour, returns, and vendors.

Words used on the page: "bought" = opening stock on 1 April + purchases this year; "kept" = bought - sent back to the
supplier; "sold" = sales - returns from shops; "sold %" = sold / kept; "speed" = pieces sold a month (last 90 days, or
since the design came in when that is shorter).
"""
from __future__ import annotations

import re
from datetime import datetime

import numpy as np
import pandas as pd

from ..core import today_ist
from ..tables import kpi, notice, table
from .inventory_sql import DESIGN_FIELDS, MONTH_FIELDS

FY_START = pd.Timestamp("2026-04-01")      # the stock ledger is this financial year's; older stock came in as opening stock
NUMERIC = ["id", "stock", "op", "pu", "puv", "pr", "sl", "slv", "sr", "s30", "s90", "p30", "shops", "rate", "prod",
           "sup", "dept", "pattern"]
DATES = ["fpu", "lpu", "lsl", "opin"]

BANDS = [(0, 500, "Under 500"), (500, 800, "500-799"), (800, 1100, "800-1,099"), (1100, 1500, "1,100-1,499"),
         (1500, 2000, "1,500-1,999"), (2000, 3000, "2,000-2,999"), (3000, 10 ** 9, "3,000 and up")]
BAND_ORDER = [b[2] for b in BANDS] + ["No rate"]
AGE_BUCKETS = [(0, 30, "0-30 days"), (31, 60, "31-60 days"), (61, 90, "61-90 days"), (91, 180, "91-180 days"),
               (181, 10 ** 6, "Over 180 days")]
IDLE_CHOICES = [30, 60, 90, 120, 180]
DEFAULT_IDLE = 60
STUCK_MIN_LEFT = 10            # fewer pieces than this left is not worth chasing
REPEAT_MIN_SOLD = 20
REPEAT_MIN_PCT = 80.0
REPEAT_MIN_S30 = 10           # still selling: at least this many sold in the last 30 days
REPEAT_MIN_TOPUP = 10
RETURN_PCT = 20.0

FILTERS = [("vendor", "vendor", "Vendor"), ("city", "city", "City"), ("outfit", "outfit", "Outfit"), ("fabric", "fabric", "Fabric"),
           ("dept", "dept_name", "Range"), ("band", "band", "Price band")]

# Product name (Easy Trade's MstProduct, e.g. "SKD STITCHED 620419") -> the outfit people talk about. First match wins.
OUTFITS = [
    (r"SAREE", "Saree"),
    (r"FABRIC|UNSTITCHED|SEMI STI", "Fabric / unstitched"),
    (r"MASK", "Mask"),
    (r"JUMP ?SUIT", "Jumpsuit"),
    (r"KAFT.*(PANT|PAINT)", "Kaftan pant set"),
    (r"KAFT", "Kaftan"),
    (r"CO-?ORD|CORD", "Co-ord set"),
    (r"SKD|SUIT", "3 pc suit"),
    (r"SHARARA", "Sharara set"),
    (r"GOWN", "Gown"),
    (r"(KURTI|KURTA)[ -]*(PLAZZO|PALAZZO)", "Kurta palazzo set"),
    (r"(KURTI|KURTA)[ -]*PANT", "Kurta pant set"),
    (r"(KURTI|KURTA)[ -]*DUPATTA", "Kurta dupatta set"),
    (r"SKIRT", "Skirt top set"),
    (r"WEST|MIDI|DRES", "Western dress"),
    (r"JACKET|BLAZER", "Jacket"),
    (r"TOP|TUNIC", "Top"),
    (r"KURTI|KURTA", "Kurti"),
    (r"^PANT", "Bottom"),
]

# Fabric is not a field in Easy Trade; it is read from the purchase sheet where the team recorded it, else from words
# in the design's description or product name.
FABRICS = [
    ("CHIKAN", "Chikankari"), ("MUSLIN", "Muslin"), ("CHANDERI", "Chanderi"), ("LINEN", "Linen"),
    ("ORGANZA", "Organza"), ("TISSUE", "Tissue"), ("GEORGETTE", "Georgette"), ("CHINON", "Chinon"),
    ("CREPE", "Crepe"), ("MODAL", "Modal"), ("VISCOSE", "Viscose"), ("RAYON", "Rayon"), ("SILK", "Silk"),
    ("KOTA", "Kota"), ("CHIFFON", "Chiffon"), ("VELVET", "Velvet"), ("DENIM", "Denim"), ("KHADI", "Khadi"),
    ("MAL ", "Mul cotton"), ("MUL ", "Mul cotton"), ("COTTON", "Cotton"), ("CTN", "Cotton"), ("POLY", "Polyester"),
]
NO_FABRIC = "Not recorded"

COLOUR_GROUPS = [
    ("Pink / peach / rani", ("PINK", "PEACH", "RANI", "MAGENTA", "ONION", "ROSE", "CORAL", "GAJRI", "SALMON")),
    ("Red / rust / wine", ("RED", "RUST", "WINE", "MAROON", "BURGUNDY", "CHERRY", "BRICK")),
    ("Orange", ("ORANGE",)),
    ("Mustard / yellow", ("MUSTARD", "YELLOW", "LEMON", "GOLD")),
    ("Green", ("GREEN", "OLIVE", "MINT", "PISTA", "MEHANDI", "MEHENDI", "BOTTLE", "TEAL", "RAMA", "PARROT")),
    ("Aqua / turquoise", ("AQUA", "FIROZI", "FEROZI", "TURQUOISE", "SKY")),
    ("Blue / purple shades", ("BLUE", "NAVY", "PURPLE", "VIOLET", "LAVENDER", "LILAC", "INDIGO", "WINE PURPLE", "MAUVE", "MUAVE")),
    ("White / off-white", ("WHITE", "IVORY")),
    ("Cream / beige", ("CREAM", "BEIGE", "FAWN", "SKIN", "NUDE", "KHAKI", "OFF")),
    ("Brown", ("BROWN", "COFFEE", "CHOCOLATE", "TAN", "CAMEL")),
    ("Black / grey", ("BLACK", "GREY", "GRAY", "CHARCOAL", "SILVER")),
    ("Multi", ("MULTI",)),
]


def colour_group(colour: str) -> str:
    c = str(colour or "").upper()
    if not c:
        return ""
    for label, words in COLOUR_GROUPS:
        if any(w in c for w in words):
            return label
    return "Other colours"


# ------------------------------------------------------------------------------------------------ parsing
def _packed(blob: str, n: int) -> list[list[str]]:
    out = []
    for line in (blob or "").split("\n"):
        if line:
            parts = line.split("~")
            if len(parts) == n:
                out.append(parts)
    return out


def parse_masters(blob: str) -> dict:
    names = {"P": {}, "L": {}, "D": {}, "T": {}, "G": {}}
    stock = []
    for line in (blob or "").split("\n"):
        parts = line.split("~")
        if len(parts) != 4:
            continue
        kind, i, name, extra = parts
        if kind == "S":
            try:
                stock.append((int(i), int(name), float(extra)))
            except ValueError:
                continue
        elif kind in names:
            try:
                names[kind][int(i)] = (name.strip(), extra.strip())
            except ValueError:
                continue
    return {**names, "S": stock}


def vendor_city(name: str, city_id: str, city_names: dict) -> str:
    """The vendor's city: Easy Trade's city name for its city id, else the town in brackets in its name
    ('YUFTA LLP (JAIPUR)-MSME-031' -> 'Jaipur'), else 'Not set'."""
    got = city_of(city_names.get(str(city_id).strip(), ""))
    if got != "Not set":
        return got
    m = re.findall(r"\(([^()]*[A-Za-z][^()]*)\)", str(name or ""))
    m = [x for x in m if not re.fullmatch(r"\s*(MSME|NM|NA|NON MSME)\s*", x, flags=re.I)]
    return city_of(m[0]) if m else city_of(city_id)


def city_of(raw) -> str:
    """The vendor's city as Easy Trade holds it ('JAIPUR ' -> 'Jaipur'); 'Not set' when it is blank."""
    c = re.sub(r"\s+", " ", str(raw or "")).strip(" -.,").title()
    return c if re.search(r"[A-Za-z]", c) else "Not set"   # a bare number is a city id from an older read: not a name


def clean_vendor(name: str) -> str:
    """'NAVYA SANGAM KRITI (KOLKATA) MSME-023' -> 'Navya Sangam Kriti (Kolkata)'."""
    n = re.sub(r"\(\s*(MSME|NM|NA|NON MSME)\s*\)", " ", str(name or ""), flags=re.I)
    n = re.sub(r"[\s,-]*\b(NON[\s-]*MSME|MSME|MSM|NM|W\.\s?S\.?|WS)\b.*$", "", n, flags=re.I)
    n = re.sub(r"[\s-]+\d+\s*$", "", n)
    n = re.sub(r"\s+", " ", n).strip(" -.,")
    if not n:
        return "Unknown vendor"
    words = []
    for w in n.title().split(" "):
        core = re.sub(r"[^A-Za-z]", "", w).upper()
        if core == "LLP" or (0 < len(core) <= 3 and core not in ("PVT", "LTD") and not re.search(r"[AEIOU]", core)):
            w = w.upper()           # initials such as RK, NKC, BRK
        words.append(w)
    return " ".join(words)


def outfit_of(product: str) -> str:
    p = str(product or "").upper()
    for pat, label in OUTFITS:
        if re.search(pat, p):
            return label
    return "Other"


def _fabric_words(text: str) -> str | None:
    t = f" {str(text or '').upper()} "
    for word, label in FABRICS:
        if word in t:
            return label
    return None


def split_code(code: str) -> tuple[str, str]:
    """'FW391- 391078-OFF WHITE' -> ('FW391-391078', 'Off White'). Colour is blank when the code has none."""
    parts = [p.strip() for p in str(code or "").split("-")]
    if len(parts) >= 2 and re.match(r"^FW\d+", parts[0], re.I) and parts[1]:
        family = f"{parts[0].upper()}-{parts[1]}"
        colour = "-".join(p for p in parts[2:] if p).strip(" +")
    else:
        family, colour = str(code or "").strip(), ""
    if not re.search(r"[A-Za-z]{2,}", colour) or colour.upper() in ("S-A", "SA"):
        colour = ""
    return family, colour.title()


def _key(code: str) -> str:
    return re.sub(r"[\s\-]", "", str(code or "")).upper()


def fabric_lookup(purchase_lines: pd.DataFrame | None) -> dict:
    """Design code (any spacing) -> fabric, from the purchase tracker where the team filled it in."""
    if purchase_lines is None or purchase_lines.empty or "design" not in purchase_lines or "fabric" not in purchase_lines:
        return {}
    d = purchase_lines[["design", "fabric"]].astype(str)
    d = d[(d["design"].str.strip() != "") & ~d["fabric"].str.strip().str.lower().isin(["", "(no fabric)", "nan", "none"])]
    out = {}
    for design, fab in zip(d["design"], d["fabric"]):
        out.setdefault(_key(design), fab.strip().title())
    return out


def _band(rate: float) -> str:
    if not rate or rate <= 0:
        return "No rate"
    for lo, hi, label in BANDS:
        if lo <= rate < hi:
            return label
    return BANDS[-1][2]


def _bucket(days: float) -> str:
    for lo, hi, label in AGE_BUCKETS:
        if lo <= days <= hi:
            return label
    return AGE_BUCKETS[0][2]


def parse_snapshot(snap: dict, fabrics: dict | None = None, today=None) -> dict:
    today = pd.Timestamp(today).normalize() if today is not None else today_ist().normalize()
    masters = parse_masters(snap.get("masters", ""))
    fields = DESIGN_FIELDS
    rows = [r for blob in snap.get("designs", []) for r in _packed(blob, len(fields))]
    if not rows:                                       # a copy kept from before the 60-day figure was added
        fields = DESIGN_FIELDS[:-1]
        rows = [r for blob in snap.get("designs", []) for r in _packed(blob, len(fields))]
    d = pd.DataFrame(rows, columns=fields)
    if "s60" not in d:
        d["s60"] = np.nan
    if d.empty:
        return {"designs": d, "months": pd.DataFrame(columns=MONTH_FIELDS), "masters": masters, "today": today,
                "fetched_at": snap.get("fetched_at")}
    for c in NUMERIC:
        d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0)
    d["s60"] = pd.to_numeric(d["s60"], errors="coerce")            # stays empty when unknown
    for c in DATES:
        d[c] = pd.to_datetime(d[c].str.strip(), format="%Y%m%d", errors="coerce")
    d = d.drop_duplicates("id").reset_index(drop=True)
    d["id"] = d["id"].astype(int)
    for c in ("code", "desc", "img"):
        d[c] = d[c].str.strip()

    prods = {k: v[0] for k, v in masters["P"].items()}
    vend = {k: clean_vendor(v[0]) for k, v in masters["L"].items()}
    city_names = {}
    for line in str(snap.get("cities") or "").split("\n"):
        cid, _, cname = line.partition("~")
        if cid.strip() and cname.strip():
            city_names[cid.strip()] = cname
    cities = {k: vendor_city(v[0], v[1] if len(v) > 1 else "", city_names) for k, v in masters["L"].items()}
    depts = {k: v[0] for k, v in masters["D"].items()}
    d["product"] = d["prod"].astype(int).map(prods).fillna("")
    d["outfit"] = d["product"].map(outfit_of)
    d["vendor"] = d["sup"].astype(int).map(vend).fillna("Unknown vendor")
    d["city"] = d["sup"].astype(int).map(cities).fillna("Not set")
    dn = d["dept"].astype(int).map(depts).fillna("")
    d["dept_name"] = dn.where(dn.str.contains(r"[A-Za-z]", regex=True), "Not set").str.title()
    fam = d["code"].map(split_code)
    d["family"] = [f for f, _c in fam]
    d["colour"] = [c for _f, c in fam]
    d["colour_group"] = d["colour"].map(colour_group)
    look = fabrics or {}
    d["fabric"] = [look.get(_key(c)) or _fabric_words(f"{desc} {prod}") or NO_FABRIC
                   for c, desc, prod in zip(d["code"], d["desc"], d["product"])]

    # dates: when the design first came in this year (opening stock counts as there on 1 April), and its last arrival
    first = d["fpu"].copy()
    has_op = d["op"] > 0
    first[has_op] = d.loc[has_op, "opin"].fillna(FY_START).clip(upper=FY_START)
    d["first_in"] = first.fillna(FY_START)
    d["last_in"] = d["lpu"].fillna(d["first_in"])
    d["age"] = (today - d["last_in"]).dt.days.clip(lower=0)
    d["idle"] = (today - d["lsl"].fillna(d["first_in"])).dt.days.clip(lower=0)
    live = (today - d["first_in"]).dt.days.clip(lower=30, upper=90)     # a design in for a week is not projected x4
    d["speed"] = (d["s90"] / live * 30).round(1)

    d["bought"] = d["op"] + d["pu"]
    d["kept"] = (d["bought"] - d["pr"]).clip(lower=0)
    d["sold"] = (d["sl"] - d["sr"]).clip(lower=0)
    d["sold_pct"] = np.where(d["kept"] > 0, (d["sold"] / d["kept"].where(d["kept"] > 0) * 100).clip(upper=100), 0.0).round(1)
    # a piece can come back from shops more than once (sold, returned, sold again), so "back" is capped at 100%
    d["back_pct"] = np.where(d["bought"] > 0, ((d["pr"] + d["sr"]) / d["bought"].where(d["bought"] > 0) * 100).clip(upper=100), 0.0).round(1)
    d["left"] = d["stock"].clip(lower=0)
    # Easy Trade also moves stock in without a purchase (production / job-work receipts, transfers): a design can then show more
    # sold plus left than "bought". What we had to sell is never less than what was sold plus what is still here, so a design
    # with pieces in stock is never "100% sold".
    d["kept"] = np.maximum(d["kept"], d["sold"] + d["left"])
    d["sold_pct"] = np.where(d["kept"] > 0, (d["sold"] / d["kept"].where(d["kept"] > 0) * 100).clip(upper=100), 0.0).round(1)
    d["value"] = (d["left"] * d["rate"]).round(0)
    d["band"] = d["rate"].map(_band)
    d["age_bucket"] = d["age"].map(_bucket)
    d["first_m"] = d["first_in"].dt.strftime("%b %Y")
    d["last_m"] = d["last_in"].dt.strftime("%b %Y")

    m = pd.DataFrame(_packed(snap.get("months", ""), len(MONTH_FIELDS)), columns=MONTH_FIELDS)
    for c in MONTH_FIELDS[1:]:
        m[c] = pd.to_numeric(m[c], errors="coerce").fillna(0)
    if not m.empty:
        m["month"] = m["ym"].map(_month_name)
        m["vendor"] = m["sup"].astype(int).map(vend).fillna("Unknown vendor")
        m["city"] = m["sup"].astype(int).map(cities).fillna("Not set")
        m["outfit"] = m["prod"].astype(int).map(prods).fillna("").map(outfit_of)
        mn = m["dept"].astype(int).map(depts).fillna("")
        m["dept_name"] = mn.where(mn.str.contains(r"[A-Za-z]", regex=True), "Not set").str.title()
    return {"designs": d, "months": m, "masters": masters, "today": today, "fetched_at": snap.get("fetched_at")}


# ------------------------------------------------------------------------------------------------ helpers
def _month_name(ym: str) -> str:
    """"202611" -> "Nov 2026" (the month names the filter shows and the page sends back)."""
    try:
        return pd.Timestamp(f"{str(ym)[:4]}-{str(ym)[4:6]}-01").strftime("%b %Y")
    except (ValueError, TypeError):
        return str(ym)


def month_options(d: pd.DataFrame, m: pd.DataFrame | None = None) -> list[str]:
    """Every month the year has data for, oldest first (from the month totals, plus the months designs came in)."""
    seen = {}
    if m is not None and not m.empty:
        for ym in m["ym"]:
            seen[str(ym)] = _month_name(ym)
    for col in ("first_m", "last_m"):
        for name in d[col].dropna().unique():
            seen.setdefault(pd.Timestamp(f"1 {name}").strftime("%Y%m"), name)
    return [seen[k] for k in sorted(seen)]


def options(d: pd.DataFrame, m: pd.DataFrame | None = None, f: dict | None = None) -> dict:
    """What can be picked in each box: the values among the designs the OTHER boxes leave (a box never narrows by its own
    choice, and a value already chosen stays in its list). Months stay the full list."""
    out = {}
    for key, col, _label in FILTERS:
        rest = {k: v for k, v in (f or {}).items() if k != key}
        vals = (set(apply_filters(d, rest)[col].dropna().astype(str)) | {v for v in (f or {}).get(key, []) if v}) - {""}
        out[key] = [v for v in BAND_ORDER if v in vals] if key == "band" else sorted(vals, key=str.lower)
    out["month"] = month_options(d, m)
    return out


def apply_filters(d: pd.DataFrame, f: dict) -> pd.DataFrame:
    for key, col, _label in FILTERS:
        want = [v for v in (f or {}).get(key, []) if v]
        if want:
            d = d[d[col].isin(want)]
    # a month keeps the designs that came in during it (their first lot or their latest lot)
    months = [v for v in (f or {}).get("month", []) if v]
    if months:
        d = d[d["first_m"].isin(months) | d["last_m"].isin(months)]
    return d


def _lakh(v: float) -> str:
    v = float(v or 0)
    if abs(v) >= 1e7:
        return f"Rs {v / 1e7:,.2f} crore"
    if abs(v) >= 1e5:
        return f"Rs {v / 1e5:,.1f} lakh"
    return f"Rs {v:,.0f}"


def _round10(x: float) -> int:
    return int(max(0, round(x / 10.0)) * 10)


def _chart(cats, series: dict) -> dict:
    return {"categories": [str(c) for c in cats], "series": [{"name": n, "values": [float(v) for v in vals]} for n, vals in series.items()]}


def _hbar(g: pd.Series, name: str, n: int = 12) -> dict:
    g = g[g > 0].sort_values(ascending=False).head(n)
    return _chart(list(g.index[::-1]), {name: list(g.values[::-1])})


def _day(ts) -> str | None:
    return None if ts is None or pd.isna(ts) else pd.Timestamp(ts).strftime("%d %b %Y")


def design_card(r, photo) -> dict:
    """One design as the page and the PDF show it (photo, code, colour, vendor and its numbers)."""
    return {"id": int(r["id"]), "code": r["code"], "vno": r["desc"], "colour": r["colour"], "family": r["family"], "vendor": r["vendor"],
            "outfit": r["outfit"], "fabric": r["fabric"], "range": r["dept_name"], "rate": float(r["rate"]),
            "stock": int(r["left"]), "value": float(r["value"]), "bought": int(r["bought"]), "kept": int(r["kept"]),
            "sold": int(r["sold"]), "sold_pct": float(r["sold_pct"]), "s30": int(r["s30"]), "s60": None if pd.isna(r["s60"]) else int(r["s60"]), "s90": int(r["s90"]),
            "speed": float(r["speed"]), "shops": int(r["shops"]), "idle": int(r["idle"]), "age": int(r["age"]),
            "back_pct": float(r["back_pct"]), "returned": int(r["sr"]), "sent_back": int(r["pr"]),
            "first_in": _day(r["first_in"]), "last_in": _day(r["last_in"]), "last_sale": _day(r["lsl"]),
            "photo": photo(int(r["id"]))}


PHOTO_TOP = 5
BIGGEST_STUCK_MIN = 30  # biggest stock: only designs with more than this % of their lot still unsold get a photo


def slowest_band_designs(d: pd.DataFrame, stuck: pd.DataFrame, photo, top: int = PHOTO_TOP) -> dict | None:
    """The price band that sells the least of what we keep, and the designs holding the most money in it (with photos)."""
    bands = d.groupby("band").agg(kept=("kept", "sum"), sold=("sold", "sum"), value=("value", "sum"))
    bands = bands[bands["kept"] >= 30]
    if len(bands) < 2:
        return None
    pct = (bands["sold"] / bands["kept"] * 100).sort_values()
    slow, fast = pct.index[0], pct.index[-1]
    sb = stuck[stuck["band"] == slow].head(top)
    if not len(sb):
        sb = d[(d["band"] == slow) & (d["left"] > 0)].sort_values("value", ascending=False).head(top)
    return {"band": str(slow), "sold_pct": float(pct[slow]), "best_band": str(fast), "best_pct": float(pct[fast]),
            "value": float(bands.loc[slow, "value"]), "cards": [design_card(r, photo) for _, r in sb.iterrows()]}


def report_rules() -> list[dict]:
    """The rules the numbers follow (shown on the page and at the end of the PDF)."""
    return [
        {"title": "Sold %", "text": "Pieces sold (sales minus shop returns) out of the pieces we kept (opening stock + purchases - sent back)."},
        {"title": "Speed", "text": "Pieces sold a month over the last 90 days, or since the design came in if that is shorter (at least a month)."},
        {"title": "Re-order", "text": f"Sold {REPEAT_MIN_SOLD}+ pieces, {REPEAT_MIN_PCT:.0f}%+ of what we kept, {REPEAT_MIN_S30}+ in the "
                                      "last 30 days, and short of two months' stock."},
        {"title": "Stuck", "text": f"{STUCK_MIN_LEFT}+ pieces left and no sale for the chosen period (never sold: counted from when it came in)."},
        {"title": "Returns", "text": f"Designs with {RETURN_PCT:.0f}%+ of the lot back from shops or sent back to the vendor need an exchange promise."},
        {"title": "Value", "text": "Stock is valued at the purchase rate in Easy Trade, not the selling price."},
    ]


def shops_table(rows: list[dict] | None) -> list[dict] | None:
    """Top shops as the page and the PDF show them (clean name, pieces, value, designs, last bought, returned)."""
    if rows is None:
        return None
    out = []
    for s in rows[:15]:
        lb = str(s.get("last_bought") or "").strip()
        try:
            lb = datetime.strptime(lb, "%Y%m%d").strftime("%d %b %Y")
        except ValueError:
            pass
        out.append({"shop": clean_vendor(s.get("shop", "")), "pcs": int(float(s.get("pcs") or 0)), "value": float(s.get("value") or 0),
                    "designs": int(float(s.get("designs") or 0)), "last_bought": lb, "returned": int(float(s.get("returned") or 0))})
    return out


def _short_vno(desc, code) -> str:
    """The vendor's design number for a list. Some are typed as several numbers or with '++' ("70452,70446,70437", "74269++"):
    those show our own design code instead, which is always one clean name."""
    d = str(desc or "").strip()
    return d if d and d != code and len(d) <= 14 and not re.search(r"[,+]", d) else code


def _photo_split(s: pd.DataFrame, top: int, stuck_min: float | None, stuck_first: bool = False):
    """The stock designs split into those that get a photo and the rest. Most pieces first; with `stuck_first`, the least sold
    first (0% sold at the top), then the most money in stock."""
    s = s[s["left"] > 0]
    s = s.sort_values(["sold_pct", "value"], ascending=[True, False]) if stuck_first else s.sort_values(["left", "value"], ascending=False)
    if stuck_min is None:
        return s, s.head(top), s.iloc[top:]
    shown = s[s["left"] / s["kept"].clip(lower=1) * 100 > stuck_min].head(top)
    return s, shown, s[~s["id"].isin(shown["id"])]


def old_photo_count(n: int) -> int:
    """Stuck stock: photos for the top 30% of the designs, at most 10 (at least 1)."""
    return max(1, min(10, -(-n * 30 // 100)))


NEW_DAYS = 30        # a design whose last lot came in within this many days is new: too early to call it stuck
IDLE_DAYS = 60       # no sale for this long = not moving
LOW_SOLD_PCT = 30    # a lot older than NEW_DAYS with less than this % sold is not selling
LOW_MIN_LEFT = 2     # ... and has at least this many pieces left
PILING_MONTHS = 3    # stock worth more than this many months of the design's own sales = piling up


def stuck_now(s: pd.DataFrame) -> pd.DataFrame:
    """Stuck stock: not a new arrival (last lot came in more than 30 days ago) and either
    (a) no sale for 60+ days (never sold = since it came in), or
    (b) less than 30% of the lot sold,
    with at least 2 pieces left (one odd piece is not worth chasing)."""
    mine = (s["age"] > NEW_DAYS) & (s["left"] >= LOW_MIN_LEFT)
    return s[mine & ((s["idle"] >= IDLE_DAYS) | (s["sold_pct"] < LOW_SOLD_PCT))]


def design_tags(r) -> list[str]:
    """How one design is doing, in words the team uses. A design that just came in is only "new": too early to judge.
    zero = nothing sold; stuck60 = no sale for 60+ days; piling = more pieces than 3 months of its own sales need;
    good = at least 20 sold, 70%+ of what we had, and still selling."""
    if r["age"] <= NEW_DAYS:
        return ["new"]
    tags = []
    if r["sold"] == 0:
        tags.append("zero")
    if r["idle"] >= IDLE_DAYS:
        tags.append("stuck60")
    if r["sold"] > 0 and r["sold_pct"] < LOW_SOLD_PCT and r["left"] >= LOW_MIN_LEFT:
        tags.append("low")
    if r["left"] >= 20 and (r["speed"] <= 0 or r["left"] / r["speed"] > PILING_MONTHS):
        tags.append("piling")
    if r["sold"] >= REPEAT_MIN_SOLD and r["sold_pct"] >= 70 and r["idle"] < IDLE_DAYS:
        tags.append("good")
    return tags


TAG_WORDS = {"good": "Selling well", "zero": "0% sold", "low": "Under 30% sold", "stuck60": "No sale for 60+ days", "piling": "Piling up", "new": "New"}


def list_frame(d: pd.DataFrame, kind: str, rank: str = "pieces") -> tuple[pd.DataFrame, pd.DataFrame, float]:
    """The designs of a list, in order: (all of them, the ones that get a photo card, pieces in stock for the filters picked).
    kind "biggest": the most pieces first among designs whose last lot came in more than 30 days ago (new ones are in Just in);
    kind "stuck": stuck stock (see stuck_now); rank "sold" puts the least sold first (0% sold at the top), "pieces" the most pieces."""
    s = d[d["left"] > 0]
    total = float(s["left"].sum()) or 1.0   # a design's share is out of every piece in stock for the filters picked
    if kind == "stuck":
        s = stuck_now(s)
        s, shown, _ = _photo_split(s, old_photo_count(len(s)), None, stuck_first=(rank == "sold"))
    else:
        s = s[s["age"] > NEW_DAYS]
        s, shown, _ = _photo_split(s, 12, BIGGEST_STUCK_MIN)
        shown = shown.iloc[0:0]
    return s, shown, total


def design_list(d: pd.DataFrame, kind: str, rank: str = "pieces", photo=None, rows: bool = True) -> dict:
    """A list of designs, loaded when it is opened: every design as a row (movement figures and how it is doing), and for "stuck" the
    photo cards too. Under 300 rows each row also carries a tiny photo."""
    s, shown, total = list_frame(d, kind, rank)
    top_cards = [design_card(r, photo or (lambda _i: None)) for _, r in shown.iterrows()] if kind == "stuck" else []
    tiny = photo is not None and len(s) <= 300
    out = [{"id": int(r["id"]), "code": r["code"], "vno": _short_vno(r["desc"], r["code"]), "colour": r["colour"], "rate": float(r["rate"]),
            "stock": int(r["left"]), "value": float(r["value"]), "kept": int(r["kept"]), "sold": int(r["sold"]), "sold_pct": float(r["sold_pct"]),
            "s30": int(r["s30"]), "s60": None if pd.isna(r["s60"]) else int(r["s60"]), "idle": int(r["idle"]), "age": int(r["age"]),
            "last_in": _day(r["last_in"]), "share": round(float(r["left"]) / total * 100, 1), "tags": design_tags(r), "photo": photo(int(r["id"])) if tiny else None}
           for _, r in s.iterrows()] if rows else []
    return {"designs": int(len(s)), "pieces": int(s["left"].sum()), "value": float(s["value"].sum()), "top": top_cards, "rows": out}


def pieces_per_design(s: pd.DataFrame, photo, top: int = PHOTO_TOP, rest_cap: int = 300, pieces: bool = True,
                      stuck_min: float | None = None, stuck_first: bool = False) -> dict:
    """Pieces in stock per design, most first. The first `top` designs come with their photo; with `top` or fewer, all of them do.
    The rest are only design numbers with their pieces (capped, with how many more there are).
    With `stuck_min` (a percent), only designs with more than that share of what was kept still unsold get a photo
    (the first `top` of them); every other design is a design number with its figures."""
    s, shown, rest = _photo_split(s, top, stuck_min, stuck_first)
    return {"designs": int(len(s)), "pieces": int(s["left"].sum()), "value": float(s["value"].sum()), "show_pieces": pieces,
            "stuck_min": stuck_min,
            "top": [design_card(r, photo) for _, r in shown.iterrows()],
            "rest": [{"id": int(r["id"]), "code": r["code"], "vno": _short_vno(r["desc"], r["code"]), "colour": r["colour"],
                      "stock": int(r["left"]), "value": float(r["value"]), "sold_pct": float(r["sold_pct"]), "age": int(r["age"])} for _, r in rest.head(rest_cap).iterrows()],
            "rest_more": max(len(rest) - rest_cap, 0)}


def _mix(d: pd.DataFrame, col: str, label: str, order=None, top=None) -> dict:
    """What sells by one dimension: designs, bought, sold, sold %, speed, returns, stock and its value."""
    if d.empty:
        return table(pd.DataFrame())
    g = d.groupby(col).agg(Designs=("id", "count"), Bought=("bought", "sum"), Kept=("kept", "sum"), Sold=("sold", "sum"),
                           Speed=("speed", "mean"), Back=("pr", "sum"), Ret=("sr", "sum"), Stock=("left", "sum"),
                           Value=("value", "sum"))
    if order:
        g = g.loc[[o for o in order if o in g.index]]
    else:
        g = g.sort_values("Sold", ascending=False)
    if top:
        g = g.head(top)
    out = pd.DataFrame({label: [str(i) for i in g.index], "Designs": g["Designs"].astype(int).values,
                        "Bought": g["Bought"].astype(int).values, "Sold": g["Sold"].astype(int).values,
                        "Sold %": (g["Sold"] / g["Kept"].where(g["Kept"] > 0) * 100).clip(upper=100).round(1).fillna(0).values,
                        "Speed /mo": g["Speed"].round(1).values,
                        "Back %": ((g["Back"] + g["Ret"]) / g["Bought"].where(g["Bought"] > 0) * 100).clip(upper=100).round(1).fillna(0).values,
                        "In stock": g["Stock"].astype(int).values, "Stock value": g["Value"].round(0).values})
    return table(out, sort=False, fmt={label: "text", "Sold %": "pct", "Back %": "pct", "Stock value": "inr", "Speed /mo": "dec1"},
                 rates={"Sold %": {"good": 70, "mid": 50}},
                 note="Speed = pieces a typical design in the group sells a month. Back = sent back to the vendor + returned by shops, of what came in.")


def _month_label(ym: str) -> str:
    try:
        return pd.Timestamp(f"{ym[:4]}-{ym[4:6]}-01").strftime("%b %y")
    except (ValueError, TypeError):
        return str(ym)


def _months_view(m: pd.DataFrame, f: dict) -> tuple[dict, dict, bool]:
    """Bought vs sold pieces (and rupees) by month. The month table has vendor, outfit and range, not fabric or price,
    so those two filters do not narrow it (said under the chart)."""
    if m is None or m.empty:
        return _chart([], {}), _chart([], {}), False
    for key, col in (("vendor", "vendor"), ("city", "city"), ("outfit", "outfit"), ("dept", "dept_name"), ("month", "month")):
        want = [v for v in (f or {}).get(key, []) if v]
        if want:
            m = m[m[col].isin(want)]
    if m.empty:
        return _chart([], {}), _chart([], {}), False
    g = m.groupby("ym")[["sl", "sr", "pu", "slv", "puv"]].sum().sort_index()
    cats = [_month_label(i) for i in g.index]
    pcs = _chart(cats, {"Bought": g["pu"].values, "Sold": (g["sl"] - g["sr"]).clip(lower=0).values})
    val = _chart(cats, {"Bought (Rs)": g["puv"].values, "Sold (Rs)": g["slv"].values})
    partial = bool((f or {}).get("fabric") or (f or {}).get("band"))
    return pcs, val, partial


def month_report(m: pd.DataFrame, f: dict) -> dict | None:
    """The month-wise report: what was bought, sold and returned in the picked month(s), and by whom. Only built when a
    month is picked. Easy Trade's month totals carry vendor, outfit and range, so those three filters narrow it; fabric
    and price band do not."""
    months = [v for v in (f or {}).get("month", []) if v]
    if not months or m is None or m.empty:
        return None
    for key, col in (("vendor", "vendor"), ("city", "city"), ("outfit", "outfit"), ("dept", "dept_name")):
        want = [v for v in (f or {}).get(key, []) if v]
        if want:
            m = m[m[col].isin(want)]
    m = m[m["month"].isin(months)]
    label = ", ".join(sorted(months, key=lambda x: pd.Timestamp(f"1 {x}")))
    if m.empty:
        return {"label": label, "kpis": [], "by_vendor": table(pd.DataFrame()), "by_outfit": table(pd.DataFrame()),
                "empty": True}
    bought, bought_v = float(m["pu"].sum()), float(m["puv"].sum())
    sold = float((m["sl"] - m["sr"]).sum())
    sold_v, ret = float(m["slv"].sum()), float(m["sr"].sum())
    kp = [
        kpi("Bought", bought, unit="pcs", hint=f"{_lakh(bought_v)} at purchase rate", id="m_bought"),
        kpi("Sold (net of returns)", sold, unit="pcs", hint=f"{_lakh(sold_v)} sales value", id="m_sold"),
        kpi("Returned by shops", ret, unit="pcs", hint=f"{ret / float(m['sl'].sum()) * 100:.0f}% of pieces sold" if float(m["sl"].sum()) else None, id="m_ret"),
        kpi("Sold vs bought", round(sold / bought * 100, 1) if bought else 0, fmt="pct", unit="%", hint="pieces sold / pieces bought in the month", id="m_ratio"),
    ]

    def split(col: str, name: str) -> dict:
        g = m.groupby(col).agg(Bought=("pu", "sum"), Bought_v=("puv", "sum"), Sold=("sl", "sum"), Ret=("sr", "sum"), Sold_v=("slv", "sum"))
        g = g[(g["Bought"] != 0) | (g["Sold"] != 0)].sort_values("Sold_v", ascending=False).head(25)
        out = pd.DataFrame({name: [str(i) for i in g.index], "Bought": g["Bought"].astype(int).values,
                            "Bought value": g["Bought_v"].round(0).values, "Sold": (g["Sold"] - g["Ret"]).astype(int).values,
                            "Returned": g["Ret"].astype(int).values, "Sold value": g["Sold_v"].round(0).values})
        return table(out, sort=False, fmt={name: "text", "Bought value": "inr", "Sold value": "inr"})

    return {"label": label, "kpis": kp, "by_vendor": split("vendor", "Vendor"), "by_outfit": split("outfit", "Outfit"), "empty": False}


# ------------------------------------------------------------------------------------------------ operations
def _operations(d: pd.DataFrame, m: pd.DataFrame, masters: dict, f: dict, photo) -> dict:
    s = d[d["left"] > 0]
    stuck = stuck_now(s)
    pcs, value = float(s["left"].sum()), float(s["value"].sum())
    s30 = float(d["s30"].sum())
    cover = pcs / s30 * 30 if s30 else None
    new30 = float(d["p30"].sum())
    kp = [
        kpi("Pieces in stock", pcs, hint=f"{len(s):,} designs", id="pcs"),
        kpi("Stock value", round(value), fmt="inr", hint="at purchase rate", id="value"),
        kpi("Sold last 30 days", s30, hint=f"{_lakh(float((d['s30'] * d['rate']).sum()))} at purchase rate", id="s30"),
        kpi("Days of cover", round(cover) if cover is not None else 0, unit="days",
            hint="stock / last 30 days' sales" if cover is not None else "nothing sold in 30 days", id="cover",
            tone="alert" if cover and cover > 180 else None),
        kpi("Came in last 30 days", new30, hint=f"{int((d['p30'] > 0).sum()):,} designs bought", id="new"),
        kpi("Stuck stock", int(stuck["left"].sum()),
            hint=f"{len(stuck):,} designs, {_lakh(float(stuck['value'].sum()))}", id="stuck", tone="alert" if value and stuck["value"].sum() / value > 0.3 else None),
    ]
    hl = []
    if pcs:
        by_out = s.groupby("outfit")["left"].sum().sort_values(ascending=False)
        hl.append({"text": f"{int(pcs):,} pieces in stock worth {_lakh(value)} across {len(s):,} designs from "
                           f"{s['vendor'].nunique():,} vendors.", "tone": None})
        hl.append({"text": f"{by_out.index[0]} is the biggest outfit in stock: {int(by_out.iloc[0]):,} pieces "
                           f"({by_out.iloc[0] / pcs * 100:.0f}%).", "tone": None})
        if cover is not None:
            hl.append({"text": f"At the last 30 days' pace the stock lasts about {cover:,.0f} days.",
                       "tone": "alert" if cover > 180 else None})
        old = float(stuck["value"].sum())
        if old:
            hl.append({"text": f"{_lakh(old)} of stock ({len(stuck):,} designs) is stuck: no sale for {IDLE_DAYS}+ days, or under {LOW_SOLD_PCT}% sold.",
                       "tone": "alert" if old / value > 0.3 else None})

    ages = s.groupby("age_bucket")[["left", "value"]].sum()
    ages = ages.reindex([b[2] for b in AGE_BUCKETS]).fillna(0)
    ageing = _chart(list(ages.index), {"Pieces": ages["left"].values})
    ageing_value = _chart(list(ages.index), {"Value": ages["value"].values})

    pcs_chart, val_chart, partial = _months_view(m, f)

    # godown: Easy Trade keeps stock by godown and product only, so this follows the outfit filter alone
    godowns = {k: v[0] for k, v in masters.get("G", {}).items()}
    prods = {k: outfit_of(v[0]) for k, v in masters.get("P", {}).items()}
    want = set((f or {}).get("outfit") or [])
    gd: dict[str, float] = {}
    for loc, prod, q in masters.get("S", []):
        if want and prods.get(prod) not in want:
            continue
        name = godowns.get(loc, f"Godown {loc}").strip().title()
        gd[name] = gd.get(name, 0.0) + q
    godown = [{"label": k, "value": v} for k, v in sorted(gd.items(), key=lambda x: -x[1]) if v > 0]

    rest_cap = 0  # the other designs are fetched when the list is opened (design_list)
    big = s.sort_values(["left", "value"], ascending=False).head(24)
    new = d[d["p30"] > 0].sort_values(["p30", "s30"], ascending=False).head(12)
    return {
        "kpis": kp, "highlights": hl,
        "by_outfit": _hbar(s.groupby("outfit")["left"].sum(), "Pieces"),
        "by_outfit_value": _hbar(s.groupby("outfit")["value"].sum(), "Value"),
        "by_dept": _hbar(s.groupby("dept_name")["left"].sum(), "Pieces"),
        "by_fabric": _hbar(s.groupby("fabric")["left"].sum(), "Pieces"),
        "by_vendor": _hbar(s.groupby("vendor")["value"].sum(), "Value", 15),
        "by_band": _chart([b for b in BAND_ORDER if b in set(s["band"])],
                          {"Pieces": [float(s.loc[s["band"] == b, "left"].sum()) for b in BAND_ORDER if b in set(s["band"])]}),
        "ageing": ageing, "ageing_value": ageing_value,
        "flow": pcs_chart, "flow_value": val_chart, "flow_partial": partial,
        "godown": godown, "godown_note": "Easy Trade keeps godown stock by product only, so only the outfit filter applies here.",
        "biggest_stock": pieces_per_design(s[s["age"] > NEW_DAYS], photo, top=12, rest_cap=rest_cap, stuck_min=BIGGEST_STUCK_MIN) | {"new_excluded": int((s["age"] <= NEW_DAYS).sum())},
        "stuck_designs": pieces_per_design(stuck, photo, top=0, rest_cap=0, pieces=False),
        "trending": [design_card(r, photo) for _, r in d[d["s30"] > 0].sort_values(["s30", "sold_pct"], ascending=False).head(12).iterrows()],
        "biggest": [design_card(r, photo) for _, r in big.iterrows()],
        "arrivals": [design_card(r, photo) for _, r in new.iterrows()],
        "stock_table": _mix(d, "outfit", "Outfit"),
    }


# ------------------------------------------------------------------------------------------------ management
def repeat_list(d: pd.DataFrame) -> pd.DataFrame:
    """Designs to buy again: sold at least 20, at least 80% of what was kept, still selling (10+ in the last 30 days)
    and running short. Top-up = two months of speed minus what is in stock, rounded to 10, never more than was kept
    before; designs that need less than 10 more are left out."""
    r = d[(d["sold"] >= REPEAT_MIN_SOLD) & (d["sold_pct"] >= REPEAT_MIN_PCT) & (d["s30"] >= REPEAT_MIN_S30)].copy()
    r["topup"] = [min(_round10(2 * sp - st), int(max(k, 10))) for sp, st, k in zip(r["speed"], r["left"], r["kept"])]
    r = r[r["topup"] >= REPEAT_MIN_TOPUP]
    return r.sort_values(["speed", "sold"], ascending=False)


def stuck_list(d: pd.DataFrame, idle: int, frm=None, to=None) -> pd.DataFrame:
    """Designs with STUCK_MIN_LEFT+ pieces left and no sale for `idle`+ days (never sold = since they came in),
    optionally only those whose last arrival falls between frm and to."""
    s = d[(d["left"] >= STUCK_MIN_LEFT) & (d["idle"] >= idle)]
    if frm is not None:
        s = s[s["last_in"] >= frm]
    if to is not None:
        s = s[s["last_in"] <= to]
    return s.sort_values("value", ascending=False)


def returns_list(d: pd.DataFrame) -> pd.DataFrame:
    r = d[(d["bought"] >= 10) & (d["back_pct"] >= RETURN_PCT)]
    return r.sort_values(["back_pct", "bought"], ascending=False)


def families(d: pd.DataFrame, n: int = 12) -> pd.DataFrame:
    """Design families (one design in its colours) that sold best, with their best-selling colour."""
    g = d.groupby("family").agg(colours=("id", "count"), sold=("sold", "sum"), kept=("kept", "sum"), left=("left", "sum"),
                                speed=("speed", "sum"), shops=("shops", "max"), vendor=("vendor", "first"))
    g = g[(g["sold"] >= REPEAT_MIN_SOLD) & (g["colours"] >= 2)]
    g["sold_pct"] = (g["sold"] / g["kept"].where(g["kept"] > 0) * 100).clip(upper=100).fillna(0).round(1)
    g = g[g["sold_pct"] >= 60].sort_values("speed", ascending=False).head(n)
    return g


def _vendors(d: pd.DataFrame, stuck: pd.DataFrame) -> dict:
    if d.empty:
        return table(pd.DataFrame())
    g = d.groupby("vendor").agg(Designs=("id", "count"), Bought=("bought", "sum"), Kept=("kept", "sum"), Sold=("sold", "sum"),
                                Speed=("speed", "sum"), Back=("pr", "sum"), Ret=("sr", "sum"), Stock=("left", "sum"),
                                Value=("value", "sum"))
    st = stuck.groupby("vendor")["value"].sum()
    g = g.sort_values("Sold", ascending=False)
    out = pd.DataFrame({"Vendor": g.index.astype(str), "Designs": g["Designs"].astype(int).values,
                        "Bought": g["Bought"].astype(int).values, "Sold": g["Sold"].astype(int).values,
                        "Sold %": (g["Sold"] / g["Kept"].where(g["Kept"] > 0) * 100).clip(upper=100).round(1).fillna(0).values,
                        "Sent back %": (g["Back"] / g["Bought"].where(g["Bought"] > 0) * 100).round(1).fillna(0).values,
                        "Shop returns %": (g["Ret"] / (g["Sold"] + g["Ret"]).where((g["Sold"] + g["Ret"]) > 0) * 100).round(1).fillna(0).values,
                        "In stock": g["Stock"].astype(int).values, "Stock value": g["Value"].round(0).values,
                        "Stuck value": [float(st.get(v, 0.0)) for v in g.index]})
    return table(out, sort=False, fmt={"Vendor": "text", "Sold %": "pct", "Sent back %": "pct", "Shop returns %": "pct",
                                       "Stock value": "inr", "Stuck value": "inr"},
                 rates={"Sold %": {"good": 70, "mid": 50}})


def _management(d: pd.DataFrame, m: pd.DataFrame, f: dict, stuck_opts: dict, photo) -> dict:
    kept, sold = float(d["kept"].sum()), float(d["sold"].sum())
    bought = float(d["bought"].sum())
    rep = repeat_list(d)
    stuck = stuck_list(d, stuck_opts["idle"], stuck_opts.get("from_ts"), stuck_opts.get("to_ts"))
    ret = returns_list(d)
    fam = families(d)
    sold_pct = sold / kept * 100 if kept else 0.0
    sent_back = float(d["pr"].sum()) / bought * 100 if bought else 0.0
    shop_ret = float(d["sr"].sum()) / float(d["sl"].sum()) * 100 if float(d["sl"].sum()) else 0.0
    kp = [
        kpi("Sold of what we kept", round(sold_pct, 1), fmt="pct", unit="%", hint=f"{int(sold):,} of {int(kept):,} pcs", id="soldpct",
            tone="good" if sold_pct >= 70 else ("alert" if sold_pct < 50 else None)),
        kpi("Designs to repeat", len(rep), hint=f"top-up about {int(rep['topup'].sum()):,} pcs", id="repeat"),
        kpi("Stuck stock", round(float(stuck["value"].sum())), fmt="inr",
            hint=f"{int(stuck['left'].sum()):,} pcs in {len(stuck):,} designs, no sale {stuck_opts['idle']}+ days", id="stuck",
            tone="alert" if len(stuck) else None),
        kpi("Returned by shops", round(shop_ret, 1), fmt="pct", unit="%", hint=f"{int(d['sr'].sum()):,} pcs came back", id="shopret"),
        kpi("Sent back to vendors", round(sent_back, 1), fmt="pct", unit="%", hint=f"{int(d['pr'].sum()):,} pcs", id="sentback"),
        kpi("Selling speed", round(float(d["s90"].sum()) / 3), unit="pcs/mo", hint="average of the last 90 days", id="speed"),
    ]
    bands = d.groupby("band").agg(kept=("kept", "sum"), sold=("sold", "sum"), left=("left", "sum"), value=("value", "sum"))
    bands = bands[bands["kept"] >= 50]
    bands["pct"] = bands["sold"] / bands["kept"] * 100
    slow_band = bands.sort_values("pct").index[0] if len(bands) >= 2 else None
    hl = []
    if kept:
        hl.append({"text": f"We have sold {sold_pct:.0f}% of the {int(kept):,} pieces we kept this year.",
                   "tone": "good" if sold_pct >= 70 else ("alert" if sold_pct < 50 else None)})
    if len(rep):
        top = rep.iloc[0]
        hl.append({"text": f"{len(rep):,} designs are selling out and worth repeating. Fastest: {top['code']} "
                           f"({top['speed']:.0f} pcs a month, {int(top['left'])} left).", "tone": "good"})
    if len(stuck):
        sv = stuck.groupby("vendor")["value"].sum().sort_values(ascending=False)
        hl.append({"text": f"{_lakh(float(stuck['value'].sum()))} is stuck in {len(stuck):,} designs with no sale for "
                           f"{stuck_opts['idle']}+ days. {sv.index[0]} holds the most ({_lakh(float(sv.iloc[0]))}).", "tone": "alert"})
    if slow_band is not None:
        b = bands.loc[slow_band]
        hl.append({"text": f"The slowest price band is Rs {slow_band}: {b['pct']:.0f}% sold, {int(b['left']):,} pcs "
                           f"({_lakh(float(b['value']))}) still in stock.", "tone": "alert" if b["pct"] < 50 else None})
    best_out = d.groupby("outfit").agg(kept=("kept", "sum"), sold=("sold", "sum"))
    best_out = best_out[best_out["kept"] >= 100]
    if len(best_out):
        best_out["pct"] = best_out["sold"] / best_out["kept"] * 100
        bo = best_out.sort_values("pct", ascending=False)
        hl.append({"text": f"{bo.index[0]} sells best ({bo['pct'].iloc[0]:.0f}% sold); "
                           f"{bo.index[-1]} the slowest ({bo['pct'].iloc[-1]:.0f}%).", "tone": None})

    fam_cards = []
    for fam_key, g in fam.iterrows():
        members = d[d["family"] == fam_key].sort_values("sold", ascending=False)
        lead = members.iloc[0]
        fam_cards.append({"family": fam_key, "vendor": g["vendor"], "colours": int(g["colours"]), "sold": int(g["sold"]),
                          "sold_pct": float(g["sold_pct"]), "left": int(g["left"]), "speed": float(round(g["speed"], 1)),
                          "photo": photo(int(lead["id"])), "lead": design_card(lead, photo),
                          "members": [{"code": r["code"], "colour": r["colour"], "sold": int(r["sold"]), "kept": int(r["kept"]),
                                       "left": int(r["left"]), "rate": float(r["rate"])} for _, r in members.head(6).iterrows()]})

    stuck_age = stuck.assign(b=stuck["idle"].map(lambda x: next(l for lo, hi, l in AGE_BUCKETS if lo <= x <= hi)))
    sa = stuck_age.groupby("b")["value"].sum().reindex([b[2] for b in AGE_BUCKETS]).fillna(0) if len(stuck) else None
    speed_by_outfit = d.groupby("outfit")["speed"].sum()
    return {
        "kpis": kp, "highlights": hl,
        "repeat": [design_card(r, photo) | {"topup": int(r["topup"])} for _, r in rep.head(60).iterrows()],
        "repeat_count": len(rep), "repeat_topup": int(rep["topup"].sum()),
        "fast": _hbar(pd.Series(rep.head(15)["speed"].values, index=rep.head(15)["code"].values), "Pcs a month", 15),
        "speed_by_outfit": _hbar(speed_by_outfit, "Pcs a month"),
        "families": fam_cards,
        "stuck": [design_card(r, photo) for _, r in stuck.head(100).iterrows()],
        "stuck_count": len(stuck), "stuck_pcs": int(stuck["left"].sum()), "stuck_value": float(stuck["value"].sum()),
        "stuck_by_idle": _chart(list(sa.index), {"Value": sa.values}) if sa is not None else _chart([], {}),
        "stuck_by_vendor": _hbar(stuck.groupby("vendor")["value"].sum(), "Value", 12),
        "stuck_by_outfit": _hbar(stuck.groupby("outfit")["value"].sum(), "Value", 12),
        "stuck_options": {"idle": stuck_opts["idle"], "choices": IDLE_CHOICES, "from": stuck_opts.get("from"),
                          "to": stuck_opts.get("to"), "min_left": STUCK_MIN_LEFT},
        "returns": [design_card(r, photo) for _, r in ret.head(40).iterrows()], "returns_count": len(ret), "slow_band": slowest_band_designs(d, stuck, photo), "rules": report_rules(),
        "mix": {"outfit": _mix(d, "outfit", "Outfit"), "fabric": _mix(d, "fabric", "Fabric"),
                "band": _mix(d, "band", "Price band", order=BAND_ORDER), "colour": _mix(d[d["colour_group"] != ""], "colour_group", "Colour"),
                "dept": _mix(d, "dept_name", "Range")},
        "sold_pct_by_outfit": _sold_pct_chart(d, "outfit"),
        "sold_pct_by_fabric": _sold_pct_chart(d, "fabric"),
        "sold_pct_by_band": _sold_pct_chart(d, "band", BAND_ORDER),
        "vendors": _vendors(d, stuck),
        "trend": _months_view(m, f)[1],
    }


def _sold_pct_chart(d: pd.DataFrame, col: str, order=None) -> dict:
    g = d.groupby(col).agg(kept=("kept", "sum"), sold=("sold", "sum"))
    g = g[g["kept"] >= 30]
    if order:
        g = g.loc[[o for o in order if o in g.index]]
        cats = list(g.index)
    else:
        g = g.assign(p=g["sold"] / g["kept"]).sort_values("p")
        cats = list(g.index)
    return _chart(cats, {"Sold %": [round(float(s / k * 100), 1) if k else 0.0 for s, k in zip(g["sold"], g["kept"])]})


# ------------------------------------------------------------------------------------------------ page
def stuck_options(idle: str | int | None, frm: str | None, to: str | None) -> dict:
    try:
        n = int(idle) if idle not in (None, "") else DEFAULT_IDLE
    except (TypeError, ValueError):
        n = DEFAULT_IDLE
    n = max(0, min(n, 3650))
    out = {"idle": n, "from": None, "to": None, "from_ts": None, "to_ts": None}
    for key, val in (("from", frm), ("to", to)):
        ts = pd.to_datetime(val, errors="coerce") if val else None
        if ts is not None and not pd.isna(ts):
            out[key] = ts.strftime("%Y-%m-%d")
            out[f"{key}_ts"] = ts.normalize()
    return out


def inventory_dashboard(data: dict, filters: dict | None, stuck: dict, photo) -> dict:
    d_all: pd.DataFrame = data["designs"]
    base = {"title": "Inventory report"}
    if d_all.empty:
        empty = {"kpis": [], "highlights": []}
        return base | {"options": {k: [] for k, _c, _l in FILTERS} | {"month": []}, "month": None, "notices": [notice("Easy Trade sent no stock rows.", "warning")],
                       "ops": empty, "mgmt": empty, "loaded": None}
    d = apply_filters(d_all, filters or {})
    notices = []
    if d.empty:
        notices.append(notice("Nothing matches the filters you picked. Clear one of them to see designs again.", "info"))
    if (filters or {}).get("month"):
        notices.append(notice("Month picked: the totals for the month are at the top. The designs below are the ones that came in "
                              "during it (first or latest lot); their stock is as it stands today.", "info"))
    fab_known = float((d_all["fabric"] != NO_FABRIC).mean() * 100)
    loaded = {"designs": len(d_all), "shown": len(d), "in_stock": int((d_all["left"] > 0).sum()),
              "fabric_known_pct": round(fab_known), "as_of": data["today"].strftime("%d %b %Y")}
    return base | {"loaded": loaded, "options": options(d_all, data["months"], filters), "notices": notices,
                   "month": month_report(data["months"], filters or {}),
                   "ops": _operations(d, data["months"], data["masters"], filters or {}, photo),
                   "mgmt": _management(d, data["months"], filters or {}, stuck, photo)}
