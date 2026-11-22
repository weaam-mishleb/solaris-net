# Phase 0 Research: Phase A MVP (v0.1 MQTT contract, Docker stack, core alerts)

**Feature**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-21

Format: Decision / Rationale / Alternatives considered. Where a decision repeats one from
`specs/001-sensor-mesh-network/research.md` (R15, R19, R22), this file states the v0.1 version
and says how it differs.

## D1. Stack and version pins

- **Decision**:
  - Images: `eclipse-mosquitto:2@sha256:fa12172a051310efe5bcb7a6a11b77bd5faacb82cbacd7742aa758bf024fd8e4` and
    `ghcr.io/home-assistant/home-assistant:2026.11.2`.
    - Mosquitto: `2.1.2` does not exist on Docker Hub. `docker manifest inspect`
      (2026-11-21) confirmed the major tag `:2`, which resolved to Mosquitto 2.1.4
      (`mosquitto -h`). Docker Hub has no exact `2.1.x` tag; the newest exact tag is
      `2.0.23`. The bare `:2` tag floats, so it is pinned by digest (constitution V).
      Upgrading means changing the digest on purpose.
    - Home Assistant: newest release found on 2026-11-21. The implementer re-checks that both
    tags exist and records the date in `docker/README.md`.
  - Python 3.12 with `jsonschema==4.25.1` (validator) and `paho-mqtt==2.1.0` (fixture
    publisher).
  - Compose: user-defined bridge network `solaris-net`. HA reaches the broker at
    `mosquitto:1883`.
  - Published ports: `${MQTT_PORT:-1883}:1883` and `${HA_PORT:-8123}:8123`.
  - `restart: unless-stopped`.
  - Healthchecks:
    - Mosquitto: `mosquitto_sub -t '$$SYS/broker/uptime' -C 1 -W 3` with the healthcheck
      user, or a TCP check if anonymous `$SYS` is unavailable. Verify at implementation.
    - HA: HTTP on 8123.
- **Rationale**: Exact pins satisfy constitution V. Bridge networking behaves the same on
  Windows/macOS/Linux; host networking is not supported on Docker Desktop. The spec asks
  only for port 1883, so WebSockets (9001) is left out of v0.1 for simplicity (VII).
- **Alternatives**: HA OS with the Mosquitto add-on (not reproducible on laptops); `latest`
  tags (forbidden by V); adding MQTT over WebSockets now (no v0.1 consumer needs it).

## D2. Identifier and timestamp formats

- **Decision**:
  - `device_id` matches `^[a-z0-9][a-z0-9_-]{0,31}$`. Lowercase, no `/`, `+` or `#`, and safe
    as an HA object id. It is compatible with the 8-hex IDs planned in 001.
  - `timestamp` matches `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,3})?Z$`. UTC, `Z`
    suffix, milliseconds optional.
  - The schema enforces both with `pattern`, not `format`, so validation needs no extra
    format libraries.
- **Rationale**: The rules come from MQTT topic-level restrictions and HA `unique_id`/object-id
  rules. A regex makes the validator deterministic.
- **Alternatives**: free-form `device_id` (it could break topics or entity ids); Unix epoch
  timestamps (rejected in 001 R15 for readability and second-vs-millisecond confusion).

## D3. Versioning and extensibility rules (FR-015..FR-018)

- **Decision**:
  - **Minor versions (0.1 → 0.2 …) are additive only**:
    - new optional fields;
    - new sub-topics `solaris/nodes/<device_id>/<new_type>`;
    - new enum values in optional fields.

    They keep the topic root.
  - **Version signal**: messages MAY carry `contract_version` (string, e.g. `"0.2"`). If it
    is absent, the message is `0.1`.
  - **Major versions are breaking**: removing or renaming a field, changing a type or unit,
    or making an optional field required. They move to a versioned topic root
    `solaris/v<MAJOR>/nodes/…`, so old consumers never receive incompatible messages. During
    a migration, publishers dual-publish.
  - **Tolerant reader**: consumers MUST ignore unknown fields and unknown sub-topics, and the
    schema sets `additionalProperties: true`. The validator flags unknown fields as
    *warnings* in `--strict` mode only, so producers can lint without breaking consumers.
  - **Reserved optional fields**, with semantics fixed now so v0.2 does not need to guess:

    | Field | Type | Unit | Meaning |
    |---|---|---|---|
    | `seq_num` | uint32 | – | Per-node counter, +1 per message across all types, wraps at 2³²; resets only on node factory reset |
    | `rssi` | int | dBm | Last-hop signal strength measured by the Gateway |
    | `snr` | number | dB | Last-hop signal-to-noise ratio |
    | `fw_ver` | string | – | `MAJOR.MINOR.PATCH` |

  - **Reserved topics**, which v0.1 MUST NOT publish on:
    - `solaris/nodes/<device_id>/cmd` (downlink, v0.2+);
    - `solaris/gateway/<gateway_id>/status` (gateway status, v0.2+);
    - all of `solaris/v<N>/#` (future majors).

    The broker ACL enforces this for the `publisher` user (D10).
  - **Future SRS types**: `sensor_data`, `device_status`, `error`, `network_status` and `ack`
    become sub-topics with the same three base fields (`device_id`, `type`, `timestamp`).
