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
or, better, from one credentials file per broker, kept outside the repository (SCRUM-74):
    python gateway/publish.py --serial COM7 --credentials %USERPROFILE%\.solaris\hq-mqtt.env
The file has the same four KEY=value lines (docs/deploy/gateway-remote.md). With it the
environment is not read, so a password set for another broker can no longer be sent here.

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
    PROJECT, ContractViolation, MqttMessage, ProtocolError, decode, iso_utc, translate,
)
from serial_source import serial_lines, sink_to_frame_lines  # noqa: E402  (after translate: path)
from polling import Poller, PollError, answer_from_frame  # noqa: E402

class SendFailed(Exception):
    """The broker did not take the message (connection down). It is kept and sent later."""


# Messages kept while the broker is unreachable (outage buffer), in publish order.
OUTBOX_CAPACITY = 10_000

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
    queued: int = 0          # messages that had to wait for the broker (outage)
    dropped_outbox: int = 0  # queued messages dropped because the outage buffer was full
    unsent_at_exit: int = 0  # messages still waiting for the broker when the loop stopped
    older_tags: int = 0      # tag sightings not published: an equal or newer one already was
    offline: bool = False    # the broker is unreachable right now
    reasons: dict = field(default_factory=dict)

    def count(self, reason: str) -> None:
        self.reasons[reason] = self.reasons.get(reason, 0) + 1

    def summary(self) -> str:
        line = (f"frames={self.frames} published={self.published} skipped={self.skipped} "
                f"bad_frame={self.bad_frame} contract={self.contract}")
        if self.held or self.held_at_exit:
            line += (f"\n  held for clock sync={self.held} dropped_full={self.dropped_full} "
                     f"still_held={self.held_at_exit}")
        if self.queued or self.unsent_at_exit:
            line += (f"\n  waited for broker={self.queued} dropped_outbox={self.dropped_outbox} "
                     f"unsent={self.unsent_at_exit}")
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
        capacity: int = HOLD_CAPACITY, outbox_capacity: int = OUTBOX_CAPACITY,
        poller=None) -> Stats:
    """The loop. `send` publishes one message; `clock` is the receiving device's clock
    (gateway/clock.py, default: this PC's clock, always synced).
    Pass your own `stats` to keep the counts if the loop is interrupted (Ctrl+C).

    Every frame is stamped with the monotonic time as soon as it arrives. While the clock
    is not synced, frames wait in order (at most `capacity`; when full the oldest is
    dropped and counted). Once synced, they are published in arrival order with their
    real receive time (contract v0.1 §5.5 clock rule).

    If `send` raises SendFailed (broker unreachable), that message and every later one wait
    in an outbox, in order, and are retried each time a frame arrives. Nothing is published
    out of order, so the broker's retained value is always the newest one.

    `poller` (polling.Poller, polling demo): its poll messages go through the same outbox,
    and POLL_RESPONSE frames become v0.2 poll_response messages instead of v0.1 ones."""
    clock = clock if clock is not None else SystemClock()
    stats = stats if stats is not None else Stats()
    held: deque[Held] = deque()
    newest_tag: dict[str, str] = {}      # tag_id -> timestamp of the newest sighting published
    outbox: deque[list] = deque()        # [line number, message, waited for the broker?]

    def queue(number: int, message: MqttMessage) -> None:
        if len(outbox) >= outbox_capacity:
            lost_number = outbox.popleft()[0]
            stats.dropped_outbox += 1
            stats.count("outage buffer full, oldest dropped")
            log(f"line {lost_number}: dropped, outage buffer full ({outbox_capacity})")
        outbox.append([number, message, False])

    def drain() -> None:
        """Send waiting messages in order; stop at the first failure."""
        while outbox:
            number, message, _waited = outbox[0]
            try:
                send(message)
            except SendFailed as exc:
                for entry in outbox:               # everything still here had to wait
                    if not entry[2]:
                        entry[2] = True
                        stats.queued += 1
                if not stats.offline:
                    stats.offline = True
                    log(f"broker unreachable ({exc}): keeping messages until it is back")
                return
            outbox.popleft()
            if stats.offline:
                stats.offline = False
                log(f"broker back: sending {len(outbox) + 1} waiting message(s) in order")
            stats.published += 1
            log(f"line {number}: {message.topic}")

    def flush() -> None:
        if held and clock.synced() and stats.waiting_since is not None:
            log(f"clock synced: publishing {len(held)} held frame(s)")
            stats.waiting_since = None
        while held and clock.synced():
            for number, message in translate_held(held.popleft(), clock, stats, log, poller):
                if older_tag_sighting(message, newest_tag):
                    stats.older_tags += 1
                    stats.count("tag sighting older than the one already published")
                    continue
                queue(number, message)
        drain()

    try:
        for number, line in enumerate(lines, 1):
            if poller is not None:
                polls = poller.take_pending()
                for message in polls:
                    queue(number, message)
                if polls:
                    drain()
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
        if outbox:
            stats.unsent_at_exit += len(outbox)
            stats.count("unsent when stopped (broker unreachable)")
    return stats


