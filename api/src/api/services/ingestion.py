from datetime import date, timedelta

from loguru import logger

from api.providers.base import DataProvider
from api.repository import Repository
from api.services.pollstate import mark_polled, record_tick


# Orchestrates backfill (historical provider) and polling (recent provider) into the Repository.
class IngestionService:
    # Wires repository with a backfill provider and an optional realtime provider.
    def __init__(self, repo: Repository, backfill: DataProvider, realtime: DataProvider | None,
                 backfill_start: date, lookback_days: int = 5, name: str = ""):
        self._repo, self._backfill, self._realtime = repo, backfill, realtime
        self._start, self._lookback, self._name = backfill_start, lookback_days, name

    # Fills missing history (symbols with no data before start+7d, or stale > 1 day) in one batch; idempotent.
    def run_backfill(self) -> None:
        symbols = [i["symbol"] for i in self._repo.list_indicators()]
        cov, today = self._repo.coverage(), date.today()
        missing = [s for s in symbols if s not in cov or cov[s][0] > self._start + timedelta(days=7)]
        stale = [s for s in symbols if s in cov and s not in missing and cov[s][1] < today - timedelta(days=1)]
        for group, start in ((missing, self._start), (stale, min((cov[s][1] for s in stale), default=today))):
            if group:
                bars = self._backfill.fetch_daily(group, start, today)
                logger.info("Backfill {}: {} symbols, {} rows", self._backfill.name, len(group),
                            self._repo.upsert_bars(bars))

    # Pulls the latest sessions from the realtime provider; scheduled by services.scheduler.
    def poll_recent(self) -> None:
        if not self._realtime:
            return
        symbols = [i["symbol"] for i in self._repo.list_indicators()]
        today = date.today()
        bars = self._realtime.fetch_daily(symbols, today - timedelta(days=self._lookback), today)
        logger.info("Poll {}: {} rows", self._realtime.name, self._repo.upsert_bars(bars))
        latest = {}
        for b in sorted(bars, key=lambda b: b.ts):
            latest[b.symbol] = b.value
        for sym, val in latest.items():
            record_tick(self._name, sym, val)
        mark_polled(self._name)
