from collections import deque
from datetime import datetime, timedelta, timezone

_LAST_POLL: dict[str, datetime] = {}


# Records the UTC time of the last successful poll for a source.
def mark_polled(source: str) -> None:
    _LAST_POLL[source] = datetime.now(timezone.utc)


# Last poll time (UTC) for a source, or None if it has not polled yet.
def last_polled(source: str) -> datetime | None:
    return _LAST_POLL.get(source)


_TICKS: dict[tuple[str, str], deque] = {}


# Appends one (UTC time, value) sample for a source/symbol; keeps the most recent ~2000 samples.
def record_tick(source: str, symbol: str, value: float) -> None:
    _TICKS.setdefault((source, symbol), deque(maxlen=2000)).append((datetime.now(timezone.utc), value))


# Samples for a source/symbol newer than `minutes` ago (all if None), oldest first.
def get_ticks(source: str, symbol: str, minutes: int | None = None) -> list[tuple[datetime, float]]:
    rows = list(_TICKS.get((source, symbol), ()))
    if minutes:
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        rows = [r for r in rows if r[0] >= cutoff]
    return rows
