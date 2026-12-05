"""Utilidades compartidas por los notebooks del EDA: carga de datos, transformaciones y estilo."""
from pathlib import Path

import matplotlib as mpl
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
INTERIM = ROOT / "data" / "interim"
SOURCE = "yfinance"  # fuente principal: sin volúmenes nulos (ver validación/limpieza)

# Sector por emisora (útil para ordenar e interpretar correlaciones).
SECTORS = {
    "IBM": "Tecnología", "JPM": "Financiero", "JNJ": "Salud", "HD": "Consumo discrecional",
    "KO": "Consumo básico", "XOM": "Energía", "CAT": "Industrial", "DIS": "Comunicaciones",
    "LIN": "Materiales", "PLD": "Inmobiliario", "NEE": "Utilities",
}

# --- Paleta (instancia de referencia del skill de dataviz) --------------------------------------
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e6e6e6"
NEUTRAL = "#b3b3b3"
SEQ_BLUE = LinearSegmentedColormap.from_list(
    "seq_blue", ["#cce3fd", "#84b9f3", "#338ced", "#2370cd", "#0f4a96", "#0e3d7e"])
DIVERGING = LinearSegmentedColormap.from_list(  # azul ↔ gris neutro ↔ rojo
    "div_blue_red", ["#0f4a96", "#338ced", "#9dc8f7", "#efefef", "#f5a3a3", "#ec4647", "#a32021"])


# Estilo sobrio: marcas delgadas, rejilla y ejes recesivos, sin marco superior/derecho.
def setup_style() -> None:
    mpl.rcParams.update({
        "figure.dpi": 110, "figure.figsize": (11, 4.2), "figure.facecolor": "white",
        "axes.facecolor": "white", "axes.edgecolor": NEUTRAL, "axes.labelcolor": TEXT_2,
        "axes.titlecolor": TEXT, "axes.titlesize": 12, "axes.titleweight": "bold",
        "axes.titlelocation": "left", "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
        "axes.prop_cycle": mpl.cycler(color=[BLUE, ORANGE, AQUA]),
        "xtick.color": TEXT_2, "ytick.color": TEXT_2, "lines.linewidth": 1.4,
        "legend.frameon": False, "font.size": 10,
    })
    pd.set_option("display.float_format", lambda v: f"{v:,.4f}")
    pd.set_option("display.width", 140)


# --- Inflación (BEA, índice de precios PCE) ------------------------------------------------------
DOLLARS = "real"          # "real" (USD constantes, deflactados con PCE) o "nominal"
DEFLATOR = "DPCERG"       # PCE general; "DPCCRG" = subyacente (sin alimentos ni energía)
EXTRAP_MONTHS = 12        # meses recientes para extrapolar el PCE después del último dato publicado


# Índice PCE mensual (índice = primer día del mes, 2017 = 100) desde data/raw/bea_pce_monthly.csv.
def load_pce(series: str = DEFLATOR) -> pd.Series:
    pce = pd.read_csv(RAW / "bea_pce_monthly.csv", parse_dates=["ts"])
    if series not in set(pce["series_code"]):
        raise ValueError(f"{series} no está en bea_pce_monthly.csv (ejecuta `make data` con BEA_API_KEY)")
    return pce.loc[pce["series_code"] == series].set_index("ts")["value"].sort_index().rename(series)


# Mes base de los dólares constantes: el último mes con PCE publicado.
def base_month(series: str = DEFLATOR) -> pd.Timestamp:
    return load_pce(series).index.max()


# Etiqueta legible de la unidad de precio, p. ej. "USD reales de 2026-10" o "USD nominales".
def price_unit(dollars: str = DOLLARS, series: str = DEFLATOR) -> str:
    return f"USD reales de {base_month(series):%Y-%m}" if dollars == "real" else "USD nominales"


# PCE diario: el valor mensual es un promedio del mes, así que se ancla al día 15 y se interpola
# log-linealmente (inflación repartida de forma uniforme, sin saltos el primer día de cada mes).
# Después del último dato publicado se extrapola con el crecimiento medio de los últimos
# EXTRAP_MONTHS meses y se marca `extrapolado`. Ambas fechas se llevan a nanosegundos: `asi8`
# depende de la resolución (p. ej. MySQL entrega datetime64[s]) y mezclar unidades rompe la interpolación.
def daily_pce(dates: pd.DatetimeIndex, series: str = DEFLATOR) -> pd.DataFrame:
    monthly = load_pce(series)
    idx = pd.DatetimeIndex(monthly.index).as_unit("ns")
    anchors = pd.Series(np.log(monthly.values), index=idx + pd.Timedelta(days=14))
    days = pd.DatetimeIndex(pd.to_datetime(dates)).normalize().as_unit("ns")
    if days.min() < anchors.index.min():
        raise ValueError(f"Hay fechas antes del primer dato de PCE ({anchors.index.min().date()})")
    x = days.asi8.astype(float)
    logp = np.interp(x, anchors.index.asi8.astype(float), anchors.values)
    after = days > anchors.index.max()
    if after.any():
        slope = np.log(monthly).diff().tail(EXTRAP_MONTHS).mean() / 30.4375  # log por día
        elapsed = (days[after] - anchors.index.max()).days.to_numpy()
        logp[after] = anchors.iloc[-1] + slope * elapsed
    return pd.DataFrame({"pce": np.exp(logp), "extrapolado": after}, index=days)


