#!/bin/bash
# Keycloak needs its own database. One Postgres instance, two databases:
# the app never sees Keycloak's schema and vice versa.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-SQL
    CREATE DATABASE keycloak OWNER $POSTGRES_USER;
SQL
