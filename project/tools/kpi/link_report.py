"""link_report.py - radio delivery, signal and range from the Gateway board's USB log.

The Gateway board (firmware from mesh_test_sink) prints one JSON line per frame it accepts,
with the frame's epoch and seq, RSSI, SNR, hops and receive time. That log sees every frame
type, so it is where delivery is counted (MQTT `seq_num` gaps are not losses: a node's seq
also advances on frames with no MQTT topic, on retries and on ACKs).

    python tools/kpi/link_report.py usb-2026-11-29.jsonl
    python tools/kpi/link_report.py usb-2026-11-29.jsonl --points points.csv --csv out.csv

Input: the raw lines kept by `gateway/publish.py --serial … --log FILE`, a saved
`pio device monitor` output, or a capture file whose lines are JSON objects with a "line"
field. Anything that is not a sink `rx` event is ignored.

Points file (optional, CSV with a header): point, distance_m, start, end. start and end are
"YYYY-MM-DD HH:MM[:SS]" in local time (see --utc-offset) or Unix seconds. Frames are placed
in a point by their receive time `rx_unix`, so the board's clock must be set (publish.py
does it, or type `time <unix>` on the board).

Delivery per node and point = frames received / (received + missing), where missing are
seq gaps between two frames of the same epoch that both arrived inside that point. Frames
lost while walking between points do not count against either point. This is frame
delivery on the radio link, the quantity the range KPI needs (spec 004: longest
node-Gateway distance with at least 90 % delivery).
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone


@dataclass
class Rx:
    """One frame the Gateway board accepted."""

    device_id: str
    type: str
    epoch: int
    seq: int
    rssi: float
    snr: float
    hops: int | None  # None: direct-routed frame of unknown path length
    rx_unix: int      # 0 when the board's clock was not set
    rx_ms: int
    timestamp: int    # the node's send time, 0 = unknown


@dataclass
class Point:
    name: str
    distance_m: float | None
    start: int
    end: int


@dataclass
class LinkStats:
    point: str
    distance_m: float | None
    device_id: str
    received: int = 0
    missing: int = 0
    rssi: list = field(default_factory=list)
    snr: list = field(default_factory=list)
    hops: set = field(default_factory=set)
    latency_s: list = field(default_factory=list)

    @property
    def delivery(self) -> float | None:
        total = self.received + self.missing
        return None if total == 0 else 100.0 * self.received / total


def parse_rx(line: str) -> Rx | None:
    """One sink `rx` event from a raw or wrapped log line, else None."""
    text = line.strip()
    if not text.startswith("{"):
        return None
    try:
        event = json.loads(text)
    except json.JSONDecodeError:
        return None
    if "line" in event and "event" not in event:  # capture file: {"t":…, "board":…, "line": …}
        return parse_rx(event["line"]) if isinstance(event["line"], str) else None
    if event.get("event") != "rx" or not isinstance(event.get("frame"), dict):
        return None
    frame = event["frame"]
    try:
        return Rx(device_id=frame["device_id"], type=frame["type"], epoch=int(frame["epoch"]),
                  seq=int(frame["seq"]), rssi=float(event["rssi"]), snr=float(event["snr"]),
                  hops=None if event.get("hops") is None else int(event["hops"]),
                  rx_unix=int(event.get("rx_unix") or 0), rx_ms=int(event.get("rx_ms") or 0),
                  timestamp=int(frame.get("timestamp") or 0))
    except (KeyError, TypeError, ValueError):
        return None


def parse_time(text: str, utc_offset: timedelta) -> int:
    text = text.strip()
    if text.isdigit():
        return int(text)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            local = datetime.strptime(text, fmt)
            return int(local.replace(tzinfo=timezone(utc_offset)).timestamp())
        except ValueError:
            pass
    raise ValueError(f"time {text!r}: use 'YYYY-MM-DD HH:MM[:SS]' or Unix seconds")


def read_points(path: str, utc_offset: timedelta) -> list[Point]:
    points = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            distance = row.get("distance_m", "").strip()
            points.append(Point(name=row["point"].strip(),
                                distance_m=float(distance) if distance else None,
                                start=parse_time(row["start"], utc_offset),
                                end=parse_time(row["end"], utc_offset)))
    return points


def point_of(rx: Rx, points: list[Point]) -> Point | None:
    for p in points:
        if p.start <= rx.rx_unix <= p.end:
            return p
    return None


def link_stats(frames: list[Rx], points: list[Point] | None) -> tuple[list[LinkStats], list[str]]:
    """Per (point, node) delivery and signal. Without points, the whole log is one window."""
    warnings = []
    if points and not any(f.rx_unix for f in frames):
        warnings.append("the board's clock was never set (rx_unix = 0), so frames cannot be placed in "
                        "points: reporting the whole log as one window")
        points = None
    whole = Point(name="all", distance_m=None, start=0, end=2**62)
    stats: dict[tuple[str, str], LinkStats] = {}
    last: dict[str, tuple[Point | None, Rx]] = {}  # per node: the previous frame and its point
    for rx in frames:  # in log order, which is receive order
        p = point_of(rx, points) if points else whole
        prev = last.get(rx.device_id)
        last[rx.device_id] = (p, rx)
        if p is None:
            continue  # between points
        s = stats.setdefault((p.name, rx.device_id), LinkStats(p.name, p.distance_m, rx.device_id))
        s.received += 1
        s.rssi.append(rx.rssi)
        s.snr.append(rx.snr)
        if rx.hops is not None:
            s.hops.add(rx.hops)
        if rx.timestamp and rx.rx_unix:
            s.latency_s.append(rx.rx_unix - rx.timestamp)
        if prev is not None:
            prev_point, prev_rx = prev
            same_window = prev_point is p
            if same_window and prev_rx.epoch == rx.epoch and rx.seq > prev_rx.seq:
                s.missing += rx.seq - prev_rx.seq - 1
    order = {p.name: i for i, p in enumerate(points)} if points else {"all": 0}
    rows = sorted(stats.values(), key=lambda s: (order.get(s.point, 99), s.device_id))
    return rows, warnings


def range_kpi(rows: list[LinkStats], min_delivery: float) -> LinkStats | None:
    """The farthest point where a node reached min_delivery, or None."""
    good = [r for r in rows if r.distance_m is not None and r.delivery is not None and r.delivery >= min_delivery]
    return max(good, key=lambda r: r.distance_m) if good else None


def fmt(values: list, digits: int = 1) -> str:
    if not values:
        return "–"
    return f"{statistics.mean(values):.{digits}f} ({min(values):.{digits}f})"


def markdown(rows: list[LinkStats], min_delivery: float) -> str:
    out = ["| Point | Distance (m) | Node | Received | Missing | Delivery | RSSI dBm avg (min) | "
           "SNR dB avg (min) | Hops | Latency s (median) |",
           "|---|---:|---|---:|---:|---:|---:|---:|---|---:|"]
    for r in rows:
        delivery = "–" if r.delivery is None else f"{r.delivery:.1f} %"
        latency = f"{statistics.median(r.latency_s):.0f}" if r.latency_s else "–"
        hops = ",".join(str(h) for h in sorted(r.hops)) or "?"
        distance = "–" if r.distance_m is None else f"{r.distance_m:g}"
        out.append(f"| {r.point} | {distance} | {r.device_id} | {r.received} | {r.missing} | {delivery} | "
                   f"{fmt(r.rssi)} | {fmt(r.snr, 2)} | {hops} | {latency} |")
    best = range_kpi(rows, min_delivery)
    out.append("")
    if all(r.distance_m is None for r in rows):
        out.append("Range KPI: needs a points file with distances (--points).")
    elif best is None:
        out.append(f"Range KPI: no point with a distance reached {min_delivery:g} % delivery.")
    else:
        out.append(f"Range KPI: **{best.distance_m:g} m**, the farthest point with at least {min_delivery:g} % "
                   f"delivery ({best.point}, node {best.device_id}, {best.delivery:.1f} %).")
    return "\n".join(out)


def write_csv(rows: list[LinkStats], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["point", "distance_m", "device_id", "received", "missing", "delivery_pct", "rssi_avg",
                    "rssi_min", "snr_avg", "snr_min", "hops", "latency_median_s"])
        for r in rows:
            w.writerow([r.point, r.distance_m if r.distance_m is not None else "", r.device_id, r.received,
                        r.missing, "" if r.delivery is None else f"{r.delivery:.2f}",
                        f"{statistics.mean(r.rssi):.2f}" if r.rssi else "", min(r.rssi) if r.rssi else "",
                        f"{statistics.mean(r.snr):.2f}" if r.snr else "", min(r.snr) if r.snr else "",
                        ";".join(str(h) for h in sorted(r.hops)),
                        f"{statistics.median(r.latency_s):.0f}" if r.latency_s else ""])


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Delivery, signal and range from the Gateway board's USB log.")
    ap.add_argument("log", help="raw USB lines of the Gateway board (publish.py --log)")
    ap.add_argument("--points", help="CSV: point, distance_m, start, end")
    ap.add_argument("--utc-offset", default="+02:00", help="local time zone of the points file (default +02:00)")
    ap.add_argument("--min-delivery", type=float, default=90.0, help="range KPI threshold in %% (default 90)")
    ap.add_argument("--csv", help="also write the table as CSV")
    args = ap.parse_args(argv)

    sign = -1 if args.utc_offset.startswith("-") else 1
    hours, minutes = args.utc_offset.lstrip("+-").split(":")
    offset = sign * timedelta(hours=int(hours), minutes=int(minutes))

    with open(args.log, encoding="utf-8", errors="replace") as f:
        frames = [rx for rx in (parse_rx(line) for line in f) if rx is not None]
    if not frames:
        print("no sink rx lines in the log")
        return 1
    points = read_points(args.points, offset) if args.points else None
    rows, warnings = link_stats(frames, points)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    print(f"{len(frames)} frames from {len({f.device_id for f in frames})} node(s)\n")
    print(markdown(rows, args.min_delivery))
    if args.csv:
        write_csv(rows, args.csv)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
