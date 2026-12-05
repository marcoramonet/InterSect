from functools import lru_cache

from api.config import Settings, get_settings
from api.db import get_engine
from api.providers.finnhub_provider import FinnhubProvider
from api.providers.openbb_provider import OpenBBProvider
from api.providers.polygon_provider import PolygonProvider
from api.providers.yfinance_provider import YFinanceProvider
from api.repository import Repository
from api.sources.base import SourceSpec


# Builds the catalog of sources; add a new source by appending a SourceSpec here.
# One provider per source (history and polling): a source's database never holds another provider's
# data, even if that leaves years uncovered. Sources whose API key is missing are not registered.
def build_specs(settings: Settings) -> dict[str, SourceSpec]:
    yfinance = YFinanceProvider()
    openbb = OpenBBProvider(settings.openbb_provider, settings.openbb_api_key)
    specs = [SourceSpec("yfinance", "Yahoo Finance", settings.db_name, yfinance, yfinance)]
    if settings.polygon_api_key:
        polygon = PolygonProvider(settings.polygon_api_key, settings.polygon_requests_per_minute)
        specs.append(SourceSpec("polygon", "Polygon", settings.db_name_polygon, polygon, polygon))
    if settings.finnhub_api_key:
        finnhub = FinnhubProvider(settings.finnhub_api_key, settings.finnhub_requests_per_minute)
        specs.append(SourceSpec("finnhub", "Finnhub", settings.db_name_finnhub, finnhub, finnhub))
    specs.append(SourceSpec("openbb", f"OpenBB ({settings.openbb_provider})", settings.db_name_openbb,
                            openbb, openbb))
    return {s.name: s for s in specs}


# Lookup of sources by name and factory of the per-source Repository (routes to its database).
class SourceRegistry:
    # Stores specs and the default source name.
    def __init__(self, specs: dict[str, SourceSpec], default: str):
        self._specs = specs
        self.default = default if default in specs else next(iter(specs))

    # Returns the spec or raises KeyError for unknown names.
    def get(self, name: str) -> SourceSpec:
        return self._specs[name]

    # All specs in registration order.
    def all(self) -> list[SourceSpec]:
        return list(self._specs.values())

    # Repository bound to the engine of the source's own database.
    def repository(self, name: str) -> Repository:
        return Repository(get_engine(self.get(name).database))


# Cached registry built from environment settings.
@lru_cache
def get_registry() -> SourceRegistry:
    settings = get_settings()
    return SourceRegistry(build_specs(settings), settings.default_source)
