# Status: Ron's layer (Data & Home Assistant), updated 2026-11-24 (feature 005 US0: field-test tags)

Handoff note so a new session starts with the same context. Read this first, then the files it
links. Paths are relative to `project/` unless they start with `../`.

## Where things are

| | |
|---|---|
| Git | **Phase B merged into `main` as PR #20** (merge commit `76cadcc`, 2026-11-24). Branch `003-data-management-service` is done; start new work on a fresh branch from `origin/main` |
| Older branches | `Ron` and `002-phase-a-mqtt-mvp`: fully merged into `main`, nothing pending |
| Constitution | v2.0.2 (`.specify/memory/constitution.md`): `ingestor/` is Ron's folder |
| Spec Kit feature | **`specs/005-ha-dashboard-telemetry/`** (`.specify/feature.json` points at it), branch `005-ha-dashboard-telemetry` (local; fast-forwarded to `origin/main` f537eca on 2026-11-24 night, work still uncommitted). Renumbered from 004 because Yair's PR #23 uses `specs/004-field-test-locations`. **Priority: User Story 0** = spec 004's Data & HA rows (FR-008 tags contract, FR-009 HA map, FR-010 ingestor), deadline Thu 2026-11-26; the dashboard stories come after it |
| Field test (spec 004, Yair, PR #23) | Contracts merged Wed 25, layers done against mocks Thu 26, bench test Fri 27, field test Sat/Sun, results Mon 30 |
| Contract change in review | **PR #24** (branch `contract/mqtt-v0.1-tags`, from `origin/main` 2382242; commits `d56b6cd` contract, `26a38b4` test fix; **2026-11-24 night: local commit adds optional `timestamp_source` (Yair's review), not pushed: see `docs/pr/overnight-2026-11-24.md`**): §3.5 `solaris/tags/<tag_id>/location`, schema `$defs/tag_location`, 8 examples, validator topic-family dispatch, §6, Q6, plus `ingestor/tests/test_models.py` (node fixtures only). Needed by Wed 25; merge after #21 (one §7 table conflict, I rebase). Reviewers Yair, Weaam, Oshri. Body: `docs/pr/contract-tags-pr-body.md` |
| Contract change in review | **PR #21** (branch `contract/mqtt-v0.1-seq-and-an-clock`, commit `f278b15`): contract v0.1 §5.5 `seq_num` = epoch × 65 536 + seq, `gw_received_at` = first device off the mesh, Advanced Node clock rule; §7 Q2–Q5 answered. Open, reviewers Yair, Weaam, Oshri |

### Uncommitted work (nothing committed yet; commit only when Ron says)

Two changes share the working tree; split them by path when committing:

| Goes to | Files |
|---|---|
| **Already in PR #24** (identical copies stay here; they disappear from the diff once #24 is in `main` and this branch is rebased) | `contracts/mqtt-v0.1.md`, `contracts/schemas/mqtt-v0.1.schema.json`, `contracts/validate_examples.py`, `contracts/README.md`, `contracts/examples/v0.1/{valid,invalid}/tag_location__*.json`, `ingestor/tests/test_models.py` |
| **Feature 005 PR** (`005-ha-dashboard-telemetry`, opened only after the contracts PR is merged) | `specs/005-ha-dashboard-telemetry/`, `docs/design/mesh-field-console.html`, `ha/www/solaris/`, `ha/tests/test_console.py`, `simulator/fetch_osm_area.py`, `docs/validation/2026-11-24-field-console*`, `docs/design/ha-integration-proposal.md`, `ingestor/` (tag pipeline, migration 0002, `report tags`, `tests/test_tags.py`), `ha/packages/solaris.yaml` (tag trackers, node pin icon), `simulator/map_demo.py`, `docker/` (selectable ACL, `acl.proposed`, `.env.example`), READMEs, `docs/validation/2026-11-24-field-test-us0-sim.md`, this file |

Local-only: `docs/pr/` (PR body drafts, excluded via `.git/info/exclude`); `docker/.env` has
`MOSQUITTO_ACL=acl.proposed` for testing the tag topic, set it back to `acl` (or remove it) after
the contracts PR is merged and the tag lines are in `acl`.

## Feature 005, User Story 0 (field test): done on the simulator

- Tasks T001–T018 of `specs/005-ha-dashboard-telemetry/tasks.md` done; T019 (bench test record)
  waits for Fri 27.
- Validation `docs/validation/2026-11-24-field-test-us0-sim.md`: F1–F8 pass (contract validator OK;
  170 ingestor tests in the stack; 21 tag trackers on the HA Map; walking tag; no node/tag clash;
  32 sightings stored, each frame counted once, PDR 1.0; invalid tag message rejected).
- Run: `python simulator/map_demo.py --nodes 3 --tags 20 --walk-tag 20` (needs `acl.proposed`
  until the contracts PR is merged), then `python -m ingestor.report tags --since … [--latest]`.
- Next: PR #24 merged by Wed (after #21); then rebase this branch on `main`, copy the 2 tag
  lines from `acl.proposed` into `acl` (T014) and open the feature PR; bench test Fri 27 (T019).

## Feature 005 after US0: Setup, Foundational and US2 done (2026-11-24, uncommitted)

- Tasks T020–T038 done (T019 waits for the bench test; next: US8 T039–T042, then US1).
- T024 checks in HA 2026.11.2 (research R2 verification, R9): automatic sections are
  `strategy: {type: entities, entity_types, target: {area_id|label_id}}`; discovery
  `suggested_area` creates the area; an empty notify group is not created and a missing notify
  action stops a script even with `continue_on_error`, so `notify_members/00-noop.yaml` (a
  `command_line` no-op) is committed. New entity ids start with the area name: look entities up by
  `unique_id`.
- HA package: kind table + one prefix lookup, 12 per-kind interval helpers + 7 thresholds
  (`solaris_defaults_seeded_v2`), one discovery script (`expire_after` = missed × kind interval,
  `suggested_area`, diagnostics), offline sweep per kind, re-registration on interval change, all
  alerts through the generated bilingual `script.solaris_notify` → `notify.solaris_operators`.
- Dashboards: `ha/dashboards/build.py` (PyYAML 6.0.4) generates `solaris-he` / `solaris-en`
  (4-view frame, loaded by HA) and `ha/packages/solaris_notify.yaml`; `ha/tests` 9 pass.
- Checked live: kinds and areas (`sm-91`, `cow-91`, `atv-91`, `zz-91`), expire_after 1800 s for a
  collar, low-battery and offline/back-online alerts via `solaris_notify`, interval change
  republishes. Open observation: once, the offline sweep did not fire for ~40 min after an HA
  restart (manual trigger worked, later minutes fired normally); not reproduced.
- Test nodes left in HA: `sm-91`, `cow-91`, `atv-91`, `zz-91`, `tag_0000a1b2`, map-01…03 tags
  `a1b2…`; empty area `solaris_r2_probe` (delete in Settings → Areas).

## Feature 005 User Story 9: Field Console built (2026-11-24, uncommitted)

- New P2 story (spec FR-050–FR-060, SC-013–SC-015, research R16, data-model §11, tasks T074–T083
  all done; quickstart V21–V25). Planned to start after the bench test; built early on request.
- Two sidebar pages from `panel_custom` in `ha/packages/solaris.yaml`: **Field Console**
  (`ha/www/solaris/field-console.js`, the simulator's look on live HA data, offline, en/he) and
  **Network design (simulated)** (the unchanged `docs/design/mesh-field-console.html` in a frame).
  `docker-compose.yml` mounts `ha/www/solaris` and the simulator file read-only (needs
  `docker compose up -d homeassistant` once). Module URLs `?v=1`: raise on every JS change.
- Vendored Leaflet 1.9.4 + IBM Plex 5.3.0 (`ha/www/solaris/vendor/`, checksums); site map
  `ha/www/solaris/area.json` from `simulator/fetch_osm_area.py` (now the simulator's Negev area;
  **regenerate for the real site with `--gateway` once spec 004 Q4 picks it**).
- Validation `docs/validation/2026-11-24-field-console.md` (+ screenshots): V21, V22, V23, V25 pass,
  V24 language pass; non-admin browser login not done. `ha/tests` 23 pass, `build.py --check` 0.
- Screenshot tool (Playwright in a scratch venv, admin token injected) is not in the repo.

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
