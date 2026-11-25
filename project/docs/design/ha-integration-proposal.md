# Solaris Net → Home Assistant Integration Guide

How to get the Solaris Net mesh (MeshCore, 915 MHz access, 433 MHz backbone, LTE-M to HQ) into a Home Assistant dashboard.

> **Scope.** This guide picks up where the field network stops: frames that reach **HQ ingest** over LTE-M. Everything in Home Assistant (HA) is built on MQTT, which HQ already uses for ingest. The topic names, JSON fields and entity IDs below are a **proposed convention**. Change them to suit the team, but keep them the same in every section.

---

## 1. Architecture

```
 Sensors ──915 MHz──► Relays / Tractor ──► Advanced Nodes ──LTE-M──► HQ ingest (MQTT)
                                                                       │
                                                         decoder (payload format v1 → JSON)
                                                                       │
                                                                       ▼
                                                     MQTT broker  solaris/…  topics
                                                                       │
                                                  Home Assistant MQTT integration
                                                 (auto-discovery → devices & entities)
                                                                       │
                                                                Lovelace dashboard
```

HQ ingest receives each frame, the **decoder** turns the binary payload v1 into JSON, and the JSON is published to a broker that HA subscribes to. HA should never touch the radio layer.

Two ways to connect HA:

| Option | When to use |
|---|---|
| **A. Same broker:** HA's MQTT integration points straight at the HQ broker | Simplest. HA can reach HQ (VPN or the same network). |
| **B. Bridged broker:** Mosquitto add-on in HA, bridged to HQ for `solaris/#` | HA sits on a home or farm LAN and HQ is in the cloud. Data keeps arriving locally if HA restarts. |

Option B bridge (`/share/mosquitto/solaris-bridge.conf` in the Mosquitto add-on):

```conf
connection solaris-hq
address hq.example.net:8883
bridge_cafile /ssl/hq-ca.crt
remote_username ha-bridge
remote_password <secret>
topic solaris/# in 1
topic homeassistant/# in 1
```

---

## 2. Device inventory

These device types are used in the field console.

| Kind | ID pattern | Mobility | Readings (`sensors` keys) | Report interval |
|---|---|---|---|---|
| Soil station | `SM-n` | fixed | `soil_moisture`, `soil_temp`, `air_temp`, `rh` | 15 min |
| Weather station | `WX-n` | fixed | `air_temp`, `rh`, `pressure`, `illuminance` | 15 min |
| Insect trap | `TR-n` | fixed | `insects`, `air_temp` | 15 min |
| Leaf wetness | `LW-n` | fixed | `leaf_wetness`, `air_temp`, `rh` | 15 min |
| Water level | `WL-n` | fixed | `water_level`, `air_temp` | 15 min |
| Livestock collar | `COW-n` | mobile | `activity`, `body_temp` | 10 min |
| Field ATV | `ATV-1` | mobile | `speed` | 5 min |
| Tractor repeater | `TRK-1` | mobile, infra | `speed` (+ `POSITION`) | — |
| Relay | `R-n` | fixed, infra | health only | — |
| Advanced Node | `AN-n` | fixed, infra | health + LTE status | uploads every 5 min |
| BLE/LoRa tag | `TG-0n` | mobile | seen via `TAG_SEEN` | — |

Message types that reach HQ: `REPORT`, `ALERT`, `POSITION`, `TAG_SEEN`.

---

## 3. MQTT topics and payloads

### 3.1 Topic layout

| Topic | Retained | Published by | Content |
|---|---|---|---|
| `solaris/<id>/state` | yes | decoder, on every `REPORT` | latest readings + link metadata |
| `solaris/<id>/position` | yes | decoder, on `POSITION` | lat/lon for mobile devices |
| `solaris/<id>/alert` | no | decoder, on `ALERT` | one alert event |
| `solaris/<id>/health` | yes | AN / relays / HQ | infra status, queue, duty cycle |
| `solaris/tags/<tag>` | yes | decoder, on `TAG_SEEN` | which node last saw the tag |
| `solaris/network/stats` | yes | HQ, every minute | network-wide KPIs |
| `solaris/bridge/status` | yes (LWT) | decoder | `online` / `offline` |

### 3.2 `state` (from a `REPORT` frame)

