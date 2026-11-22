# Contract: Mesh Comm API

**Between:** Edge ↔ Mesh, Mesh ↔ Gateway. **Owner:** Weaam Mishleb. **Reviewers:** Oshri, Weaam, Yair.
**Status:** draft for review (2026-11-22). Fills `TODO(CONTRACT_FILES)` for "Mesh Comm API" in the constitution.

**Single source:** `firmware/lib/solaris_mesh/include/solaris/mesh_comm.h`. **Mock:**
`firmware/lib/solaris_mesh/include/solaris/mock_mesh.h` (`MockMeshBus`, `MockMeshComm`), which follows this
contract exactly (constitution II). **Tests:** `firmware/test/native/test_mesh/`.

Edge and Gateway code send and receive Solaris frames ([binary-protocol.md](binary-protocol.md)) **only**
through this interface. They never call MeshCore directly.

## 1. Interface

```cpp
namespace solaris {
class MeshComm {
  uint32_t deviceId() const;
  int32_t  send(proto::Frame& frame, const SendOptions& opts = SendOptions()); // msg_id, or < 0 = proto::Result
  void     onReceive(std::function<void(const proto::Frame&, const RxInfo&)>);
  void     onDelivery(std::function<void(uint32_t device_id, uint16_t msg_id, bool delivered)>);
  void     loop();                       // call from the main loop, as often as possible
  const LinkStats& stats() const;
};
}
```

`MeshCommBase` implements the rules below once. Transports subclass it: `MeshCoreComm` (radio,
`firmware/lib/solaris_meshcore/`) and `MockMeshComm` (in memory).

## 2. Roles

| Role | Sends | Accepts |
|---|---|---|
| `ROLE_NODE` (Edge, relay) | uplink types, ACK, ERROR | ACK, ERROR, CONFIG_UPDATE, COMMAND whose `device_id` is its own |
| `ROLE_GATEWAY` | ACK, ERROR, CONFIG_UPDATE, COMMAND (`device_id` = target) | everything except CONFIG_UPDATE/COMMAND, from any `device_id` but its own |

## 3. What `send()` fills in

| Field | Set by |
|---|---|
| `ver_flags.version` | always 1 |
| `ver_flags.ack_req` | `SendOptions.ack`, otherwise `MeshConfig.ack_policy` bit `msg_type` (contract defaults), otherwise the transport's route check (§8). Never on ACK. An explicit `SendOptions.ack = 0` is never overridden. |
| `ver_flags.auth` | forced on for CONFIG_UPDATE and COMMAND; the caller may also set it on telemetry |
| `ver_flags.priority` | `SendOptions.priority`, otherwise the contract default for the type |
| `device_id` | the node's own ID (node). The Gateway sets the target itself. |
| `msg_id` | next per-sender value, random start at boot. **Kept across retries.** |
| `epoch`, `seq` | `seq` is new for **every transmission**, including retries. When `seq` wraps, `epoch` is incremented and `onEpochAdvanced()` lets the app persist it. Restore both after a reboot or deep sleep with `setSequence()`. |
| `timestamp` | `unixTimeNow()`, 0 if the clock is not valid |
| `status`, `battery_mv`, `fw_ver` | from `setNodeState()` / `setFirmwareVersion()` |

`SendOptions::alert()` = ACK + priority 0. Use it for SENSOR_DATA that crossed a threshold.

## 4. Reliability (per message class)

1. **ACK.** A receiver ACKs every accepted frame that has `ack_req`. A Gateway ACK always carries `gw_time`.
   It may also carry one queued COMMAND/CONFIG_UPDATE for that node (`takeQueuedDownlink()` hook).
2. **Retries.** Without an ACK the sender retries `MeshConfig.retry_limit` times (default 3, TLV
   `retry_limit`). It waits `ack_timeout_ms` (default 10 s), then 2× and 4× (cap), plus up to
   `max_jitter_ms` (2 s) random each time. Then `onDelivery(…, false)`.
3. **Same message, new transmission.** A retry keeps `msg_id` and gets a new `seq`. It passes the replay
   window (rule 3), and MeshCore repeaters do not drop it as a copy of the first try.
4. **Spreading.** Priority 2–3 sends wait a random 0–`max_jitter_ms`. Priority 0–1 and ACKs go immediately.
5. **Hop limit / TTL**: relays stop forwarding a flood after `ttl_hops` relays (§9).
6. **Route check.** With direct routing (§8), the transport may ask for an ACK on a frame that would
   go without one, at most once per probe gap, and only while a pending slot is free. A send is
   never refused because of it.

## 5. Receive pipeline (in this order)

1. `decode()`. Failure → `rx_malformed`.
2. Role filter (section 2). Failure → `rx_not_for_me`.
3. **Rule 4:** if `auth`, `verifyAuthTag()`. Failure → `rx_auth_fail`. This runs before the replay check,
   so a forged frame cannot move the window.
4. **Rule 3:** replay window per sender (`ReplayWindow`). Equal `(epoch, seq)` → `rx_duplicates` (re-ACK).
   Older → `rx_late`, dropped. Gaps in the same epoch → `rx_missing` (Gateway only).
