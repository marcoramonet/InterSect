from fastapi import APIRouter, Depends, Query

from api.repository import Repository
from api.routers.deps import get_repo
from api.services.pollstate import get_ticks, last_polled
from api.sources.registry import get_registry

router = APIRouter()


# Liveness probe used by the Docker healthcheck.
@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


# Data freshness per source; shown in the dashboard status bar.
@router.get("/status")
def status(source: str | None = Query(None), repo: Repository = Depends(get_repo)) -> dict:
    polled = last_polled(source or get_registry().default)
    return {**repo.status(), "last_poll": polled.isoformat() if polled else None}


# Latest price and change vs previous session per symbol (optionally filtered by ?symbols=A,B).
@router.get("/quotes")
def quotes(symbols: str | None = Query(None), repo: Repository = Depends(get_repo)) -> list[dict]:
    wanted = [x.strip().upper() for x in symbols.split(",") if x.strip()] if symbols else None
    return repo.latest_quotes(wanted)


# Available data sources and the default one; drives the UI selector.
@router.get("/sources")
def sources() -> dict:
    reg = get_registry()
    return {"default": reg.default, "sources": [{"name": s.name, "label": s.label} for s in reg.all()]}


# Live samples recorded at each poll for one symbol (in memory; reset on API restart).
@router.get("/ticks")
def ticks(symbol: str = Query(...), minutes: int | None = Query(None, ge=1),
          source: str | None = Query(None), _: Repository = Depends(get_repo)) -> dict:
    name = source or get_registry().default
    rows = get_ticks(name, symbol.strip().upper(), minutes)
    return {"symbol": symbol.upper(), "t": [t.isoformat() for t, _v in rows], "v": [v for _t, v in rows]}
