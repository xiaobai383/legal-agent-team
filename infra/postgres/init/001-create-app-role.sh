#!/bin/sh
set -eu

if [ -z "${LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD:-}" ]; then
    echo "LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD is required." >&2
    exit 1
fi

psql \
    --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" \
    --set=ON_ERROR_STOP=1 \
    --set=app_password="$LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD" <<'SQL'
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
SQL
