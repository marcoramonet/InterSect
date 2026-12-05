"""Servicio de inferencia (FastAPI, :8001). La API lo expone como proxy; el dashboard nunca lo llama directo.

Cada FORECAST_INTERVAL_SECONDS: recarga el modelo si cambió modelos/PRODUCCION, lee las últimas sesiones de
MySQL, pronostica h = 1..H para las 11 emisoras y guarda el resultado en la tabla `forecasts`.
"""
import sys
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime

import pandas as pd
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException, Query
from loguru import logger
from sqlalchemy import create_engine

from modelo import bd, datos, registro
from modelo.config import get_settings
from modelo.pronostico import pronosticar

HISTORIA = 120  # sesiones de precio nominal que acompañan al pronóstico
SIN_MODELO = "No hay modelo en producción: ejecuta `make train`"


class Estado:
    def __init__(self):
        self.lock = threading.Lock()
        self.art: registro.Artefacto | None = None
        self.precios = pd.DataFrame()
        self.pronosticos = pd.DataFrame()
        self.actualizado: datetime | None = None
        self.error: str | None = None


estado = Estado()


def _engine():
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_recycle=1800)


# Un ciclo de inferencia; los errores se registran y quedan en /health sin tumbar el servicio.
def ciclo(engine=None) -> None:
    s = get_settings()
    engine = engine or _engine()
    try:
        v = registro.version_produccion(s.modelos_dir)
        if v is None:
            estado.error = SIN_MODELO
            return
        art = estado.art if estado.art and estado.art.version == v else registro.cargar(s.modelos_dir, v)
        if art is not estado.art:
            logger.info("Modelo cargado: {}", v)
        df = datos.load_reciente(engine)
        fc = pronosticar(df, datos.load_pce(s.data_dir, s.deflactor), art)
        n = bd.guardar(engine, fc)
        with estado.lock:
            estado.art, estado.precios, estado.pronosticos = art, df, fc
            estado.actualizado, estado.error = datetime.now(), None
        logger.info("Pronósticos {}: {} filas (origen {})", v, n,
                    fc["ts_origen"].max() if not fc.empty else "—")
    except Exception as e:  # noqa: BLE001
        logger.exception("Falló el ciclo de inferencia")
        estado.error = f"{type(e).__name__}: {e}"


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    logger.remove()
    logger.add(sys.stderr, level=s.log_level)
    engine = _engine()
    bd.ensure_schema(engine)
    sched = BackgroundScheduler(timezone="UTC")
    sched.add_job(ciclo, "interval", seconds=s.forecast_interval_seconds, args=[engine],
                  next_run_time=datetime.now(), max_instances=1, coalesce=True)
    sched.start()
    app.state.engine = engine
    yield
    sched.shutdown(wait=False)


app = FastAPI(title="InterSect · servicio de modelo", lifespan=lifespan)


def _art() -> registro.Artefacto:
    if estado.art is None:
        raise HTTPException(503, estado.error or SIN_MODELO)
    return estado.art


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": estado.art.version if estado.art else None,
            "actualizado": estado.actualizado, "error": estado.error}


# Versión en producción, campeones, compuertas y métricas de validación/holdout.
@app.get("/model")
def model() -> dict:
    art = _art()
    return {"version": art.version, "metadata": art.metadata, "metricas": art.metricas}


# Pronóstico vigente de una emisora (precios nominales) con su historia reciente.
@app.get("/forecast")
def forecast(symbol: str) -> dict:
    art = _art()
    sym = symbol.upper()
    with estado.lock:
        fc, precios = estado.pronosticos, estado.precios
    if fc.empty:
        raise HTTPException(503, estado.error or "Aún no hay pronósticos")
    d = fc[fc["symbol"] == sym].sort_values("h")
    if d.empty:
        raise HTTPException(404, f"Sin pronóstico para {sym}")
    hist = precios[precios["symbol"] == sym].sort_values("ts").tail(HISTORIA)
    puntos = d[["h", "ts_objetivo", "mu", "sigma", "centro", "lo80", "hi80", "lo95", "hi95"]]
    return {"symbol": sym, "version": art.version, "unidad": "USD nominales",
            "ts_origen": d["ts_origen"].iloc[0], "precio_base": float(d["precio_base"].iloc[0]),
            "pce_extrapolado": bool(d["pce_extrapolado"].iloc[0]), "actualizado": estado.actualizado,
            "puntos": puntos.to_dict("records"),
            "historia": {"ts": [t.date() for t in hist["ts"]], "values": hist["value"].tolist()}}


# Cobertura móvil de los intervalos y error vs random walk: holdout (offline) y en vivo (tabla forecasts).
@app.get("/monitoring")
def monitoring(symbol: str | None = None, h: int = Query(1, ge=1, le=10)) -> dict:
    art = _art()
    sym = symbol.upper() if symbol else None
    fc = bd.leer(app.state.engine, sym)
    with estado.lock:
        precios = estado.precios
    return {"version": art.version, "symbol": sym, "h": h,
            "offline": bd.monitoreo_holdout(art.holdout, sym, h),
            "online": bd.monitoreo_vivo(fc, precios, h, date.today())}
