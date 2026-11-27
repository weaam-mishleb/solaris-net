"""Publish contract fixtures (contracts/examples/v0.1/valid/) to the Solaris MQTT broker.

A Gateway mock (constitution II). Two modes:
  * fixtures (Phase A): publish exactly the contract's valid example messages, optionally
    re-targeted to another device_id and re-stamped with the current time;
  * --loop (Phase B, specs/003 FR-028..FR-030, T057/T074/T075): continuous multi-node traffic
    with boot-counter sequence numbers (epoch * 65536 + seq, persisted in simulator/.sim-state.json),
    simulated mesh latency and gateway-clock timestamps, simulated reboots, store-and-forward
    batching, battery drain, skipped sequence numbers (gaps) and a per-node exit summary.
    Options: specs/003-data-management-service/contracts/cli.md section 2.

Examples (from project/):
    python simulator/publish_fixture.py --list
    python simulator/publish_fixture.py --now battery__nominal heartbeat__with_uptime location__nominal
    python simulator/publish_fixture.py --now --device-id node-02 battery__nominal
    python simulator/publish_fixture.py --now --all
    python simulator/publish_fixture.py --loop --nodes 10 --interval 1 --count 50 --drop-rate 0.1 --gateway-clock-rate 0.05 --seed 7
    python simulator/publish_fixture.py --loop --nodes 5 --interval 1 --count 100 --reboot-rate 0.05 --drop-rate 0.1 --seed 11
    python simulator/publish_fixture.py --loop --nodes 4 --forward-nodes 2 --forward-delay 600 --interval 15 --count 80 --seed 5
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
from datetime import datetime, timedelta, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

# Topic rules and validation come from the contract tooling (single source, constitution III).
SIM_DIR = Path(__file__).resolve().parent
CONTRACTS = SIM_DIR.parent / "contracts"
if str(CONTRACTS) not in sys.path:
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
DEFAULT_STATE_FILE = SIM_DIR / ".sim-state.json"
EPOCH_SPAN = 65536


def iso_utc(dt: datetime) -> str:
    """UTC datetime in the contract's timestamp format (millisecond precision, 'Z')."""
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def utc_now_iso() -> str:
    """Current UTC time in the contract's timestamp format (millisecond precision, 'Z')."""
    return iso_utc(datetime.now(timezone.utc))


def load_epochs(path: Path = DEFAULT_STATE_FILE) -> dict[str, int]:
    """Read last saved per-node epochs from .sim-state.json (empty dict when absent)."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        raw = data.get("epochs", {}) if isinstance(data, dict) else {}
        return {str(k): int(v) for k, v in raw.items() if isinstance(v, int) and v >= 0}
    except (OSError, ValueError, TypeError):
        return {}


def save_epochs(epochs: dict[str, int], path: Path = DEFAULT_STATE_FILE) -> None:
    """Persist each node's latest epoch so the next run starts at epoch + 1 (like NVS)."""
    merged = load_epochs(path)
    merged.update(epochs)
    path.write_text(json.dumps({"epochs": dict(sorted(merged.items()))}, indent=2) + "\n", encoding="utf-8")


def next_boot_epochs(ids: list[str], override: int | None = None,
                     path: Path = DEFAULT_STATE_FILE) -> dict[str, int]:
    """Choose starting epoch per node: override if given, else last saved + 1 (0 on first run)."""
    if override is not None:
        return {d: override for d in ids}
    saved = load_epochs(path)
    return {d: saved[d] + 1 if d in saved else 0 for d in ids}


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
DRAIN_PCT_PER_TICK = 0.01    # 100 % in 10 000 ticks: ~104 days at 15-min reports (specs/003 R15)
VOLTAGE_NOISE = 0.01         # bounded uniform noise (specs/003 research R9: keeps |z| <= sqrt(3))


@dataclass
class SimNode:
    device_id: str
    lat: float
    lon: float
    epoch: int = 0
    seq: int = 0             # per-boot counter 0..65535; wraps into epoch + 1, seq = 0 (D3/A4)
    pct: float = 100.0
    sent: int = 0
    skipped: int = 0
    reboots: int = 0
    delayed: int = 0
    first_seq: int | None = None
    last_seq: int | None = None
    boot_sent: bool = False  # True once at least one message in the current boot was accepted for sending
    just_wrapped: bool = False
    boot_tick: int = 0

    def take_seq(self) -> tuple[int, bool]:
        """Return (full seq_num, protected_wrap_boundary) and advance like MeshCommBase::takeSeq."""
        at_wrap_edge = self.just_wrapped or self.seq == EPOCH_SPAN - 1
        full = self.epoch * EPOCH_SPAN + self.seq
        self.seq += 1
        if self.seq >= EPOCH_SPAN:
            self.epoch += 1
            self.seq = 0
            self.just_wrapped = True
        else:
            self.just_wrapped = False
        return full, at_wrap_edge

    def reboot(self, tick: int) -> None:
        """Simulate a cold boot: epoch + 1, per-boot seq back to 0."""
        self.epoch += 1
        self.seq = 0
        self.reboots += 1
        self.boot_sent = False
        self.just_wrapped = False
        self.boot_tick = tick


