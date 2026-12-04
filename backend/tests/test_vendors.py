"""Vendor visits on rows laid out like the real "25-26" tab (title row, headings on row 2, summary cells beside the data)."""
from app.dashboards import vendors as vd

HEAD = ["Date ", "City ", "Supplier Name ", "Selection via", "Selected", "PO DETAILS RECEIVED ", "Order Placed  ", "PO ISSUED ",
        "PO SENT TO VENDOR", "No. Of Pcs", "remarks", "TOTAL VISITS", "ORDERS PLACED", "PENDING PO DETAILS"]
TODAY = "2026-11-30"


def parse(*rows):
    return vd.parse_visits([["Purchase visits to vendors"], HEAD, *rows], today=TODAY)


def test_steps_and_next_step():
    d = parse(
        ["12/11/2026", "Jaipur", "A", "Factory Visited", "Yes", "YES", "YES", "YES", "YES", "3,200", "", "18", "14", "15"],
        ["13/11/2026", "Jaipur", "B", "Factory Visited", "Yes", "NO", "YES", "NO", "PENDING", "", "details missing"],
        ["14/11/2026", "Jaipur", "C", "In-House", "Yes", "YES", "YES", "PENDING", "PENDING"],
        ["17/11/2026", "Ahemdabad", "D", "In-House", "Reworking", "", "", "", "", "", "colour chart in making"],
        ["17/11/2026", "Jaipur", "E", "In-House", "No"],
    )["visits"]
    assert d["sel"].tolist() == ["yes", "yes", "yes", "reworking", "no"]
    assert d["next"].tolist() == ["", "PO details received", "PO issued", "", ""]
    assert d["pcs_n"].iloc[0] == 3200 and d["city"].iloc[3] == "Ahmedabad"
    assert vd.complete_upto(d).strftime("%Y-%m-%d") == "2026-11-12"       # B (13 Nov) is the oldest open one


def test_dashboard_numbers():
    d = parse(
        ["12/11/2026", "Jaipur", "A", "Factory Visited", "Yes", "YES", "YES", "YES", "YES", "100"],
        ["13/11/2026", "Jaipur", "B", "Factory Visited", "Yes", "NO", "YES", "NO", "PENDING"],
        ["17/11/2026", "Jaipur", "D", "In-House", "Reworking", "", "", "", "", "", "colour chart in making"],
        ["17/11/2026", "Jaipur", "E", "In-House", "No"],
    )
    out = vd.vendors_dashboard(d, today=TODAY)
    ops, mgmt = out["ops"], out["mgmt"]
    k = {x["id"]: x["value"] for x in ops["kpis"]}
    assert k == {"visits": 4, "selected": 2, "stuck": 1, "rework": 1, "sent": 1}
    assert ops["funnel"]["series"][0]["values"] == [4, 2, 1, 2, 1, 1]
    assert ops["stuck"]["series"][0]["values"] == [1, 0, 0, 0]
    assert out["complete_upto"] == "12 Nov 2026" and ops["pending"]["rows"][0][0] == "B"
    # A's PO was sent but no Easy Trade PO was passed in, so it shows as a handover gap
    assert [r[0] for r in ops["nopo"]["rows"]] == ["A"]
    m = {x["id"]: x["value"] for x in mgmt["kpis"]}
    assert m["conv"] == 50.0 and m["reach"] == 50.0 and m["promised"] == 100 and m["gap"] == 1
    city = {c["key"]: i for i, c in enumerate(mgmt["by_city"]["columns"])}
    row = mgmt["by_city"]["rows"][0]
    assert row[city["City"]] == "Jaipur" and row[city["Contacted"]] == 4 and row[city["PO sent"]] == 1


def test_handover_matches_easy_trade_vendor_names():
    import pandas as pd
    d = parse(["12/11/2026", "Jaipur", "ROOP RANG FAB TEX (JAIPUR) MSME-031", "Factory Visited", "Yes",
               "YES", "YES", "YES", "YES", "500"])
    po = {"lines": pd.DataFrame({"vendor": ["ROOP RANG FAB TEX (JAIPUR)-MSME-031"], "city": ["Jaipur"], "po": ["FWPO-00900/2627"],
                                 "order": [pd.Timestamp("2026-11-14")], "qty": [480.0], "order_amt": [96000.0],
                                 "pending": [80.0]})}
    out = vd.vendors_dashboard(d, po, today=TODAY)
    hand = out["mgmt"]["handover"]
    col = {c["key"]: i for i, c in enumerate(hand["columns"])}
    assert hand["rows"][0][col["POs in Easy Trade"]] == 1
    assert hand["rows"][0][col["Pcs ordered"]] == 480
    assert hand["rows"][0][col["Handover"]] == "In the PO tracker"
    assert out["ops"]["nopo"]["rows"] == []


def test_missing_headings_is_reported():
    out = vd.parse_visits([["x"]], today=TODAY)
    assert out["visits"].empty and "no heading row" in out["issues"][0]["text"]
