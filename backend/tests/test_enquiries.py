import pandas as pd

from app.dashboards import enquiries as e
from app.sources.demo import DemoSheetSource, DEMO_ENQUIRIES_ID

TODAY = pd.Timestamp("2026-11-21")


def _data():
    src = DemoSheetSource(today=TODAY.date())
    grids = [(t, label, src.get_values(DEMO_ENQUIRIES_ID, t)) for t, label in e.TABS]
    return e.parse_enquiries(grids, today=TODAY)


def test_all_three_tabs_are_read_and_status_spellings_fold():
    d = _data()
    assert not d["issues"]
    df = d["enquiries"]
    assert set(df["source"]) == {"Calls", "Logistics group", "Billing group"}
    assert set(df["status_word"]) <= set(e.STATUS_ORDER)
    assert df["solved"].eq(df["status_word"].eq("Solved")).all()


def test_about_is_only_tidied_not_reinterpreted():
    assert e.tidy_about("Parcel  track ") == "Parcel track"
    assert e.tidy_about("PARCEL TRACK") == "Parcel track"
    assert e.tidy_about("") == "(not written)"


def test_home_and_cause_agree():
    d = _data()
    h = e.home_dashboard(d, TODAY)
    assert h["total_open"] == int((~d["enquiries"]["solved"]).sum())
    assert sum(c["open"] for c in h["causes"]) == h["total_open"]
    first = h["causes"][0]
    c = e.cause_dashboard(d, first["key"], TODAY)
    assert c["count"] == first["open"]
    assert e.cause_dashboard(d, "all", TODAY, period="older")["count"] <= h["total_open"]


def test_enquiry_nudge_lists_open_items_of_one_group():
    from app import nudges
    d = _data()
    box = nudges.TestOutbox()
    key = e.home_dashboard(d, TODAY)["causes"][0]["key"]
    p = nudges.preview(box, d, "enquiry", "older", 0, key)
    assert p["to"] == ["Kavita"]
    assert p["count"] == len(e.open_rows(d, key, "older")[0])
    if p["count"]:
        assert "mark each one SOLVED" in p["message"]
        nudges.send(box, d, "enquiry", "older", 0, False, key)
        assert box.rows and "enquiry" in box.rows[0][5]


def test_team_columns_are_read_and_category_wins_over_typed_text():
    head = ["DATE & TIME ", "CLIENT NAME ", "Number ", "ENQUIRY ABOUT ", "REMARK ", "SOLVE/ PENDING", "FOLLOW UP ",
            "Client reply ", "category", ". ASSIGNED ", "BILL NO", " SOLVED DATE"]
    grid = [head,
            ["12/10/2026 10:37:49", "A", "1", "Parcel  track ", "need lr", "Solved ", "", "", "Parcel tracking / LR / GR", "Anjali", "3504/2627", "13/10/2026"],
            ["13/11/2026 11:00:00", "B", "2", "need lr", "", "Pending ", "", "", "Parcel tracking / LR / GR", "", "", ""],
            ["14/11/2026 11:00:00", "C", "3", "gr check", "", "", "", "", "", "", "", ""]]
    d = e.parse_enquiries([("ENQ CALLS", "Calls", grid)], today=TODAY)
    df = d["enquiries"]
    assert not d["issues"]
    assert list(df["assigned"]) == ["Anjali", "", ""] and list(df["bill_no"])[0] == "3504/2627"
    assert df["solved_on_dt"].iloc[0] == pd.Timestamp("2026-10-13")
    assert list(df["group_label"]) == ["Parcel tracking / LR / GR"] * 2 + ["Not categorised yet"]     # only the sheet's own categories; nothing guessed
    h = e.home_dashboard(d, TODAY)
    assert {c["label"]: c["open"] for c in h["causes"]} == {"Parcel tracking / LR / GR": 1, "Not categorised yet": 1}
    assert h["auto_categorised"] == 1


def test_tile_lists_match_the_tile_numbers():
    d = _data()
    h = e.home_dashboard(d, TODAY)
    n = {k["id"]: k["value"] for k in h["kpis"]}
    assert e.cause_dashboard(d, "v-today", TODAY)["count"] == n["today"]
    assert e.cause_dashboard(d, "all", TODAY)["count"] == n["open"]
    assert e.cause_dashboard(d, "v-old", TODAY)["count"] == n["old"]
    assert e.cause_dashboard(d, "v-notpicked", TODAY)["count"] == n["notpicked"]


def test_performance_cards_match_their_lists():
    d = _data()
    for period in ("today", "week", "month"):
        p = e.performance_dashboard(d, period, TODAY)
        tags = p["list"]["tags"]
        assert len(tags) == len(p["list"]["rows"])
        count = lambda tag: sum(tag in t for t in tags)
        c = {x["id"]: x for x in p["cards"]}
        assert count("received") == c["received"]["value"]
        assert count("unsolved") == c["solved"]["left"] == c["solved"]["of"] - c["solved"]["value"]
        assert count("nopick") == c["picked"]["left"]
        assert count("open") == c["open"]["value"] == int((~d["enquiries"]["solved"]).sum())
        assert count("nofollow") == c["follow"]["left"]
        assert count("old") == c["old"]["value"]
        assert c["follow"]["value"] + c["follow"]["left"] == c["follow"]["of"] == c["open"]["value"]
    # the cards that can be sent to the team name a group the nudge understands
    for x in p["cards"]:
        if x.get("group"):
            assert e.open_rows(d, x["group"])[0].shape[0] == next(t for t in p["cards"] if t["id"] == x["id"])["value"] or x["id"] == "follow"


def test_performance_sheet_tab_lines_add_up_and_today_action():
    d = _data()
    p = e.performance_dashboard(d, "month", TODAY)
    cols = [c["key"] for c in p["tabs"]["columns"]]
    open_now = sum(r[cols.index("Open now")] for r in p["tabs"]["rows"])
    assert open_now == int((~d["enquiries"]["solved"]).sum())
    assert sum(r[1] for r in p["topics"]["rows"]) == open_now
    (a,) = e.enquiry_actions(d, TODAY)
    assert a["stage"] == "Enquiries" and a["who"] == "Customer care"
