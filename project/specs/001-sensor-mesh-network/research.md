# Phase 0 Research: Solaris Net End-to-End Sensor Mesh Network

**Feature**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-21

Each entry: Decision / Rationale / Alternatives considered. Items marked **(verify in
Phase A)** are working decisions that MUST be confirmed on hardware (constitution VII/VIII).

---

## R1. Firmware framework: ESP-IDF vs Arduino

- **Decision**: PlatformIO build system with the **Arduino-ESP32 3.x core** (which runs on
  ESP-IDF 5.x), calling ESP-IDF APIs directly where needed (`esp_sleep`, `nvs`,
  `esp_ota_ops`, `esp_pm`, RTC memory, `esp-mqtt`).
- **Rationale**: MeshCore is distributed as a PlatformIO/Arduino C++ library built on
  RadioLib; its repeater and companion examples target Arduino. Using Arduino-on-IDF keeps
  MeshCore usable unmodified while still giving full access to IDF power, NVS, and OTA APIs.
  PlatformIO also provides a `native` environment so the protocol library runs host-side
  tests (constitution VI). One framework for all three roles (constitution: uniform choice).
- **Alternatives considered**:
  - *Pure ESP-IDF*: best power/tooling control, but MeshCore would need porting off the
    Arduino abstraction — large, risky effort for an academic schedule.
  - *Arduino IDE*: no native test env, weak multi-target builds.
  - *Meshtastic instead of MeshCore*: rejected; MeshCore is an SRS constraint, and its
    repeater/endpoint role split matches the Edge/Relay distinction.

## R2. Mesh routing model on MeshCore

- **Decision**: Use MeshCore's native dual routing: first contact is **flood** (relays append
  their hash to the path, dedup by packet hash), the Gateway returns the discovered path, and
  subsequent Edge→Gateway traffic uses **direct** (source-routed) delivery. On direct-route
  failure (no ACK after retry limit), the Edge falls back to flood, which rediscovers a path
  through surviving relays (FR-013 failover).
- **Rationale**: Matches MeshCore's built-in behavior (`Mesh::routeRecvPacket`, `wasSeen`
  dedup, randomized retransmit delay); direct routing minimizes airtime and energy (I).
- **Edge-specific adaptations**: Edge Nodes override `allowPacketForward()` → `false`
  (FR-008); the learned path to the Gateway is kept in RTC memory across deep sleep and in
  NVS across cold boots so each wake can transmit direct without re-flooding.
- **Relays**: Phase C starts from MeshCore's stock repeater firmware; Phase D replaces it with
  a Solaris relay build adding NETWORK_STATUS reporting and onboarding checks.
- **Alternatives**: always-flood (simple, but airtime grows with relay count — violates I);
  custom routing protocol (rejected; SRS mandates MeshCore).

## R3. MeshCore security capabilities and gaps (FR-033..FR-038)

- **Findings** (MeshCore docs): identity = Ed25519 keypair per node; key exchange = X25519
  ECDH; peer datagrams encrypted AES-128-CBC with encrypt-then-MAC HMAC-SHA256 **truncated
  to 2 bytes**; duplicate detection by SHA-256 hash of payload type + content.
- **Gap**: a 2-byte MAC gives 1-in-65,536 forgery odds per attempt — inadequate as the sole
  authentication for COMMAND / CONFIG_UPDATE (FR-035). MeshCore dedup is not a replay
  defense across time (tables are bounded).
- **Decision**: Keep MeshCore encryption for confidentiality (FR-036) and add an
  **application-layer auth tag**: HMAC-SHA256 truncated to 8 bytes over the full Solaris
  frame, keyed with a per-node key derived (HKDF-SHA256) from the Edge↔Gateway ECDH shared
  secret. Mandatory on COMMAND, CONFIG_UPDATE and ACKs carrying config; optional (off by
  default, for airtime) on telemetry, which still has the MeshCore MAC.
