"""Dispatch tracker and parcel inward log: counts follow the team's own Dashbord tab; bad rows are noticed, not dropped silently."""
from app.dashboards import logistics as lg

TODAY = "2026-12-11"
DATA_HEAD = ["Gate Pass", "VType", "VoucherNo", "Date", "Party", "Transport", "TotQty", "Amount", "BoxQty"]
PP_HEAD = ["Bill Date", "Bill No.", "Client Name", "Transport Name"]


def bill(no, date, party="ALPHA W.S.", transport="DTDC", qty=10, amount=1000, boxes=1):
    return ["1", "SL", no, date, party, transport, str(qty), str(amount), str(boxes)]


def disp(bills, pending_parcel=(), pending_bilty=()):
    return lg.parse_dispatch([DATA_HEAD, *bills], [PP_HEAD, *pending_parcel], [PP_HEAD, *pending_bilty], today=TODAY)


def test_counts_match_the_sheets_dashbord_rules():
    d = disp(
        [bill("FW-1/2627", "10-12-2026"), bill("FW-2/2627", "10-12-2026", transport="FLO WING"), bill("FW-3/2627", "09-12-2026"),
         bill("FW-4/2627", "30-11-2026", transport="AARTI CARGO")],
        pending_parcel=[["10-12-2026", "FW-2/2627", "BETA", "FLO WING"]],
        pending_bilty=[["09-12-2026", "FW-3/2627", "ALPHA", "DTDC"], ["10-12-2026", "FW-2/2627", "BETA", "FLO WING"]],
    )
    out = lg.dispatch_dashboard(d, today=TODAY)
    k = {x["id"]: x["value"] for x in out["mgmt"]["kpis"]}
    assert out["month"] == "2026-12"
    assert (k["created"], k["dispatched"], k["pending_dispatch"]) == (3, 2, 1)
    assert k["bilty_received"] == 1 and k["pending_bilty"] == 1        # 2 non-FLO-WING bills in Dec, 1 pending; FLO WING never counts
    nov = lg.dispatch_dashboard(d, today=TODAY, month="2026-11")
    assert {x["id"]: x["value"] for x in nov["mgmt"]["kpis"]}["created"] == 1
    assert {x["id"]: x["value"] for x in lg.dispatch_dashboard(d, today=TODAY, month="all")["mgmt"]["kpis"]}["created"] == 4


def test_a_bill_repeated_on_the_data_sheet_counts_once_and_is_noticed():
    d = disp([bill("FW-1/2627", "10-12-2026"), bill("FW-1/2627", "10-12-2026")])
    assert len(d["bills"]) == 1
    assert any("appear twice" in n["text"] for n in d["issues"])


CONTACTS = {"ALPHA W.S.": "9876543210"}


def test_open_lists_group_by_transporter_oldest_first_with_phone_and_age_bands():
    d = disp([bill("FW-1/2627", "01-12-2026", party="ALPHA W.S.", transport="DTDC", qty=4, amount=5000), bill("FW-9/2627", "01-12-2026", transport="DTDC")],
             pending_parcel=[["01-12-2026", "FW-9/2627", "X", "DTDC"], ["10-12-2026", "FW-10/2627", "Y", "DTDC"], ["01-12-2026", "FW-8/2627", "Cancel", "DTDC", "CANCEL"]],
             pending_bilty=[["20-11-2026", "FW-7/2627", "Y", "AARTI CARGO"], ["09-12-2026", "FW-1/2627", "ALPHA W.S.", "DTDC"], ["10-12-2026", "FW-2/2627", "OWN", "FLO WING"]])
    out = lg.dispatch_dashboard(d, today=TODAY, contacts=CONTACTS)["ops"]
    assert out["dispatch"]["total"] == 2 and out["dispatch"]["cancelled"] == 1             # the cancelled bill is not chased
    assert {b["key"]: b["count"] for b in out["dispatch"]["bands"]} == {"d0": 0, "d1": 1, "d2": 1}
    bil = out["bilty"]
    assert bil["total"] == 2 and bil["own_left_out"] == 1                                 # FLO WING has no bilty
    assert [g["name"] for g in bil["groups"]] == ["AARTI CARGO", "DTDC"]                  # the transporter with the oldest bill first
    assert bil["groups"][0]["items"][0]["days"] == 21 and bil["groups"][0]["items"][0]["band"] == "16+"
    dtdc = bil["groups"][1]
    assert dtdc["phone"] == "" and dtdc["items"][0]["phone"] == "9876543210" and dtdc["items"][0]["amount"] == 5000     # the number belongs to the client, not the transporter and "4 pcs" in dtdc["items"][0]["detail"]
    assert {b["key"]: b["count"] for b in bil["bands"]}["16+"] == 1


