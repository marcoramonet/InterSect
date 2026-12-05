import pytest
import requests

from app import api_client
from app.callbacks import forecast_table, page_for
from app.layout import FORECAST_PATH, build_forecast_page, build_layout
from app.main import create_app

# Ids del dashboard principal antes de agregar la página de pronósticos (debe quedar igual).
DASHBOARD_IDS = {
    "source", "symbols", "year-start", "year-end", "mode", "quotes", "pin-latest", "view-mode", "timeline",
    "micro-symbol", "micro-window", "micro-view", "micro-zoom", "micro-readout", "microscope", "heatmap",
    "rolling-a", "rolling-b", "window", "rolling", "status", "tick", "indicator-panel",
}
FORECAST_IDS = {"fc-table", "fc-symbol", "fc-h", "fc-card", "forecast", "monitoring", "fc-tick"}


def ids(component) -> set[str]:
    out = set()
    cid = getattr(component, "id", None)
    if isinstance(cid, str):
        out.add(cid)
    children = getattr(component, "children", None)
    for child in children if isinstance(children, list | tuple) else [children]:
        if hasattr(child, "to_plotly_json"):
            out |= ids(child)
    return out


def find(component, cid):
    if getattr(component, "id", None) == cid:
        return component
    children = getattr(component, "children", None)
    for child in children if isinstance(children, list | tuple) else [children]:
        if hasattr(child, "to_plotly_json") and (hit := find(child, cid)) is not None:
            return hit
    return None


@pytest.fixture(scope="module")
def app():
    return create_app()


# El dashboard principal conserva exactamente sus componentes; solo gana el enlace a pronósticos.
def test_dashboard_sin_cambios_salvo_enlace():
    assert ids(build_layout()) == DASHBOARD_IDS | {"open-forecast"}
    link = find(build_layout(), "open-forecast")
    assert link.href == FORECAST_PATH and link.target == "_blank"


def test_pagina_pronosticos_separada():
    page = ids(build_forecast_page())
    assert page == FORECAST_IDS
    assert not page & DASHBOARD_IDS


@pytest.mark.parametrize("path, esperado", [
    ("/", "timeline"), (None, "timeline"), ("/otra", "timeline"),
    (FORECAST_PATH, "fc-table"), (FORECAST_PATH + "/", "fc-table"),
])
def test_enrutado(path, esperado):
    assert esperado in ids(page_for(path))


# Cada callback usa componentes de una sola página, y todos existen en validation_layout.
def test_callbacks_validos_por_pagina(app):
    validos = ids(app.validation_layout)
    for key, spec in app.callback_map.items():
        deps = {d["id"] for d in spec["inputs"] + spec["state"]}
        outs = {o.split(".")[0] for o in key.strip(".").split("...")}  # "..a.x...b.y.." o "a.x"
        todos = deps | outs
        assert todos <= validos, todos - validos
        if todos & FORECAST_IDS:
            assert todos <= FORECAST_IDS
        elif not todos & {"url", "page-content"}:
            assert todos <= DASHBOARD_IDS


def _fc(symbol: str, base: float = 100.0) -> dict:
    return {"symbol": symbol, "ts_origen": "2026-12-04", "precio_base": base, "puntos": [
        {"h": h, "centro": base * (1 + 0.001 * h), "lo95": base - 2 * h, "hi95": base + 2 * h, "sigma": 0.02}
        for h in range(1, 6)]}


def test_forecast_table():
    tabla = forecast_table([_fc("KO"), _fc("IBM", 200.0)])
    filas = tabla.children[1].children
    assert [f.children[0].children for f in filas] == ["IBM", "KO"]  # ordenadas
    texto = str(filas[0])
    assert "200.20" in texto and "(+0.10%)" in texto and "198.00 – 202.00" in texto  # h = 1
    assert "190.00 – 210.00" in texto and "2.00%" in texto  # h = 5 y σ diaria
    encabezado = [th.children for th in tabla.children[0].children.children]
    assert "Central a 5 sesiones" in encabezado
    assert "Sin pronósticos" in str(forecast_table([]))


def _callback(app, output: str):
    key = next(k for k in app.callback_map if output in k)
    return app.callback_map[key]["callback"].__wrapped__


def test_callback_tabla_consulta_cada_emisora(app, monkeypatch):
    pedidas = []
    monkeypatch.setattr(api_client, "fetch_forecast", lambda s: pedidas.append(s) or _fc(s))
    tabla = _callback(app, "fc-table.children")(["IBM", "KO", "XOM"], 0)
    assert pedidas == ["IBM", "KO", "XOM"] and len(tabla.children[1].children) == 3


def test_callback_tabla_sin_modelo(app, monkeypatch):
    def falla(_):
        resp = requests.Response()
        resp.status_code, resp._content = 503, b'{"detail": "ejecuta make train"}'
        raise requests.HTTPError(response=resp)

    monkeypatch.setattr(api_client, "fetch_forecast", falla)
    assert "make train" in str(_callback(app, "fc-table.children")(["IBM"], 0))
