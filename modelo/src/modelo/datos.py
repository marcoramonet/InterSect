"""Carga de precios y deflactación con el índice PCE de BEA (misma lógica que EDA/eda_utils.py).

El entrenamiento lee `data/interim/<fuente>_daily.csv`; el servicio lee las últimas sesiones de MySQL.
Ambos producen el mismo DataFrame largo (symbol, ts, value, volume) que se deflacta con `deflactar`.
"""
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import Engine, text

EXTRAP_MESES = 12  # meses recientes para extrapolar el PCE después del último dato publicado
COLUMNAS = ["symbol", "ts", "value", "volume"]


# Índice PCE mensual (índice = primer día del mes) desde data/raw/bea_pce_monthly.csv.
def load_pce(data_dir: Path, serie: str = "DPCERG") -> pd.Series:
    path = Path(data_dir) / "raw" / "bea_pce_monthly.csv"
    if not path.exists():
        raise FileNotFoundError(f"No existe {path}: ejecuta `make data` con BEA_API_KEY")
    pce = pd.read_csv(path, parse_dates=["ts"])
    if serie not in set(pce["series_code"]):
        raise ValueError(f"{serie} no está en {path.name}")
    return pce.loc[pce["series_code"] == serie].set_index("ts")["value"].sort_index().rename(serie)


# Pendiente de la extrapolación: crecimiento log medio por día de los últimos EXTRAP_MESES meses.
def pendiente_diaria(mensual: pd.Series) -> float:
    return float(np.log(mensual).diff().tail(EXTRAP_MESES).mean() / 30.4375)


# PCE diario: valor mensual anclado al día 15 e interpolado log-linealmente; después del último dato
# se extrapola con `pendiente_diaria` y se marca `extrapolado`.
# Ambas fechas se llevan a nanosegundos: `asi8` depende de la resolución (MySQL entrega datetime64[s],
# el CSV datetime64[us]) y mezclar unidades rompe la interpolación.
def daily_pce(fechas, mensual: pd.Series) -> pd.DataFrame:
    idx = pd.DatetimeIndex(mensual.index).as_unit("ns")
    anclas = pd.Series(np.log(mensual.to_numpy(dtype=float)), index=idx + pd.Timedelta(days=14))
    dias = pd.DatetimeIndex(pd.to_datetime(fechas)).normalize().as_unit("ns")
    if dias.min() < anclas.index.min():
        raise ValueError(f"Hay fechas antes del primer dato de PCE ({anclas.index.min().date()})")
    logp = np.interp(dias.asi8.astype(float), anclas.index.asi8.astype(float), anclas.values)
    despues = dias > anclas.index.max()
    if despues.any():
        dt = (dias[despues] - anclas.index.max()).days.to_numpy()
        logp[despues] = anclas.iloc[-1] + pendiente_diaria(mensual) * dt
    return pd.DataFrame({"pce": np.exp(logp), "pce_extrapolado": despues}, index=dias)


# Agrega value_nominal, pce y pce_extrapolado; `value` queda en USD constantes del último mes publicado.
def deflactar(df: pd.DataFrame, mensual: pd.Series) -> pd.DataFrame:
    df = df.sort_values(["symbol", "ts"]).reset_index(drop=True)
    d = daily_pce(df["ts"].unique(), mensual)
    df = df.merge(d, left_on="ts", right_index=True, how="left")
    df["value_nominal"] = df["value"]
    df["value"] = df["value_nominal"] * mensual.iloc[-1] / df["pce"]
    return df


# Precios limpios de data/interim (entrenamiento).
def load_entrenamiento(data_dir: Path, fuente: str = "yfinance") -> pd.DataFrame:
    path = Path(data_dir) / "interim" / f"{fuente}_daily.csv"
    if not path.exists():
        raise FileNotFoundError(f"No existe {path}: ejecuta `make data` y `make clean-data`")
    df = pd.read_csv(path, parse_dates=["ts"], usecols=COLUMNAS)
    return df.sort_values(["symbol", "ts"]).reset_index(drop=True)


# Últimas sesiones desde MySQL (servicio): ~`dias` días naturales por emisora.
def load_reciente(engine: Engine, dias: int = 2200, hoy: date | None = None) -> pd.DataFrame:
    desde = (hoy or date.today()) - timedelta(days=dias)
    sql = text("SELECT i.symbol, o.ts, o.value, o.volume FROM observations o "
               "JOIN indicators i ON i.id = o.indicator_id WHERE o.ts >= :desde ORDER BY i.symbol, o.ts")
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params={"desde": desde})
    df["ts"] = pd.to_datetime(df["ts"])
    return df[COLUMNAS]