def test_dispatch_speed_counts_days_between_billing_and_dispatch():
    d = lg.parse_dispatch([DATA_HEAD, bill("FW-1/2627", "09-12-2026"), bill("FW-2/2627", "09-12-2026"), bill("FW-3/2627", "08-12-2026")],
                          [PP_HEAD], [PP_HEAD], today=TODAY,
                          dispatched_grid=[["DISPATCH BILLTY"], ["Bill No", "Dispatch Date"], ["FW-1/2627", "09/12/2026"], ["FW-2/2627", "10/12/2026"], ["FW-3/2627", "10/12/2026"]])
    sp = lg.dispatch_dashboard(d, today=TODAY)["ops"]["speed"]
    assert sp["n"] == 3 and sp["same_day"] == 33.3 and sp["next_day"] == 33.3 and sp["slow"] == 33.3 and sp["avg_days"] == 1.0


def test_dates_may_arrive_as_sheet_serials():
    # 46366 = 10 Dec 2026
    d = disp([bill("FW-1/2627", 46366)])
    assert d["bills"]["date"].iloc[0].strftime("%Y-%m-%d") == "2026-12-10"


def test_missing_headings_give_a_notice_not_a_crash():
    d = lg.parse_dispatch([["nothing"]], [], [], today=TODAY)
    assert lg.dispatch_dashboard(d, today=TODAY)["notices"]


PARCEL_HEAD = ["Timestamp", "SENDER NAME", "SENDER STATION", "RECEIVE LOCATION", "BILTY NO", "TRANSPORT NAME", "NO OF PARCEL", "", "", "TYPE OF PARCEL", "RECIEVED IN"]


def parcel(ts, sender="Ashmita ", station="Jaipur", transport="Sky king", n="2", kind="Purchase", recv=""):
    return [ts, sender, station, "FW 22 Godam", "123", transport, n, "", "", kind, recv]


def test_parcel_timestamps_are_month_first_and_counts_are_cleaned():
    d = lg.parse_parcels([PARCEL_HEAD, parcel("12/11/2026 10:01:44"), parcel("12/10/2026 09:00:00", n="1023", kind="Goods Return"),
                          parcel("7/1/2026", kind="Goods Return", recv="GR DEPARTMENT"), parcel(46376.5)])
    lines = d["lines"]
    assert sorted(lines["time"].dt.strftime("%Y-%m-%d")) == ["2026-07-01", "2026-12-10", "2026-12-11", "2026-12-20"]
    assert int(lines.loc[lines["time"].dt.day == 10, "parcels"].iloc[0]) == 1     # 1023 is a typed number, counted as one parcel
    assert any("over 100" in n["text"] for n in d["issues"])


def test_parcel_dashboard_goods_returns_waiting_for_gr():
    d = lg.parse_parcels([PARCEL_HEAD, parcel("12/11/2026 10:00:00", sender="Alpha", kind="Goods Return"), parcel("12/10/2026 10:00:00", kind="Goods Return", recv="GR DEPARTMENT"),
                          parcel("12/09/2026 10:00:00", sender="Alpha", kind="Goods Return"), parcel("12/09/2026 10:00:00", kind="Purchase", n="3"),
                          parcel("12/11/2026 11:00:00", station="------")])
    out = lg.parcels_dashboard(d, today=TODAY, window="7d")
    k = {x["id"]: x["value"] for x in out["mgmt"]["kpis"]}
    assert k["period"] == 11 and k["goods_return"] == 6 and k["purchase"] == 5
    ops = out["ops"]
    assert ops["total"] == 2 and {b["key"]: b["count"] for b in ops["bands"]} == {"g0": 1, "g2": 1, "g4": 0, "g8": 0}
    assert [g["name"] for g in ops["groups"]] == ["Alpha"] and ops["groups"][0]["oldest"] == 2          # one sender, two parcels waiting
    assert ops["today"]["parcels"] == 4 and ops["today"]["entries"] == 2
    assert out["mgmt"]["stations"][0]["label"] == "Jaipur" and all(s["label"] != "(Not Written)" for s in out["mgmt"]["stations"])
    assert len(out["mgmt"]["trend"]["categories"]) == 7


def test_old_unmarked_returns_are_not_chased_but_counted():
    d = lg.parse_parcels([PARCEL_HEAD, parcel("5/1/2026 10:00:00", kind="Goods Return")])
    ops = lg.parcels_dashboard(d, today=TODAY)["ops"]
    assert ops["total"] == 0 and ops["older"] == 1


def test_parcel_station_spellings_are_merged():
    d = lg.parse_parcels([PARCEL_HEAD, parcel("12/11/2026 10:00:00", station="Ahemdabad"), parcel("12/11/2026 10:05:00", station="AHMEDABAD ")])
    assert set(d["lines"]["station"]) == {"Ahmedabad"}


def test_sender_typed_as_dashes_is_labelled_not_written():
    d = lg.parse_parcels([PARCEL_HEAD, parcel("12/11/2026 10:00:00", sender="-------")])
    assert d["lines"]["sender"].iloc[0] == "(Sender Not Written)"
