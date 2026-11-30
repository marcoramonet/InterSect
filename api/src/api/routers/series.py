from datetime import date

from fastapi import APIRouter, Depends, Query

from api.repository import Repository
from api.routers.deps import get_repo, parse_symbols
from api.schemas import Indicator, MatrixOut, RollingOut, Series
from api.services import correlation

router = APIRouter()
Mode = Query("returns", pattern="^(returns|prices)$")


# Lists available indicators.
@router.get("/indicators", response_model=list[Indicator])
def indicators(repo: Repository = Depends(get_repo)) -> list[dict]:
    return repo.list_indicators()


# Time series for selected symbols within an optional date window.
@router.get("/series", response_model=list[Series])
def series(symbols: list[str] = Depends(parse_symbols), start: date | None = None,
           end: date | None = None, repo: Repository = Depends(get_repo)) -> list[Series]:
    meta = {i["symbol"]: i for i in repo.list_indicators()}
    df = repo.wide_series(symbols, start, end)
    out = []
    for sym in symbols:
        if sym not in meta or sym not in df:
            continue
        col = df[sym].dropna()
        out.append(Series(symbol=sym, name=meta[sym]["name"], unit=meta[sym]["unit"],
                          ts=[d.date() for d in col.index], values=col.tolist()))
    return out


# Pearson correlation matrix over the window (returns by default).
@router.get("/correlation/matrix", response_model=MatrixOut)
def matrix(symbols: list[str] = Depends(parse_symbols), start: date | None = None,
           end: date | None = None, mode: str = Mode, repo: Repository = Depends(get_repo)) -> MatrixOut:
    m = correlation.correlation_matrix(repo.wide_series(symbols, start, end), mode)
    return MatrixOut(symbols=list(m.columns),
                     matrix=[[None if v != v else float(v) for v in row] for row in m.to_numpy()])


# Rolling correlation between two symbols.
@router.get("/correlation/rolling", response_model=RollingOut)
def rolling(a: str, b: str, window: int = Query(60, ge=5, le=500), start: date | None = None,
            end: date | None = None, mode: str = Mode, repo: Repository = Depends(get_repo)) -> RollingOut:
    df = repo.wide_series([a.upper(), b.upper()], start, end)
    if a.upper() not in df or b.upper() not in df:
        return RollingOut(ts=[], values=[])
    s = correlation.rolling_correlation(df, a.upper(), b.upper(), window, mode)
    return RollingOut(ts=[d.date() for d in s.index], values=s.tolist())
