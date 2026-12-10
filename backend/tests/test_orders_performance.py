"""The Orders tab's performance panel (the order sheet's DEC KPI Dashboard) and the rules for where an order sits."""
from datetime import date

import pandas as pd

from app.dashboards import orders as o

HEAD = ["SR NO.", "DATE", "TIMESTAMP", "CLIENT NAME", "ORDER TYPE", "SALES PERSON", "LEDGER", "MONA REPLY", "03/08/2026",
        "HOLD REASON", "ORDER (NO. OF SETS)", "PENDING(NO. OF SETS)", "BOX NOT OKAY REASON", "PO STATUS", "PO EXECUTIVE",
        "PO STATUS DATE TIME", "BILL STATUS", "BILLING EXECUTIVE", "BILL STATUS TIME AND DATE",
        "PO / BILL NOT DONE REASON", "ORDER PICK BY"]
D = "09/12/2026"


def row(n, client, mona="", hold="", sets="2", pend="0", box="", po="", po_ex="", bill="", bill_ex="", why="", pick="", ts=None):
    return [str(n), D, ts or f"{D} 10:00:00", client, "WHATSAPP", "piyush", "", mona, "", hold, sets, pend, box, po, po_ex,
            "", bill, bill_ex, "", why, pick]


ROWS = [
    row(1, "Aashvi couture", mona="PO", bill="DONE", bill_ex="RIKKI", pick="ANJU"),        # Mona wrote PO, billed instead
    row(2, "Needs po", mona="PO", ts=f"{D} 18:10:00"),                                      # Mona said PO, nothing done
    row(3, "On hold", mona="BILL", hold="MINIMUM 5 SET DISPATCH", pend="1"),
    row(4, "Silent"),                                                                       # Mona has not answered
    row(5, "No stock", mona="BILL", box="DESIGN OUT OF STOCK", pend="2", why="DESIGN OUT OF STOCK"),
    row(6, "Po done", mona="PO", po="DONE", po_ex="RAJPAL", pick="ANJU"),
    row(7, "Coming soon", mona="PO", box="UPCOMING DESIGN"),
]


def data():
    return o.parse_orders([("DEC CREDIT SALE", [HEAD, ["7"]] + ROWS)])


def test_where_each_order_sits():
    v = o.stage_view(data()["orders"], date(2026, 12, 10)).set_index("client")
    assert v.loc["Aashvi couture", "stage"] == "done"        # PO written but billed: complete, not in the PO list
    assert v.loc["Needs po", "stage"] == "po"                 # Mona said PO: part of the PO list
    assert v.loc["Silent", "stage"] == "reply"                # until she answers, it waits for her
    assert v.loc["On hold", "stage"] == "hold"                # a hold reason parks it with the sales person
    assert v.loc["Po done", "stage"] == "done"


def test_performance_cards_count_like_the_order_sheet():
    p = o.performance_dashboard(data(), {"period": "week"}, today=date(2026, 12, 10))
    c = {x["id"]: x for x in p["cards"]}
    assert c["orders"]["value"] == 7 and c["pending_sets"]["value"] == 3 and c["pending_sets"]["of"] == 14
    assert c["mona"]["value"] == 6 and c["mona"]["of"] == 7 and c["mona"]["left"] == 1       # done of total, what is left
    assert c["po"]["value"] == 1 and c["bill"]["value"] == 1
    # answered and neither PO nor bill done: Needs po, On hold, No stock, Coming soon
    assert (c["hold"]["value"], c["oos"]["value"], c["upcoming"]["value"]) == (1, 1, 1)
    assert "plain" not in c                                   # "pending after Mona's reply" is just the PO and bill cards again
    assert c["po"]["cause"] == "po" and c["bill"]["cause"] == "bill" and c["po"]["cause"] != c["bill"]["cause"]   # PO and bill go to different people
    assert p["window"]["days"] == 7 and p["window"]["start"] == "04 Dec"


def test_every_card_lists_the_orders_behind_it():
    p = o.performance_dashboard(data(), {"period": "week"}, today=date(2026, 12, 10))
    t = p["orders"]
    assert len(t["rows"]) == 7 and len(t["tags"]) == 7
    cols = [c["key"] for c in t["columns"]]
    names = {r[cols.index("Client")]: tags for r, tags in zip(t["rows"], t["tags"])}
    for card in p["cards"]:
        if card["id"] == "pending_sets":          # counts sets, the list counts the orders that still owe sets
            assert sum("sets_pending" in tags for tags in t["tags"]) == 2
            continue
        listed = sum(card["pick"] in tags for tags in t["tags"])
        assert listed == (card["left"] if "left" in card else card["value"]), card["id"]   # the list agrees with the number on the card
    assert "po_left" in names["Needs po"] and "reply_left" in names["Silent"] and "hold" in names["On hold"]
    assert "oos" in names["No stock"] and "upcoming" in names["Coming soon"]


