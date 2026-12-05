"""Tabla `forecasts` (en la base de yfinance) y monitoreo de pronósticos contra lo realizado."""
from datetime import date

import numpy as np
import pandas as pd
from sqlalchemy import Engine, text

DDL = """CREATE TABLE IF NOT EXISTS forecasts (
  symbol VARCHAR(32) NOT NULL, ts_origen DATE NOT NULL, h TINYINT NOT NULL, version VARCHAR(64) NOT NULL,
  ts_objetivo DATE NOT NULL, precio_base DOUBLE NOT NULL, mu DOUBLE NOT NULL, sigma DOUBLE NOT NULL,
  centro DOUBLE NOT NULL, lo80 DOUBLE NOT NULL, hi80 DOUBLE NOT NULL, lo95 DOUBLE NOT NULL, hi95 DOUBLE NOT NULL,
  creado TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (symbol, ts_origen, h, version), KEY ix_objetivo (symbol, ts_objetivo)) ENGINE=InnoDB"""
COLS = ["symbol", "ts_origen", "h", "version", "ts_objetivo", "precio_base", "mu", "sigma", "centro",
        "lo80", "hi80", "lo95", "hi95"]
VENTANA = 20  # sesiones de la cobertura móvil


def ensure_schema(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text(DDL))


# Upsert idempotente por (symbol, ts_origen, h, version); el último cálculo del día sobrescribe.
def guardar(engine: Engine, fc: pd.DataFrame) -> int:
    if fc.empty:
        return 0
    upd = ", ".join(f"{c} = VALUES({c})" for c in COLS[4:])
    sql = text(f"INSERT INTO forecasts ({', '.join(COLS)}) VALUES ({', '.join(':' + c for c in COLS)}) "
               f"ON DUPLICATE KEY UPDATE {upd}")
    with engine.begin() as conn:
        conn.execute(sql, fc[COLS].to_dict("records"))
    return len(fc)


def leer(engine: Engine, symbol: str | None = None) -> pd.DataFrame:
    sql = text("SELECT * FROM forecasts WHERE (:s IS NULL OR symbol = :s) ORDER BY ts_origen")
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params={"s": symbol})
    for c in ("ts_origen", "ts_objetivo"):
        df[c] = pd.to_datetime(df[c])
    return df


# Resumen y serie de cobertura móvil a partir de banderas dentro80/dentro95 y errores vs RW.
def resumen(d: pd.DataFrame, fuente: str) -> dict:
    if d.empty:
        return {"fuente": fuente, "n": 0, "ts": [], "cobertura80": [], "cobertura95": []}
    por_dia = d.groupby("ts")[["dentro80", "dentro95"]].mean().sort_index()
    movil = por_dia.rolling(VENTANA, min_periods=1).mean()
    return {
        "fuente": fuente, "n": int(len(d)),
        "cobertura80_total": float(d["dentro80"].mean()), "cobertura95_total": float(d["dentro95"].mean()),
        "mae_modelo": float(d["err_modelo"].mean()), "mae_rw": float(d["err_rw"].mean()),
        "ts": [t.date().isoformat() for t in movil.index],
        "cobertura80": movil["dentro80"].round(4).tolist(), "cobertura95": movil["dentro95"].round(4).tolist(),
    }


# Monitoreo offline: predicciones del holdout guardadas en el artefacto (en rendimiento log real).
def monitoreo_holdout(hold: pd.DataFrame, symbol: str | None, h: int) -> dict:
    d = hold[(hold["h"] == h) & ((hold["symbol"] == symbol) if symbol else True)].copy()
    if not d.empty:
        d["err_modelo"], d["err_rw"] = (d["y"] - d["mu"]).abs(), d["y"].abs()
    return resumen(d, "holdout")


# Monitoreo en vivo: pronósticos guardados cuyo objetivo ya ocurrió, contra el precio nominal realizado.
# Por cada origen se usa la versión calculada más recientemente. `precios`: largo (symbol, ts, value).
def monitoreo_vivo(fc: pd.DataFrame, precios: pd.DataFrame, h: int, hoy: date) -> dict:
    d = fc[(fc["h"] == h) & (fc["ts_objetivo"] < pd.Timestamp(hoy))]
    if d.empty or precios.empty:
        return resumen(d, "en vivo")
    d = d.sort_values("creado").groupby(["symbol", "ts_origen"], as_index=False).tail(1)
    real = precios.rename(columns={"ts": "ts_objetivo", "value": "real"})[["symbol", "ts_objetivo", "real"]]
    d = d.merge(real, on=["symbol", "ts_objetivo"], how="inner")
    d["ts"] = d["ts_objetivo"]
    d["dentro80"] = (d["real"] >= d["lo80"]) & (d["real"] <= d["hi80"])
    d["dentro95"] = (d["real"] >= d["lo95"]) & (d["real"] <= d["hi95"])
    d["err_modelo"] = np.abs(np.log(d["real"] / d["centro"]))
    d["err_rw"] = np.abs(np.log(d["real"] / d["precio_base"]))
    return resumen(d, "en vivo")
