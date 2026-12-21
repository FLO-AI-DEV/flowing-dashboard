"""Inventory report (Easy Trade): parsing the packed snapshot, the repeat / stuck rules, the page, the PDF, the feed's
caching (Redis copy, one reader, back-off) and the MCP client's photo parsing. All on made-up data."""
import base64
import json
import time

import pandas as pd
import pytest

from app.dashboards import inventory as inv
from app.dashboards import inventory_pdf as ip
from app.dashboards import inventory_sql as isql
from app.inventory_feed import FORMAT, SNAP_KEY, InventoryFeed
from app.sharedcache import SharedCache
from app.sources.easytrade import EasyTradeError, EasyTradeMCP

TODAY = pd.Timestamp("2026-12-05")


def design(id, stock, op=0, pu=0, pr=0, sl=0, sr=0, s30=0, s60=0, s90=0, p30=0, fpu="", lpu="", lsl="", opin="", shops=0,
           rate=1000, prod=51, sup=6701, dept=4, code="", desc="", puv=None, slv=None):
    vals = {"id": id, "stock": stock, "op": op, "pu": pu, "puv": puv if puv is not None else pu * rate, "pr": pr, "sl": sl,
            "slv": slv if slv is not None else sl * rate * 1.3, "sr": sr, "s30": s30, "s60": s60, "s90": s90, "p30": p30, "fpu": fpu,
            "lpu": lpu, "lsl": lsl, "opin": opin, "shops": shops, "rate": rate, "prod": prod, "sup": sup, "dept": dept,
            "pattern": 0, "code": code or f"FW371- 3710{id:02d}-BEIGE", "desc": desc or f"AD-{id}", "img": f"{id}.Png"}
    return "~".join(str(vals[f]) for f in isql.DESIGN_FIELDS)


MASTERS = "\n".join([
    "P~51~SKD STITCHED 620419~", "P~54~CORD-SETS STITCHED 620419~", "P~87~KURTI-PANT 621142~",
    "L~6701~NAVYA SANGAM KRITI (KOLKATA) MSME-023~599", "L~2~FLO (JAIPUR)~371",
    "D~2~`~", "D~3~BASIC~", "D~4~CLASSIC~", "D~5~PREMIUM~",
    "G~2~22 Godown Location~", "S~2~51~120", "S~2~54~30",
]) + "\n"

MONTHS = "\n".join(["202610~6701~51~4~40~52000~2~60~60000", "202611~6701~51~4~70~91000~3~20~20000",
                    "202611~2~87~3~10~9000~0~15~12000"]) + "\n"


def snapshot():
    rows = [
        # fast mover: sold 110 of 120 kept, 50 in the last 30 days, 10 left -> repeat
        design(1, 10, pu=120, sl=112, sr=2, s30=50, s90=110, fpu="20260901", lpu="20261001", lsl="20261204", shops=18, rate=2295),
        # stuck: 30 left, last sale 100 days ago
        design(2, 30, pu=40, sl=10, s90=0, fpu="20260601", lpu="20260601", lsl="20260827", shops=3, rate=1895),
        # never sold, came in long ago (opening stock) -> stuck, idle counted from 1 April
        design(3, 15, op=15, opin="20260812", prod=54, sup=2, dept=5, code="FW01- 14202-S", desc="COTTON KURTA", rate=3200),
        # comes back: 16 bought, 4 sent back, 13 shop returns -> capped at 100%
        design(4, 5, pu=16, pr=4, sl=20, sr=13, s90=8, s30=2, fpu="20261001", lpu="20261001", lsl="20261120", shops=5, rate=1500),
        # same family as 1, other colour
        design(5, 0, pu=60, sl=60, s30=20, s90=60, fpu="20260901", lpu="20260901", lsl="20261130", shops=12, rate=2295,
               code="FW371- 371001-AQUA"),
    ]
    half = len(rows) // 2
    return {"fetched_at": 1_796_400_000.0, "designs": ["\n".join(rows[:half]) + "\n", "\n".join(rows[half:]) + "\n", "", ""],
            "months": MONTHS, "masters": MASTERS}


@pytest.fixture()
def data():
    return inv.parse_snapshot(snapshot(), {"FW371371001AQUA": "Muslin"}, today=TODAY)


def photo(i):
    return f"/api/inventory/photo/{i}?s=x"


# ---------------------------------------------------------------------------------------------- parsing
def test_parse_works_out_each_design(data):
    d = data["designs"].set_index("id")
    assert len(d) == 5
    assert d.loc[1, "outfit"] == "3 pc suit" and d.loc[3, "outfit"] == "Co-ord set"
    assert d.loc[1, "vendor"] == "Navya Sangam Kriti (Kolkata)" and d.loc[3, "vendor"] == "Flo (Jaipur)"
    assert (d.loc[1, "family"], d.loc[1, "colour"]) == ("FW371-371001", "Beige")
    assert d.loc[3, "colour"] == ""                          # "-S" is not a colour
    assert d.loc[1, "kept"] == 120 and d.loc[1, "sold"] == 110
    assert d.loc[1, "sold_pct"] == pytest.approx(91.7, abs=0.1)
    assert d.loc[4, "back_pct"] == 100.0                     # 17 back of 16 bought is capped
    assert d.loc[5, "fabric"] == "Muslin"                    # from the purchase sheet (any spacing in the code)
    assert d.loc[3, "fabric"] == "Cotton"                    # from the description
    assert d.loc[2, "fabric"] == inv.NO_FABRIC
    assert d.loc[3, "first_in"] == inv.FY_START              # opening stock counts as there on 1 April
    assert d.loc[3, "idle"] == (TODAY - inv.FY_START).days   # never sold: idle since it came in
    assert d.loc[2, "value"] == 30 * 1895
    assert d.loc[3, "dept_name"] == "Premium" and d.loc[1, "dept_name"] == "Classic"


