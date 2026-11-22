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
for t in battery heartbeat location; do
  docker exec solaris-mosquitto mosquitto_pub -u publisher -P '<SOLARIS_MQTT_PASSWORD>' \
    -q 1 -r -n -t "solaris/nodes/node-01/$t"
done
```

## Changing the package

1. Edit `packages/solaris.yaml`.
2. Check it:
   `docker compose -f docker/docker-compose.yml exec homeassistant python -m homeassistant --script check_config -c /config`
3. Restart HA: `docker compose -f docker/docker-compose.yml restart homeassistant`.
4. Re-run the quickstart checks Q4–Q8 (`../specs/002-phase-a-mqtt-mvp/quickstart.md`).

## Test

The fixture publisher (`../simulator/README.md`) sends the contract's example messages. Each
quickstart scenario lists the expected HA result.
