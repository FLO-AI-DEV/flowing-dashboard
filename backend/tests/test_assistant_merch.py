"""Flo-Wing Assistant on the Merch pages (vendor visits, PO tracker, bills without PO, purchase tracker)."""
import time

import pytest
from fastapi.testclient import TestClient

from app.dashboards import bills_no_po as bnp
from app.dashboards import po_tracker as potr
from app.dashboards import purchase as purch
from app.dashboards import vendors as vends
from app.store import Dataset, DataStore

PURCHASE = [
    ["PURCHASE DATE", "EASY TRADE PURCHASE NO", "VENDOR BILL NO", "VENDOR NAME", "CITY", "ITEM DESCRIPTION", "CATEGORY",
     "DESIGN NO", "QTY", "RATE", "AMOUNT", "DEPARTMENT", "FABRIC", "PATTERN", "PO STATUS", "PO NO"],
    ["05/11/2026", "FWP-1", "B-11", "KESAR PRINTS (JAIPUR)", "Jaipur", "Kurti", "Kurti", "D-1", "100", "300", "30000",
     "Kurti", "Cotton", "A-line", "With PO", "FWPO-1"],
    ["07/11/2026", "FWP-2", "B-12", "KESAR PRINTS (JAIPUR)", "Jaipur", "Kurti", "Kurti", "D-2", "50", "200", "10000",
     "Kurti", "Rayon", "Straight", "No PO", ""],
    ["09/11/2026", "FWP-3", "B-13", "ROOP RANG FAB TEX (JAIPUR)", "Jaipur", "Suit", "Suit", "D-3", "40", "500", "20000",
     "Suit", "Cotton", "A-line", "PO exists - not linked", "FWPO-2"],
]
BILLS = [
    ["ENTRY DATE", "EASY TRADE PURCHASE NO", "VENDOR BILL NO", "VENDOR NAME", "CITY", "ITEM DESCRIPTION", "DESIGN NO", "QTY",
     "RATE", "AMOUNT", "DEPARTMENT", "STATUS", "MATCHING PO", "DAYS SINCE ENTRY"],
    ["07/11/2026", "FWP-2", "B-12", "KESAR PRINTS (JAIPUR)", "Jaipur", "Kurti", "D-2", "50", "200", "10000", "Kurti",
     "No PO", "", "20"],
    ["09/11/2026", "FWP-3", "B-13", "ROOP RANG FAB TEX (JAIPUR)", "Jaipur", "Suit", "D-3", "40", "500", "20000", "Suit",
     "PO exists - not linked", "FWPO-2", "18"],
]
TRACKER = [
    ["PO ORDER DATE", "PO NO", "DELIVERY DATE", "ACTUAL RECEIVED DATE", "VENDOR NAME", "CITY", "ITEM DESCRIPTION", "CATEGORY",
     "DESIGN NO", "ORDER QTY", "PO RATE", "PURCHASE RATE (ACTUAL RATE)", "RECEIVED QTY", "DEPARTMENT", "FABRIC", "PATTERN",
     "EASY TRADE LINE STATUS"],
    ["01/11/2026", "FWPO-1", "10/11/2026", "", "KESAR PRINTS (JAIPUR)", "Jaipur", "Kurti", "Kurti", "D-1", "200", "300", "",
     "100", "Kurti", "Cotton", "A-line", "Open"],
]

VISITS = [
    ["Date", "City", "Supplier Name", "Selection via", "Selected", "PO DETAILS RECEIVED", "Order Placed", "PO ISSUED",
     "PO SENT TO VENDOR", "No. Of Pcs", "remarks"],
    ["03/11/2026", "Jaipur", "KESAR PRINTS (JAIPUR)", "Factory Visited", "Yes", "YES", "YES", "YES", "YES", "200"],
    ["04/11/2026", "Jaipur", "NEW FAB", "In-House", "Yes", "NO", "", "", "", "", "details missing"],
    ["05/11/2026", "Surat", "SILK HOUSE", "In-House", "Reworking", "", "", "", "", "", "colour chart"],
    ["06/11/2026", "Surat", "BLUE MILLS", "In-House", "No"],
]


def _ds(kind, data):
    return Dataset(kind, data, time.time(), f"{kind}-v1")


@pytest.fixture(scope="module")
def client():
    mp = pytest.MonkeyPatch()
    mp.setenv("DATA_SOURCE", "demo")
    mp.setenv("CHAT_LOG", "off")
    mp.setenv("GEMINI_API_KEY", "")
    mp.delenv("DASHBOARD_PASSCODE", raising=False)
    mp.setattr(DataStore, "purchase_dataset", lambda self: _ds("purchase", purch.parse_purchase(PURCHASE)))
    mp.setattr(DataStore, "bills_dataset", lambda self: _ds("bills_no_po", {"bills": bnp.parse_bills(BILLS)}))
    mp.setattr(DataStore, "po_tracker_dataset", lambda self: _ds("po_tracker", potr.parse_tracker(TRACKER)))
    mp.setattr(DataStore, "vendors_dataset", lambda self: _ds("vendors", vends.parse_visits(VISITS)))
    from app import main
    from app.config import get_settings
    get_settings.cache_clear()
    for f in (main.get_store, main.get_assistant, main.get_datatools, main.get_analyst):
        f.cache_clear()
    main.ANSWER_CACHE.__init__()
    yield TestClient(main.app)
    mp.undo()
    get_settings.cache_clear()
    for f in (main.get_store, main.get_assistant, main.get_datatools, main.get_analyst):
        f.cache_clear()


def ask(client, q):
    r = client.post("/api/chat", json={"message": q})
    assert r.status_code == 200
    return r.json()


def test_total_purchase(client):
    out = ask(client, "total purchase kitna hai")
    assert out["understood"] and out["page"] == "/purchase"
    assert "60,000" in out["answer"]


def test_purchase_without_po(client):
    out = ask(client, "purchase without po")
    assert out["page"] == "/purchase" and "10,000" in out["answer"]


def test_bills_to_link(client):
    out = ask(client, "how many bills to link to a po")
    assert out["page"] == "/bills-no-po" and "1" in out["answer"]


def test_vendor_po_pending_goes_to_tracker(client):
    out = ask(client, "pending pcs on vendor pos")
    assert out["page"] == "/po-tracker"


def test_overdue_vendor_pos_skip_so_shortcut(client):
    out = ask(client, "overdue vendor pos")
    assert out["page"] != "/payments"


def test_glossary_knows_merch_words(client):
    assert "linking the bill" in ask(client, "po exists not linked ka matlab")["answer"]
    assert "purchase side" in ask(client, "merch ka matlab")["answer"]
    assert "ERP" in ask(client, "what is easy trade")["answer"]


def test_data_tools_have_purchase_tables(client):
    from app.main import get_datatools
    t = get_datatools()
    assert {"purchases", "bills_no_po", "po_lines"} <= set(t.tables())
    total = t.query("purchases", metrics=["sum amount"])["result"]["sum_amount"]
    assert round(total) == 60000
    no_po = t.query("purchases", filters=["po_status = without PO"], metrics=["sum amount"])["result"]["sum_amount"]
    assert round(no_po) == 10000


def test_vendor_visits(client):
    out = ask(client, "how many suppliers were selected")
    assert out["page"] == "/vendors"
    out = ask(client, "top vendor by purchase")
    assert out["page"] == "/purchase" and "Kesar" in out["answer"] and "40,000" in out["answer"]
    from app.main import get_datatools
    assert len(get_datatools().tables()["vendor_visits"]) == 4
