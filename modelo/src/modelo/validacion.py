"""Walk-forward (ventana expansiva, reentrenamiento anual), métricas y calibración de intervalos."""
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
from loguru import logger

from modelo import modelos as M

NIVELES = {"80": (0.10, 0.90), "95": (0.025, 0.975)}
BURN_IN_ANIOS = 3  # historia previa que recibe GARCH para filtrar la varianza antes de cada fold


@dataclass
class Fold:
    nombre: str
    inicio: pd.Timestamp  # primera fecha de prueba
    fin: pd.Timestamp     # fecha de prueba exclusiva


# Quita, por emisora, las últimas H filas antes de `corte`: sus objetivos usarían precios ≥ corte.
def purgar(panel: pd.DataFrame, corte: pd.Timestamp, H: int) -> pd.DataFrame:
    antes = panel[panel["ts"] < corte]
    pos = antes.groupby("symbol", observed=True).cumcount(ascending=False)
    return antes[pos >= H]


# Un fold por año desde `inicio_val` hasta el año del holdout (el último se corta en el holdout).
def folds(inicio_val: int, inicio_holdout: date) -> list[Fold]:
    hold = pd.Timestamp(inicio_holdout)
    out = []
    for anio in range(inicio_val, hold.year + 1):
        ini, fin = pd.Timestamp(anio, 1, 1), min(pd.Timestamp(anio + 1, 1, 1), hold)
        if ini < fin:
            out.append(Fold(str(anio), ini, fin))
    return out


# Entrena todos los candidatos con los datos previos al fold y predice el fold. Train y prueba se
# purgan: ningún objetivo usa precios posteriores al inicio (train) o al fin (prueba) del fold.
# Devuelve un DataFrame largo por (symbol, ts, h) con y, rv y una columna por modelo (mu_* y var_*).
def evaluar_fold(panel: pd.DataFrame, fold: Fold, H: int, crear) -> pd.DataFrame:
    train = purgar(panel, fold.inicio, H)
    prueba = purgar(panel, fold.fin, H)
    prueba = prueba[prueba["ts"] >= fold.inicio]
    contexto = panel[(panel["ts"] >= fold.inicio - pd.DateOffset(years=BURN_IN_ANIOS))
                     & (panel["ts"] < fold.fin)]
    cols = {}
    for nombre in [*M.CENTRO, *M.VOLATILIDAD]:
        m = crear(nombre).fit(train, H)
        if nombre == "GARCH":  # necesita la historia previa para filtrar la varianza
            pred = pd.DataFrame(m.predict(contexto), index=contexto.index).loc[prueba.index].to_numpy()
        else:
            pred = m.predict(prueba)
        cols[("mu_" if nombre in M.CENTRO else "var_") + nombre] = pred
    logger.info("fold {}: train {:,} filas, prueba {:,}", fold.nombre, len(train), len(prueba))
    return a_largo(prueba, cols, H, fold.nombre)


# Pasa predicciones (n, H) por modelo a formato largo (symbol, ts, fold, h, y, rv, mu_*, var_*).
def a_largo(prueba: pd.DataFrame, cols: dict[str, np.ndarray], H: int, fold: str) -> pd.DataFrame:
    partes = []
    for h in range(1, H + 1):
        d = pd.DataFrame({"symbol": prueba["symbol"].astype(str).to_numpy(),
                          "ts": prueba["ts"].to_numpy(), "fold": fold, "h": h,
                          "y": prueba[f"y_{h}"].to_numpy(), "rv": prueba[f"rv_{h}"].to_numpy()})
        for k, v in cols.items():
            d[k] = v[:, h - 1]
        partes.append(d.dropna(subset=["y"]))
    return pd.concat(partes, ignore_index=True)


# ---------------------------------------------------------------- métricas
def qlike(rv: np.ndarray, var: np.ndarray) -> float:
    var = np.maximum(var, M.PISO_VAR)
    return float(np.mean(rv / var + np.log(var)))  # Patton (2011); admite rv = 0


# Precisión direccional; μ = 0 cuenta como "sube" (equivale a la regla ingenua "siempre sube").
def direccion(y: np.ndarray, mu: np.ndarray) -> float:
    return float(np.mean(np.where(mu >= 0, 1, -1) == np.where(y >= 0, 1, -1)))


