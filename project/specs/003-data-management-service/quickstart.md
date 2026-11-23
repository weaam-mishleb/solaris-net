# Quickstart & Validation Guide: Phase B – Data Management Service

Proves the feature end to end without hardware. Tables and rules:
[data-model.md](data-model.md). Interfaces: [contracts/](contracts/). Decisions:
[research.md](research.md). Phase A setup ([002 quickstart](../002-phase-a-mqtt-mvp/quickstart.md))
must already work.

## Prerequisites

- The Phase A stack is set up (broker users including `observer`, HA with the MQTT
  integration).
- `docker/.env` has the new entries from `docker/.env.example`: `POSTGRES_PASSWORD`,
  `MQTT_OBSERVER_PASSWORD` (the password you gave `observer`) and optionally `POSTGRES_PORT`.
- A Python `.venv` with `contracts/requirements.txt` and `simulator/requirements.txt` (Phase A),
  plus `ingestor/requirements.txt` for host-side unit tests.
- Run all commands from `project/`. `C=docker/docker-compose.yml` below.
- Port 5432 taken by a local PostgreSQL install? Set `POSTGRES_PORT=5433` in `docker/.env`.
- Sequence numbers below are written `e:n` = boot counter e, per-boot counter n, i.e.
  `seq_num` = e × 65 536 + n (spec D3). For example 5:10 = 327690, 5:14 = 327694, 6:0 = 393216.

## Setup

```bash
docker compose -f $C up -d --build        # 4 services; migrations run automatically
docker compose -f $C ps                   # all 4 (healthy)
```

SQL shortcut used below:
`sql() { docker compose -f $C exec -T postgres psql -U solaris -d solaris -At -c "$1"; }`

## Validation scenarios

