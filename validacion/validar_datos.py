"""Validación de los CSV generados por `make data` (data/raw/<fuente>_daily.csv).

Dos niveles de severidad:
- ERROR (esquema pandera): tipos, nulos, dominios, rangos nominales y congruencia de la serie.
  Si alguno falla el script termina con código 1 (útil como compuerta antes de entrenar).
- AVISO (chequeos pandas): situaciones plausibles pero que conviene revisar antes de modelar
  (movimientos extremos, huecos de calendario, datos viejos, discrepancias entre fuentes).

Uso:  uv run python validar_datos.py [--data ../data/raw] [--report ../data/validacion/reporte.json]
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pandera.pandas as pa
from loguru import logger

# --- Dominio esperado (espejo de api/src/api/sources/schema.py::SEED y registry.py) -------------
SYMBOLS = ["IBM", "JPM", "JNJ", "HD", "KO", "XOM", "CAT", "DIS", "LIN", "PLD", "NEE"]
# Proveedor que puede escribir en cada base: uno solo por fuente (las fuentes no se mezclan).
SOURCES_BY_FILE = {
    "yfinance": {"yfinance"},
    "polygon": {"polygon"},
    "finnhub": {"finnhub"},
    "openbb": {"openbb"},
}
COLUMNS = ["symbol", "ts", "value", "volume", "source"]

# --- Rangos nominales -------------------------------------------------------------------------
START = pd.Timestamp("1962-01-01")      # dato más antiguo de las APIs (yfinance/openbb, period="max")
MAX_PRICE = 100_000.0                   # cota de cordura para acciones del Dow (USD)
MAX_VOLUME = 5_000_000_000              # acciones/día; ninguna de estas emisoras se acerca
ERROR_RETURN = 0.50                     # |rendimiento diario| > 50%: casi seguro error/split sin ajustar
WARN_RETURN = 0.15                      # |rendimiento diario| > 15%: evento extremo, revisar
ERROR_GAP_DAYS = 7                      # hueco de calendario > 1 semana: faltan sesiones
WARN_GAP_DAYS = 4                       # fin de semana largo = 4 días; más que eso se avisa
SESSIONS_PER_YEAR = (240, 256)          # sesiones NYSE por año completo (~252)
STALE_DAYS = 5                          # último dato con más de 5 días naturales de antigüedad
CROSS_SOURCE_TOL = 0.01                 # diferencia relativa de precio entre fuentes (1%)


# Rendimiento diario por símbolo alineado al índice original (NaN en la primera sesión).
def daily_returns(df: pd.DataFrame) -> pd.Series:
    ordered = df.sort_values(["symbol", "ts"])
    return ordered.groupby("symbol")["value"].pct_change().reindex(df.index)


# Días naturales desde la sesión anterior del mismo símbolo (NaN en la primera sesión).
def gap_days(df: pd.DataFrame) -> pd.Series:
    ordered = df.sort_values(["symbol", "ts"])
    return ordered.groupby("symbol")["ts"].diff().dt.days.reindex(df.index)


# Esquema pandera (nivel ERROR). `today` se inyecta para poder probarlo con fechas fijas.
def build_schema(file_source: str, today: pd.Timestamp | None = None) -> pa.DataFrameSchema:
    today = today or pd.Timestamp(date.today())
    return pa.DataFrameSchema(
        {
            "symbol": pa.Column(str, [
                pa.Check.isin(SYMBOLS, error="símbolo fuera del catálogo"),
                pa.Check.str_matches(r"^[A-Z]{1,5}$", error="formato de ticker inválido"),
            ], nullable=False),
            "ts": pa.Column("datetime64[ns]", [
                pa.Check.ge(START, error=f"fecha anterior a {START.date()}"),
                pa.Check.le(today, error="fecha en el futuro"),
                pa.Check(lambda s: s.dt.day_of_week < 5, element_wise=False,
                         error="fecha en fin de semana (no hay sesión)"),
            ], nullable=False, coerce=True),
            "value": pa.Column(float, [
                pa.Check.gt(0, error="precio no positivo"),
                pa.Check.le(MAX_PRICE, error=f"precio > {MAX_PRICE:,.0f}"),
                pa.Check(lambda s: np.isfinite(s), error="precio no finito"),
            ], nullable=False, coerce=True),
            # Nullable: las cotizaciones en vivo (p. ej. Finnhub quote) no traen volumen.
            "volume": pa.Column("Int64", [
                pa.Check.ge(0, error="volumen negativo"),
                pa.Check.le(MAX_VOLUME, error="volumen fuera de rango"),
            ], nullable=True, coerce=True),
            "source": pa.Column(str, pa.Check.isin(
                sorted(SOURCES_BY_FILE[file_source]),
                error=f"proveedor no esperado en la base {file_source}"), nullable=False),
            # Banderas opcionales que agrega limpieza/ (data/interim); ausentes en data/raw.
            "imputado": pa.Column(bool, nullable=False, required=False, coerce=True),
            "volumen_imputado": pa.Column(bool, nullable=False, required=False, coerce=True),
        },
        checks=[
            pa.Check(lambda df: daily_returns(df).abs().fillna(0) <= ERROR_RETURN,
                     error=f"|rendimiento diario| > {ERROR_RETURN:.0%} (posible error o split)"),
            pa.Check(lambda df: gap_days(df).fillna(0) <= ERROR_GAP_DAYS,
                     error=f"hueco > {ERROR_GAP_DAYS} días entre sesiones"),
            pa.Check(lambda df: set(df["symbol"]) == set(SYMBOLS),
                     error="faltan símbolos del catálogo"),
        ],
        unique=["symbol", "ts"],
        strict=True,            # columnas exactas: detecta cambios de formato del export
        ordered=True,
        coerce=False,
        name=f"observaciones_{file_source}",
    )


# Convierte SchemaErrors de pandera en una lista compacta (un registro por check fallido).
def summarize_errors(err: pa.errors.SchemaErrors) -> list[dict]:
    fc = err.failure_cases
    out = []
    for (column, check), grp in fc.groupby(["column", "check"], dropna=False, sort=False):
        out.append({
            "columna": None if pd.isna(column) else column,
            "check": str(check),
            "casos": int(len(grp)),
            "ejemplos": grp["failure_case"].astype(str).head(5).tolist(),
        })
    return out


# Chequeos de nivel AVISO sobre un archivo ya validado (tipos correctos).
def warnings_for(df: pd.DataFrame, today: pd.Timestamp | None = None) -> list[dict]:
    today = today or pd.Timestamp(date.today())
    out: list[dict] = []

    def add(check: str, rows: pd.DataFrame, detail: str = ""):
        if len(rows):
            out.append({"check": check, "casos": int(len(rows)), "detalle": detail,
                        "ejemplos": rows.head(5).astype(str).to_dict("records")})

    ret = daily_returns(df)
    add(f"|rendimiento diario| > {WARN_RETURN:.0%}",
        df.assign(rend=ret.round(4)).loc[ret.abs() > WARN_RETURN, ["symbol", "ts", "value", "rend"]]
        .sort_values("rend", key=abs, ascending=False),
        "Eventos extremos (p. ej. marzo 2020). Confirmar que no sean errores antes de entrenar.")

    gaps = gap_days(df)
    add(f"hueco > {WARN_GAP_DAYS} días entre sesiones",
        df.assign(dias=gaps).loc[gaps > WARN_GAP_DAYS, ["symbol", "ts", "dias"]])

    add("volumen nulo", df.loc[df["volume"].isna(), ["symbol", "ts", "source"]],
        "Normal en cotizaciones en vivo; imputar o excluir si el modelo usa volumen.")
    add("volumen = 0", df.loc[df["volume"] == 0, ["symbol", "ts"]])

    # Precio repetido 5+ sesiones seguidas: típico de datos congelados por el proveedor.
    ordered = df.sort_values(["symbol", "ts"])
    same = ordered.groupby("symbol")["value"].diff().eq(0)
    run = same.groupby([ordered["symbol"], (~same).cumsum()]).cumsum()
    add("precio sin cambio ≥ 5 sesiones", ordered.loc[run >= 5, ["symbol", "ts", "value"]])

    # Panel balanceado: todas las emisoras deberían tener las mismas fechas.
    per_date = df.groupby("ts")["symbol"].nunique()
    add("fechas sin todos los símbolos",
        per_date[per_date < df["symbol"].nunique()].rename("simbolos").reset_index())

    # Sesiones por año completo dentro del rango nominal de NYSE.
    years = df.assign(anio=df["ts"].dt.year)
    full = years[(years["anio"] > df["ts"].min().year) & (years["anio"] < today.year)]
    counts = full.groupby(["symbol", "anio"]).size().rename("sesiones").reset_index()
    lo, hi = SESSIONS_PER_YEAR
    add(f"sesiones por año fuera de [{lo}, {hi}]",
        counts[(counts["sesiones"] < lo) | (counts["sesiones"] > hi)])

    last = df.groupby("symbol")["ts"].max()
    stale = last[last < today - pd.Timedelta(days=STALE_DAYS)].rename("ultimo").reset_index()
    add(f"datos con más de {STALE_DAYS} días de antigüedad", stale, "Ejecutar `make data`.")
    return out


# Compara el precio de las mismas (símbolo, fecha) entre fuentes; deberían coincidir.
def cross_source(frames: dict[str, pd.DataFrame]) -> list[dict]:
    out = []
    names = sorted(frames)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            m = frames[a].merge(frames[b], on=["symbol", "ts"], suffixes=(f"_{a}", f"_{b}"))
            if m.empty:
                continue
            rel = (m[f"value_{a}"] / m[f"value_{b}"] - 1).abs()
            bad = m.assign(dif_rel=rel.round(4)).loc[rel > CROSS_SOURCE_TOL,
                                                    ["symbol", "ts", f"value_{a}", f"value_{b}", "dif_rel"]]
            out.append({
                "fuentes": f"{a} vs {b}", "fechas_comunes": int(len(m)),
                "dif_rel_max": float(rel.max()), "casos_sobre_tolerancia": int(len(bad)),
                "ejemplos": bad.sort_values("dif_rel", ascending=False).head(5).astype(str)
                .to_dict("records"),
            })
    return out


# Lee un CSV con los tipos esperados; la coerción final la hace el esquema.
def load(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype={"symbol": str, "source": str}, parse_dates=["ts"])


# Valida un archivo: esquema (errores) + chequeos de aviso + perfil básico.
def validate_file(path: Path, file_source: str, today: pd.Timestamp | None = None) -> tuple[dict, pd.DataFrame | None]:
    raw = load(path)
    result = {
        "archivo": str(path), "filas": int(len(raw)),
        "tipos_leidos": {c: str(t) for c, t in raw.dtypes.items()},
        "nulos": {c: int(n) for c, n in raw.isna().sum().items()},
    }
    try:
        df = build_schema(file_source, today).validate(raw, lazy=True)
    except pa.errors.SchemaErrors as err:
        result.update(valido=False, errores=summarize_errors(err), avisos=[])
        return result, None
    result.update(
        valido=True, errores=[], avisos=warnings_for(df, today),
        perfil={
            "simbolos": int(df["symbol"].nunique()),
            "desde": str(df["ts"].min().date()), "hasta": str(df["ts"].max().date()),
            "proveedores": df["source"].value_counts().to_dict(),
            "precio": df.groupby("symbol")["value"].agg(["min", "max"]).round(2).to_dict("index"),
        },
    )
    return result, df


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description="Valida data/raw/<fuente>_daily.csv con pandera.")
    p.add_argument("--data", type=Path, default=here.parent / "data" / "raw")
    p.add_argument("--report", type=Path, default=here.parent / "data" / "validacion" / "reporte.json")
    p.add_argument("--sources", default=",".join(SOURCES_BY_FILE),
                   help="Fuentes a validar (por defecto todas)")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report: dict = {"fecha": str(date.today()), "archivos": {}, "entre_fuentes": []}
    frames: dict[str, pd.DataFrame] = {}
    ok = True
    for name in [s.strip() for s in args.sources.split(",") if s.strip()]:
        path = args.data / f"{name}_daily.csv"
        if not path.exists():
            logger.error("{}: no existe {} (ejecuta `make data`)", name, path)
            report["archivos"][name] = {"archivo": str(path), "valido": False,
                                        "errores": [{"check": "archivo inexistente"}], "avisos": []}
            ok = False
            continue
        res, df = validate_file(path, name)
        report["archivos"][name] = res
        if df is not None:
            frames[name] = df
        ok &= res["valido"]
        log = logger.success if res["valido"] else logger.error
        log("{}: {} filas · {} errores · {} avisos", name, res["filas"], len(res["errores"]), len(res["avisos"]))
        for e in res["errores"]:
            logger.error("   ✗ [{}] {} ({} casos) ej: {}", e["columna"], e["check"], e["casos"], e["ejemplos"][:3])
        for w in res["avisos"]:
            logger.warning("   ! {} ({} casos)", w["check"], w["casos"])

    if len(frames) > 1:
        report["entre_fuentes"] = cross_source(frames)
        for c in report["entre_fuentes"]:
            log = logger.warning if c["casos_sobre_tolerancia"] else logger.info
            log("{}: {} fechas comunes, dif. relativa máx {:.4%}, {} sobre {:.0%}", c["fuentes"],
                c["fechas_comunes"], c["dif_rel_max"], c["casos_sobre_tolerancia"], CROSS_SOURCE_TOL)

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    logger.info("Reporte: {}", args.report)
    (logger.success if ok else logger.error)("Validación {}", "OK" if ok else "FALLIDA")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