def _stamp_timing(payload: dict, gw_now: datetime, rng: random.Random, gateway_clock_rate: float) -> None:
    """Fill gw_received_at, timestamp and timestamp_source per contract v0.1 §5.5 (T057, R15)."""
    gw_iso = iso_utc(gw_now)
    payload["gw_received_at"] = gw_iso
    if gateway_clock_rate > 0 and rng.random() < gateway_clock_rate:
        payload["timestamp"] = gw_iso
        payload["timestamp_source"] = "gateway"
        return
    payload["timestamp_source"] = "node"
    if payload["type"] == "location":
        delta_s = rng.uniform(10.0, 120.0)
    elif rng.random() < 0.01:
        delta_s = rng.uniform(10.0, 20.0)
    else:
        delta_s = rng.uniform(0.2, 2.0)
    payload["timestamp"] = iso_utc(gw_now - timedelta(seconds=delta_s))


def loop_messages(node: SimNode, tick: int, rng: random.Random, gateway_clock_rate: float,
                  now_fn=lambda: datetime.now(timezone.utc)) -> list[dict]:
    """One tick of one node: heartbeat and battery, plus location every 10th tick."""
    gw_now = now_fn()
    uptime = max(0, tick - node.boot_tick)
    hb = {"device_id": node.device_id, "type": "heartbeat", "uptime_sec": uptime}
    _stamp_timing(hb, gw_now, rng, gateway_clock_rate)
    msgs = [hb]

    node.pct = max(0.0, node.pct - DRAIN_PCT_PER_TICK)
    volts = EMPTY_VOLTAGE + (FULL_VOLTAGE - EMPTY_VOLTAGE) * node.pct / 100
    volts += rng.uniform(-VOLTAGE_NOISE, VOLTAGE_NOISE)
    bat = {"device_id": node.device_id, "type": "battery",
           "voltage": round(volts, 3), "percentage": round(node.pct, 1)}
    _stamp_timing(bat, gw_now, rng, gateway_clock_rate)
    msgs.append(bat)

    if tick % LOCATION_EVERY == 0:
        loc = {"device_id": node.device_id, "type": "location",
               "lat": round(node.lat + rng.uniform(-1e-4, 1e-4), 6),
               "lon": round(node.lon + rng.uniform(-1e-4, 1e-4), 6)}
        _stamp_timing(loc, gw_now, rng, gateway_clock_rate)
        msgs.append(loc)
    return msgs


def summary(nodes: list[SimNode]) -> str:
    lines = [f"{'node':8}{'sent':>6}{'skipped':>9}{'reboots':>9}{'delayed':>9}{'first_seq':>11}{'last_seq':>11}"]
    for n in nodes:
        first = "" if n.first_seq is None else n.first_seq
        last = "" if n.last_seq is None else n.last_seq
        lines.append(f"{n.device_id:8}{n.sent:>6}{n.skipped:>9}{n.reboots:>9}{n.delayed:>9}{first:>11}{last:>11}")
    return "\n".join(lines)


