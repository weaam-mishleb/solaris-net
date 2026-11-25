"""Publish contract fixtures (contracts/examples/v0.1/valid/) to the Solaris MQTT broker.

A Gateway mock (constitution II). Two modes:
  * fixtures (Phase A): publish exactly the contract's valid example messages, optionally
    re-targeted to another device_id and re-stamped with the current time;
  * --loop (Phase B, specs/003 FR-028..FR-030): continuous multi-node traffic with battery drain,
    skipped sequence numbers (gaps) and a per-node exit summary. Options:
    specs/003-data-management-service/contracts/cli.md section 2.

Examples (from project/):
    python simulator/publish_fixture.py --list
    python simulator/publish_fixture.py --now battery__nominal heartbeat__with_uptime location__nominal
    python simulator/publish_fixture.py --now --device-id node-02 battery__nominal
    python simulator/publish_fixture.py --now --all
    python simulator/publish_fixture.py --loop --nodes 10 --interval 1 --count 50 --drop-rate 0.1 --seed 7
    python simulator/publish_fixture.py --now --kinds sm-91,cow-91,zz-91 battery__nominal location__nominal
    python simulator/publish_fixture.py --loop --kinds sm-1,wx-1,cow-1,atv-1 --interval 2 --count 20

Credentials: --user/--password, or env SOLARIS_MQTT_USER / SOLARIS_MQTT_PASSWORD
(the `publisher` user created per docker/README.md). Host/port: --host/--port or
SOLARIS_MQTT_HOST / SOLARIS_MQTT_PORT (default localhost:1883).
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import random
import re
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

# Topic rules and validation come from the contract tooling (single source, constitution III).
CONTRACTS = Path(__file__).resolve().parent.parent / "contracts"
sys.path.insert(0, str(CONTRACTS))
from validate_examples import (  # noqa: E402
    EXAMPLES_DIR,
    TOPIC_RE,
    TOPIC_TEMPLATE,
    V01_TYPES,
    load_schema,
    validate_message,
)

VALID_DIR = EXAMPLES_DIR / "valid"


def utc_now_iso() -> str:
    """Current UTC time in the contract's timestamp format (millisecond precision, 'Z')."""
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def device_ids(text: str) -> list[str]:
    """--kinds value: comma-separated device ids, each valid per the contract (section 2)."""
    ids = [t.strip() for t in text.split(",") if t.strip()]
    pattern = load_schema()["$defs"]["base"]["properties"]["device_id"]["pattern"]
    bad = [d for d in ids if not re.match(pattern, d)]
    if not ids or bad:
        raise argparse.ArgumentTypeError(f"not valid device ids: {bad or text!r}")
    return ids


def load_fixture(name: str) -> dict:
    path = VALID_DIR / (name if name.endswith(".json") else f"{name}.json")
    if not path.is_file():
        raise SystemExit(f"unknown fixture '{name}' (see --list)")
    return json.loads(path.read_text(encoding="utf-8"))


def prepare(fx: dict, device_id: str | None, now: bool) -> tuple[str, dict, bool]:
    payload = copy.deepcopy(fx["payload"])
    topic = fx["topic"]
    m = TOPIC_RE.match(topic)
    if device_id:
        if not m or m.group("type") not in V01_TYPES:
            raise SystemExit(f"cannot retarget topic '{topic}'")
        payload["device_id"] = device_id
        topic = TOPIC_TEMPLATE.format(device_id=device_id, type=m.group("type"))
    if now:
        payload["timestamp"] = utc_now_iso()
    return topic, payload, bool(fx["retain"])


def connect(args) -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="", protocol=mqtt.MQTTv311)
    client.username_pw_set(args.user, args.password)
    connected = threading.Event()
    result: dict = {}

    def on_connect(_client, _userdata, _flags, reason_code, _props):
        result["rc"] = reason_code
        connected.set()

    client.on_connect = on_connect
    try:
        client.connect(args.host, args.port, keepalive=30)
    except OSError as exc:
        raise SystemExit(f"cannot connect to {args.host}:{args.port}: {exc}")
    client.loop_start()
    if not connected.wait(10) or result["rc"].is_failure:
        client.loop_stop()
        raise SystemExit(f"broker refused connection: {result.get('rc', 'timeout')} (check user/password)")
    return client