```json
{
  "id": "SM-3",
  "kind": "soil",
  "ts": "2026-11-24T07:15:02Z",
  "sensors": {
    "soil_moisture": 24.1,
    "soil_temp": 19.4,
    "air_temp": 23.8,
    "rh": 51
  },
  "battery": 82.5,
  "rssi": -101,
  "path": ["SM-3", "R-2", "AN-1", "HQ"],
  "hops": 2,
  "latency_s": 34,
  "buffered": false,
  "failover": false,
  "lat": 31.5412,
  "lon": 34.6008
}
```

* `ts` is when the **reading was generated**, not when it arrived. Store-and-forward frames can arrive late, so HA should use `ts` as the reading time.
* `buffered: true` means the frame sat in a queue for more than 90 s. `failover: true` means it took the 433 MHz path to another AN because the local LTE was down.
* `lat`/`lon` are included for fixed devices so that the HA map card can place them.

### 3.3 `alert`

```json
{ "id": "SM-3", "ts": "2026-11-24T07:15:02Z", "code": "soil_moisture_low",
  "message": "Soil moisture below 16%", "value": 15.2 }
```

### 3.4 `position` (`TRK-1`, `ATV-1`, `COW-n`)

```json
{ "id": "COW-4", "ts": "2026-11-24T07:12:40Z", "latitude": 31.5391, "longitude": 34.5987, "gps_accuracy": 10 }
```

### 3.5 `health` (infrastructure)

```json
{
  "id": "AN-1", "kind": "an", "ts": "2026-11-24T07:15:00Z",
  "up": true, "lte": true, "lte_down_since": null,
  "queue": 0, "duty_915": 0.31, "duty_433": 2.4,
  "battery": 91, "state": "ok"
}
```

`state` is one of `ok`, `buffering`, `duty`, `isolated`, `warn`, `down`.

### 3.6 `network/stats`

```json
{ "ts": "2026-11-24T07:16:00Z", "sensors_reporting": 41, "sensors_total": 44,
  "delivered_pct": 98.7, "latency_p50_s": 22, "latency_p95_s": 310,
  "store_forward": 37, "failover": 4, "peak_duty_pct": 0.62, "hq_uplinks": 288 }
```

---

## 4. Auto-discovery (recommended)

Use HA's MQTT discovery so that every device appears automatically. The decoder publishes a **retained** config message the first time it sees a device or sensor key.

Discovery topic: `homeassistant/<component>/solaris_<id>_<key>/config`

### 4.1 Sensor mapping

| Key | Name | `device_class` | Unit | `state_class` | Notes |
|---|---|---|---|---|---|
| `soil_moisture` | Soil moisture | `moisture` | `%` | `measurement` | |
| `soil_temp` | Soil temperature | `temperature` | `°C` | `measurement` | |
| `air_temp` | Air temperature | `temperature` | `°C` | `measurement` | |
| `rh` | Humidity | `humidity` | `%` | `measurement` | |
| `pressure` | Pressure | `atmospheric_pressure` | `hPa` | `measurement` | |
| `illuminance` | Light | `illuminance` | `lx` | `measurement` | Payload is in klx, so multiply by 1000 in the template. |
| `leaf_wetness` | Leaf wetness | — | `%` | `measurement` | No HA device class. Use icon `mdi:leaf`. |
| `insects` | Trap count | — | — | `total_increasing` | Icon `mdi:bug`. |
| `water_level` | Tank level | `distance` | `cm` | `measurement` | |
| `activity` | Activity | — | `idx` | `measurement` | Icon `mdi:cow`. |
| `body_temp` | Body temperature | `temperature` | `°C` | `measurement` | |
| `speed` | Speed | `speed` | `km/h` | `measurement` | |
| `battery` | Battery | `battery` | `%` | `measurement` | `entity_category: diagnostic` |
| `rssi` | Signal | `signal_strength` | `dBm` | `measurement` | `entity_category: diagnostic` |
| `ts` | Last report | `timestamp` | — | — | `entity_category: diagnostic` |
| `hops` | Hops | — | — | `measurement` | diagnostic |
| `latency_s` | Latency | `duration` | `s` | `measurement` | diagnostic |

### 4.2 Example config message

Topic `homeassistant/sensor/solaris_sm-3_soil_moisture/config` (retained):

