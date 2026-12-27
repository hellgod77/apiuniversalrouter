#!/usr/bin/env bash
set -euo pipefail
# Pass passwords as psql variables, not SQL string interpolation.
# PostgreSQL is never published to the host by the supplied stacks.
[[ -n "${TANK16_DB_PASSWORD:-}" ]]
[[ "${TANK16_DB_PASSWORD}" != "${POSTGRES_PASSWORD}" ]] || { echo 'Use distinct database role passwords.' >&2; exit 1; }
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres --set=router_password="$TANK16_DB_PASSWORD" <<'SQL'
CREATE ROLE tank_router LOGIN PASSWORD :'router_password';
CREATE DATABASE tank_router OWNER tank_router;
REVOKE ALL ON DATABASE tank_router FROM PUBLIC;
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname tank_router -c 'CREATE EXTENSION vector'
# Optional independent Open WebUI role and database; not the primary Open WebUI DB.
if [[ -n "${TANK16_WEBUI_DB_PASSWORD:-}" ]]; then
  [[ "$TANK16_WEBUI_DB_PASSWORD" != "$TANK16_DB_PASSWORD" && "$TANK16_WEBUI_DB_PASSWORD" != "$POSTGRES_PASSWORD" ]]
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres --set=webui_password="$TANK16_WEBUI_DB_PASSWORD" <<'SQL'
CREATE ROLE tank_webui LOGIN PASSWORD :'webui_password';
CREATE DATABASE tank_webui OWNER tank_webui;
REVOKE ALL ON DATABASE tank_webui FROM PUBLIC;
SQL
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname tank_webui -c 'CREATE EXTENSION vector'
fi