def test_rows_with_the_wrong_number_of_fields_are_skipped():
    snap = snapshot()
    snap["designs"][2] = "1~2~3\n"
    d = inv.parse_snapshot(snap, today=TODAY)["designs"]
    assert len(d) == 5


def test_vendor_names_are_cleaned():
    assert inv.clean_vendor("GOSSIP CLOTHING PRIVATE LIMITED (MSME) GUJARAT") == "Gossip Clothing Private Limited Gujarat"
    assert inv.clean_vendor("RK APPARELS (KOLKATA) NM-002") == "RK Apparels (Kolkata)"
    assert inv.clean_vendor("ZYOD COMMERCE PVT. LTD. (JAIPUR)-MSME-012") == "Zyod Commerce Pvt. Ltd. (Jaipur)"
    assert inv.clean_vendor("FLO RETAIL (JAIPUR) W.S.") == "Flo Retail (Jaipur)"
    assert inv.clean_vendor("") == "Unknown vendor"


def test_outfits_and_colour_groups():
    assert inv.outfit_of("KAFTAAN-PANT STITCHED 6211") == "Kaftan pant set"
    assert inv.outfit_of("JUMP SUIT 621142") == "Jumpsuit"
    assert inv.outfit_of("KURTI PLAZZO STITCHED 6204") == "Kurta palazzo set"
    assert inv.outfit_of("Western Midi 620419") == "Western dress"
    assert inv.outfit_of("something new") == "Other"
    assert inv.colour_group("Dusty Pink") == "Pink / peach / rani"
    assert inv.colour_group("Off White") == "White / off-white"
    assert inv.colour_group("") == ""


# ---------------------------------------------------------------------------------------------- rules
def test_repeat_list_and_top_up(data):
    rep = inv.repeat_list(data["designs"])
    assert rep["id"].tolist() == [1, 5]                       # fastest first; 5 is sold out and still selling
    assert rep.iloc[1]["topup"] == 40                         # 20 a month x 2 - 0 in stock
    r = rep.iloc[0]
    # speed = 110 sold in the last 90 days over 90 days live -> 36.7 a month; 2 months minus 10 in stock -> 63 -> 60
    assert r["topup"] == 60


def test_stuck_list_period_and_dates(data):
    d = data["designs"]
    assert set(inv.stuck_list(d, 60)["id"]) == {2, 3}
    assert set(inv.stuck_list(d, 200)["id"]) == {3}
    assert set(inv.stuck_list(d, 60, frm=pd.Timestamp("2026-05-01"))["id"]) == {2}
    assert inv.stuck_list(d, 60)["id"].tolist() == [2, 3]  # most money stuck first: 30 x 1,895 > 15 x 3,200


def test_stuck_options_are_checked():
    o = inv.stuck_options("abc", "not a date", "2026-11-30")
    assert o["idle"] == inv.DEFAULT_IDLE and o["from"] is None and o["to"] == "2026-11-30"
    assert inv.stuck_options("99999", None, None)["idle"] == 3650


# ---------------------------------------------------------------------------------------------- page and PDF
def test_dashboard_shapes_and_filters(data):
    out = inv.inventory_dashboard(data, {}, inv.stuck_options(None, None, None), photo)
    assert out["loaded"]["designs"] == 5 and out["loaded"]["in_stock"] == 4
    assert out["options"]["vendor"] == ["Flo (Jaipur)", "Navya Sangam Kriti (Kolkata)"]
    ops, mgmt = out["ops"], out["mgmt"]
    assert ops["kpis"][0]["value"] == 60                      # 10 + 30 + 15 + 5 pieces
    assert ops["godown"] == [{"label": "22 Godown Location", "value": 150.0}]
    assert [c["id"] for c in mgmt["repeat"]] == [1, 5] and mgmt["repeat"][0]["topup"] == 60
    assert mgmt["stuck_count"] == 2 and mgmt["returns_count"] == 1
    assert mgmt["repeat"][0]["photo"] == photo(1)
    assert ops["flow"]["categories"] == ["Oct 26", "Nov 26"]
    json.dumps(out)                                           # all plain JSON

    one = inv.inventory_dashboard(data, {"vendor": ["Flo (Jaipur)"]}, inv.stuck_options(None, None, None), photo)
    assert one["loaded"]["shown"] == 1 and one["ops"]["kpis"][0]["value"] == 15
    assert one["ops"]["flow"]["categories"] == ["Nov 26"]                 # month chart follows the vendor filter
    assert one["ops"]["flow"]["series"][0]["values"] == [15.0]
    assert one["options"]["vendor"] == out["options"]["vendor"]          # a box never narrows by its own choice
    assert one["options"]["outfit"] == ["Co-ord set"]                    # the other boxes offer only what that vendor has
    assert one["options"]["month"] == out["options"]["month"]

    none = inv.inventory_dashboard(data, {"vendor": ["Nobody"]}, inv.stuck_options(None, None, None), photo)
    assert none["notices"] and none["loaded"]["shown"] == 0


