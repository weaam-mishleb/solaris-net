# Validation report: Phase A MVP (spec 002), 2026-11-21

**Guide**: `../../specs/002-phase-a-mqtt-mvp/quickstart.md`
**Host**: Windows 11 Pro, Docker Engine 28.0.4 (Docker Desktop), Python 3.13.9. The plan
targets 3.12, and the tooling uses no features newer than 3.12.
**Status**: ✅ Q1–Q11 pass on the dev machine and again from a fresh clone (T044, below).
HA-side checks were run through the HA REST and websocket API with a long-lived token. Alert
events were captured by subscribing to `solaris_alert`.

| # | Check | Result | Evidence |
|---|---|---|---|
| Q1 | Contract check | ✅ PASS | `validate_examples.py` → `8 valid, 8 invalid, 3 doc examples -> OK`, exit 0 |
| Q2 | Stack up | ✅ PASS | `docker compose ps`: `solaris-mosquitto … (healthy)`, `solaris-homeassistant … (healthy)`. Broker log: `mosquitto version 2.1.4 running`, listener on 1883 |
| Q3 | HA config check | ✅ PASS | `check_config` exit 0, no errors. The package loads; the only log errors are `mqtt_not_setup_cannot_subscribe` (integration not added yet) |
| Q4 | Auto-registration | ✅ PASS | node-01: device "Solaris node-01" with 5 entities (`sensor.solaris_node_01_battery_voltage`, `…_battery`, `…_last_seen`, `device_tracker.solaris_node_01_location`, `binary_sensor.solaris_node_01_online`). Measured on node-04: battery publish and all 5 discovery configs fall in the same second (target ≤ 10 s, SC-004). HA receives its own retained discovery publishes (D4 risk closed) |
| Q5 | Second node | ✅ PASS | "Solaris node-02" created as a separate device; node-01 unaffected |
| Q6 | Battery alerts | ✅ PASS | node-01, `--now`. 19:20:49 `battery__warning` → `solaris_low_battery_node-01` "(warning) … 15.0 % / 3.60 V" at 19:20:50.26. 19:20:57 `battery__critical` → the **same** id becomes "(critical) … 8.0 %" at 19:20:58.42. 19:21:05 `battery__recovered` → dismissed at 19:21:06.18. Each step < 1 s (SC-005). Exactly one `solaris_alert` event per transition |
| Q7 | Offline alert | ✅ PASS | Interval 1 min × 2 missed. Last receive 19:23:24.96 → `solaris_offline_node-01` and `online` off at 19:26:00.28, after **155 s** (window 120–180 s, SC-006). `location__nominal` at 19:26:10.78 → cleared at 19:26:11.28 (**0.5 s**, target ≤ 10 s) |
| Q8 | Tolerant reader | ✅ PASS | Contract side: `--strict` warns only on `x_future`. HA side: `battery__extra_fields` updated battery to 62 % / 3.70 V, entity count stayed at 21, and the HA log has 0 errors and 0 warnings. The `sensor_data` publish was dropped by the broker ACL. A `homeassistant` subscriber received only the 3 contract topics |
| Q9 | Reserved topic | ✅ PASS | As `publisher`: `solaris/nodes/acltest/heartbeat` was delivered to a `homeassistant` subscriber. `solaris/nodes/acltest/cmd` and `solaris/gateway/gw1/status` were **not** delivered (ACL). Note: Mosquitto does not log ACL denials at the configured log levels. The evidence is non-delivery |
| Q10 | Persistence | ✅ PASS | Full `docker compose restart` at 19:27:45; healthy at 19:28:02 (17 s). The onboarding user and token, the MQTT integration (`loaded`), the devices and the last values (62 % / 3.70 V) all survived. The helper edit (`recovery_pct` 2 → 3) was kept and seeding did not overwrite it. No `solaris_alert` events and no notifications through the 19:29 and 19:30 sweeps (no burst). The only HA log line was the expected warning `MQTT … connection was lost` while the broker restarted |
| Q11 | README | ✅ PASS | `../docs/README.md`: "Oshri Zalman, Weaam Mishleb, Yair Cohen, Ron Perelman"; no "Ariel" in `../docs/` |

