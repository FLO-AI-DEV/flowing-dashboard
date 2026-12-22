"""Payment follow-up rules on rows laid out like the real 'New po sheet' (headings copied; clients invented)."""
import pandas as pd

from app.dashboards import payments as pm

HEAD = ["Column 1", "Column 2", "Column 3", "CONTACT NO", "AMOUNT", "Column 6", "PO SEND", "PAYMENT STATUS",
        "Column 9", "Column 10", "FOLLOW UP -2", "FOLLOW UP -3", "FOLLOW UP -4", "FOLLOW UP -5", "FOLLOW UP -6",
        "Column - 7", "Column 8", "Column 9", "Column 18", "Column 20"]
TODAY = "2026-11-20 15:00"


def row(ts, client, so, amount, sp, status, owner, *notes, owner2=None):
    r = [ts, client, so, "9999999999", str(amount), sp, "YES", status, owner, *notes]
    r += [""] * (19 - len(r))
    return r + [owner2 or owner]


BULK = [row(f"0{1 + i % 8}/11/2026 10:00:00", f"Bulk client {i}", f"FWSO-09{i:03d}/2627", 1000, "PIYUSH", "RECIEVED",
            "KIRAN", "Out of town .  —  13/11/2026 11:35:42 AM") for i in range(12)]


def parse(*rows):
    return pm.parse_payments([HEAD, *rows], today=TODAY)


def test_states_staleness_and_bulk_paste():
    d = parse(
        row("10/11/2026 10:00:00", "Alpha", "FWSO-1/2627", 50000, "PIYUSH", "", "KIRAN",
            "call not pickup  —  12/11/2026 11:00:00 AM", "msg drop  —  14/11/2026 02:00:00 PM",
            "Out of town .  —  13/11/2026 11:35:42 AM"),
        row("18/11/2026 10:00:00", "Beta", "FWSO-2/2627", 20000, "SAMEER", "", "LOKESH",
            "karenge payment  —  19/11/2026 04:00:00 PM"),
        row("05/11/2026 10:00:00", "Gamma", "FWSO-3/2627", 30000, "LUV", "RECIEVED", "SURYANSH",
            "payment done  —  07/11/2026 01:00:00 PM"),
        row("05/11/2026 10:00:00", "Delta", "FWSO-4/2627", 9000, "LUV", "CANCEL", "SURYANSH", "cancel  —  06/11/2026 10:00:00 AM"),
        row("15/11/2026 10:00:00", "Never called", "FWSO-5/2627", 7000, "PREETI", "", "KIRAN"),
        *BULK,
    )
    o = d["orders"].set_index("client")
    assert o.loc["Alpha", ["state", "follow_ups", "days_since_touch", "stale"]].tolist() == ["pending", 2, 6, True]
    assert o.loc["Beta", ["stale", "days_since_touch"]].tolist() == [True, 1]    # days 1-7: a call every day
    assert o.loc["Gamma", ["state", "collect_days"]].tolist() == ["received", 2]
    assert o.loc["Delta", "state"] == "cancelled"
    assert o.loc["Never called", ["stale", "follow_ups", "days_since_touch"]].tolist() == [True, 0, 5]
    assert "pasted onto many rows" in d["issues"][0]["text"]


def test_duplicate_so_latest_wins_and_old_year_dropped():
    d = parse(
        row("29/10/2026 10:00:00", "Dup", "FWSO-7/2627", 8825, "SAMEER", "", "KIRAN"),
        row("30/10/2026 10:21:07", "Dup", "FWSO-7/2627 ", 8825, "SAMEER", "RECIEVED", "KIRAN"),
        row("02/12/2025 10:01:29", "Last year", "SO-5355/25-26", 30203, "SAMEER", "", "KIRAN"),
    )
    o = d["orders"]
    assert o["client"].tolist() == ["Dup"] and o["state"].iloc[0] == "received"


def test_paid_note_but_status_blank_is_a_sheet_fix_not_a_follow_up_miss():
    d = parse(row("05/11/2026 10:00:00", "Paid", "FWSO-8/2627", 9660, "PIYUSH", "", "SURYANSH",
                  "payment done  —  10/11/2026 01:00:00 PM"))
    o = d["orders"].iloc[0]
    assert (o["state"], o["status_not_updated"], o["stale"]) == ("pending", True, False)
    a = pm.needs_action(d)[0]
    assert a["who"] == "Suryansh" and "not marked RECIEVED" in a["what"] and a["tone"] == "warn"


