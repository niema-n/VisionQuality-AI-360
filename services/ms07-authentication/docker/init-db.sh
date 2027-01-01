#!/bin/sh
# Sourced by the PostgreSQL entrypoint while initializing an empty volume.
export MS07_APP_PASSWORD
MS07_APP_PASSWORD="$(cat /run/secrets/db_password)"
psql --quiet --no-psqlrc --username "$POSTGRES_USER" --dbname postgres --set ON_ERROR_STOP=1 <<'SQL'
\set VERBOSITY terse
\getenv app_password MS07_APP_PASSWORD
CREATE ROLE ms07 LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
\unset app_password
CREATE DATABASE ms07 OWNER ms07;
REVOKE CONNECT ON DATABASE ms07 FROM PUBLIC;
SQL
unset MS07_APP_PASSWORD