```json
{
  "name": "Soil moisture",
  "unique_id": "solaris_sm-3_soil_moisture",
  "object_id": "solaris_sm_3_soil_moisture",
  "state_topic": "solaris/SM-3/state",
  "value_template": "{{ value_json.sensors.soil_moisture }}",
  "json_attributes_topic": "solaris/SM-3/state",
  "json_attributes_template": "{{ {'latitude': value_json.lat, 'longitude': value_json.lon, 'route': value_json.path | join(' › '), 'buffered': value_json.buffered, 'reading_time': value_json.ts} | tojson }}",
  "device_class": "moisture",
  "unit_of_measurement": "%",
  "state_class": "measurement",
  "expire_after": 2700,
  "availability_topic": "solaris/bridge/status",
  "device": {
    "identifiers": ["solaris_SM-3"],
    "name": "SM-3 Soil station",
    "manufacturer": "Solaris Net",
    "model": "Soil station",
    "via_device": "solaris_AN-1"
  }
}
```

* `expire_after` is **3 × the report interval** (2700 s for 15-minute devices, 1800 s for collars, 900 s for the ATV). If a sensor misses three reports in a row it shows *unavailable*, which matches the console's "fresh" rule.
* `via_device` is the AN that last carried the frame. HA then shows the mesh as a hierarchy under **Settings → Devices**.
* Putting `latitude`/`longitude` in the attributes lets the map card show fixed sensors.

### 4.3 Mobile devices: `device_tracker`

Topic `homeassistant/device_tracker/solaris_cow-4/config`:

```json
{
  "name": "Location",
  "unique_id": "solaris_cow-4_tracker",
  "json_attributes_topic": "solaris/COW-4/position",
  "source_type": "gps",
  "icon": "mdi:cow",
  "device": { "identifiers": ["solaris_COW-4"], "name": "COW-4 Collar", "manufacturer": "Solaris Net", "model": "Livestock collar" }
}
```

HA reads `latitude`, `longitude` and `gps_accuracy` from the attributes.

### 4.4 Infrastructure (AN and relays)

For each `AN-n`:

* `binary_sensor` **LTE connected**: `value_template: "{{ 'ON' if value_json.lte else 'OFF' }}"`, `device_class: connectivity`
* `binary_sensor` **Online**: from `up`, `device_class: connectivity`
* `sensor` **Queue** (frames), **Duty cycle 915** (%), **Duty cycle 433** (%), **Battery**
* `sensor` **State**: `device_class: enum`, `options: [ok, buffering, duty, isolated, warn, down]`

Relays get the same set without the LTE sensor.

---

## 5. Discovery bridge script

This is a small Python service that runs next to the decoder at HQ or as an HA add-on. It watches `solaris/+/state`, `position` and `health`, and publishes discovery configs the first time it sees each device or key. It needs `paho-mqtt` 2.x.

