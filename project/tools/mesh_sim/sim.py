"""mesh_sim - the radio side of Solaris Net, simulated (Jira SCRUM-29).

    python tools/mesh_sim/sim.py tools/mesh_sim/scenario.example.json --out sim-sink.jsonl
    python gateway/publish.py --sink-log sim-sink.jsonl --dry-run        # the real Gateway on it
    python tools/kpi/link_report.py sim-sink.jsonl                       # the real KPI tool on it

What it simulates, on a map:
- BLE tags that wander around; every sensor node hears the tags within BLE range on each wake-up.
- Sensor nodes that wake up on the Edge schedule and send LOCATION, TAG_REPORT (split at the
  frame limit), BATTERY_STATUS and a DEVICE_STATUS at boot. The frames are real: built and checked
  with the binary-protocol codec (tools/solaris_proto), with the node's own epoch and seq.
- The LoRa link: log-distance path loss with shadowing, the receiver's noise floor and the SNR
  each spreading factor needs. Relays repeat a flood once, up to ttl_hops, as MeshCore does;
  the Gateway keeps the first copy and its hop count.

What it writes is exactly what the Gateway board prints over USB (one `rx` JSON line per frame
it accepts), so the Gateway software, MQTT, the ingestor, Home Assistant and the KPI tools run on
it unchanged. A second file (--truth) has the true node and tag positions, to score tag placement.

Not simulated: collisions between frames, ACK retries, and the Gateway -> HQ links (cellular,
satellite), which belong to the Gateway's own simulation.
"""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import random
import sys
from dataclasses import dataclass, field

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from solaris_proto.frame import MAX_TAG_RECORDS, decode, encode  # noqa: E402

M_PER_DEG_LAT = 111_320.0
REQUIRED_SNR_DB = {7: -7.5, 8: -10.0, 9: -12.5, 10: -15.0, 11: -17.5, 12: -20.0}  # LoRa demodulation floor


# ---- scenario -----------------------------------------------------------------------------

@dataclass
class Radio:
    freq_mhz: float = 433.875
    bw_khz: float = 62.5
    sf: int = 8
    tx_dbm: float = 10.0
    antenna_gain_dbi: float = 0.0     # per side
    path_loss_exponent: float = 3.6   # ground-level antennas, buildings and trees; calibrate from the field test
    shadowing_db: float = 7.0         # random fading per transmission (standard deviation)
    noise_figure_db: float = 6.0
    margin_softness_db: float = 1.0   # 0 = hard threshold (tests)
    ttl_hops: int = 6


@dataclass
class Ble:
    rssi_at_1m: float = -59.0
    path_loss_exponent: float = 2.0
    shadowing_db: float = 4.0
    min_rssi: float = -95.0           # a scan hears the tag at or above this
    scan_s: int = 5


@dataclass
class Site:
    name: str
    x: float                          # metres east of the origin
    y: float                          # metres north of the origin
    kind: str = "node"                # node | relay | gateway


@dataclass
class Tag:
    tag_id: int
    x: float
    y: float
    speed: float                      # m/s while walking
    home: int = 0                     # index of the sensor node it stays near
    target: tuple = (0.0, 0.0)


@dataclass
class Scenario:
    origin_lat: float
    origin_lon: float
    start_unix: int
    duration_s: int
    interval_s: int
    battery_every: int
    max_tags_per_frame: int
    radio: Radio
    ble: Ble
    sites: list
    tags: list
    near_m: float                     # tags wander within this distance of their node
    moves_per_hour: float             # how often a tag walks over to another node (spec 004 US2)
    seed: int = 1


def load_scenario(path: str, overrides: list[str] = ()) -> Scenario:
    """Read a scenario file. overrides: "radio.freq_mhz=918.5"-style changes, applied first."""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    for item in overrides:
        key, _, value = item.partition("=")
        *parents, leaf = key.split(".")
        node = d
        for k in parents:
            node = node.setdefault(k, {})
        try:
            node[leaf] = json.loads(value)
        except json.JSONDecodeError:
            node[leaf] = value
    return scenario_from_dict(d)


