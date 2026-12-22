#!/bin/sh
# Replace the database with a backup:  deploy/restore.sh backups/ems-....dump
# Everything entered since that backup is lost, so it asks first.
set -eu
[ $# -eq 1 ] && [ -f "$1" ] || { echo "usage: $0 <backup file>" >&2; exit 2; }
file="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
cd "$(dirname "$0")/.."
printf 'Replace the current database with %s? Type "restore": ' "$file"
read -r answer
[ "$answer" = restore ] || { echo "cancelled"; exit 1; }
docker compose exec -T db pg_restore --list < "$file" > /dev/null   # readable at all?
docker compose stop api
# Load next to the live database and swap only when the load succeeded.
psql() { docker compose exec -T db psql -U ems -d postgres -v ON_ERROR_STOP=1 -q "$@"; }
psql -c 'DROP DATABASE IF EXISTS ems_restore' -c 'CREATE DATABASE ems_restore'
docker compose exec -T db pg_restore -U ems -d ems_restore --exit-on-error < "$file"
psql -c 'DROP DATABASE ems WITH (FORCE)' -c 'ALTER DATABASE ems_restore RENAME TO ems'
docker compose start api
echo "restored"