def test_pdf_builds_with_and_without_photos(data):
    jpeg = base64.b64decode("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q==")
    so = inv.stuck_options(None, None, None)
    pdf = ip.build_pdf(data, {"vendor": ["Navya Sangam Kriti (Kolkata)"]}, so, lambda i: jpeg if i == 1 else None,
                       [{"shop": "ABC (JAIPUR) MSME-002", "pcs": 10, "value": 1000, "designs": 2, "last_bought": "20261201", "returned": 0}], None)
    assert pdf[:5] == b"%PDF-" and len(pdf) > 3000
    assert ip.build_pdf(data, {"vendor": ["Nobody"]}, so, lambda i: None, None, None)[:5] == b"%PDF-"
    assert 1 in ip.report_photo_ids(data, {}, so)
    assert ip.scope_name({"vendor": ["A", "B"], "outfit": ["Gown"]}) == "2 vendors (Gown)"


# ---------------------------------------------------------------------------------------------- SQL
def test_queries_are_single_read_only_statements():
    sqls = [isql.designs_sql(i) for i in range(isql.DESIGN_PARTS)] + [isql.MONTHS_SQL, isql.MASTERS_SQL, isql.shops_sql([1, 2]), isql.shops_sql([])]
    for s in sqls:
        assert ";" not in s                                   # the tunnel refuses more than one statement
        assert s.lstrip().upper().startswith(("WITH", "SELECT"))
        for word in ("INSERT", "UPDATE", "DELETE", "DROP", "EXEC", "MERGE"):
            assert f" {word} " not in f" {s.upper()} "
    assert "CHAR(3)" in isql.designs_sql(0)                   # control characters are stripped (FOR XML refuses them)


# ---------------------------------------------------------------------------------------------- feed
class FakeUpstash:
    def __init__(self):
        self.data, self.headers = {}, {}

    def post(self, url, json=None, timeout=None):
        cmd, *args = json
        result = None
        if cmd == "SET":
            if "NX" in args and args[0] in self.data:
                result = None
            else:
                self.data[args[0]] = args[1]
                result = "OK"
        elif cmd == "GET":
            result = self.data.get(args[0])
        return type("R", (), {"raise_for_status": lambda self: None, "json": lambda self: {"result": result}})()


class FakeClient:
    def __init__(self, fail=False):
        self.queries, self.fail = 0, fail

    def query(self, sql):
        self.queries += 1
        if self.fail:
            raise EasyTradeError("Easy Trade could not be reached (ConnectTimeout).")
        snap = snapshot()
        if "TOP 15" in sql:
            return [{"shop": "X", "pcs": 1}]
        if "MstProduct" in sql:
            return [{"blob": snap["masters"]}]
        if "Mstcity" in sql:
            if getattr(self, "no_cities", False):
                raise EasyTradeError("Table Mstcity is not allowed.")
            return [{"blob": "371~Jaipur\n"}]
        if "CONVERT(char(6)" in sql:
            return [{"blob": snap["months"]}]
        part = int(sql.split("% 4 = ")[1].split(" ")[0])
        return [{"blob": snap["designs"][part]}]


@pytest.fixture()
def configured(monkeypatch):
    monkeypatch.setenv("ETRADE_MCP_URL", "https://tunnel.example/crm/mcp")
    monkeypatch.setenv("ETRADE_MCP_TOKEN", "test-token")


def test_feed_reads_once_and_shares_through_redis(configured):
    fake = FakeUpstash()
    client = FakeClient()
    a = InventoryFeed(shared=SharedCache("https://u.example", "t", session=fake), client_factory=lambda: client, snapshot_file="")
    snap = a.get()
    a.shared.flush()
    assert snap.raw and snap.error is None and client.queries == 7   # 6 stock queries + city names (once a day)
    assert a.get() is snap and client.queries == 7           # fresh: no second read

    other = FakeClient()
    b = InventoryFeed(shared=SharedCache("https://u.example", "t", session=fake), client_factory=lambda: other, snapshot_file="")
    got = b.get()
    assert got.raw == snap.raw and other.queries == 0         # a new server starts from the shared copy


def test_feed_backs_off_after_a_failure(configured):
    client = FakeClient(fail=True)
    feed = InventoryFeed(shared=None, client_factory=lambda: client, snapshot_file="")
    s1 = feed.get()
    assert s1.raw is None and "could not be reached" in s1.error
    n = client.queries
    feed.get()
    feed.get()
    assert client.queries == n                                # no new reads during the back-off


