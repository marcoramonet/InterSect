from apscheduler.schedulers.background import BackgroundScheduler
from loguru import logger

from api.config import Settings
from api.db import get_engine
from api.services.ingestion import IngestionService
from api.sources.registry import get_registry
from api.sources.schema import ensure_schema


# Builds one ingestion service per registered source, each writing to its own database.
def build_ingestions(settings: Settings) -> dict[str, IngestionService]:
    registry, out = get_registry(), {}
    for spec in registry.all():
        ensure_schema(get_engine(spec.database))
        if spec.realtime is None:
            logger.warning("Source {}: realtime polling disabled (no provider/key)", spec.name)
        out[spec.name] = IngestionService(registry.repository(spec.name), spec.backfill, spec.realtime,
                                          settings.backfill_start, settings.polygon_lookback_days, spec.name)
    return out


# Runs backfill then polling per source on a background scheduler; started by main lifespan.
def start_scheduler(settings: Settings) -> BackgroundScheduler:
    scheduler = BackgroundScheduler()
    for name, service in build_ingestions(settings).items():
        scheduler.add_job(service.run_backfill, id=f"backfill-{name}", max_instances=1)
        scheduler.add_job(service.poll_recent, "interval", seconds=settings.poll_interval_seconds,
                          id=f"poll-{name}", max_instances=1, coalesce=True)
    scheduler.start()
    return scheduler
