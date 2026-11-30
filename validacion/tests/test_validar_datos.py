import pandas as pd
import pandera.pandas as pa
import pytest

from validar_datos import SYMBOLS, build_schema, cross_source, validate_file, warnings_for

TODAY = pd.Timestamp("2024-03-01")


# Panel válido: todos los símbolos, 20 sesiones hábiles, precios suaves.
def make_panel(n=20) -> pd.DataFrame:
    days = pd.bdate_range("2024-01-02", periods=n)
    rows = [{"symbol": s, "ts": d, "value": 100.0 + i * 0.5 + k, "volume": 1_000_000,
             "source": "yfinance"} for k, s in enumerate(SYMBOLS) for i, d in enumerate(days)]
    return pd.DataFrame(rows)


def failed_checks(df, source="yfinance") -> set[str]:
    with pytest.raises(pa.errors.SchemaErrors) as exc:
        build_schema(source, TODAY).validate(df, lazy=True)
    return set(exc.value.failure_cases["check"].astype(str))


def test_valid_panel_passes():
    build_schema("yfinance", TODAY).validate(make_panel(), lazy=True)


# Tipos: un precio no numérico no puede coercionarse a float.
def test_type_error_on_non_numeric_price():
    df = make_panel().astype({"value": object})
    df.loc[0, "value"] = "abc"
    assert any("float" in c or "coerce" in c for c in failed_checks(df))


@pytest.mark.parametrize("col,val,msg", [
    ("value", -1.0, "precio no positivo"),
    ("value", 1e9, "precio >"),
    ("volume", -5, "volumen negativo"),
    ("symbol", "AAPL", "símbolo fuera del catálogo"),
    ("source", "finnhub", "proveedor no esperado"),
    ("ts", pd.Timestamp("2017-12-29"), "fecha anterior"),
    ("ts", pd.Timestamp("2030-01-02"), "fecha en el futuro"),
    ("ts", pd.Timestamp("2024-01-06"), "fin de semana"),
])
def test_nominal_ranges(col, val, msg):
    df = make_panel()
    df.loc[5, col] = val
    assert any(msg in c for c in failed_checks(df))


def test_duplicates_and_nulls():
    df = pd.concat([make_panel(), make_panel().head(1)], ignore_index=True)
    assert any("unique" in c or "duplicate" in c.lower() for c in failed_checks(df))
    df = make_panel()
    df.loc[3, "value"] = None
    assert any("not_nullable" in c for c in failed_checks(df))


# Congruencia temporal: un salto de precio de 3x y un hueco de 2 semanas son errores.
def test_series_congruence():
    df = make_panel()
    df.loc[10, "value"] *= 3
    assert any("rendimiento diario" in c for c in failed_checks(df))
    df = make_panel()
    df = df[~df["ts"].between("2024-01-10", "2024-01-22") | (df["symbol"] != "IBM")]
    assert any("hueco" in c for c in failed_checks(df))


def test_missing_symbol_and_extra_column():
    assert any("faltan símbolos" in c for c in failed_checks(make_panel().query("symbol != 'KO'")))
    assert any("column_in_schema" in c for c in failed_checks(make_panel().assign(extra=1)))


# Avisos: movimiento de 20% y volumen nulo se reportan sin fallar el esquema.
def test_warnings():
    df = make_panel().astype({"volume": "Int64"})
    df.loc[10, "value"] *= 1.2
    df.loc[11, "volume"] = pd.NA
    checks = {w["check"] for w in warnings_for(df, TODAY)}
    assert any("rendimiento" in c for c in checks) and "volumen nulo" in checks


def test_cross_source_detects_mismatch():
    a, b = make_panel(), make_panel()
    b.loc[0, "value"] *= 1.05
    (res,) = cross_source({"a": a, "b": b})
    assert res["casos_sobre_tolerancia"] == 1 and res["dif_rel_max"] == pytest.approx(0.05 / 1.05, rel=1e-3)


def test_validate_file_roundtrip(tmp_path):
    path = tmp_path / "yfinance_daily.csv"
    make_panel().to_csv(path, index=False)
    res, df = validate_file(path, "yfinance", TODAY)
    assert res["valido"] and df is not None and res["perfil"]["simbolos"] == len(SYMBOLS)


# Salida de limpieza/: las banderas de imputación son columnas opcionales válidas.
def test_interim_flags_accepted():
    df = make_panel().assign(imputado=False, volumen_imputado=False)
    build_schema("yfinance", TODAY).validate(df, lazy=True)
    assert any("column_in_schema" in c for c in failed_checks(make_panel().assign(otra=1)))
