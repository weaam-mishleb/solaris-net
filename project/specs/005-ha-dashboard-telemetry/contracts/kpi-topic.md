# Proposal: network KPI topic (spec FR-005, FR-009, FR-036)

**Status**: proposal for the MQTT contract reviewers. Not in force until merged into
`project/contracts/mqtt-v0.1.md`.

## Topic

`solaris/data/network/stats`: outside `solaris/nodes/`, so no node or Gateway can be confused with
it, and consumers of `solaris/nodes/#` are unaffected. Retained, QoS 1, one message per period
(default 60 s).

## Publisher

New broker user **`datapublisher`** (the data service's KPI process `data-kpi`):

| User | May publish | May subscribe |
|---|---|---|
| `datapublisher` | `solaris/data/network/stats` | – |

`observer` stays read-only. `homeassistant` gains read on `solaris/data/#`.

ACL lines (to add to `docker/mosquitto/config/acl` once agreed):

```text
user datapublisher
topic write solaris/data/network/stats

# under user homeassistant
topic read solaris/data/#
```

## Payload

```json
{
  "kpi_version": "1",
  "published_at": "2026-11-24T10:01:00Z",
  "window_start": "2026-11-24T09:01:00Z",
  "window_end": "2026-11-24T10:01:00Z",
  "reporting_rate_pct": 91.7,
  "cycles_received": 1100,
  "cycles_expected": 1200,
  "seq_gap_skipped": 37,
  "latency_p50_s": 2.4,
  "latency_p95_s": 11.8,
  "latency_samples": 980,
  "store_forward_count": 12
}
```

| Field | Type | Required | Meaning |
|---|---|---|---|
| `kpi_version` | string | yes | `"1"`; additive changes keep it, breaking changes bump it |
| `published_at` | timestamp (contract §2 format) | yes | publish time |
| `window_start`, `window_end` | timestamp | yes | half-open window on HQ arrival time |
| `reporting_rate_pct` | number 0–100 or `null` | yes | LOCATION report cycles received ÷ expected at the report interval, all nodes (data-model §7 `LocationCycles`), as the TOTAL of `report delivery`; `null` when nothing is expected. **Not** a radio PDR: the field-test PDR is `tools/kpi/link_report.py` (contract §5.5, #29) |
| `cycles_received`, `cycles_expected` | integer ≥ 0 | yes | totals behind the rate |
| `seq_gap_skipped` | integer ≥ 0 | yes | `seq_num` values skipped in the window: diagnostic, not losses |
| `latency_p50_s`, `latency_p95_s` | number ≥ 0 or `null` | yes | mesh latency (`gw_received_at − timestamp`, feature 003) over all nodes, as `report latency` ALL; `null` with no samples |
| `latency_samples` | integer ≥ 0 | yes | number of latency values |
| `store_forward_count` | integer ≥ 0 | yes | messages whose HQ arrival is more than 90 s after `gw_received_at` |

Tolerant reader (contract §5.2): consumers ignore unknown fields. Latency is never read from any
node payload (spec FR-006).

## Not included

"Nodes reporting / known" is computed in HA (spec FR-008, clarification 2026-11-24).
