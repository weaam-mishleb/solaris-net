# Validation report: Phase B revision D2/D3 + #24/#29 updates, 2026-11-25

**Guide**: `../../specs/003-data-management-service/quickstart.md` (scenarios B4, B7, B10, B13, B14; B5/B6 previously recorded in `2026-11-23-phase-b-us3.md`), plus live Step 2/3 checks for contract #24 tags (`timestamp_source`, `retain=false` older sightings, `tag_id = major << 16 | minor`) and US11 sensors (`edge_demo`).
**Branch**: `005-ha-dashboard-telemetry` (local commits on top of `origin/main`).
**Stack**: Mosquitto 2.1.4 (`MOSQUITTO_ACL=acl.proposed`), Home Assistant `2026.11.2`, PostgreSQL `18.7-trixie`, `data-ingestor` (migrations `0001_initial` → `0005_tag_timestamp_source`), `data-kpi` (profile `kpi`).
**Result**: ✅ **ALL PASS** (`B4`, `B7`, `B10`, `B13`, `B14`, dummy demo `34/34`, tags `#24` + US11 live in HA & Field Console `?v=13`).

## Summary table (T079–T083)

| # | Scenario | Result | Evidence |
|---|---|---|---|
| B4 | Boot-counter gap `5:10 → 5:14` (`327690 → 327694`) | ✅ PASS | Node `b4-9e16`: 1 row in `missing_data_events` (`expected=327691, received=327694, missing_count=3, audit_id=1213`), linked two-way with INFO `seq_gap` audit `1213` (`epoch: 5, seq_gap_id: 384, skipped_count: 3`) |
| B7 | Duplicate, restart, wrap `5:65535 → 6:0`, reboot `7:0`, backward `6:0` | ✅ PASS | `5:12 (327692)` stored with `{"_ingest": {"duplicate": true}}`, no new gap. After `docker compose restart data-ingestor`, `5:15 (327695)` stored with no gap (`count=1`). Node `b7w-9e16`: `5:65535 (393215) → 6:0 (393216)` classified `next` (0 resets, 0 gaps); `7:0 (458752)` → `sequence_reset` (`reason: reboot, previous_epoch: 6, new_epoch: 7`, info, 0 gaps); late `6:0 (393216)` → `sequence_reset` (`reason: backward`). Duplicate replay-key query: empty |
| B10 | Continuous run with `--gateway-clock-rate 0.05` | ✅ PASS | 10 nodes (`sim-01..10`, `--epoch 10 --interval 1 --count 50 --drop-rate 0.1 --gateway-clock-rate 0.05 --seed 7`), **50.57 s**, **947 sent, 103 skipped**. `report delivery`: every node's `received` = `sent` and `seq_skipped` = `skipped` (TOTAL `947` / `103`). Publish-to-store max **`0.0183 s`** (< 2 s, SC-002), mean `0.0033 s`. `report latency`: 863 samples, `ALL` mean `1.189 s`, `p50 = 1.042 s`, `p95 = 1.921 s`, max `19.017 s` (1 % spike); 0 gateway-clock rows have latency |
| B13 | Store & forward (`--forward-nodes 2 --forward-delay 600`) | ✅ PASS | 4 nodes (`b13-76b9-01..04`, `--interval 15 --count 42 --seed 5`), **616.54 s**. Forwarded nodes `01`/`02` held `89` delayed messages (`delayed = sent = 89`); HQ arrival delay `received_at − gw_received_at` reached **`600.05 s`** (~10 min), while mesh `latency_sec` stayed `0.215–1.994 s` (`01`) and `0.203–14.054 s` (`02`). **0** duplicate markers, **0** gaps, **0** `node_offline` audits, and HA `offline: false` on all 4 nodes (SC-011) |
| B14 | Simulated reboots (`--reboot-rate 0.05 --drop-rate 0.1`) | ✅ PASS | 5 nodes (`b14-9e16-01..05`, `--interval 1 --count 100 --seed 11`), **100.51 s**. Every node matched 100 % on `(sent, skipped, reboots)`: `(190,20,2)`, `(182,28,3)`, `(191,19,4)`, `(196,14,4)`, `(185,25,2)` (SC-012) |

