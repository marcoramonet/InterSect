from app.indicator_info import INDICATOR_INFO, info_for


def test_all_symbols_have_info():
    assert len(INDICATOR_INFO) == 11
    assert all(v["industry"] and v["description"] for v in INDICATOR_INFO.values())


def test_fallback():
    assert info_for("ZZZ")["industry"] == "N/D"