def test_feed_keeps_the_last_good_copy_when_a_refresh_fails(configured):
    client = FakeClient()
    feed = InventoryFeed(shared=None, client_factory=lambda: client, snapshot_file="")
    good = feed.get()
    good.fetched_at = time.time() - 10 * 3600                 # old
    client.fail = True
    again = feed.get(wait=True)
    assert again.raw == good.raw and again.stale and again.error


def test_new_server_serves_the_older_redis_copy_when_easy_trade_is_down(configured):
    fake = FakeUpstash()
    shared = SharedCache("https://u.example", "t", session=fake)
    shared.put(SNAP_KEY, time.time() - 10 * 3600, snapshot(), keep=3 * 24 * 3600)    # last good read, 10 h ago
    shared.flush()
    feed = InventoryFeed(shared=SharedCache("https://u.example", "t", session=fake),
                         client_factory=lambda: FakeClient(fail=True), snapshot_file="")
    snap = feed.get()                                          # served at once, marked old; Easy Trade read behind it
    assert snap.raw is not None and snap.stale
    feed._bg.join(5)
    again = feed.get()
    assert again.raw is not None and again.stale and "could not be reached" in again.error
    assert feed.get().raw is not None                          # during the back-off too
    assert feed.get(wait=True).raw is not None                 # the warm-up call too


def test_new_server_does_not_wait_for_easy_trade_when_redis_has_a_copy(configured):
    fake = FakeUpstash()
    shared = SharedCache("https://u.example", "t", session=fake)
    shared.put(SNAP_KEY, time.time() - 600, snapshot() | {"format": FORMAT}, keep=3 * 24 * 3600)              # 10 min old: still fresh
    shared.flush()
    client = FakeClient()
    feed = InventoryFeed(shared=SharedCache("https://u.example", "t", session=fake), client_factory=lambda: client,
                         snapshot_file="")
    snap = feed.get()
    assert snap.raw is not None and not snap.stale and client.queries == 0


    # a copy made by older code (no format mark) is served at once but Easy Trade is read again behind it
    fake2 = FakeUpstash()
    sh2 = SharedCache("https://u.example", "t", session=fake2)
    sh2.put(SNAP_KEY, time.time() - 600, snapshot(), keep=3 * 24 * 3600)
    sh2.flush()
    c2 = FakeClient()
    f2 = InventoryFeed(shared=SharedCache("https://u.example", "t", session=fake2), client_factory=lambda: c2, snapshot_file="")
    first = f2.get()
    assert first.raw is not None and first.raw.get("format") != FORMAT   # shown straight away
    f2._bg.join(30)
    assert c2.queries > 0 and f2.get().raw.get("format") == FORMAT       # then read again, now with the current format


def test_feed_without_settings_uses_a_saved_file(tmp_path, monkeypatch):
    monkeypatch.delenv("ETRADE_MCP_TOKEN", raising=False)
    f = tmp_path / "snap.json"
    f.write_text(json.dumps(snapshot()), encoding="utf-8")
    feed = InventoryFeed(shared=None, client_factory=lambda: None, snapshot_file=str(f))
    s = feed.get()
    assert s.raw and s.source == "file"
    bare = InventoryFeed(shared=None, client_factory=lambda: None, snapshot_file="")
    assert bare.get().error and "ETRADE_MCP_TOKEN" in bare.get().error
    assert bare.photos.get(5) is None                         # no Easy Trade: placeholder, no waiting


def test_only_one_server_reads_easy_trade_at_a_time(configured):
    fake = FakeUpstash()
    sc = SharedCache("https://u.example", "t", session=fake)
    assert sc.claim(SNAP_KEY, 180) is True
    client = FakeClient()
    feed = InventoryFeed(shared=SharedCache("https://u.example", "t", session=fake), client_factory=lambda: client, snapshot_file="")
    feed.get()
    assert client.queries == 0                                # someone else holds the claim


# ---------------------------------------------------------------------------------------------- MCP client
class FakeHTTP:
    def __init__(self, replies):
        self.headers, self.replies, self.sent = {}, list(replies), []

    def post(self, url, data=None, headers=None, timeout=None):
        body = json.loads(data)
        self.sent.append(body)
        if "id" not in body:
            return type("R", (), {"status_code": 202, "headers": {}, "text": "", "json": lambda self: {}})()
        result = self.replies.pop(0)
        text = "event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result}) + "\n\n"
        return type("R", (), {"status_code": 200, "headers": {"Content-Type": "text/event-stream", "Mcp-Session-Id": "s1"},
                              "text": text, "json": lambda self: {}})()


def test_mcp_client_reads_rows_and_photos():
    img = base64.b64encode(b"\xff\xd8\xffjpeg").decode()
    http = FakeHTTP([
        {"protocolVersion": "2025-03-26"},
        {"content": [{"type": "text", "text": json.dumps({"result": json.dumps({"rows": [{"blob": "a~b\n"}]})})}]},
        {"content": [{"type": "text", "text": "Database: FW2ETrade14"}, {"type": "text", "text": "ID 4008 · FW41- 410034-S-A · 992"},
                     {"type": "image", "data": img, "mimeType": "image/jpeg"}, {"type": "text", "text": "ID 4009 · no photo"}]},
    ])
    c = EasyTradeMCP("https://tunnel.example/crm/mcp", "tok", session=http)
    assert c.query("SELECT 1") == [{"blob": "a~b\n"}]
    got = c.photos([4008, 4009])
    assert got[4008] == (b"\xff\xd8\xffjpeg", "image/jpeg") and got[4009] is None
    assert http.headers["Authorization"] == "Bearer tok"
    assert [m.get("method") for m in http.sent] == ["initialize", "notifications/initialized", "tools/call", "tools/call"]