def test_dashboard_and_alerts():
    d = parse(
        row("10/11/2026 10:00:00", "Alpha", "FWSO-1/2627", 150000, "PIYUSH", "", "KIRAN",
            "call not pickup  —  12/11/2026 11:00:00 AM"),
        row("19/11/2026 10:00:00", "Beta", "FWSO-2/2627", 20000, "SAMEER", "", "LOKESH",
            "karenge payment  —  20/11/2026 11:00:00 AM"),
        row("01/11/2026 10:00:00", "Gamma", "FWSO-3/2627", 30000, "LUV", "RECIEVED", "LOKESH",
            "payment done  —  03/11/2026 01:00:00 PM"),
    )
    h = pm.payments_dashboard(d, {}, today=TODAY)
    k = {x["id"]: x for x in h["kpis"]}
    assert k["pending"]["value"] == 170000 and k["stale"]["value"] == 1 and k["collected"]["value"] == 30000
    cols = [c["label"] for c in h["members"]["columns"]]
    mem = {r[0]: dict(zip(cols, r)) for r in h["members"]["rows"]}
    assert mem["Lokesh"]["Followed up today"] == 1 and mem["Kiran"]["Not followed up"] == 1
    assert h["pending"]["rows"][0][0] == "Alpha" and h["pending"]["states"][0] == "late"
    msg = pm.alerts(d)[0]
    assert msg["to"] == "Kiran" and "Alpha (₹1.5 L, 8d)" in msg["text"]


def test_note_parsing():
    t, ts = pm.parse_note("call not pickup / msg drop   —  17/11/2026 04:42:12 PM")
    assert t == "call not pickup / msg drop" and ts == pd.Timestamp("2026-11-17 16:42:12")
    assert pm.parse_note("client cancel ke liye bol rahe hai")[1] is pd.NaT
    assert pm.parse_note("") is None


# ------------------------------------------------------------------------------ PO follow-up (clock, views, window)
def row2(ts, client, so, amount, sp, status, owner, *notes, po_send="YES"):
    r = row(ts, client, so, amount, sp, status, owner, *notes)
    r[6] = po_send
    return r


def test_clock_starts_at_order_date_and_buckets():
    d = parse(
        # order 15 Nov, PO shared 17 Nov -> the clock still starts on the order date: day 5 on 20 Nov
        row2("15/11/2026 10:00:00", "Late share", "FWSO-11/2627", 10000, "PIYUSH", "", "KIRAN",
             "po shared  —  17/11/2026 11:00:00 AM"),
        row2("13/11/2026 10:00:00", "Due soon", "FWSO-12/2627", 20000, "PIYUSH", "", "KIRAN"),
        row2("11/11/2026 10:00:00", "Overdue", "FWSO-13/2627", 30000, "SAMEER", "", "LOKESH"),
        row2("05/11/2026 10:00:00", "Past limit", "FWSO-14/2627", 40000, "SAMEER", "", "LOKESH"),
        row2("20/11/2026 10:00:00", "Not sent", "FWSO-15/2627", 5000, "LUV", "", "KIRAN", po_send=""),
    )
    o = d["orders"].set_index("client")
    assert o["days_out"].to_dict() == {"Late share": 5, "Due soon": 7, "Overdue": 9, "Past limit": 15, "Not sent": 0}
    assert o["bucket"].to_dict() == {"Late share": "due_soon", "Due soon": "due_soon", "Overdue": "overdue",
                                     "Past limit": "past_limit", "Not sent": "on_track"}


