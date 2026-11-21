"""Publish contract fixtures (contracts/examples/v0.1/valid/) to the Solaris MQTT broker.

Phase A tool only - NOT the Phase B node simulator. It acts as a Gateway mock (constitution II):
it publishes exactly the contract's valid example messages, optionally re-targeted to another
device_id and re-stamped with the current time.

Examples (from project/):
    python simulator/publish_fixture.py --list
    python simulator/publish_fixture.py --now battery__nominal heartbeat__with_uptime location__nominal
    python simulator/publish_fixture.py --now --device-id node-02 battery__nominal
    python simulator/publish_fixture.py --now --all

Credentials: --user/--password, or env SOLARIS_MQTT_USER / SOLARIS_MQTT_PASSWORD
(the `publisher` user created per docker/README.md). Host/port: --host/--port or
SOLARIS_MQTT_HOST / SOLARIS_MQTT_PORT (default localhost:1883).
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import threading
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Publish Solaris v0.1 contract fixtures.")
    ap.add_argument("fixtures", nargs="*", help="fixture names, e.g. battery__nominal")
    ap.add_argument("--all", action="store_true", help="publish every valid fixture")
    ap.add_argument("--list", action="store_true", help="list available fixtures and exit")
    ap.add_argument("--device-id", help="publish as this device_id (rewrites topic and payload)")
    ap.add_argument("--now", action="store_true", help="set timestamp to the current UTC time")
    ap.add_argument("--host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    ap.add_argument("--user", default=os.getenv("SOLARIS_MQTT_USER"))
    ap.add_argument("--password", default=os.getenv("SOLARIS_MQTT_PASSWORD"))
    args = ap.parse_args(argv)

    if args.list:
        for p in sorted(VALID_DIR.glob("*.json")):
            desc = json.loads(p.read_text(encoding="utf-8")).get("description", "")
            print(f"{p.stem:28} {desc}")
        return 0

    names = [p.stem for p in sorted(VALID_DIR.glob("*.json"))] if args.all else args.fixtures
    if not names:
        ap.error("give fixture names or --all (see --list)")
    if not args.user or not args.password:
        ap.error("MQTT credentials missing: --user/--password or SOLARIS_MQTT_USER/SOLARIS_MQTT_PASSWORD")

    schema = load_schema()
    messages = []
    for name in names:
        topic, payload, retain = prepare(load_fixture(name), args.device_id, args.now)
        errors = validate_message(topic, payload, retain, schema)
        if errors:  # a mock must never send what the contract forbids
            raise SystemExit(f"{name}: refusing to publish invalid message: {errors}")
        messages.append((name, topic, payload, retain))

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
    try:
        for name, topic, payload, retain in messages:
            info = client.publish(topic, json.dumps(payload, separators=(",", ":")), qos=1, retain=retain)
            info.wait_for_publish(timeout=10)
            if info.rc != mqtt.MQTT_ERR_SUCCESS or not info.is_published():
                raise SystemExit(f"{name}: publish failed (rc={info.rc}); check credentials/ACL")
            print(f"published {name:24} -> {topic}")
    finally:
        client.loop_stop()
        client.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
