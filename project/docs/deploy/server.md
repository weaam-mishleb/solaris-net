# Solaris HQ on a server (SCRUM-68)

The HQ stack runs on a small cloud VM: Mosquitto, PostgreSQL, the ingestor, Home Assistant and the Field Console. Only the team can reach it, over Tailscale. The Gateway board stays on a team member's computer, which publishes to the server's broker over Tailscale ([gateway-remote.md](gateway-remote.md)).

```
team laptop ──Tailscale──► server 100.x.y.z ─┬─ :1883 Mosquitto (Tailscale IP only)
 (board on USB, publish.py)                  ├─ https://<server>.<tailnet>.ts.net ─ tailscale serve ─► 127.0.0.1:8123 HA
 team browsers ──Tailscale──────────────────►┘   PostgreSQL: no port at all
```

`(admin)` marks a step that needs the GitHub repository admin or the Tailscale tailnet owner.

## 1. The VM

- **Azure for Students → Create a virtual machine:**
  - Image: **Ubuntu Server 24.04 LTS**, x64.
  - Size: 2 vCPU / 4 GiB, for example **B2s**.
  - Authentication: SSH public key. It is only for the Azure console; day-to-day access is Tailscale SSH.
- **Networking:** set *Public inbound ports* to **None**. The network security group (NSG) then has no inbound rule from the internet. Do not add one later; Tailscale needs none.
- **OS disk:** 30 GB or more. Docker logs are rotated (`docker-compose.server.yml`); backups use about 20 MB a day.

## 2. Tailscale

