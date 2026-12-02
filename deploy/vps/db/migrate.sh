#!/usr/bin/env bash
# Applies *.sql from a directory exactly once each (tracked in public.paisa_migrations). Idempotent.
# Usage: PSQL="psql -U postgres -d paisa -v ON_ERROR_STOP=1" ./migrate.sh <dir>
set -euo pipefail
DIR=${1:?migrations dir}; : "${PSQL:?set PSQL to a psql command line}"
$PSQL -q -c "create table if not exists public.paisa_migrations(name text primary key, applied_at timestamptz not null default now())"
for f in "$DIR"/*.sql; do
  n=$(basename "$f")
  [ "$($PSQL -tAc "select 1 from public.paisa_migrations where name='$n'")" = 1 ] && continue
  echo "apply $n"
  { echo "begin;"; cat "$f"; echo; echo "insert into public.paisa_migrations(name) values ('$n');"; echo "commit;"; } | $PSQL -q
done
echo "migrations up to date"
