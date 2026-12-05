from datetime import date

import numpy as np
import pandas as pd
import pytest
from arch import arch_model

from modelo import datos
from modelo import features as F
from modelo import modelos as M
from modelo import validacion as V

H = 5


@pytest.fixture
def panel(precios, pce):
    return F.agregar_objetivos(F.construir(datos.deflactar(precios, pce)), H)


def test_folds_ordenados_sin_traslape_ni_holdout():
    fs = V.folds(2010, date(2026, 6, 1))
    assert [f.nombre for f in fs] == [str(a) for a in range(2010, 2027)]
    assert all(a.fin == b.inicio for a, b in zip(fs, fs[1:], strict=False))
    assert fs[-1].fin == pd.Timestamp("2026-06-01")


# Purga: tras quitar H filas por emisora, ningún objetivo usa precios ≥ corte.
def test_purgar(panel):
    corte = pd.Timestamp("2022-06-01")
    tr = V.purgar(panel, corte, H)
    for sym, g in tr.groupby("symbol", observed=True):
        todos = panel[panel["symbol"] == sym].sort_values("ts").reset_index(drop=True)
        ult = todos.index[todos["ts"] == g["ts"].max()][0]
        assert todos.loc[ult + H, "ts"] < corte


@pytest.mark.parametrize("nombre", [*M.CENTRO, *M.VOLATILIDAD])
def test_modelos_forma_y_signo(panel, nombre):
    m = M.crear(nombre).fit(panel, H)
    pred = m.predict(panel)
    assert pred.shape == (len(panel), H)
    assert np.isfinite(pred).all()
    if nombre in M.VOLATILIDAD:
        assert (pred > 0).all()
        assert (np.diff(pred, axis=1) > 0).all()  # varianza acumulada crece con h


# GARCH con parámetros fijos reproduce el pronóstico del ajuste directo de arch.
def test_garch_parametros_fijos(panel):
    m = M.GARCH(anios=50).fit(panel, H)
    g = panel[panel["symbol"] == "IBM"].sort_values("ts")
    res = arch_model(g["r"].reset_index(drop=True) * 100, mean="Constant", vol="GARCH", p=1, q=1,
                     dist="t", rescale=False).fit(disp="off")
    esperado = np.cumsum(res.forecast(horizon=H, reindex=False).variance.to_numpy()[-1]) / 1e4
    pred = m.predict(panel)[panel.index.get_indexer([g.index[-1]])[0]]
    assert np.allclose(pred, esperado, rtol=1e-4)


def test_calibracion_y_cobertura():
    rng = np.random.default_rng(0)
    n = 20_000
    pred = pd.DataFrame({"h": np.repeat([1, 2], n // 2), "mu_RW": 0.0, "var_Vol21": 4e-4})
    pred["y"] = rng.standard_normal(n) * 0.02
    cal = V.calibrar(pred, "RW", "Vol21")
    assert np.allclose(cal["1"]["95"], [-1.96, 1.96], atol=0.08)
    cob = V.cobertura(pred, "RW", "Vol21", cal)
    assert abs(cob["h1"]["95"]["cobertura"] - 0.95) < 0.005
    assert abs(cob["h2"]["80"]["cobertura"] - 0.80) < 0.01


def test_metricas_y_campeones():
    rng = np.random.default_rng(1)
    n = 5_000
    y = rng.standard_normal(n) * 0.01
    pred = pd.DataFrame({"h": 1, "y": y, "rv": y ** 2, "mu_RW": 0.0, "mu_Malo": y * 0 + 0.01,
                         "var_Vol21": 1e-4 * 4, "var_Bueno": 1e-4})
    met = V.metricas(pred)
    assert met["h1"]["centro"]["RW"]["theil_u"] == 1.0
    assert met["h1"]["centro"]["Malo"]["theil_u"] > 1
    assert V.campeones(met) == ("RW", "Bueno")
