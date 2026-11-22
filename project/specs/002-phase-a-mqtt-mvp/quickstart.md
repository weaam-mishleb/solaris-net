# Quickstart & Validation Guide: Phase A MVP (v0.1)

Proves the feature end to end without hardware. Payload rules: [contracts/mqtt-v0.1.md](../../contracts/mqtt-v0.1.md). Entities and defaults:
[data-model.md](data-model.md). Design decisions: [research.md](research.md).

## Prerequisites

- Docker Desktop or Docker Engine with Compose v2; ports 1883 and 8123 free (or set
  `MQTT_PORT`/`HA_PORT` in `docker/.env`).
- Python 3.12.
- Run all commands from `project/`. Shell examples are POSIX. On Windows, use Git Bash or
  PowerShell with the equivalent path separators.

## Setup

```bash
# 1. Contract tooling
python -m venv .venv && . .venv/Scripts/activate        # Linux/macOS: .venv/bin/activate
pip install -r contracts/requirements.txt -r simulator/requirements.txt

# 2. Stack
cp docker/.env.example docker/.env
docker compose -f docker/docker-compose.yml run --rm --no-deps --entrypoint mosquitto_passwd \
  mosquitto -c -b /mosquitto/config/passwd homeassistant <ha-password>
docker compose -f docker/docker-compose.yml run --rm --no-deps --entrypoint mosquitto_passwd \
  mosquitto -b /mosquitto/config/passwd publisher <pub-password>
docker compose -f docker/docker-compose.yml run --rm --no-deps --entrypoint mosquitto_passwd \
  mosquitto -b /mosquitto/config/passwd observer <observer-password>
docker compose -f docker/docker-compose.yml up -d
```

Then open `http://localhost:8123` and finish HA onboarding. Add the MQTT integration with
broker `mosquitto`, port `1883`, user `homeassistant`. Then restart HA once
(`docker compose -f docker/docker-compose.yml restart homeassistant`), so the Solaris ingest
automation can subscribe.

## Validation scenarios

| # | Scenario | Steps | Expected | Spec |
|---|---|---|---|---|
| Q1 | Contract check | `python contracts/validate_examples.py` | Exit 0. Every `valid/` file passes. Every `invalid/` file fails, and the message names its `expect_error` field | FR-011, SC-003 |
| Q2 | Stack up | `docker compose -f docker/docker-compose.yml ps` | Both services `running`/`healthy`. Broker log shows the listener on 1883 and no anonymous access | FR-001, US1 |
| Q3 | Config check | `docker compose -f docker/docker-compose.yml exec homeassistant python -m homeassistant --script check_config -c /config` | No errors. The 8 `input_number.solaris_*` helpers have the defaults in data-model *AlertSettings* | FR-023 |
| Q4 | Auto-registration | `python simulator/publish_fixture.py --user publisher --password <pw> --now battery__nominal heartbeat__with_uptime location__nominal` | Within 10 s, device "Solaris node-01" exists with 5 entities: voltage, percentage, last seen, map pin, online | US3, FR-012, SC-004 |
| Q5 | Second node | Publish `battery__nominal` with `--device-id node-02` | A second device. node-01 values are unchanged | US3-AS4 |
| Q6 | Battery alerts | Publish `battery__warning` (15 %), then `battery__critical` (8 %), then `battery__recovered` (23 %) | Notification `solaris_low_battery_node-01` appears as a warning, is replaced by critical (one notification only), then is dismissed | US4, FR-019/020, SC-005 |
| Q7 | Offline alert | Set `report_interval_min` = 1 and `missed_reports` = 2, then stop publishing for node-01 | Between 120 s and 180 s: notification `solaris_offline_node-01` appears and `binary_sensor` online turns off. Publishing any fixture clears both within 10 s | FR-021/022, SC-006 |
| Q8 | Tolerant reader | Publish `battery__extra_fields`. Then use `mosquitto_pub` to send to `solaris/nodes/node-01/sensor_data` | Entities update normally, with no errors in the HA log, and no new entity is created | FR-016, SC-007 |
| Q9 | Reserved topic | `mosquitto_pub -u publisher … -t solaris/nodes/node-01/cmd -m '{}'` | Broker drops it, and nothing reaches subscribers. Check with a `homeassistant` subscriber: Mosquitto does not log ACL denials at the configured log levels | FR-018 |
| Q10 | Persistence | `docker compose -f docker/docker-compose.yml restart`, wait for healthy | Devices and last values are still shown, helper values keep any edits, and no burst of offline alerts appears | FR-002, SC-002 |
| Q11 | README | Open `../docs/README.md` team section | Exactly Oshri Zalman, Weaam Mishleb, Yair Cohen, Ron Perelman | FR-026, SC-009 |

Record the outcomes in `docs/validation/<date>-phase-a-mvp.md`: the commands, timestamps for
Q4, Q6 and Q7, and screenshots of the device page.
