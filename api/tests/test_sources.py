import pandas as pd
import pytest
from fastapi import HTTPException

from api.providers.base import DataProvider
from api.providers.openbb_provider import frame_to_bars
from api.routers import deps
from api.sources.base import SourceSpec
from api.sources.registry import SourceRegistry


class Dummy(DataProvider):
    name = "dummy"

    def fetch_daily(self, symbols, start, end):
        return []


def make_registry(default="b"):
    specs = {n: SourceSpec(n, n.upper(), f"db_{n}", Dummy()) for n in ("a", "b")}
    return SourceRegistry(specs, default)


# Default falls back to the first source when the configured one is unknown.
def test_registry_default_and_lookup():
    assert make_registry().default == "b"
    assert make_registry("zzz").default == "a"
    with pytest.raises(KeyError):
        make_registry().get("nope")


# Each source resolves to a repository bound to its own database engine.
def test_repo_routes_to_source_database(monkeypatch):
    seen = []
    monkeypatch.setattr("api.sources.registry.get_engine", lambda db: seen.append(db) or db)
    reg = make_registry()
    assert reg.repository("a")._engine == "db_a" and reg.repository("b")._engine == "db_b"
    monkeypatch.setattr(deps, "get_registry", lambda: reg)
    assert deps.get_repo(None)._engine == "db_b"
    assert deps.get_repo("a")._engine == "db_a"
    with pytest.raises(HTTPException):
        deps.get_repo("nope")


# OpenBB frames convert to Bars skipping NaN closes.
def test_openbb_frame_to_bars():
    idx = pd.to_datetime(["2024-01-01", "2024-01-02"])
    df = pd.DataFrame({"close": [1.0, float("nan")], "volume": [10, 20]}, index=idx)
    bars = frame_to_bars(df, "IBM", "openbb")
    assert len(bars) == 1 and bars[0].source == "openbb" and bars[0].volume == 10


# Finnhub quotes become today's bar; empty quotes and errors are dropped.
def test_finnhub_quote_to_bar():
    from api.providers.finnhub_provider import FinnhubProvider

    class Client:
        def quote(self, sym):
            if sym == "ERR":
                raise RuntimeError("boom")
            return {"c": 0, "t": 0} if sym == "EMPTY" else {"c": 101.5, "t": 1760900000}

    prov = FinnhubProvider("k", 6000)
    prov._client = Client()
    bars = prov.fetch_daily(["IBM", "EMPTY", "ERR"], None, None)
    assert [(b.symbol, b.value, b.source) for b in bars] == [("IBM", 101.5, "finnhub")]