def test_person_view_today_list_and_overview():
    d = parse(
        row2("05/11/2026 10:00:00", "Past limit", "FWSO-14/2627", 40000, "SAMEER", "", "KIRAN"),
        row2("13/11/2026 10:00:00", "Done today", "FWSO-12/2627", 20000, "SAMEER", "", "KIRAN",
             "msg drop  —  20/11/2026 09:00:00 AM"),
        row2("13/11/2026 10:00:00", "Paid", "FWSO-16/2627", 8000, "PIYUSH", "RECIEVED", "KIRAN",
             "payment done  —  20/11/2026 09:30:00 AM"),
    )
    d["window"] = {"key": "60d", "label": "Last 60 days"}
    p = pm.person_dashboard(d, "crm", "kiran", today=pd.Timestamp(TODAY))
    assert p["todo"] == 1 and p["count"] == 2
    assert p["table"]["rows"][0][0] == "Past limit" and "confirm the cancel" in p["table"]["rows"][0][[c["key"] for c in p["table"]["columns"]].index("What to do")]
    assert p["table"]["done"] == [False, True]
    o = pm.po_overview(d, today=pd.Timestamp(TODAY))
    kp = {k["id"]: k["value"] for k in o["kpis"]}
    assert kp["open"] == 2 and kp["past"] == 1 and kp["paid_today"] == 1
    sp = {r[0]: r for r in o["sales"]["rows"]}
    assert sp["Sameer"][2] == 2 and sp["Piyush"][2] == 0


def test_nudge_rows_scopes():
    d = parse(row2("05/11/2026 10:00:00", "Past limit", "FWSO-14/2627", 40000, "SAMEER", "", "KIRAN"),
              row2("14/11/2026 10:00:00", "Soon", "FWSO-12/2627", 20000, "SAMEER", "", "KIRAN"))
    assert pm.nudge_rows(d, "sp:Sameer", "overdue")["client"].tolist() == ["Past limit"]
    assert pm.nudge_rows(d, "crm:kiran", "due")["client"].tolist() == ["Soon"]
    assert len(pm.nudge_rows(d, "crm:Kiran", "all")) == 2


def test_duplicate_so_is_reported_and_counted_once():
    d = parse(
        row2("10/11/2026 10:00:00", "Alpha", "FWSO-77/2627", 10000, "PIYUSH", "", "KIRAN"),
        row2("11/11/2026 10:00:00", "Alpha", "FWSO-77/2627", 10000, "PIYUSH", "", "KIRAN"),
        row2("12/11/2026 10:00:00", "Beta", "FWSO-78/2627", 5000, "PIYUSH", "", "KIRAN"),
    )
    assert len(d["orders"]) == 2
    assert any("1 SO number(s) appear on more than one row" in n["text"] and "FWSO-77/2627" in n["text"] for n in d["issues"])


def test_calls_promised_date_and_part_payment_columns_are_optional_and_used():
    import pandas as pd
    from app.dashboards import payments as pays
    t = pd.Timestamp("2026-11-24")
    hdr = ["COLUMN 1", "COLUMN 2", "COLUMN 3", "AMOUNT", "COLUMN 6", "PO SEND", "PAYMENT STATUS", "COLUMN 9",
           "n1", "n2", "COLUMN 20", "PROMISED DATE", "PART PAYMENT RECEIVED"]
    def row(so, promised="", part=""):
        return ["10/11/2026", "Client " + so, so, 100000, "Piyush", "YES", "", "Kiran",
                "po shared  —  10/11/2026 10:00:00 AM", "called, will pay  —  12/11/2026 12:00:00 PM", "", promised, part]
    grid = [hdr, row("FWSO-1"), row("FWSO-2", promised="30/11/2026"), row("FWSO-3", promised="20/11/2026"), row("FWSO-4", part="40000")]
    d = pays.parse_payments(grid, today=t)["orders"].set_index("so")
    assert d.loc["FWSO-1", "calls"] == 1
    assert d.loc["FWSO-1", "todo"] and not d.loc["FWSO-2", "todo"]       # promise still ahead: wait
    assert d.loc["FWSO-3", "promise_broken"] and d.loc["FWSO-3", "todo"]
    assert d.loc["FWSO-4", "held"] and d.loc["FWSO-4", "part_paid_n"] == 40000


