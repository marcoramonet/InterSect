import numpy as np
import pandas as pd

from api.providers.rate_limiter import RateLimiter
from api.providers.yfinance_provider import frame_to_bars
from api.services import correlation


# Perfectly co-moving series must correlate at 1 on returns; diagonal is 1.
def test_correlation_matrix_returns():
    idx = pd.date_range("2020-01-01", periods=50)
    a = pd.Series(np.linspace(100, 150, 50) * (1 + 0.01 * np.sin(np.arange(50))), index=idx)
    df = pd.DataFrame({"A": a, "B": a * 2, "C": a[::-1].values})
    m = correlation.correlation_matrix(df)
    assert m.loc["A", "B"] > 0.999 and abs(m.loc["A", "A"] - 1) < 1e-9


# Rolling correlation yields len - window values after pct_change/dropna.
def test_rolling_length():
    idx = pd.date_range("2020-01-01", periods=40)
    df = pd.DataFrame({"A": np.random.rand(40) + 1, "B": np.random.rand(40) + 1}, index=idx)
    assert len(correlation.rolling_correlation(df, "A", "B", 10)) == 39 - 9


# Limiter spaces calls by 60/per_minute seconds using injected clock/sleep.
def test_rate_limiter_spacing():
    sleeps, t = [], [0.0]
    rl = RateLimiter(5, clock=lambda: t[0], sleep=sleeps.append)
    rl.wait(); rl.wait(); rl.wait()
    assert sleeps == [12.0, 24.0]


# Multi-index yfinance frames convert to Bars skipping NaNs.
def test_frame_to_bars():
    idx = pd.date_range("2024-01-01", periods=2)
    cols = pd.MultiIndex.from_product([["Close", "Volume"], ["IBM"]])
    df = pd.DataFrame([[1.0, 10], [np.nan, 20]], index=idx, columns=cols)
    bars = frame_to_bars(df, ["IBM"], "yfinance")
    assert len(bars) == 1 and bars[0].value == 1.0 and bars[0].volume == 10