- **Replay protection (FR-037)**: `(epoch, seq)` counter per node. `epoch` = 16-bit boot
  counter in NVS, incremented on each cold boot; `seq` = 16-bit counter in RTC memory,
  checkpointed to NVS every 64 messages (on checkpoint restore, jump +64 to stay monotonic).
  Gateway accepts only frames strictly greater than the last accepted `(epoch, seq)`;
  commands carry a Gateway-side counter checked the same way by the node.
- **Key storage (FR-038)**: private keys in NVS with **NVS encryption** enabled (flash
  encryption + eFuse key); **(verify in Phase A)** the impact on OTA/serial reflashing
  workflow before enabling flash encryption in release mode.
- **Alternatives**: Ed25519 signature per command (64 bytes airtime; slower verify on wake);
  rejected in favor of 8-byte HMAC. Relying solely on MeshCore MAC: rejected (gap above).

## R4. Controlled onboarding (FR-028, FR-034, US5)

- **Decision**: Nodes are flashed with the Gateway's public key via a serial provisioning
  tool (`tools/provision`). On first boot the node generates its Ed25519 identity and sends
  a MeshCore advert + `DEVICE_STATUS(onboarding)`. The Gateway lists unknown keys as
  **pending** (MQTT → HA) and drops their telemetry. Operator approval in HA adds the key to
  the Gateway allowlist (NVS) and the Gateway replies with an authenticated welcome
  CONFIG_UPDATE. Revoke removes the key.
- **Rationale**: Two-sided trust (node knows gateway key from provisioning; gateway approves
  node by operator action) with no shared network-wide secret.
- **Alternatives**: shared channel PSK for the whole fleet (one leak compromises all);
  QR-code pairing via phone app (nice UX, out of scope for pilot).

## R5. Command reception strategy (OD-5)

- **Decision**: **Wake-window polling.** After each uplink, the Edge keeps the radio in RX
  for a short window (working value 1.5 s, tuned in Phase B by measuring direct-path
  round-trip). The Gateway answers each uplink with an ACK that piggybacks any queued
  COMMAND/CONFIG_UPDATE for that node (and the current time for clock sync). Commands
  expire after a configurable TTL (default 24 h) → "expired" in HA.
- **Rationale**: Keeps Edge RX current near zero outside the window (I); matches the SRS
  duty cycle step "RX Queued Commands". Latency ≤ one reporting interval (SC-010).
- **Alternatives**: always-listening edge (destroys battery budget); scheduled RX slots
  with time sync (lower latency, adds complexity; revisit if needed).

## R6. Timekeeping

- **Decision**: Gateway is the time authority (NTP when upstream exists, else its RTC/last
  known). ACKs carry Unix time; the Edge stores it with the RTC-timer counter (keeps running
  in deep sleep) to timestamp readings. Gateway also adds its own receive timestamp
  (FR-019); dashboards use the node timestamp for buffered/backfilled data.
- **Alternatives**: GPS per node (power, cost); node-relative uptime only (breaks ordering
  across reboots).

## R7. Binary payload design (FR-015, constitution V)

- **Decision**: Solaris Protocol v1 — fixed 22-byte header + TLV sensor records + optional
  8-byte auth tag; little-endian; scaled integers instead of floats. Full layout in
  [contracts/binary-protocol.md](contracts/binary-protocol.md). Implemented once in
  `firmware/lib/solaris_protocol` (pure C++17, no Arduino deps) and mirrored by a Python
  decoder in `tools/solaris_proto` validated against shared golden test vectors.
- **Rationale**: MeshCore payload budget is ~184 bytes before encryption padding
  **(verify in Phase A)**; header + 6 sensor records ≈ 60 bytes leaves ample margin.
- **Alternatives**: CBOR/protobuf-nanopb (extra code + overhead; nanopb reasonable but
  adds a codegen step), JSON (too large).

## R8. Gateway buffering (FR-021, FR-022)