def run_loop(args, schema: dict, send_fn=None, state_file: Path = DEFAULT_STATE_FILE,
             sleep_fn=time.sleep, mono_fn=time.monotonic,
             now_fn=lambda: datetime.now(timezone.utc)) -> int:
    for name, val in (("--drop-rate", args.drop_rate), ("--reboot-rate", args.reboot_rate),
                      ("--gateway-clock-rate", args.gateway_clock_rate)):
        if not 0 <= val <= 1:
            raise SystemExit(f"{name} must be between 0 and 1")
    if args.nodes < 1 or args.interval < 0 or (args.count is not None and args.count < 1):
        raise SystemExit("--nodes and --count must be >= 1, --interval >= 0")
    if args.epoch is not None and args.epoch < 0:
        raise SystemExit("--epoch must be >= 0")
    if args.forward_nodes < 0 or args.forward_delay < 0:
        raise SystemExit("--forward-nodes and --forward-delay must be >= 0")

    rng = random.Random(args.seed)
    ids = args.kinds or [f"sim-{i:02d}" for i in range(1, args.nodes + 1)]
    if args.forward_nodes > len(ids):
        raise SystemExit(f"--forward-nodes ({args.forward_nodes}) exceeds node count ({len(ids)})")

    epochs = next_boot_epochs(ids, args.epoch, state_file)
    nodes = [SimNode(d, 32.7767 + i * 0.001, 35.0231 + i * 0.001, epoch=epochs[d])
             for i, d in enumerate(ids, start=1)]
    forwarded_ids = {n.device_id for n in nodes[: args.forward_nodes]}
    held: list[tuple[SimNode, str, dict]] = []
    last_flush = mono_fn()

    client = None
    if send_fn is None:
        client = connect(args)
        send_fn = lambda dev, topic, payload: publish(client, dev, topic, payload, retain=True)

    def flush_held() -> None:
        while held:
            n, topic, payload = held.pop(0)
            send_fn(n.device_id, topic, payload)
            n.sent += 1

    tick = 0
    try:
        while args.count is None or tick < args.count:
            started = mono_fn()
            last_tick = args.count is not None and tick == args.count - 1
            for node in nodes:
                reboot_after_tick = (
                    not last_tick and args.reboot_rate > 0 and rng.random() < args.reboot_rate
                )
                msgs = loop_messages(node, tick, rng, args.gateway_clock_rate, now_fn=now_fn)
                for i, payload in enumerate(msgs):
                    seq_num, wrap_edge = node.take_seq()
                    payload["seq_num"] = seq_num
                    # Never skip a boot's first or last message (before a reboot or exit), or either side
                    # of a 65535->0 wrap: reboots and wraps are not gaps (R7), so keeping their boundaries
                    # intact guarantees publisher `skipped` == ingestor `seq_gap` skipped count (SC-003, SC-012).
                    end_of_boot = (last_tick or reboot_after_tick) and i == len(msgs) - 1
                    protected = (not node.boot_sent) or wrap_edge or end_of_boot
                    if not protected and rng.random() < args.drop_rate:
                        node.skipped += 1
                        continue
                    topic = TOPIC_TEMPLATE.format(device_id=node.device_id, type=payload["type"])
                    errors = validate_message(topic, payload, True, schema)
                    if errors:  # a mock must never send what the contract forbids: a simulator bug
                        print(f"{node.device_id}: invalid message, aborting: {errors}", file=sys.stderr)
                        print(summary(nodes))
                        return 1
                    node.boot_sent = True
                    node.first_seq = seq_num if node.first_seq is None else node.first_seq
                    node.last_seq = seq_num
                    if node.device_id in forwarded_ids:
                        held.append((node, topic, payload))
                        node.delayed += 1
                    else:
                        send_fn(node.device_id, topic, payload)
                        node.sent += 1
                if reboot_after_tick and node.boot_sent:
                    node.reboot(tick + 1)
            if held and mono_fn() - last_flush >= args.forward_delay:
                flush_held()
                last_flush = mono_fn()
            tick += 1
            if args.count is None or tick < args.count:
                sleep_fn(max(0.0, args.interval - (mono_fn() - started)))
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if held:
                flush_held()
        finally:
            if client is not None:
                client.loop_stop()
                client.disconnect()
            save_epochs({n.device_id: n.epoch for n in nodes}, state_file)
    print(summary(nodes))
    return 0


def build_parser() -> argparse.ArgumentParser:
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
    loop.add_argument("--reboot-rate", type=float, default=0.0,
                      help="0-1: per node and tick, chance the node reboots (epoch + 1, seq = 0)")
    loop.add_argument("--gateway-clock-rate", type=float, default=0.0,
                      help="0-1: share of messages with timestamp_source='gateway' and timestamp=gw_received_at")
    loop.add_argument("--forward-nodes", type=int, default=0, metavar="K",
                      help="hold the first K nodes' messages and release them in order every --forward-delay s")
    loop.add_argument("--forward-delay", type=float, default=300.0, metavar="SEC",
                      help="with --forward-nodes: release held messages in batches every SEC s (default 300)")
    loop.add_argument("--epoch", type=int, default=None, metavar="E",
                      help="boot counter for this run (default: last run's + 1 from simulator/.sim-state.json)")
    loop.add_argument("--count", type=int, default=None, help="stop after this many ticks per node")
    loop.add_argument("--seed", type=int, default=None, help="random seed for a reproducible run")
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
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
