from sqlalchemy import Engine, text

SEED = [
    ("IBM", "IBM"), ("JPM", "JPMorgan Chase"), ("JNJ", "Johnson & Johnson"), ("HD", "Home Depot"),
    ("KO", "Coca-Cola"), ("XOM", "Exxon Mobil"), ("CAT", "Caterpillar"), ("DIS", "Walt Disney"),
    ("LIN", "Linde"), ("PLD", "Prologis"), ("NEE", "NextEra Energy"),
]
DDL = [
    """CREATE TABLE IF NOT EXISTS indicators (
      id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
      symbol VARCHAR(32) NOT NULL UNIQUE, name VARCHAR(128) NOT NULL,
      unit VARCHAR(16) NOT NULL, kind VARCHAR(32) NOT NULL) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS observations (
      indicator_id INT UNSIGNED NOT NULL, ts DATE NOT NULL, value DOUBLE NOT NULL,
      volume BIGINT NULL, source VARCHAR(16) NOT NULL,
      PRIMARY KEY (indicator_id, ts),
      CONSTRAINT fk_obs_indicator FOREIGN KEY (indicator_id) REFERENCES indicators(id)) ENGINE=InnoDB""",
]


# Idempotently creates tables and seeds the indicator catalog in a source database.
def ensure_schema(engine: Engine) -> None:
    with engine.begin() as conn:
        for stmt in DDL:
            conn.execute(text(stmt))
        for sym, name in SEED:
            conn.execute(text("INSERT IGNORE INTO indicators (symbol, name, unit, kind) "
                              "VALUES (:s, :n, 'USD', 'stock')"), {"s": sym, "n": name})
