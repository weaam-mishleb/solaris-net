"""frame_budget.py - how many bytes and how much airtime the system sends per day (SCRUM-30).

    python tools/kpi/frame_budget.py                       # Edge defaults, 3 nodes, 17 tags each
    python tools/kpi/frame_budget.py --nodes 10 --tags 40 --sf 8 --bw 125 --max-tags-per-frame 12

It answers three questions for the cellular and satellite links:
1. LoRa: bytes, airtime and duty cycle per node per day, from the binary-protocol frame layout and
   MeshCore's packet layout and preamble.
2. Gateway -> HQ: what one day costs if the Gateway forwards the binary frames, or if it sends the
   MQTT v0.1 JSON messages instead.
3. Compression: what zlib saves on those uplinks when a batch of frames goes up together.

Traffic follows the Edge defaults of data-model.md (a wake-up every report_interval_s, SENSOR_DATA
every wake-up, BATTERY_STATUS every heartbeat_every_n wake-ups) plus what the field test adds
(LOCATION and TAG_REPORT every wake-up, spec 004). Frames are built with the real byte layout and
realistic values, so the compression figures are measured, not guessed. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import struct
import sys
import zlib
from dataclasses import dataclass

HEADER = struct.Struct("<BBIHHHIBH3s")  # binary-protocol.md frame header, 22 B
MSG = {"SENSOR_DATA": 0x01, "DEVICE_STATUS": 0x02, "BATTERY_STATUS": 0x03, "HEARTBEAT": 0x04,
       "NETWORK_STATUS": 0x09, "LOCATION": 0x0A, "TAG_REPORT": 0x0B}
PRIORITY = {"HEARTBEAT": 3, "NETWORK_STATUS": 3, "LOCATION": 3}  # others 2
MAX_TAGS_PER_FRAME = 22  # (143 - 11) / 6
RX_ENVELOPE = 7          # rssi i8, snr i8, hops u8, rx_time u32: what the Gateway adds per frame

# MQTT v0.1 JSON as the Gateway publishes it (contract examples with the Gateway's own fields),
# compact separators. The tag message is the example of contract §3.5 (PR #24).
MQTT_JSON = {
    "BATTERY_STATUS": {"device_id": "e190d5d7", "type": "battery", "timestamp": "2026-11-29T10:15:00.000Z",
                       "voltage": 3.71, "percentage": 64, "fw_ver": "0.2.0", "rssi": -71, "snr": 9.5,
                       "gw_received_at": "2026-11-29T10:15:02.400Z", "timestamp_source": "node"},
    "HEARTBEAT": {"device_id": "e190d5d7", "type": "heartbeat", "timestamp": "2026-11-29T10:15:00.000Z",
                  "fw_ver": "0.2.0", "rssi": -71, "snr": 9.5, "gw_received_at": "2026-11-29T10:15:02.400Z",
                  "timestamp_source": "node"},
    "LOCATION": {"device_id": "e190d5d7", "type": "location", "timestamp": "2026-11-29T10:15:00.000Z",
                 "lat": 32.1054, "lon": 35.1742, "fw_ver": "0.2.0", "rssi": -71, "snr": 9.5,
                 "gw_received_at": "2026-11-29T10:15:02.400Z", "timestamp_source": "node"},
    "TAG": {"tag_id": "0000a1b2", "type": "location", "timestamp": "2026-11-29T10:15:03Z", "lat": 32.1054,
            "lon": 35.1742, "accuracy_m": 15, "heard_by": "e190d5d7", "rssi": -71,
            "via": ["tag:0000a1b2", "e190d5d7", "gateway"], "hops": 1, "seq_num": 65610,
            "gw_received_at": "2026-11-29T10:15:09.200Z"},
}
MQTT_TOPIC = {"BATTERY_STATUS": "solaris/nodes/e190d5d7/battery", "HEARTBEAT": "solaris/nodes/e190d5d7/heartbeat",
              "LOCATION": "solaris/nodes/e190d5d7/location", "TAG": "solaris/tags/0000a1b2/location"}


def json_size(kind: str) -> int:
    return len(json.dumps(MQTT_JSON[kind], separators=(",", ":")))


def mqtt_publish_size(kind: str) -> int:
    """PUBLISH packet: fixed header (2), topic length (2) + topic, packet id (2, QoS 1), payload."""
    payload = json_size(kind)
    return 2 + 2 + len(MQTT_TOPIC[kind]) + 2 + payload


# ---- frames -------------------------------------------------------------------------------

def header(kind: str, device_id: int, msg_id: int, epoch: int, seq: int, ts: int, battery_mv: int) -> bytes:
    vf = (1 << 4) | PRIORITY.get(kind, 2)
    return HEADER.pack(vf, MSG[kind], device_id, msg_id & 0xFFFF, epoch, seq & 0xFFFF, ts, 0, battery_mv,
                       bytes([0, 2, 0]))


def body(kind: str, **v) -> bytes:
    if kind == "HEARTBEAT":
        return b""
    if kind == "BATTERY_STATUS":
        return struct.pack("<BBH", v["pct"], 0, 0)
    if kind == "SENSOR_DATA":
        recs = v["records"]
        return bytes([len(recs)]) + b"".join(struct.pack("<BBi", sid, stype, raw) for sid, stype, raw in recs)
    if kind == "DEVICE_STATUS":
        return struct.pack("<BIIB", 1, v["uptime"], 180000, 0)
    if kind == "NETWORK_STATUS":
        return struct.pack("<BbbBHH", 0, -80, 30, 2, 0, 0)
    if kind == "LOCATION":
        return struct.pack("<iihBH", v["lat_e7"], v["lon_e7"], v["alt_m"], 8, v["fix_age_s"])
    if kind == "TAG_REPORT":
        tags = v["tags"]
        return struct.pack("<iiHB", v["lat_e7"], v["lon_e7"], v["fix_age_s"], len(tags)) + b"".join(
            struct.pack("<IbB", tid, rssi, age) for tid, rssi, age in tags)
    raise ValueError(kind)


def frame_size(kind: str, records: int = 3, tags: int = 0) -> int:
    """Bytes of one frame by the contract's layout."""
    sizes = {"HEARTBEAT": 0, "BATTERY_STATUS": 4, "DEVICE_STATUS": 10, "NETWORK_STATUS": 8, "LOCATION": 13}
    if kind == "SENSOR_DATA":
        return HEADER.size + 1 + 6 * records
    if kind == "TAG_REPORT":
        return HEADER.size + 11 + 6 * tags
    return HEADER.size + sizes[kind]