- **Decision**: Append-only ring log on a dedicated **LittleFS** partition (working size
  1 MB ≈ 20,000 frames at ~50 B). Separate priority segment for ALERT/ERROR/fault frames,
  never evicted before routine telemetry. Publish with MQTT QoS 1; advance read pointer
  only on PUBACK. Survives gateway power loss.
- **Rationale**: 50 nodes × 4 msgs/h × 24 h ≈ 4,800 frames/day → 1 MB covers > 3 days
  (SC-007 requires 24 h).
- **Alternatives**: PSRAM-only buffer (lost on reboot — fails US4-1); SD card (extra HW).

## R9. Gateway hardware

- **Decision**: ESP32-S3 + same LoRa radio as nodes, Wi-Fi (or Ethernet via W5500 if site
  requires) for upstream, mains-powered. Single Gateway per network (spec assumption).
- **Alternative**: Raspberry Pi + LoRa HAT — rejected; SRS mandates ESP32-S3 gateway.

## R10. Upstream protocol and Home Assistant integration

- **Decision**: MQTT (Mosquitto add-on on HA) as primary; HTTP limited to a Gateway
  diagnostics/health endpoint. HA entities created via **MQTT Discovery** published by the
  Gateway; dashboards, alerts and controls delivered as an HA **package**
  (`ha/packages/`, see R21) plus a Lovelace dashboard YAML. Mosquitto runs as a
  container next to HA Container (R19) rather than as an HA OS add-on.
- **Rationale**: Zero custom HA Python code; discovery makes new nodes appear automatically
  (FR-006, SC-010).
- **Alternatives**: custom HA integration (more power, more maintenance; revisit after
  pilot); REST-only (no push).

## R11. Data management layer and timestamped history (FR-027, FR-032, SC-007)

- **Problem**: HA's recorder stores entity state at *receive* time; backfilled readings
  flushed after an outage would be recorded with wrong timestamps.
- **Decision**: Add a small **`solaris-ingest`** service (Python 3.12) subscribed to the
  Gateway topics. It normalizes units, writes every reading to **InfluxDB** with the
  original node timestamp, detects sequence gaps / missed check-ins, and writes the audit
  log. HA shows live state and alerts; full-resolution history (including backfill) is
  charted from InfluxDB (Grafana add-on panel embedded in the HA dashboard).
- **Alternatives**: HA statistics import (hourly granularity only); SQLite (no native
  time-series charts).

## R12. Power measurement and energy budget (SC-006, constitution I/VII)

- **Decision**: Profile with a source-measure unit (e.g., Nordic PPK2 or Otii) across a
  full duty cycle; record per-phase charge and compute mWh/day per interval. Target
  sleep current ≤ 20 µA board-level **(verify in Phase B; depends on board LDO/regulator)**.
  Energy model spreadsheet in `docs/energy-budget` updated per firmware release.
- **Rough budget at 15-min interval**: sleep 20 µA×3.3 V ≈ 1.6 mWh/day; 96 wakes × (≈ 0.5 s
  active @ 40 mA + TX ≈ 150 ms @ 120 mA + RX 1.5 s @ 12 mA) ≈ 96 × 0.040 mWh ≈ 3.9 mWh/day
  → ≈ 5.5 mWh/day ⇒ a 3,000 mAh 3.7 V cell (~11 Wh) ≈ 5+ years theoretical; real target
  12 months leaves margin for self-discharge, temperature and retries.

## R13. Off-target and HIL testing

- **Decision**: PlatformIO `native` env + Unity for `solaris_protocol`, replay/seq logic,
  buffer logic (with a file-system fake), and command queue. `pytest` for `solaris-ingest`
  and the Python decoder. Shared golden vectors (`firmware/test/vectors/*.json`) used by
  both. HIL: scripted multi-node bench (USB serial control + MQTT capture) computing PDR,
  latency, recovery time (`tools/kpi`).

---

# Phase A: Gateway ↔ Data & HA upstream decisions (rev. 2)