## Raw outputs (constitution VIII)

### B4 & B7 SQL evidence

```text
-- B4 missing_data_events (expected_seq|received_seq|missing_count|audit_id) for b4-9e16:
327691|327694|3|1213

-- B4 audit_logs (id|event_type|severity|details):
1211|node_onboarded|info|{"seq_num": 327690, "msg_type": "battery"}
1212|node_online|info|{"previous": null}
1213|seq_gap|info|{"epoch": 5, "seq_gap_id": 384, "expected_seq": 327691, "previous_seq": 327690, "received_seq": 327694, "skipped_count": 3}

-- B4/B7 records (seq_num|extra_data) after 5:12 duplicate, ingestor restart, and 5:15:
327690|{}
327694|{}
327692|{"_ingest": {"duplicate": true}}
327695|{}
missing_data_events count = 1

-- B7 wrap/reboot/backward audits for b7w-9e16 (393215 -> 393216 -> 458752 -> 393216):
node_onboarded|info|{"seq_num": 393215, "msg_type": "heartbeat"}
node_online|info|{"previous": null}
sequence_reset|info|{"reason": "reboot", "new_epoch": 7, "previous_seq": 393216, "received_seq": 458752, "previous_epoch": 6}
sequence_reset|info|{"reason": "backward", "previous_seq": 458752, "received_seq": 393216}
missing_data_events count = 0
duplicate replay-key groups = (empty)
```

### B10 publisher summary, `report delivery`, and `report latency`

Window: `2026-11-25T21:41:53.366Z` to `2026-11-25T21:42:45.938Z` (`50.57 s`).

```text
node      sent  skipped  reboots  delayed  first_seq   last_seq
sim-01      95       10        0        0     655360     655464
sim-02      90       15        0        0     655360     655464
sim-03      98        7        0        0     655360     655464
sim-04      98        7        0        0     655360     655464
sim-05      96        9        0        0     655360     655464
sim-06      89       16        0        0     655360     655464
sim-07      96        9        0        0     655360     655464
sim-08      94       11        0        0     655360     655464
sim-09      97        8        0        0     655360     655464
sim-10      94       11        0        0     655360     655464

device_id  location_msgs  cycles_received  cycles_expected  reporting_rate  received  seq_skipped  uncountable
sim-01                 0                0                0                        95           10            0
sim-02                 1                1                2          0.5000        90           15            0
sim-03                 1                1                1          1.0000        98            7            0
sim-04                 2                2                2          1.0000        98            7            0
sim-05                 1                1                2          0.5000        96            9            0
sim-06                 0                0                0                        89           16            0
sim-07                 2                1                2          0.5000        96            9            0
sim-08                 1                1                2          0.5000        94           11            0
sim-09                 0                0                0                        97            8            0
sim-10                 1                1                2          0.5000        94           11            0
TOTAL                  9                8               13          0.6154       947          103            0
Interval 30 s. reporting_rate = LOCATION report cycles received / expected at --interval-s, by the node's timestamp (the reporting rate at HQ). It is not the radio PDR: the official field-test PDR is tools/kpi/link_report.py on the Gateway USB log (publish.py --log). seq_skipped counts seq_num values skipped (INFO seq_gap), which are not lost messages (contract v0.1 section 5.5, #29).

device_id  count  mean_s  min_s   max_s  p50_s  p95_s
sim-01        86   1.082  0.203   1.996  1.072  1.883
sim-02        81   1.435  0.203  18.323  1.138  1.922
sim-03        89   1.263  0.209  14.891  1.138  1.905
sim-04        87   1.103  0.249   1.974  1.047  1.892
sim-05        86   1.197  0.204  11.732  1.103  1.928
sim-06        82   1.038  0.221   1.995  1.050  1.870
sim-07        88   0.908  0.200   1.965  0.849  1.905
sim-08        86   1.248  0.225  14.753  1.059  1.843
sim-09        89   1.230  0.203  10.750  1.199  1.931
sim-10        89   1.389  0.201  19.017  0.908  1.939
ALL          863   1.189  0.200  19.017  1.042  1.921

SQL arrival_delay_stats (count|max_s|avg_s|gateway_clock_with_latency):
947|0.0183|0.0033|0
```

