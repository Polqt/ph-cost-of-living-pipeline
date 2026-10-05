#!/bin/sh
set -eu

: "${BI_DB_USER:?set BI_DB_USER}"
: "${BI_DB_PASSWORD:?set BI_DB_PASSWORD}"
if [ "$BI_DB_USER" = "$POSTGRES_USER" ]; then
    echo "BI_DB_USER must differ from POSTGRES_USER" >&2
    exit 1
fi
export BI_MARTS_SCHEMA="${DBT_SCHEMA:-m2a_dev}_marts"
export BI_STAGING_SCHEMA="${DBT_SCHEMA:-m2a_dev}_staging"

until pg_isready -h "$PGHOST" -U "$PGUSER" -d "$PGDATABASE" >/dev/null 2>&1; do
    sleep 2
done

psql \
    -v ON_ERROR_STOP=1 \
    -v marts_schema="$BI_MARTS_SCHEMA" \
    -v staging_schema="$BI_STAGING_SCHEMA" \
    -f /scripts/provision-role.sql