def publish(client: mqtt.Client, name: str, topic: str, payload: dict, retain: bool) -> None:
    info = client.publish(topic, json.dumps(payload, separators=(",", ":")), qos=1, retain=retain)
    info.wait_for_publish(timeout=10)
    if info.rc != mqtt.MQTT_ERR_SUCCESS or not info.is_published():
        raise SystemExit(f"{name}: publish failed (rc={info.rc}); check credentials/ACL")


# --- continuous mode (--loop) -----------------------------------------------------------------------

LOCATION_EVERY = 10          # ticks between location messages
FULL_VOLTAGE, EMPTY_VOLTAGE = 4.10, 3.30
DRAIN_PCT_PER_TICK = 0.01   # 100 % in 10 000 ticks: ~104 days at 15-min reports (specs/003 R15)
VOLTAGE_NOISE = 0.01         # bounded uniform noise (specs/003 research R9: keeps |z| <= sqrt(3))


@dataclass
class SimNode:
    device_id: str
    lat: float
    lon: float
    seq: int = 0             # next seq_num; counters start at 0 like a freshly booted node (FR-016)
    pct: float = 100.0
    sent: int = 0
    skipped: int = 0
    first_seq: int | None = None
    last_seq: int | None = None


def loop_messages(node: SimNode, tick: int, rng: random.Random) -> list[dict]:
    """One tick of one node: heartbeat and battery, plus location every 10th tick."""
    now = utc_now_iso()
    msgs = [{"device_id": node.device_id, "type": "heartbeat", "timestamp": now, "uptime_sec": tick}]
    node.pct = max(0.0, node.pct - DRAIN_PCT_PER_TICK)
    volts = EMPTY_VOLTAGE + (FULL_VOLTAGE - EMPTY_VOLTAGE) * node.pct / 100
    volts += rng.uniform(-VOLTAGE_NOISE, VOLTAGE_NOISE)
    msgs.append({"device_id": node.device_id, "type": "battery", "timestamp": now,
                 "voltage": round(volts, 3), "percentage": round(node.pct, 1)})
    if tick % LOCATION_EVERY == 0:
        msgs.append({"device_id": node.device_id, "type": "location", "timestamp": now,
                     "lat": round(node.lat + rng.uniform(-1e-4, 1e-4), 6),
                     "lon": round(node.lon + rng.uniform(-1e-4, 1e-4), 6)})
    return msgs


def summary(nodes: list[SimNode]) -> str:
    lines = [f"{'node':8}{'sent':>6}{'skipped':>9}{'first_seq':>11}{'last_seq':>10}"]
    for n in nodes:
        first = "" if n.first_seq is None else n.first_seq
        last = "" if n.last_seq is None else n.last_seq
        lines.append(f"{n.device_id:8}{n.sent:>6}{n.skipped:>9}{first:>11}{last:>10}")
    return "\n".join(lines)