def scenario_from_dict(d: dict) -> Scenario:
    rnd = random.Random(d.get("seed", 1))
    sites = [Site(**s) for s in d["sites"]]
    homes = [s for s in sites if s.kind == "node"]
    t = d["tags"]
    near = float(t.get("near_m", 40))
    tags = []
    for i in range(int(t["count"])):
        home = i % len(homes)  # spread evenly over the nodes, as the field test places them
        x, y = near_point(homes[home], near, rnd)
        tags.append(Tag(int(t.get("first_id", "7a900000"), 16) + i, x, y, float(t.get("speed_mps", 0.4)),
                        home, near_point(homes[home], near, rnd)))
    return Scenario(origin_lat=d["origin"]["lat"], origin_lon=d["origin"]["lon"],
                    start_unix=int(d.get("start_unix", 1795600000)), duration_s=int(d["duration_s"]),
                    interval_s=int(d["interval_s"]), battery_every=int(d.get("battery_every", 4)),
                    max_tags_per_frame=int(d.get("max_tags_per_frame", MAX_TAG_RECORDS)),
                    radio=Radio(**d.get("radio", {})), ble=Ble(**d.get("ble", {})), sites=sites, tags=tags,
                    near_m=near, moves_per_hour=float(t.get("moves_per_hour", 1.0)), seed=int(d.get("seed", 1)))


def near_point(site, radius: float, rnd: random.Random) -> tuple[float, float]:
    angle, r = rnd.uniform(0, 2 * math.pi), radius * math.sqrt(rnd.random())
    return site.x + r * math.cos(angle), site.y + r * math.sin(angle)


# ---- physics ------------------------------------------------------------------------------

def free_space_loss_1m_db(freq_mhz: float) -> float:
    wavelength = 299.792458 / freq_mhz
    return 20 * math.log10(4 * math.pi / wavelength)


def mean_rx_dbm(radio: Radio, distance_m: float) -> float:
    d = max(distance_m, 1.0)
    loss = free_space_loss_1m_db(radio.freq_mhz) + 10 * radio.path_loss_exponent * math.log10(d)
    return radio.tx_dbm + 2 * radio.antenna_gain_dbi - loss


def noise_floor_dbm(radio: Radio) -> float:
    return -174 + 10 * math.log10(radio.bw_khz * 1000) + radio.noise_figure_db


def link(radio: Radio, distance_m: float, rnd: random.Random) -> tuple[bool, float, float]:
    """One transmission over one link: (received?, RSSI dBm, SNR dB)."""
    rssi = mean_rx_dbm(radio, distance_m) + (rnd.gauss(0, radio.shadowing_db) if radio.shadowing_db else 0.0)
    snr = rssi - noise_floor_dbm(radio)
    margin = snr - REQUIRED_SNR_DB[radio.sf]
    if radio.margin_softness_db <= 0:
        ok = margin >= 0
    else:
        ok = rnd.random() < 1 / (1 + math.exp(-margin / radio.margin_softness_db))
    return ok, round(rssi, 1), round(min(snr, 13.0), 2)  # SX1262 SNR readings top out near +13 dB


def ble_rssi(ble: Ble, distance_m: float, rnd: random.Random) -> float:
    d = max(distance_m, 0.5)
    noise = rnd.gauss(0, ble.shadowing_db) if ble.shadowing_db else 0.0
    return ble.rssi_at_1m - 10 * ble.path_loss_exponent * math.log10(d) + noise


def airtime_ms(frame_len: int, hops: int, radio: Radio) -> float:
    """LoRa time on air of the MeshCore packet carrying this frame (32-symbol preamble at SF <= 8)."""
    payload = 2 + hops + 1 + 2 + 16 * math.ceil((3 + frame_len) / 16)
    tsym = (2 ** radio.sf) / (radio.bw_khz * 1000) * 1000
    preamble = 32 if radio.sf <= 8 else 16
    de = 1 if tsym >= 16 else 0
    n = 8 + max(math.ceil((8 * payload - 4 * radio.sf + 44) / (4 * (radio.sf - 2 * de))) * 5, 0)
    return (preamble + 4.25) * tsym + n * tsym


