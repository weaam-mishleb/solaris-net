# ha/: Home Assistant configuration for Solaris Net

`packages/` is mounted read-only into the HA container at `/config/packages` (see
`../docker/docker-compose.yml`). Every `*.yaml` here is loaded as an HA package. The files in
git are exactly what HA runs. Owner: Ron (Data & HA).

## `packages/solaris.yaml`

It does everything for contract v0.1, and **no per-node YAML is ever needed**:

| Part | What it does |
|---|---|
| **Settings** | 8 `input_number.solaris_*` helpers (battery thresholds, recovery margins, missed reports, reporting interval). Defaults are seeded once on first start and then remembered. Edit them in *Settings → Devices & services → Helpers*. |
| **Node registry** | `sensor.solaris_node_registry`. Its state is the number of known nodes, and its `nodes` attribute holds per-node `first_seen`, `last_rx`, `battery_severity` and `offline`. Excluded from the recorder. |
| **Ingest** (`automation.solaris_ingest`) | Receives `solaris/nodes/+/battery\|heartbeat\|location` and ignores invalid messages (contract §3.4). On a node's first message it publishes 5 MQTT Discovery configs, so the device appears with voltage, battery %, last seen, a map pin and online. It also runs the battery check and clears the offline state. |
| **Sensor readings** (`script.solaris_publish_sensor_discovery`, specs/005 US11) | `solaris/nodes/+/sensors` (contract §3.6): one sensor entity per node, `name` and `sensor_id`, unique_id `solaris_<id>_<name>_<sensor_id>`, registered the first time that reading arrives. One mapping gives device class and unit for temperature, humidity, pressure, voltage, illuminance and altitude (distance); other names get the message's unit and no class. Chip voltages and temperatures (ids 10–13, 27) are diagnostic. A `null` value (failed reading) shows *unknown*; a reading missing from a message keeps its last value. No per-type code. |
| **Battery alerts** (`script.solaris_evaluate_battery`) | Warning/critical with a recovery margin. One notification per node, `solaris_low_battery_<id>`. |
| **Offline alerts** (`automation.solaris_offline_sweep`) | Runs every minute. Marks a node offline after `missed_reports × interval` with no message, raises `solaris_offline_<id>`, and turns its `Online` sensor off. |
| **Remove node** (`script.solaris_remove_node`) | Deletes a node's device, entities, alerts and registry entry. The node re-registers if it publishes again. |

Every alert change also fires the HA event `solaris_alert`, so you can follow it in the
logbook or in Developer Tools → Events. Rules and defaults are in `../docs/alert-policy.md`.

## Prerequisite

The MQTT integration must be added once in the HA UI, followed by **one HA restart**
(`../docker/README.md`). Until then, the HA log shows `mqtt_not_setup_cannot_subscribe` for the
ingest automation, and no nodes are registered.

## Removing a node

*Developer Tools → Actions → `script.solaris_remove_node`*, field `device_id` (e.g. `node-01`).

The script cannot clear the node's own **retained** messages, because the ACL stops HA from
writing `solaris/nodes/#`. If they are not cleared, the node re-registers on the next HA restart.
Clear them first with the `publisher` account (run from `project/`; the credentials are in
`docker/.mqtt-credentials`):

```sh
for t in battery heartbeat location sensors; do
  docker exec solaris-mosquitto mosquitto_pub -u publisher -P '<SOLARIS_MQTT_PASSWORD>' \
    -q 1 -r -n -t "solaris/nodes/node-01/$t"
done
```

## Tags on the map (field test)

Every valid message on `solaris/tags/<tag_id>/location` (contract §3.5) registers the tag once as
`device_tracker.tag_<tag_id>` (icon `mdi:tag`; node pins use `mdi:access-point`). The tracker sits
at the hearing node's position with a circle of `accuracy_m`, and shows `heard_by`, `rssi`,
`timestamp`, `hops` and `path` (`tag:… › node › gateway`). Sidebar → **Map** shows nodes and tags
together. Tags are not nodes: no battery or offline alerts. `sensor.solaris_tag_registry` counts
them.

