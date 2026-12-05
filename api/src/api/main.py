from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.config import get_settings
from api.logging_setup import setup_logging
from api.routers import forecast, health, series
from api.services.scheduler import start_scheduler


# Starts logging and the ingestion scheduler on boot, stops it on shutdown.
@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    setup_logging(settings.log_level)
    scheduler = start_scheduler(settings)
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(title="InterSect API", lifespan=lifespan)
app.include_router(health.router)
app.include_router(series.router)
app.include_router(forecast.router)