```python
#!/usr/bin/env python3
"""solaris_discovery.py: publish HA MQTT discovery for Solaris Net devices."""
import json, os
import paho.mqtt.client as mqtt

BROKER = os.getenv("MQTT_HOST", "localhost")
PREFIX = "homeassistant"
AVAIL = "solaris/bridge/status"

KINDS = {
    "soil": ("Soil station", 900), "weather": ("Weather station", 900),
    "trap": ("Insect trap", 900), "leaf": ("Leaf wetness", 900),
    "water": ("Water level", 900), "collar": ("Livestock collar", 600),
    "atv": ("Field ATV", 300), "mule": ("Tractor repeater", 300),
    "relay": ("Relay", 300), "an": ("Advanced Node", 300),
}
SENS = {  # key: (name, device_class, unit, state_class, template_suffix, icon)
    "soil_moisture": ("Soil moisture", "moisture", "%", "measurement", "", None),
    "soil_temp": ("Soil temperature", "temperature", "°C", "measurement", "", None),
    "air_temp": ("Air temperature", "temperature", "°C", "measurement", "", None),
    "rh": ("Humidity", "humidity", "%", "measurement", "", None),
    "pressure": ("Pressure", "atmospheric_pressure", "hPa", "measurement", "", None),
    "illuminance": ("Light", "illuminance", "lx", "measurement", " * 1000", None),
    "leaf_wetness": ("Leaf wetness", None, "%", "measurement", "", "mdi:leaf"),
    "insects": ("Trap count", None, None, "total_increasing", "", "mdi:bug"),
    "water_level": ("Tank level", "distance", "cm", "measurement", "", None),
    "activity": ("Activity", None, "idx", "measurement", "", "mdi:cow"),
    "body_temp": ("Body temperature", "temperature", "°C", "measurement", "", None),
    "speed": ("Speed", "speed", "km/h", "measurement", "", None),
}
DIAG = {  # top-level keys in the state payload
    "battery": ("Battery", "battery", "%", "measurement"),
    "rssi": ("Signal", "signal_strength", "dBm", "measurement"),
    "latency_s": ("Latency", "duration", "s", "measurement"),
    "hops": ("Hops", None, None, "measurement"),
    "ts": ("Last report", "timestamp", None, None),
}
seen: set[str] = set()


def device(d):
    label, _ = KINDS.get(d.get("kind"), ("Device", 900))
    dev = {"identifiers": [f"solaris_{d['id']}"], "name": f"{d['id']} {label}",
           "manufacturer": "Solaris Net", "model": label}
    path = d.get("path") or []
    an = next((p for p in reversed(path) if p.startswith("AN-")), None)
    if an and an != d["id"]:
        dev["via_device"] = f"solaris_{an}"
    return dev


def publish(c, comp, d, key, cfg):
    uid = f"solaris_{d['id'].lower()}_{key}"
    if uid in seen:
        return
    seen.add(uid)
    cfg |= {"unique_id": uid, "availability_topic": AVAIL, "device": device(d)}
    c.publish(f"{PREFIX}/{comp}/{uid}/config", json.dumps(cfg), qos=1, retain=True)


def on_state(c, d):
    topic = f"solaris/{d['id']}/state"
    expire = KINDS.get(d.get("kind"), ("", 900))[1] * 3
    attrs = ("{{ {'latitude': value_json.lat, 'longitude': value_json.lon, "
             "'route': value_json.path | join(' › '), 'buffered': value_json.buffered, "
             "'failover': value_json.failover, 'reading_time': value_json.ts} | tojson }}")
    for key in d.get("sensors", {}):
        if key not in SENS:
            continue
        name, dc, unit, sc, suffix, icon = SENS[key]
        cfg = {"name": name, "state_topic": topic,
               "value_template": f"{{{{ (value_json.sensors.{key}{suffix}) | round(1) }}}}",
               "json_attributes_topic": topic, "json_attributes_template": attrs,
               "expire_after": expire}
        cfg |= {k: v for k, v in (("device_class", dc), ("unit_of_measurement", unit),
                                  ("state_class", sc), ("icon", icon)) if v}
        publish(c, "sensor", d, key, cfg)
    for key, (name, dc, unit, sc) in DIAG.items():
        if key not in d:
            continue
        cfg = {"name": name, "state_topic": topic, "entity_category": "diagnostic",
               "value_template": f"{{{{ value_json.{key} }}}}"}
        cfg |= {k: v for k, v in (("device_class", dc), ("unit_of_measurement", unit),
                                  ("state_class", sc)) if v}
        publish(c, "sensor", d, key, cfg)


def on_position(c, d):
    publish(c, "device_tracker", d, "tracker", {
        "name": "Location", "source_type": "gps",
        "json_attributes_topic": f"solaris/{d['id']}/position"})


def on_health(c, d):
    topic = f"solaris/{d['id']}/health"
    if d.get("kind") == "an":
        publish(c, "binary_sensor", d, "lte", {
            "name": "LTE connected", "state_topic": topic, "device_class": "connectivity",
            "value_template": "{{ 'ON' if value_json.lte else 'OFF' }}"})
    publish(c, "binary_sensor", d, "up", {
        "name": "Online", "state_topic": topic, "device_class": "connectivity",
        "value_template": "{{ 'ON' if value_json.up else 'OFF' }}"})
    publish(c, "sensor", d, "state", {
        "name": "Mesh state", "state_topic": topic, "device_class": "enum",
        "options": ["ok", "buffering", "duty", "isolated", "warn", "down"],
        "value_template": "{{ value_json.state }}"})
    for key, name, unit in (("queue", "Queue", "frames"), ("duty_915", "Duty cycle 915", "%"),
                            ("duty_433", "Duty cycle 433", "%"), ("battery", "Battery", "%")):
        if key in d:
            cfg = {"name": name, "state_topic": topic, "unit_of_measurement": unit,
                   "state_class": "measurement", "value_template": f"{{{{ value_json.{key} }}}}"}
            if key == "battery":
                cfg["device_class"] = "battery"
            publish(c, "sensor", d, key, cfg)


def on_message(c, _u, msg):
    try:
        d = json.loads(msg.payload)
    except ValueError:
        return
    if "id" not in d:
        return
    kind = msg.topic.rsplit("/", 1)[-1]
    {"state": on_state, "position": on_position, "health": on_health}.get(kind, lambda *_: None)(c, d)


def on_connect(c, *_):
    c.publish(AVAIL, "online", retain=True)
    for t in ("solaris/+/state", "solaris/+/position", "solaris/+/health"):
        c.subscribe(t, qos=1)


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="solaris-discovery")
if os.getenv("MQTT_USER"):
    client.username_pw_set(os.getenv("MQTT_USER"), os.getenv("MQTT_PASS"))
client.will_set(AVAIL, "offline", retain=True)
client.on_connect, client.on_message = on_connect, on_message
client.connect(BROKER, int(os.getenv("MQTT_PORT", "1883")))
client.loop_forever()
```