def test_a_cancelled_order_waits_for_nothing():
    base = {x["id"]: x for x in o.performance_dashboard(data(), {"period": "week"}, today=date(2026, 12, 10))["cards"]}
    assert base["cancelled"]["value"] == 0
    grid = [list(r) for r in [HEAD, ["7"]] + ROWS]
    grid[2 + 1][HEAD.index("PO STATUS")] = "CANCEL"          # the second order, "Needs po"
    d = o.parse_orders([("DEC CREDIT SALE", grid)])
    v = o.stage_view(d["orders"], date(2026, 12, 10))
    hit = v[v["cancelled"]]
    assert list(hit["client"]) == ["Needs po"] and hit.iloc[0]["stage"] == "cancel" and hit.iloc[0]["state"] == "done"
    c = {x["id"]: x for x in o.performance_dashboard(d, {"period": "week"}, today=date(2026, 12, 10))["cards"]}
    assert c["cancelled"]["value"] == 1 and c["orders"]["value"] == 6
    assert c["po"]["left"] == base["po"]["left"] - 1          # it left the PO list


def test_performance_sales_table_executives_and_period():
    p = o.performance_dashboard(data(), {"period": "week"}, today=date(2026, 12, 10))
    cols = [c["key"] for c in p["sales"]["columns"]]
    first = dict(zip(cols, p["sales"]["rows"][0]))
    assert first["Sales person"] == "Piyush" and first["Orders"] == 7 and first["Mona pending"] == 1
    assert first["PO pending"] == 1 and first["On hold"] == 3 and first["Target %"] == round(100 * 14 / (163 * 7), 1)
    assert p["sales"]["rows"][-1][0] == "TOTAL"
    assert p["po_exec"]["rows"][0][:2] == ["RAJPAL", 1] and p["bill_exec"]["rows"][0][:2] == ["RIKKI", 1]
    assert p["pickers"]["rows"][0][:2] == ["ANJU", 2]
    # today only: nothing was ordered today (the orders are from yesterday); a month window sees them
    assert o.performance_dashboard(data(), {"period": "today"}, today=date(2026, 12, 10))["cards"][0]["value"] == 0
    month = o.performance_dashboard(data(), {"period": "month"}, today=date(2026, 12, 10))
    assert month["cards"][0]["value"] == 7 and month["window"]["start"] == "01 Dec"
    only_cash = o.performance_dashboard(data(), {"period": "week", "channel": ["Cash"]}, today=date(2026, 12, 10))
    assert only_cash["cards"][0]["value"] == 0


def test_not_done_reason_uses_the_shared_column():
    v = o.stage_view(data()["orders"], date(2026, 12, 10)).set_index("client")
    assert v.loc["No stock", "stage"] == "hold" and v.loc["No stock", "reason"] == "DESIGN OUT OF STOCK"


def test_mona_first_then_done_then_the_reason():
    """The order of checks: Mona's answer first, then PO or bill DONE (done), then why it is stuck."""
    credit = [row(1, "No answer but out of stock", box="DESIGN OUT OF STOCK"),          # Mona has not answered: she is the first step
              row(2, "Answered, out of stock", mona="BILL", box="DESIGN OUT OF STOCK"),
              row(3, "Answered, upcoming and hold", mona="BILL", hold="FULL BOX DISPATCH", box="UPCOMING DESIGN"),
              row(4, "Answered, no reason", mona="BILL"),
              row(5, "Out of stock but billed", mona="BILL", box="DESIGN OUT OF STOCK", bill="DONE")]
    cash = [row(6, "Cash out of stock", mona="PO", box="DESIGN OUT OF STOCK", po="PENDING"),   # cash waits for Mona too
            row(7, "Cash plain", mona="PO", po="PENDING"),
            row(8, "Cash silent", po="PENDING")]
    d = o.parse_orders([("DEC CREDIT SALE", [HEAD, ["7"]] + credit), ("DEC CASH SALE", [HEAD, ["7"]] + cash)])
    v = o.stage_view(d["orders"], date(2026, 12, 10)).set_index("client")
    assert v["stage"].to_dict() == {"No answer but out of stock": "reply", "Answered, out of stock": "hold",
                                    "Answered, upcoming and hold": "hold", "Answered, no reason": "bill",
                                    "Out of stock but billed": "done", "Cash out of stock": "hold", "Cash plain": "po",
                                    "Cash silent": "reply"}
    p = o.performance_dashboard(d, {"period": "week"}, today=date(2026, 12, 10))
    c = {x["id"]: x["value"] for x in p["cards"]}
    assert (c["hold"], c["oos"], c["upcoming"]) == (1, 2, 1)       # the card counts overlap, the status column never does
