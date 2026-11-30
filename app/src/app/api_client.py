import pandas as pd
import requests
from loguru import logger

from app.config import SETTINGS


# Thin GET wrapper around the FastAPI service; the only data path from UI to backend.
def _get(path: str, **params):
    params = {k: v for k, v in params.items() if v is not None}
    resp = requests.get(f"{SETTINGS.api_url}{path}", params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()


# Indicator catalog (symbol, name, unit, kind).
def fetch_indicators(source: str | None = None) -> list[dict]:
    return _get("/indicators", source=source)


# Available data sources: {"default": name, "sources": [{name, label}]}.
def fetch_sources() -> dict:
    return _get("/sources")


# Series for symbols within [start, end]; returns the raw API payload list.
def fetch_series(symbols: list[str], start: str, end: str, source: str | None = None) -> list[dict]:
    return _get("/series", symbols=",".join(symbols), start=start, end=end, source=source)


# Correlation matrix as a labelled DataFrame; consumed by figures.correlation_heatmap.
def fetch_matrix(symbols: list[str], start: str, end: str, mode: str,
                 source: str | None = None) -> pd.DataFrame:
    data = _get("/correlation/matrix", symbols=",".join(symbols), start=start, end=end, mode=mode,
                source=source)
    return pd.DataFrame(data["matrix"], index=data["symbols"], columns=data["symbols"])


# Rolling correlation series (ts, values) for two symbols.
def fetch_rolling(a: str, b: str, window: int, start: str, end: str, mode: str,
                  source: str | None = None) -> dict:
    return _get("/correlation/rolling", a=a, b=b, window=window, start=start, end=end, mode=mode,
                source=source)


# Latest price and change vs previous session per symbol.
def fetch_quotes(symbols: list[str], source: str | None = None) -> list[dict]:
    return _get("/quotes", symbols=",".join(symbols), source=source)


# Live samples (t ISO UTC list, v list) recorded at each poll for one symbol.
def fetch_ticks(symbol: str, minutes: int | None = None, source: str | None = None) -> dict:
    return _get("/ticks", symbol=symbol, minutes=minutes, source=source)


# Backend freshness info; returns {} when the API is unreachable.
def fetch_status(source: str | None = None) -> dict:
    try:
        return _get("/status", source=source)
    except requests.RequestException:
        logger.warning("API status unavailable")
        return {}
