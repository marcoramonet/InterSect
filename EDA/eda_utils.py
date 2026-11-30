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


# Datos limpios en formato largo (symbol, ts, value, volume, source, imputado, volumen_imputado).
def load_long(source: str = SOURCE, stage: str = "interim") -> pd.DataFrame:
    base = INTERIM if stage == "interim" else RAW
    df = pd.read_csv(base / f"{source}_daily.csv", parse_dates=["ts"])
    return df.sort_values(["symbol", "ts"]).reset_index(drop=True)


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
    for ax in axes.flat:  # años espaciados para que no se encimen las etiquetas
        ax.xaxis.set_major_locator(mdates.YearLocator(2 if span_years > 4 else 1))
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
