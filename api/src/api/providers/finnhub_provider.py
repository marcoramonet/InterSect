from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import finnhub
from loguru import logger

from api.providers.base import Bar, DataProvider, HistoryUnavailable
from api.providers.rate_limiter import RateLimiter

NY = ZoneInfo("America/New_York")


# /stock/candle denied (HTTP 401/403): the plan does not include historical candles.
class FinnhubAccessError(HistoryUnavailable):
    pass


# Real-time source via finnhub-python; one quote call per symbol becomes today's bar.
class FinnhubProvider(DataProvider):
    name = "finnhub"

    # Builds the client with a rate limiter (free plan: 60 req/min).
    def __init__(self, api_key: str, requests_per_minute: int = 60):
        self._client = finnhub.Client(api_key=api_key)
        self._limiter = RateLimiter(requests_per_minute)

    # Ignores the range (quotes are current only); returns one bar per symbol with valid data.
    def fetch_daily(self, symbols: list[str], start: date, end: date) -> list[Bar]:
        bars = []
        for sym in symbols:
            bar = self._quote(sym)
            if bar:
                bars.append(bar)
        return bars

    # Daily candles from /stock/candle with Unix epoch from/to (start=None → from=0, all history).
    # Free plans get 403 for this endpoint: abort on the first one instead of failing every symbol.
    def fetch_history(self, symbols: list[str], start: date | None, end: date) -> list[Bar]:
        frm = 0 if start is None else int(datetime.combine(start, time(), NY).timestamp())
        to = int(datetime.combine(end + timedelta(days=1), time(), NY).timestamp())
        bars = []
        for sym in symbols:
            self._limiter.wait()
            try:
                res = self._client.stock_candles(sym, "D", frm, to)
            except Exception as exc:
                if getattr(exc, "status_code", None) in (401, 403):
                    raise FinnhubAccessError(
                        f"Finnhub /stock/candle not available on this plan ({exc})") from exc
                logger.warning("Finnhub candles {} failed: {}", sym, exc)
                continue
            got = candles_to_bars(res, sym, self.name)
            logger.info("Finnhub candles {}: {} bars", sym, len(got))
            bars.extend(got)
        return bars

    # Fetches the latest quote (rate limited); None on errors or empty quotes.
    def _quote(self, symbol: str) -> Bar | None:
        self._limiter.wait()
        try:
            q = self._client.quote(symbol)
        except Exception as exc:
            logger.warning("Finnhub quote {} failed: {}", symbol, exc)
            return None
        if not q or not q.get("c") or not q.get("t"):
            return None
        return Bar(symbol, datetime.fromtimestamp(q["t"], NY).date(), float(q["c"]), None, self.name)


# Parses a /stock/candle response ({"s": "ok", "t": [...], "c": [...], "v": [...]}) into Bars.
def candles_to_bars(res: dict, symbol: str, source: str) -> list[Bar]:
    if not res or res.get("s") != "ok":
        return []
    vols = res.get("v") or [None] * len(res["t"])
    return [Bar(symbol, datetime.fromtimestamp(t, NY).date(), float(c), None if v is None else int(v), source)
            for t, c, v in zip(res["t"], res["c"], vols) if c is not None]
