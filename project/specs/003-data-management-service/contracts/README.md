# Contracts for feature 003

| File | Interface | Between | Approval |
|---|---|---|---|
| [repository.md](repository.md) | `TelemetryRepository` storage interface | inside the Data & HA layer (worker/report ↔ storage) | Ron |
| [cli.md](cli.md) | `python -m ingestor.report` and `publish_fixture.py --loop` | Operator / KPI owner / developers ↔ tools | Ron |

The MQTT payload contract is not duplicated here. It is `project/contracts/mqtt-v0.1.md`,
jointly owned by the reviewers in its header. `gw_received_at` and `timestamp_source` are already
in its §5.5 (amended 2026-11-22). The proposed v0.2 amendment that used to live here was removed
on 2026-11-23 (spec decision D1).

The contract changes this feature still needs (spec FR-031 to FR-033) are made in
`project/contracts/` itself, each agreed by the contract's reviewers (constitution I):
- FR-031: common-fields-only check for unknown types in `validate_examples.py`; new examples
  under `examples/v0.1/` only where `battery__gateway_fields` / `heartbeat__clock_unsynced`
  don't already cover them;
- FR-032: §5.5 wording: `gw_received_at` is the receiving device's time off the mesh, not
  arrival at HQ;
- FR-033: §5.5 `seq_num` = epoch × 65 536 + seq (with Weaam and Yair; replaces Q2).
