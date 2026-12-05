from datetime import date

import numpy as np
import pandas as pd

from modelo import bd, datos, registro
from modelo import features as F
from modelo import modelos as M
from modelo.pronostico import pronosticar, sesiones_siguientes

H = 5
CAL = {str(h): {"80": [-1.3, 1.3], "95": [-2.0, 2.0]} for h in range(1, H + 1)}


def _artefacto(precios, pce) -> registro.Artefacto:
    panel = F.agregar_objetivos(F.construir(datos.deflactar(precios, pce)), H)
    return registro.Artefacto("v-test", M.Boosting().fit(panel, H), M.GARCH(50).fit(panel, H), CAL,
                              {"horizontes": H}, {"ok": True},
                              pd.DataFrame({"symbol": ["KO"], "ts": [pd.Timestamp("2023-01-03")], "h": [1],
                                            "y": [0.01], "mu": [0.0], "dentro80": [True], "dentro95": [True]}))


def test_guardar_cargar_y_promover(tmp_path, precios, pce):
    art = _artefacto(precios, pce)
    registro.guardar(art, tmp_path, "# reporte")
    assert registro.version_produccion(tmp_path) is None
    registro.promover(tmp_path, art.version)
    cargado = registro.cargar_produccion(tmp_path)
    assert cargado.version == "v-test" and cargado.calibracion == CAL
    a, b = pronosticar(precios, pce, art), pronosticar(precios, pce, cargado)
    pd.testing.assert_frame_equal(a, b)
    assert (tmp_path / "v-test" / "garch_params.json").exists()


def test_pronostico_bandas_ordenadas(precios, pce):
    fc = pronosticar(precios, pce, _artefacto(precios, pce))
    assert len(fc) == 3 * H
    assert (fc["lo95"] < fc["lo80"]).all() and (fc["lo80"] < fc["centro"]).all()
    assert (fc["centro"] < fc["hi80"]).all() and (fc["hi80"] < fc["hi95"]).all()
    for _, g in fc.groupby("symbol"):  # la banda se abre con h
        assert (np.diff(g.sort_values("h")["hi95"] - g.sort_values("h")["lo95"]) > 0).all()
    ultimo = precios.sort_values("ts").groupby("symbol").tail(1).set_index("symbol")["value"]
    assert np.allclose(fc.groupby("symbol")["precio_base"].first(), ultimo.sort_index())


def test_sesiones_nyse_saltan_feriados():
    s = sesiones_siguientes(pd.Timestamp("2026-12-23"), 3)
    assert [d.date() for d in s] == [date(2026, 12, 24), date(2026, 12, 28), date(2026, 12, 29)]


def test_monitoreo_vivo():
    fc = pd.DataFrame({
        "symbol": "KO", "h": 1, "ts_origen": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07"]),
        "ts_objetivo": pd.to_datetime(["2026-01-06", "2026-01-07", "2026-01-08"]),
        "precio_base": 100.0, "centro": 100.0, "lo80": 98.0, "hi80": 102.0, "lo95": 96.0, "hi95": 104.0,
        "creado": pd.Timestamp("2026-01-08")})
    precios = pd.DataFrame({"symbol": "KO", "ts": pd.to_datetime(["2026-01-06", "2026-01-07"]),
                            "value": [101.0, 103.0]})
    out = bd.monitoreo_vivo(fc, precios, 1, date(2026, 1, 8))  # el objetivo 01-08 aún no se evalúa
    assert out["n"] == 2
    assert out["cobertura80_total"] == 0.5 and out["cobertura95_total"] == 1.0
