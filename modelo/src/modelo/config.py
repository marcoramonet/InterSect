from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Raíz del repositorio cuando se corre con `uv run` desde modelo/ (en Docker se usa DATA_DIR/MODELOS_DIR).
ROOT = Path(__file__).resolve().parents[3]


# Configuración por variables de entorno (mismas DB_* que la API).
class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    db_host: str = "localhost"
    db_port: int = 3306
    db_name: str = "intersect"  # base de la fuente yfinance (la misma que usa el entrenamiento)
    db_user: str = "intersect"
    db_password: str = ""

    data_dir: Path = ROOT / "data"
    modelos_dir: Path = ROOT / "modelos"
    fuente: str = "yfinance"
    deflactor: str = "DPCERG"  # PCE general (BEA, NIPA 2.8.4)

    horizontes: int = 5                    # pronóstico a h = 1..horizontes sesiones
    inicio_validacion: int = 2010          # primer año de prueba del walk-forward (un fold por año)
    inicio_holdout: date = date(2026, 6, 1)  # prueba final, intocada hasta el final
    garch_anios: int = 20                  # años de historia para estimar cada GARCH
    semilla: int = 0

    forecast_interval_seconds: int = 900   # cada cuánto el servicio recalcula y guarda pronósticos
    log_level: str = "INFO"

    # URL de SQLAlchemy para la base de yfinance.
    @property
    def database_url(self) -> str:
        return (f"mysql+pymysql://{self.db_user}:{self.db_password}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}")


# Singleton cacheado.
@lru_cache
def get_settings() -> Settings:
    return Settings()