def test_mcp_client_reports_a_refused_token():
    http = FakeHTTP([])
    http.post = lambda *a, **k: type("R", (), {"status_code": 401, "headers": {}, "text": ""})()
    with pytest.raises(EasyTradeError, match="token"):
        EasyTradeMCP("https://x", "bad", session=http).query("SELECT 1")


# ---------------------------------------------------------------------------------------------- chatbot
def _page(data, **kw):
    from app.assistant import merch
    return merch.inventory_view(inv.inventory_dashboard(data, kw, inv.stuck_options(None, None, None), photo))


def test_chatbot_view_has_the_page_figures_and_tables(data):
    from app.assistant.engine import kpi_list, table_list
    v = _page(data)
    labels = {k["label"] for k in kpi_list(v)}
    assert {"Pieces in stock", "Stock value", "Designs to repeat", "Stuck stock", "Stuck designs"} <= labels
    tables = dict(table_list(v))
    assert {"repeat", "stuck", "returns", "by_vendor", "mix_outfit"} <= set(tables)
    assert tables["repeat"]["rows"][0][0] == "FW371- 371001-BEIGE"
    assert "options" in v and v["options"]["vendor"]


def _ask(data, q):
    from app.assistant import stock

    def fetch(f, idle):
        so = inv.stuck_options(idle, None, None)
        return inv.inventory_dashboard(data, {k: v for k, v in f.items() if v}, so, photo)
    return stock.answer(q, fetch)


def test_chatbot_stock_totals_give_pieces_and_value(data):
    total = int(data["designs"]["left"].sum())
    for q in ("how much stock do we have", "kitna stock hai", "total stock"):
        r = _ask(data, q)
        assert r["understood"] and r["page"] == "/inventory"
        assert f"**{total} pcs**" in r["answer"] and "₹" in r["answer"], (q, r["answer"])


def test_chatbot_stock_applies_vendor_outfit_and_days(data):
    r = _ask(data, "stuck stock of navya")
    assert "Navya Sangam Kriti (Kolkata)" in r["answer"] and "vendor=Navya" in r["page"]
    navya_stuck = data["designs"][(data["designs"]["vendor"].str.contains("Navya")) & (data["designs"]["left"] >= 10)
                                  & (data["designs"]["idle"] >= 60)]
    assert f"**{len(navya_stuck)} designs**" in r["answer"]
    r = _ask(data, "cordset ka stock")
    assert "(Co-ord set)" in r["answer"] and "**15 pcs**" in r["answer"]
    r = _ask(data, "dead stock 90 days")
    assert "90+ days" in r["answer"] and r["page"].endswith("idle=90")


def test_chatbot_repeat_and_breakdowns(data):
    r = _ask(data, "fast movers")
    assert "designs to repeat" in r["answer"] and "FW371- 371001-BEIGE" in r["answer"] and "top up" in r["answer"]
    r = _ask(data, "stock vendor wise")
    assert "value at purchase rate" in r["answer"] and "pcs" not in r["answer"].splitlines()[1]
    r = _ask(data, "stock outfit wise")
    assert "(pieces" in r["answer"]


def test_chatbot_says_when_stock_is_old_or_missing(data, monkeypatch):
    from app import main
    from app.assistant import stock
    body = inv.inventory_dashboard(data, {}, inv.stuck_options(None, None, None), photo)
    body["meta"] = {"stale": True, "synced_at": "2026-12-05T04:30:00+00:00"}
    r = stock.answer("kitna stock hai", lambda f, idle: body)
    assert "last copy, read 5 Dec, 10:00 AM" in r["answer"]

    def down(*a, **k):
        raise RuntimeError("Easy Trade could not be reached")
    monkeypatch.setattr(main, "inventory", down)
    r = main._quick("navya ka stuck stock batao")
    assert "can't read the stock" in r["answer"] and "orders" not in r["answer"].lower()


def test_chatbot_leaves_order_questions_alone():
    from app.assistant import stock
    for q in ("what is stuck", "how many orders are stuck", "total purchase", "late orders", "pending payments"):
        assert not stock.wants(q), q


def test_chatbot_data_tools_query_stock_per_design(data):
    from types import SimpleNamespace
    from app.assistant.datatools import DataTools

    class Store:                       # sheets not loaded: only the inventory feeds the tables
        def __getattr__(self, name):
            return lambda *a, **k: SimpleNamespace(data=None, version="0")

    ok = DataTools(Store(), extra={"inventory": lambda: SimpleNamespace(data=data, version="v1")})
    t = ok.tables()
    assert set(t) == {"inventory"} and len(t["inventory"]) == len(data["designs"])
    res = ok.query("inventory", filters=["vendor contains navya"], metrics=["sum in_stock_pcs"])
    assert res["result"]["sum_in_stock_pcs"] == int(data["designs"].loc[data["designs"]["vendor"].str.contains("Navya"), "left"].sum())
    assert "inventory (" in ok.catalog()

    def down():
        raise RuntimeError("Easy Trade is down")
    broken = DataTools(Store(), extra={"inventory": down})
    assert "inventory" not in broken.tables()          # the sheets' tables still work


