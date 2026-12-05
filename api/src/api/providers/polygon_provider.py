from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from loguru import logger
from polygon import RESTClient

from api.providers.base import EARLIEST, Bar, DataProvider
from api.providers.rate_limiter import RateLimiter

NY = ZoneInfo("America/New_York")


# Recent-data source via polygon-api-client; one grouped-daily call per day covers all tickers.
class PolygonProvider(DataProvider):
    name = "polygon"

    # Builds the REST client with a shared rate limiter (free plan: 5 req/min).
    def __init__(self, api_key: str, requests_per_minute: int = 5):
        self._client = RESTClient(api_key=api_key, retries=1)
        self._limiter = RateLimiter(requests_per_minute)

    # Iterates weekdays in range and keeps only requested symbols; failed days are skipped.
    def fetch_daily(self, symbols: list[str], start: date, end: date) -> list[Bar]:
        wanted, bars = set(symbols), []
        day = start
        while day <= end:
            if day.weekday() < 5:
                bars.extend(self._grouped(day, wanted))
            day += timedelta(days=1)
        return bars

    # Long ranges: one Aggregates request per ticker with explicit YYYY-MM-DD from/to; the client
    # follows next_url to paginate. Plans only serve part of the history (free: ~2 years).
    def fetch_history(self, symbols: list[str], start: date | None, end: date) -> list[Bar]:
        frm, bars = (start or EARLIEST).isoformat(), []
        for sym in symbols:
            self._limiter.wait()
            try:
                aggs = list(self._client.list_aggs(sym, 1, "day", frm, end.isoformat(),
                                                   adjusted=True, sort="asc", limit=50000))
            except Exception as exc:
                logger.warning("Polygon aggregates {} failed: {}", sym, exc)
                continue
            got = aggs_to_bars(aggs, sym, self.name)
            logger.info("Polygon aggregates {}: {} bars ({} → {})", sym, len(got),
                        got[0].ts if got else None, got[-1].ts if got else None)
            bars.extend(got)
        return bars

    # Fetches one session's aggregates (rate limited); returns [] on holidays/auth limits.
    def _grouped(self, day: date, wanted: set[str]) -> list[Bar]:
        self._limiter.wait()
        try:
            aggs = self._client.get_grouped_daily_aggs(day.isoformat(), adjusted=True)
        except Exception as exc:
            logger.warning("Polygon grouped daily {} failed: {}", day, exc)
            return []
        return [
            Bar(a.ticker, day, float(a.close), None if a.volume is None else int(a.volume), self.name)
            for a in aggs if a.ticker in wanted and a.close is not None
        ]


# Aggregates carry the session start as Unix ms; convert in New York time so the date doesn't shift.
def aggs_to_bars(aggs, symbol: str, source: str) -> list[Bar]:
    return [
        Bar(symbol, datetime.fromtimestamp(a.timestamp / 1000, NY).date(), float(a.close),
            None if a.volume is None else int(a.volume), source)
        for a in aggs if a.close is not None and a.timestamp is not None
    ]
