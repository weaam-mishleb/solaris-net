"""
watch.py - print every message on the Solaris broker, as it arrives.

A debugging tool for every layer. When a message does not show up where you
expect it, this answers the first question: was it published at all?

Each message is marked:
    [RETAINED]  handed over by the broker from memory, because we just
                subscribed (the last known value of that topic)
    [LIVE]      published while we were watching

Usage (from project/):
    python gateway/tools/watch.py                        # solaris/#, localhost:1883
    python gateway/tools/watch.py --topic "homeassistant/#"
    python gateway/tools/watch.py --user homeassistant --password ...

Credentials: --user/--password, or env SOLARIS_WATCH_USER / SOLARIS_WATCH_PASSWORD.
Broker: --host/--port, or env SOLARIS_MQTT_HOST / SOLARIS_MQTT_PORT (same as the
simulator). With no credentials it connects anonymously, which works on a local
Mosquitto that allows it and is refused by the team Docker stack.

Note: the v0.1 broker ACL has no read-only user. "publisher" may not subscribe,
so against the team stack this tool needs the "homeassistant" credentials for
now. See gateway/README.md, open question G1.

Stop with Ctrl+C.
"""

import argparse
import json
import os
from datetime import datetime

import paho.mqtt.client as mqtt

DEFAULT_TOPIC = "solaris/#"
QOS = 1  # contracts/mqtt-v0.1.md section 1: every message is QoS 1


def parse_args():
    ap = argparse.ArgumentParser(description="Print every message on the Solaris broker.")
    ap.add_argument("--topic", default=DEFAULT_TOPIC,
                    help=f"topic filter to watch (default {DEFAULT_TOPIC})")
    ap.add_argument("--host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    ap.add_argument("--user", default=os.getenv("SOLARIS_WATCH_USER"))
    ap.add_argument("--password", default=os.getenv("SOLARIS_WATCH_PASSWORD"))
    return ap.parse_args()


def now():
    """Local receive time. Printed with every message so latency is visible."""
    return datetime.now().strftime("%H:%M:%S")


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        print(f"connection refused by the broker: {reason_code}")
        if str(reason_code) in ("Not authorized", "Bad user name or password"):
            print("check --user/--password; the team broker does not allow anonymous access")
        client.disconnect()
        return
    print(f"connected to {userdata['host']}:{userdata['port']}")
    client.subscribe(userdata["topic"], qos=QOS)


def on_subscribe(client, userdata, mid, reason_code_list, properties):
    # The broker answers every subscription. A refusal arrives here as a
    # failure code; without this check the tool would wait forever in silence.
    if any(rc.is_failure for rc in reason_code_list):
        print(f"the broker refused the subscription to {userdata['topic']}")
        print("this user is not allowed to read these topics (see the broker ACL)")
        client.disconnect()
        return
    print(f"watching {userdata['topic']}  (Ctrl+C to stop)\n")


def on_message(client, userdata, msg):
    tag = "[RETAINED]" if msg.retain else "[LIVE]    "
    print(f"{now()} {tag} {msg.topic}")

    text = msg.payload.decode(errors="replace")
    if not text:
        # An empty retained payload is how MQTT deletes a retained message,
        # for example when Home Assistant removes a node's discovery config.
        print("    (empty payload - clears the retained message on this topic)\n")
        return

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        print(f"    (not JSON) {text}\n")
        return

    if isinstance(data, dict):
        for key, value in data.items():
            print(f"    {key:<16} {value}")
    else:
        print(f"    {data}")
    print()


def main():
    args = parse_args()

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        userdata={"host": args.host, "port": args.port, "topic": args.topic},
    )
    if args.user:
        client.username_pw_set(args.user, args.password)
    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message

    try:
        client.connect(args.host, args.port, keepalive=60)
    except OSError as exc:
        print(f"could not reach a broker at {args.host}:{args.port} ({exc})")
        print("is Mosquitto running? on Windows check with: netstat -an | findstr 1883")
        return

    try:
        client.loop_forever()
    except KeyboardInterrupt:
        print("\nstopped")
        client.disconnect()


if __name__ == "__main__":
    main()