# ---------------------------------------------------------------------------------------------- month filter
def test_month_options_run_oldest_first(data):
    opts = inv.options(data["designs"], data["months"])["month"]
    assert opts == ["Apr 2026", "Jun 2026", "Sep 2026", "Oct 2026", "Nov 2026"]


def test_month_keeps_designs_that_came_in_that_month(data):
    d = inv.apply_filters(data["designs"], {"month": ["Oct 2026"]})
    assert sorted(d["id"]) == [1, 4]                         # design 1 last lot, design 4 first and last lot
    d = inv.apply_filters(data["designs"], {"month": ["Sep 2026", "Jun 2026"]})
    assert sorted(d["id"]) == [1, 2, 5]
    assert len(inv.apply_filters(data["designs"], {"month": []})) == 5


def test_month_report_totals_and_narrowing(data):
    r = inv.month_report(data["months"], {"month": ["Nov 2026"]})
    k = {x["id"]: x["value"] for x in r["kpis"]}
    assert k["m_bought"] == 35 and k["m_sold"] == (70 - 3) + 10 and k["m_ret"] == 3
    one = inv.month_report(data["months"], {"month": ["Nov 2026"], "vendor": ["Flo (Jaipur)"]})
    assert {x["id"]: x["value"] for x in one["kpis"]}["m_bought"] == 15
    assert inv.month_report(data["months"], {}) is None
    assert inv.month_report(data["months"], {"month": ["Jan 2026"]})["empty"] is True


def test_month_narrows_the_flow_chart_and_dashboard(data):
    page = inv.inventory_dashboard(data, {"month": ["Nov 2026"]}, inv.stuck_options(None, None, None), photo)
    assert page["ops"]["flow"]["categories"] == ["Nov 26"]
    assert page["month"]["label"] == "Nov 2026" and "Nov 2026" in page["options"]["month"]
    assert any("Month picked" in n["text"] for n in page["notices"])
    assert inv.inventory_dashboard(data, {}, inv.stuck_options(None, None, None), photo)["month"] is None


def test_pieces_per_design_shows_photos_for_the_top_five_and_numbers_for_the_rest():
    import pandas as pd
    from app.dashboards import inventory as inv

    def stock(n):
        return pd.DataFrame({"id": range(1, n + 1), "code": [f"D{i}" for i in range(1, n + 1)], "desc": "", "colour": "Red", "family": "D",
                             "vendor": "V", "outfit": "Suit", "fabric": "Cotton", "dept_name": "R", "rate": 100.0,
                             "left": [n - i + 1 for i in range(1, n + 1)], "value": [(n - i + 1) * 100.0 for i in range(1, n + 1)],
                             "bought": 10, "kept": 10, "sold": 1, "sold_pct": 10.0, "s30": 0, "s60": 0, "s90": 0, "speed": 1.0, "shops": 1,
                             "idle": 5, "age": 120, "back_pct": 0.0, "sr": 0, "pr": 0, "first_in": pd.NaT, "last_in": pd.NaT, "lsl": pd.NaT})

    few = inv.pieces_per_design(stock(4), lambda i: f"/p/{i}")
    assert [c["code"] for c in few["top"]] == ["D1", "D2", "D3", "D4"] and few["rest"] == [] and few["pieces"] == 10
    many = inv.pieces_per_design(stock(8), lambda i: f"/p/{i}")
    assert [c["code"] for c in many["top"]] == ["D1", "D2", "D3", "D4", "D5"]
    assert [(r["code"], r["stock"]) for r in many["rest"]] == [("D6", 3), ("D7", 2), ("D8", 1)] and many["designs"] == 8
    assert inv.pieces_per_design(stock(0), lambda i: None)["designs"] == 0
    # biggest stock: kept 10, so only designs with more than 3 pieces left (over 30% unsold) get a photo
    big = inv.pieces_per_design(stock(8), lambda i: f"/p/{i}", stuck_min=30)
    assert [c["code"] for c in big["top"]] == ["D1", "D2", "D3", "D4", "D5"][:5] and all(c["stock"] > 3 for c in big["top"])
    assert [r["code"] for r in big["rest"]] == ["D6", "D7", "D8"] and big["rest"][0]["value"] == 300.0 and "sold_pct" in big["rest"][0]
    capped = inv.pieces_per_design(stock(8), lambda i: None, top=2, stuck_min=30)
    assert [c["code"] for c in capped["top"]] == ["D1", "D2"] and [r["code"] for r in capped["rest"]][0] == "D3"


