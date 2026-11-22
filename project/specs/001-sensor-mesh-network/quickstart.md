# Quickstart & Validation Guide: Solaris Net

Validates the feature end-to-end. Details of messages and topics are in
[contracts/](contracts/); entities in [data-model.md](data-model.md).

## Phase A: contracts and local stack (no hardware)

**Prerequisites**: Docker Desktop / Engine with Compose v2, Python 3.12. Commands run from
`project/`. Topic and payload details: `contracts/README.md`. Alert rules:
`docs/alert-policy.md`.

| # | Step | Command / action | Expected |
|---|---|---|---|
| P-A1 | Validate contracts | `python -m venv .venv && .venv/Scripts/pip install -r contracts/requirements.txt` then `python contracts/validate_examples.py` | Exit 0. Every `examples/valid/*` passes and every `examples/invalid/*` fails for its named rule. At least one valid example per message type (9) plus `gateway_status` and every `cmd_status` stage |
| P-A2 | Start stack | `cp docker/.env.example docker/.env`; create MQTT users with `docker compose -f docker/docker-compose.yml run --rm mosquitto mosquitto_passwd -c -b /mosquitto/config/passwd gateway <pw>` (repeat without `-c` for `homeassistant` and `simulator`); `docker compose -f docker/docker-compose.yml up -d` | Both containers healthy. HA at `http://localhost:8123`. `docker compose logs mosquitto` shows listeners on 1883 and 9001 |
| P-A3 | Connect HA | HA onboarding, then Settings → Devices → Add MQTT, broker `mosquitto`, port 1883, user `homeassistant` | MQTT integration connected. Package `solaris_alerts` loaded (helpers `input_number.solaris_*` visible) |
| P-A4 | Config check | `docker compose -f docker/docker-compose.yml exec homeassistant python -m homeassistant --script check_config -c /config` | No errors |
| P-A5 | ACL | Publish to `solaris/a1b2c3d4/nodes/0badcafe/cmd` as `gateway` | Denied (broker log). The same publish as `homeassistant` is allowed |
| P-A6 | Alert replay | Publish valid fixtures with `mosquitto_pub` (or the Phase B simulator): low-battery presence, out-of-bounds sensor, sensor-fault, Gateway offline LWT, `cmd_status` expired; then the matching "healthy" fixtures | Each alert in `docs/alert-policy.md` raises one persistent notification with the documented `alert_id` and a `solaris_audit` event (Developer Tools → Events). Healthy fixtures clear it. Repeating a fixture does not duplicate the alert |
| P-A7 | Offline formula | Publish presence with `checkin_period_s: 60` and `last_seen` = now, then wait | `offline` alert raised between 240 s and 300 s (3 × 60 + 60 s grace, 1-min sweep). A new presence clears it |
| P-A8 | Buffered ignored | Publish a buffered (`buffered: true`) out-of-bounds sensor fixture | No alert raised |
| P-A9 | Persistence | `docker compose restart` | Retained presence/status survive (Mosquitto `data/`). HA config and helpers persist |

Results are recorded in `docs/validation/<date>-phase-a.md` (constitution VIII).

## Prerequisites (hardware phases)

- 3+ ESP32-S3 boards with the selected LoRa radio (OD-1) and antennas; 1 configured as Gateway
  (Wi-Fi), ≥ 1 Relay (USB/mains power), ≥ 1 Edge (battery + sensor).
- Home Assistant with Mosquitto, InfluxDB and Grafana add-ons on the LAN.
- PlatformIO Core, Python 3.12.
- For energy tests: source-measure unit (e.g., PPK2/Otii).

## 1. Host-side tests (no hardware)

```bash
cd firmware && pio test -e native            # protocol, replay, buffer, config validation
cd ../tools && pip install -e . && pytest     # python decoder vs golden vectors, ingest
```
Expected: all pass; encoder/decoder agree byte-for-byte on `firmware/test/vectors/`.

## 2. Build & flash

```bash
cd firmware
pio run -e gateway -t upload
pio run -e relay   -t upload
pio run -e edge    -t upload
python ../tools/provision --port <COM> --gateway-pubkey <hex>   # each node
```

## 3. Home Assistant

Use the Phase A stack (P-A2/P-A3); `ha/packages/` and `ha/dashboards/` are mounted into
HA. Set Gateway Wi-Fi/MQTT (user `gateway`) via its serial setup menu.
Expected: Gateway device appears with diagnostics entities.

## Validation scenarios

| # | Scenario | Steps | Expected | Spec ref |
|---|---|---|---|---|
| V1 | Onboarding | Power Edge; approve in Fleet view | Pending entry appears < 1 min; readings appear after approval; total < 5 min | US5, SC-010 |
| V2 | Unapproved device | Power second Edge, don't approve | No entities/readings; `security` counter increments | FR-034, SC-009 |
| V3 | Multi-hop delivery | Edge out of Gateway range, Relay between, interval 60 s, 24 h | Readings every interval; hops = 2; PDR ≥ 95% via `tools/kpi pdr` | US1, SC-001 |
| V4 | Threshold alert | Heat sensor above `alert_high` | Priority frame; `out_of_bounds` alert; clears when cooled | US2, FR-003 |
| V5 | Offline alert | Unplug Edge battery | `offline` alert ≤ 3 missed intervals | SC-008 |
| V6 | Relay failover | Two relay paths; power off active relay | Delivery resumes < 5 min; relay shown offline | US3, SC-005 |
| V7 | Upstream outage | Stop Mosquitto 1 h (also power-cycle Gateway once) | After restart all readings in InfluxDB with original timestamps, ordered | US4, SC-007 |
| V8 | Remote config | Change interval 900 → 300 s in HA | `pending` → `applied` within 2 intervals; new cadence observed | US6, SC-010 |
| V9 | Replay | `tools/replay` re-injects a captured frame | Rejected, `security_reject` logged | FR-037, SC-009 |
| V10 | Forged command | Send COMMAND with bad auth tag | Node replies E_AUTH_FAIL, no action | FR-035 |
| V11 | Energy | Profile one full duty cycle at 900 s interval | Measured mWh/day recorded; projected life ≥ 12 months | SC-006 |
| V12 | OTA rollback | Interrupt OTA mid-transfer | Node boots previous firmware; version unchanged in HA | FR-039 |
| V13 | Replace node | Fleet → replace old with new pending node | New node inherits name/group/config | FR-042 |
| V14 | Backup/restore | Backup, change configs, restore | Values match backup | FR-041 |

KPI scripts (`tools/kpi`) compute PDR, latency p95, recovery time from MQTT captures and
InfluxDB; results are stored under `docs/validation/<date>-<scenario>.md` with raw data
(constitution VI).
