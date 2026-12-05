"""Proxy hacia el servicio de modelo (MODEL_URL); mantiene a la API como único punto de entrada del dashboard."""
import requests
from fastapi import APIRouter, HTTPException, Query

from api.config import get_settings

router = APIRouter()
TIMEOUT = 20


# GET a MODEL_URL + path; propaga 4xx/5xx del servicio y responde 503 si no está disponible.
def _proxy(path: str, **params) -> dict:
    url = f"{get_settings().model_url.rstrip('/')}{path}"
    try:
        resp = requests.get(url, params={k: v for k, v in params.items() if v is not None}, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise HTTPException(503, f"Servicio de modelo no disponible: {type(e).__name__}") from e
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except ValueError:
            detail = resp.text
        raise HTTPException(resp.status_code, detail)
    return resp.json()


# Versión en producción, campeones, compuertas y métricas.
@router.get("/model")
def model() -> dict:
    return _proxy("/model")


# Pronóstico de precio nominal con banda 80/95% a h = 1..H sesiones para una emisora.
@router.get("/forecast")
def forecast(symbol: str) -> dict:
    return _proxy("/forecast", symbol=symbol)


# Cobertura móvil e error vs random walk (holdout y en vivo).
@router.get("/monitoring")
def monitoring(symbol: str | None = None, h: int = Query(1, ge=1, le=10)) -> dict:
    return _proxy("/monitoring", symbol=symbol, h=h)