These resolve the Phase A plan input. Each one is a contract decision (constitution I), so it
needs sign-off from the reviewers named in [plan.md](plan.md#phase-a-deliverables--requirements).

## R14. MQTT topic layout

- **Decision**:
  - Node uplink: `solaris/<gateway_id>/nodes/<device_id>/<category>`.
  - Node downlink: `solaris/<gateway_id>/nodes/<device_id>/cmd`.
  - Gateway diagnostics: `solaris/<gateway_id>/status`.
  - IDs are 8 lowercase hex chars.
  - Categories:

  | Category | Source | Content | Retain |
  |---|---|---|---|
  | `sensor` | node frame | SENSOR_DATA | yes |
  | `device` | node frame | DEVICE_STATUS | yes |
  | `battery` | node frame | BATTERY_STATUS | yes |
  | `heartbeat` | node frame | HEARTBEAT | yes |
  | `network` | node frame | NETWORK_STATUS | yes |
  | `error` | node frame | ERROR | no |
  | `ack` | node frame | ACK (node → gw) | no |
  | `presence` | Gateway-derived | latest per-node summary (last_seen, link, battery, fw, config, check-in period) | yes |
  | `cmd_status` | Gateway-derived | command lifecycle events | no |

- **Rationale**: One topic level per message type lets subscribers filter with `+`
  (`solaris/+/nodes/+/sensor`) and lets HA discovery bind each entity to a single retained
  topic. HA discovery cannot read wildcards and HA templates cannot build per-node state, so
  `presence` gives one retained summary per node. That is enough for last_seen and offline
  detection with no per-node YAML (VII).
- **Supersedes** the rev. 1 layout (`node/<node>/state|reading|event|availability`). Admin
  and onboarding topics (`pending`, `admin/*`, `security`) are out of Phase A scope. They
  keep their rev. 1 meaning and move to the `nodes/` prefix when Phase D specifies them.
- **Alternatives**: one merged `state` topic per node (simpler for HA, but loses the
  1:1 mapping to message types that Gateway tests and the KPI scripts rely on); topic per
  sensor (too many retained topics; sensor_id is already in the payload).

## R15. Timestamp format

- **Decision**: every MQTT timestamp is an **RFC 3339 / ISO-8601 UTC string with millisecond
  precision and `Z` suffix** (`2026-11-21T15:04:05.123Z`). No epoch numbers in MQTT. Fields:
  - `node_ts`: node clock from the frame header. It is `null` when the header timestamp is 0,
    and then `status.clock_unsynced` is true.
  - `gw_rx_ts`: Gateway receive time. This is the original time, also for buffered frames.
  - `pub_ts`: time of the MQTT publish.
  - The ingest layer adds `ingest_ts` later (constitution VI).
- **Rationale**: HA templates (`as_datetime`) and humans read it directly, and it sorts
  lexically. Milliseconds are enough for latency KPIs. Using one format avoids the
  "seconds or ms?" bugs that a choice between formats invites.
- **Alternatives**: Unix epoch ms (compact, but unreadable in MQTT Explorer and easy to
  confuse with the binary protocol's Unix seconds).

## R16. Gateway status topic and LWT

- **Decision**: `solaris/<gw>/status` is a single retained JSON document.
  - While online, it is republished every 60 s and on change, with `state: "online"` plus
    all diagnostics fields (data-model *Gateway Diagnostics*).
  - The MQTT Last Will is the same topic with the minimal document
    `{"schema":"solaris.mqtt/v1","kind":"gateway_status","gateway_id":"…","state":"offline"}`.
    It has no `ts`, because a Will's payload is fixed when the Gateway connects.
  - HA availability uses `value_template: "{{ value_json.state }}"`.
- **Rationale**: One retained topic serves as both the availability signal and the
  diagnostics source, as the Phase A input requested. A stale `ts` (older than 3 × 60 s)
  also counts as offline, which catches a frozen Gateway that never fires its LWT.
- **Alternatives**: separate `status` (plain string) and `diagnostics` topics (rev. 1).
  Rejected to match the input and reduce topics.

## R17. Command channel and wake-window lifecycle (OD-5)

- **Decision**:
  1. HA publishes a request to `…/nodes/<id>/cmd` (QoS 1, **retain = false**). The request
     is `msg_type` `COMMAND` or `CONFIG_UPDATE`, with a client-chosen `request_id` (UUID)
     and a `ttl_s` (default 86,400).
  2. The Gateway validates the request against the downlink schema and assigns the binary
     `cmd_id` (u16). It then publishes a `cmd_status` event at each stage:

     ```text
     queued → delivered → applied
        │         │
        │         └─► failed  (node ERROR / no ACK after retry_limit)
        ├─► expired      (ttl_s elapsed before delivery)
        ├─► superseded   (a newer CONFIG_UPDATE for the same node replaced it while queued)
        └─► failed       (reason "invalid_request": schema-valid but rejected, e.g. unknown node)
     ```

  3. Delivery happens only inside the node's RX window after one of its uplinks (R5). The
     ACK piggybacks the command.
  4. Duplicate QoS 1 deliveries of the same `request_id` are ignored.
  5. Requests that are not valid JSON or fail the schema get one `cmd_status`
     `failed/invalid_request` when the topic identifies a node. Otherwise they are counted
     in `rx_rejected.malformed`.
- **Open question** (recorded in `contracts/README.md`, owner Ron, 2026-11-21):
  `binary-protocol.md` does not define ACK `result` codes. Proposal: `0 = OK`, otherwise
  the low byte of the matching ERROR code. The uplink schema carries `result` as an integer
  plus a derived `ok` boolean until this is agreed.
- **Rationale**: `request_id` lets HA match its own requests without allocating the
  Gateway's u16 ids. `superseded` stops a slider in HA from queueing dozens of config
  updates for a sleeping node.

## R18. Schema technology and single source of truth

- **Decision**:
  - JSON Schema **Draft 2020-12**, in two files: uplink (7 node types + Gateway status)
    and downlink (requests + `cmd_status`).
  - Each message `$def` carries `"x-solaris-topic"` with its topic template, for example
    `solaris/{gateway_id}/nodes/{device_id}/sensor`. `validate_examples.py` checks every
    example's topic against it.
  - Top-level dispatch is `oneOf` keyed by a `const` `msg_type` (node messages) or by
    `kind` (`gateway_status`, `cmd_status`).
  - `additionalProperties: false` everywhere, so mocks cannot drift (II).
- **Rationale**: Draft 2020-12 is the current standard and is supported by Python
  `jsonschema` and by C++/JS validators if Yair wants them on the host. Keeping topic
  templates in the schema makes the schema the only place to change (III).
- **Alternatives**: AsyncAPI (fits MQTT well, but adds tooling and learning cost for a
  student team; it can wrap these schemas later); Protobuf upstream (the constitution
  allows JSON upstream, and HA wants JSON).

## R19. Local stack (Docker Compose)

- **Decision**:
  - Pinned images: `eclipse-mosquitto:2.1.2` and
    `ghcr.io/home-assistant/home-assistant:2026.11.2`. These were the newest releases found
    on 2026-11-21. Re-check that both tags exist when implementing, and never use `latest`.
  - Both containers run on the user-defined bridge network `solaris-net`. HA reaches the
    broker at `mosquitto:1883`.
  - Published ports: 1883 (MQTT, for the Gateway and simulator on the LAN), 9001 (MQTT over
    WebSockets, for browser tools), and 8123 (HA UI).
  - Volumes:
    - `./mosquitto/config` → `/mosquitto/config`
    - `./mosquitto/data` → `/mosquitto/data` (`persistence true`)
    - `./homeassistant/config` → `/config`
    - `../ha/packages` → `/config/packages:ro`
  - Mosquitto runs with `allow_anonymous false`, a `password_file`, and an `acl_file`.
    - Users: `gateway` writes uplink and status topics and reads `…/cmd`.
    - `homeassistant` reads `solaris/#`, writes `…/cmd`, and reads/writes `homeassistant/#`.
    - `simulator` has the same rights as `gateway`.
    - Passwords are created with `mosquitto_passwd` inside the container (quickstart) and
      are never committed.
- **Rationale**: Bridge networking isolates the stack and gives stable DNS names. It works
  the same way on Windows and Docker Desktop. Host networking does not work on Docker
  Desktop and is not needed, because HA reaches MQTT by name and the Gateway reaches the
  broker through the published port.
- **Trade-off**: on a bridge network HA cannot auto-discover devices via mDNS/SSDP. Solaris
  does not need that.
- **Alternatives**: HA OS with the Mosquitto add-on (rev. 1). It stays valid for the pilot
  host, but it is not reproducible on student laptops.

## R20. Fixtures as mocks (constitution II)

- **Decision**: `contracts/examples/valid/<category>__<case>.json` and
  `examples/invalid/<category>__<rule>.json`, each `{"topic": "...", "retain": bool,
  "payload": {...}}`. The valid set covers:
  - all 9 message types;
  - a SENSOR_DATA with a failed sensor (`value: null`, `valid: false`);
  - a buffered SENSOR_DATA (`buffered: true`);
  - Gateway status online plus the offline LWT;
  - every `cmd_status` stage.

  The invalid set has one broken rule per file: missing `seq`, epoch timestamp instead of
  ISO, extra field, wrong topic category, `retain` on `cmd`, and `ttl_s` out of range.
  The Phase B simulator publishes the valid set verbatim, with timestamps optionally
  rewritten to "now".
- **Rationale**: The same files test the Gateway serializer (Yair), drive HA (Ron), and
  seed the simulator, so there is no second copy of the contract.

## R21. Folder ownership mapping (constitution IV)

- **Decision**: HA YAML goes in `ha/packages/` instead of the requested
  `homeassistant/packages/`, because the constitution assigns Ron `ha/`, `simulator/`,
  `docker/` and `docs/`. `docs/alert-policy.md` lives in `project/docs/`, which partly
  resolves TODO(DOCS_FOLDER): the repo-root `../docs/` stays team-wide (SRS, README).
  `contracts/` is jointly owned by each contract's reviewers.
- **Alternative**: rename the owned folder to `homeassistant/` through a constitution
  amendment. That is possible if the team prefers it, but it is not worth a vote in
  Phase A.

## R22. Alert evaluation in HA without per-node YAML

- **Decision**: Alerts are package automations, with no per-node YAML:
  - **MQTT triggers on wildcards**: `solaris/+/nodes/+/presence|sensor|error|cmd_status`
    and `solaris/+/status`. These cover low_battery, out_of_bounds, hw_fault, cmd_failed,
    gateway and security events.
  - **A 1-minute `time_pattern` sweep** over the last presence per node for offline
    detection. The presence data is kept in the attributes of one trigger-based template
    sensor.
  - **Thresholds come from the payload**: the node's `low_batt_mv` and `checkin_period_s`
    from presence, and each reading's `alert_low`/`alert_high`. Global defaults and the
    tunables (missed check-ins, grace, hysteresis) live in `input_number` helpers.
  - Each alert is a persistent notification with a stable id
    `solaris_<type>_<device_id>[_<sensor_id>]`, so raising is idempotent and clearing
    dismisses it. Every raise and clear also fires an HA event `solaris_audit` carrying the
    audit schema (data-model *Audit Event*).
  - Messages with `buffered: true` never raise or clear alerts. They only update history,
    and the next live message re-evaluates.
- **Rationale**: New nodes get alerts automatically (FR-006, SC-010). The Gateway already
  knows each node's config, so publishing it avoids keeping a second copy in HA (III).
- **Alternatives**: the `alert` integration with per-node binary sensors (needs per-node
  YAML); computing alerts in the Gateway (mixes layers, and the Gateway is not the place
  for operator policy).
