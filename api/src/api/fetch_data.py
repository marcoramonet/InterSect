"""Standalone data pull: fills each source database and exports CSVs for modelling.

Also downloads US inflation (BEA PCE price index, monthly) to data/raw/bea_pce_monthly.csv when
BEA_API_KEY is set; it is a macro series (no per-source database), selectable as `--sources bea`.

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
from api.providers.base import HistoryUnavailable
from api.providers.bea_provider import BeaClient
from api.services.ingestion import IngestionService
from api.sources.base import SourceSpec
from api.sources.registry import SourceRegistry, get_registry
from api.sources.schema import ensure_schema

MACRO_SOURCES = ("bea",)  # series that live only as CSV (not in the per-source registry)


# CLI definition; kept separate so tests can parse arguments without touching MySQL.
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Download daily series into the per-source databases.")
    p.add_argument("--sources", default="",
                   help="Comma-separated sources (default: all registered + bea)")
    p.add_argument("--full", action="store_true",
                   help="Re-download the source's whole history from its own provider (upsert)")
    p.add_argument("--start", type=date.fromisoformat, default=None,
                   help="Start date for --full (default: all available history)")
    p.add_argument("--poll", action="store_true", help="Also pull the latest bars from the realtime provider")
    p.add_argument("--no-export", dest="export", action="store_false", help="Skip CSV export")
    p.add_argument("--out", type=Path, default=Path("data/raw"), help="CSV output directory")
    return p.parse_args(argv)


def _names(sources: str) -> list[str]:
    return [s.strip().lower() for s in sources.split(",") if s.strip()]


# True when the BEA inflation series should be pulled (default run, or `--sources` includes bea).
def wants_bea(sources: str) -> bool:
    names = _names(sources)
    return not names or "bea" in names


# Resolves --sources against the registry (macro names are skipped); SystemExit on unknown names.
def select_specs(registry: SourceRegistry, sources: str) -> list[SourceSpec]:
    all_names = _names(sources)
    if not all_names:
        return registry.all()
    names = [n for n in all_names if n not in MACRO_SOURCES]
    try:
        return [registry.get(n) for n in names]
    except KeyError as exc:
        known = ", ".join([s.name for s in registry.all()] + list(MACRO_SOURCES))
        raise SystemExit(f"Unknown source {exc}; known: {known}") from None


# Ingests one source into its database (backfill or full reload, optional poll) and exports a CSV.
def pull_source(spec: SourceSpec, registry: SourceRegistry, settings: Settings,
                args: argparse.Namespace) -> dict:
    ensure_schema(get_engine(spec.database))
    repo = registry.repository(spec.name)
    allowed = {p.name for p in (spec.backfill, spec.realtime) if p is not None}
    if purged := repo.delete_foreign(allowed):
        logger.warning("Source {}: deleted {} rows from other providers (only {} allowed)",
                       spec.name, purged, ", ".join(sorted(allowed)))
    # start=None → each provider's maximum history (yfinance period="max", Polygon/Finnhub from epoch).
    service = IngestionService(repo, spec.backfill, spec.realtime, None,
                               settings.polygon_lookback_days, spec.name)
    if args.full:
        symbols = [i["symbol"] for i in repo.list_indicators()]
        try:
            bars = spec.backfill.fetch_history(symbols, args.start, date.today())
        except HistoryUnavailable as exc:
            logger.warning("Source {}: {}; no history for this source", spec.name, exc)
            bars = []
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


# Downloads the monthly PCE price indexes from BEA (Year=ALL) to <out>/bea_pce_monthly.csv; returns rows.
def pull_inflation(settings: Settings, out: Path, client: BeaClient | None = None) -> int:
    client = client or BeaClient(settings.bea_api_key)
    df = client.pce_price_index()  # all years, so it covers the full price history
    out.mkdir(parents=True, exist_ok=True)
    path = out / "bea_pce_monthly.csv"
    df.to_csv(path, index=False)
    last = df.groupby("series_code")["ts"].max().to_dict()
    logger.info("BEA PCE: {} rows ({} series, last month {}) → {}", len(df), df["series_code"].nunique(),
                last, path)
    return len(df)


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
    if wants_bea(args.sources):
        explicit = "bea" in _names(args.sources)
        if not settings.bea_api_key and not explicit:
            logger.warning("BEA_API_KEY not set: skipping inflation (https://apps.bea.gov/api/signup/)")
        else:
            try:
                pull_inflation(settings, args.out)
            except Exception:
                logger.exception("Source bea failed")
                failed.append("bea")
    if failed:
        logger.error("Failed sources: {}", ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