> The network-wide `solaris/network/stats` entities are few and don't change, so they are configured in YAML (section 6) instead of by the script.

---

## 6. Manual YAML (network KPIs and alert event)

`configuration.yaml`, or `packages/solaris.yaml` if you use packages:

```yaml
mqtt:
  sensor:
    - name: "Solaris sensors reporting"
      unique_id: solaris_net_sensors_reporting
      state_topic: solaris/network/stats
      value_template: "{{ value_json.sensors_reporting }}"
      json_attributes_topic: solaris/network/stats
      icon: mdi:access-point-network
    - name: "Solaris delivered to HQ"
      unique_id: solaris_net_delivered_pct
      state_topic: solaris/network/stats
      value_template: "{{ value_json.delivered_pct }}"
      unit_of_measurement: "%"
      state_class: measurement
    - name: "Solaris latency p50"
      unique_id: solaris_net_latency_p50
      state_topic: solaris/network/stats
      value_template: "{{ value_json.latency_p50_s }}"
      device_class: duration
      unit_of_measurement: s
    - name: "Solaris latency p95"
      unique_id: solaris_net_latency_p95
      state_topic: solaris/network/stats
      value_template: "{{ value_json.latency_p95_s }}"
      device_class: duration
      unit_of_measurement: s
    - name: "Solaris store & forward"
      unique_id: solaris_net_store_forward
      state_topic: solaris/network/stats
      value_template: "{{ value_json.store_forward }}"
      state_class: measurement
    - name: "Solaris peak duty cycle"
      unique_id: solaris_net_peak_duty
      state_topic: solaris/network/stats
      value_template: "{{ value_json.peak_duty_pct }}"
      unit_of_measurement: "%"

  event:
    - name: "Solaris alerts"
      unique_id: solaris_net_alerts
      state_topic: solaris/+/alert
      event_types: [soil_moisture_low, body_temp_high, tank_low, battery_low, generic]
      value_template: >
        {{ {'event_type': value_json.code if value_json.code in
              ['soil_moisture_low','body_temp_high','tank_low','battery_low'] else 'generic',
            'device': value_json.id, 'message': value_json.message,
            'value': value_json.value} | tojson }}

template:
  - binary_sensor:
      - name: "Solaris network healthy"
        unique_id: solaris_net_healthy
        device_class: problem
        state: >
          {{ states('sensor.solaris_delivered_to_hq') | float(0) < 95
             or is_state('binary_sensor.solaris_an_1_lte_connected', 'off') }}
```

> Note that `device_class: problem` makes **on = a problem**, so the "healthy" sensor reads *Problem* when delivery falls below 95 % or the AN-1 LTE link drops. Add one line per AN.

> If your HA version rejects a wildcard `state_topic` on the event entity, have the decoder also publish every alert to `solaris/alerts` and use that topic instead.

---

## 7. Automations

