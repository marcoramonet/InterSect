from functools import lru_cache

from sqlalchemy import Engine, create_engine

from api.config import get_settings


# Lazily builds one SQLAlchemy engine per database name (one database per data source).
@lru_cache
def get_engine(database: str | None = None) -> Engine:
    settings = get_settings()
    url = settings.url_for(database) if database else settings.database_url
    return create_engine(url, pool_pre_ping=True, pool_recycle=1800)