| # | Scenario | Steps | Expected | Spec |
|---|---|---|---|---|
| B1 | Stack and schema | From a stopped stack, time `up -d` until 4× healthy. Run `sql "\dt"` | Under 2 min. Tables `telemetry_records`, `audit_logs`, `missing_data_events`, `node_state`, `alembic_version` exist | FR-001/002, SC-001 |
| B2 | History and extra fields | `publish_fixture.py --now battery__nominal heartbeat__with_uptime location__nominal`, then `battery__extra_fields`. Also send a battery message with extra `temperature: 24.5` using `mosquitto_pub -u publisher -r` (not HA `mqtt.publish`, see research R15) | 1 row per message with typed columns. `sql "select extra_data from telemetry_records where extra_data ? 'temperature'"` returns it. `extra_data @> '{"rssi": -97}'` finds `battery__extra_fields`. `uptime_sec` sits in `extra_data`. One `node_onboarded` audit for node-01 | US1, FR-005/006/008, SC-006 |
| B3 | Rejected message | `mosquitto_pub` as `publisher`: `{"device_id":"node-01","type":"battery","timestamp":"2026-11-23T10:00:00Z","voltage":"3.7","percentage":50}` | No new record. One `message_rejected` audit naming `voltage`. Service still healthy | US1-AS4, FR-007 |
| B4 | Gap 5:10 → 5:14 | Publish a battery for a fresh node with `seq_num` 327690 (5:10), then 327694 (5:14) | `missing_data_events`: expected 327691, received 327694, missing 3. A matching `sequence_gap` audit with `epoch: 5` (its `missing_event_id` links them) | US2-AS1, FR-014 |
| B5 | Latency vs location age | `publish_fixture.py battery__gateway_fields` (keep its timestamps, no `--now`), then `mosquitto_pub -u publisher -r` a `location` with `gw_received_at` 40 s after its `timestamp` | Battery row: `latency_sec` 2.400. Location row: `latency_sec` NULL, `location_age_sec` 40.000 | US3, FR-010/011, SC-004 |
| B6 | Clock audit | `publish_fixture.py --now heartbeat__clock_unsynced` twice (as a fresh node via `--device-id`), then `--now heartbeat__with_uptime` for the same node | Exactly one `clock_unsynchronized`, then one `clock_resynchronized`. Latency NULL for the gateway-sourced rows | US3-AS4, FR-012 |
| B7 | Duplicate, wrap, reboot, backward, restart | Continue B4: 5:12 (327692), then `restart data-ingestor`, then 5:15 (327695); new node: 5:65535 (393215) then 6:0 (393216); then 7:0 (458752); then 6:0 again as a late one (393216 with a new timestamp) | 5:12 stored, marked duplicate, no gap. After the restart 5:15 gives no gap. 5:65535 → 6:0 is `next` (no reset, no gap). 7:0 gives `sequence_reset` reason `reboot` (info, `previous_epoch` 6, `new_epoch` 7), no missing. 6:0 after 7:0 gives `sequence_reset` reason `backward`. **No duplicate rows** from retained replays (`select count(*) … group by replay key having count>1` is empty) | US2-AS2..6, FR-013/015/016/017, SC-005 |
| B8 | Online/offline audit | Set HA `report_interval_min`=1, `missed_reports`=2 (Phase A Q7), stop publishing node-01 for 3 min, then publish once. Restart the ingestor | One `node_offline` and one `node_online`. After the restart: **no** new online/offline entries | US4-AS1/2, FR-021 |
| B9 | Immutability | `sql "update audit_logs set severity='info'"`, then `delete from audit_logs`, then `truncate audit_logs cascade` | All three fail with the `solaris_forbid_change` error. Row count unchanged. (A plain `truncate audit_logs` is refused even earlier, by the foreign key from `missing_data_events`) | US4-AS4, FR-020, SC-009 |
| B10 | Continuous run, PDR and latency | `publish_fixture.py --loop --nodes 10 --interval 1 --count 50 --drop-rate 0.1 --gateway-clock-rate 0.05 --seed 7` (about 1 000 sent). Then `report delivery` and `report latency --since <start>` | Per node: `missing` = the publisher's `skipped` exactly. All sent messages stored (`received`). Every row `received_at − gw_received_at < 2 s`. Latency p50 about 1 s; gateway-clock rows have none | US3/US6, FR-018/028/029, SC-002/003/010 |
| B11 | Anomaly | `--loop --nodes 1 --interval 0.2 --count 40 --seed 3` (stable voltage), then one battery message at the last voltage − 0.5 V with the next `seq_num` | Exactly one `anomaly` audit (metric `voltage`, \|z\| > 2.5) and none for the 40 normal messages. `report stats --device sim-01` shows the window | US5, FR-022/023/025, SC-007 |
| B13 | Store & forward | `--loop --nodes 4 --forward-nodes 2 --forward-delay 600 --interval 15 --count 80 --seed 5` (default HA offline window, 45 min) | For sim-01/02: rows arrive in batches; `received_at − gw_received_at` up to ~600 s, latency still 0.2–2 s (mesh only). Zero duplicate markers, zero gaps beyond the publisher's skips, no `node_offline` audit and no HA offline alert | Edge case *Store & forward delay*, D2, SC-011 |
| B14 | Reboots | `--loop --nodes 5 --interval 1 --count 100 --reboot-rate 0.05 --drop-rate 0.1 --seed 11` | `sequence_reset` (reason `reboot`) count per node = the publisher's `reboots` column; `missing` = `skipped` per node (a boot's first message is never skipped) | US2-AS4, FR-016, SC-012 |
| B12 | Tests and decoupling | Host: `pytest ingestor/tests` (Postgres tests skipped). Stack: `docker compose -f $C run --rm -e TEST_DATABASE_URL=… data-ingestor pytest ingestor/tests` | Host: all pass, with the skips listed. Stack: all pass, including the contract suite for **both** `memory` and `postgres` | US7, FR-026/027, SC-008 |

SC-007 note (research R9): the < 1 % false-anomaly bound assumes the simulator's bounded
uniform voltage noise. With Gaussian noise, a |z| > 2.5 rule flags about 1.2 % by definition.

Record the outcomes in `docs/validation/<date>-phase-b.md`: commands, timings (B1, B10),
publisher exit summaries, and `report delivery`/`latency` outputs as raw data (constitution
VIII).

## Reset (start the database from scratch)

```bash
docker compose -f $C down
docker volume rm solaris-pgdata      # deletes ALL stored history and audit entries
```
