# Status: Ron's layer (Data & Home Assistant), updated 2026-11-24 (after PR #20)

Handoff note so a new session starts with the same context. Read this first, then the files it
links. Paths are relative to `project/` unless they start with `../`.

## Where things are

| | |
|---|---|
| Git | **Phase B merged into `main` as PR #20** (merge commit `76cadcc`, 2026-11-24). Branch `003-data-management-service` is done; start new work on a fresh branch from `origin/main` |
| Older branches | `Ron` and `002-phase-a-mqtt-mvp`: fully merged into `main`, nothing pending |
| Constitution | v2.0.2 (`.specify/memory/constitution.md`): `ingestor/` is Ron's folder |
| Spec Kit feature | `specs/003-data-management-service/` (`.specify/feature.json` points at it), revised 2026-11-23 after Yair's review (decisions D1–D3, answers A1–A4) |
| Contract change in review | **PR #21** (branch `contract/mqtt-v0.1-seq-and-an-clock`, commit `f278b15`): contract v0.1 §5.5 `seq_num` = epoch × 65 536 + seq, `gw_received_at` = first device off the mesh, Advanced Node clock rule; §7 Q2–Q5 answered. Open, reviewers Yair, Weaam, Oshri |

### Uncommitted work

None. Everything listed in earlier versions of this file (Dockerfile CVE fixes and optional
build CA, simulator demos, spec revision, US3 implementation, validation records) is in `main`
through PR #20. Local-only: `docs/pr/` holds the PR body drafts and is excluded via
`.git/info/exclude`.

## What exists

**Phase A (spec 002, done, on `main`)**: Mosquitto 2.1.4 + Home Assistant 2026.11.2 stack in
`docker/`, MQTT contract v0.1 (`contracts/`), HA package `ha/packages/solaris.yaml` (auto-
registration, battery/offline alerts, map pin per node), fixture publisher. Broker users:
`publisher` (writes node topics), `homeassistant`, `observer` (read-only).

**Phase B (spec 003, implemented)**: `ingestor/`, the `data-ingestor` service plus PostgreSQL 18.7.
- Subscribes as `observer` to `solaris/nodes/+/+` and `solaris/ha/nodes/+/online`.
- Pipeline (`worker.py`, `Handler`): empty payload → ignored (retained clear) → JSON → shared
  contract validator → replay check → Pydantic model → onboarding → `seq_num` classification →
  anomaly score → one atomic save.
- Tables: `telemetry_records` (typed columns + `extra_data` JSONB/GIN), `audit_logs` and
  `missing_data_events` (append-only, trigger `solaris_forbid_change`), `node_state`.
- `TelemetryRepository` interface; PostgreSQL and in-memory back ends, one contract test suite.
- `python -m ingestor.report delivery|latency|stats|audit`.
- **No contract v0.2** (D1): `gw_received_at` / `timestamp_source` are contract v0.1 §5.5 fields.
- **`seq_num`** = epoch × 65 536 + seq (D3, A4). The firmware wraps seq into epoch + 1, so d == 1
  is always "next"; a newer epoch is a `reboot` reset (info, no missing count), an older one
  `backward`; within one epoch the Phase B rules (gap ≤ 1 000, `forward_jump`, duplicate, `zero`).
- **Latency** = `gw_received_at − timestamp` for battery/heartbeat, mesh latency only (D2); none
  without `gw_received_at` (unsynced Advanced Node, A3) or with a gateway clock. Location: fix age.
  Clock-source changes audited once (`clock_unsynchronized` / `clock_resynchronized`).
- Simulator: `publish_fixture.py --loop --nodes --interval --drop-rate --count --seed` (still the
  old "+1 from 0" numbering until T074).
- Tests: 153 pass in the stack (both back ends), 0 xfail; host 125 pass, 28 skipped (PostgreSQL).
- Validation records: `docs/validation/2026-11-23-phase-b.md` (B1–B4, B7–B12) and
  `docs/validation/2026-11-23-phase-b-us3.md` (revision: demo 32/32, B5, B6).
- Design: `specs/003-data-management-service/` (spec, plan, research R1–R18, data-model,
  contracts/, quickstart B1–B14, tasks: 67/84 done).

## Open work (tasks in `specs/003-data-management-service/tasks.md`)

1. **Contracts PR #21** (T085) is open for review by Yair, Weaam and Oshri. When it is merged,
   the contract text matches what the ingestor already does.