# Métricas por h (y "global" = promedio de h) para todos los modelos de centro y volatilidad.
def metricas(pred: pd.DataFrame) -> dict:
    out = {}
    for h, d in [*pred.groupby("h"), ("global", None)]:
        if d is None:
            continue
        y, rv = d["y"].to_numpy(), d["rv"].to_numpy()
        rmse_rw = float(np.sqrt(np.mean(y ** 2)))
        q_ref = qlike(rv, d["var_Vol21"].to_numpy())
        centro = {k[3:]: {"mae": float(np.mean(np.abs(y - d[k]))),
                          "rmse": float(np.sqrt(np.mean((y - d[k]) ** 2))),
                          "theil_u": float(np.sqrt(np.mean((y - d[k]) ** 2)) / rmse_rw),
                          "direccion": direccion(y, d[k].to_numpy())}
                  for k in d if k.startswith("mu_")}
        vol = {k[4:]: {"qlike": qlike(rv, d[k].to_numpy()),
                       "qlike_vs_vol21": qlike(rv, d[k].to_numpy()) - q_ref,
                       "rmse_vol": float(np.sqrt(np.mean((np.sqrt(rv) - np.sqrt(d[k])) ** 2)))}
               for k in d if k.startswith("var_")}
        out[f"h{h}"] = {"n": int(len(d)), "centro": centro, "volatilidad": vol}
    hs = [k for k in out if k.startswith("h")]
    prom = lambda grupo, modelo, met: float(np.mean([out[k][grupo][modelo][met] for k in hs]))  # noqa: E731
    first = out[hs[0]]
    out["promedio_h"] = {
        "centro": {m: {met: prom("centro", m, met) for met in v} for m, v in first["centro"].items()},
        "volatilidad": {m: {met: prom("volatilidad", m, met) for met in v}
                        for m, v in first["volatilidad"].items()}}
    return out


# Campeones: centro = menor Theil's U promedio (RW si nadie baja de 1); volatilidad = menor QLIKE
# promedio relativo a Vol21.
def campeones(met: dict) -> tuple[str, str]:
    c = met["promedio_h"]["centro"]
    centro = min(c, key=lambda m: c[m]["theil_u"])
    if c[centro]["theil_u"] >= 1:
        centro = "RW"
    v = met["promedio_h"]["volatilidad"]
    return centro, min(v, key=lambda m: v[m]["qlike_vs_vol21"])


# ---------------------------------------------------------------- calibración
# Cuantiles empíricos por h de z = (y − μ) / σ con los campeones: intervalos = μ + σ·q.
def calibrar(pred: pd.DataFrame, centro: str, vol: str) -> dict:
    out = {}
    for h, d in pred.groupby("h"):
        z = (d["y"] - d[f"mu_{centro}"]) / np.sqrt(np.maximum(d[f"var_{vol}"], M.PISO_VAR))
        out[str(h)] = {nivel: [float(z.quantile(lo)), float(z.quantile(hi))]
                       for nivel, (lo, hi) in NIVELES.items()}
    return out


# Cobertura y ancho medio de los intervalos calibrados (en rendimiento log) por h.
def cobertura(pred: pd.DataFrame, centro: str, vol: str, cal: dict) -> dict:
    out = {}
    for h, d in pred.groupby("h"):
        mu, s = d[f"mu_{centro}"], np.sqrt(np.maximum(d[f"var_{vol}"], M.PISO_VAR))
        out[f"h{h}"] = {}
        for nivel, (qlo, qhi) in cal[str(h)].items():
            lo, hi = mu + s * qlo, mu + s * qhi
            out[f"h{h}"][nivel] = {"cobertura": float(((d["y"] >= lo) & (d["y"] <= hi)).mean()),
                                   "ancho_medio": float((hi - lo).mean())}
    return out


# Métricas por emisora del campeón de centro (U vs RW) y de volatilidad (QLIKE vs Vol21), h = 1.
def por_emisora(pred: pd.DataFrame, centro: str, vol: str) -> dict:
    d1 = pred[pred["h"] == 1]
    out = {}
    for sym, d in d1.groupby("symbol"):
        y = d["y"].to_numpy()
        u = np.sqrt(np.mean((y - d[f"mu_{centro}"]) ** 2)) / np.sqrt(np.mean(y ** 2))
        dq = qlike(d["rv"].to_numpy(), d[f"var_{vol}"].to_numpy()) - qlike(d["rv"].to_numpy(),
                                                                         d["var_Vol21"].to_numpy())
        out[sym] = {"theil_u": float(u), "qlike_vs_vol21": float(dq), "n": int(len(d))}
    return out