def test_person_report_numbers_agree_with_overview():
    d = parse(
        row2("05/11/2026 10:00:00", "Past limit", "FWSO-14/2627", 40000, "SAMEER", "", "KIRAN"),
        row2("11/11/2026 10:00:00", "Overdue", "FWSO-13/2627", 30000, "SAMEER", "", "LOKESH"),
        row2("13/11/2026 10:00:00", "Paid", "FWSO-16/2627", 30000, "SAMEER", "RECIEVED", "KIRAN",
             "payment done  —  20/11/2026 09:30:00 AM"),
    )
    r = pm.person_report(d, "sp", "sameer", today=pd.Timestamp(TODAY))
    assert r["open"] == {"count": 2, "amount": 70000.0}
    assert r["late"]["count"] == 2 and r["paid_pct"] == 30
    assert [a["label"] for a in r["ages"]] == ["0–4 days", "5–7 days", "8–10 days", "11+ days"]
    assert sum(a["count"] for a in r["ages"]) == r["open"]["count"]
    assert r["worst"][0]["client"] == "Past limit" and {x["name"] for x in r["split"]} == {"Kiran", "Lokesh"}


def test_daily_follow_up_discipline_missed_days_and_escalation():
    # made Mon 9 Nov; today Fri 20 Nov (day 11). Calls on 10, 11, 13 Nov only. Days 1-7 = 10..16 Nov minus Sun 15th.
    d = parse(row("09/11/2026 10:00:00", "Skipper", "FWSO-31/2627", 50000, "PIYUSH", "", "KIRAN",
                  "call not pickup  —  10/11/2026 11:00:00 AM", "msg drop  —  11/11/2026 11:00:00 AM",
                  "asked time  —  13/11/2026 11:00:00 AM"))
    o = d["orders"].iloc[0]
    assert (o["days_out"], o["fu_expected"], o["fu_done"], o["fu_missed"]) == (11, 6, 3, 3)
    assert o["esc"] == "L3" and o["fu_next"] == 4 and o["stale"]        # after day 7: every other day, 7 days silent


def test_escalation_levels_and_timer():
    d = parse(row("16/11/2026 10:00:00", "A", "FWSO-41/2627", 1000, "P", "", "KIRAN"),
              row("12/11/2026 10:00:00", "B", "FWSO-42/2627", 1000, "P", "", "KIRAN"),
              row("08/11/2026 10:00:00", "C", "FWSO-43/2627", 1000, "P", "", "KIRAN"))
    o = d["orders"].set_index("client")
    assert o["esc"].to_dict() == {"A": "", "B": "L2", "C": "L3"}
    assert o.loc["B", "due_in"] == -1 and o.loc["A", "due_in"] == 3 and o.loc["C", "limit_in"] == -2


def test_promise_read_from_note_text():
    ts = pd.Timestamp("2026-11-18 11:00")
    assert pm.promise_in_note("kal payment karenge", ts) == pd.Timestamp("2026-11-19")
    assert pm.promise_in_note("parso", ts) == pd.Timestamp("2026-11-20")
    assert pm.promise_in_note("aaj kal me", ts) == pd.Timestamp("2026-11-19")
    assert pm.promise_in_note("25/11 tak", ts) == pd.Timestamp("2026-11-25")
    assert pm.promise_in_note("call not pickup", ts) is pd.NaT
    d = parse(row("10/11/2026 10:00:00", "Promise", "FWSO-51/2627", 9000, "P", "", "KIRAN",
                  "kal payment karenge  —  19/11/2026 11:00:00 AM"))
    o = d["orders"].iloc[0]
    assert o["promise_from_note"] and o["promise_kept_wait"] and not o["todo"]     # promised 20 Nov = today: wait


def test_po_share_note_is_not_a_follow_up():
    d = parse(row("18/11/2026 10:00:00", "Shared", "FWSO-61/2627", 4000, "P", "", "KIRAN",
                  "po shared  —  18/11/2026 12:00:00 PM"))
    o = d["orders"].iloc[0]
    assert o["calls"] == 0 and o["fu_done"] == 0 and o["follow_ups"] == 1


def test_po_not_sent_box_filters_like_an_age_box():
    from tests.test_payments import row2
    d = parse(row2("15/11/2026 10:00:00", "Unsent", "FWSO-71/2627", 10000, "PIYUSH", "", "KIRAN", po_send=""),
              row2("15/11/2026 10:00:00", "Sent", "FWSO-72/2627", 20000, "PIYUSH", "", "KIRAN", po_send="YES"))
    d["window"] = {"key": "60d", "label": "x"}
    o = pm.po_overview(d, today=TODAY)
    box = {b["key"]: b for b in o["buckets"]}["not_sent"]
    assert (box["count"], box["amount"]) == (1, 10000.0)
    rows = pm.person_rows(d, "crm", "Kiran", bucket="not_sent")
    assert rows["client"].tolist() == ["Unsent"] and rows["days_out"].iloc[0] == 5     # timer from the day the PO was made
    assert pm.nudge_rows(d, "crm:Kiran", "b:not_sent")["client"].tolist() == ["Unsent"]


