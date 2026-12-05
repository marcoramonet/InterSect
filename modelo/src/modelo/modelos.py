"""Modelos candidatos. Todos comparten la interfaz `fit(panel, H)` / `predict(panel) -> array (n, H)`.

Centro (μ_h = rendimiento log real esperado a h sesiones): RandomWalk, MediaHistorica, AR1, Boosting.
Volatilidad (σ²_h = varianza del rendimiento acumulado a h sesiones): Vol21, HAR, GARCH, BoostingVol.
"""
import warnings

import numpy as np
import pandas as pd
from arch import arch_model
from sklearn.ensemble import HistGradientBoostingRegressor

from modelo.features import matriz

PISO_VAR = 1e-6  # piso de varianza diaria (σ = 0.1%) para tomar logaritmos con r² = 0
GARCH_ESCALA = 100.0  # GARCH se estima en rendimientos porcentuales (mejor condicionamiento)


def _hgb(semilla: int) -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(
        loss="squared_error", learning_rate=0.05, max_iter=200, max_leaf_nodes=15,
        min_samples_leaf=500, l2_regularization=1.0, categorical_features="from_dtype",
        early_stopping=False, random_state=semilla)


def _ols(X: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.linalg.lstsq(np.column_stack([np.ones(len(X)), X]), y, rcond=None)[0]


# ---------------------------------------------------------------- centro
class RandomWalk:
    nombre = "RW"

    def fit(self, panel: pd.DataFrame, H: int):
        self.H = H
        return self

    def predict(self, panel: pd.DataFrame) -> np.ndarray:
        return np.zeros((len(panel), self.H))


# Rendimiento medio histórico por emisora × h.
class MediaHistorica:
    nombre = "Media"

    def fit(self, panel: pd.DataFrame, H: int):
        self.H = H
        self.medias = panel.groupby("symbol", observed=True)["r"].mean().to_dict()
        self.global_ = float(panel["r"].mean())
        return self

    def predict(self, panel: pd.DataFrame) -> np.ndarray:
        m = panel["symbol"].astype(str).map(self.medias).fillna(self.global_).to_numpy()
        return np.outer(m, np.arange(1, self.H + 1))


# AR(1) directo por emisora y horizonte: y_h = a + b·r_t (MCO).
class AR1:
    nombre = "AR1"

    def fit(self, panel: pd.DataFrame, H: int):
        self.H = H
        self.coef: dict[str, list] = {}
        for sym, g in panel.groupby("symbol", observed=True):
            self.coef[str(sym)] = [
                _ols(g.loc[ok, ["r_0"]].to_numpy(), g.loc[ok, f"y_{h}"].to_numpy()).tolist()
                for h in range(1, H + 1) for ok in [g[f"y_{h}"].notna()]]
        return self

    def predict(self, panel: pd.DataFrame) -> np.ndarray:
        out = np.zeros((len(panel), self.H))
        syms = panel["symbol"].astype(str).to_numpy()
        r0 = panel["r_0"].to_numpy()
        for sym, coefs in self.coef.items():
            m = syms == sym
            for h, (a, b) in enumerate(coefs):
                out[m, h] = a + b * r0[m]
        return out


# Boosting global (las 11 emisoras), un modelo por h; objetivo recortado al 0.5%–99.5% (colas pesadas).
class Boosting:
    nombre = "Boosting"

    def __init__(self, semilla: int = 0):
        self.semilla = semilla

    def fit(self, panel: pd.DataFrame, H: int):
        self.H = H
        self.modelos = []
        for h in range(1, H + 1):
            ok = panel[f"y_{h}"].notna()
            y = panel.loc[ok, f"y_{h}"]
            y = y.clip(y.quantile(0.005), y.quantile(0.995))
            self.modelos.append(_hgb(self.semilla).fit(matriz(panel.loc[ok]), y))
        return self

    def predict(self, panel: pd.DataFrame) -> np.ndarray:
        X = matriz(panel)
        return np.column_stack([m.predict(X) for m in self.modelos])


# ---------------------------------------------------------------- volatilidad
# Ingenua: σ²_h = h · (volatilidad móvil de 21 sesiones)².
class Vol21:
    nombre = "Vol21"

    def fit(self, panel: pd.DataFrame, H: int):
        self.H = H
        return self

    def predict(self, panel: pd.DataFrame) -> np.ndarray:
        v = np.maximum(panel["vol_21"].to_numpy() ** 2, PISO_VAR)
        return np.outer(v, np.arange(1, self.H + 1))


def _log_rv(panel: pd.DataFrame, h: int) -> pd.Series:
    return np.log(np.maximum(panel[f"rv_{h}"] / h, PISO_VAR))


# HAR-RV (Corsi 2009) en logaritmos, agrupado: log(rv_h/h) ~ log r²_t + log r²_5 + log r²_22.
# Se corrige el sesgo de volver de logaritmos con el factor de smearing de Duan.
class HAR:
    nombre = "HAR"

    @staticmethod
    def _X(panel: pd.DataFrame) -> np.ndarray:
        cols = [panel["r_0"] ** 2, panel["r2_5"], panel["r2_22"]]
        return np.column_stack([np.log(np.maximum(c.to_numpy(), PISO_VAR)) for c in cols])

    def fit(self, panel: pd.DataFrame, H: int):
        self.H = H
        self.coef, self.smear = [], []
        X = self._X(panel)
        for h in range(1, H + 1):
            ok = panel[f"rv_{h}"].notna().to_numpy()
            y = _log_rv(panel.loc[ok], h).to_numpy()
            b = _ols(X[ok], y)
            res = y - (b[0] + X[ok] @ b[1:])
            self.coef.append(b.tolist())
            self.smear.append(float(np.mean(np.exp(res))))
        return self

    def predict(self, panel: pd.DataFrame) -> np.ndarray:
        X = self._X(panel)
        cols = [h * s * np.exp(b[0] + X @ np.asarray(b[1:]))
                for h, (b, s) in enumerate(zip(self.coef, self.smear, strict=True), start=1)]
        return np.column_stack(cols)


# Boosting global sobre log(rv_h/h), con smearing.
class BoostingVol:
    nombre = "BoostingVol"

    def __init__(self, semilla: int = 0):
        self.semilla = semilla

    def fit(self, panel: pd.DataFrame, H: int):
        self.H = H
        self.modelos, self.smear = [], []
        for h in range(1, H + 1):
            ok = panel[f"rv_{h}"].notna()
            X, y = matriz(panel.loc[ok]), _log_rv(panel.loc[ok], h)
            m = _hgb(self.semilla).fit(X, y)
            self.modelos.append(m)
            self.smear.append(float(np.mean(np.exp(y - m.predict(X)))))
        return self

    def predict(self, panel: pd.DataFrame) -> np.ndarray:
        X = matriz(panel)
        return np.column_stack([h * s * np.exp(m.predict(X)) for h, (m, s)
                                in enumerate(zip(self.modelos, self.smear, strict=True), start=1)])


# GARCH(1,1) con innovaciones t de Student, por emisora, estimado con los últimos `anios` años.
# predict filtra la varianza con los parámetros fijos sobre la historia del panel y pronostica h = 1..H
# desde cada origen; el panel debe traer historia previa suficiente (burn-in) para cada emisora.
class GARCH:
    nombre = "GARCH"

    def __init__(self, anios: int = 20):
        self.anios = anios

    @staticmethod
    def _modelo(r: pd.Series):
        return arch_model(r * GARCH_ESCALA, mean="Constant", vol="GARCH", p=1, q=1, dist="t",
                          rescale=False)

    def fit(self, panel: pd.DataFrame, H: int):
        self.H = H
        self.params: dict[str, dict] = {}
        desde = panel["ts"].max() - pd.DateOffset(years=self.anios)
        for sym, g in panel.groupby("symbol", observed=True):
            r = g.loc[g["ts"] >= desde, "r"].reset_index(drop=True)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                res = self._modelo(r).fit(disp="off")
            self.params[str(sym)] = res.params.to_dict()
        return self

    def predict(self, panel: pd.DataFrame) -> np.ndarray:
        out = np.full((len(panel), self.H), np.nan)
        syms = panel["symbol"].astype(str).to_numpy()
        for sym, params in self.params.items():
            idx = np.flatnonzero(syms == sym)
            if len(idx) == 0:
                continue
            g = panel.iloc[idx].sort_values("ts")
            fc = self._modelo(g["r"].reset_index(drop=True)).forecast(
                pd.Series(params), horizon=self.H, start=0, reindex=False)
            var = np.cumsum(fc.variance.to_numpy(), axis=1) / GARCH_ESCALA ** 2
            out[panel.index.get_indexer(g.index)] = var
        return out


CENTRO = {"RW": RandomWalk, "Media": MediaHistorica, "AR1": AR1, "Boosting": Boosting}
VOLATILIDAD = {"Vol21": Vol21, "HAR": HAR, "GARCH": GARCH, "BoostingVol": BoostingVol}


# Instancia un modelo por nombre con la configuración del proyecto.
def crear(nombre: str, semilla: int = 0, garch_anios: int = 20):
    if nombre in ("Boosting", "BoostingVol"):
        return {**CENTRO, **VOLATILIDAD}[nombre](semilla=semilla)
    if nombre == "GARCH":
        return GARCH(anios=garch_anios)
    return {**CENTRO, **VOLATILIDAD}[nombre]()
