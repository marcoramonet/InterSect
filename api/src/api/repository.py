from datetime import date

import pandas as pd
from sqlalchemy import (
    BigInteger,
    Column,
    Date,
    Double,
    Engine,
    Integer,
    MetaData,
    String,
    Table,
    bindparam,
    text,
)
from sqlalchemy.dialects.mysql import insert as mysql_insert

from api.providers.base import Bar

metadata = MetaData()
observations = Table(
    "observations", metadata,
    Column("indicator_id", Integer, primary_key=True),
    Column("ts", Date, primary_key=True),
    Column("value", Double, nullable=False),
    Column("volume", BigInteger),
    Column("source", String(16), nullable=False),
)


# Data-access layer over MySQL; consumed by ingestion and routers (never by the UI).
class Repository:
    # Binds to a SQLAlchemy engine (see api.db.get_engine).
    def __init__(self, engine: Engine):
        self._engine = engine

    # Lists registered indicators (id, symbol, name, unit, kind).
    def list_indicators(self) -> list[dict]:
        with self._engine.connect() as conn:
            rows = conn.execute(text("SELECT id, symbol, name, unit, kind FROM indicators ORDER BY symbol"))
            return [dict(r._mapping) for r in rows]

    # Upserts bars in a single batch, mapping symbols to indicator ids; returns rows written.
    def upsert_bars(self, bars: list[Bar]) -> int:
        ids = {i["symbol"]: i["id"] for i in self.list_indicators()}
        rows = [
            {"indicator_id": ids[b.symbol], "ts": b.ts, "value": b.value,
             "volume": b.volume, "source": b.source}
            for b in bars if b.symbol in ids
        ]
        if not rows:
            return 0
        stmt = mysql_insert(observations).values(rows)
        stmt = stmt.on_duplicate_key_update(
            value=stmt.inserted.value, volume=stmt.inserted.volume, source=stmt.inserted.source
        )
        with self._engine.begin() as conn:
            conn.execute(stmt)
        return len(rows)

    # Deletes observations written by providers outside `allowed` (keeps each source's data pure).
    def delete_foreign(self, allowed: set[str]) -> int:
        stmt = observations.delete().where(observations.c.source.not_in(sorted(allowed)))
        with self._engine.begin() as conn:
            return conn.execute(stmt).rowcount

    # Returns the earliest/latest stored date per symbol (used to decide backfill).
    def coverage(self) -> dict[str, tuple[date, date]]:
        sql = text(
            "SELECT i.symbol, MIN(o.ts) lo, MAX(o.ts) hi FROM indicators i "
            "JOIN observations o ON o.indicator_id = i.id GROUP BY i.symbol"
        )
        with self._engine.connect() as conn:
            return {r.symbol: (r.lo, r.hi) for r in conn.execute(sql)}

    # Row counts per source plus latest date; feeds /status for the UI.
    def status(self) -> dict:
        with self._engine.connect() as conn:
            rows = conn.execute(text("SELECT source, COUNT(*) n, MAX(ts) hi FROM observations GROUP BY source"))
            by_source = {r.source: {"rows": r.n, "latest": r.hi} for r in rows}
        latest = max((v["latest"] for v in by_source.values()), default=None)
        return {"sources": by_source, "latest": latest}

    # Latest value, previous-session value and date per symbol; feeds /quotes.
    def latest_quotes(self, symbols: list[str] | None = None) -> list[dict]:
        sql = text(
            "SELECT i.symbol, i.name, i.unit, o.ts, o.value FROM observations o "
            "JOIN indicators i ON i.id = o.indicator_id ORDER BY i.symbol, o.ts DESC"
        )
        out: dict[str, dict] = {}
        with self._engine.connect() as conn:
            for r in conn.execute(sql):
                if symbols and r.symbol not in symbols:
                    continue
                q = out.setdefault(r.symbol, {"symbol": r.symbol, "name": r.name, "unit": r.unit,
                                              "ts": r.ts, "price": r.value, "prev": None, "_n": 0})
                if q["_n"] == 1:
                    q["prev"] = r.value
                q["_n"] += 1
        for q in out.values():
            q.pop("_n")
            q["change_pct"] = (q["price"] / q["prev"] - 1) * 100 if q["prev"] else None
        return list(out.values())

    # Wide price frame (index=date, columns=symbol) for [start, end]; input to correlation.
    def wide_series(self, symbols: list[str], start: date | None, end: date | None) -> pd.DataFrame:
        sql = text(
            "SELECT o.ts, i.symbol, o.value FROM observations o JOIN indicators i ON i.id = o.indicator_id "
            "WHERE i.symbol IN :symbols AND (:start IS NULL OR o.ts >= :start) "
            "AND (:end IS NULL OR o.ts <= :end) ORDER BY o.ts"
        ).bindparams(bindparam("symbols", expanding=True))
        with self._engine.connect() as conn:
            df = pd.read_sql(sql, conn, params={"symbols": symbols, "start": start, "end": end})
        if df.empty:
            return pd.DataFrame(columns=symbols)
        df["ts"] = pd.to_datetime(df["ts"])
        return df.pivot(index="ts", columns="symbol", values="value").sort_index()

    # Long frame (symbol, ts, value, volume, source) of every observation; used by fetch_data export.
    def export_long(self) -> pd.DataFrame:
        sql = text(
            "SELECT i.symbol, o.ts, o.value, o.volume, o.source FROM observations o "
            "JOIN indicators i ON i.id = o.indicator_id ORDER BY i.symbol, o.ts"
        )
        with self._engine.connect() as conn:
            return pd.read_sql(sql, conn)