def older_tag_sighting(message: MqttMessage, newest: dict[str, str]) -> bool:
    """Contract section 3.5 publisher rule: publish a tag only if its timestamp is newer than
    the last one published for that tag, so the retained message is the newest sighting.
    Records the timestamp when the sighting is newer. Node messages are never filtered."""
    tag_id = message.payload.get("tag_id")
    if tag_id is None:
        return False
    ts = message.payload["timestamp"]       # iso_utc(): same format, so text order = time order
    if tag_id in newest and ts <= newest[tag_id]:
        return True
    newest[tag_id] = ts
    return False


def translate_held(item: Held, clock, stats: Stats, log: Callable[[str], None],
                   poller=None) -> list[tuple[int, MqttMessage]]:
    """Translate one held frame with its real receive time."""
    received_at = clock.wall_at(item.rx_mono)
    if poller is not None:
        polled = translate_poll_frame(item, poller, stats, log)
        if polled is not None:
            return polled
    try:
        result = translate(item.frame, received_at, rssi=item.rssi, snr=item.snr)
    except ContractViolation as exc:
        stats.contract += 1
        stats.count("contract violation")
        log(f"line {item.number}: NOT published, contract violation (gateway bug): {exc}")
        return []
    if not result.messages:
        stats.skipped += 1
        stats.count(f"skipped: {result.skipped}")
    return [(item.number, message) for message in result.messages]


def translate_poll_frame(item: Held, poller, stats: Stats,
                         log: Callable[[str], None]) -> list[tuple[int, MqttMessage]] | None:
    """Polling demo frames. None = not a polling frame, translate it as usual."""
    frame = decode(item.frame)
    kind = frame.get("type")
    if kind == "POLL":                       # another Gateway's poll: not ours to publish
        stats.skipped += 1
        stats.count("skipped: POLL heard from another Gateway")
        return []
    if kind != "POLL_RESPONSE":
        return None
    if item.rssi is None or item.snr is None:
        stats.skipped += 1
        stats.count("skipped: POLL_RESPONSE without the Gateway's RSSI/SNR")
        log(f"line {item.number}: POLL_RESPONSE without rssi/snr, not published")
        return []
    try:
        # The node's clock is not synced in the polling firmware, so the Gateway's receive
        # time is the timestamp (timestamp_source "gateway", v0.1 section 5.5).
        message = poller.response_message(answer_from_frame(frame), item.rx_mono,
                                          item.rssi, item.snr)
    except PollError as exc:
        stats.skipped += 1
        stats.count("skipped: poll answer not published")
        log(f"line {item.number}: poll answer not published ({exc})")
        return []
    return [(item.number, message)]


CREDENTIAL_KEYS = {"SOLARIS_MQTT_HOST": "host", "SOLARIS_MQTT_PORT": "port",
                   "SOLARIS_MQTT_USER": "user", "SOLARIS_MQTT_PASSWORD": "password"}