5. `msg_id` already delivered (a retry whose ACK was lost) → `rx_duplicates`, re-ACK, not delivered again.
6. ACK if requested. Then ACKs settle a pending send (`onDelivery(…, true)`), and a node takes `gw_time`
   (`onGatewayTime()`, research R6) and any embedded downlink frame.
7. Everything else → `onReceive(frame, RxInfo)`. `RxInfo` carries RSSI, SNR, hops and the **local receive
   time** (`rx_millis`, `rx_unix`) for latency measurement (constitution VI). `hops` is
   `kHopsUnknown` (255) when a direct-routed frame arrives and its route length is not known (§8).

Rule 2 (sender is approved / matches the MeshCore identity) needs per-node identities. It arrives with
onboarding (research R4) in the Gateway layer.

## 6. Hooks for other layers

| Hook | Layer | Default |
|---|---|---|
| `computeAuthTag()` / `verifyAuthTag()` | Gateway & Security (T018, T076) | refuse: auth frames cannot be sent or accepted |
| `takeQueuedDownlink(device_id, …)` | Gateway command queue (T087) | nothing queued |
| `onEpochAdvanced(epoch)` | Edge sequence manager (T028) | no-op |
| `onGatewayTime(unix)` | Edge timekeeping (R6) | no-op (`MeshCoreComm` sets the RTC) |

## 7. Counters (`LinkStats`)

`tx_frames, tx_retries, tx_errors, rx_frames, rx_duplicates, rx_missing, rx_late, rx_malformed,
rx_auth_fail, rx_not_for_me, acks_sent, acks_received, delivered, delivery_failures`, plus last RSSI/SNR/hops.
These feed the PDR, latency and recovery KPIs (constitution VIII).

## 8. Transport

`MeshCoreComm` sends each frame as MeshCore `PAYLOAD_TYPE_GRP_DATA` (data-type `0xFF53`) on one private
channel. Per-node peer datagrams (research R2/R4) wait for onboarding; see OQ-4 in binary-protocol.md.

**Flood** (default, every role): every relay repeats the frame once, up to `ttl_hops`.

**Direct routing** (nodes, `setDirectRouting(true)`, task T040, OQ-11):
1. **Learning.** A MeshCore flood lists the relays it passed. When a Gateway frame (ACK, ERROR,
   CONFIG_UPDATE, COMMAND) reaches a node by flood, the node stores the reverse of that list as its
   path to the Gateway. Any Gateway flood counts, even one addressed to another node. The Gateway
   answers by flood, so every ACK refreshes the paths of the nodes that hear it.
2. **Sending.** While the node has a path, its frames go direct: only the relays on the path repeat
   them. An empty path (Gateway in range) goes out once and no relay repeats it.
3. **Fallback.** The first direct send that misses its ACK drops the path, and its retries flood. The
   Gateway's ACK to that flood brings the new path. A missed ACK after a flood keeps the path.
4. **Checking.** A path not confirmed by a Gateway frame for `confirm` (default 5 min) makes the next
   send ask for an ACK (§4 rule 6). A path unconfirmed for twice that long is not used. Without a path,
   sends flood and ask for an ACK in the same way, to find one. At most one such request per
   `probe gap` (default 1 min).
5. **Saving.** `route_saver` gets the path whenever it changes (for NVS). `restoreRoute()` uses a saved
   path at once and checks it on the first send. For deep sleep, keep `RouteTable::Snapshot` in RTC memory.
6. **Hop count.** A direct-routed frame arrives with an empty path. A node uses its own path length.
   The Gateway uses the hop count of that node's last flood, or the `hops` of its last NETWORK_STATUS
   (its path length), whichever came last. Until it has either, `kHopsUnknown`.

Transport hooks in `MeshCommBase`, used by this: `transmit()` gets a `TxInfo` (msg_id, type,
ack_req, attempt); `transportWantsAck()` asks for an ACK (rule 6); `onAckTimeout(msg_id)` runs before
each retry and before giving up.

## 9. Relays

A relay is a `MeshCoreComm` with `setForwarding(true, ttl_hops)` (`firmware/src/relay/`). It forwards every
MeshCore packet it hears, so Solaris frames need no relay-specific handling. A flood packet that already has
`ttl_hops` relays in its path is not forwarded and is counted in `RelayStats.dropped_hop_limit`. Edges never
forward (FR-008): forwarding is off unless a firmware turns it on.

The relay's own frames use `ROLE_NODE`. It sends DEVICE_STATUS at every boot, then HEARTBEAT, BATTERY_STATUS
(with ACK, for `gw_time` and a fresh Gateway link) and NETWORK_STATUS (field meaning: binary-protocol.md OQ-10). Its MeshCore identity is kept in NVS, so its
path hash does not change on reboot.

`MeshCoreComm::neighbors()` (`NeighborTable`) gives the neighbour count and the link to the Gateway for
NETWORK_STATUS on every role.