def flood(src: Site, sites: list, radio: Radio, rnd: random.Random) -> tuple[Site | None, int, float, float]:
    """MeshCore flood from src: every relay that hears it repeats it once, up to ttl_hops.
    Returns the Gateway that got the first copy, the relays on that copy's path, and its RSSI/SNR."""
    relays = [s for s in sites if s.kind == "relay"]
    gateways = [s for s in sites if s.kind == "gateway"]
    frontier, heard, hops = [src], {src.name}, 0
    while frontier and hops <= radio.ttl_hops:
        for tx in frontier:  # the Gateway closest in hops wins; within a hop, the first link that works
            for gw in gateways:
                ok, rssi, snr = link(radio, dist(tx, gw), rnd)
                if ok:
                    return gw, hops, rssi, snr
        if hops == radio.ttl_hops:
            break
        nxt = []
        for tx in frontier:
            for r in relays:
                if r.name not in heard and link(radio, dist(tx, r), rnd)[0]:
                    heard.add(r.name)
                    nxt.append(r)
        frontier, hops = nxt, hops + 1
    return None, 0, 0.0, 0.0


def dist(a, b) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


# ---- simulation ---------------------------------------------------------------------------

@dataclass
class NodeState:
    site: Site
    device_id: int
    epoch: int = 1
    seq: int = 0
    msg_id: int = 0
    battery_mv: int = 4100
    sent: int = 0
    delivered: int = 0
    hops: dict = field(default_factory=dict)


def to_lat_lon(sc: Scenario, x: float, y: float) -> tuple[int, int]:
    lat = sc.origin_lat + y / M_PER_DEG_LAT
    lon = sc.origin_lon + x / (M_PER_DEG_LAT * math.cos(math.radians(sc.origin_lat)))
    return round(lat * 1e7), round(lon * 1e7)


def move_tags(sc: Scenario, dt: float, rnd: random.Random) -> None:
    """Tags wander near their node (random waypoint). Now and then one walks over to another
    node's area and stays there, the case of spec 004 US2."""
    homes = [s for s in sc.sites if s.kind == "node"]
    move_p = sc.moves_per_hour * dt / 3600
    for t in sc.tags:
        if len(homes) > 1 and rnd.random() < move_p:
            t.home = rnd.choice([i for i in range(len(homes)) if i != t.home])
            t.target = near_point(homes[t.home], sc.near_m, rnd)
        tx, ty = t.target
        step = t.speed * dt
        d = math.hypot(tx - t.x, ty - t.y)
        if d <= step:
            t.x, t.y = tx, ty
            t.target = near_point(homes[t.home], sc.near_m, rnd)
        else:
            t.x += (tx - t.x) * step / d
            t.y += (ty - t.y) * step / d


