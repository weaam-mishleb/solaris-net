# HQ Station Field-Day Runbook (FT-01 v1.2)

**Owner**: Ron (Data & HA) · **Scope**: HQ laptop (Docker stack, Mosquitto, PostgreSQL, `data-ingestor`, Home Assistant, Field Console) · **Report interval**: `30 s` (`60 s` fallback; Offline = `3 × 30 s = 90 s`, checked every `10 s`).

All commands run from `project/` unless noted.

---

## 1. Before Leaving (while online)

1. **Confirm site coordinates** (currently TBD — replace `<SITE_LAT>`, `<SITE_LON>`, `<SITE_NAME>` once chosen):
   - **Option A (Field Console)**: Open <http://localhost:8123/field-console> → click **Prepare map for site** → enter `<SITE_LAT>`, `<SITE_LON>`, radius `2` km (or `5` km) → **Fetch & save** (saves offline area in IndexedDB; click **Save area for offline** to download a JSON backup).
   - **Option B (CLI area file)**:
     ```powershell
     .venv\Scripts\python.exe simulator/tools/fetch_area.py --lat <SITE_LAT> --lon <SITE_LON> --radius-km 3 --name "<SITE_NAME>"
     ```
   - *Note*: If the site has cellular coverage, a phone hotspot gives the online OSM map; the saved area + Gateway distance rings (`50 m – 1 km`) are the automatic offline backup.
2. **Switch Field Console to `field-test` profile** in `docker/.env`:
   ```ini
   SOLARIS_CONSOLE_PROFILE=field-test
   MOSQUITTO_ACL=acl
   LOCATION_INTERVAL_S=30
   ```
   Apply with: `docker compose -f docker/docker-compose.yml up -d homeassistant mosquitto data-ingestor`
3. **Verify stack health**: `docker compose -f docker/docker-compose.yml --profile kpi ps` (all containers `healthy`).

---

## 2. On Site — Clean Start (FT-01 §6: zero simulator or retained data)

1. **Clean broker & HA and mark session start**:
   ```powershell
   .venv\Scripts\python.exe simulator/tools/clean_for_field.py --apply
   ```
   Confirm: `Simulator check: OK`, `0 node/tag/ha retained topic(s) remaining`, and copy the printed `--since <T_START>` timestamp.
2. **Start raw MQTT recorder** (leave running in its own terminal; reads `MQTT_OBSERVER_PASSWORD` from `docker/.env`):
   ```powershell
   docker compose -f docker/docker-compose.yml exec -T mosquitto sh -c 'mosquitto_sub -h localhost -u observer -P "$MQTT_OBSERVER_PASSWORD" -t "solaris/#" -F "%I %t %p"' > docs/field-test/mqtt-2026-11-29.log
   ```
3. **Start Yair's Gateway USB bridge**. The Gateway board (B) is on the HQ laptop's USB, so `publish.py` runs here and talks to the local broker (no `--host`). Replace `COM5` with the board's port (Device Manager → Ports); keep it running continuously so `link_report.py` sees no artificial gaps:
   ```powershell
   .venv\Scripts\python.exe -m pip install -r gateway/requirements.txt   # once, while online (pyserial, paho-mqtt, jsonschema)
   $env:SOLARIS_MQTT_USER = "publisher"
   $env:SOLARIS_MQTT_PASSWORD = "<SOLARIS_MQTT_PASSWORD from docker/.mqtt-credentials>"
   .venv\Scripts\python.exe gateway/publish.py --serial COM5 --log docs/field-test/usb-2026-11-29.jsonl
   ```
   Without the two variables the broker refuses the connection. Never paste the real password into a file or chat.
4. **Open Field Console**: <http://localhost:8123/field-console>. Confirm `0` old nodes/tags, map badge (`Offline map` or `Online map`), and toggle **Rings** ON if offline (or click **Set Gateway** if Gateway has no GPS fix).

---

## 3. What to Watch & Screenshot per Scenario (F01–F07)

| Scenario | What to verify on HQ / Field Console | Screenshot to capture |
|---|---|---|
| **F01** Deploy A/B/C (50/150/300 m) | All 3 nodes appear in table & map with exact GPS pins, green `OK` rings, `Last seen`, battery `%`/`V`. | `f01-deploy.png` (overview map + 3 nodes) |
| **F02** 10 min static | Continuous messages from A/B/C; device panel shows `RSSI`, `SNR`, `Hops`, `Sequence` + sparklines; `seq_gap` audits are `INFO` only. | `f02-link-metrics.png` (device panel with RSSI/SNR) |
| **F03** Tilt / rotate / lift | Each node shows **`20/20`** channels; tilted/rotated node's `Acceleration`/`Angular rate`/`Heading`/`Magnetic field` change on the right node only; failed reads show `failed (null)`, absent channels show `stale`, never-seen show `never received`. | `f03-sensors-20ch.png` (node detail 20/20 channels) |
| **F04** Move B 100 m | Node B pin moves to new `LOCATION` within 1 cycle (`≤ 30 s`, exact lat/lon `≤ 2 m`); A and C keep reporting. | `f04-node-b-moved.png` (before/after map) |
| **F05** Tags + walk A → B | Static tags appear near their hearing node (`heard_by`, `RSSI`, `timestamp`, route `tag:… › node › Gateway › HQ`); walking tag switches from A to B within `≤ 2` cycles (`≤ 60 s`). | `f05-tag-handover.png` (walking tag detail + route) |
| **F06** Node C out of range & back | Node C turns **stale** at `75 s` (`2.5×`) and **Offline** at `90 s` (`3×`, within `10 s` sweep); stays Offline while away; returns **Online** on first frame back; gaps stay `INFO` only (no assumed recovery). | `f06-offline-online.png` (node C offline, then online) |
| **F07** 60 min combined | Parallel reception across A/B/C + tags + sensors; monitor battery trend, continuity, and any `message_rejected` / `clock_unsynchronized` audits. | `f07-combined-end.png` |

---

## 4. End of Test — Evidence Export (FT-01 §8)

1. Stop `publish.py` (`Ctrl+C`) and `mosquitto_sub` (`Ctrl+C`). Record `<T_END>` (UTC ISO).
2. **Export all ingestor CSVs and per-node summary**:
   ```powershell
   docker compose -f docker/docker-compose.yml exec data-ingestor python -m ingestor.report export --since <T_START> --until <T_END> --out /tmp/ft01-export
   docker cp solaris-data-ingestor:/tmp/ft01-export docs/field-test/export-2026-11-29
   ```
3. **Record HQ software versions**:
   ```powershell
   .venv\Scripts\python.exe simulator/tools/hq_versions.py > docs/field-test/hq-versions-2026-11-29.txt
   ```
4. **Copy the Gateway USB log** (`docs/field-test/usb-2026-11-29.jsonl`) for `python tools/kpi/link_report.py` (official radio PDR).
5. Fill in `docs/field-test/hq-results-template.md` with PASS / FAIL / BLOCKED / NOT RUN and evidence file names.