def on_air_bytes(frame_len: int, hops: int = 0) -> int:
    """MeshCore GRP_DATA packet: header + path length, path hashes, channel hash, MAC, then AES-128
    blocks over data-type (2) + length (1) + frame."""
    return 2 + hops + 1 + 2 + 16 * math.ceil((3 + frame_len) / 16)


def airtime_ms(payload_len: int, sf: int, bw_khz: float, cr: int = 1) -> float:
    """LoRa time on air (explicit header, CRC on). MeshCore: 32 preamble symbols at SF <= 8, else 16."""
    tsym = (2 ** sf) / (bw_khz * 1000) * 1000
    preamble = 32 if sf <= 8 else 16
    de = 1 if tsym >= 16 else 0
    n = 8 + max(math.ceil((8 * payload_len - 4 * sf + 28 + 16) / (4 * (sf - 2 * de))) * (cr + 4), 0)
    return (preamble + 4.25) * tsym + n * tsym


# ---- one day of traffic ---------------------------------------------------------------------

@dataclass
class Frame:
    kind: str
    node: int
    t: int          # seconds into the day
    data: bytes
    tags: int = 0   # tag records in a TAG_REPORT


def day_of_frames(nodes: int, interval_s: int, heartbeat_every_n: int, records: int, tags: int,
                  max_tags_per_frame: int, location: bool, seed: int = 1) -> list[Frame]:
    """What the Edge firmware sends in 24 h, per node, with slowly changing realistic values."""
    rnd = random.Random(seed)
    out = []
    for n in range(nodes):
        dev = 0xE1900000 + n
        seq, msg_id = 0, rnd.randrange(65536)
        lat, lon = 321054000 + n * 4000, 351742000 + n * 3000
        battery, temp, hum, press = 4100, 2350 + 50 * n, 6100, 101300
        tag_ids = [0x7E570000 + 100 * n + i for i in range(tags)]
        wakes = 86400 // interval_s
        for w in range(wakes):
            t = w * interval_s + n * 7
            ts = 1795600000 + t
            battery -= rnd.choice((0, 0, 1))
            temp += rnd.randint(-15, 15)
            hum += rnd.randint(-40, 40)
            press += rnd.randint(-5, 5)

            def emit(kind, ntags=0, **values):
                nonlocal seq, msg_id
                out.append(Frame(kind, n, t, header(kind, dev, msg_id, 1, seq, ts, battery) + body(kind, **values),
                                 ntags))
                seq += 1
                msg_id += 1

            if w == 0:
                emit("DEVICE_STATUS", uptime=3)
            if records:
                recs = [(1, 0x01, temp), (2, 0x02, hum), (3, 0x03, press)][:records]
                recs += [(4 + i, 0x04, 500) for i in range(records - 3)]
                emit("SENSOR_DATA", records=recs)
            else:
                emit("HEARTBEAT")
            if w % heartbeat_every_n == 0:
                emit("BATTERY_STATUS", pct=max(0, min(100, (battery - 3300) * 100 // 900)))
            if location:
                emit("LOCATION", lat_e7=lat + rnd.randint(-30, 30), lon_e7=lon + rnd.randint(-30, 30), alt_m=640,
                     fix_age_s=rnd.randint(0, 5))
            if tags:
                heard = [(tid, -50 - rnd.randint(0, 40), rnd.randint(0, 10)) for tid in tag_ids if rnd.random() > 0.1]
                for i in range(0, max(len(heard), 1), max_tags_per_frame):
                    chunk = heard[i:i + max_tags_per_frame]
                    emit("TAG_REPORT", ntags=len(chunk), lat_e7=lat, lon_e7=lon, fix_age_s=2, tags=chunk)
    return out


# ---- reports --------------------------------------------------------------------------------

def lora_table(frames: list[Frame], nodes: int, sf: int, bw: float, hops: int) -> tuple[str, float]:
    by_kind: dict[str, list[Frame]] = {}
    for f in frames:
        by_kind.setdefault(f.kind, []).append(f)
    rows = ["| Frame | Bytes | On air | Airtime (ms) | Per node per day | Airtime per node per day |",
            "|---|---:|---:|---:|---:|---:|"]
    total_air = 0.0
    total_bytes = 0
    for kind, fs in sorted(by_kind.items(), key=lambda kv: -sum(len(f.data) for f in kv[1])):
        avg = sum(len(f.data) for f in fs) / len(fs)
        air = sum(airtime_ms(on_air_bytes(len(f.data), hops), sf, bw) for f in fs) / nodes
        total_air += air
        total_bytes += sum(len(f.data) for f in fs) / nodes
        worst = max(len(f.data) for f in fs)
        rows.append(f"| {kind} | {avg:.0f} (max {worst}) | {on_air_bytes(worst, hops)} | "
                    f"{airtime_ms(on_air_bytes(worst, hops), sf, bw):.0f} | {len(fs) / nodes:.0f} × = "
                    f"{sum(len(f.data) for f in fs) / nodes / 1024:.1f} KiB | {air / 1000:.1f} s |")
    duty = total_air / 1000 / 86400 * 100
    rows.append(f"| **Total** | | | | **{total_bytes / 1024:.1f} KiB** | **{total_air / 1000:.0f} s = {duty:.2f} %** |")
    return "\n".join(rows), duty


def uplink_table(frames: list[Frame], nodes: int, batch_s: int) -> str:
    """Gateway -> HQ for one day, all nodes together."""
    binary = sum(len(f.data) + RX_ENVELOPE for f in frames)
    published = [f for f in frames if f.kind in ("BATTERY_STATUS", "HEARTBEAT", "LOCATION", "TAG_REPORT")]
    json_bytes = 0
    json_msgs = 0
    for f in published:
        if f.kind == "TAG_REPORT":
            json_bytes += f.tags * mqtt_publish_size("TAG")
            json_msgs += f.tags
        else:
            json_bytes += mqtt_publish_size(f.kind)
            json_msgs += 1
    # Batches: every frame received in one window goes up as one message.
    windows: dict[int, bytearray] = {}
    for f in frames:
        windows.setdefault(f.t // batch_s, bytearray()).extend(struct.pack("<B", len(f.data)) + f.data +
                                                               bytes(RX_ENVELOPE))
    raw_batches = sum(len(b) for b in windows.values())
    z = sum(len(zlib.compress(bytes(b), 9)) - 6 for b in windows.values())  # raw deflate: no zlib header/check
    sizes = [len(zlib.compress(bytes(b), 9)) - 6 for b in windows.values()]
    rows = ["| Gateway → HQ, per day, all nodes | Messages | Bytes | vs JSON |", "|---|---:|---:|---:|",
            f"| MQTT v0.1 JSON (topics of the contract; SENSOR_DATA has none yet) | {json_msgs} | "
            f"{json_bytes / 1024:.1f} KiB | 100 % |",
            f"| Binary frames, one per message (+{RX_ENVELOPE} B receive data) | {len(frames)} | "
            f"{binary / 1024:.1f} KiB | {100 * binary / json_bytes:.0f} % |",
            f"| Binary frames in one message per {batch_s // 60} min | {len(windows)} | {raw_batches / 1024:.1f} KiB | "
            f"{100 * raw_batches / json_bytes:.0f} % |",
            f"| … and zlib-compressed | {len(windows)} | {z / 1024:.1f} KiB | {100 * z / json_bytes:.0f} % |",
            "", f"Compressed batch: {min(sizes)}–{max(sizes)} B, median {sorted(sizes)[len(sizes) // 2]} B. "
            f"zlib saves {100 - 100 * z / raw_batches:.0f} % of the binary batches. SENSOR_DATA is in the "
            f"binary rows only, so the JSON row understates what a full JSON uplink would cost."]
    return "\n".join(rows)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Bytes and airtime per day (SCRUM-30).")
    ap.add_argument("--nodes", type=int, default=3)
    ap.add_argument("--interval", type=int, default=900, help="report_interval_s (default 900)")
    ap.add_argument("--heartbeat-every", type=int, default=4, help="heartbeat_every_n: BATTERY_STATUS rate")
    ap.add_argument("--records", type=int, default=3, help="sensor records per SENSOR_DATA (BME280: 3)")
    ap.add_argument("--tags", type=int, default=17, help="tags each node hears (spec 004: 50 over 3 nodes)")
    ap.add_argument("--max-tags-per-frame", type=int, default=MAX_TAGS_PER_FRAME)
    ap.add_argument("--no-location", action="store_true")
    ap.add_argument("--sf", type=int, default=8)
    ap.add_argument("--bw", type=float, default=62.5)
    ap.add_argument("--hops", type=int, default=0)
    ap.add_argument("--batch-min", type=int, default=15, help="uplink batch window in minutes")
    args = ap.parse_args(argv)

    frames = day_of_frames(args.nodes, args.interval, args.heartbeat_every, args.records, args.tags,
                           args.max_tags_per_frame, not args.no_location)
    lora, duty = lora_table(frames, args.nodes, args.sf, args.bw, args.hops)
    print(f"## LoRa, per node per day (SF{args.sf}, BW {args.bw:g} kHz, {args.hops} hops, "
          f"a wake-up every {args.interval} s, {args.tags} tags)\n")
    print(lora)
    print(f"\nDuty cycle {duty:.2f} % (917–920 MHz allows 1 %, per TTN).\n")
    print(f"## Gateway → HQ, {args.nodes} nodes\n")
    print(uplink_table(frames, args.nodes, args.batch_min * 60))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