2. **T035** (the `validate_common_fields` check in `contracts/`) is **not** in PR #21; it needs
   its own contracts change for the reviewers. **T040** (storing unknown message types) waits for
   it. T036 adds the one missing example (`location__fix_age`).
3. **I2, decided by the team in T067**: who must approve MQTT contract changes. The constitution
   row says Yair, Ron; the contract header lists Yair, Oshri, Weaam. Proposed: Option A "Yair, Ron,
   plus the owner of any field a change touches" or Option B "all four". T067 also points the
   row at `contracts/mqtt-v0.1.md` (it still names spec 001's file).
4. **Simulator and demos**: T057 (`gw_received_at`, `--gateway-clock-rate`), T074 (boot counters,
   wrap, `--reboot-rate`, `.sim-state.json`), T075 (store & forward), T076 (`map_demo.py`
   numbering; the dummy demo already has the new cases), T077, T078 (READMEs; STATUS is current).
5. **Validation**: T079 (B4/B7 in boot:counter form), T080 (B14 reboots), T081 (B13 store &
   forward), T082 (B10 with latency), T083 (record).
6. **T084**: OQ-3 is still partly open (Weaam: does every per-boot number become exactly one MQTT
   message?). OQ-1, OQ-2 answered (A3, A4).
7. `docker/.env` is also loaded by the Mosquitto and HA containers (`env_file`), so DB/observer
   passwords are visible there. Phase A config; left for review.

## Environment (this Windows machine)

- **Start Docker Desktop first**; wait for "Engine running". `docker compose` fails with
  `dockerDesktopLinuxEngine … cannot find the file` otherwise.
- **Avast HTTPS scanning** re-signs TLS. Effects: `git push/fetch` needs
  `git -c http.sslBackend=schannel …`; image builds need `EXTRA_CA_CERT=./certs/avast-root.pem`
  in `docker/.env` (already set; cert exported to `docker/certs/avast-root.pem`, git-ignored).
- A local PostgreSQL holds port 5432, so `POSTGRES_PORT=5433` in `docker/.env`.
- Secrets (git-ignored, never commit): `docker/.env` (`POSTGRES_PASSWORD`,
  `MQTT_OBSERVER_PASSWORD`, `POSTGRES_PORT`, `EXTRA_CA_CERT`), `docker/.mqtt-credentials`
  (publisher/HA/observer logins), `docker/.ha-token` (HA long-lived token; extract the JWT with
  the regex `eyJ[\w-]+\.[\w-]+\.[\w-]+`), `docker/mosquitto/config/passwd`.
- Host Python: `.venv` (3.13) with `contracts/`, `simulator/` and `ingestor/` requirements.
- Git Bash long heredocs containing Python sometimes fail to parse: write scripts to a file.

## Everyday commands (from `project/`)

```bash
C=docker/docker-compose.yml
docker compose -f $C up -d [--build]          # 4 services healthy in ~25 s
set -a; . docker/.mqtt-credentials; set +a     # publisher login for the simulator
.venv/Scripts/python simulator/test_phase_b_dummy.py
.venv/Scripts/python simulator/map_demo.py [--walk 60]
docker compose -f $C exec data-ingestor python -m ingestor.report delivery --since 2026-11-23T00:00Z
docker compose -f $C exec postgres psql -U solaris -d solaris
.venv/Scripts/python -m pytest ingestor/tests                      # host: postgres tests skipped
docker compose -f $C run --rm --no-deps --entrypoint "" data-ingestor \
  python -m pytest ingestor/tests -p no:cacheprovider               # both back ends
```

HA: <http://localhost:8123> (Map in the sidebar). Test nodes still in HA: `demo-xxxx` (+ `-w`,
`-r`, `-g`, `-l` sub-nodes) from the demo, `b5-node`, `b6-node`, and `map-01…06`. Remove one with `script.solaris_remove_node`
(`device_id: …`).

## Working agreements

- Commit and push only when Ron asks; never commit secrets. Push with
  `git -c http.sslBackend=schannel push`.
- Exact version pins (constitution V); contract files change only with the listed reviewers
  (constitution I); `ingestor/`, `ha/`, `simulator/`, `docker/`, `docs/` are Ron's.
- Keep `docs/validation/` records with raw outputs for any validation run (constitution VIII).
