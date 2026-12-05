"""Inferencia: del DataFrame largo nominal (symbol, ts, value, volume) a pronósticos de precio con banda.

El modelo trabaja en rendimientos log reales; el precio nominal se reconstruye con la inflación esperada
(pendiente del PCE extrapolado): P̂_{t+h} = P_t · exp(μ_h + σ_h·q + h·π), π = inflación log por sesión.
"""
from datetime import timedelta

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

from modelo import datos
from modelo import features as F
from modelo import modelos as M
from modelo.registro import Artefacto

SESIONES_ANIO = 252


# Siguientes `n` sesiones NYSE después de `origen`.
def sesiones_siguientes(origen: pd.Timestamp, n: int) -> list[pd.Timestamp]:
    dias = mcal.get_calendar("NYSE").valid_days(origen + timedelta(days=1), origen + timedelta(days=4 * n + 10))
    return [pd.Timestamp(d).tz_localize(None).normalize() for d in dias[:n]]


# Inflación log esperada por sesión (misma pendiente con que se extrapola el PCE).
def inflacion_por_sesion(pce: pd.Series) -> float:
    return datos.pendiente_diaria(pce) * 365.25 / SESIONES_ANIO


# Pronóstico por emisora y h: μ y σ (rendimiento log real) y precios nominales centro/lo/hi 80 y 95.
def pronosticar(df: pd.DataFrame, pce: pd.Series, art: Artefacto) -> pd.DataFrame:
    H = art.horizontes
    panel = F.construir(datos.deflactar(df, pce))
    if panel.empty:
        return pd.DataFrame()
    mu = art.centro.predict(panel)
    var = np.maximum(art.vol.predict(panel), M.PISO_VAR)  # GARCH usa toda la historia del panel
    ultimos = panel.groupby("symbol", observed=True).tail(1).index
    pi = inflacion_por_sesion(pce)
    filas = []
    for i in ultimos:
        row = panel.loc[i]
        pos = panel.index.get_loc(i)
        origen, base = row["ts"], float(row["value_nominal"])
        for h, ts_obj in enumerate(sesiones_siguientes(origen, H), start=1):
            m, s = float(mu[pos, h - 1]), float(np.sqrt(var[pos, h - 1]))
            precio = lambda q, m=m, s=s, h=h: base * float(np.exp(m + s * q + h * pi))  # noqa: E731
            cal = art.calibracion[str(h)]
            filas.append({
                "symbol": str(row["symbol"]), "ts_origen": origen.date(), "h": h,
                "ts_objetivo": ts_obj.date(), "precio_base": base, "mu": m, "sigma": s,
                "centro": precio(0.0), "lo80": precio(cal["80"][0]), "hi80": precio(cal["80"][1]),
                "lo95": precio(cal["95"][0]), "hi95": precio(cal["95"][1]),
                "pce_extrapolado": bool(row["pce_extrapolado"]), "version": art.version})
    return pd.DataFrame(filas)