def read_credentials(path: str) -> dict:
    """KEY=value lines (# comments, blank lines and `export ` allowed) -> {host, port, user,
    password}. Unknown keys are an error, so a typo cannot silently fall back to a default."""
    values: dict = {}
    for number, raw in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if not sep or key not in CREDENTIAL_KEYS:
            raise ValueError(f"{path} line {number}: expected one of "
                             f"{', '.join(CREDENTIAL_KEYS)} as KEY=value")
        values[CREDENTIAL_KEYS[key]] = value
    if "port" in values:
        if not values["port"].isdigit():
            raise ValueError(f"{path}: SOLARIS_MQTT_PORT must be a number")
        values["port"] = int(values["port"])
    missing = [k for k in ("SOLARIS_MQTT_USER", "SOLARIS_MQTT_PASSWORD")
               if CREDENTIAL_KEYS[k] not in values]
    if missing:
        # Both from the same file, never one from here and one from the environment: that mix
        # is how the server's password went to the local broker on 13.12.
        raise ValueError(f"{path} has no {' or '.join(missing)}")
    return values


def apply_credentials(args, path: str, argv: list[str] | None) -> list[str]:
    """Put the file's settings on args. A flag typed on the command line still wins.
    Returns lines to print: which broker and user, never the password."""
    typed = {token.split("=", 1)[0] for token in (argv if argv is not None else sys.argv[1:])}
    values = read_credentials(path)
    for field_name, value in values.items():
        if f"--{field_name}" not in typed:
            setattr(args, field_name, value)
    if "host" not in values and "--host" not in typed:
        args.host = "localhost"
    if "port" not in values and "--port" not in typed:
        args.port = 1883
    notes = [f"broker {args.host}:{args.port} as {args.user} (from {path})"]
    try:
        Path(path).resolve().relative_to(PROJECT.parent.resolve())
        notes.append(f"warning: {path} is inside the repository. Keep credentials outside it, "
                     "e.g. %USERPROFILE%\\.solaris\\ (Windows) or ~/.solaris/.")
    except ValueError:
        pass
    return notes


def vector_lines() -> list[str]:
    """Every golden frame as a line, so the loop can be tried without a radio.
    Invalid vectors are included on purpose: they show the loop survives them."""
    vectors = json.loads(VECTORS_FILE.read_text())["vectors"]
    return [f"{v['hex']}  # {v.get('name', '')}" for v in vectors]


def print_sender(message: MqttMessage) -> None:
    print(f"  {message.topic}  qos={message.qos} retain={message.retain}")
    print(f"  {message.payload_bytes().decode()}")


