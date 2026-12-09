"""
serial_source.py - read frames from the Gateway board over USB.

The Gateway T-Beam (firmware based on Weaam's `mesh_test_sink`) prints one JSON line per
event on USB serial (115200 baud). A received frame looks like:

    {"event":"rx","rssi":-97.0,"snr":7.25,"hops":1,"rx_ms":123456,"rx_unix":0,
     "frame":{"type":"HEARTBEAT","device_id":"f0000001",...,"body":{}}}

`frame` has the same shape as tools/solaris_proto decode(). This file turns those lines into
the `<hex> <rssi> <snr>` lines that publish.py reads: the frame is encoded back to its wire
bytes, so it goes through exactly the same checks as a frame from any other source.

Every other event (tx, delivery, status, time, help, errors) is not a frame. Errors are
printed so they are seen; the rest is ignored. Lines that are not JSON (boot messages from
the ESP32) are ignored too.

Usage (from project/), see publish.py:
    python gateway/publish.py --serial COM5           # live, from the board (Windows port name)
    python gateway/publish.py --serial COM5 --log usb.jsonl   # and keep the raw lines
    python gateway/publish.py --sink-log usb.jsonl    # replay a recorded log (field test data)
"""

from __future__ import annotations

import json
import time
from typing import Callable, Iterable, Iterator, TextIO

from solaris_proto import ProtocolError, encode

BAUD = 115200
MAX_LINE_BYTES = 16384      # the longest line seen is a SENSOR_DATA of about 1.9 KB (29.11)
ERROR_EVENTS = {"rx_error", "tx_error", "fatal"}


def sink_to_frame_lines(raw: Iterable[str], log: Callable[[str], None] = print,
                        keep: TextIO | None = None) -> Iterator[str]:
    """Turn the board's JSON lines into publish.py frame lines. `keep` gets every raw line."""
    for line in raw:
        if keep is not None:
            keep.write(line if line.endswith("\n") else line + "\n")
            keep.flush()
        text = line.strip()
        if not text.startswith("{"):
            continue                          # ESP32 boot text, partial lines
        try:
            event = json.loads(text)
        except json.JSONDecodeError:
            continue                          # a line cut by a reset or a full buffer
        kind = event.get("event")
        if kind == "time":
            log(f"board clock set: unix {event.get('unix')} (its ACKs now give the nodes this time)")
            continue
        if kind in ERROR_EVENTS or kind == "poll_error":
            log(f"board: {text}")
            continue
        if kind == "poll_sent":
            # The board transmitted a poll (SCRUM-63). Passed on as a comment line so the
            # publishing loop wakes up and sends the poll message even if no node answers.
            yield f"# poll_sent {event.get('poll_id')}"
            continue
        if kind != "rx" or "frame" not in event:
            continue
        try:
            data = encode(event["frame"])
        except (ProtocolError, KeyError, TypeError, ValueError) as exc:
            log(f"board sent a frame that does not encode ({exc!r}): {text[:120]}")
            yield "zz"                        # counted by publish.py as "not a frame line"
            continue
        rssi = event.get("rssi")
        snr = event.get("snr")
        yield " ".join(str(x) for x in (data.hex(), rssi, snr) if x is not None)


def set_board_time(link, now: Callable[[], float] = time.time) -> None:
    """Give the Gateway board the PC's time (the PC's clock is NTP-synced). The board puts it
    in every ACK as gw_time, so the nodes set their clocks from it (contract section 5.5:
    the network's clock comes from the receiving device, and only from a synced clock).
    Without it the board's ACKs carry whatever its RTC holds, and nodes take a wrong time."""
    link.write(f"time {int(now())}\n".encode("ascii"))
    link.flush()


def serial_lines(port: str, baud: int = BAUD, set_time: bool = True, opener=None,
                 sleep: Callable[[float], None] = time.sleep, log: Callable[[str], None] = print,
                 retry_s: float = 2.0, on_tick: Callable[[object], None] | None = None
                 ) -> Iterator[str]:
    """Lines from a serial port, until Ctrl+C. Needs pyserial (gateway/requirements.txt).
    set_time: give the board the PC's time each time the port opens (set_board_time).
    on_tick: called with the open port after every read, at least once a second (the read
    times out after 1 s), so it can write commands to the board, e.g. the poll (polling.py).

    If the board disappears (USB cable pulled, board reset), the generator keeps the caller
    running: it says so, retries every retry_s seconds, and carries on from the same loop, so
    frames held or queued in publish.py are not lost. Only a port that cannot be opened at the
    very start is an error. opener is for tests (default: pyserial)."""
    if opener is None:
        try:
            import serial  # pyserial
        except ImportError:
            raise SystemExit("pyserial is missing: python -m pip install -r gateway/requirements.txt")
        errors = (serial.SerialException, OSError)
        opener = lambda: serial.Serial(port, baud, timeout=1)  # noqa: E731
    else:
        errors = (OSError,)
    try:
        link = opener()
    except errors as exc:
        raise SystemExit(f"cannot open {port}: {exc}\n"
                         "Is the board plugged in, and is no other program (e.g. a serial "
                         "monitor) using the port?")
    while True:
        partial = b""
        try:
            with link:
                if set_time:
                    sleep(2)      # opening the port can restart the board: let it boot first
                    set_board_time(link)
                while True:
                    # readline() gives up after the 1 s timeout and returns what it has so far:
                    # b"", or HALF a line when the board pauses mid-line. Keep the half until
                    # its "\n" comes (SCRUM-47: on 29.11 and 30.11, 6 frames were lost because
                    # each half was taken for a whole line and failed to parse).
                    raw = link.readline()
                    if on_tick is not None:
                        on_tick(link)         # every read, timeouts too: the poll keeps time
                    if not raw:
                        continue
                    if not raw.endswith(b"\n"):
                        partial += raw
                        if len(partial) > MAX_LINE_BYTES:
                            log(f"board sent {len(partial)} bytes with no end of line; dropped")
                            partial = b""
                        continue
                    line, partial = partial + raw, b""
                    yield line.decode("utf-8", errors="replace")
        except errors as exc:
            cut = f" (a {len(partial)}-byte half line is dropped)" if partial else ""
            log(f"board on {port} lost ({exc}); reconnecting every {retry_s:g} s, "
                f"frames already received are kept{cut}")
        while True:
            sleep(retry_s)
            try:
                link = opener()
            except errors:
                continue
            log(f"board on {port} back")
            break
