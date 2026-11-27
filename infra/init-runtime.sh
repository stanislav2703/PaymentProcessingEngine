#!/bin/sh
set -eu
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB"   --set ON_ERROR_STOP=1 --set app_password="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE ppe_runtime LOGIN PASSWORD :'app_password';
REVOKE ALL ON DATABASE ppe FROM PUBLIC;
GRANT CONNECT ON DATABASE ppe TO ppe_runtime;
SQL
