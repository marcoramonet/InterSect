from fastapi import HTTPException, Query

from api.repository import Repository
from api.sources.registry import get_registry


# FastAPI dependency: Repository for the requested source (?source=), default if omitted.
def get_repo(source: str | None = Query(None, description="Data source name")) -> Repository:
    registry = get_registry()
    name = source or registry.default
    try:
        return registry.repository(name)
    except KeyError:
        raise HTTPException(422, f"Unknown source '{name}'")


# Parses "A,B,C" query values into a clean symbol list.
def parse_symbols(symbols: str = Query(..., description="Comma-separated symbols")) -> list[str]:
    return [s.strip().upper() for s in symbols.split(",") if s.strip()]