## Additional checks

- **Broker authentication**: an anonymous connection and a wrong password were both refused
  (`Connection Refused: not authorised`, exit 5).
- **Fixture publisher**: published `battery__nominal` and `heartbeat__minimal` as `pubtest`
  with `--now`, and a `homeassistant` subscriber received the exact contract payloads. A wrong
  password gives `broker refused connection: Not authorized`, exit 1. The test messages were
  removed afterwards (empty retained payloads).
- **`observer` user** (2026-11-22, PR #4 review): `observer` was created with the documented
  `mosquitto_passwd` command, then the broker was restarted.
  - Reads: `mosquitto_sub -u observer` received the retained `solaris/nodes/node-01/*` and
    `solaris/ha/nodes/node-01/online` messages and the 5 `homeassistant/#` configs. It also
    received a live heartbeat sent by `publisher`.
  - Writes: MQTT v5 QoS 1 publishes to `solaris/nodes/node-01/battery`,
    `solaris/ha/nodes/node-01/online`, `homeassistant/obs/test` and `…/cmd` each returned
    `Publish 1 failed: Not authorized`. A `homeassistant` subscriber received none of them.
  - A wrong password is refused (`not authorised`).
- **Pins**: both image references resolved with `docker buildx imagetools inspect`, and the
  HA index digest is `sha256:493a07e8…a28f`.

## Issue found and fixed: Mosquitto password-file permissions (research D10)

The first broker start failed with `password-file: Error: Unable to open pwfile`.
`mosquitto_passwd` (run as root) created `passwd` owned by root with mode 0600, and the
broker runs as uid 1883.

A version that was readable by everyone but owned by root started, with warnings that
*"Future versions will refuse to load this file"*.

**Fix**: the compose entrypoint copies `passwd` and `acl` into a tmpfs `/mosquitto/secrets`
(owner `mosquitto`, mode 0600) on every start. The broker then starts with no permission
warnings, and host files are never chowned. Documented in `../../docker/README.md`.

## Issue found and fixed: duplicate discovery on back-to-back messages

**Symptom**: 3 messages for a new node published the 5 discovery configs 3 times (15). The
duplicates were idempotent, but the same stale read could also give a stale previous battery
severity.

**Cause**: automation-level `variables` are rendered when the trigger fires, not when a queued
run starts, so all 3 runs read the registry before any of them had updated it.

**Fix** in `ha/packages/solaris.yaml`:
- read the registry in an action-level `variables` step;
- wait (≤ 5 s) until the registry reflects the current message before the run ends.

**Retest**: node-03 published exactly 5 configs. Log: 0 errors and 0 warnings.

## Issue found and fixed: low-battery notification lost on HA restart

**Symptom**: node-02 was at warning (15 %). After an HA restart, `solaris_low_battery_node-02`
was gone, but the registry still had `battery_severity: warning`. The node would not alert again
until it went critical or recovered. The Operator lost an active alert without any sign.

**Cause**: HA does not persist notifications across restarts, but the registry restores its
attributes. The battery script only created the notification when the severity changed.

**Fix** in `ha/packages/solaris.yaml`, `script.solaris_evaluate_battery`:
- while the severity is warning or critical, every battery message re-creates the notification
  under the same id. There is still one per node, and it now shows the latest reading;
- the `solaris_alert` event still fires only on a change.

**Retest**: after an HA restart, the retained 15 % message restored node-02's warning within
seconds. A repeated warning updated the notification without a second event. Q6 still passes,
and the HA log shows 0 errors.

## Observations (no change made)

- **Retained messages on restart.** When HA restarts, the broker redelivers each node's
  retained messages. Every known node therefore counts as "seen" at restart time, which matches
  alert-policy §3 ("timers restart"). An offline alert active before the restart is cleared,
  and its `solaris_alert` "cleared" event is timestamped at the restart. A node that is really
  dead alerts again one full timeout later.
- **Removing a node** (`script.solaris_remove_node`) cannot clear the node's own retained data
  topics, because the ACL rightly stops HA from writing `solaris/nodes/#`. Unless they are cleared
  with the `publisher` account, the node re-registers on the next HA restart. This is
  documented in `../../ha/README.md`.
- **Timestamps in `solaris_alert`** (`raised_at` and `cleared_at`) use HA's local offset
  (`+02:00`), not `Z`. They are valid ISO-8601. The contract's UTC rule applies to node
  messages only.

## T044: full run from a fresh clone (SC-001)

`git clone --branch 002-phase-a-mqtt-mvp` of commit `f128c9d` into an empty directory. The dev
stack was stopped first, because container names and ports are shared. The clone contained no
secrets or state. New random MQTT passwords were generated. The browser steps (HA onboarding
and the MQTT integration) were driven through HA's onboarding and config-flow APIs with a
throwaway owner account. Docker images were already cached locally.

| Step | Elapsed from clone |
|---|---|
| Clone, `.env`, create MQTT users, `up -d`: both services healthy | 63 s |
| HA onboarding plus the MQTT integration `loaded` | 101 s |
| HA restart, Solaris package active (see issue 1) | **220 s** (3 min 40 s) |
| `.venv` and `pip install` (not in the timing above; it ran in parallel with the UI steps) | 21 s |

**SC-001 (< 15 min): ✅ met with margin.** Two caveats: a human needs a few minutes for the
browser steps, and a first-time `docker pull` of the HA image adds download time on top.

| # | Fresh-clone result |
|---|---|
| Q1 | `8 valid, 8 invalid, 3 doc examples -> OK`, exit 0 |
| Q2 | both `healthy` |
| Q3 | `check_config` exit 0; 8 helpers at their defaults |
| Q4 | node-05: 5 entities within 2.5 s (polling granularity); node-01 registered from retained messages |
| Q5 | node-05 a separate device; node-01 unchanged |
| Q6 | warning → critical (same notification, count 1) → dismissed; 3 `solaris_alert` events |
| Q7 | 1 min × 2: offline after **143.6 s**, cleared within **2.4 s** |
| Q8 | entity count 11 → 11; battery 62 %; 0 HA errors or warnings |
| Q9 | `…/cmd` and `solaris/gateway/gw1/status` not delivered; anonymous publish refused (exit 5) |
| Q10 | full restart healthy in 15 s; helper edit kept; MQTT `loaded`; values kept; 0 alert events and 0 notifications over 2 sweeps |
| Q11 | `../docs/README.md`: "Oshri Zalman, Weaam Mishleb, Yair Cohen, Ron Perelman" |

**Issues found and fixed in the docs** (`docker/README.md`, `quickstart.md`, `ha/README.md`):
1. **The ingest automation was inactive until HA restarted.** When the MQTT integration was
   added after HA had started, no node was registered. The automation's MQTT trigger had failed
   at startup (`mqtt_not_setup_cannot_subscribe`), and HA does not retry it. Fix: a documented
   step to restart HA once after adding the integration.
2. **Creating the broker users failed** with `install: can't stat '/mosquitto/config/passwd'`.
   The service's custom entrypoint took over the `mosquitto_passwd` arguments. Fix:
   `docker compose run --rm --no-deps --entrypoint mosquitto_passwd mosquitto …`.
3. **The fixture publisher rejected a password beginning with `-`.** That is standard
   argparse behaviour, so the troubleshooting table now says to use `--password=<pw>`.

The test stack and the clone were removed afterwards, and the dev stack was restarted
(healthy, node-01 intact).

## Cleanup

Test nodes node-02, node-03 and node-04 were removed: their retained data topics were cleared as
`publisher`, then `script.solaris_remove_node` ran. Afterwards the broker holds only node-01's
retained topics, the registry holds only node-01, and no notifications remain. The helpers are
back at their defaults (15 min × 3, recovery 2 pp).
