from datetime import date
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


# Environment-driven settings shared by db, scheduler and providers.
class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    db_host: str = "localhost"
    db_port: int = 3306
    db_name: str = "intersect"
    db_name_openbb: str = "intersect_openbb"
    db_user: str = "intersect"
    db_password: str = ""

    polygon_api_key: str = ""
    polygon_requests_per_minute: int = 5
    finnhub_api_key: str = ""
    finnhub_requests_per_minute: int = 60
    db_name_finnhub: str = "intersect_finnhub"
    db_name_polygon: str = "intersect_polygon"
    poll_interval_seconds: int = 300
    polygon_lookback_days: int = 5

    openbb_provider: str = "yfinance"
    openbb_api_key: str = ""
    bea_api_key: str = ""  # inflación (PCE) desde apps.bea.gov; vacío = se omite
    default_source: str = "yfinance"
    model_url: str = "http://localhost:8001"  # servicio de modelo (en compose: http://modelo:8001)

    backfill_start: date = date(2018, 1, 1)
    log_level: str = "INFO"

    # SQLAlchemy URL built from the DB_* variables.
    @property
    def database_url(self) -> str:
        return self.url_for(self.db_name)

    # SQLAlchemy URL for an arbitrary database on the same MySQL server (one DB per source).
    def url_for(self, database: str) -> str:
        return (
            f"mysql+pymysql://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{database}"
        )


# Cached singleton accessor used across the service.
@lru_cache
def get_settings() -> Settings:
    return Settings()
