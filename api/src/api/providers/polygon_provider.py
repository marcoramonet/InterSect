from datetime import date, timedelta

from loguru import logger
from polygon import RESTClient

from api.providers.base import Bar, DataProvider
from api.providers.rate_limiter import RateLimiter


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

