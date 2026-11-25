# Validation: field test bench test (spec 004), Data & HA side

> **Status: PREPARED, NOT RUN.** This is the runbook and the empty record for T019 (specs/005, US0,
> SC-012). Fill it in on Fri 2026-11-27; until then no value below is a measurement.

**Date**: 2026-11-27 · **By**: Ron (Data & HA) with Yair, Oshri, Weaam · **Hardware**: 3 nodes,
Gateway (USB to the HQ laptop), BLE tags · **Spec**: 004 (PR #23) "Fri 27 bench test: go / no-go"

## Before the bench test (Thu 26)

| Step | Command / action | Done |
|---|---|---|
| Tags contract | #24 merged 2026-11-25; the default `acl` has the tag lines (T111): `MOSQUITTO_ACL=acl` in `docker/.env` | ☐ |
| Console profile | `SOLARIS_CONSOLE_PROFILE=field-test` in `docker/.env`, restart HA (no tiles, no live fetch, stale after 75 s) | ☐ |
| HA interval | interval helper of the field-test kind = 1 min (lowest HA helper; Field Console staleness is 75 s = 2.5 × 30 s from `field-test.json`; 60 s alternative with 4 nodes) | ☐ |
| Gateway log | `gateway/publish.py --serial COM<n> --log raw/usb.jsonl` (PDR source) | ☐ |
| Stack | `docker compose -f docker/docker-compose.yml up -d --build`; all 4 services `healthy` | ☐ |
| Clean HA | `python simulator/ha_tidy.py --apply --nodes '*' --tags '*'` → 0 Solaris devices | ☐ |
| Area file | spec 004 Q4 site: `python simulator/tools/fetch_area.py --lat … --lon … --radius-km 2 --gateway LAT,LON --name "…"` (bench: the building's position is enough); on the day, once the nodes report, `--from-ha` makes it from where they are; raise `?v=` of the panel | ☐ |
| Field Console | opens as the first page; frames the nodes and tags; the area file under them; Map/Satellite fall back to Fields offline | ☐ |

## During (record the clock times, UTC)

| Item | Value |
|---|---|
| Start / end | |
| Gateway / HQ position (phone GPS) | |
| Nodes: id, true position (phone), distance to the Gateway | |
| Tags: write `truth.csv` (`tag_id,placed_next_to,lat,lon,note`) as they are placed | |
| Moved node / moved tag (time, from, to) | |
| Screenshots: Field Console, HA Map, device table | `docs/validation/2026-11-27-field-test-bench/` |

## After: raw data and KPIs (spec 004 "KPIs for the field test")

```bash
R="docker compose -f docker/docker-compose.yml exec -T data-ingestor python -m ingestor.report"
$R tags --since <start> --until <end> --format csv          > raw/tags.csv
$R tags --since <start> --until <end> --latest --format csv > raw/tags_latest.csv
$R delivery --since <start> --until <end> --interval-s 30  > raw/delivery.txt   # reporting rate at HQ
python tools/kpi/link_report.py raw/usb.jsonl --points points.csv --csv raw/link.csv   # official PDR + range
$R latency --since <start> --until <end>                    > raw/latency.txt   # if gw_received_at is sent
python simulator/tag_kpis.py --truth truth.csv --latest raw/tags_latest.csv --csv raw/tag_kpis.csv
```

Keep with the raw data: Gateway USB log (`raw/usb.jsonl`, the PDR source), `publish.py` summary, the ingestor database export
(`pg_dump`), `truth.csv`. Raw files go to the team share (not git), their location below.

| KPI (owner) | How | Value |
|---|---|---|
| Node position delivery (Ron) | radio, official: `tools/kpi/link_report.py` on the Gateway USB log (`publish.py --log`), per node and point; at HQ: `report delivery` LOCATION cycles received ÷ expected at 30 s. Not from `seq_num` gaps (contract #29) | |
| Latency (Ron, Yair) | `report latency` (gw_received_at − timestamp) | |
| Tag detection rate (Yair) | `tag_kpis.py` | |
| Tag placement (Yair) | `tag_kpis.py` | |
| Node position error (Oshri) | reported vs phone position | |

Raw data location: … · Go / no-go for the field: …
