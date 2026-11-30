"""Standalone data pull: fills each source database and exports CSVs for modelling.

Run inside the api image (see `make data`) or locally with `uv run python -m api.fetch_data`.
Does not start the API server nor the scheduler.
"""
import argparse
import sys
from datetime import date
from pathlib import Path

from loguru import logger

from api.config import Settings, get_settings
from api.db import get_engine
from api.logging_setup import setup_logging
from api.services.ingestion import IngestionService
from api.sources.base import SourceSpec
from api.sources.registry import SourceRegistry, get_registry
from api.sources.schema import ensure_schema


# CLI definition; kept separate so tests can parse arguments without touching MySQL.
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Download daily series into the per-source databases.")
    p.add_argument("--sources", default="", help="Comma-separated sources (default: all registered)")
    p.add_argument("--full", action="store_true", help="Re-download the whole range (upsert, no delete)")
    p.add_argument("--start", type=date.fromisoformat, default=None,
                   help="Start date for --full (default: BACKFILL_START)")
    p.add_argument("--poll", action="store_true", help="Also pull the latest bars from the realtime provider")
    p.add_argument("--no-export", dest="export", action="store_false", help="Skip CSV export")
    p.add_argument("--out", type=Path, default=Path("data/raw"), help="CSV output directory")
    return p.parse_args(argv)


# Resolves --sources against the registry; raises SystemExit on unknown names.
def select_specs(registry: SourceRegistry, sources: str) -> list[SourceSpec]:
    names = [s.strip().lower() for s in sources.split(",") if s.strip()]
    if not names:
        return registry.all()
    try:
        return [registry.get(n) for n in names]
    except KeyError as exc:
        known = ", ".join(s.name for s in registry.all())
        raise SystemExit(f"Unknown source {exc}; known: {known}") from None


# Ingests one source into its database (backfill or full reload, optional poll) and exports a CSV.
def pull_source(spec: SourceSpec, registry: SourceRegistry, settings: Settings,
                args: argparse.Namespace) -> dict:
    ensure_schema(get_engine(spec.database))
    repo = registry.repository(spec.name)
    service = IngestionService(repo, spec.backfill, spec.realtime, settings.backfill_start,
                               settings.polygon_lookback_days, spec.name)
    if args.full:
        symbols = [i["symbol"] for i in repo.list_indicators()]
        start = args.start or settings.backfill_start
        bars = spec.backfill.fetch_daily(symbols, start, date.today())
        logger.info("Full reload {} ({}): {} rows", spec.name, spec.backfill.name, repo.upsert_bars(bars))
    else:
        service.run_backfill()
    if args.poll:
        if spec.realtime is None:
            logger.warning("Source {}: no realtime provider (missing key?), skipping poll", spec.name)
        else:
            service.poll_recent()

    df = repo.export_long()
    if args.export:
        args.out.mkdir(parents=True, exist_ok=True)
        path = args.out / f"{spec.name}_daily.csv"
        df.to_csv(path, index=False)
        logger.info("Exported {} rows to {}", len(df), path)
    return {"rows": len(df), "symbols": df["symbol"].nunique() if len(df) else 0,
            "first": df["ts"].min() if len(df) else None, "last": df["ts"].max() if len(df) else None}


# Entry point: pulls each selected source independently; exit code 1 if any source failed.
def main(argv: list[str] | None = None) -> int:
    args, settings = parse_args(argv), get_settings()
    setup_logging(settings.log_level)
    registry = get_registry()
    failed = []
    for spec in select_specs(registry, args.sources):
        try:
            s = pull_source(spec, registry, settings, args)
            logger.info("Summary {} [{}]: {} rows, {} symbols, {} → {}", spec.name, spec.database,
                        s["rows"], s["symbols"], s["first"], s["last"])
        except Exception:
            logger.exception("Source {} failed", spec.name)
            failed.append(spec.name)
    if failed:
        logger.error("Failed sources: {}", ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