Remove a tag: *Developer Tools → Actions → `script.solaris_remove_tag`*, field `tag_id`. Its
retained message belongs to the publisher; clear it the same way as a node's (topic
`solaris/tags/<tag_id>/location`), or the tag comes back on the next HA restart.

## Field Console (sidebar page, specs/005 US9)

Two sidebar pages, registered by `panel_custom` at the end of `packages/solaris.yaml` and open to
non-admin users:

- **Field Console** (`/field-console`): the design simulator's look on live data. KPI strip, the
  site's Fields map with every node (status ring: ok / stale after 2.5 report intervals of its kind
  / offline by the offline alert's rule) and every tag (circle = `accuracy_m`), route lines
  `tag › node › Gateway › HQ`, device detail, a live ingest log (HA `state_changed`, newest first,
  80 rows) and the device table. Nodes and tags are found by their device identifiers
  (`solaris_<id>`, `solaris_tag:<id>`): nothing to configure per node. KPI tiles show the data
  service's `sensor.solaris_kpi_*` once US1 exists; until then they say so.
- **Network design (simulated)** (`/network-design`): the unchanged simulator
  `../docs/design/mesh-field-console.html` in a frame. It loads its own libraries from the
  internet; the Field Console does not.

Files, all in `www/solaris/` (served read-only at `/local/solaris/` by `docker/docker-compose.yml`):

| File | What | Changed how |
|---|---|---|
| `field-console.js`, `network-design.js` | the two web components (no build step, no npm, no HACS) | edit, then raise `?v=` in `module_url` (HA serves `/local/` with a 31-day browser cache) and restart HA |
| `i18n.json` | labels, `console.*` and `kind.*` keys in English and Hebrew | generated: edit `dashboards/i18n/*.yaml`, run `python ha/dashboards/build.py` |
| `areas/*.json`, `areas/index.json` | area files (Fields map, optional Gateway position) and their index | generated by `../simulator/tools/fetch_area.py` (see below) |
| `console/` | data sources, framing (`fit.js`), catalog, scenarios | edit; the catalog is generated by `dashboards/build.py` |
| `vendor/` | Leaflet 1.9.4 and IBM Plex 5.3.0 fonts, licences, `MANIFEST.sha256` | see `vendor/README.md`; `tests/test_console.py` checks the checksums |

The map follows the devices: it frames every current node and tag (median centre; a position more
than 20 km from the others, without a fix or stale is left out and named), refits when a new device
appears, and stops once you pan or zoom; *Fit to devices* frames them again. The base map is the
area file whose circle contains the devices' centre.

**Before the field test**, with internet, make the area file for the test site (from the nodes
already in HA, or from the planned centre) with the Gateway / HQ laptop position, then commit it
and raise `?v=` of the panel:

```bash
python simulator/tools/fetch_area.py --from-ha --name "<site>" --gateway <GW_LAT>,<GW_LON>
python simulator/tools/fetch_area.py --lat <LAT> --lon <LON> --radius-km 3 --name "<site>" --gateway <GW_LAT>,<GW_LON>
```

Shipped: the simulator's area (Western Negev, 10 km), the field-test demo cut and Ariel (where
`map_demo.py` puts its nodes). With no area file for the devices' location the console still works,
on a plain background (online tiles if they load). Language follows the user's HA
language (Hebrew → right-to-left labels; the map is never mirrored); colours follow HA's dark mode.

## Changing the package

1. Edit `packages/solaris.yaml`.
2. Check it:
   `docker compose -f docker/docker-compose.yml exec homeassistant python -m homeassistant --script check_config -c /config`
3. Restart HA: `docker compose -f docker/docker-compose.yml restart homeassistant`.
4. Re-run the quickstart checks Q4–Q8 (`../specs/002-phase-a-mqtt-mvp/quickstart.md`).

## Test

The fixture publisher (`../simulator/README.md`) sends the contract's example messages. Each
quickstart scenario lists the expected HA result.
