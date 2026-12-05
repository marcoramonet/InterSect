import numpy as np
import pandas as pd

from modelo import datos
from modelo import features as F


def test_deflactar_ida_y_vuelta(precios, pce):
    df = datos.deflactar(precios, pce)
    nominal = df["value"] * df["pce"] / pce.iloc[-1]
    assert np.allclose(nominal, df["value_nominal"])
    assert np.allclose(df["value_nominal"], precios.sort_values(["symbol", "ts"])["value"])


def test_pce_extrapolado_marcado(pce):
    d = datos.daily_pce(pd.to_datetime(["2024-06-10", "2024-07-15", "2025-01-02"]), pce)
    assert list(d["pce_extrapolado"]) == [False, True, True]
    assert d["pce"].is_monotonic_increasing


# La resolución de las fechas (MySQL: datetime64[s]; CSV: [us]/[ns]) no cambia el PCE diario ni las features.
def test_pce_independiente_de_resolucion(precios, pce):
    fechas = pd.DatetimeIndex(precios["ts"].unique())
    ref = datos.daily_pce(fechas.as_unit("ns"), pce)
    for unidad in ("s", "ms", "us"):
        d = datos.daily_pce(fechas.as_unit(unidad), pce)
        assert np.allclose(d["pce"].to_numpy(), ref["pce"].to_numpy())
    pce_s = pce.copy()
    pce_s.index = pce_s.index.as_unit("s")
    seg = precios.assign(ts=precios["ts"].astype("datetime64[s]"))
    a = F.construir(datos.deflactar(precios, pce))
    b = F.construir(datos.deflactar(seg, pce_s))
    cols = [c for c in F.FEATURES if c != "symbol"]
    assert np.allclose(a[cols].to_numpy(float), b[cols].to_numpy(float), equal_nan=True)


# Sin fuga: cambiar precios posteriores a t no cambia ninguna feature en fechas ≤ t.
def test_features_sin_fuga(precios, pce):
    corte = precios["ts"].sort_values().unique()[600]
    alterado = precios.copy()
    fut = alterado["ts"] > corte
    alterado.loc[fut, "value"] *= np.exp(np.random.default_rng(1).normal(0, 0.05, fut.sum()))
    alterado.loc[fut, "volume"] *= 3
    a = F.construir(datos.deflactar(precios, pce))
    b = F.construir(datos.deflactar(alterado, pce))
    cols = [c for c in F.FEATURES if c != "symbol"]
    pa, pb = a[a["ts"] <= corte], b[b["ts"] <= corte]
    pd.testing.assert_frame_equal(pa[cols].reset_index(drop=True), pb[cols].reset_index(drop=True))


# y_h = ln(P_{t+h}/P_t) real y rv_h = Σ r² de las h sesiones siguientes.
def test_objetivos_alineados(precios, pce):
    p = F.agregar_objetivos(F.construir(datos.deflactar(precios, pce)), 5)
    g = p[p["symbol"] == "KO"].reset_index(drop=True)
    i = 100
    assert np.isclose(g.loc[i, "y_5"], np.log(g.loc[i + 5, "value"] / g.loc[i, "value"]))
    assert np.isclose(g.loc[i, "rv_3"], (g.loc[i + 1:i + 3, "r"] ** 2).sum())
    assert g["y_5"].tail(5).isna().all() and g["y_5"].iloc[:-5].notna().all()


def test_matriz_categorias_estables(precios, pce):
    p = F.construir(datos.deflactar(precios, pce))
    X = F.matriz(p[p["symbol"] == "XOM"])
    assert list(X.columns) == F.FEATURES
    assert list(X["symbol"].cat.categories) == F.SIMBOLOS