# ---------------------------------------------------------------------------------------------- PO log dates
def test_po_log_dates_mix_month_first_and_day_first_rows():
    """Real rows of the PO mirror (Dec 2026): form rows arrive month-first, CRM-typed rows day-first, in one column."""
    from app.core import parse_log_dates
    col = ["12/7/2026 10:29:44", "12/8/2026 18:57:46", "12/10/2026 10:25:38",         # month-first: 7, 8 and 10 Dec
           "24/11/2026 17:36:50", "01/12/2026 10:49:20", "08/12/2026 11:23:24",        # day-first: 24 Nov, 1 Dec, 8 Dec
           "10/29/2026 10:21:07", "", "45000"]
    got = parse_log_dates(pd.Series(col), today="2026-12-10")
    want = ["2026-12-07", "2026-12-08", "2026-12-10", "2026-11-24", "2026-12-01", "2026-12-08", "2026-10-29"]
    assert [d.strftime("%Y-%m-%d") for d in got[:7]] == want
    assert pd.isna(got[7])


def test_po_log_dates_never_land_in_the_future_and_follow_the_row_above():
    from app.core import parse_log_dates
    # 11/12 could be 11 Dec or 12 Nov; 11 Dec is after today (10 Dec), so it is 12 Nov
    got = parse_log_dates(pd.Series(["12/10/2026 09:00:00", "11/12/2026 09:00:00"]), today="2026-12-10")
    assert got[0] == pd.Timestamp("2026-12-10") and got[1] == pd.Timestamp("2026-11-12")
    # with both readings possible, the row above decides: 4/5 after 3 May is 4 May, not 5 Apr
    got = parse_log_dates(pd.Series(["5/3/2026 09:00:00", "4/5/2026 09:00:00"]), today="2026-12-10")
    assert got[0] == pd.Timestamp("2026-05-03") and got[1] == pd.Timestamp("2026-05-04")


def test_mirror_header_reads_the_timestamp_column_not_the_first_note_column():
    """The PO mirror's heading row (Dec 2026): 'Timestamp' over the order date, 'Column 1' over the first follow-up note.
    'Column 1' used to win, so every order lost its date and the page showed no waiting times."""
    head = ["Timestamp", "PARTY NAME", "PO NO.", "CONTACT NO", "AMOUNT", "SALES PERSON ", "PO SEND", "STATUS", "ASSINGED TO",
            "Column 1", "FOLLOW UP -1", "FOLLOW UP -3", "FOLLOW UP -4", "Column 14", "FOLLOW UP -6", "FOLLOW UP - 7",
            "FOLLOW UP- 8", "FOLLOW UP- 9", "FOLLOW UP- 10", "Column 20"]
    row = ["12/8/2026 18:57:46", "SAMPURNA (KOLKATA) W.S.", "FWSO-08725/2627", "9330700423", "201459", "PIYUSH", "YES", "",
           "KIRAN", "po share msg drop  —  09/12/2026 12:00:56 PM"]
    d = pm.parse_payments([head, row + [""] * (20 - len(row))], tab="PO LOG", today="2026-12-10")
    o = d["orders"].iloc[0]
    assert o["created"] == pd.Timestamp("2026-12-08")        # 8 Dec (month-first), not the note and not 12 Aug
    assert o["owner"] == "Kiran" and o["days_pending"] == 2


def test_not_received_in_a_note_does_not_mean_paid():
    """"msg drop call not received" is a missed call, not a payment: it must not flag the PO as paid."""
    assert not pm.says_paid("msg drop call not received")
    assert not pm.says_paid("csll not received")
    assert not pm.says_paid("payment not done yet")
    assert pm.says_paid("payment done") and pm.says_paid("PAID") and pm.says_paid("amount received")


