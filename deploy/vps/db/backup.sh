#!/usr/bin/env bash
# Nightly dump of the paisa schema → /opt/paisa-db/backups. Encrypted with age when BACKUP_AGE_RECIPIENT is set.
# Keeps the newest $KEEP (default 14). Runs from /etc/cron.d/paisa-kidhar; replaces the old GitHub Actions backup.
set -euo pipefail
DIR=/opt/paisa-db/backups; KEEP=${KEEP:-14}; mkdir -p "$DIR"; chmod 700 "$DIR"
ts=$(date -u +%Y%m%dT%H%M%SZ); out="$DIR/paisa-$ts.dump"
docker exec paisa-db pg_dump -U postgres -d paisa --format=custom --compress=6 --schema=paisa --no-owner --no-privileges > "$out.tmp"
if [ -n "${BACKUP_AGE_RECIPIENT:-}" ] && command -v age >/dev/null; then
  age --recipient "$BACKUP_AGE_RECIPIENT" --output "$out.age" "$out.tmp"; rm -f "$out.tmp"; out="$out.age"
else mv "$out.tmp" "$out"; fi
[ -s "$out" ] || { echo "backup is empty" >&2; rm -f "$out"; exit 1; }
chmod 600 "$out"
ls -1t "$DIR"/paisa-* | tail -n +$((KEEP+1)) | xargs -r rm -f
echo "backup ok: $out ($(du -h "$out" | cut -f1))"
