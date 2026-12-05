-- One-off for volumes created before multi-source support:
--   docker compose exec -T db sh -c 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD"' < db/init/000_databases_existing_volume.sql
-- Adjust names if you changed DB_NAME_OPENBB / DB_NAME_FINNHUB / DB_NAME_POLYGON / DB_USER.
CREATE DATABASE IF NOT EXISTS `intersect_openbb`;
GRANT ALL PRIVILEGES ON `intersect_openbb`.* TO 'intersect'@'%';
CREATE DATABASE IF NOT EXISTS `intersect_finnhub`;
GRANT ALL PRIVILEGES ON `intersect_finnhub`.* TO 'intersect'@'%';
CREATE DATABASE IF NOT EXISTS `intersect_polygon`;
GRANT ALL PRIVILEGES ON `intersect_polygon`.* TO 'intersect'@'%';
FLUSH PRIVILEGES;