1. `(admin)` In the Tailscale admin console:
   - On the [DNS page](https://login.tailscale.com/admin/dns), enable **MagicDNS** and **HTTPS Certificates**. `tailscale serve` needs both.
   - Under **Keys**, create a one-time **auth key** (not reusable, expires in 1 hour).
2. On the VM, before Tailscale runs, the only way in is Azure: VM → **Operations → Run command → RunShellScript**. Run:
   ```sh
   curl -fsSL https://tailscale.com/install.sh | sh
   tailscale up --ssh --hostname solaris-hq --auth-key 'tskey-auth-CHANGE_ME'
   ```
   The key is used once and expires; it is not needed again.
3. `(admin)` Under **Machines → solaris-hq → … → Disable key expiry**, so the server does not drop off the tailnet after 180 days.
4. `(admin)` Under **Users → Invite**, invite the team. The Personal plan allows up to 6 users.
5. From your laptop (in the tailnet): `ssh <azure-user>@solaris-hq`, then `sudo -i`. Every command below runs as root on the server.

## 3. Docker and the repository

1. Install Docker Engine and the Compose plugin from Docker's apt repository: <https://docs.docker.com/engine/install/ubuntu/>, "Install using the apt repository".
2. Make Docker wait for Tailscale at boot. Mosquitto binds to the Tailscale IP, which does not exist until Tailscale is up:
   ```sh
   mkdir -p /etc/systemd/system/docker.service.d
   cat > /etc/systemd/system/docker.service.d/10-after-tailscale.conf <<'EOF'
   [Unit]
   After=tailscaled.service
   Wants=tailscaled.service
   [Service]
   ExecStartPre=/bin/sh -c 'for i in $(seq 60); do tailscale ip -4 >/dev/null 2>&1 && exit 0; sleep 1; done; exit 0'
   EOF
   systemctl daemon-reload
   ```
3. Give the server read-only access to the private repository, with a deploy key:
   ```sh
   ssh-keygen -t ed25519 -N '' -C solaris-hq-deploy -f /root/.ssh/solaris_deploy
   cat /root/.ssh/solaris_deploy.pub
   printf 'Host github.com\n  IdentityFile /root/.ssh/solaris_deploy\n  IdentitiesOnly yes\n' >> /root/.ssh/config
   ```
   `(admin)` In GitHub, open **weaam-mishleb/solaris-net → Settings → Deploy keys → Add deploy key**, paste the `.pub` line, and leave **Allow write access** unticked.

   The alternative is a fine-grained personal access token, created by someone with access to the repository: that repository only, **Contents: Read-only**, with an expiry date. The deploy key is simpler: it is read-only, belongs to this repository only, and the admin can revoke it at any time.
4. Clone and get Python.

   > **Until #55, #57 and #58 are merged into `main`**, clone the branch that has all three, `demo/2026-12-09`: add `-b demo/2026-12-09` to the `git clone` below, and in §9 pull `origin demo/2026-12-09` instead of `origin main`. Once they are on `main`, switch back with `git checkout main && git pull --ff-only origin main`.

   ```sh
   git clone git@github.com:weaam-mishleb/solaris-net.git /opt/solaris-net
   apt-get install -y python3-venv
   python3 -m venv /opt/solaris-net/.venv
   /opt/solaris-net/.venv/bin/pip install -r /opt/solaris-net/project/simulator/requirements.txt
   ```
   Python is only for the tools (`ha_trust_proxy.py`, `clean_for_field.py`, `ha_tidy.py`); the stack itself runs in Docker. The tools look for the broker on `localhost:1883`, but on the server it listens only on the Tailscale IP, so tell them once:
   ```sh
   echo 'export SOLARIS_MQTT_HOST=$(tailscale ip -4)' >> /root/.profile && . /root/.profile
   ```

## 4. Secrets

All of them are new for the server. Never copy one from a laptop. Generate each password with `openssl rand -base64 24` and keep it in the team's password manager. Never put one in git, a chat or an issue.

| Secret | Created with | Goes into |
|---|---|---|
| `POSTGRES_PASSWORD` | `openssl rand` | `docker/.env` (set once, before the first start) |
| MQTT user `homeassistant` | `mosquitto_passwd` (below) | `mosquitto/config/passwd`; HA's MQTT integration (step 5); `docker/.mqtt-credentials` |
| MQTT user `publisher` | `mosquitto_passwd` | `passwd`; each Gateway laptop's local credentials file ([gateway-remote.md](gateway-remote.md)); `docker/.mqtt-credentials` |
| MQTT user `observer` | `mosquitto_passwd` | `passwd`; `docker/.env` (`MQTT_OBSERVER_PASSWORD`); `docker/.mqtt-credentials` |
| MQTT user `datapublisher` (only with data-kpi) | `mosquitto_passwd` | `passwd`; `docker/.env` (`MQTT_DATAPUBLISHER_PASSWORD`) |
| HA owner account | HA onboarding (step 6) | the password manager; HA keeps it in `.storage` |
| HA long-lived access token | HA → your profile → Security | `docker/.ha-token` (`server = <token>`), for the tools |
| Deploy key | `ssh-keygen` (step 3) | `/root/.ssh/solaris_deploy`; the public half in GitHub |

```sh
cd /opt/solaris-net/project/docker
cp .env.server.example .env
nano .env        # HQ_BIND_IP = `tailscale ip -4`; replace every CHANGE_ME
chmod 600 .env

# MQTT users: mosquitto_passwd asks for each password twice, so it never shows on screen or in shell history.
# -c (create the file) only for the first user.
docker compose run --rm --no-deps --entrypoint mosquitto_passwd mosquitto -c /mosquitto/config/passwd homeassistant
docker compose run --rm --no-deps --entrypoint mosquitto_passwd mosquitto /mosquitto/config/passwd publisher
docker compose run --rm --no-deps --entrypoint mosquitto_passwd mosquitto /mosquitto/config/passwd observer

# For the tools on the server (clean_for_field.py, ha_tidy.py); same format as docker/README.md
nano .mqtt-credentials && chmod 600 .mqtt-credentials
```

`docker/.env` sets `COMPOSE_FILE`, so every `docker compose` command in `docker/` uses both `docker-compose.yml` and `docker-compose.server.yml`. Run them from this folder.

## 5. Start

```sh
cd /opt/solaris-net/project/docker
docker compose up -d --build
docker compose ps                    # all "healthy" within ~2 minutes
ss -tlnp | grep -E ':(1883|8123|5432)\b'
#   expected: 100.x.y.z:1883 (Mosquitto) and 127.0.0.1:8123 (HA); nothing on 5432, nothing on 0.0.0.0
```

## 6. HTTPS for Home Assistant

Browsers only allow "My location" on HTTPS, so HA is reached through `tailscale serve`, with a certificate from Tailscale. HA must then trust exactly one proxy address. Since HA 2026.11 that setting is stored in HA, not in `configuration.yaml`, and [`docker/scripts/ha_trust_proxy.py`](../../docker/scripts/ha_trust_proxy.py) sets it.

1. **Onboarding:** HA only listens on 127.0.0.1, so open it through an SSH tunnel from your laptop:
   ```sh
   ssh -L 8123:127.0.0.1:8123 <azure-user>@solaris-hq       # then open http://localhost:8123 on the laptop
   ```
   - Create the owner account.
   - Add the MQTT integration: broker `mosquitto`, port `1883`, user `homeassistant`. Same as [docker/README.md](../../docker/README.md#connect-home-assistant-to-the-broker-one-time-in-the-browser).
   - Create a long-lived token for `docker/.ha-token`.
   - If the tunnel is refused, use instead, on the server: `apt-get install -y socat; socat TCP-LISTEN:8124,bind=$(tailscale ip -4),fork TCP:127.0.0.1:8123`. Open `http://solaris-hq:8124` and stop socat when done.
2. **Check the proxy address, then trust it:**
   ```sh
   cd /opt/solaris-net/project
   ../.venv/bin/python docker/scripts/ha_trust_proxy.py --show
   #   probe: 400 ... ; and: docker logs solaris-homeassistant 2>&1 | grep 'reverse proxy was received from'
   #   names the address HA sees: expected 172.31.0.1 (HQ_DOCKER_GATEWAY)
   ../.venv/bin/python docker/scripts/ha_trust_proxy.py --trust 172.31.0.1
   #   HA restarts; "probe 401 as expected: settings promoted"
   ```
   Trust only the address the log names. If the probe is not 401, the script does not confirm the change, and HA goes back to its previous settings within 5 minutes.
3. **Serve:**
   ```sh
   tailscale serve --bg http://127.0.0.1:8123
   tailscale serve status               # https://solaris-hq.<tailnet>.ts.net -> proxy http://127.0.0.1:8123
   ```
   The setting is kept across reboots.

## 7. Checks

From a team laptop in the tailnet:

1. **HA:** open `https://solaris-hq.<tailnet>.ts.net`. You get a valid certificate and a login page. The Field Console shows the `field-test` profile; area files are served from the repository.
2. **Broker accepts the publisher**, from `project/` on the laptop, with the server's publisher password ([gateway-remote.md](gateway-remote.md)):
   ```sh
   SOLARIS_MQTT_HOST=solaris-hq python simulator/publish_fixture.py --now --device-id hq-check-01 battery__nominal
   ```
3. **The ingestor stores it**, on the server:
   ```sh
   docker exec solaris-postgres psql -U solaris -d solaris -Atc \
     "select device_id, msg_type, received_at from telemetry_records order by id desc limit 3"
   ```
   `hq-check-01` must be listed. Remove the test node from HA again (from `/opt/solaris-net/project`): `../.venv/bin/python simulator/ha_tidy.py --apply --nodes hq-check-01 --no-sidebar --default-panel ''`. Its database row stays, because the tables are append-only.
4. **Nothing is reachable from the internet:** from a computer outside the tailnet, the VM's public IP answers on no port (`nc -vz <public-ip> 1883`, `8123`, `5432` all time out).

## 8. Backups

[`docker/scripts/backup.sh`](../../docker/scripts/backup.sh) writes a `pg_dump` of the database and a tar of the HA config (including `solaris/names.json`) into `/var/backups/solaris` (root-only) and keeps 7 days.

```sh
crontab -e
15 3 * * * /opt/solaris-net/project/docker/scripts/backup.sh >> /var/log/solaris-backup.log 2>&1
```

Run it once by hand and check `/var/log/solaris-backup.log` and `ls -l /var/backups/solaris`. The backups stay on the VM's disk: copy one off the server now and then (`scp` over Tailscale). Restore steps: [restore.md](restore.md).

## 9. Update

```sh
cd /opt/solaris-net && git pull --ff-only origin main
cd project/docker
docker compose up -d --build         # rebuilds the ingestor, recreates changed containers
docker compose restart homeassistant # HA reads ha/packages and the console files only at start
```

| Survives an update | Does not survive |
|---|---|
| the database (volume `solaris-pgdata`) | containers (recreated), anything changed inside one |
| HA config: users, MQTT setup, HTTP settings, history, `solaris/names.json` | container logs beyond the rotation (5 × 10 MB per service) |
| Mosquitto's retained messages (`mosquitto/data`) | messages sent while a service restarts (the Gateway's outage buffer resends them, [gateway-remote.md](gateway-remote.md)) |
| `docker/.env`, `.mqtt-credentials`, `.ha-token`, `passwd` (git-ignored) | |

Never run `docker compose down -v`: `-v` deletes the database volume.

## 10. Demo reset

[`simulator/tools/clean_for_field.py`](../../simulator/tools/clean_for_field.py) (dry run first, then `--apply`) clears retained MQTT topics and removes the Solaris devices from HA. It does not touch the database (it prints the `--since` time for the export). It also does not reset `solaris/names.json`; that is SCRUM-67.

```sh
cd /opt/solaris-net/project && ../.venv/bin/python simulator/tools/clean_for_field.py
```

## 11. Demo data without hardware

No board needed: [`gateway/tools/fake_nodes.py`](../../gateway/tools/fake_nodes.py) plays 3 nodes and sends real binary frames through the Gateway's own code (`publish.py`) to the server's broker. With `--tags 3` each node also sends its position and the tags it hears: 3 tags that stay next to a node and 1 that walks from node to node, so 4 tags in all. HA gives them names in first-seen order, "Node 1".."Node 3" and "Tag 1".."Tag 4", and they can be renamed in the Field Console. A heartbeat goes out every 5 s and a battery report every 15 s; it runs until stopped.

Once, for the Gateway code and tmux:

```sh
apt-get install -y tmux
/opt/solaris-net/.venv/bin/pip install -r /opt/solaris-net/project/gateway/requirements.txt
```

Start it in a tmux session, so it keeps running after you log out. It publishes as `publisher`, with the password from `docker/.mqtt-credentials`, which is loaded into the process only and never printed:

```sh
tmux new-session -d -s solaris-demo -c /opt/solaris-net/project \
  'set -a; . docker/.mqtt-credentials; set +a; SOLARIS_MQTT_HOST=$(tailscale ip -4) ../.venv/bin/python gateway/tools/fake_nodes.py --publish --tags 3'
tmux ls                              # "solaris-demo: 1 windows ..."
tmux attach -t solaris-demo          # watch it; Ctrl+B then D leaves it running
```

Node ids are `f0000001`..`f0000003`; tag ids are `7e570000`..`7e570002`, plus the walking tag `7e57ff00`. The nodes sit near `--lat 32.0853 --lon 34.7818` by default; add `--lat`/`--lon` to put them somewhere else. If `tmux ls` shows no session, the script exited: run the quoted command in the foreground to see why (usually a wrong password or `SOLARIS_MQTT_HOST`).

Stop it with Ctrl+C, the same as in a terminal:

```sh
tmux send-keys -t solaris-demo C-c
tmux kill-session -t solaris-demo 2>/dev/null; tmux ls   # "no server running" = gone
```

Then clean up as in §10. `clean_for_field.py --apply` refuses to run while `fake_nodes.py` is running, so stop it first:

```sh
cd /opt/solaris-net/project
../.venv/bin/python simulator/tools/clean_for_field.py           # dry run: lists what it would remove
../.venv/bin/python simulator/tools/clean_for_field.py --apply   # clears retained topics, removes the devices from HA
```

The demo rows stay in the database. To keep them out of an evidence export, use the `--since` time that `--apply` prints. `solaris/names.json` also keeps the demo names (SCRUM-67), so the next run with the same ids gets the same names.
