from datetime import date

import pandas as pd
from loguru import logger

from api.providers.base import Bar, DataProvider


# Alternative source backed by the OpenBB Platform; the underlying provider is configurable.
class OpenBBProvider(DataProvider):
    name = "openbb"

    # Stores the OpenBB provider name (e.g. yfinance, fmp) and an optional API key for it.
    def __init__(self, provider: str = "yfinance", api_key: str = ""):
        self._provider, self._api_key = provider, api_key
        self._obb = None

    # Imports openbb lazily (heavy) and injects the provider credential once.
    def _client(self):
        if self._obb is None:
            from openbb import obb

            if self._api_key:
                setattr(obb.user.credentials, f"{self._provider}_api_key", self._api_key)
            self._obb = obb
        return self._obb

    # Fetches daily bars per symbol so one failing ticker does not abort the batch.
    def fetch_daily(self, symbols: list[str], start: date, end: date) -> list[Bar]:
        obb, bars = self._client(), []
        for sym in symbols:
            try:
                df = obb.equity.price.historical(
                    symbol=sym, start_date=start.isoformat(), end_date=end.isoformat(),
                    provider=self._provider,
                ).to_df()
            except Exception:
                logger.exception("OpenBB fetch failed for {}", sym)
                continue
            bars.extend(frame_to_bars(df, sym, self.name))
        return bars


# Converts an OpenBB historical frame (date index, close/volume columns) into Bars.
def frame_to_bars(df: pd.DataFrame, symbol: str, source: str) -> list[Bar]:
    if df is None or df.empty or "close" not in df:
        return []
    vol = df["volume"] if "volume" in df else pd.Series(index=df.index, dtype=float)
    bars = []
    for ts, value in df["close"].dropna().items():
        v = vol.get(ts)
        bars.append(Bar(symbol, pd.Timestamp(ts).date(), float(value),
                        None if v is None or pd.isna(v) else int(v), source))
    return bars
