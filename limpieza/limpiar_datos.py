"""Limpieza e imputación: data/raw/<fuente>_daily.csv → data/interim/<fuente>_daily.csv.

Pasos por fuente:
 1. Normaliza texto (símbolo en mayúsculas, proveedor en minúsculas, sin espacios) y tipos.
 2. Descarta filas inservibles: sin símbolo/fecha, símbolo fuera del catálogo, días SIN sesión NYSE
    (fines de semana y feriados) y fechas fuera de [primer dato (≥ START), último dato].
 3. Valores imposibles (precio ≤ 0 o no finito, volumen < 0) se marcan como faltantes.
 4. Duplicados (symbol, ts): se conserva la última fila del archivo.
 5. Reindexa cada símbolo al calendario de sesiones NYSE → los días de trading ausentes aparecen
    como faltantes. Los días sin trading nunca se crean ni se imputan.
 6. Imputa `value` y `volume` con promedio iterativo hacia el siguiente dato observado
    (ver `impute_iterative_midpoint`). Huecos de más de MAX_GAP sesiones, o en los bordes, no se imputan.
 7. Filas que siguen sin precio se eliminan (no son modelables); volumen faltante se conserva como nulo.

Salida: CSV largo con las columnas del raw + `imputado` (precio) y `volumen_imputado`,
y un reporte JSON con lo que se hizo. Uso: uv run python limpiar_datos.py [--sources yfinance]
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal
from loguru import logger

SYMBOLS = ["IBM", "JPM", "JNJ", "HD", "KO", "XOM", "CAT", "DIS", "LIN", "PLD", "NEE"]
SOURCES = ["yfinance", "polygon", "finnhub", "openbb"]
START = pd.Timestamp("1962-01-01")      # dato más antiguo de las APIs (yfinance/openbb, period="max")
MAX_GAP = 7                             # sesiones consecutivas máximas a imputar
COLUMNS = ["symbol", "ts", "value", "volume", "source"]


# Sesiones NYSE (días de trading) en [start, end]; excluye fines de semana y feriados del mercado.
def trading_days(start: pd.Timestamp, end: pd.Timestamp) -> pd.DatetimeIndex:
    sched = mcal.get_calendar("NYSE").schedule(start_date=start, end_date=end)
    return pd.DatetimeIndex(sched.index.normalize(), name="ts")


# Imputa huecos internos promediando de forma iterativa: para un hueco entre `a` (último observado)
# y `b` (primer observado después), x1 = (a + b)/2, x2 = (x1 + b)/2, …, xk = (x_{k-1} + b)/2.
# Huecos en los bordes (sin `a` o sin `b`) o más largos que `max_gap` se dejan como NaN.
def impute_iterative_midpoint(s: pd.Series, max_gap: int = MAX_GAP) -> tuple[pd.Series, pd.Series]:
    vals = s.to_numpy(dtype=float, na_value=np.nan).copy()
    filled = np.zeros(len(vals), dtype=bool)
    i, n = 0, len(vals)
    while i < n:
        if not np.isnan(vals[i]):
            i += 1
            continue
        j = i
        while j < n and np.isnan(vals[j]):
            j += 1
        if i > 0 and j < n and (j - i) <= max_gap:
            prev, after = vals[i - 1], vals[j]
            for k in range(i, j):
                prev = (prev + after) / 2
                vals[k], filled[k] = prev, True
        i = j
    return pd.Series(vals, index=s.index), pd.Series(filled, index=s.index)


# Normaliza tipos y texto, y marca como faltantes los valores imposibles.
def normalize(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw[COLUMNS].copy()
    df["symbol"] = df["symbol"].astype("string").str.strip().str.upper()
    df["source"] = df["source"].astype("string").str.strip().str.lower()
    df["ts"] = pd.to_datetime(df["ts"], errors="coerce").dt.normalize()
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce")
    df.loc[~np.isfinite(df["value"]) | (df["value"] <= 0), "value"] = np.nan
    df.loc[df["volume"] < 0, "volume"] = np.nan
    return df


# Limpia e imputa un DataFrame crudo; devuelve el resultado y las métricas para el reporte.
def clean(raw: pd.DataFrame, sessions: pd.DatetimeIndex | None = None) -> tuple[pd.DataFrame, dict]:
    stats: dict = {"filas_entrada": int(len(raw))}
    df = normalize(raw)
    stats["precios_invalidos"] = int(df["value"].isna().sum())

    bad_key = df["symbol"].isna() | df["ts"].isna() | ~df["symbol"].isin(SYMBOLS)
    stats["filas_sin_clave_o_fuera_de_catalogo"] = int(bad_key.sum())
    df = df[~bad_key]

    # Calendario desde el primer dato (no antes de START) hasta el último: no inventa bordes.
    start, end = max(START, df["ts"].min()), df["ts"].max()
    sessions = sessions if sessions is not None else trading_days(start, end)
    sessions = sessions[(sessions >= start) & (sessions <= end)]
    off = ~df["ts"].isin(sessions)
    stats["filas_en_dias_sin_trading_o_fuera_de_rango"] = int(off.sum())
    df = df[~off]

    dup = df.duplicated(["symbol", "ts"], keep="last")
    stats["duplicados"] = int(dup.sum())
    df = df[~dup]

    parts, gaps = [], []
    for sym, g in df.groupby("symbol", sort=True):
        g = g.set_index("ts").reindex(sessions)
        missing = g["value"].isna()
        gaps.append({"symbol": sym, "sesiones_faltantes": int(missing.sum())})
        g["value"], g["imputado"] = impute_iterative_midpoint(g["value"])
        vol, g["volumen_imputado"] = impute_iterative_midpoint(g["volume"])
        g["volume"] = vol.round().astype("Int64")
        g["symbol"] = sym
        g["source"] = g["source"].ffill().bfill()  # filas imputadas heredan el proveedor vecino
        parts.append(g.reset_index())
    out = pd.concat(parts, ignore_index=True)

    unfilled = out["value"].isna()
    stats["faltantes_por_simbolo"] = {g["symbol"]: g["sesiones_faltantes"] for g in gaps if g["sesiones_faltantes"]}
    stats["precios_imputados"] = int(out["imputado"].sum())
    stats["volumenes_imputados"] = int(out["volumen_imputado"].sum())
    stats["filas_sin_precio_eliminadas"] = int(unfilled.sum())
    stats["ejemplos_sin_precio"] = out.loc[unfilled, ["symbol", "ts"]].head(10).astype(str).to_dict("records")
    out = out[~unfilled]
    stats["volumen_nulo_restante"] = int(out["volume"].isna().sum())
    stats["ejemplos_volumen_nulo"] = (out.loc[out["volume"].isna(), ["symbol", "ts"]]
                                      .head(5).astype(str).to_dict("records"))
    stats["filas_salida"] = int(len(out))
    stats["sesiones"] = {"desde": str(sessions.min().date()), "hasta": str(sessions.max().date()),
                         "n": int(len(sessions))}
    cols = COLUMNS + ["imputado", "volumen_imputado"]
    return out[cols].sort_values(["symbol", "ts"]).reset_index(drop=True), stats


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    root = Path(__file__).resolve().parent.parent / "data"
    p = argparse.ArgumentParser(description="Limpia e imputa data/raw → data/interim.")
    p.add_argument("--raw", type=Path, default=root / "raw")
    p.add_argument("--out", type=Path, default=root / "interim")
    p.add_argument("--sources", default=",".join(SOURCES))
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    report, ok = {"fecha": str(date.today()), "max_gap": MAX_GAP, "fuentes": {}}, True
    for name in [s.strip() for s in args.sources.split(",") if s.strip()]:
        src = args.raw / f"{name}_daily.csv"
        if not src.exists():
            logger.error("{}: no existe {} (ejecuta `make data`)", name, src)
            ok = False
            continue
        df, stats = clean(pd.read_csv(src))
        dst = args.out / f"{name}_daily.csv"
        df.to_csv(dst, index=False)
        report["fuentes"][name] = {"entrada": str(src), "salida": str(dst), **stats}
        logger.success("{}: {} → {} filas · {} precios y {} volúmenes imputados · {} días sin trading "
                       "descartados · {} duplicados → {}", name, stats["filas_entrada"], stats["filas_salida"],
                       stats["precios_imputados"], stats["volumenes_imputados"],
                       stats["filas_en_dias_sin_trading_o_fuera_de_rango"], stats["duplicados"], dst)
        if stats["filas_sin_precio_eliminadas"]:
            logger.warning("   {} filas sin precio imputable eliminadas (bordes o huecos > {})",
                           stats["filas_sin_precio_eliminadas"], MAX_GAP)
        if stats["volumen_nulo_restante"]:
            logger.warning("   {} volúmenes nulos sin dato posterior para imputar: {}",
                           stats["volumen_nulo_restante"], stats["ejemplos_volumen_nulo"][:2])
    path = args.out / "limpieza_reporte.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    logger.info("Reporte: {}", path)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
