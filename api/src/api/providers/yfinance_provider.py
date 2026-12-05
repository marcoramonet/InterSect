from datetime import date, timedelta

import pandas as pd
import yfinance as yf
from loguru import logger

from api.providers.base import Bar, DataProvider


# Historical backfill source (no API key); unofficial but covers 2018 onward.
class YFinanceProvider(DataProvider):
    name = "yfinance"

    # Downloads all symbols in one batch call and flattens to Bar rows.
    def fetch_daily(self, symbols: list[str], start: date, end: date) -> list[Bar]:
        df = yf.download(
            symbols, start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
            auto_adjust=False, progress=False, group_by="column", threads=True,
        )
        if df.empty:
            logger.warning("yfinance returned no data for {}", symbols)
            return []
        return frame_to_bars(df, symbols, self.name)

    # start=None → period="max" (all history Yahoo has, e.g. 1962 for IBM), trimmed to `end`.
    def fetch_history(self, symbols: list[str], start: date | None, end: date) -> list[Bar]:
        if start is not None:
            return self.fetch_daily(symbols, start, end)
        df = yf.download(symbols, period="max", auto_adjust=False, progress=False,
                         group_by="column", threads=True)
        if df.empty:
            logger.warning("yfinance returned no data for {}", symbols)
            return []
        return [b for b in frame_to_bars(df, symbols, self.name) if b.ts <= end]


# Converts a yfinance (possibly multi-index) frame into Bars; tolerant of NaNs.
def frame_to_bars(df: pd.DataFrame, symbols: list[str], source: str) -> list[Bar]:
    bars: list[Bar] = []
    for sym in symbols:
        close = df["Close"][sym] if isinstance(df.columns, pd.MultiIndex) else df["Close"]
        vol = df["Volume"][sym] if isinstance(df.columns, pd.MultiIndex) else df["Volume"]
        for ts, value in close.dropna().items():
            v = vol.get(ts)
            bars.append(Bar(sym, pd.Timestamp(ts).date(), float(value),
                            None if pd.isna(v) else int(v), source))
    return bars
