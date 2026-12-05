import pytest
import requests
from fastapi import HTTPException

from api.routers import forecast


class Resp:
    def __init__(self, status: int, payload: dict):
        self.status_code, self._payload, self.text = status, payload, str(payload)

    def json(self):
        return self._payload


# El proxy reenvía la ruta y los parámetros (sin None) a MODEL_URL.
def test_proxy_ok(monkeypatch):
    seen = {}

    def fake_get(url, params, timeout):
        seen.update(url=url, params=params)
        return Resp(200, {"symbol": "IBM"})

    monkeypatch.setattr(forecast.requests, "get", fake_get)
    assert forecast.forecast("IBM") == {"symbol": "IBM"}
    assert seen["url"].endswith("/forecast") and seen["params"] == {"symbol": "IBM"}
    forecast.monitoring(None, 5)
    assert seen["params"] == {"h": 5}


# Errores del servicio se propagan con su detalle; si no responde, 503.
def test_proxy_errores(monkeypatch):
    monkeypatch.setattr(forecast.requests, "get", lambda *a, **k: Resp(503, {"detail": "ejecuta make train"}))
    with pytest.raises(HTTPException) as e:
        forecast.model()
    assert e.value.status_code == 503 and "make train" in e.value.detail

    def caido(*a, **k):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(forecast.requests, "get", caido)
    with pytest.raises(HTTPException) as e:
        forecast.forecast("IBM")
    assert e.value.status_code == 503