def test_management_has_slow_band_rules_and_shops_table(data):
    out = inv.inventory_dashboard(data, {}, inv.stuck_options(None, None, None), lambda i: f"/p/{i}")
    m = out["mgmt"]
    assert [r["title"] for r in m["rules"]][:2] == ["Sold %", "Speed"] and len(m["rules"]) == 6
    assert m["slow_band"] is None or (m["slow_band"]["band"] and isinstance(m["slow_band"]["cards"], list))
    rows = inv.shops_table([{"shop": "ABC (JAIPUR) MSME-002", "pcs": "10", "value": "1000", "designs": "2", "last_bought": "20261201", "returned": "0"}])
    assert rows == [{"shop": "Abc (Jaipur)", "pcs": 10, "value": 1000.0, "designs": 2, "last_bought": "01 Dec 2026", "returned": 0}]
    assert inv.shops_table(None) is None


def test_a_copy_kept_from_before_the_60_day_figure_still_parses():
    snap = snapshot()
    old = {**snap, "designs": ["\n".join("~".join(line.split("~")[:-1]) for line in blob.split("\n") if line) + "\n" for blob in snap["designs"]]}
    d = inv.parse_snapshot(old, today=TODAY)["designs"]
    assert len(d) == len(inv.parse_snapshot(snap, today=TODAY)["designs"]) > 0 and d["s60"].isna().all()
    assert inv.parse_snapshot(snap, today=TODAY)["designs"]["s60"].notna().all()


def test_design_list_has_every_design_of_the_list(data):
    from app.dashboards import inventory as inv

    d = data["designs"]
    stock = d[d["left"] > 0]
    for kind, want in (("biggest", int((stock["age"] > inv.NEW_DAYS).sum())), ("stuck", len(inv.stuck_now(stock)))):
        out = inv.design_list(d, kind)
        assert len(out["rows"]) == out["designs"] == want
        assert all({"id", "code", "vno", "stock", "value", "sold", "kept", "sold_pct", "s30", "idle", "age", "rate", "tags"} <= set(r) for r in out["rows"])
    assert inv.old_photo_count(0) == 1 and inv.old_photo_count(2) == 1 and inv.old_photo_count(20) == 6 and inv.old_photo_count(1989) == 10
    assert inv._short_vno("70452,70446,70437", "FW01- 1-RED") == "FW01- 1-RED" and inv._short_vno("74269++", "C") == "C" and inv._short_vno("74546", "C") == "74546"


def test_stuck_stock_puts_the_least_sold_first():
    import pandas as pd
    from app.dashboards import inventory as inv

    n = 6
    s = pd.DataFrame({"id": range(1, n + 1), "code": [f"D{i}" for i in range(1, n + 1)], "desc": "", "colour": "Red", "family": "D", "vendor": "V",
                      "outfit": "Suit", "fabric": "Cotton", "dept_name": "R", "rate": 100.0, "left": [60, 50, 40, 30, 20, 10],
                      "value": [6000.0, 5000, 4000, 3000, 2000, 1000], "bought": 100, "kept": 100, "sold": 0,
                      "sold_pct": [68.0, 90.0, 0.0, 10.0, 0.0, 50.0], "s30": 0, "s60": 0, "s90": 0, "speed": 1.0, "shops": 1, "idle": 100, "age": 200,
                      "back_pct": 0.0, "sr": 0, "pr": 0, "first_in": pd.NaT, "last_in": pd.NaT, "lsl": pd.NaT})
    out = inv.pieces_per_design(s, lambda i: None, top=2, pieces=False, stuck_first=True)
    assert [c["code"] for c in out["top"]] == ["D3", "D5"]  # the two 0%-sold designs, most money first
    assert [r["code"] for r in out["rest"]][:2] == ["D4", "D6"]
    assert [r["code"] for r in inv.design_list(s, "stuck", "sold")["rows"]][:4] == ["D3", "D5", "D4", "D6"]  # same order in the table
    by_pieces = inv.design_list(s, "stuck", "pieces")
    assert [c["code"] for c in by_pieces["top"]] == ["D1", "D2"] and by_pieces["designs"] == 6  # ranked by pieces instead


def test_a_design_with_stock_is_never_one_hundred_percent_sold():
    from app.dashboards import inventory as inv

    # opening 80, sent back 2, sold 92 less 14 returned = 78 of 78 "kept" - but 5 pieces came in through a job-work receipt
    row = design(9, 5, op=80, pr=2, sl=92, sr=14, lsl="20260707", fpu="", lpu="")
    snap = {"fetched_at": 1_796_400_000.0, "designs": [row + "\n", "", "", ""], "months": MONTHS, "masters": MASTERS}
    d = inv.parse_snapshot(snap, {}, today=TODAY)["designs"].iloc[0]
    assert d["left"] == 5 and d["sold"] == 78 and d["kept"] == 83 and 90 < d["sold_pct"] < 100


