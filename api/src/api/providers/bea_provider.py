"""Cliente mínimo del API de BEA (https://apps.bea.gov/api/) para índices de precios (inflación USD).

Requiere una UserID gratuita: https://apps.bea.gov/api/signup/ → variable BEA_API_KEY.
Usa solo la biblioteca estándar (urllib) para no agregar dependencias a la imagen.
"""
import json
import time
from collections.abc import Callable
from datetime import date
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import pandas as pd

BEA_URL = "https://apps.bea.gov/api/data/"
# NIPA Tabla 2.8.4: índices de precios del gasto en consumo personal (PCE), mensual, 2017=100.
PCE_TABLE = "T20804"
PCE_SERIES = {
    "DPCERG": "PCE (índice de precios del gasto en consumo personal)",
    "DPCCRG": "PCE subyacente (sin alimentos ni energía)",
}


class BeaError(RuntimeError):
    """Error devuelto por el API de BEA (clave inválida, parámetros, límite de uso…)."""


# "2018M01" → date(2018, 1, 1); también acepta trimestral "2018Q2" y anual "2018".
def parse_period(period: str) -> date:
    if "M" in period:
        y, m = period.split("M")
        return date(int(y), int(m), 1)
    if "Q" in period:
        y, q = period.split("Q")
        return date(int(y), (int(q) - 1) * 3 + 1, 1)
    return date(int(period), 1, 1)


# Extrae las series pedidas de la respuesta JSON de GetData; lanza BeaError si BEA reporta error.
def parse_response(payload: dict, series: dict[str, str]) -> pd.DataFrame:
    api = payload.get("BEAAPI", {})
    results = api.get("Results", {})
    if isinstance(results, list):  # algunas respuestas envuelven Results en una lista
        results = results[0] if results else {}
    error = api.get("Error") or results.get("Error")
    if error:
        detail = error.get("APIErrorDescription") or error.get("ErrorDetail") or error
        raise BeaError(f"BEA: {detail}")
    rows = [
        {"ts": parse_period(r["TimePeriod"]), "series_code": r["SeriesCode"],
         "series": series[r["SeriesCode"]], "line": int(r["LineNumber"]),
         "value": float(str(r["DataValue"]).replace(",", "")), "unit": r.get("CL_UNIT", "")}
        for r in results.get("Data", []) if r.get("SeriesCode") in series
    ]
    if not rows:
        codes = sorted({r.get("SeriesCode") for r in results.get("Data", [])})
        raise BeaError(f"BEA: ninguna de {list(series)} en la respuesta; series disponibles: {codes[:20]}")
    return pd.DataFrame(rows).sort_values(["series_code", "ts"]).reset_index(drop=True)


# Cliente HTTP; `opener` es inyectable para probar sin red.
class BeaClient:
    def __init__(self, api_key: str, timeout: float = 60, opener: Callable = urlopen):
        if not api_key:
            raise BeaError("Falta BEA_API_KEY (regístrate en https://apps.bea.gov/api/signup/)")
        self._key, self._timeout, self._open = api_key, timeout, opener

    # Llama GetData del dataset NIPA y devuelve el JSON crudo.
    # `years=None` sends Year=ALL (every year BEA publishes; PCE monthly starts in 1959).
    def nipa(self, table: str, frequency: str, years: list[int] | None = None) -> dict:
        query = urlencode({
            "UserID": self._key, "method": "GetData", "datasetname": "NIPA", "TableName": table,
            "Frequency": frequency, "Year": "ALL" if years is None else ",".join(map(str, years)),
            "ResultFormat": "JSON",
        })
        for attempt in range(3):  # BEA answers 503 intermittently; retry with a short backoff
            try:
                with self._open(f"{BEA_URL}?{query}", timeout=self._timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except HTTPError as exc:
                if exc.code < 500 or attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))

    # Índices de precios PCE mensuales (general y subyacente); sin start_year pide Year=ALL.
    def pce_price_index(self, start_year: int | None = None, end_year: int | None = None) -> pd.DataFrame:
        years = None if start_year is None else list(range(start_year, (end_year or date.today().year) + 1))
        return parse_response(self.nipa(PCE_TABLE, "M", years), PCE_SERIES)
