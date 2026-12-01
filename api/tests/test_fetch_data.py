from datetime import date
from pathlib import Path

import pytest

from api.fetch_data import parse_args, select_specs
from api.providers.base import DataProvider
from api.sources.base import SourceSpec
from api.sources.registry import SourceRegistry


class Dummy(DataProvider):
    name = "dummy"

    def fetch_daily(self, symbols, start, end):
        return []


def make_registry():
    specs = {n: SourceSpec(n, n.upper(), f"db_{n}", Dummy()) for n in ("yfinance", "finnhub", "openbb")}
    return SourceRegistry(specs, "yfinance")


# Defaults: incremental backfill of all sources, CSV export to data/raw.
def test_parse_args_defaults_and_flags():
    a = parse_args([])
    assert (a.full, a.poll, a.export, a.start, a.out) == (False, False, True, None, Path("data/raw"))
    a = parse_args(["--full", "--start", "2020-01-01", "--poll", "--no-export", "--sources", "openbb"])
    assert a.full and a.poll and not a.export and a.start == date(2020, 1, 1) and a.sources == "openbb"


# --sources filters (case/space tolerant); empty means all; unknown names abort.
def test_select_specs():
    reg = make_registry()
    assert [s.name for s in select_specs(reg, "")] == ["yfinance", "finnhub", "openbb"]
    assert [s.name for s in select_specs(reg, " OpenBB , yfinance")] == ["openbb", "yfinance"]
    with pytest.raises(SystemExit):
        select_specs(reg, "nope")


# "bea" is a macro source: runs by default or when named, and never hits the registry.
def test_bea_selection():
    from api.fetch_data import wants_bea

    reg = make_registry()
    assert wants_bea("") and wants_bea("yfinance,BEA") and not wants_bea("yfinance")
    assert select_specs(reg, "bea") == []
    assert [s.name for s in select_specs(reg, "bea,openbb")] == ["openbb"]


# pull_inflation writes data/raw/bea_pce_monthly.csv starting one year before BACKFILL_START.
def test_pull_inflation_writes_csv(tmp_path):
    import pandas as pd

    from api.config import Settings
    from api.fetch_data import pull_inflation

    class FakeClient:
        def pce_price_index(self, start_year):
            self.start = start_year
            return pd.DataFrame({"ts": [date(2017, 1, 1)], "series_code": ["DPCERG"], "series": ["PCE"],
                                 "line": [1], "value": [100.0], "unit": ["Fisher Price Index"]})

    fake = FakeClient()
    n = pull_inflation(Settings(backfill_start=date(2018, 1, 1)), tmp_path, client=fake)
    assert n == 1 and fake.start == 2017 and (tmp_path / "bea_pce_monthly.csv").exists()
