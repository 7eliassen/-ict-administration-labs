#!/bin/bash
set -e

if [ ! -s "$PGDATA/PG_VERSION" ]; then
    until pg_isready -h "$PGHOST" -p "$PGPORT" -d postgres; do
        sleep 2
    done

    pg_basebackup \
        -h "$PGHOST" \
        -p "$PGPORT" \
        -U "$PGUSER" \
        -D "$PGDATA" \
        -Fp -Xs -P -R
fi

exec docker-entrypoint.sh postgres
