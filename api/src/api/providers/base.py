from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date

# Lower bound used when a provider needs an explicit start for "all available history".
EARLIEST = date(1970, 1, 1)


# The provider's plan does not include historical data (e.g. HTTP 403); callers skip, never substitute.
class HistoryUnavailable(RuntimeError):
    pass


# One daily observation for a symbol; the provider-neutral unit stored by repository.
@dataclass(frozen=True)
class Bar:
    symbol: str
    ts: date
    value: float
    volume: int | None
    source: str


# Contract for market data sources; implemented by yfinance and Polygon providers.
class DataProvider(ABC):
    name: str

    # Returns daily bars (split-adjusted close) for the symbols in [start, end].
    @abstractmethod
    def fetch_daily(self, symbols: list[str], start: date, end: date) -> list[Bar]: ...

    # Returns all available history up to `end` when start is None; providers override to use their
    # native "max" request, the default delegates to fetch_daily from EARLIEST.
    def fetch_history(self, symbols: list[str], start: date | None, end: date) -> list[Bar]:
        return self.fetch_daily(symbols, start or EARLIEST, end)