# ------------------------------------------------------------------------------ the new CRM sheet: PO_Master + Call_Log
PM_HEAD = ["PO Date", "SO No", "Party Name", "Contact No", "Sales Person", "PO Amount", "Assigned To", "Status", "Received Amount",
           "Credit Amount", "Pending Amount", "Payment Date"]
CL_HEAD = ["Timestamp", "Call Date", "CRM Member", "SO No", "Party Name", "Action", "Remarks"]


def crm(master, calls, old=None):
    grid = pm.crm_grid([PM_HEAD, *master], [CL_HEAD, *calls], old)
    return pm.parse_payments(grid, tab="PO_Master", today=TODAY)["orders"].set_index("so")


def test_crm_sheet_pending_received_and_calls():
    o = crm(
        [["2026-11-15", "FWSO-1/2627", "Alpha", "9.83106E+19", "LUV", "₹50,000", "KIRAN", "Pending", "₹0", "", "₹50,000", ""],
         ["2026-11-10", "FWSO-2/2627", "Beta", "9000000001", "PIYUSH", "₹20,000", "NIKHIL", "Received", "₹20,000", "", "₹0", "2026-11-12"],
         ["2026-11-18", "FWSO-3/2627", "Gamma", "9000000002", "SAMEER", "₹9,000", "KIRAN", "Pending", "₹3,000", "", "₹6,000", ""]],
        [["18/11/2026 11:00:00", "18/11/2026", "KIRAN", "FWSO-1/2627", "Alpha", "Not Answered", "call not received "],
         ["2026-11-19 10:00:00", "2026-11-19", "KIRAN", "FWSO-1/2627", "Alpha", "Call Done", "done "],
         ["19/11/2026 10:03:00", "19/11/2026", "KIRAN", "FWSO-1/2627", "Alpha", "Call Done", "done "]])        # double entry
    a = o.loc["FWSO-1/2627"]
    assert a["state"] == "pending" and a["follow_ups"] == 2           # the double entry counts once; both date styles read
    assert a["last_touch"] == pd.Timestamp("2026-11-19 10:00") and not a["status_not_updated"]   # "Call Done / done" is not payment
    assert a["contact"] == ""                                          # 9.83E+19 is a broken number, not a contact
    b = o.loc["FWSO-2/2627"]
    assert b["state"] == "received" and b["paid_at"].normalize() == pd.Timestamp("2026-11-12")
    c = o.loc["FWSO-3/2627"]
    assert c["state"] == "pending" and c["held"]                       # part paid: hold, do not chase to cancel


def test_crm_sheet_keeps_calls_made_before_call_log_began():
    old = [HEAD, row("10/11/2026 10:00:00", "Alpha", "FWSO-1/2627", 50000, "LUV", "", "KIRAN",
                     "msg drop  —  12/11/2026 11:00:00 AM", "call not pickup  —  13/11/2026 11:00:00 AM")]
    o = crm([["2026-11-10", "FWSO-1/2627", "Alpha", "9000000001", "LUV", "₹50,000", "KIRAN", "Pending", "₹0", "", "₹50,000", ""]],
            [["18/11/2026 11:00:00", "18/11/2026", "KIRAN", "FWSO-1/2627", "Alpha", "WhatsApp Sent", "kal karenge"]], old)
    a = o.loc["FWSO-1/2627"]
    assert a["follow_ups"] == 3 and a["last_touch"] == pd.Timestamp("2026-11-18 11:00")


def test_crm_sheet_dates_are_day_first_and_many_payments_on_one_day_are_not_a_bulk_paste():
    master = [[f"05/11/2026", f"FWSO-{n}/2627", f"Client {n}", "9000000001", "LUV", "₹1,000", "KIRAN", "Received", "₹1,000", "", "₹0", "2026-11-12"]
              for n in range(1, 15)]
    master.append(["12/11/2026", "FWSO-99/2627", "Late", "9000000002", "LUV", "₹1,000", "KIRAN", "Pending", "₹0", "", "₹1,000", ""])
    o = crm(master, [])
    assert o.loc["FWSO-1/2627", "created"] == pd.Timestamp("2026-11-05")       # 5 Nov, not 11 May
    assert o.loc["FWSO-99/2627", "created"] == pd.Timestamp("2026-11-12")      # 12 Nov, not 11 Dec
    assert o["paid_at"].notna().sum() == 14                                    # all 14 payments kept: none thrown out as a bulk paste


