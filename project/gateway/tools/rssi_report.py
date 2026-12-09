#!/usr/bin/env python3
"""
rssi_report.py - results of the RSSI test (polling demo, contract v0.2 DRAFT, PR #53).

The Gateway polls every 20 s, each node answers after its own delay, and every answer carries
the signal measured on both sides: `rssi`/`snr` at the Gateway, `node_rssi`/`node_snr` at the
node. The nodes are moved away step by step; a points file says when they stood where.
This tool puts the two together: per distance and per node, how many polls were answered and
what signal was measured on each side.

    python gateway/tools/rssi_report.py usb.jsonl --points points.csv --date 2026-12-10
    python gateway/tools/rssi_report.py mqtt.log --points points.csv --date 2026-12-10
    python gateway/tools/rssi_report.py mqtt.log --points points.csv --date 2026-12-10 \\
        --csv results.csv --plot rssi.png

Messages: any text file with one JSON object per line. The Gateway's USB log alone is enough
(publish.py --serial ... --poll-interval 20 --log usb.jsonl): it holds every poll issued and
every POLL_RESPONSE with both sides' RSSI/SNR. v0.2 messages also work: the MQTT recording
(`topic {json}`) or publish.py's dry-run print.

Points file (CSV, header row), one row per stop:

    distance_m,start,end,note
    5,10:02,10:04,
    10,10:05:30,10:07:30,behind the fence

start/end are local times (--tz, default Asia/Jerusalem) on --date, or full ISO times.
A message belongs to a stop when the Gateway received it between start and end.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timezone
from zoneinfo import ZoneInfo


@dataclass
class Stop:
    distance_m: float
    start: datetime
    end: datetime
    note: str = ""


@dataclass
class Cell:
    """One node at one stop."""
    rssi: list = field(default_factory=list)        # at the Gateway
    snr: list = field(default_factory=list)
    node_rssi: list = field(default_factory=list)   # at the node
    node_snr: list = field(default_factory=list)
    battery: list = field(default_factory=list)
    name: str = ""

    @property
    def answers(self) -> int:
        return len(self.rssi)


def parse_ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def from_usb_log(event: dict) -> dict | None:
    """A line of the Gateway's USB log (publish.py --log) as a v0.2-like message, or None.
    `poll_issued` is written by publish.py for each poll; an `rx` line with a POLL_RESPONSE
    frame is the board's report of an answer (rx_unix = the board's clock, set from the PC)."""
    kind = event.get("event")
    if kind == "poll_issued":
        return {"type": "poll", "poll_id": event.get("poll_id"), "sent_ts": event.get("sent_ts")}
    frame = event.get("frame") or {}
    if kind != "rx" or frame.get("type") != "POLL_RESPONSE" or event.get("rx_unix") is None:
        return None
    body = frame.get("body") or {}
    q4 = body.get("node_snr_q4")
    pct = body.get("battery_pct")
    return {"type": "poll_response", "device_id": frame.get("device_id"),
            "poll_id": body.get("poll_id"),
            "gw_received_at": datetime.fromtimestamp(event["rx_unix"], timezone.utc).isoformat(),
            "rssi": event.get("rssi"), "snr": event.get("snr"),
            "node_rssi": body.get("node_rssi"), "node_snr": q4 / 4 if q4 is not None else None,
            "percentage": None if pct in (None, 255) else pct}


def read_messages(lines) -> tuple[list[dict], list[dict]]:
    """(polls, answers) from lines that each carry one JSON object: v0.2 messages (MQTT
    recording, dry-run print) or the Gateway's USB log (publish.py --log)."""
    polls, answers = [], []
    for line in lines:
        start = line.find("{")
        if start < 0:
            continue
        try:
            msg = json.loads(line[start:])
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict):
            continue
        if "event" in msg:
            msg = from_usb_log(msg)
            if msg is None:
                continue
        if msg.get("type") == "poll" and msg.get("sent_ts"):
            polls.append(msg)
        elif msg.get("type") == "poll_response" and "gw_received_at" in msg:
            answers.append(msg)
    return polls, answers


def read_points(rows, day: date | None, tz: ZoneInfo) -> list[Stop]:
    def when(text: str) -> datetime:
        text = text.strip()
        if "T" in text or "-" in text:
            value = parse_ts(text)
            return value if value.tzinfo else value.replace(tzinfo=tz)
        if day is None:
            raise SystemExit(f"points: time {text!r} has no date, so --date is needed")
        return datetime.combine(day, dtime.fromisoformat(text), tz)

    stops = []
    for row in rows:
        if not (row.get("distance_m") or "").strip():
            continue
        stop = Stop(float(row["distance_m"]), when(row["start"]), when(row["end"]),
                    (row.get("note") or "").strip())
        if stop.end <= stop.start:
            raise SystemExit(f"points: stop at {stop.distance_m:g} m ends before it starts")
        stops.append(stop)
    stops.sort(key=lambda s: s.start)
    for a, b in zip(stops, stops[1:]):
        if b.start < a.end:
            raise SystemExit(f"points: stops at {a.distance_m:g} m and {b.distance_m:g} m overlap")
    return stops


