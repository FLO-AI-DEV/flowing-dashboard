

def test_filter_boxes_only_offer_what_the_other_boxes_leave():
    import pandas as pd
    from app.dashboards import po_tracker as p
    d = pd.DataFrame({"short": ["A", "B", "C"], "city": ["Jaipur", "Jaipur", "Surat"], "omonth": ["Dec 2026"] * 3,
                      "dmonth": ["Dec 2026"] * 3, "dept": ["x"] * 3, "fabric": ["f"] * 3, "pattern": ["p"] * 3})
    assert p.options(d, {"city": ["Jaipur"]})["vendor"] == ["A", "B"]
    assert p.options(d, {"city": ["Jaipur"]})["city"] == ["Jaipur", "Surat"]      # its own choice never hides the other cities
    assert p.options(d, {"vendor": ["C"]})["city"] == ["Surat"]
    assert p.options(d, {"vendor": ["C"]})["vendor"] == ["A", "B", "C"]
    assert p.options(d, {"vendor": ["A"], "city": ["Surat"]})["vendor"] == ["A", "C"]   # a stale choice stays visible so it can be removed
