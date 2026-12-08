# Restore Solaris HQ from a backup

Backups come from [`docker/scripts/backup.sh`](../../docker/scripts/backup.sh) (nightly, [server.md](server.md#8-backups)) in `/var/backups/solaris/`:

| File | What |
|---|---|
| `solaris-db-<UTC time>.dump` | PostgreSQL database `solaris`, `pg_dump` custom format |
| `ha-config-<UTC time>.tar.gz` | Home Assistant config folder: users, MQTT setup, HTTP settings (`.storage`), `solaris/names.json`. Without HA's history database. |

Not in the backup: `docker/.env`, `docker/.mqtt-credentials`, `docker/.ha-token`, `docker/mosquitto/config/passwd`. They come from the team's password manager ([server.md, step 4](server.md#4-secrets)).

All commands run on the server as root, in `/opt/solaris-net/project/docker`. `docker/.env` sets `COMPOSE_FILE`, so `docker compose` always uses the server override.

## 1. Pick the backup

```sh
ls -l /var/backups/solaris/
DB=/var/backups/solaris/solaris-db-20261207T031500Z.dump        # the one you want
HA=/var/backups/solaris/ha-config-20261207T031500Z.tar.gz
```

## 2. Stop everything that writes

```sh
docker compose --profile kpi stop data-ingestor data-kpi homeassistant
```

Mosquitto and PostgreSQL keep running. Messages that arrive while the ingestor is stopped are not stored, so restore when the Gateway is not sending, or accept a short gap.

## 3. Database

Replace the database with the backup. The dump includes the schema, the append-only triggers and `alembic_version`, so the ingestor's migration on start finds nothing to do. Do not touch the triggers.

```sh
docker exec solaris-postgres psql -U solaris -d postgres -c 'DROP DATABASE solaris' -c 'CREATE DATABASE solaris'
docker exec -i solaris-postgres pg_restore -U solaris -d solaris --no-owner --exit-on-error < "$DB"
docker exec solaris-postgres psql -U solaris -d solaris -Atc \
  "select count(*) from telemetry_records; select version_num from alembic_version"
```

The `pg_restore` must end without an error. The counts must match the time of the backup.

On a new server, run this step after `docker compose up -d postgres`, before the ingestor ever starts.

## 4. Home Assistant config

```sh
mv homeassistant/config "homeassistant/config.before-restore-$(date -u +%Y%m%dT%H%M%SZ)"
tar -C homeassistant -xzf "$HA"
git status --short homeassistant/        # committed files (configuration.yaml, notify_members/) as in the repo?
git checkout -- homeassistant/config/configuration.yaml homeassistant/config/notify_members/
```

The last line takes the repository's version of the committed files when the backup is older than the current `main`. Delete the `config.before-restore-*` folder once HA works.

## 5. Start and check

```sh
docker compose --profile kpi up -d          # without --profile kpi if data-kpi is not used
docker compose ps                           # all healthy within ~2 minutes
python3 scripts/ha_trust_proxy.py --show    # probe 401 = HTTPS proxy trusted
```

Check:
- `https://<server>.<tailnet>.ts.net` opens, and the team can log in with their usual accounts.
- The Field Console shows the names from the backup (`solaris/names.json`).
- New messages arrive: [server.md, step 7](server.md#7-checks).

## Restoring on a new server

1. Set up the server as in [server.md](server.md), steps 1–5.
2. Use the same secrets as the old server. The HA backup contains the MQTT password of the user `homeassistant` and the HTTP settings. With new MQTT passwords, re-enter the `homeassistant` password in HA afterwards: Settings → Devices & services → MQTT → Reconfigure.
3. Before the first full start: `docker compose up -d postgres mosquitto`, then steps 3 and 4, then step 5.
4. Keep `HQ_DOCKER_SUBNET` / `HQ_DOCKER_GATEWAY` as before, or run `ha_trust_proxy.py --trust <new gateway>` (server.md, step 6).
