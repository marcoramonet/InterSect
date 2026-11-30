from datetime import date

from pydantic import BaseModel


# Indicator metadata exposed to the UI (unit drives axis assignment).
class Indicator(BaseModel):
    symbol: str
    name: str
    unit: str
    kind: str


# One time series with its unit; ts/values are aligned lists.
class Series(BaseModel):
    symbol: str
    name: str
    unit: str
    ts: list[date]
    values: list[float]


# Correlation matrix payload (square, symbols order).
class MatrixOut(BaseModel):
    symbols: list[str]
    matrix: list[list[float | None]]


# Rolling correlation payload.
class RollingOut(BaseModel):
    ts: list[date]
    values: list[float]
