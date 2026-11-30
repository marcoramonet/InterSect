from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date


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