```yaml
automation:
  - alias: "Solaris – irrigation needed"
    triggers:
      - trigger: numeric_state
        entity_id:
          - sensor.solaris_sm_1_soil_moisture
          - sensor.solaris_sm_2_soil_moisture
          - sensor.solaris_sm_3_soil_moisture
        below: 16
        for: "00:10:00"
    actions:
      - action: notify.mobile_app_ron_phone
        data:
          title: "Irrigation needed"
          message: >
            {{ trigger.to_state.attributes.friendly_name }} is at {{ trigger.to_state.state }} %.

  - alias: "Solaris – Advanced Node lost LTE"
    triggers:
      - trigger: state
        entity_id: binary_sensor.solaris_an_1_lte_connected
        to: "off"
        for: "00:10:00"          # matches the 600 s failover delay at the AN
    actions:
      - action: persistent_notification.create
        data:
          title: "AN-1 LTE down"
          message: "AN-1 is failing over to a peer AN over 433 MHz. Check the modem and SIM."

  - alias: "Solaris – sensor went silent"
    triggers:
      - trigger: state
        entity_id:
          - sensor.solaris_sm_1_soil_moisture
          - sensor.solaris_wx_1_air_temperature
        to: unavailable
        for: "00:05:00"
    actions:
      - action: notify.mobile_app_ron_phone
        data:
          message: "{{ trigger.to_state.attributes.friendly_name }} hasn't reported for 45 min."

  - alias: "Solaris – low battery"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.solaris_sm_1_battery
        below: 20
    actions:
      - action: notify.mobile_app_ron_phone
        data:
          message: "{{ trigger.to_state.attributes.friendly_name }} battery at {{ trigger.to_state.state }} %."

  - alias: "Solaris – collar fever"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.solaris_cow_1_body_temperature
        above: 39.5
        for: "00:20:00"
    actions:
      - action: notify.mobile_app_ron_phone
        data:
          message: "COW-1 body temperature {{ trigger.to_state.state }} °C."

  - alias: "Solaris – relay alert"
    triggers:
      - trigger: state
        entity_id: event.solaris_alerts
    actions:
      - action: notify.mobile_app_ron_phone
        data:
          title: "Field alert · {{ trigger.to_state.attributes.device }}"
          message: "{{ trigger.to_state.attributes.message }}"
```

> Swap the example entity IDs for your real ones. A **label** such as `solaris_soil` on all soil sensors lets the UI automation editor target the whole group.

---

## 8. Dashboard

Create it under **Settings → Dashboards → Add dashboard → New dashboard from scratch**, then open the raw configuration editor and paste the YAML below. It uses only built-in cards. Optional custom cards are listed in 8.2.

### 8.1 Dashboard YAML