def test_design_tags_say_how_a_design_is_doing():
    from app.dashboards.inventory import design_tags

    base = {"age": 200, "sold": 0, "idle": 100, "left": 50, "speed": 0.0, "sold_pct": 0.0}
    assert design_tags(base | {"age": 10}) == ["new"]                      # bought just now: too early to judge
    assert design_tags(base) == ["zero", "stuck60", "piling"]              # nothing sold, no sale for 100 days, 50 pcs sitting
    good = base | {"sold": 998, "sold_pct": 99.8, "idle": 5, "left": 2, "speed": 90.0}
    assert design_tags(good) == ["good"]                                   # 998 of 1000 and still selling
    assert design_tags(good | {"sold": 5, "sold_pct": 100.0}) == []        # 5 of 5 is too few sales to call it good
    assert design_tags(good | {"left": 400, "speed": 50.0}) == ["piling", "good"]  # sells, but 8 months of stock is too much


def test_stuck_stock_catches_small_lots_that_sell_under_30_percent():
    import pandas as pd
    from app.dashboards.inventory import stuck_now

    s = pd.DataFrame({"code": ["small", "big_idle", "new", "one_left", "selling", "forty_idle"], "left": [2, 40, 3, 1, 5, 4],
                      "idle": [10, 90, 5, 10, 10, 90], "age": [45, 200, 20, 45, 45, 120], "sold_pct": [29.9, 50.0, 0.0, 10.0, 80.0, 40.0]})
    assert list(stuck_now(s)["code"]) == ["small", "big_idle", "forty_idle"]   # 2 of 3 unsold, and the big one that stopped; not new, 1 piece, or selling


def test_a_design_list_downloads_as_excel_with_photos():
    import io
    import zipfile

    import pandas as pd
    from PIL import Image

    from app.dashboards import inventory as inv, inventory_xlsx as x

    n = 4
    s = pd.DataFrame({"id": range(1, n + 1), "code": [f"D{i}" for i in range(1, n + 1)], "desc": "", "colour": "Red", "family": "D", "vendor": "V",
                      "outfit": "Suit", "fabric": "Cotton", "dept_name": "R", "rate": 100.0, "left": [60, 50, 40, 1], "value": [6000.0, 5000, 4000, 100],
                      "bought": 100, "kept": 100, "sold": 10, "sold_pct": [20.0, 90.0, 0.0, 10.0], "s30": 0, "s60": 0, "s90": 0, "speed": 1.0, "shops": 1,
                      "idle": 100, "age": 200, "back_pct": 0.0, "sr": 0, "pr": 0, "first_in": pd.NaT, "last_in": pd.NaT, "lsl": pd.NaT})

    def photo(i):
        if i == 2:
            return None                                   # a design with no photo still gets its row
        b = io.BytesIO()
        Image.new("RGB", (400, 500), (20 * i, 60, 90)).save(b, "PNG")
        return b.getvalue()

    out = x.build_xlsx(s, "stuck", "sold", "Test vendor", photo)
    names = zipfile.ZipFile(io.BytesIO(out)).namelist()
    assert len([m for m in names if "media/" in m]) == 2   # D1 and D3 (D2 has none, D4 has one piece left so is not stuck)
    assert x.photo_ids(s, "stuck", "sold") == [3, 1, 2]    # least sold first


def test_city_filter_narrows_the_vendor_list():
    import pandas as pd
    from app.dashboards import inventory as inv

    d = pd.DataFrame({"vendor": ["A", "B", "C"], "city": ["Jaipur", "Surat", "Jaipur"], "outfit": "Suit", "fabric": "Cotton", "dept_name": "R", "band": "1000-1500",
                      "first_m": "Jan 2026", "last_m": "Jan 2026"})
    assert inv.city_of(" JAIPUR ") == "Jaipur" and inv.city_of("") == "Not set" and inv.city_of("-") == "Not set"
    assert list(inv.apply_filters(d, {"city": ["Jaipur"]})["vendor"]) == ["A", "C"]
    opts = inv.options(d, None, {"city": ["Jaipur"]})
    assert opts["vendor"] == ["A", "C"] and opts["city"] == ["Jaipur", "Surat"]   # only that city's vendors; the city box still lists every city


def test_city_comes_from_easy_trade_or_the_vendor_name_and_never_stops_the_stock_read(configured):
    from app.dashboards.inventory import vendor_city

    names = {"371": "Jaipur"}
    assert vendor_city("FLO (JAIPUR)", "371", names) == "Jaipur"
    assert vendor_city("PSYNA TEX (SURAT)-MSME-012", "999", names) == "Not set"        # the city column only, never the vendor's name
    assert vendor_city("NAVYA (MSME) TEXTILES", "", {}) == "Not set"
    client = FakeClient()
    client.no_cities = True                                                            # the city table refused
    feed = InventoryFeed(shared=None, client_factory=lambda: client, snapshot_file="")
    raw = feed.fetch()
    assert any(raw["designs"]) and raw["cities"] == ""                                 # the stock still came in


def test_a_failed_read_makes_every_server_wait_before_trying_again(configured):
    fake = FakeUpstash()
    bad = FakeClient(fail=True)
    a = InventoryFeed(shared=SharedCache("https://u.example", "t", session=fake), client_factory=lambda: bad, snapshot_file="")
    a.get()
    tried = bad.queries
    assert tried > 0
    good = FakeClient()
    b = InventoryFeed(shared=SharedCache("https://u.example", "t", session=fake), client_factory=lambda: good, snapshot_file="")
    b.get()
    assert good.queries == 0          # another server does not read Easy Trade again straight away