# Datos limpios en formato largo (symbol, ts, value, volume, source, imputado, volumen_imputado).
# Con dollars="real" (por defecto) `value` queda en USD constantes del mes base
# (value_real = value_nominal × PCE_base / PCE_t) y se agregan `value_nominal`, `pce` y
# `pce_extrapolado`. El volumen (acciones) no se deflacta.
def load_long(source: str = SOURCE, stage: str = "interim", dollars: str = DOLLARS,
              series: str = DEFLATOR) -> pd.DataFrame:
    base = INTERIM if stage == "interim" else RAW
    df = pd.read_csv(base / f"{source}_daily.csv", parse_dates=["ts"])
    df = df.sort_values(["symbol", "ts"]).reset_index(drop=True)
    if dollars == "real":
        pce_base = load_pce(series).loc[base_month(series)]
        d = daily_pce(pd.DatetimeIndex(df["ts"].unique()), series)
        df = df.merge(d, left_on="ts", right_index=True, how="left")
        df["value_nominal"] = df["value"]
        df["value"] = df["value_nominal"] * pce_base / df["pce"]
        df = df.rename(columns={"extrapolado": "pce_extrapolado"})
    elif dollars != "nominal":
        raise ValueError("dollars debe ser 'real' o 'nominal'")
    return df


# Panel ancho de precios (índice = fecha, columnas = símbolo).
def prices(df: pd.DataFrame, col: str = "value") -> pd.DataFrame:
    return df.pivot(index="ts", columns="symbol", values=col).sort_index()


# Rendimientos logarítmicos diarios r_t = ln(P_t / P_{t-1}).
def log_returns(px: pd.DataFrame) -> pd.DataFrame:
    return np.log(px).diff().dropna(how="all")


# Cuadrícula de small multiples: una serie por panel con el resto en gris como contexto.
def small_multiples(wide: pd.DataFrame, title: str, ylabel: str = "", ncols: int = 4,
                    context: bool = True, sharey: bool = False, height: float = 2.1):
    cols = list(wide.columns)
    nrows = int(np.ceil(len(cols) / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(12, height * nrows), sharex=True, sharey=sharey)
    for ax, sym in zip(axes.flat, cols, strict=False):
        if context:
            ax.plot(wide.index, wide.values, color=GRID, linewidth=0.6)
        ax.plot(wide.index, wide[sym], color=BLUE, linewidth=1.1)
        ax.set_title(f"{sym} · {SECTORS.get(sym, '')}", fontsize=10)
        ax.set_ylabel(ylabel)
    for ax in list(axes.flat)[len(cols):]:
        ax.axis("off")
    span_years = (wide.index.max() - wide.index.min()).days / 365
    step = 10 if span_years > 30 else 2 if span_years > 4 else 1
    for ax in axes.flat:  # años espaciados para que no se encimen las etiquetas
        ax.xaxis.set_major_locator(mdates.YearLocator(step))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    fig.suptitle(title, x=0.01, ha="left", fontsize=13, fontweight="bold", color=TEXT)
    fig.tight_layout()
    return fig, axes


# Heatmap anotado (correlaciones, p-values, medias) con una sola escala de color.
def heatmap(mat: pd.DataFrame, title: str, cmap=DIVERGING, vmin=-1, vmax=1, fmt="{:.2f}",
            size=(8, 6.5), cbar_label: str = ""):
    fig, ax = plt.subplots(figsize=size)
    im = ax.imshow(mat.values, cmap=cmap, vmin=vmin, vmax=vmax, aspect="auto")
    ax.set_xticks(range(mat.shape[1]), mat.columns, rotation=45, ha="right")
    ax.set_yticks(range(mat.shape[0]), mat.index)
    ax.grid(False)
    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            v = mat.values[i, j]
            if np.isfinite(v):
                frac = (v - vmin) / (vmax - vmin)
                dark = frac > 0.8 or frac < 0.2
                ax.text(j, i, fmt.format(v), ha="center", va="center", fontsize=8,
                        color="white" if dark else TEXT)
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cb.set_label(cbar_label, color=TEXT_2)
    cb.outline.set_visible(False)
    ax.set_title(title)
    fig.tight_layout()
    return fig, ax
