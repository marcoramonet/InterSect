"""Features y objetivos. La misma función se usa para entrenar y para servir.

Cada fila (symbol, ts) usa solo información disponible al cierre de `ts`. Los objetivos miran hacia
adelante: y_h = Σ r_{t+1..t+h} (rendimiento log real acumulado) y rv_h = Σ r²_{t+1..t+h}.
"""
import numpy as np
import pandas as pd

SIMBOLOS = ["CAT", "DIS", "HD", "IBM", "JNJ", "JPM", "KO", "LIN", "NEE", "PLD", "XOM"]
REZAGOS = 5
FEATURES = (
    [f"r_{k}" for k in range(REZAGOS)]
    + ["media_5", "media_21", "vol_5", "vol_21", "vol_63", "r2_5", "r2_22", "abs_r_0",
       "dlv_0", "dlv_1", "mkt_0", "mkt_1", "mkt_vol_21", "infl_aa", "dia_semana", "mes", "symbol"]
)
REQUERIDAS = [f"r_{k}" for k in range(REZAGOS)] + ["vol_63", "r2_22", "infl_aa"]


def _rolling(s: pd.Series, by: pd.Series, n: int, how: str) -> pd.Series:
    return s.groupby(by, sort=False).transform(lambda x: getattr(x.rolling(n), how)())


# Panel de features a partir del DataFrame largo deflactado (symbol, ts, value, volume, pce, ...).
# Conserva value, value_nominal y pce para reconstruir precios. Descarta filas sin historia suficiente.
def construir(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["symbol", "ts"]).reset_index(drop=True)
    sym = df["symbol"]
    df["r"] = np.log(df["value"]).groupby(sym, sort=False).diff()
    for k in range(REZAGOS):
        df[f"r_{k}"] = df["r"].groupby(sym, sort=False).shift(k)
    r2 = df["r"] ** 2
    df["media_5"] = _rolling(df["r"], sym, 5, "mean")
    df["media_21"] = _rolling(df["r"], sym, 21, "mean")
    for n in (5, 21, 63):
        df[f"vol_{n}"] = _rolling(df["r"], sym, n, "std")
    df["r2_5"] = _rolling(r2, sym, 5, "mean")
    df["r2_22"] = _rolling(r2, sym, 22, "mean")
    df["abs_r_0"] = df["r"].abs()

    lv = np.log1p(pd.to_numeric(df["volume"], errors="coerce").clip(lower=0))
    df["dlv_0"] = lv.groupby(sym, sort=False).diff().replace([np.inf, -np.inf], np.nan)
    df["dlv_1"] = df["dlv_0"].groupby(sym, sort=False).shift(1)

    # Factor de mercado: rendimiento medio del resto de las emisoras el mismo día.
    tot = df.groupby("ts")["r"].transform("sum")
    n = df.groupby("ts")["r"].transform("count")
    df["mkt_0"] = ((tot - df["r"]) / (n - 1)).where(n > 1)
    df["mkt_1"] = df["mkt_0"].groupby(sym, sort=False).shift(1)
    diario = df.groupby("ts")["r"].mean().sort_index()
    df["mkt_vol_21"] = df["ts"].map(diario.rolling(21).std())

    df["infl_aa"] = np.log(df["pce"]).groupby(sym, sort=False).diff(252)
    df["dia_semana"] = df["ts"].dt.day_of_week
    df["mes"] = df["ts"].dt.month
    df["symbol"] = pd.Categorical(df["symbol"], categories=SIMBOLOS)
    return df.dropna(subset=REQUERIDAS).reset_index(drop=True)


# Agrega y_h y rv_h (h = 1..H) con los rendimientos futuros de la misma emisora; NaN si faltan sesiones.
# Debe llamarse sobre el panel completo (antes de filtrar filas) para que el futuro esté disponible.
def agregar_objetivos(panel: pd.DataFrame, horizontes: int) -> pd.DataFrame:
    panel = panel.copy()
    sym = panel["symbol"]
    fut = [panel["r"].groupby(sym, sort=False, observed=True).shift(-k) for k in range(1, horizontes + 1)]
    y = rv = 0.0
    for h, f in enumerate(fut, start=1):
        y = y + f
        rv = rv + f ** 2
        panel[f"y_{h}"] = y
        panel[f"rv_{h}"] = rv
    return panel


# Matriz de features (con `symbol` categórico estable) para los modelos de boosting.
def matriz(panel: pd.DataFrame) -> pd.DataFrame:
    X = panel[FEATURES].copy()
    X["symbol"] = pd.Categorical(X["symbol"].astype(str), categories=SIMBOLOS)
    return X
