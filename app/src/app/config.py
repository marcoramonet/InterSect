import os
from dataclasses import dataclass


# Environment-driven UI settings (API location and refresh cadence).
@dataclass(frozen=True)
class Settings:
    api_url: str = os.environ.get("API_URL", "http://localhost:8000")
    refresh_seconds: int = int(os.environ.get("REFRESH_SECONDS", "5"))
    log_level: str = os.environ.get("LOG_LEVEL", "INFO")
    first_year: int = 2018


SETTINGS = Settings()
