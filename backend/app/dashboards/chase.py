"""The shape the "who to chase" lists share (PO tracker, SO follow-up, and now dispatch, parcels and returns).

A *band* is one colour-coded box ("Bilty waiting 16+ days: 97 bills"). A *group* is one party to call (a transporter, a client,
a sender) with the items that are open against them; each item says which band it belongs to, so the page can show only
the picked band.

Phone numbers come from the "ALL CONTACT" tab of the Dispatch tracker (client name -> mobile / phone); a name that is not
there simply has no call link.
"""
from __future__ import annotations

import re

import pandas as pd


def band(key: str, label: str, tone: str, items: list[dict], sub: str = "") -> dict:
    """tone: good | warn | bad. Counts and money come from the items that fall in the band."""
    mine = [i for i in items if i["band"] == key]
    out = {"key": key, "label": label, "tone": tone, "count": len(mine), "amount": float(sum(i.get("amount") or 0 for i in mine)),
           "pcs": int(sum(i.get("pcs") or 0 for i in mine)), "parties": len({i["group"] for i in mine}), "sub": sub}
    kinds = [k for k in dict.fromkeys(i["kind"] for i in items if i.get("kind"))]          # items may say how they travel (Logistics | FLO WING)
    if kinds:
        out["parts"] = [{"label": k, "value": sum(1 for i in mine if i.get("kind") == k)} for k in kinds]
    return out


def groups(items: list[dict], group_phone: bool = True) -> list[dict]:
    """Items -> groups, the party with the oldest open item first. An item: group, ref, line, detail, days, band, amount, phone.
    group_phone=False when the group is not the person the phones belong to (a transporter group holds many clients' numbers)."""
    by: dict[str, list[dict]] = {}
    for i in items:
        by.setdefault(i["group"], []).append(i)
    out = []
    for name, its in by.items():
        its = sorted(its, key=lambda x: (-x["days"], x["ref"]))
        out.append({"name": name, "phone": next((x["phone"] for x in its if x.get("phone")), "") if group_phone else "", "oldest": its[0]["days"],
                    "items": [{k: v for k, v in x.items() if k != "group"} for x in its]})
    return sorted(out, key=lambda g: (-g["oldest"], g["name"]))


# ---------------------------------------------------------------------------------------------------- phone numbers
def name_key(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().upper()


def _digits(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    d = re.sub(r"\D", "", str(v or ""))
    d = d[-10:] if len(d) >= 10 else d
    return d if len(d) >= 8 else ""


def parse_contacts(grid: list[list]) -> dict[str, str]:
    """ALL CONTACT tab: CLIENT NAME | MOBILE NO. | PHONE NO. -> {NAME: best number}. The mobile is preferred."""
    out: dict[str, str] = {}
    for r in grid[1:]:
        if not r or not str(r[0]).strip():
            continue
        num = _digits(r[1] if len(r) > 1 else "") or _digits(r[2] if len(r) > 2 else "")
        if num:
            out.setdefault(name_key(r[0]), num)
    return out


def phone_of(contacts: dict[str, str] | None, name) -> str:
    return (contacts or {}).get(name_key(name), "")


def days_between(today: pd.Timestamp, d) -> int:
    return int(max((today - d).days, 0)) if pd.notna(d) else 0
