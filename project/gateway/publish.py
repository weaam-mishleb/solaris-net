"""
publish.py - the Gateway's publishing loop: radio frames in, MQTT messages out.

    frames (hex, one per line) -> translate.py -> MQTT broker (as the `publisher` user)

Until the real radio receiver exists, frames come from a text source, one per line:

    <hex> [rssi] [snr]          e.g.  13044433...0100 -97 7.5
    # comments and blank lines are ignored

The same loop will later read from the radio (on an Advanced Node) or from the
LTE-M uplink (at HQ); only the source of the lines changes.

Usage (from project/):
    python gateway/publish.py --vectors --dry-run          # golden frames, print only
    python gateway/publish.py --vectors                    # golden frames -> broker
    python gateway/publish.py frames.txt                   # a file of frames -> broker
    type frames.txt | python gateway/publish.py -          # stdin (Windows; `cat` on Linux)

Broker settings come from the environment, like simulator/publish_fixture.py:
    SOLARIS_MQTT_HOST (localhost), SOLARIS_MQTT_PORT (1883),
    SOLARIS_MQTT_USER, SOLARIS_MQTT_PASSWORD   (the `publisher` broker user)

A bad line never stops the loop: it is counted and reported, and the next line is read.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clock import SystemClock  # noqa: E402
from translate import (  # noqa: E402
    PROJECT, ContractViolation, MqttMessage, ProtocolError, decode, translate,
)

# Frames kept while the clock is not synced. A board can hold far fewer; this is the PC.
HOLD_CAPACITY = 10_000

VECTORS_FILE = PROJECT / "firmware" / "test" / "vectors" / "frames.json"


@dataclass
class Stats:
    """What happened to every line. Printed at the end (constitution VI)."""
    frames: int = 0          # lines that held a frame
    published: int = 0       # MQTT messages handed to the broker
    skipped: int = 0         # valid frames with no v0.1 topic (e.g. SENSOR_DATA)
    bad_frame: int = 0       # not hex, or the decoder rejected it
    contract: int = 0        # translation broke the MQTT contract (a bug: should be 0)
    held: int = 0            # frames that had to wait for the clock to sync
    dropped_full: int = 0    # held frames dropped because the hold buffer was full
    held_at_exit: int = 0    # frames still waiting when the loop stopped (lost)
    waiting_since: float | None = None   # monotonic time holding started, None = not holding
    reasons: dict = field(default_factory=dict)

    def count(self, reason: str) -> None:
        self.reasons[reason] = self.reasons.get(reason, 0) + 1

    def summary(self) -> str:
        line = (f"frames={self.frames} published={self.published} skipped={self.skipped} "
                f"bad_frame={self.bad_frame} contract={self.contract}")
        if self.held or self.held_at_exit:
            line += (f"\n  held for clock sync={self.held} dropped_full={self.dropped_full} "
                     f"still_held={self.held_at_exit}")
        if self.reasons:
            line += "\n  " + "\n  ".join(f"{n} x {r}" for r, n in sorted(self.reasons.items()))
        return line


def parse_line(line: str) -> tuple[bytes, float | None, float | None] | None:
    """'<hex> [rssi] [snr]' -> (frame, rssi, snr). None for blank/comment lines.
    Raises ValueError if the line is not a frame."""
    text = line.split("#", 1)[0].strip()
    if not text:
        return None
    parts = text.split()
    if len(parts) > 3:
        raise ValueError(f"expected '<hex> [rssi] [snr]', got {len(parts)} fields")
    frame = bytes.fromhex(parts[0])
    rssi = float(parts[1]) if len(parts) > 1 else None
    snr = float(parts[2]) if len(parts) > 2 else None
    return frame, rssi, snr


@dataclass
class Held:
    """A frame waiting for the clock: checked, stamped with its monotonic receive time."""
    number: int
    frame: bytes
    rssi: float | None
    snr: float | None
    rx_mono: float


def run(lines: Iterable[str], send: Callable[[MqttMessage], None],
        clock=None, log: Callable[[str], None] = print, stats: Stats | None = None,
        capacity: int = HOLD_CAPACITY) -> Stats:
    """The loop. `send` publishes one message; `clock` is the receiving device's clock
    (gateway/clock.py, default: this PC's clock, always synced).
    Pass your own `stats` to keep the counts if the loop is interrupted (Ctrl+C).

    Every frame is stamped with the monotonic time as soon as it arrives. While the clock
    is not synced, frames wait in order (at most `capacity`; when full the oldest is
    dropped and counted). Once synced, they are published in arrival order with their
    real receive time (contract v0.1 §5.5 clock rule)."""
    clock = clock if clock is not None else SystemClock()
    stats = stats if stats is not None else Stats()
    held: deque[Held] = deque()

    def flush() -> None:
        if held and clock.synced() and stats.waiting_since is not None:
            log(f"clock synced: publishing {len(held)} held frame(s)")
            stats.waiting_since = None
        while held and clock.synced():
            publish_one(held.popleft(), clock, send, stats, log)

    try:
        for number, line in enumerate(lines, 1):
            try:
                parsed = parse_line(line)
            except ValueError as exc:
                stats.bad_frame += 1
                stats.count("not a frame line")
                log(f"line {number}: not a frame line ({exc})")
                continue
            if parsed is None:
                continue
            frame, rssi, snr = parsed
            rx_mono = clock.monotonic()       # as early as possible: this becomes gw_received_at
            stats.frames += 1
            try:
                decode(frame)                 # reject a bad frame now, never hold one
            except ProtocolError as exc:
                stats.bad_frame += 1
                stats.count(f"decoder: {exc}")
                log(f"line {number}: dropped, decoder said: {exc}")
                continue
            if not clock.synced():
                if stats.waiting_since is None:
                    stats.waiting_since = rx_mono
                    log("clock not synced: holding frames until it is")
                stats.held += 1
                if len(held) >= capacity:
                    lost = held.popleft()
                    stats.dropped_full += 1
                    stats.count("hold buffer full, oldest dropped")
                    log(f"line {lost.number}: dropped, hold buffer full ({capacity})")
            held.append(Held(number, frame, rssi, snr, rx_mono))
            flush()
        flush()
    finally:
        if held:
            stats.held_at_exit += len(held)
            stats.count("still held when stopped (clock never synced)")
    return stats


def publish_one(item: Held, clock, send: Callable[[MqttMessage], None], stats: Stats,
                log: Callable[[str], None]) -> None:
    """Translate one held frame with its real receive time, and send the result."""
    received_at = clock.wall_at(item.rx_mono)
    try:
        result = translate(item.frame, received_at, rssi=item.rssi, snr=item.snr)
    except ContractViolation as exc:
        stats.contract += 1
        stats.count("contract violation")
        log(f"line {item.number}: NOT published, contract violation (gateway bug): {exc}")
        return
    if not result.messages:
        stats.skipped += 1
        stats.count(f"skipped: {result.skipped}")
        return
    for message in result.messages:
        send(message)
        stats.published += 1
        log(f"line {item.number}: {message.topic}")


def vector_lines() -> list[str]:
    """Every golden frame as a line, so the loop can be tried without a radio.
    Invalid vectors are included on purpose: they show the loop survives them."""
    vectors = json.loads(VECTORS_FILE.read_text())["vectors"]
    return [f"{v['hex']}  # {v.get('name', '')}" for v in vectors]


def print_sender(message: MqttMessage) -> None:
    print(f"  {message.topic}  qos={message.qos} retain={message.retain}")
    print(f"  {message.payload_bytes().decode()}")


def mqtt_sender(args) -> tuple[Callable[[MqttMessage], None], Callable[[], None]]:
    """Connect to the broker; return (send, close). Exits with a clear message on failure."""
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="solaris-gateway")
    if args.user:
        client.username_pw_set(args.user, args.password)
    connected = threading.Event()
    result = {}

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
        raise SystemExit(f"broker refused connection: {result.get('rc', 'timeout')} "
                         "(check SOLARIS_MQTT_USER / SOLARIS_MQTT_PASSWORD)")

    def send(message: MqttMessage) -> None:
        info = client.publish(message.topic, message.payload_bytes(), qos=message.qos,
                              retain=message.retain)
        info.wait_for_publish(10)      # QoS 1: wait for the broker's PUBACK

    def close() -> None:
        client.disconnect()
        client.loop_stop()

    return send, close


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Solaris Gateway: frames -> MQTT v0.1")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("file", nargs="?", help="file with one frame per line, or - for stdin")
    src.add_argument("--vectors", action="store_true", help="replay the golden frames")
    ap.add_argument("--dry-run", action="store_true", help="print messages, do not connect")
    ap.add_argument("--host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    ap.add_argument("--user", default=os.getenv("SOLARIS_MQTT_USER"))
    ap.add_argument("--password", default=os.getenv("SOLARIS_MQTT_PASSWORD"))
    args = ap.parse_args(argv)

    if args.vectors:
        lines = vector_lines()
    elif args.file == "-":
        lines = sys.stdin
    else:
        lines = Path(args.file).read_text().splitlines()

    if args.dry_run:
        send, close = print_sender, (lambda: None)
    else:
        send, close = mqtt_sender(args)
    try:
        stats = run(lines, send)
    finally:
        close()
    print(stats.summary())
    return 1 if stats.contract else 0


if __name__ == "__main__":
    sys.exit(main())
