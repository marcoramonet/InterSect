import numpy as np
import pandas as pd
import pytest

from limpiar_datos import SYMBOLS, clean, impute_iterative_midpoint, trading_days


# Ejemplo del método: hueco de 3 entre 10 y 18 → 14, 16, 17.
def test_iterative_midpoint_formula():
    s = pd.Series([10, np.nan, np.nan, np.nan, 18, 20], dtype=float)
    vals, flag = impute_iterative_midpoint(s)
    assert vals.tolist() == [10, 14, 16, 17, 18, 20]
    assert flag.tolist() == [False, True, True, True, False, False]


# Bordes y huecos mayores a max_gap no se imputan.
def test_edges_and_long_gaps_untouched():
    s = pd.Series([np.nan, 1, np.nan, np.nan, 3, np.nan], dtype=float)
    vals, flag = impute_iterative_midpoint(s, max_gap=1)
    assert np.isnan(vals[0]) and np.isnan(vals[2]) and np.isnan(vals[5])
    assert not flag.any()


# Calendario NYSE: el 4 de julio y fines de semana no son sesiones.
def test_trading_days_excludes_holidays_and_weekends():
    days = trading_days(pd.Timestamp("2024-07-01"), pd.Timestamp("2024-07-08"))
    assert [d.day for d in days] == [1, 2, 3, 5, 8]


def make_raw(sessions: pd.DatetimeIndex) -> pd.DataFrame:
    return pd.DataFrame([{"symbol": s, "ts": d, "value": 100.0 + i, "volume": 1000 + i, "source": "yfinance"}
                         for s in SYMBOLS for i, d in enumerate(sessions)])


def test_clean_end_to_end():
    sessions = trading_days(pd.Timestamp("2024-07-01"), pd.Timestamp("2024-07-12"))
    raw = make_raw(sessions)
    # Falta un día de trading de IBM (se debe imputar).
    raw = raw[~((raw.symbol == "IBM") & (raw.ts == pd.Timestamp("2024-07-03")))]
    extra = pd.DataFrame([
        {"symbol": " ko ", "ts": "2024-07-06", "value": 1.0, "volume": 1, "source": "yfinance"},   # sábado
        {"symbol": "JPM", "ts": "2024-07-04", "value": 1.0, "volume": 1, "source": "yfinance"},    # feriado
        {"symbol": "AAPL", "ts": "2024-07-05", "value": 1.0, "volume": 1, "source": "yfinance"},   # fuera de catálogo
        {"symbol": "KO", "ts": "2024-07-08", "value": 999.0, "volume": 1, "source": " YFinance"},  # duplicado
    ])
    out, stats = clean(pd.concat([raw, extra], ignore_index=True))

    assert len(out) == len(SYMBOLS) * len(sessions)
    assert not out["ts"].dt.day_of_week.ge(5).any() and pd.Timestamp("2024-07-04") not in set(out["ts"])
    ibm = out[(out.symbol == "IBM")].set_index("ts")
    # 2 jul = 101, 5 jul = 103 → 3 jul = 102 (sesión del 4 jul no existe).
    assert ibm.loc["2024-07-03", "value"] == pytest.approx(102.0) and ibm.loc["2024-07-03", "imputado"]
    assert ibm.loc["2024-07-03", "volume"] == 1002 and ibm.loc["2024-07-03", "source"] == "yfinance"
    assert out.loc[(out.symbol == "KO") & (out.ts == "2024-07-08"), "value"].item() == 999.0
    assert stats["precios_imputados"] == 1 and stats["duplicados"] == 1
    assert stats["filas_en_dias_sin_trading_o_fuera_de_rango"] == 2
    assert stats["filas_sin_clave_o_fuera_de_catalogo"] == 1


# Precio imposible → faltante → imputado; volumen nulo al final se conserva.
def test_invalid_price_imputed_and_trailing_volume_kept():
    sessions = trading_days(pd.Timestamp("2024-07-01"), pd.Timestamp("2024-07-12"))
    raw = make_raw(sessions)
    raw.loc[(raw.symbol == "CAT") & (raw.ts == sessions[2]), "value"] = -5
    raw.loc[raw.ts == sessions[-1], "volume"] = np.nan
    out, stats = clean(raw)
    cat = out[out.symbol == "CAT"].set_index("ts")
    assert cat.loc[sessions[2], "imputado"] and cat.loc[sessions[2], "value"] > 0
    assert stats["volumen_nulo_restante"] == len(SYMBOLS) and stats["filas_sin_precio_eliminadas"] == 0