### B14 publisher summary vs PostgreSQL counts

Window: `2026-11-25T21:57:17.713Z` to `2026-11-25T21:59:00.225Z` (`100.51 s`).

```text
Publisher:
node          sent  skipped  reboots  delayed  first_seq   last_seq
b14-9e16-01    190       20        2        0          0     131142
b14-9e16-02    182       28        3        0          0     196636
b14-9e16-03    191       19        4        0          0     262145
b14-9e16-04    196       14        4        0          0     262195
b14-9e16-05    185       25        2        0          0     131182

PostgreSQL (device_id|records|seq_skipped|reboot_audits):
b14-9e16-01|190|20|2
b14-9e16-02|182|28|3
b14-9e16-03|191|19|4
b14-9e16-04|196|14|4
b14-9e16-05|185|25|2
```

*Implementation fix found during B14*: when `--reboot-rate` triggered at the start of tick *t*, a message skipped at the end of tick *t − 1* had no later message in that boot to close the gap. Deciding the reboot before the outgoing boot's final message and protecting that boundary (`end_of_boot` in `publish_fixture.py`) makes `skipped == seq_skipped` exact on every seed.

### B13 store & forward publisher summary and PostgreSQL / HA checks

Window: `2026-11-25T21:44:35.923Z` to `2026-11-25T21:54:55.463Z` (`616.54 s`).

```text
Publisher:
node          sent  skipped  reboots  delayed  first_seq   last_seq
b13-76b9-01     89        0        0       89      65536      65624
b13-76b9-02     89        0        0       89      65536      65624
b13-76b9-03     89        0        0        0      65536      65624
b13-76b9-04     89        0        0        0      65536      65624

PostgreSQL (device_id|rows|max_arrival_delay_s|min_latency_s|max_latency_s|duplicates):
b13-76b9-01|89|600.05|0.215|1.994|0
b13-76b9-02|89|600.05|0.203|14.054|0
b13-76b9-03|89|0.01|0.239|1.968|0
b13-76b9-04|89|0.01|0.205|1.981|0

missing_data_events = 0
node_offline audits = 0
HA sensor.solaris_node_registry offline flags:
  b13-76b9-01: false, b13-76b9-02: false, b13-76b9-03: false, b13-76b9-04: false
```

### Live contract #24 tags & US11 sensors check (`map_demo.py`)

- `map_demo.py --nodes 3 --tags 12 --tag-major 0 --walk-tag 4 --sensors 2 --interval 1` (`tag_id = major << 16 | minor`: `00000001..0000000c`, walking tag `0000ffff`):
  - All 3 node trackers and 13 tag trackers registered in HA; walking tag `0000ffff` switched `heard_by` from `map-01` to `map-02`.
  - Sighting on `00000001` with `timestamp_source: "gateway"` (`retain=True`) followed 1.5 s later by an older sighting (`timestamp` −45 s, `retain=False`, `heard_by: map-03`): HA `device_tracker` kept `heard_by: map-02` and `timestamp_source: gateway` (never moved backward), while `data-ingestor` stored both sightings and `report tags --latest` returned `map-02`.
  - All 60 `edge_demo` sensor entities (`3 × 20`) registered; `tilt_26` (`value: null`) showed `unknown` (never `0`). Field Console `?v=13` served HTTP 200.
- Afterwards: `simulator/ha_tidy.py --apply --nodes "*" --tags "*"` removed all test nodes, tags, and retained test topics from HA.