- **Rationale**: Making `seq_num` optional is the justified deviation from constitution VI
  (plan Complexity Tracking). Defining its semantics now makes the v0.2 promotion a
  one-line change. A topic-root bump for majors is the simplest way to isolate breaking
  changes on MQTT.
- **Alternatives**: a required version field in v0.1 (changes the agreed field list); the
  version only in the topic (cannot tell minor revisions apart); strict schemas
  (`additionalProperties: false`), which contradict the tolerant-reader rule.

## D4. Who publishes MQTT Discovery (FR-012, FR-013)

- **Decision**: **Home Assistant publishes discovery itself.**
  - **Trigger**: an automation on `solaris/nodes/+/battery|heartbeat|location`.
  - **When it publishes**: the first time a `device_id` is seen. That means the node registry
    (D6) has no entry for the id. The automation then publishes 5 retained configs (data-model
    *Discovery Entity*) under `homeassistant/<component>/<device_id>/<object>/config`.
  - **Restarts**: the configs are retained and Mosquitto persists them, so they survive both
    broker and HA restarts without being republished.
  - **Re-registration**: if an operator deleted a device, the next message from it registers
    it again. This works because the registry entry is removed together with the device
    (script below).
  - **Removal**: script `script.solaris_remove_node(device_id)` publishes an empty retained
    payload to each of the 5 config topics, clears the node's retained
    `solaris/ha/nodes/<id>/online`, and deletes the registry entry.
  - **Other publishers**: the Gateway MAY publish byte-identical configs. HA de-duplicates by
    `unique_id`, so this is harmless.
- **Rationale**: Every publisher, including a developer typing `mosquitto_pub`, gets
  auto-registration for free. The 5 templates live in one place, Ron's layer (III, IV).
- **Risk**: HA must receive its own retained publishes through the broker, which is the normal
  behaviour of MQTT subscriptions. Verify in quickstart Q4.
- **Alternatives**: publisher-side discovery (duplicates templates across Gateway, simulator
  and scripts); static per-node YAML (violates VII); a custom integration (out of scope).

## D5. Retain and QoS per message type (FR-010)

- **Decision**: `battery`, `heartbeat` and `location` all use **retain = true, QoS 1**.
  Discovery configs use retain = true, QoS 1. HA's `solaris/ha/nodes/<id>/online` uses
  retain = true, QoS 1.
- **Rationale**: After any restart, HA immediately shows the last known values (SC-002). QoS 1
  matches the planned Gateway behaviour (001 R8). Duplicates are harmless, because every v0.1
  message is a state snapshot (idempotent).
- **Consequence**: retained replays arrive at HA start with *old* `timestamp`s but a *new*
  receive time. D6 says how that is handled.
- **Alternatives**: retain only `battery` and `location` (then "last seen" would be empty after
  a restart); QoS 0 (it would lose state updates on reconnect).

## D6. Per-node memory: the node registry

- **Decision**: one **trigger-based template sensor** `sensor.solaris_node_registry`.
  - Its state is the number of known nodes. Its attribute `nodes` is a map
    `device_id → NodeRecord` (data-model).
  - **Writes**: only through HA events, rendered synchronously by the template entity, which
    avoids lost updates:
    - `solaris_node_seen {device_id, rx, battery_severity?}`, fired once per accepted message
      by the ingest automation, after the battery script (`script.solaris_evaluate_battery`)
      has returned the new severity;
    - `solaris_alert_state {device_ids}`, fired once per sweep by the offline automation;
    - `solaris_node_removed {device_id}`, fired by the removal script.
  - **Concurrency**: the ingest automation runs `mode: queued`. Battery evaluation is a script
    it calls and waits for, not a second automation on the same topic, so two writers never
    race on one message. *(Implementation change from the first design.)*
  - **Persistence**: trigger-based template entities restore their state and attributes after
    an HA restart.
  - **After an HA restart**: a `homeassistant: start` trigger resets every
    `NodeRecord.last_rx` to "now". This implements the spec edge case (no burst of false
    offline alerts after a long restart). A node that is really dead still alerts one full
    timeout later.
- **Rationale**: It gives per-node state with zero per-node YAML. 50 nodes × about 150 bytes is
  far below the attribute size limit (16 KB recorder limit; the registry is excluded from the
  recorder).
- **Alternatives**: one `input_text` per node (per-node YAML); an SQL/`variable` custom
  component (extra dependency); holding the state only inside persistent notifications (they
  are not queryable from templates).

## D7. Battery alert evaluation (FR-019, FR-020, FR-024)