def run_loop(args, schema: dict) -> int:
    if not 0 <= args.drop_rate <= 1:
        raise SystemExit("--drop-rate must be between 0 and 1")
    if args.nodes < 1 or args.interval < 0 or (args.count is not None and args.count < 1):
        raise SystemExit("--nodes and --count must be >= 1, --interval >= 0")
    rng = random.Random(args.seed)
    ids = args.kinds or [f"sim-{i:02d}" for i in range(1, args.nodes + 1)]
    nodes = [SimNode(d, 32.7767 + i * 0.001, 35.0231 + i * 0.001) for i, d in enumerate(ids, start=1)]
    client = connect(args)
    tick = 0
    try:
        while args.count is None or tick < args.count:
            started = time.monotonic()
            last_tick = args.count is not None and tick == args.count - 1
            for node in nodes:
                msgs = loop_messages(node, tick, rng)
                for i, payload in enumerate(msgs):
                    seq, node.seq = node.seq, node.seq + 1
                    payload["seq_num"] = seq
                    # Never skip a node's first or (with --count) last message: a gap is only
                    # detectable between two delivered messages, so "skipped" stays exact (SC-003).
                    protected = node.first_seq is None or (last_tick and i == len(msgs) - 1)
                    if not protected and rng.random() < args.drop_rate:
                        node.skipped += 1
                        continue
                    topic = TOPIC_TEMPLATE.format(device_id=node.device_id, type=payload["type"])
                    errors = validate_message(topic, payload, True, schema)
                    if errors:  # a mock must never send what the contract forbids: a simulator bug
                        print(f"{node.device_id}: invalid message, aborting: {errors}", file=sys.stderr)
                        print(summary(nodes))
                        return 1
                    publish(client, node.device_id, topic, payload, retain=True)
                    node.sent += 1
                    node.first_seq = seq if node.first_seq is None else node.first_seq
                    node.last_seq = seq
            tick += 1
            if args.count is None or tick < args.count:
                time.sleep(max(0.0, args.interval - (time.monotonic() - started)))
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        client.disconnect()
    print(summary(nodes))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Publish Solaris v0.1 contract fixtures.")
    ap.add_argument("fixtures", nargs="*", help="fixture names, e.g. battery__nominal")
    ap.add_argument("--all", action="store_true", help="publish every valid fixture")
    ap.add_argument("--list", action="store_true", help="list available fixtures and exit")
    ap.add_argument("--device-id", help="publish as this device_id (rewrites topic and payload)")
    ap.add_argument("--now", action="store_true", help="set timestamp to the current UTC time")
    ap.add_argument("--kinds", type=device_ids, default=None, metavar="ID,ID,...",
                    help="explicit device ids, e.g. sm-1,cow-1 (the prefix is the HA device kind, specs/005 "
                         "FR-013): fixtures are published once per id; with --loop they replace sim-NN")
    ap.add_argument("--host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    ap.add_argument("--user", default=os.getenv("SOLARIS_MQTT_USER"))
    ap.add_argument("--password", default=os.getenv("SOLARIS_MQTT_PASSWORD"))
    loop = ap.add_argument_group("continuous mode (Phase B)")
    loop.add_argument("--loop", action="store_true", help="publish simulated multi-node traffic")
    loop.add_argument("--nodes", type=int, default=3, help="simulated nodes sim-01..sim-NN (default 3)")
    loop.add_argument("--interval", type=float, default=5, help="seconds between ticks (default 5)")
    loop.add_argument("--drop-rate", type=float, default=0.0,
                      help="0-1: share of messages numbered but not sent (sequence gaps)")
    loop.add_argument("--count", type=int, default=None, help="stop after this many ticks per node")
    loop.add_argument("--seed", type=int, default=None, help="random seed for a reproducible run")
    args = ap.parse_args(argv)

    if args.loop:
        if not args.user or not args.password:
            ap.error("MQTT credentials missing: --user/--password or SOLARIS_MQTT_USER/SOLARIS_MQTT_PASSWORD")
        return run_loop(args, load_schema())

    if args.list:
        for p in sorted(VALID_DIR.glob("*.json")):
            desc = json.loads(p.read_text(encoding="utf-8")).get("description", "")
            print(f"{p.stem:28} {desc}")
        return 0

    if args.kinds and args.device_id:
        ap.error("use --kinds or --device-id, not both")
    names = [p.stem for p in sorted(VALID_DIR.glob("*.json"))] if args.all else args.fixtures
    if not names:
        ap.error("give fixture names or --all (see --list)")
    if not args.user or not args.password:
        ap.error("MQTT credentials missing: --user/--password or SOLARIS_MQTT_USER/SOLARIS_MQTT_PASSWORD")

    schema = load_schema()
    messages = []
    for device in args.kinds or [args.device_id]:
        for name in names:
            topic, payload, retain = prepare(load_fixture(name), device, args.now)
            errors = validate_message(topic, payload, retain, schema)
            if errors:  # a mock must never send what the contract forbids
                raise SystemExit(f"{name}: refusing to publish invalid message: {errors}")
            messages.append((name, topic, payload, retain))

    client = connect(args)
    try:
        for name, topic, payload, retain in messages:
            publish(client, name, topic, payload, retain)
            print(f"published {name:24} -> {topic}")
    finally:
        client.loop_stop()
        client.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
