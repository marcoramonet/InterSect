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