```yaml
title: Solaris Net
views:
  # ───────────────────────── Overview ─────────────────────────
  - title: Overview
    path: overview
    icon: mdi:access-point-network
    type: sections
    max_columns: 3
    sections:
      - type: grid
        cards:
          - type: heading
            heading: Network health
          - type: tile
            entity: binary_sensor.solaris_network_healthy
          - type: tile
            entity: sensor.solaris_sensors_reporting
          - type: gauge
            entity: sensor.solaris_delivered_to_hq
            min: 80
            max: 100
            severity: { green: 97, yellow: 90, red: 0 }
          - type: tile
            entity: sensor.solaris_latency_p50
          - type: tile
            entity: sensor.solaris_latency_p95
          - type: tile
            entity: sensor.solaris_store_forward
          - type: tile
            entity: sensor.solaris_peak_duty_cycle

      - type: grid
        cards:
          - type: heading
            heading: Backbone
          - type: tile
            entity: binary_sensor.solaris_an_1_lte_connected
          - type: tile
            entity: sensor.solaris_an_1_mesh_state
          - type: tile
            entity: sensor.solaris_an_1_queue
          - type: tile
            entity: binary_sensor.solaris_an_2_lte_connected
          - type: tile
            entity: sensor.solaris_an_2_mesh_state
          - type: tile
            entity: sensor.solaris_an_2_queue
          - type: tile
            entity: binary_sensor.solaris_r_1_online
          - type: tile
            entity: sensor.solaris_r_1_mesh_state

      - type: grid
        column_span: 3
        cards:
          - type: heading
            heading: Field map
          - type: map
            default_zoom: 14
            hours_to_show: 6          # trails for mobile devices
            theme_mode: auto
            entities:
              - device_tracker.solaris_trk_1_location
              - device_tracker.solaris_atv_1_location
              - device_tracker.solaris_cow_1_location
              - sensor.solaris_sm_1_soil_moisture
              - sensor.solaris_sm_2_soil_moisture
              - sensor.solaris_wx_1_air_temperature
              - sensor.solaris_wl_1_tank_level
            grid_options: { columns: full, rows: 8 }

  # ───────────────────────── Fields ─────────────────────────
  - title: Fields
    path: fields
    icon: mdi:sprout
    type: sections
    sections:
      - type: grid
        cards:
          - type: heading
            heading: Soil moisture
          - type: history-graph
            hours_to_show: 48
            entities:
              - sensor.solaris_sm_1_soil_moisture
              - sensor.solaris_sm_2_soil_moisture
              - sensor.solaris_sm_3_soil_moisture
          - type: conditional
            conditions:
              - condition: numeric_state
                entity: sensor.solaris_sm_1_soil_moisture
                below: 16
            card:
              type: markdown
              content: "⚠️ **SM-1 below 16 %** – irrigation needed."

      - type: grid
        cards:
          - type: heading
            heading: Weather
          - type: tile
            entity: sensor.solaris_wx_1_air_temperature
          - type: tile
            entity: sensor.solaris_wx_1_humidity
          - type: tile
            entity: sensor.solaris_wx_1_pressure
          - type: tile
            entity: sensor.solaris_wx_1_light
          - type: statistics-graph
            chart_type: line
            period: hour
            days_to_show: 7
            stat_types: [mean, min, max]
            entities:
              - sensor.solaris_wx_1_air_temperature

      - type: grid
        cards:
          - type: heading
            heading: Crop protection
          - type: tile
            entity: sensor.solaris_lw_1_leaf_wetness
          - type: tile
            entity: sensor.solaris_tr_1_trap_count
          - type: statistics-graph
            chart_type: bar
            period: day
            stat_types: [change]
            days_to_show: 14
            entities:
              - sensor.solaris_tr_1_trap_count

      - type: grid
        cards:
          - type: heading
            heading: Water
          - type: gauge
            entity: sensor.solaris_wl_1_tank_level
            min: 0
            max: 200
            severity: { green: 80, yellow: 40, red: 0 }
          - type: history-graph
            hours_to_show: 72
            entities:
              - sensor.solaris_wl_1_tank_level

  # ───────────────────────── Livestock & vehicles ─────────────────────────
  - title: Livestock
    path: livestock
    icon: mdi:cow
    type: sections
    sections:
      - type: grid
        cards:
          - type: heading
            heading: Herd
          - type: entities
            entities:
              - sensor.solaris_cow_1_body_temperature
              - sensor.solaris_cow_1_activity
              - sensor.solaris_cow_2_body_temperature
              - sensor.solaris_cow_2_activity
          - type: history-graph
            hours_to_show: 24
            entities:
              - sensor.solaris_cow_1_activity
              - sensor.solaris_cow_2_activity
      - type: grid
        cards:
          - type: heading
            heading: Vehicles
          - type: tile
            entity: sensor.solaris_trk_1_speed
          - type: tile
            entity: sensor.solaris_atv_1_speed
          - type: map
            hours_to_show: 12
            entities:
              - device_tracker.solaris_trk_1_location
              - device_tracker.solaris_atv_1_location

  # ───────────────────────── Devices (diagnostics) ─────────────────────────
  - title: Devices
    path: devices
    icon: mdi:radio-tower
    type: sections
    sections:
      - type: grid
        column_span: 3
        cards:
          - type: heading
            heading: Needs attention
          - type: entity-filter
            state_filter:
              - unavailable
              - buffering
              - isolated
              - duty
              - down
              - "off"
            entities:
              - sensor.solaris_an_1_mesh_state
              - sensor.solaris_an_2_mesh_state
              - sensor.solaris_r_1_mesh_state
              - binary_sensor.solaris_an_1_lte_connected
              - binary_sensor.solaris_an_2_lte_connected
              - sensor.solaris_sm_1_soil_moisture
              - sensor.solaris_sm_2_soil_moisture
              - sensor.solaris_wx_1_air_temperature
            card:
              type: entities
              title: Devices needing attention
            show_empty: false
          - type: entities
            title: Signal & battery
            entities:
              - sensor.solaris_sm_1_signal
              - sensor.solaris_sm_1_battery
              - sensor.solaris_sm_1_hops
              - sensor.solaris_sm_1_latency
              - sensor.solaris_sm_1_last_report
          - type: logbook
            title: Alerts
            hours_to_show: 48
            target:
              entity_id: event.solaris_alerts
```

