# docker/: Solaris Net team dev stack

This folder runs **Mosquitto** (MQTT broker, port 1883) and **Home Assistant** (port 8123) on
one Docker bridge network, `solaris-net`. Use it to develop and test any layer against the
v0.1 contract (`../contracts/mqtt-v0.1.md`). Owner: Ron (Data & HA).

## Prerequisites

- Docker Desktop (Windows/macOS) or Docker Engine (Linux) with Compose v2
- Ports 1883 and 8123 free. To use other ports, see [Changing ports](#changing-ports).

All commands below run from `project/`.

## First-time setup

```bash
cp docker/.env.example docker/.env

# Create the two MQTT users (pick your own passwords; they stay on your machine).
docker compose -f docker/docker-compose.yml run --rm --no-deps --entrypoint mosquitto_passwd \
  mosquitto -c -b /mosquitto/config/passwd homeassistant '<ha-password>'
docker compose -f docker/docker-compose.yml run --rm --no-deps --entrypoint mosquitto_passwd \
  mosquitto -b /mosquitto/config/passwd publisher '<publisher-password>'
docker compose -f docker/docker-compose.yml run --rm --no-deps --entrypoint mosquitto_passwd \
  mosquitto -b /mosquitto/config/passwd observer '<observer-password>'

docker compose -f docker/docker-compose.yml up -d
```

`--entrypoint mosquitto_passwd` is required because the service's own entrypoint starts the
broker (see [Why the custom Mosquitto entrypoint?](#why-the-custom-mosquitto-entrypoint)).

> **Git Bash on Windows**: put `MSYS_NO_PATHCONV=1` in front of the `run` commands.
> Otherwise Git Bash rewrites `/mosquitto/...` into a Windows path.

Optionally, keep the passwords in `docker/.mqtt-credentials`, which is git-ignored. The
fixture publisher can read them from there:

```bash
MQTT_HA_USER=homeassistant
MQTT_HA_PASSWORD=<ha-password>
SOLARIS_MQTT_USER=publisher
SOLARIS_MQTT_PASSWORD=<publisher-password>
MQTT_OBSERVER_USER=observer
MQTT_OBSERVER_PASSWORD=<observer-password>
```

Already running the stack? To add `observer` later, run the `observer` command above, then
`docker compose -f docker/docker-compose.yml restart mosquitto`. The broker reads its users only
at start.

### Connect Home Assistant to the broker (one time, in the browser)

1. Open <http://localhost:8123> and create your HA owner account (onboarding).
2. Go to **Settings → Devices & services → Add integration → MQTT**.
3. Enter broker `mosquitto`, port `1883`, username `homeassistant`, and your HA password.
4. Restart HA once: `docker compose -f docker/docker-compose.yml restart homeassistant`.
   The Solaris ingest automation subscribes to MQTT only at startup. Before this restart,
   nodes are not registered, and the log shows `mqtt_not_setup_cannot_subscribe`.

HA no longer reads broker settings from YAML, so this step can't be scripted. HA stores it
under `homeassistant/config/.storage/`, and it survives restarts.

The Solaris package (`../ha/packages/solaris.yaml`) is mounted read-only and loads
automatically. See `../ha/README.md`.

## Daily use

| Task | Command |
|---|---|
| Start | `docker compose -f docker/docker-compose.yml up -d` |
| Status | `docker compose -f docker/docker-compose.yml ps` (both should be `healthy`) |
| Logs | `docker compose -f docker/docker-compose.yml logs -f mosquitto` (or `homeassistant`) |
| Stop | `docker compose -f docker/docker-compose.yml down` (data is kept) |
| Restart HA after editing `ha/packages/*.yaml` | `docker compose -f docker/docker-compose.yml restart homeassistant` |
| Check HA config | `docker compose -f docker/docker-compose.yml exec homeassistant python -m homeassistant --script check_config -c /config` |
| Send example messages | see `../simulator/README.md` |

## Reset (start from scratch)

```bash
docker compose -f docker/docker-compose.yml down
# broker: retained messages, discovery configs
rm -rf docker/mosquitto/data/*  && touch docker/mosquitto/data/.gitkeep
# HA: everything except configuration.yaml (accounts, MQTT integration, history)
find docker/homeassistant/config -mindepth 1 ! -name configuration.yaml -exec rm -rf {} +
```

MQTT users (`docker/mosquitto/config/passwd`) are kept. Delete that file to recreate them.

## Changing ports

Edit `docker/.env`, for example `MQTT_PORT=11883` or `HA_PORT=18123`, then run `up -d`
again. Inside the stack, HA always reaches the broker at `mosquitto:1883`.

## Broker users and permissions

The ACL is `mosquitto/config/acl`, which is committed and contains no secrets.

| User | Can publish | Can subscribe |
|---|---|---|
| `publisher` (Gateway, simulator, you) | `solaris/nodes/+/battery\|heartbeat\|location` | nothing |
| `homeassistant` | `homeassistant/#`, `solaris/ha/#` | `solaris/nodes/#`, `solaris/ha/#`, `homeassistant/#` |
| `observer` (read-only monitoring, debugging) | nothing | `solaris/#`, `homeassistant/#` |

Watch all traffic without being able to change anything:

```bash
docker exec solaris-mosquitto mosquitto_sub -u observer -P '<observer-password>' -t 'solaris/#' -v
```

Anonymous access is disabled. Reserved topics (`…/cmd`, `solaris/gateway/…`) are not writable
in v0.1.

### Why the custom Mosquitto entrypoint?

Mosquitto 2.x refuses, or in future versions will refuse, `passwd`/`acl` files that are not
owned by the `mosquitto` user or that are readable by everyone. Bind-mounted files can't
guarantee that on every host OS. On Docker Desktop for Windows, `mosquitto_passwd` creates
`passwd` owned by root with mode 0600, and the broker then fails with
`Unable to open pwfile`.

So at every start the container copies both files into a private `tmpfs`
(`/mosquitto/secrets`, owner `mosquitto`, mode 0600). The broker reads them from there. Your
files on disk are never chowned (research D10).

## Pinned versions

| Service | Image | Verified |
|---|---|---|
| Mosquitto | `eclipse-mosquitto:2@sha256:fa12172a…d8e4` (the `:2` tag, which was **Mosquitto 2.1.4**) | 2026-11-21, `docker buildx imagetools inspect`; broker log `mosquitto version 2.1.4` |
| Home Assistant | `ghcr.io/home-assistant/home-assistant:2026.11.2` (index digest `sha256:493a07e8…a28f`) | 2026-11-21 |

Docker Hub publishes no exact `2.1.x` tag, which is why Mosquitto is pinned by digest. To
upgrade, run `docker buildx imagetools inspect eclipse-mosquitto:2`. Then put the new digest
in `docker-compose.yml`, update this table, and test (constitution V).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `port is already allocated` | Change `MQTT_PORT`/`HA_PORT` in `docker/.env` |
| Mosquitto exits with `install: can't stat '/mosquitto/config/passwd'` | Create the users (First-time setup) |
| Clients get `not authorised` | Wrong user or password, or the topic isn't allowed by the ACL table above |
| HA log: `mqtt_not_setup_cannot_subscribe` | Add the MQTT integration (see above), then restart HA once |
| Fixture publisher: `--password: expected one argument` | The password starts with `-`. Write it as `--password=<pw>` |
