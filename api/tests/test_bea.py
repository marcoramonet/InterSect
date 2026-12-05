import io
import json
from datetime import date
from urllib.parse import parse_qs, urlparse

import pytest

from api.providers.bea_provider import PCE_SERIES, BeaClient, BeaError, parse_period, parse_response


def payload(rows=None, error=None):
    results = {"Data": rows or []}
    if error:
        results["Error"] = error
    return {"BEAAPI": {"Request": {}, "Results": results}}


ROWS = [
    {"TableName": "T20804", "SeriesCode": "DPCERG", "LineNumber": "1", "TimePeriod": "2024M01",
     "CL_UNIT": "Fisher Price Index", "DataValue": "122.155"},
    {"TableName": "T20804", "SeriesCode": "DPCCRG", "LineNumber": "25", "TimePeriod": "2024M01",
     "CL_UNIT": "Fisher Price Index", "DataValue": "1,121.5"},
    {"TableName": "T20804", "SeriesCode": "DGDSRG", "LineNumber": "2", "TimePeriod": "2024M01",
     "CL_UNIT": "Fisher Price Index", "DataValue": "118.0"},
]


def test_parse_period():
    assert parse_period("2018M01") == date(2018, 1, 1)
    assert parse_period("2018M12") == date(2018, 12, 1)
    assert parse_period("2020Q3") == date(2020, 7, 1)
    assert parse_period("2021") == date(2021, 1, 1)


# Keeps only the requested series, parses thousands separators and dates.
def test_parse_response_filters_series():
    df = parse_response(payload(ROWS), PCE_SERIES)
    assert sorted(df["series_code"]) == ["DPCCRG", "DPCERG"]
    assert df.set_index("series_code").loc["DPCCRG", "value"] == 1121.5
    assert (df["ts"] == date(2024, 1, 1)).all() and list(df.columns) == [
        "ts", "series_code", "series", "line", "value", "unit"]


def test_parse_response_errors():
    with pytest.raises(BeaError, match="Invalid API UserId"):
        parse_response(payload(error={"APIErrorDescription": "Invalid API UserId"}), PCE_SERIES)
    with pytest.raises(BeaError, match="ninguna"):
        parse_response(payload(ROWS[2:]), PCE_SERIES)


# Builds the GetData URL with key, table, monthly frequency and explicit years; no network.
def test_client_request():
    seen = {}

    def opener(url, timeout):
        seen["q"] = parse_qs(urlparse(url).query)
        return io.BytesIO(json.dumps(payload(ROWS)).encode())

    df = BeaClient("KEY", opener=opener).pce_price_index(2017, 2019)
    q = seen["q"]
    assert q["UserID"] == ["KEY"] and q["TableName"] == ["T20804"] and q["Frequency"] == ["M"]
    assert q["Year"] == ["2017,2018,2019"] and q["datasetname"] == ["NIPA"]
    assert len(df) == 2
    BeaClient("KEY", opener=opener).pce_price_index()
    assert seen["q"]["Year"] == ["ALL"]  # no start year → every year BEA publishes


def test_client_requires_key():
    with pytest.raises(BeaError, match="BEA_API_KEY"):
        BeaClient("")