### 8.2 Optional custom cards (via HACS)

| Card | Use |
|---|---|
| `auto-entities` | Build "Needs attention" and the per-kind lists from wildcards such as `sensor.solaris_sm_*_soil_moisture`, so new devices appear without editing YAML. |
| `apexcharts-card` | Plot soil moisture with a 16 % threshold line, and duty cycle against the 1 % / 10 % limits. |
| `mushroom` | Compact chips for AN status across the top of the view. |
| `ha-map-card` / Picture Elements | Draw field polygons or a farm satellite image under the device markers. |

Example `auto-entities` "Needs attention" card:

```yaml
type: custom:auto-entities
card: { type: entities, title: Needs attention }
show_empty: false
filter:
  include:
    - entity_id: "sensor.solaris_*_mesh_state"
      not: { state: ok }
    - entity_id: "binary_sensor.solaris_*_lte_connected"
      state: "off"
    - entity_id: "sensor.solaris_*"
      state: unavailable
    - entity_id: "sensor.solaris_*_battery"
      state: "< 20"
```

---

## 9. Testing without the field network

Publish fake frames from any machine that has `mosquitto-clients`:

```bash
H=localhost
mosquitto_pub -h $H -t solaris/bridge/status -r -m online

mosquitto_pub -h $H -t solaris/SM-3/state -r -m '{
  "id":"SM-3","kind":"soil","ts":"2026-11-24T07:15:02Z",
  "sensors":{"soil_moisture":15.2,"soil_temp":19.4,"air_temp":23.8,"rh":51},
  "battery":82.5,"rssi":-101,"path":["SM-3","R-2","AN-1","HQ"],"hops":2,
  "latency_s":34,"buffered":false,"failover":false,"lat":31.5412,"lon":34.6008}'

mosquitto_pub -h $H -t solaris/AN-1/health -r -m '{
  "id":"AN-1","kind":"an","ts":"2026-11-24T07:15:00Z","up":true,"lte":false,
  "lte_down_since":"2026-11-24T07:02:00Z","queue":14,"duty_915":0.3,"duty_433":2.4,
  "battery":91,"state":"buffering"}'

mosquitto_pub -h $H -t solaris/COW-4/position -r -m '{
  "id":"COW-4","ts":"2026-11-24T07:12:40Z","latitude":31.5391,"longitude":34.5987,"gps_accuracy":10}'

mosquitto_pub -h $H -t solaris/SM-3/alert -m '{
  "id":"SM-3","ts":"2026-11-24T07:15:02Z","code":"soil_moisture_low",
  "message":"Soil moisture below 16%","value":15.2}'
```

The Mesh Field Console can also serve as a load generator. Add a small export hook in its `ingest()` function that posts each delivered frame as the `state` JSON above to a WebSocket→MQTT bridge, and HA will show the simulated farm live, including the *Cut AN-1 cellular* and *Storm −6 dB* fault scenarios.

To remove everything and start over, clear the retained configs:

```bash
mosquitto_sub -h $H -t 'homeassistant/+/+/config' -v --retained-only -W 2 \
 | awk '/solaris_/ {print $1}' | xargs -I{} mosquitto_pub -h $H -t {} -r -n
```

---

## 10. Integration checklist

- [ ] Decoder publishes `state`, `position`, `alert` and `health` JSON in the shapes from section 3
- [ ] `ts` is the reading time, not the arrival time, so store-and-forward frames don't create false gaps
- [ ] MQTT integration installed in HA and connected (directly or through the bridge)
- [ ] `solaris_discovery.py` running, with devices showing up under **Settings → Devices → MQTT**
- [ ] `expire_after` set to 3 × the report interval for each kind
- [ ] Network KPI sensors and the alert event added (section 6)
- [ ] Automations point at real entity IDs, and the notify target exists
- [ ] Dashboard pasted and entity IDs adjusted
- [ ] Fault test: cut AN-1 LTE and check that the alert fires after 10 min and the failover count rises
- [ ] Retention: `recorder` keeps raw history for about 10 days, and long-term statistics cover trends

---

*Note: readings in the Mesh Field Console are simulated. Field values, thresholds (16 % soil moisture, 39.5 °C body temperature) and intervals should be confirmed against the real hardware before deployment.*
