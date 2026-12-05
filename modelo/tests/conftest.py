import numpy as np
import pandas as pd
import pytest

SIMS = ["IBM", "KO", "XOM"]


# PCE mensual sintético: 3% anual desde 1999.
@pytest.fixture
def pce() -> pd.Series:
    idx = pd.date_range("1999-01-01", "2024-06-01", freq="MS")
    return pd.Series(100 * 1.03 ** (np.arange(len(idx)) / 12), index=idx, name="DPCERG")


# Precios nominales sintéticos (GARCH-ish) en días hábiles para 3 emisoras.
def hacer_precios(n: int = 900, seed: int = 0, inicio: str = "2020-01-02") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dias = pd.bdate_range(inicio, periods=n)
    filas = []
    for k, sym in enumerate(SIMS):
        s2, r = 1e-4, np.empty(n)
        for t in range(n):
            r[t] = np.sqrt(s2) * rng.standard_t(6) / np.sqrt(1.5)
            s2 = 2e-6 + 0.08 * r[t] ** 2 + 0.9 * s2
        px = (50 + 20 * k) * np.exp(np.cumsum(r))
        vol = rng.integers(1_000, 5_000, n)
        filas.append(pd.DataFrame({"symbol": sym, "ts": dias, "value": px, "volume": vol}))
    return pd.concat(filas, ignore_index=True)


@pytest.fixture
def precios() -> pd.DataFrame:
    return hacer_precios()