def test_calls_today_counts_calls_by_the_member_who_made_them():
    calls = [["22/12/2026 10:00:00", "22/12/2026", "KIRAN", "FWSO-1/2627", "A", "Call Done", "kal karenge"],
             ["22/12/2026 10:02:00", "22/12/2026", "KIRAN", "FWSO-2/2627", "B", "Not Answered", ""],
             ["22/12/2026 10:03:00", "22/12/2026", "KIRAN", "FWSO-2/2627", "B", "Not Answered", ""],     # double entry
             ["2026-12-22 11:00:00", "2026-12-22", "NIKHIL", "FWSO-1/2627", "A", "WhatsApp Sent", ""],
             ["21/12/2026 16:00:00", "21/12/2026", "NIKHIL", "FWSO-3/2627", "C", "Call Done", ""]]        # yesterday
    out = pm.calls_today({"calls": pm.crm_calls([CL_HEAD, *calls])}, today="2026-12-22 15:00")
    assert out["total"] == 3 and out["orders"] == 2
    kiran = next(p for p in out["people"] if p["name"] == "Kiran")
    assert kiran["calls"] == 2 and kiran["CALLDONE"] == 1 and kiran["NOTANSWERED"] == 1
    assert next(p for p in out["people"] if p["name"] == "Nikhil")["WHATSAPPSENT"] == 1
    assert pm.calls_today({}, today="2026-12-22") is None             # the old form log has no per-call data


def test_last_call_status_shows_the_outcome_and_who_called():
    master = [["2026-11-15", "FWSO-1/2627", "Alpha", "9000000001", "LUV", "₹50,000", "KIRAN", "Pending", "₹0", "", "₹50,000", ""],
              ["2026-11-16", "FWSO-2/2627", "Beta", "9000000002", "LUV", "₹9,000", "KIRAN", "Pending", "₹0", "", "₹9,000", ""]]
    calls = [["18/11/2026 11:00:00", "18/11/2026", "KIRAN", "FWSO-1/2627", "Alpha", "Not Answered", ""],
             ["19/11/2026 10:00:00", "19/11/2026", "NIKHIL", "FWSO-1/2627", "Alpha", "Call Done", "kal karenge"]]
    data = pm.parse_payments(pm.crm_grid([PM_HEAD, *master], [CL_HEAD, *calls]), tab="PO_Master", today=TODAY)
    data["calls"] = pm.crm_calls([CL_HEAD, *calls])
    pm.attach_call_status(data)
    o = data["orders"].set_index("so")
    assert o.loc["FWSO-1/2627", "last_note"] == "Call Done · Nikhil: kal karenge"       # the newest call, and who made it
    assert o.loc["FWSO-2/2627", "last_note"] == ""                                       # never called: nothing invented


def test_crm_sheet_read_as_raw_values_dates_arrive_as_serial_numbers():
    """The dashboard reads Google's raw values: PO Date, Payment Date and Call_Log timestamps are serial numbers, phones are numbers."""
    master = [[46372.7387, "FWSO-1/2627", "Alpha", 9000000001, "LUV", 50000, "KIRAN", "Pending", 0, "", 50000, ""],
              [46370.5, "FWSO-2/2627", "Beta", 9.83106e19, "LUV", 20000, "KIRAN", "Received", 20000, "", 0, 46372]]
    calls = [[46377.5, 46377, "KIRAN", "FWSO-1/2627", "Alpha", "Call Done", "kal karenge"]]
    o = crm(master, calls)
    assert o.loc["FWSO-1/2627", "created"] == pd.Timestamp("2026-12-16")              # 46372 = 16 Dec 2026
    assert o.loc["FWSO-1/2627", "last_touch"] == pd.Timestamp("2026-12-21 12:00")      # 46377.5 = 21 Dec, noon
    assert o.loc["FWSO-2/2627", "paid_at"].normalize() == pd.Timestamp("2026-12-16") and o.loc["FWSO-2/2627", "contact"] == ""
    assert pm.calls_today({"calls": pm.crm_calls([CL_HEAD, *calls])}, today="2026-12-21 18:00")["total"] == 1