- **Decision**: On each live `battery` message, compute the new severity, using the previous
  severity stored in the registry for hysteresis:

  ```text
  crit = pct < crit_pct  or  v < crit_v
  warn = pct < warn_pct  or  v < warn_v
  clear_ok = pct >= warn_pct + recovery_pct  and  v >= warn_v + recovery_v
  new = critical if crit
        else warning if warn
        else (none if clear_ok else min(prev, warning))   # stay in the band until recovered
  ```

  - **Raise or change**: when `new != prev`. Create or replace the persistent notification
    `solaris_low_battery_<device_id>` (the same id for warning and critical, so the alert is
    replaced and never duplicated) and fire `solaris_alert_state`.
  - **Clear**: when `new = none`. Dismiss the notification.
  - **Invalid values** (schema-invalid, e.g. `percentage` > 100) are ignored entirely. HA
    re-checks ranges in a `condition` because HA does not run JSON Schema.
- **Rationale**: These are FR-019/020 exactly. The `min(prev, warning)` term handles the band
  between the warning threshold and warning + margin, so a critical alert steps down to
  warning and a warning holds until the node fully recovers.
- **Alternatives**: the HA `alert` integration (needs per-node entities); `numeric_state`
  triggers (per entity).

## D8. Offline evaluation (FR-021, FR-022, SC-006)

- **Decision**: A `time_pattern` automation runs every minute (`minutes: "/1"`). For each
  registry node where
  `now − last_rx > missed_reports × report_interval_min × 60`
  and that is not already offline:
  - mark it offline (event);
  - create the notification `solaris_offline_<device_id>` with the last-seen time;
  - publish `offline` to `solaris/ha/nodes/<id>/online` (retained).

  The ingest automation clears the alert. On any accepted message from an offline node it
  dismisses the notification, publishes `online`, and fires the event. That happens within
  the same message handling, well inside 10 s.
- **Rationale**: Worst-case raise latency is timeout + 60 s, which meets SC-006 (≤ timeout +
  2 min). Using receive time makes the check immune to node clock errors (spec edge case).
- **Alternatives**: a per-node `timer` helper (per-node YAML); the MQTT `expire_after`
  discovery option on each entity (it marks entities unavailable but raises no alert, and the
  timeout cannot be tuned from helpers).

## D9. Operator-tunable settings (FR-023)

- **Decision**:
  - Eight `input_number` helpers defined in the package **without `initial`**, so values the
    Operator changes survive restarts: `warn_pct`, `crit_pct`, `warn_v`, `crit_v`,
    `recovery_pct`, `recovery_v`, `missed_reports` and `report_interval_min`.
  - Defaults are seeded once by a start-up automation guarded by
    `input_boolean.solaris_defaults_seeded`. The boolean also restores its state.
  - The 15-minute default lives in exactly one place, the seeding automation's
    `variables`. `docs/alert-policy.md` documents the same numbers.
  - The package is one file `ha/packages/solaris.yaml`. Discovery, the registry and both
    alerts share the topic and entity-naming variables, and splitting them would duplicate
    those (III).
- **Rationale**: Setting `initial:` on an `input_number` resets it on every restart, which
  would silently undo the Operator's changes. Without seeding, a fresh install would start at
  each helper's `min`.
- **Verify at implementation**: the restore behaviour of `input_number` without `initial`
  on HA 2026.11.
- **Alternatives**: helpers created in the UI (not reproducible); `initial` values (lose
  edits).

## D10. Broker security and Windows specifics

- **Decision**:
  - `allow_anonymous false`, with a `password_file` and an `acl_file`. Users:
    - `homeassistant`: reads `solaris/nodes/#`; reads and writes `homeassistant/#` and
      `solaris/ha/#`.
    - `publisher`: for the Gateway, the fixture publisher and developers. It writes
      `solaris/nodes/+/battery`, `heartbeat` and `location` only, so the reserved topics are
      enforced. It reads nothing.
    - `observer` (added after PR #4 review): read-only monitoring. It reads `solaris/#` and
      `homeassistant/#` and writes nothing, so nobody needs the HA or publisher password
      just to watch traffic.
  - The ACL file is committed because it contains no secrets. The `passwd` file is generated
    with `docker compose run --rm mosquitto mosquitto_passwd …` and git-ignored.
  - The HA MQTT integration is added once in the UI (HA no longer takes broker settings
    from YAML). This is documented in `docker/README.md`.
- **Risk**: Mosquitto 2.x warns or fails when `passwd`/`acl` have loose permissions, and bind
  mounts on Docker Desktop for Windows show files as 0777.
  - **Verify at implementation.**
  - If 2.1 refuses to start, fall back to copying both files into a named volume with an
    init step (`chmod 0700`, `chown mosquitto`). Document this in the README.
- **Rationale**: Credentials are required by spec Assumptions, and the ACL makes FR-018
  enforceable rather than a convention.
- **Alternatives**: anonymous broker (rejected by spec); TLS (unnecessary on a dev LAN in
  v0.1).
