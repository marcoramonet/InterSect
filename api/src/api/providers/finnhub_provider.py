from datetime import date, datetime
from zoneinfo import ZoneInfo

import finnhub
from loguru import logger

from api.providers.base import Bar, DataProvider
from api.providers.rate_limiter import RateLimiter

NY = ZoneInfo("America/New_York")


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