def run(sc: Scenario, sink_out, truth_out=None) -> list[NodeState]:
    rnd = random.Random(sc.seed)
    nodes = [NodeState(s, 0x5E000000 + i, msg_id=rnd.randrange(65536))
             for i, s in enumerate(x for x in sc.sites if x.kind == "node")]
    wakes = sc.duration_s // sc.interval_s
    for w in range(wakes):
        t_wake = w * sc.interval_s
        move_tags(sc, sc.interval_s if w else 0, rnd)
        for k, n in enumerate(nodes):
            t = t_wake + 3 * k + rnd.uniform(0, 2)  # nodes spread out a little within a cycle
            lat_e7, lon_e7 = to_lat_lon(sc, n.site.x, n.site.y)
            heard = []
            for tag in sc.tags:
                r = ble_rssi(sc.ble, dist(n.site, tag), rnd)
                if r >= sc.ble.min_rssi:
                    heard.append({"tag_id": f"{tag.tag_id:08x}", "rssi": max(-127, min(0, round(r))),
                                  "age_s": rnd.randint(0, sc.ble.scan_s)})
            heard.sort(key=lambda h: h["rssi"], reverse=True)
            if truth_out is not None:
                truth_out.write(json.dumps({"t": round(t, 1), "node": f"{n.device_id:08x}", "lat_e7": lat_e7,
                                            "lon_e7": lon_e7, "tags_true": [
                                                {"tag_id": f"{tag.tag_id:08x}", "lat_e7": to_lat_lon(sc, tag.x, tag.y)[0],
                                                 "lon_e7": to_lat_lon(sc, tag.x, tag.y)[1]} for tag in sc.tags],
                                            "heard": [h["tag_id"] for h in heard]}) + "\n")
            frames = []
            if w == 0:
                frames.append(("DEVICE_STATUS", {"reset_reason": 1, "uptime_s": 3, "free_heap": 180000, "state": 0}))
            frames.append(("LOCATION", {"lat_e7": lat_e7, "lon_e7": lon_e7, "alt_m": 640, "satellites": 8,
                                        "fix_age_s": rnd.randint(0, 3)}))
            for i in range(0, max(len(heard), 1), sc.max_tags_per_frame):
                frames.append(("TAG_REPORT", {"lat_e7": lat_e7, "lon_e7": lon_e7, "fix_age_s": 1,
                                              "tags": heard[i:i + sc.max_tags_per_frame]}))
            if w % sc.battery_every == 0:
                n.battery_mv -= rnd.choice((0, 1, 2))
                frames.append(("BATTERY_STATUS", {"pct": max(0, min(100, (n.battery_mv - 3300) * 100 // 900)),
                                                  "charging": 0, "solar_mv": 0}))
            for kind, body in frames:
                ts = sc.start_unix + int(t)
                frame = {"type": kind, "device_id": f"{n.device_id:08x}", "msg_id": n.msg_id & 0xFFFF,
                         "epoch": n.epoch, "seq": n.seq, "timestamp": ts, "battery_mv": n.battery_mv,
                         "fw_ver": "0.3.0", "body": body}
                wire = encode(frame)  # the real codec: refuses anything the contract forbids
                n.seq += 1
                n.msg_id += 1
                n.sent += 1
                gw, hops, rssi, snr = flood(n.site, sc.sites, sc.radio, rnd)
                t += airtime_ms(len(wire), 0, sc.radio) / 1000 + rnd.uniform(0, 2)
                if gw is None:
                    continue
                n.delivered += 1
                n.hops[hops] = n.hops.get(hops, 0) + 1
                rx_t = t + hops * (airtime_ms(len(wire), hops, sc.radio) / 1000 + rnd.uniform(0, 0.8))
                sink_out.write(json.dumps({"event": "rx", "rssi": rssi, "snr": snr, "hops": hops,
                                           "rx_ms": int(rx_t * 1000), "rx_unix": sc.start_unix + int(rx_t),
                                           "frame": decode(wire)}) + "\n")
    return nodes


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Simulate the radio side of Solaris Net (SCRUM-29).")
    ap.add_argument("scenario", help="scenario JSON (see scenario.example.json)")
    ap.add_argument("--out", default="sim-sink.jsonl", help="Gateway board USB lines (default sim-sink.jsonl)")
    ap.add_argument("--truth", help="also write the true node and tag positions here")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="change one scenario value, e.g. --set radio.freq_mhz=918.5 (repeatable)")
    args = ap.parse_args(argv)
    sc = load_scenario(args.scenario, args.set)
    with open(args.out, "w", encoding="utf-8") as sink:
        truth = open(args.truth, "w", encoding="utf-8") if args.truth else None
        try:
            nodes = run(sc, sink, truth)
        finally:
            if truth:
                truth.close()
    print(f"{sc.duration_s // sc.interval_s} wake-ups, {len(nodes)} nodes, {len(sc.tags)} tags -> {args.out}")
    for n in nodes:
        hops = ", ".join(f"{h} hop{'s' if h != 1 else ''}: {c}" for h, c in sorted(n.hops.items())) or "none"
        pct = 100 * n.delivered / n.sent if n.sent else 0
        d = min(dist(n.site, g) for g in sc.sites if g.kind == "gateway")
        print(f"  {n.site.name} ({n.device_id:08x}, {d:.0f} m from the Gateway): {n.delivered}/{n.sent} frames "
              f"delivered ({pct:.0f} %), {hops}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