def build(polls: list[dict], answers: list[dict], stops: list[Stop]):
    """Per stop: polls sent in it, and a Cell per node. Plus the answers outside every stop."""
    nodes: list[str] = []
    table = []
    for stop in stops:
        sent = sum(1 for p in polls if stop.start <= parse_ts(p["sent_ts"]) < stop.end)
        table.append((stop, sent, {}))
    outside = 0
    for a in sorted(answers, key=lambda m: m["gw_received_at"]):
        rx = parse_ts(a["gw_received_at"])
        device = a["device_id"]
        if device not in nodes:
            nodes.append(device)
        for stop, _sent, cells in table:
            if stop.start <= rx < stop.end:
                cell = cells.setdefault(device, Cell())
                cell.rssi.append(a["rssi"])
                cell.snr.append(a["snr"])
                if a.get("node_rssi") is not None:
                    cell.node_rssi.append(a["node_rssi"])
                if a.get("node_snr") is not None:
                    cell.node_snr.append(a["node_snr"])
                if a.get("percentage") is not None:
                    cell.battery.append(a["percentage"])
                cell.name = a.get("name") or cell.name
                break
        else:
            outside += 1
    return nodes, table, outside


def mean(values):
    return statistics.fmean(values) if values else None


def fmt(value, digits=0):
    if value is None:
        return "–"
    return f"{value:.{digits}f}" if digits else f"{round(value):d}"


def markdown(nodes, table, names) -> str:
    def label(d):
        return names.get(d) or d

    out = []
    for title, key in (("RSSI at the Gateway (dBm), on each node's answer", "rssi"),
                       ("RSSI at the node (dBm), on the Gateway's poll", "node_rssi"),
                       ("SNR at the Gateway (dB)", "snr"),
                       ("SNR at the node (dB)", "node_snr")):
        digits = 1 if "snr" in key else 0
        out.append(f"**{title}** (mean; min–max)\n")
        out.append("| Distance (m) | " + " | ".join(label(d) for d in nodes) + " |")
        out.append("|---:|" + "---:|" * len(nodes))
        for stop, _sent, cells in table:
            row = []
            for d in nodes:
                vals = getattr(cells.get(d, Cell()), key)
                row.append(f"{fmt(mean(vals), digits)} ({fmt(min(vals), digits)}–"
                           f"{fmt(max(vals), digits)})" if vals else "–")
            out.append(f"| {stop.distance_m:g} | " + " | ".join(row) + " |")
        out.append("")
    out.append("**Answered polls**\n")
    out.append("| Distance (m) | Polls sent | " + " | ".join(label(d) for d in nodes) + " |")
    out.append("|---:|---:|" + "---:|" * len(nodes))
    for stop, sent, cells in table:
        row = []
        for d in nodes:
            n = cells.get(d, Cell()).answers
            row.append(f"{n}/{sent} ({100 * n / sent:.0f}%)" if sent else f"{n}/0")
        out.append(f"| {stop.distance_m:g} | {sent} | " + " | ".join(row) + " |")
    return "\n".join(out) + "\n"


def write_csv(path, nodes, table) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["distance_m", "device_id", "name", "polls_sent", "answers",
                    "rssi_mean", "rssi_min", "rssi_max", "snr_mean",
                    "node_rssi_mean", "node_rssi_min", "node_rssi_max", "node_snr_mean",
                    "battery_pct_last"])
        for stop, sent, cells in table:
            for d in nodes:
                c = cells.get(d, Cell())

                def r(v, digits=1):
                    return "" if v is None else round(v, digits)
                w.writerow([stop.distance_m, d, c.name, sent, c.answers,
                            r(mean(c.rssi)), r(min(c.rssi, default=None)),
                            r(max(c.rssi, default=None)), r(mean(c.snr), 2),
                            r(mean(c.node_rssi)), r(min(c.node_rssi, default=None)),
                            r(max(c.node_rssi, default=None)), r(mean(c.node_snr), 2),
                            c.battery[-1] if c.battery else ""])


def plot(path, nodes, table, names) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        raise SystemExit("--plot needs matplotlib (pip install matplotlib)")
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for i, d in enumerate(nodes):
        color = f"C{i}"
        for key, style, side in (("rssi", "-o", "at Gateway"), ("node_rssi", "--s", "at node")):
            xs, ys = [], []
            for stop, _sent, cells in table:
                v = mean(getattr(cells.get(d, Cell()), key))
                if v is not None:
                    xs.append(stop.distance_m)
                    ys.append(v)
            if xs:
                ax.plot(xs, ys, style, color=color, label=f"{names.get(d) or d}, {side}")
    ax.set_xlabel("Distance from the Gateway (m)")
    ax.set_ylabel("RSSI (dBm)")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=150)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("messages", help="file with the v0.2 poll and poll_response messages")
    ap.add_argument("--points", required=True, help="CSV: distance_m,start,end[,note]")
    ap.add_argument("--date", type=date.fromisoformat, help="day of the test, for HH:MM times")
    ap.add_argument("--tz", default="Asia/Jerusalem", help="time zone of the points file")
    ap.add_argument("--csv", help="also write one row per distance and node")
    ap.add_argument("--plot", help="also draw RSSI against distance to this PNG (matplotlib)")
    args = ap.parse_args(argv)

    with open(args.messages, encoding="utf-8", errors="replace") as f:
        polls, answers = read_messages(f)
    with open(args.points, newline="", encoding="utf-8-sig") as f:
        stops = read_points(csv.DictReader(f), args.date, ZoneInfo(args.tz))
    if not stops:
        raise SystemExit("points: no stops")
    nodes, table, outside = build(polls, answers, stops)
    names = {a["device_id"]: a["name"] for a in answers if a.get("name")}

    print(f"{len(polls)} polls, {len(answers)} answers from {len(nodes)} node(s), "
          f"{len(stops)} stops; {outside} answers fell outside every stop (moving)\n")
    print(markdown(nodes, table, names))
    if args.csv:
        write_csv(args.csv, nodes, table)
        print(f"wrote {args.csv}")
    if args.plot:
        plot(args.plot, nodes, table, names)
        print(f"wrote {args.plot}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
