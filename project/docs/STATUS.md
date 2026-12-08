# Status: Ron's layer (Data & Home Assistant), updated 2026-12-09

Handoff note so a new session starts with the same context. Read this first, then the files it
links. Paths are relative to `project/` unless they start with `../`.

## Where things are

| | |
|---|---|
| Git | `origin/main` = `8e2d377` (PRs #35–#44 merged: #37 sensors contract, #38 `°C`/`µT` units, #39 Gateway receive/hold/outbox/USB = FR-005, #40 `seq_num`/LOCATION/tags = FR-007, #41 `SENSOR_DATA` → `sensors` = SCRUM-34, #42–#44; #26 closed). Branch **`005-ha-dashboard-telemetry`**: rebased on `8e2d377`, **pushed** (`docs/pr/005-pr-body.md` ready for Ron to open PR); backups `backup/005-2026-11-25-night`, `backup/005-2026-11-26`, `backup/005-2026-11-26-morning`; local `core.autocrlf=false`. Branch **`contract/mqtt-v0.1-common-fields`**: `ebab101`, **kept local until after Sunday's demo** |
| Broker ACL | Default `docker/mosquitto/config/acl` now includes `solaris/nodes/+/sensors` (#37) and `datapublisher` / `solaris/data/#`; `docker/.env` set to `MOSQUITTO_ACL=acl`, all 5 stack containers healthy |
| Constitution | **v2.0.3** (`.specify/memory/constitution.md`, T067 / I2): `ingestor/` is Ron's folder; MQTT contract row points at `contracts/mqtt-v0.1.md` ("every listed contract reviewer approves") |
| Field test (FT-01 v1.2, spec 004) | Bench test **Fri 27**, demo **Sun 29**, results Mon 30; **site coordinates still TBD**. Runbook: `docs/field-test/hq-runbook.md`, results template: `docs/field-test/hq-results-template.md`, 10-min E2E Gateway record: `docs/validation/2026-11-26-e2e-gateway.md` |
| Spec 005 / 003 | US0, US9 Field Console (`?v=14`), US11 node sensors, and FT-01 HQ gaps (`T131`–`T138`) all done and validated end-to-end against Yair's Gateway code. Spec 003: 83/84 done (only `T040` awaits `T035` after demo) |

## 2026-12-09: polling demo at HQ (contract v0.2 DRAFT, SCRUM-56 to SCRUM-59)

Branch **`feature/polling-hq`** (worktree `../solaris-polling`), based on **`contract/v0.2-polling`
(PR #53)**, not on main. PR body: `docs/pr/feature-polling-hq.md` (git-ignored, `gh` not logged in).

- **Rule: local dev broker only until PR #53 is approved.** v0.2 topics go only to a broker on this
  machine started with `MOSQUITTO_ACL=acl.proposed`; never to a shared or server broker. The default
  `acl` lets nobody publish them. `simulator/tools/poll_feed.py` refuses any non-loopback host.
- **SCRUM-56**: v0.2 schema, `validate_v02_message`, examples (5 valid, 12 invalid, 4 doc), the §5 lines
  in `acl.proposed` only.
- **SCRUM-58**: HA marks a polled node Offline after 3 unanswered polls (`sensor.solaris_poll_state`);
  `poll_feed.py` runs Yair's `poll_demo()` (PR #54, read-only checkout `../solaris-gw-polling`) live.
- **SCRUM-59**: panel "Polling demo (v0.2 draft)" at `/poll-demo` (`poll-demo.js?v=2`), a card per
  node and the poll timeline, en/he. Screenshots: `docs/pr/screens-polling/` (git-ignored).
- **SCRUM-57**: migration `0006_polls` (`polls`, `poll_responses`, append-only, INFO audit
  `poll_unmatched`), memory + PostgreSQL, answer-to-poll matching, `report polls`, poll CSVs and a
  `polling` section in `report export`. See `ingestor/README.md`, "Polls and answers".
- **Tests (2026-12-09)**: ingestor 237 passed on memory + PostgreSQL (throwaway `postgres:18.7`
  container, never the stack DB); `ha/tests` 101 passed, 3 skipped; `build.py --check` OK; contracts
  v0.1 18/25/5 and v0.2 5/12/4 OK. The PR #54 cases need `SOLARIS_GATEWAY_POLLING_DIR`.
- **Demo branch** `demo/2026-12-09` = main + #58 + #55 + #57 (server deploy note in
  `docs/deploy/server.md` §3.4 and §11). When #55 and #57 are both on main, `ha/tests/test_console.py`
  must accept `?v=18` (fixed on the demo branch in `dc40cdf`).

## 2026-11-26: FT-01 v1.2 HQ readiness, rebase onto `8e2d377`, default `acl`, 10-min E2E Gateway run

- **Rebase & hygiene**: rebased `005-ha-dashboard-telemetry` cleanly onto `origin/main` (`8e2d377`); set repo-local `core.autocrlf=false` so rebases no longer corrupt LF vendor/design checksums; verified `#38` units (`°C`, `µT`) match HA and simulator; promoted `sensors` and `datapublisher` into default `acl` (`MOSQUITTO_ACL=acl`).
- **FT-01 HQ gaps (`T131`–`T136`)**: `input_number.solaris_report_interval_s` (default `30 s`, min `10 s`, step `5 s`, `10 s` sweep, `3 × 30 s = 90 s` offline) shared by HA and Field Console; link diagnostics (`RSSI`, `SNR`, `hops`, `seq_num`) via `solaris/ha/nodes/<id>/link` + sparklines; 4-state 20-channel `edge_demo` tiles (`value`, `failed (null)`, `stale` with age, `never received`) + `20/20` counter; exact unrounded `lat`/`lon` + `fix_age_s`/`satellites`; `simulator/tools/clean_for_field.py` (clean start + session marker); `python -m ingestor.report export` (CSVs + `summary.json`/`summary.txt`); `simulator/tools/hq_versions.py`.
- **Automatic map (`T137`, `?v=14`)**: online 1-tile probe every 60 s (`Online map`/`Offline map`/`No map data` badge), active **OpenStreetMap (`osm`)** tiles from `localhost` (Esri fallback), background Overpass fetch (`2–15 km`, ≥ 60 s cooldown, clear failure note), `Prepare map for site`, `My location` (click-only), `Set Gateway`, and `50 m – 1 km` Gateway distance rings (ON by default when offline).
- **10-min E2E Gateway run (`docs/validation/2026-11-26-e2e-gateway.md`)**: clean start (`0` retained topics), `281` binary frames → `1178` MQTT messages via `gateway/publish.py -` (`0` bad frames, `0` contract violations), 3 nodes around HA Home, 50 tags (walker A→B in 1 cycle), Node B 100 m move in 4 s (`0.0 m` error), Node C offline at ~100 s and back online in `< 1 s`, `20/20` channels per node, `0` browser console errors, light + dark screenshots.
- **Field-day material (`T138`)**: `docs/field-test/hq-runbook.md` and `docs/field-test/hq-results-template.md`.
- **Tests**: `validate_examples.py` OK (`18 valid, 25 invalid, 5 doc examples`); ingestor in stack `213 passed, 1 skipped` (memory + PostgreSQL); dummy demo `34/34` PASS; `ha/tests` `71 passed` + `build.py --check` OK; host suite `307 passed, 39 skipped`. HA tidied (`0` test nodes/tags).

## 2026-11-27: node sensors for Sunday's demo (US11, T121–T128, deadline Sat 28)

- **Decisions (Ron)**: report interval 30 s (`LOCATION_INTERVAL_S=30`, profile `report_interval_s`
  30; 60 s with 4 nodes is the documented alternative). KPI publisher tried locally and working
  (`data-kpi`, `datapublisher`, `acl.proposed`); its ACL lines go into `acl` with the 005 PR.
  Delivery KPI = `link_report.py`; the ingestor shows seq gaps as info. PR #26 (revert of #21)
  was a mistake and is to be closed; #21 stays. PR #35 (Yair): approve. Ron handles both on GitHub
  (`gh` is not logged in here); Yair resolves #35's conflicts.
- **Contract §3.6 `sensors`** (branch above): `solaris/nodes/<id>/sensors`, retained, QoS 1,
  `readings[{sensor_id, name, unit, value}]`, names/units from the binary registry, `null` = failed
  read. Reviewers Yair, Weaam, Oshri, needed by Sat 28.
- **005 commits** `c472666`..`0f88b56`: ingestor table `sensor_readings` (migration 0004, applied
  on the stack) and `report sensors`; HA generic entities (`script.solaris_publish_sensor_discovery`)
  and Field Console tiles with sparklines (`?v=12`); `map_demo.py --sensors`; `acl.proposed` line;
  specs and `docs/validation/2026-11-27-node-sensors.md` (PASS with simulated readings).
- **Tests**: host 175 passed, 38 skipped; stack 208 passed, 1 skipped; `ha/tests` 66; contract
  18 valid, 25 invalid OK; dummy demo 33/33. `/speckit-analyze`: 0 critical, 0 high (C1, V1 fixed).
- **Stack now**: `docker/.env` `MOSQUITTO_ACL=acl.proposed` (needed for sensors and `datapublisher`
  until the contract merges), `data-kpi` running. HA tidied (test nodes removed).
- **Open**: the Gateway does not publish `sensors` yet (SCRUM-33 c: SENSOR_DATA gets its topic for
  Sunday; DEVICE_STATUS/NETWORK_STATUS/ERROR after). After the contract merge: move the sensors and
  `datapublisher` lines into `acl`, set `MOSQUITTO_ACL=acl`, rebase 005.

### Rebase 2026-11-26 and backups

- `git fetch --prune`, then `git rebase origin/main`: **no conflicts** (main changed no file that
  005 changes; in Ron's folders it only added others' `docs/analysis/`, `docs/validation/` files and
  #24's `ingestor/tests/test_models.py`).
- PR #24's uncommitted working files were stashed first (`stash@{0}`, also branch
  `backup/pr24-wip-2026-11-26`); `contracts/` now is main's (#24 + #29). The stash is kept, not dropped.
- After the rebase 8 checksummed files (7 under `ha/www/solaris/vendor/`, and
  `docs/design/mesh-field-console.html`) had CRLF line endings: written while replaying a commit
  older than the byte-exact `.gitattributes` rules, and hidden by git's stat cache. Backed up to the
  session scratchpad, deleted and checked out again; they match their blobs. **After any rebase,
  run `pytest ha/tests`** (the checksum tests catch it).
- Backup branches: `backup/005-ha-dashboard-telemetry-2026-11-26` (005 before this rebase),
  `backup/pr24-wip-2026-11-26`, plus `backup/wip-2026-11-25`, `backup/005-ha-dashboard-telemetry-2026-11-25`
  and the 2026-11-24 ones.
- Tests after the rebase: `validate_examples.py` OK (13 valid, 16 invalid, 4 doc examples); ingestor
  in the stack 170 passed (both back ends); dummy demo 32/32; `ha/tests` 57 passed; host suite 219
  passed, 33 skipped.
- Local-only: `docs/pr/`; `docker/.env` still has `MOSQUITTO_ACL=acl.proposed`: the default `acl`
  needs the tag lines now that #24 is merged (T073).

## 2026-11-26 evening: KPI publisher, spec fixes, US10, rebase

- **Rebased** onto `origin/main` `3ca8790` (#33, #34, #36: edge GPS/BLE, energy, field-demo build):
  no conflicts; 39 local commits (with this note), **not pushed**. During the replay the byte-exact vendor files
  and the design page came out with CRLF again (only line endings, checked): backed up in the
  session scratchpad, restored from the commits, then identical to their blobs. Backup branches:
  `backup/005-ha-dashboard-telemetry-2026-11-26b` (before this rebase), plus the earlier ones.
  Ron's files are identical before and after (`git diff` of the backup on ingestor, ha, simulator,
  docker, docs, specs/003, specs/005: empty).
- **Tests after the rebase**: `validate_examples.py` OK; ingestor in the stack 191 passed, 1
  skipped (both back ends); dummy demo 33/33; `ha/tests` 63; host suite 246 passed, 34 skipped;
  `build.py --check` OK.
- **Live KPI publisher** (T043–T049): `python -m ingestor.kpi`, service `data-kpi` (profile `kpi`):
  reporting rate at HQ (LOCATION cycles), never seq gaps; `link_report.py` is the official PDR.
  **Ron**: create the broker user `datapublisher` and `MQTT_DATAPUBLISHER_PASSWORD` in
  `docker/.env` (`docker/README.md`), and run on `acl.proposed` with `--profile kpi` to try it;
  the HA sensors (T050) wait for the KPI topic to be agreed (T039).
- **Broker**: `docker/.env` now `MOSQUITTO_ACL=acl`; tags publish and are stored on it.
- **Specs**: spec 003 says seq gaps are not losses; analysis fixes I1–I4, A1, T1, U1, C1 (60 s
  field-test interval = profile override); **US10 "full telemetry v0.2"** (P3, Boaz): spec only,
  open questions Q10-1 to Q10-4 (rates and energy, satellite subset, transport field, boards).
- **To check with Oshri**: his field-demo build (#36) wakes every **30 s** (`EDGE_INTERVAL_S=30`,
  60 as an option), while SCRUM-21 said 60 s. With 30 s, the console's 150 s staleness and the 60 s
  report cycles still work (two reports per cycle count once), but a 30 s cycle would show the
  rate more finely: set `LOCATION_INTERVAL_S=30` and the profile's `report_interval_s` if 30 s is
  final. #36 also adds sensor types 0x80–0x85 (altitude, IMU, magnetometer, heading, tilt): input
  for US10.

## 2026-11-26 inputs (Phase 11b, T106–T119, committed locally)

- **Contract #29 (SCRUM-33 a)**: a `seq_num` gap is an INFO `seq_gap` (migration
  `0003_seq_gap_audit`, applied on the stack), kept in `missing_data_events` as "seq gaps", never
  called missing or lost. `report delivery` = LOCATION cycles received ÷ expected at
  `--interval-s` (default 60 s), the **reporting rate at HQ**; the official field-test PDR is
  `tools/kpi/link_report.py` on the Gateway USB log. Proposed wording for spec 003 (US2, FR-013–016,
  SC-010) and spec 004 (KPI "Node position delivery") is in specs/005 research R18, for their
  owners (Yair for 004): **to send**.
- **SCRUM-33 b/c**: PR #26 (revert of #21) to be closed by Ron; no new topics before Monday
  (SENSOR_DATA, DEVICE_STATUS, NETWORK_STATUS → contract v0.2). **Decide with Yair before Thu 27.**
- **SCRUM-19**: sensor keys = the binary list (temperature, humidity, pressure, illuminance,
  soil_moisture, voltage), `INT32_MIN` = null. **SCRUM-21**: tag ids derived by the Gateway; field
  test 60 s → field-test profile stale after 150 s.
- **Gateway branches** (`feature/gateway-seq-num`, `-hold`, `-outbox`, `-serial`, no PRs yet): held
  and burst frames arrive in order with their real times; tests cover them (no `seq_gap`, latency
  from `gw_received_at`, cycles by timestamp). `--log` is the PDR source.
- **Broker**: the default `acl` has the tag topic (T111). Ron's local `docker/.env` still says
  `MOSQUITTO_ACL=acl.proposed`: set it to `acl` (the running broker was restarted on `acl`).
- **Map**: OpenStreetMap tiles online (active from HA, Esri World Street Map as fallback), live
  area from Overpass when no area file matches (IndexedDB, "Save area for offline"); field-test
  profile: no tiles, no fetch. Public Overpass was at capacity on 2026-11-26: the console retries
  with backoff; for the field test the area file is made before leaving.
- Records: `docs/validation/2026-11-26-console-osm.md`. Tests: host 236 passed / 33 skipped, stack
  181 passed (both back ends), dummy demo 33/33, `ha/tests` 63, `validate_examples.py` OK.

## Feature 005, User Story 0 (field test): done on the simulator

- T001–T018 and T094 done; T019 (bench test record) waits for Fri 27: runbook and empty record in
  `docs/validation/2026-11-27-field-test-bench.md`.
- F1–F8 pass (`docs/validation/2026-11-24-field-test-us0-sim.md`, re-run
  `docs/validation/2026-11-25-field-test-us0-rerun.md`). Note: F6's "PDR 1.0" uses seq gaps, which
  #29 says are not losses; it changes with the ingestor proposal.
- Tag KPIs on the day: `python simulator/tag_kpis.py --truth truth.csv --latest latest.csv`.
- HA is empty and tidy (`simulator/ha_tidy.py`): Field Console is the default page, operator sidebar.
- Next: copy the 2 tag lines from `acl.proposed` into `acl` (T073); before leaving, make the area
  file for the real site (`simulator/tools/fetch_area.py`) and set
  `SOLARIS_CONSOLE_PROFILE=field-test` in `docker/.env`; open the 005 PR when Ron says so.

## Feature 005 US9: map driven by device locations (T095–T105, committed)

- The console frames the devices (`console/fit.js`: median centre, > 20 km outliers named, stale and
  0,0 left out, auto-fit until the operator moves the map, *Fit to devices*); area files in
  `ha/www/solaris/areas/` + `index.json`, picked by the devices' centre;
  `simulator/tools/fetch_area.py` (`--from-ha`, `--lat/--lon`, `--from-area`, `--reindex`); the
  simulation runs around `center=gateway|home|lat,lon`.
- Tile layers: Map = **Esri World Street Map**, Satellite = Esri World Imagery (public, no key;
  never `tile.openstreetmap.org`, never CARTO, which needs an API key since August 2026). Referer
  on every tile request; a layer serving placeholders is hidden after a two-tile check. No area
  file: Map → Satellite → plain background. No device: HA home at zoom 13 with a hint.
- Profiles `dev` (online fallback) / `field-test` (no tile ever) via `SOLARIS_CONSOLE_PROFILE`.
  Panel `?v=10`.
- Record: `docs/validation/2026-11-25-console-device-map.md` (V29–V31, follow-ups 2026-11-26).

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
