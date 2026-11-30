import pandas as pd


# Prepares the analysis frame: daily returns (default, avoids spurious trend correlation) or raw prices.
def prepare(df: pd.DataFrame, mode: str) -> pd.DataFrame:
    return df.pct_change(fill_method=None).dropna(how="all") if mode == "returns" else df


# Pearson correlation matrix over the window; used by /correlation/matrix.
def correlation_matrix(df: pd.DataFrame, mode: str = "returns") -> pd.DataFrame:
    return prepare(df, mode).corr(method="pearson")


# Rolling Pearson correlation between two columns; used by /correlation/rolling.
def rolling_correlation(df: pd.DataFrame, a: str, b: str, window: int, mode: str = "returns") -> pd.Series:
    data = prepare(df[[a, b]], mode).dropna()
    return data[a].rolling(window).corr(data[b]).dropna()
