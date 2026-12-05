from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from api.providers import yfinance_provider
from api.providers.finnhub_provider import FinnhubAccessError, FinnhubProvider, candles_to_bars
from api.providers.polygon_provider import PolygonProvider, aggs_to_bars

NY = ZoneInfo("America/New_York")


# yfinance: start=None → one batch call with period="max" (no start/end), trimmed to `end`.
def test_yfinance_history_period_max(monkeypatch):
    seen = {}

    def fake_download(symbols, **kw):
        seen.update(kw)
        idx = pd.to_datetime(["1962-01-02", "2030-01-02"])
        return pd.DataFrame({"Close": [1.0, 2.0], "Volume": [10, 20]}, index=idx)

    monkeypatch.setattr(yfinance_provider.yf, "download", fake_download)
    bars = yfinance_provider.YFinanceProvider().fetch_history(["IBM"], None, date(2026, 11, 30))
    assert seen["period"] == "max" and "start" not in seen and "end" not in seen
    assert [b.ts for b in bars] == [date(1962, 1, 2)]


# Polygon: session start 00:00 New York = 05:00 UTC; the date must not shift to the previous day.
def test_polygon_aggs_dates_in_new_york():
    ts = int(datetime(2024, 12, 2, tzinfo=NY).timestamp() * 1000)
    bars = aggs_to_bars([SimpleNamespace(timestamp=ts, close=101.5, volume=7)], "IBM", "polygon")
    assert bars[0].ts == date(2024, 12, 2) and bars[0].value == 101.5 and bars[0].volume == 7


# Polygon history: explicit YYYY-MM-DD bounds per ticker through the Aggregates endpoint.
def test_polygon_history_request():
    calls = []

    class Client:
        def list_aggs(self, ticker, mult, span, frm, to, **kw):
            calls.append((ticker, mult, span, frm, to, kw["adjusted"]))
            return iter([])

    prov = PolygonProvider("k", 6000)
    prov._client = Client()
    prov.fetch_history(["IBM", "KO"], None, date(2026, 11, 30))
    assert calls == [("IBM", 1, "day", "1970-01-01", "2026-11-30", True),
                     ("KO", 1, "day", "1970-01-01", "2026-11-30", True)]


def test_finnhub_candles_to_bars():
    t = int(datetime(2024, 12, 2, tzinfo=NY).timestamp())
    res = {"s": "ok", "t": [t], "c": [101.5], "v": [7]}
    assert [(b.ts, b.value, b.volume) for b in candles_to_bars(res, "IBM", "finnhub")] == [
        (date(2024, 12, 2), 101.5, 7)]
    assert candles_to_bars({"s": "no_data"}, "IBM", "finnhub") == []


# Finnhub history: epoch `from` = 0 for full history; a 403 (free plan) aborts with a clear error.
def test_finnhub_history_epoch_and_403():
    seen = []

    class Client:
        def __init__(self, fail):
            self.fail = fail

        def stock_candles(self, sym, res, frm, to):
            seen.append((sym, res, frm, to))
            if self.fail:
                err = RuntimeError("You don't have access to this resource.")
                err.status_code = 403
                raise err
            return {"s": "no_data"}

    prov = FinnhubProvider("k", 6000)
    prov._client = Client(fail=False)
    prov.fetch_history(["IBM"], None, date(2026, 11, 30))
    assert seen[0][:3] == ("IBM", "D", 0) and seen[0][3] > 0
    prov._client = Client(fail=True)
    with pytest.raises(FinnhubAccessError):
        prov.fetch_history(["IBM", "KO"], None, date(2026, 11, 30))
    assert len(seen) == 2  # aborted after the first 403, KO not requested


# Sources never mix providers: history and polling come from the same provider, named like the source.
def test_sources_use_a_single_provider():
    from api.config import Settings
    from api.sources.registry import build_specs

    specs = build_specs(Settings(polygon_api_key="p", finnhub_api_key="f"))
    assert list(specs) == ["yfinance", "polygon", "finnhub", "openbb"]
    for name, spec in specs.items():
        assert spec.backfill is spec.realtime and spec.backfill.name == name
    assert len({s.database for s in specs.values()}) == 4
    assert list(build_specs(Settings(polygon_api_key="", finnhub_api_key=""))) == ["yfinance", "openbb"]


# Ingestion: a provider without history (Finnhub free 403) logs and stores nothing; it never substitutes.
def test_backfill_skips_unavailable_history():
    from api.services.ingestion import IngestionService

    class Repo:
        upserted = None
        def list_indicators(self): return [{"symbol": "IBM"}]
        def coverage(self): return {}
        def upsert_bars(self, bars): self.upserted = bars; return len(bars)

    class NoHistory(FinnhubProvider):
        def __init__(self): pass
        def fetch_history(self, symbols, start, end): raise FinnhubAccessError("403")

    repo = Repo()
    IngestionService(repo, NoHistory(), None, None).run_backfill()
    assert repo.upserted == []