def mqtt_sender(args) -> tuple[Callable[[MqttMessage], None], Callable[[], None]]:
    """Connect to the broker; return (send, close). Exits if the broker refuses the login;
    if it is unreachable, starts offline and keeps retrying (send raises SendFailed)."""
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="solaris-gateway")
    if args.user:
        client.username_pw_set(args.user, args.password)
    connected = threading.Event()
    result = {}

    def on_connect(_client, _userdata, _flags, reason_code, _props):
        if result.get("lost") and not reason_code.is_failure:
            print("reconnected to the broker")
            result["lost"] = False
        result["rc"] = reason_code
        connected.set()

    def on_disconnect(_client, _userdata, _flags, reason_code, _props):
        # Print once per outage, not once per failed retry; stay quiet on our own disconnect().
        if reason_code.is_failure and not result.get("lost"):
            result["lost"] = True
            print(f"connection to broker lost ({reason_code}), reconnecting in the background")

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.reconnect_delay_set(min_delay=1, max_delay=10)
    try:
        client.connect(args.host, args.port, keepalive=30)
    except OSError as exc:
        # Broker not there yet (e.g. the uplink is down when the device starts): start
        # offline; paho keeps retrying, and frames wait in the outage buffer meanwhile.
        print(f"broker {args.host}:{args.port} unreachable ({exc}): starting offline, "
              "retrying in the background")
        client.connect_async(args.host, args.port, keepalive=30)
    client.loop_start()
    if connected.wait(10) and result["rc"].is_failure:
        client.loop_stop()
        raise SystemExit(f"broker refused connection: {result['rc']} "
                         "(check SOLARIS_MQTT_USER / SOLARIS_MQTT_PASSWORD)")

    def send(message: MqttMessage) -> None:
        # Not connected: don't hand it to paho (it would queue it too, and send it twice).
        if not client.is_connected():
            raise SendFailed("not connected")
        info = client.publish(message.topic, message.payload_bytes(), qos=message.qos,
                              retain=message.retain)
        try:
            info.wait_for_publish(5)   # QoS 1: wait for the broker's PUBACK
        except (RuntimeError, ValueError) as exc:
            raise SendFailed(str(exc)) from exc
        if not info.is_published():
            # Lost while waiting. paho may still deliver it after reconnecting, so the
            # broker can get it twice: fine for QoS 1 (at least once) with the same payload.
            raise SendFailed("no PUBACK within 5 s")

    def close() -> None:
        client.disconnect()
        client.loop_stop()

    return send, close


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Solaris Gateway: frames -> MQTT v0.1")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("file", nargs="?", help="file with one frame per line, or - for stdin")
    src.add_argument("--vectors", action="store_true", help="replay the golden frames")
    src.add_argument("--serial", metavar="PORT",
                     help="read the Gateway board over USB, e.g. COM5 (Windows) or /dev/ttyACM0")
    src.add_argument("--sink-log", metavar="FILE",
                     help="replay the board's JSON lines recorded with --log")
    ap.add_argument("--no-set-time", action="store_true",
                    help="with --serial: do not give the board the PC's time")
    ap.add_argument("--log", metavar="FILE",
                    help="with --serial: also append every raw line from the board to FILE")
    ap.add_argument("--poll-interval", type=float, metavar="S",
                    help="with --serial: polling demo, send the board `poll <id>` every S s "
                         "(contract v0.2, approved in #53)")
    ap.add_argument("--names", metavar="FILE",
                    help="with --poll-interval: JSON {device_id: name} for poll_response `name`")
    ap.add_argument("--gateway-id", default="gw-01",
                    help="this Gateway's id in v0.2 poll messages (default gw-01)")
    ap.add_argument("--dry-run", action="store_true", help="print messages, do not connect")
    ap.add_argument("--host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    ap.add_argument("--user", default=os.getenv("SOLARIS_MQTT_USER"))
    ap.add_argument("--password", default=os.getenv("SOLARIS_MQTT_PASSWORD"))
    ap.add_argument("--credentials", metavar="FILE",
                    help="broker host, port, user and password from this KEY=value file instead "
                         "of the environment (keep it out of the repository)")
    args = ap.parse_args(argv)
    if args.credentials:
        try:
            for note in apply_credentials(args, args.credentials, argv):
                print(note)
        except (OSError, ValueError) as exc:
            ap.error(f"--credentials: {exc}")
    if args.poll_interval is not None:
        if not args.serial:
            ap.error("--poll-interval needs --serial (the board sends the polls)")

    poller = None
    if args.vectors:
        lines = vector_lines()
    elif args.serial:
        keep = open(args.log, "a", encoding="utf-8") if args.log else None
        on_tick = None
        if args.poll_interval is not None:
            names = json.loads(Path(args.names).read_text(encoding="utf-8")) if args.names else {}
            poller = Poller(args.gateway_id, SystemClock(), interval_s=args.poll_interval,
                            names=names)

            def on_tick(link):
                issued = poller.issue_and_queue(lambda text: (link.write(text.encode("ascii")),
                                                              link.flush()))
                if issued is not None and keep is not None:
                    # The USB log alone then holds the whole RSSI test: polls and answers.
                    keep.write(json.dumps({"event": "poll_issued", "poll_id": issued.poll_id,
                                           "sent_ts": iso_utc(issued.sent_at),
                                           "interval_s": poller.interval_s}) + "\n")
                    keep.flush()
            print(f"polling every {args.poll_interval:g} s as {args.gateway_id} "
                  f"(contract v0.2{', dry run' if args.dry_run else ''})")
        lines = sink_to_frame_lines(serial_lines(args.serial, set_time=not args.no_set_time,
                                                 on_tick=on_tick), keep=keep)
        print(f"reading the Gateway board on {args.serial}. Ctrl+C to stop.")
    elif args.sink_log:
        lines = sink_to_frame_lines(Path(args.sink_log).read_text(encoding="utf-8").splitlines())
    elif args.file == "-":
        lines = sys.stdin
    else:
        lines = Path(args.file).read_text().splitlines()

    if args.dry_run:
        send, close = print_sender, (lambda: None)
    else:
        send, close = mqtt_sender(args)
    stats = Stats()
    try:
        run(lines, send, stats=stats, poller=poller)
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        close()
    print(stats.summary())
    return 1 if stats.contract else 0


if __name__ == "__main__":
    sys.exit(main())
