#!/bin/sh
# Nightly backup of Solaris HQ on the server (SCRUM-68; restore: docs/deploy/restore.md).
#   1. pg_dump (custom format) of the database "solaris". pg_dump only reads: the append-only
#      triggers (UPDATE/DELETE refused) do not affect it, and they are restored with the schema.
#   2. tar of the Home Assistant config folder: .storage (users, MQTT setup, HTTP settings),
#      solaris/names.json, dashboards. Not the HA database (history, rebuilt by HA), logs, caches
#      or secrets.yaml. .storage holds the MQTT password and login tokens, so the backup folder is
#      root-only (0700) and every file 0600.
#   3. Deletes backups older than SOLARIS_BACKUP_KEEP_DAYS (7).
# Not backed up: docker/.env, docker/.mqtt-credentials, docker/.ha-token, mosquitto passwd. Keep
# those in the team's password manager (docs/deploy/server.md, "Secrets").
#
# Run as root from cron (docs/deploy/server.md):
#   15 3 * * * /opt/solaris-net/project/docker/scripts/backup.sh >> /var/log/solaris-backup.log 2>&1
set -eu
umask 077

DOCKER_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
DEST=${SOLARIS_BACKUP_DIR:-/var/backups/solaris}
KEEP_DAYS=${SOLARIS_BACKUP_KEEP_DAYS:-7}
PG_CONTAINER=${SOLARIS_PG_CONTAINER:-solaris-postgres}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)

mkdir -p "$DEST"
chmod 700 "$DEST"
echo "$(date -u +%FT%TZ) backup to $DEST"

# 1. Database. Written to .part first, so a failed dump never looks like a good backup.
db="$DEST/solaris-db-$STAMP.dump"
docker exec "$PG_CONTAINER" pg_dump -U solaris -d solaris -Fc > "$db.part"
mv "$db.part" "$db"
echo "  database: $db ($(wc -c < "$db") bytes)"

# 2. HA config. HA keeps writing .storage while running: GNU tar exits 1 for "file changed as we
# read it", which is fine for these small JSON files; anything worse (exit 2) stops the script.
ha="$DEST/ha-config-$STAMP.tar.gz"
rc=0
tar -C "$DOCKER_DIR/homeassistant" -czf "$ha.part" \
    --exclude='config/home-assistant_v2.db*' \
    --exclude='config/*.log*' \
    --exclude='config/secrets.yaml' \
    --exclude='config/deps' \
    --exclude='config/tts' \
    --exclude='config/backups' \
    --exclude='config/.cache' \
    config || rc=$?
if [ "$rc" -gt 1 ]; then
    rm -f "$ha.part"
    echo "  HA config: tar failed ($rc)" >&2
    exit "$rc"
fi
mv "$ha.part" "$ha"
echo "  HA config: $ha ($(wc -c < "$ha") bytes)"

# 3. Keep KEEP_DAYS days (and remove leftovers of an interrupted run).
find "$DEST" -maxdepth 1 -type f \( -name 'solaris-db-*.dump' -o -name 'ha-config-*.tar.gz' -o -name '*.part' \) \
    -mtime +"$((KEEP_DAYS - 1))" -print -delete | sed 's/^/  removed /'
echo "$(date -u +%FT%TZ) backup done"
