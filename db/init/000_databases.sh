#!/bin/bash
# Creates the per-source databases and grants the app user access (runs only on a fresh volume).
set -e
mysql -uroot -p"$MYSQL_ROOT_PASSWORD" <<SQL
CREATE DATABASE IF NOT EXISTS \`${DB_NAME_OPENBB:-intersect_openbb}\`;
GRANT ALL PRIVILEGES ON \`${DB_NAME_OPENBB:-intersect_openbb}\`.* TO '${MYSQL_USER}'@'%';
CREATE DATABASE IF NOT EXISTS \`${DB_NAME_FINNHUB:-intersect_finnhub}\`;
GRANT ALL PRIVILEGES ON \`${DB_NAME_FINNHUB:-intersect_finnhub}\`.* TO '${MYSQL_USER}'@'%';
CREATE DATABASE IF NOT EXISTS \`${DB_NAME_POLYGON:-intersect_polygon}\`;
GRANT ALL PRIVILEGES ON \`${DB_NAME_POLYGON:-intersect_polygon}\`.* TO '${MYSQL_USER}'@'%';
FLUSH PRIVILEGES;
SQL
