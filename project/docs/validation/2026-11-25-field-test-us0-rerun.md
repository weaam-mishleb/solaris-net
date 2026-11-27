# Validation: field test story (US0) re-run on the rebased branch

> **Note 2026-11-26 (contract #29)**: the delivery figures below ("pdr", "missing") come from `seq_num`
> gaps, which the contract no longer treats as lost messages. They are kept as recorded. Since then
> `report delivery` shows LOCATION cycles received ÷ expected (the reporting rate at HQ) and seq gaps
> as INFO `seq_gap`; the field-test PDR is `tools/kpi/link_report.py` on the Gateway USB log.

**Date**: 2026-11-25, 09:08–09:10 UTC · **By**: Ron (Data & HA), run with Claude Code · **Branch**:
`005-ha-dashboard-telemetry` rebased on `origin/main` `babd6d5` (PR #21 merged), with PR #24's
contract files in the working copy (merged over #21, §7 both rows) · **Stack**: team dev stack,
rebuilt (`up -d --build`), Mosquitto `MOSQUITTO_ACL=acl.proposed` (PR #24 not merged) ·
**Scenarios**: quickstart F1–F8 · **Result**: **PASS** (all 8). First run:
`2026-11-24-field-test-us0-sim.md`.

Why again: since the first run the branch was rebased (PR #21 changed the contract text and
schema), the Field Console was split into data sources, and HA was tidied. The field-test data path
must still work before the Thursday deadline.

| # | Scenario | Result | Evidence |
|---|---|---|---|
| F1 | Contract consistent | **PASS** | `validate_examples.py`: 13 valid, 16 invalid, 4 doc examples OK |
| F2 | Ingestor tests | **PASS** | in the stack, both back ends: 170 passed; host: 195 passed, 33 skipped (ingestor + ha + gateway) |
| F3 | Tags on the Map | **PASS** | `map_demo.py --nodes 3 --lat 31.275241 --lon 34.524839 --spread 450 --tags 20 --walk-tag 20 --interval 1`: 3 node trackers (`mdi:access-point`), 21 tag trackers (`mdi:tag`, 20 + walker) |
| F4 | Walking tag | **PASS** | `heard_by` map-01 for steps 0–10, map-02 for 11–20; final tracker: heard by map-02, −55 dBm, path `tag:a1b2ffff › map-02 › gateway`, at map-02's position; one entity |
| F5 | No clash with nodes | **PASS** | node `tag_0000a1b2` → `device_tracker.solaris_tag_0000a1b2_location` (`mdi:access-point`); tag `0000a1b2` → `device_tracker.tag_0000a1b2` (`mdi:tag`, heard by sm-1) |
| F6 | Stored and counted | **PASS** | `report tags --since 2026-11-25T09:08:11Z --format csv`: 41 rows = 20 tags + 21 walk steps; `report delivery`: map-01 15, map-02 14, map-03 4 received, 0 missing, pdr 1.0000 each (tag frames counted once) |
| F7 | Newest per tag | **PASS** | `--latest`: 21 rows; `a1b2ffff` heard by map-02 at 31.277884, 34.524839 |
| F8 | Invalid tag message | **PASS** | `tag_id` `0000f00d` on topic `…/0000beef/…` → one `message_rejected` (device `f8-node`, field `tag_id`); no HA entity for either id |

`simulator/tag_kpis.py` (new, T094) was run on F7's export with a 3-row truth table: detection 2/3,
placement 2/3, the unknown tag listed as not seen, the 19 untabled tags listed as "seen but not in
the truth table".

Afterwards: `ha_tidy.py --apply --nodes '*' --tags '*'` and F8's invalid retained message cleared;
the broker holds 0 retained topics and HA no Solaris device (ready for the bench test).

Open for US0: T019 (bench test Fri 27, real hardware; runbook `2026-11-27-field-test-bench.md`);
PR #24 must be rebased on main (§7, after #21) and merged, then the default `acl` gets the tag lines.
