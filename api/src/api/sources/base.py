from dataclasses import dataclass

from api.providers.base import DataProvider


# One data source: its own database plus the providers used to fill it.
@dataclass(frozen=True)
class SourceSpec:
    name: str
    label: str
    database: str
    backfill: DataProvider
    realtime: DataProvider | None = None
