#!/bin/sh
set -eu

if [ -z "${LEGAL_ASSISTANT_POSTGRES_DB:-}" ]; then
    echo "LEGAL_ASSISTANT_POSTGRES_DB is required." >&2
    exit 1
fi
if [ -z "${LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD:-}" ]; then
    echo "LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD is required." >&2
    exit 1
fi
if [ -z "${LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD:-}" ]; then
    echo "LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD is required." >&2
    exit 1
fi
if [ -z "${LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD:-}" ]; then
    echo "LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD is required." >&2
    exit 1
fi

export PGUSER=postgres
export PGPASSWORD="$LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD"

psql \
    --dbname postgres \
    --set=ON_ERROR_STOP=1 \
    --set=database_name="$LEGAL_ASSISTANT_POSTGRES_DB" \
    --set=owner_password="$LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD" \
    --set=app_password="$LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD" <<'SQL'
SELECT format(
    'CREATE ROLE legal_owner WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS',
    :'owner_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'legal_owner')
\gexec

SELECT format(
    'ALTER ROLE legal_owner WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS',
    :'owner_password'
)
\gexec

SELECT format(
    'CREATE ROLE legal_app WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS',
    :'app_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'legal_app')
\gexec

SELECT format(
    'ALTER ROLE legal_app WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS',
    :'app_password'
)
\gexec

SELECT format('ALTER DATABASE %I OWNER TO legal_owner', :'database_name')
\gexec
SQL

psql \
    --dbname "$LEGAL_ASSISTANT_POSTGRES_DB" \
    --set=ON_ERROR_STOP=1 <<'SQL'
ALTER SCHEMA public OWNER TO legal_owner;
SQL
