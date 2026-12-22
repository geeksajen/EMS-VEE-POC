#!/bin/sh
# Dump the database to backups/ and keep the newest KEEP files (default 14).
# Cron, daily at 02:00:  0 2 * * * /path/to/EMS-VEE-POC/deploy/backup.sh
set -eu
umask 077
cd "$(dirname "$0")/.."
mkdir -p backups
file="backups/ems-$(date +%Y%m%d-%H%M%S).dump"
trap 'rm -f "$file.part"' EXIT
docker compose exec -T db pg_dump -U ems -d ems -Fc > "$file.part"
mv "$file.part" "$file"
ls -1t backups/ems-*.dump | tail -n +"$((${KEEP:-14} + 1))" | while read -r old; do rm -f "$old"; done
echo "$file"
