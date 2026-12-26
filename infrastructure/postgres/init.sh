#!/bin/sh
# Runs once, when the database volume is empty. The application role is deliberately ordinary: a superuser would
# bypass the row-level security that separates organizations, and the API refuses to be ready with such a role.
set -eu
psql -v ON_ERROR_STOP=1 -v password="$WANGER_DB_PASSWORD" --username "$POSTGRES_USER" <<'SQL'
create role wanger login password :'password' nosuperuser nocreatedb nocreaterole nobypassrls;
create database wanger owner wanger;
SQL
