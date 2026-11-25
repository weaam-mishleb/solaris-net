# docker/: Solaris Net team dev stack

This folder runs 4 services on one Docker bridge network, `solaris-net`:
- **Mosquitto** (MQTT broker, port 1883) and **Home Assistant** (port 8123): Phase A;
- **PostgreSQL** (port 5432, localhost only) and **data-ingestor**, the data management service
  (`../ingestor/`): Phase B.

Use it to develop and test any layer against the v0.1 contract (`../contracts/mqtt-v0.1.md`).
Owner: Ron (Data & HA).

## Prerequisites

- Docker Desktop (Windows/macOS) or Docker Engine (Linux) with Compose v2
- Ports 1883, 8123 and 5432 free. A PostgreSQL installed on your machine usually holds 5432.
  To use other ports, see [Changing ports](#changing-ports).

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

# Data service secrets in docker/.env (git-ignored): replace both change-me values.
#   POSTGRES_PASSWORD=<any new password>      (set once; see Reset to change it later)
#   MQTT_OBSERVER_PASSWORD=<observer-password> (the one you gave observer above)

docker compose -f docker/docker-compose.yml up -d --build
```

**Live network KPIs** (optional, specs/005 US1, service `data-kpi`, profile `kpi`): create the
publisher user of the KPI topic, put its password in `docker/.env`, and run on the dev ACL until the
KPI topic is agreed (the default `acl` denies it, and `data-kpi` then turns unhealthy, by design):

```bash
docker compose -f docker/docker-compose.yml run --rm --no-deps --entrypoint mosquitto_passwd \
  mosquitto -b /mosquitto/config/passwd datapublisher '<datapublisher-password>'
#   docker/.env: MQTT_DATAPUBLISHER_PASSWORD=<datapublisher-password>, MOSQUITTO_ACL=acl.proposed
docker compose -f docker/docker-compose.yml --profile kpi up -d mosquitto data-kpi
```

It publishes the reporting rate at HQ (LOCATION cycles received ÷ expected), latency p50/p95 and the
store & forward count every 60 s; never a delivery figure from `seq_num` gaps (contract #29). The
field-test PDR is `tools/kpi/link_report.py` on the Gateway USB log.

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
| Status | `docker compose -f docker/docker-compose.yml ps` (all 4 should be `healthy`) |
| Logs | `docker compose -f docker/docker-compose.yml logs -f mosquitto` (or `homeassistant`, `postgres`, `data-ingestor`) |
| Rebuild the data service after changing `ingestor/` | `docker compose -f docker/docker-compose.yml up -d --build data-ingestor` |
| KPI reports (delivery ratio, latency, audit) | `docker compose -f docker/docker-compose.yml exec data-ingestor python -m ingestor.report delivery --since <time>` (see `../ingestor/README.md`) |
| SQL shell | `docker compose -f docker/docker-compose.yml exec postgres psql -U solaris -d solaris` |
| Stop | `docker compose -f docker/docker-compose.yml down` (data is kept) |
| Restart HA after editing `ha/packages/*.yaml` | `docker compose -f docker/docker-compose.yml restart homeassistant` |
| Check HA config | `docker compose -f docker/docker-compose.yml exec homeassistant python -m homeassistant --script check_config -c /config` |
| Send example messages | see `../simulator/README.md` |
| Tidy HA after tests (remove test nodes and tags, scratch dashboards; operator sidebar; Field Console as default page) | `python simulator/ha_tidy.py` (dry run), then `--apply` (see `../simulator/README.md`) |
| Field Console files (`ha/www/solaris/`, read-only at `/local/solaris/`) and the design simulator (`docs/design/mesh-field-console.html`, one file at `/local/solaris_design/`) | mounted by `docker-compose.yml`; after adding a mount run `docker compose -f docker/docker-compose.yml up -d homeassistant` (see `../ha/README.md`) |

## Reset (start from scratch)

```bash
docker compose -f docker/docker-compose.yml down
# broker: retained messages, discovery configs
rm -rf docker/mosquitto/data/*  && touch docker/mosquitto/data/.gitkeep
# HA: everything except configuration.yaml (accounts, MQTT integration, history)
find docker/homeassistant/config -mindepth 1 ! -name configuration.yaml -exec rm -rf {} +
```

MQTT users (`docker/mosquitto/config/passwd`) are kept. Delete that file to recreate them.

The data service keeps its database in the Docker volume `solaris-pgdata`, not in a folder
(PostgreSQL refuses Windows bind mounts). To start the database from scratch, or after changing
`POSTGRES_PASSWORD`:

```bash
docker compose -f docker/docker-compose.yml down
docker volume rm solaris-pgdata      # deletes ALL stored history and audit entries
```

## Changing ports

Edit `docker/.env`, for example `MQTT_PORT=11883`, `HA_PORT=18123` or `POSTGRES_PORT=5433`, then
run `up -d` again. Inside the stack, services always use `mosquitto:1883` and `postgres:5432`.
PostgreSQL is published on `127.0.0.1` only, never on the LAN.

## Broker users and permissions

The ACL is `mosquitto/config/acl`, which is committed and contains no secrets.
`MOSQUITTO_ACL` in `docker/.env` picks the file (default `acl`). `acl.proposed` is a dev-only
copy that also allows topics proposed to the MQTT contract reviewers but not merged yet (now:
`publisher` may write `solaris/nodes/+/sensors`, contract §3.6, branch `contract/mqtt-v0.1-sensors`,
and `datapublisher` its KPI topic; the tag topic `solaris/tags/+/location`, contract §3.5, is in `acl` since #24). Use it only to test such a proposal, then set
it back; after `docker compose -f docker/docker-compose.yml up -d mosquitto` the change is active.

| User | Can publish | Can subscribe |
|---|---|---|
| `publisher` (Gateway, simulator, you) | `solaris/nodes/+/battery\|heartbeat\|location` | nothing |
| `homeassistant` | `homeassistant/#`, `solaris/ha/#` | `solaris/nodes/#`, `solaris/ha/#`, `homeassistant/#` |
| `observer` (data-ingestor, read-only monitoring, debugging) | nothing | `solaris/#`, `homeassistant/#` |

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
| PostgreSQL | `postgres:18.7-trixie@sha256:eb63372c…41e1a` | 2026-11-23, `docker buildx imagetools inspect` |
| data-ingestor | built from `../ingestor/Dockerfile` on `python:3.12.16-slim-trixie@sha256:5e2bdb1b…4fa5b`; Python packages pinned in `../ingestor/requirements.txt` | 2026-11-23 |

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
| `required variable POSTGRES_PASSWORD is missing a value` (or `MQTT_OBSERVER_PASSWORD`) | Add it to `docker/.env` (First-time setup) |
| `Ports are not available … 5432` | A local PostgreSQL uses 5432. Set `POSTGRES_PORT=5433` in `docker/.env` |
| `data-ingestor` restarts, log `password authentication failed for user "solaris"` | `POSTGRES_PASSWORD` changed after the first start. Put the old one back, or reset the `solaris-pgdata` volume |
| Build fails: `CERTIFICATE_VERIFY_FAILED … unable to get local issuer certificate` (pip) | Antivirus (e.g. Avast HTTPS scanning) or a proxy re-signs HTTPS. Either exclude `pypi.org` and `files.pythonhosted.org` from its HTTPS scanning, or export its root certificate as PEM into `docker/certs/` (git-ignored) and set `EXTRA_CA_CERT=./certs/<file>.pem` in `docker/.env`. The certificate is used only during the build, never stored in the image. PowerShell export: `$c = Get-ChildItem Cert:\LocalMachine\Root \| ? Subject -like '*Avast*'`, then write `[Convert]::ToBase64String($c.RawData)` between `-----BEGIN/END CERTIFICATE-----` lines |
| `data-ingestor` log `broker refused connection: Not authorized` | `MQTT_OBSERVER_PASSWORD` doesn't match the `observer` user. Fix `.env`, then `up -d data-ingestor` |
