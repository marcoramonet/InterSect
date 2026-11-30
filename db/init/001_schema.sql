CREATE TABLE IF NOT EXISTS indicators (
  id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  symbol VARCHAR(32) NOT NULL UNIQUE,
  name VARCHAR(128) NOT NULL,
  unit VARCHAR(16) NOT NULL,
  kind VARCHAR(32) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS observations (
  indicator_id INT UNSIGNED NOT NULL,
  ts DATE NOT NULL,
  value DOUBLE NOT NULL,
  volume BIGINT NULL,
  source VARCHAR(16) NOT NULL,
  PRIMARY KEY (indicator_id, ts),
  CONSTRAINT fk_obs_indicator FOREIGN KEY (indicator_id) REFERENCES indicators(id)
) ENGINE=InnoDB;

INSERT IGNORE INTO indicators (symbol, name, unit, kind) VALUES
  ('IBM', 'IBM', 'USD', 'stock'),
  ('JPM', 'JPMorgan Chase', 'USD', 'stock'),
  ('JNJ', 'Johnson & Johnson', 'USD', 'stock'),
  ('HD',  'Home Depot', 'USD', 'stock'),
  ('KO',  'Coca-Cola', 'USD', 'stock'),
  ('XOM', 'Exxon Mobil', 'USD', 'stock'),
  ('CAT', 'Caterpillar', 'USD', 'stock'),
  ('DIS', 'Walt Disney', 'USD', 'stock'),
  ('LIN', 'Linde', 'USD', 'stock'),
  ('PLD', 'Prologis', 'USD', 'stock'),
  ('NEE', 'NextEra Energy', 'USD', 'stock');
