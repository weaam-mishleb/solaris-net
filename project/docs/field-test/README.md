# Field-test evidence

Raw evidence from the HQ station for each field test, one folder per date. The results md in
each folder is the summary; every other file is the raw source it was filled from. Times are
UTC (`Z`) unless marked local (UTC+2).

The conclusions PDF (Yair's test plan with the conclusions appendix) is kept outside the repo.

Procedure and template: [`hq-runbook.md`](hq-runbook.md),
[`hq-results-template.md`](hq-results-template.md).

## 2026-11-29: FT-01, first run with real nodes

**Results**: [`findings-2026-11-29/hq-results-2026-11-29.md`](findings-2026-11-29/hq-results-2026-11-29.md)

What was run: 3 real nodes (`631fb25d`, `c8f12a14`, `e0c2a74b`, Edge `edge_demo` build) → Gateway
board on HQ USB (COM11) → `publish.py` → MQTT → ingestor and Home Assistant, for 42 min
(16:02–16:44Z). Tags `00000001`–`00000004` were carried and then moved ~50 m away. No events
file and no screenshots were taken on this date.

| File | What it is |
|---|---|
| `hq-results-2026-11-29.md` | HQ results (§8 of the test plan): findings, per-test status, open questions |
| `session-2026-11-29.txt` | Session start/end times, Gateway position and port, Gateway totals |
| `hq-versions-2026-11-29.txt` | Software versions on the HQ laptop at the start |
| `usb-2026-11-29.jsonl` | Gateway board's USB log, one JSON line per frame (`publish.py --log`) |
| `mqtt-2026-11-29.log` | Every MQTT message seen by the recorder |
| `export/` | Ingestor export for the session window: positions, tag sightings, sensor readings, battery, heartbeat, rejected, audit, summary |

## 2026-11-30: full system test, site Ariel

**Results**: [`findings-2026-11-30/results-2026-11-30.md`](findings-2026-11-30/results-2026-11-30.md)

What was run: Yair's 8-stage full system test plan at Ariel, 14:40–16:02Z. Same 3 nodes
(Node A = `631fb25d`, plus `c8f12a14` and `e0c2a74b`), 4 phone tags carried by the team, a range
walk, tag moves between nodes, and a long link of ~140 m. Stages 6 (relay) and 7 (broker outage)
were not run.

### Corrections (01.12)

- Node A = `631fb25d` (not `e0c2a74b`). Labels 2 and 3 are not meaningful. `session.txt` and
  `events.csv` still carry the old labels (A = `e0c2a74b`, 2 = `c8f12a14`, 3 = `631fb25d`) and are
  kept as recorded; the results file and this README name the nodes by id.
- Gateway antenna height: 1.5 m above ground.
- Oshri stood next to `e0c2a74b` during stage 5. No relay was used. Stages 6–7 were not run.

The results file used the old labels in every section; its own Corrections section lists where
they were fixed.

| File | What it is |
|---|---|
| `results-2026-11-30.md` | HQ results per stage: summary, numbers, open questions |
| `events.csv` | Timeline of the test: HQ events and the team's field notes |
| `session.txt` | T_START / T_END, Gateway position, node labels (old labels, see Corrections) |
| `hq-versions.txt` | Software versions on the HQ laptop at the start |
| `usb.jsonl` | Gateway board's USB log, one JSON line per frame |
| `mqtt.log` | Every MQTT message seen by the recorder |
| `publish-out.log` | `publish.py` console output, with its final totals |
| `status-log.txt` | HQ status line every 2 minutes (per node: last frame, battery, position, reboots) |
| `export/` | Ingestor export for the session window (same files as 29.11) |
| `screenshots/` | Field Console at stages 3 and 4, and the `publish.py` summary at stage 8 |
