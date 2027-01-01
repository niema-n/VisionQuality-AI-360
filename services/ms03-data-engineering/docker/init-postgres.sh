#!/bin/sh
# Sourced by the official entrypoint when the dedicated volume is initialised.
export MS03_INIT_PASSWORD
MS03_INIT_PASSWORD="$(cat /run/secrets/db-password)"
psql --quiet --no-psqlrc --username "$POSTGRES_USER" --dbname postgres --set ON_ERROR_STOP=1 <<'SQL'
\set VERBOSITY terse
\getenv app_password MS03_INIT_PASSWORD
CREATE ROLE ms03 LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
\unset app_password
CREATE DATABASE ms03 OWNER ms03;
REVOKE CONNECT ON DATABASE ms03 FROM PUBLIC;
SQL
unset MS03_INIT_PASSWORD
