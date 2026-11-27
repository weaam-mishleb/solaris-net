"""Put simulated nodes and BLE tags on the Home Assistant map (and optionally walk one around).

Each node gets a contract `location` message (plus `battery` and `heartbeat`, so its HA device
page is complete). HA turns every location into a pin: sidebar -> Map, entity
`device_tracker.solaris_<id>_location`. The data service stores the same points in
`telemetry_records` (lat/lon columns).

With --tags, it also plays the Gateway for the field test (spec 004, contract section 3.5): each
node "hears" some tags and reports them in one TAG_REPORT-like frame, published as one
`solaris/tags/<tag_id>/location` message per tag, all with that frame's seq_num. HA draws each tag
as a circle (`device_tracker.tag_<tag_id>`); the data service stores every message in
`tag_sightings` (`python -m ingestor.report tags`). --walk-tag moves one tag from map-01 to map-02;
its `heard_by` switches at the midpoint. Like the real Gateway, it publishes a tag only with a newer
timestamp than the last one it published for that tag. Tag topics are in the default
broker ACL since the tags contract (#24) was merged.

Examples (from project/, stack up):
    .venv/Scripts/python simulator/map_demo.py                  # 6 nodes around Ariel
    .venv/Scripts/python simulator/map_demo.py --nodes 10 --spread 800
    .venv/Scripts/python simulator/map_demo.py --walk 60        # then move map-01 for 60 steps
    .venv/Scripts/python simulator/map_demo.py --nodes 3 --tags 20           # field test: 3 nodes, 20 tags
    .venv/Scripts/python simulator/map_demo.py --nodes 3 --tags 20 --walk-tag 20
    .venv/Scripts/python simulator/map_demo.py --nodes 3 --sensors 20 --interval 30  # edge_demo readings (contract 3.6)
    .venv/Scripts/python simulator/map_demo.py --clear          # remove the pins' retained topics

Every message passes the shared contract validator first (constitution II). Credentials:
SOLARIS_MQTT_USER / SOLARIS_MQTT_PASSWORD from the environment, else docker/.mqtt-credentials.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

PROJECT = Path(__file__).resolve().parent.parent
SIM_DIR = Path(__file__).resolve().parent
for _p in (PROJECT / "contracts", SIM_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from publish_fixture import EPOCH_SPAN, next_boot_epochs, save_epochs  # noqa: E402
from validate_examples import TAG_TOPIC_TEMPLATE, TOPIC_TEMPLATE, load_schema, validate_message  # noqa: E402

DEFAULT_LAT, DEFAULT_LON = 32.1054, 35.1742   # Ariel (same point as test_phase_b_dummy.py)
METERS_PER_DEG_LAT = 111_320.0
TYPES = ("location", "battery", "heartbeat", "sensors")
# The edge_demo build's readings (Edge PR #36, edge/docs/field-demo.md): (sensor_id, name, unit, start, step).
# Names and units: the binary sensor registry (contract section 3.6). sensor_id 26 (tilt) fails: value null.
EDGE_DEMO = [
    (1, "temperature", "°C", 23.4, 0.05), (2, "humidity", "%RH", 48.0, 0.3), (3, "pressure", "hPa", 1009.9, 0.05),
    (4, "altitude", "m", 28.5, 0.4), (10, "voltage", "V", 3.95, 0.002), (11, "voltage", "V", 5.02, 0.005),
    (12, "temperature", "°C", 31.5, 0.1), (13, "temperature", "°C", 41.0, 0.2), (20, "acceleration", "g", 0.01, 0.003),
    (21, "acceleration", "g", -0.004, 0.003), (22, "acceleration", "g", 0.998, 0.002), (23, "angular_rate", "deg/s", 0.3, 0.2),
    (24, "angular_rate", "deg/s", -0.1, 0.2), (25, "angular_rate", "deg/s", 0.0, 0.2), (26, "tilt", "deg", None, 0),
    (27, "temperature", "°C", 29.8, 0.1), (30, "magnetic_field", "µT", 21.4, 0.3), (31, "magnetic_field", "µT", -3.9, 0.3),
    (32, "magnetic_field", "µT", -38.2, 0.3), (33, "heading", "deg", 79.6, 0.5),
]
DEFAULT_TAG_MAJOR = 0xA1B2   # default iBeacon major -> tag_ids a1b20001.. (--tag-major 0 -> 00000001..)
WALKER_MINOR = 0xFFFF        # minor of the tag that walks with --walk-tag


def ibeacon_tag_id(major: int, minor: int) -> str:
    """Derive 8-hex-digit tag_id from iBeacon major/minor: major << 16 | minor (SCRUM-21, edge/docs/field-test.md)."""
    if not (0 <= major <= 0xFFFF and 0 <= minor <= 0xFFFF):
        raise ValueError(f"iBeacon major/minor must be 0..65535, got {major:#x}/{minor:#x}")
    return f"{(major << 16) | minor:08x}"


def credentials() -> tuple[str, str]:
    user, password = os.getenv("SOLARIS_MQTT_USER"), os.getenv("SOLARIS_MQTT_PASSWORD")
    creds = PROJECT / "docker" / ".mqtt-credentials"
    if (not user or not password) and creds.exists():
        values = dict(line.split("=", 1) for line in creds.read_text(encoding="utf-8").splitlines()
                      if "=" in line and not line.lstrip().startswith("#"))
        user = user or values.get("SOLARIS_MQTT_USER", "").strip()
        password = password or values.get("SOLARIS_MQTT_PASSWORD", "").strip()
    if not user or not password:
        sys.exit("publisher credentials missing: set SOLARIS_MQTT_USER/SOLARIS_MQTT_PASSWORD "
                 "or create docker/.mqtt-credentials (docker/README.md)")
    return user, password


def iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def now_iso() -> str:
    return iso(datetime.now(timezone.utc))


def accuracy_from_rssi(rssi: int) -> int:
    """Rough BLE range for the map circle: about 5 m at -55 dBm, up to 60 m when weak."""
    return int(min(60, max(5, 5 * 10 ** ((-55 - rssi) / 25))))


def tag_ids(n: int, major: int = DEFAULT_TAG_MAJOR) -> list[str]:
    return [ibeacon_tag_id(major, i) for i in range(1, n + 1)]


def offset(lat: float, lon: float, north_m: float, east_m: float) -> tuple[float, float]:
    """Move a point by metres (fine for the few kilometres of a field test)."""
    dlat = north_m / METERS_PER_DEG_LAT
    dlon = east_m / (METERS_PER_DEG_LAT * math.cos(math.radians(lat)))
    return round(lat + dlat, 6), round(lon + dlon, 6)


def layout(n: int, lat: float, lon: float, spread_m: float, rng: random.Random) -> list[tuple[float, float]]:
    """Node 1 in the centre (like a gateway-side node), the rest on a jittered ring around it."""
    points = [(lat, lon)]
    for i in range(1, n):
        angle = 2 * math.pi * (i - 1) / max(1, n - 1)
        r = spread_m * rng.uniform(0.6, 1.0)
        points.append(offset(lat, lon, r * math.cos(angle), r * math.sin(angle)))
    return points


class Publisher:
    def __init__(self, client: mqtt.Client, epochs: dict[str, int] | None = None):
        self.client, self.schema = client, load_schema()
        self.epochs: dict[str, int] = dict(epochs or {})
        self.seq: dict[str, int] = {}
        self.tag_last: dict[str, datetime] = {}

    def _take_seq(self, device: str) -> int:
        epoch = self.epochs.setdefault(device, 0)
        s = self.seq.get(device, 0)
        full = epoch * EPOCH_SPAN + s
        s += 1
        if s >= EPOCH_SPAN:
            self.epochs[device] = epoch + 1
            s = 0
        self.seq[device] = s
        return full

    def send(self, device: str, msg_type: str, **fields) -> None:
        seq_num = self._take_seq(device)
        payload = {"device_id": device, "type": msg_type, "timestamp": now_iso(), "seq_num": seq_num, **fields}
        self._publish(TOPIC_TEMPLATE.format(device_id=device, type=msg_type), payload)

    def send_tag_frame(self, node: str, node_pos: tuple[float, float], tags: list[tuple[str, int, int]],
                       timestamp_source: str = "node") -> None:
        """One TAG_REPORT frame of ``node``: per tag (tag_id, rssi, age_s) one message, one shared seq_num.

        Newest sightings are published with retain=True (so the retained message on the broker is
        always the newest sighting, contract section 3.5); an older sighting (e.g. a second node
        that heard the tag earlier) is published with retain=False so the ingestor records all
        sightings without overwriting the retained newest one.
        """
        seq_num = self._take_seq(node)
        now = datetime.now(timezone.utc)
        for tag_id, rssi, age_s in tags:
            heard = now - timedelta(seconds=age_s)
            is_newer = heard > self.tag_last.get(tag_id, datetime.min.replace(tzinfo=timezone.utc))
            if is_newer:
                self.tag_last[tag_id] = heard
            payload = {"tag_id": tag_id, "type": "location", "timestamp": iso(heard),
                       "timestamp_source": timestamp_source,
                       "lat": node_pos[0], "lon": node_pos[1], "accuracy_m": accuracy_from_rssi(rssi),
                       "heard_by": node, "rssi": rssi, "via": [f"tag:{tag_id}", node, "gateway"],
                       "hops": 1, "seq_num": seq_num, "gw_received_at": iso(now)}
            self._publish(TAG_TOPIC_TEMPLATE.format(tag_id=tag_id, type="location"), payload, retain=is_newer)

    def _publish(self, topic: str, payload: dict, retain: bool = True) -> None:
        errors = validate_message(topic, payload, True, self.schema)
        if errors:  # a mock must never send what the contract forbids
            sys.exit(f"refusing to publish invalid message on {topic}: {errors}")
        info = self.client.publish(topic, json.dumps(payload, separators=(",", ":")), qos=1, retain=retain)
        info.wait_for_publish(timeout=10)


def connect(host: str, port: int) -> mqtt.Client:
    user, password = credentials()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311)
    client.username_pw_set(user, password)
    try:
        client.connect(host, port, keepalive=30)
    except OSError as exc:
        sys.exit(f"cannot connect to {host}:{port}: {exc} (is the stack up?)")
    client.loop_start()
    return client


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--nodes", type=int, default=6, help="how many nodes (map-01 .. map-NN, default 6)")
    ap.add_argument("--lat", type=float, default=DEFAULT_LAT, help="centre latitude (default Ariel)")
    ap.add_argument("--lon", type=float, default=DEFAULT_LON, help="centre longitude")
    ap.add_argument("--spread", type=float, default=500, help="ring radius in metres (default 500)")
    ap.add_argument("--walk", type=int, default=0, metavar="STEPS",
                    help="afterwards, move map-01 around the ring for this many steps")
    ap.add_argument("--interval", type=float, default=2, help="seconds between walk steps (default 2)")
    ap.add_argument("--seed", type=int, default=1, help="layout seed (same seed = same map)")
    ap.add_argument("--tags", type=int, default=0, metavar="N",
                    help="also report N BLE tags, spread over the nodes (field test, contract section 3.5)")
    ap.add_argument("--tag-major", type=lambda x: int(x, 0), default=DEFAULT_TAG_MAJOR, metavar="MAJOR",
                    help="iBeacon major (0..65535, hex ok) for tag_id = major<<16|minor (default 0xa1b2; 0 -> 00000001..)")
    ap.add_argument("--walk-tag", type=int, default=0, metavar="STEPS",
                    help="afterwards, walk one tag from map-01 to map-02 in this many steps (needs --nodes >= 2)")
    ap.add_argument("--sensors", type=int, default=0, metavar="ROUNDS",
                    help="also send ROUNDS sensors messages per node, --interval apart: the 20 edge_demo readings "
                         "(contract section 3.6; needs it in the broker ACL, acl.proposed until merged)")
    ap.add_argument("--clear", action="store_true", help="clear the nodes' (and --tags') retained topics instead")
    ap.add_argument("--host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    args = ap.parse_args()
    if not 1 <= args.nodes <= 99:
        ap.error("--nodes must be 1..99")
    if not 0 <= args.tags <= 500:
        ap.error("--tags must be 0..500")
    if not 0 <= args.tag_major <= 0xFFFF:
        ap.error("--tag-major must be 0..65535")
    if args.walk_tag and args.nodes < 2:
        ap.error("--walk-tag needs --nodes >= 2")

    devices = [f"map-{i:02d}" for i in range(1, args.nodes + 1)]
    walker_tag = ibeacon_tag_id(args.tag_major, WALKER_MINOR)
    client = connect(args.host, args.port)
    try:
        if args.clear:
            for d in devices:
                for t in TYPES:  # an empty retained publish clears the topic
                    client.publish(TOPIC_TEMPLATE.format(device_id=d, type=t), b"", qos=1, retain=True) \
                          .wait_for_publish(timeout=10)
            for tag in tag_ids(args.tags, args.tag_major) + ([walker_tag] if args.walk_tag else []):
                client.publish(TAG_TOPIC_TEMPLATE.format(tag_id=tag, type="location"), b"", qos=1, retain=True) \
                      .wait_for_publish(timeout=10)
            if args.tags or args.walk_tag:
                print("cleared tag topics. To delete their HA devices, run script.solaris_remove_tag per tag id.")
            print(f"cleared retained topics of {devices[0]}..{devices[-1]}. To delete the HA devices, run "
                  "script.solaris_remove_node for each id (Developer tools -> Actions).")
            return 0

        rng = random.Random(args.seed)
        pub = Publisher(client, epochs=next_boot_epochs(devices))
        points = layout(args.nodes, args.lat, args.lon, args.spread, rng)
        print(f"{'node':8} {'lat':>10} {'lon':>10}  battery")
        for d, (lat, lon) in zip(devices, points):
            pct = rng.randint(35, 100)
            pub.send(d, "heartbeat", uptime_sec=rng.randint(600, 86_400))
            pub.send(d, "battery", voltage=round(3.3 + 0.8 * pct / 100, 2), percentage=pct)
            pub.send(d, "location", lat=lat, lon=lon)
            print(f"{d:8} {lat:>10} {lon:>10}  {pct:>3} %")
        print("\nOpen http://localhost:8123 -> Map (sidebar). Pins are named 'Solaris map-NN Location'.")

        if args.tags:
            frames: dict[str, list[tuple[str, int, int]]] = {d: [] for d in devices}
            for i, tag in enumerate(tag_ids(args.tags, args.tag_major)):  # round-robin: each node hears some tags
                frames[devices[i % len(devices)]].append((tag, rng.randint(-95, -50), rng.randint(0, 20)))
            for d, pos in zip(devices, points):
                if frames[d]:
                    pub.send_tag_frame(d, pos, frames[d])
            print(f"{args.tags} tags reported ({', '.join(f'{d}: {len(frames[d])}' for d in devices)}). "
                  "Tag circles are named 'Tag <id>'.")

        if args.walk_tag:
            print(f"\nwalking tag {walker_tag} from map-01 to map-02 in {args.walk_tag} steps ...")
            for step in range(args.walk_tag + 1):
                node = devices[0] if step <= args.walk_tag // 2 else devices[1]
                rssi = -55 - int(30 * min(step, args.walk_tag - step) / max(1, args.walk_tag // 2))
                pub.send_tag_frame(node, points[devices.index(node)], [(walker_tag, rssi, 0)])
                print(f"  step {step:3}: heard by {node} at {rssi} dBm", end="\r")
                time.sleep(args.interval)
            print()

        if args.sensors:
            print(f"\nsensors: {args.sensors} round(s) of {len(EDGE_DEMO)} readings per node, every {args.interval:g} s ...")
            values = {d: {sid: start for sid, _, _, start, _ in EDGE_DEMO} for d in devices}
            for rnd in range(args.sensors):
                for d in devices:
                    readings = []
                    for sid, name, unit, start, step in EDGE_DEMO:
                        v = values[d][sid]
                        if v is not None:
                            v = values[d][sid] = v + rng.uniform(-step, step)
                            v = round(v, 3)
                        readings.append({"sensor_id": sid, "name": name, "unit": unit, "value": v})
                    pub.send(d, "sensors", readings=readings)
                print(f"  round {rnd + 1:3} of {args.sensors}", end="\r")
                if rnd + 1 < args.sensors:
                    time.sleep(args.interval)
            print()

        if args.walk:
            print(f"\nwalking map-01 for {args.walk} steps (Ctrl-C to stop) ...")
            radius = args.spread * 0.5
            for step in range(args.walk):
                angle = 2 * math.pi * step / max(args.walk, 24)
                lat, lon = offset(args.lat, args.lon, radius * math.cos(angle), radius * math.sin(angle))
                pub.send("map-01", "location", lat=lat, lon=lon)
                print(f"  step {step + 1:3}: {lat}, {lon}", end="\r")
                time.sleep(args.interval)
            print()
    except KeyboardInterrupt:
        print()
    finally:
        if not args.clear and "pub" in locals():
            save_epochs(pub.epochs)
        client.loop_stop()
        client.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
