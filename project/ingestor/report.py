"""KPI and audit reports from stored raw rows (contracts/cli.md section 1, research R14).

Run inside the stack:
    docker compose -f docker/docker-compose.yml exec data-ingestor python -m ingestor.report <command> ...

Commands: delivery (reporting rate at HQ: LOCATION cycles received / expected; NOT the radio PDR,
which comes from tools/kpi/link_report.py on the Gateway USB log), latency (p50/p95), stats
(rolling window), audit,
tags (tag sightings for the field-test KPIs, spec 005 FR-045), sensors (node sensor readings, US11),
polls (per node: polls answered / missed, delay and RSSI/SNR medians; contract v0.2 DRAFT, SCRUM-57).
Exit codes: 0 success, 2 bad arguments, 3 database unreachable.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from ingestor import config
from ingestor.analytics.cycles import location_cycles, totals
from ingestor.analytics.polls import SUMMARY_COLUMNS as POLL_SUMMARY_COLUMNS, poll_summary
from ingestor.analytics.stats import METRICS, percentiles, summarize, window_stats
from ingestor.names import Names
from ingestor.storage.base import AuditEvent, StorageError, StorageUnavailable, TelemetryRepository


class ArgError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # exit code 2 without SystemExit, so tests can call main()
        raise ArgError(message)


def parse_time(text: str) -> datetime:
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an ISO-8601 time: {text!r}")
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def build_parser() -> _Parser:
    ap = _Parser(prog="python -m ingestor.report", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def common(p, since_required=True, device=True):
        if since_required is not None:
            p.add_argument("--since", type=parse_time, required=since_required)
            p.add_argument("--until", type=parse_time, default=None, help="default: now")
        if device:
            p.add_argument("--device", default=None)
        p.add_argument("--format", choices=("table", "csv"), default="table")

    p = sub.add_parser("delivery", help="per node: LOCATION cycles received / expected (reporting rate at HQ)")
    common(p)
    p.add_argument("--interval-s", type=float, default=config.LOCATION_INTERVAL_S,
                   help=f"report interval of the nodes in seconds (default {config.LOCATION_INTERVAL_S:g}, the field test)")
    common(sub.add_parser("latency", help="per-node latency statistics"))
    p = sub.add_parser("stats", help="current rolling statistics of one node")
    p.add_argument("--device", required=True)
    common(p, since_required=None, device=False)
    p = sub.add_parser("audit", help="audit trail entries")
    common(p)
    p.add_argument("--type", dest="event_type", choices=[e.value for e in AuditEvent])
    p = sub.add_parser("sensors", help="sensor readings (every reading, or --latest per node and sensor_id)")
    common(p)
    p.add_argument("--latest", action="store_true", help="only the newest reading of each node and sensor_id")
    p = sub.add_parser("tags", help="tag sightings (every message, or --latest per tag)")
    common(p)
    p.add_argument("--tag", default=None, help="one tag_id (8 hex digits)")
    p.add_argument("--latest", action="store_true", help="only the newest sighting of each tag")
    p = sub.add_parser("polls", help="v0.2 DRAFT: per node polls answered / missed, delay and RSSI/SNR medians")
    common(p)
    p.add_argument("--answers", action="store_true", help="every stored answer instead of the per-node summary")
    p = sub.add_parser("export", help="export FT-01 §8 evidence CSVs and per-node summary to a folder")
    p.add_argument("--since", type=parse_time, required=True)
    p.add_argument("--until", type=parse_time, default=None, help="default: now")
    p.add_argument("--device", default=None)
    p.add_argument("--out", type=Path, required=True, help="output directory for CSVs and summary")
    p.add_argument("--names", type=Path, default=None,
                   help="names file of tags and nodes (SCRUM-50); default: $SOLARIS_NAMES_FILE, else no names")
    return ap


def render(header: list[str], rows: list[list], fmt: str, numeric_from: int = 1) -> str:
    cells = [[("" if v is None else str(v)) for v in r] for r in rows]
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(header)
        w.writerows(cells)
        return buf.getvalue()
    widths = [max(len(str(h)), *(len(r[i]) for r in cells)) if cells else len(h) for i, h in enumerate(header)]
    out = []
    for r in [header, *cells]:
        out.append("  ".join(str(v).ljust(widths[i]) if i < numeric_from else str(v).rjust(widths[i])
                             for i, v in enumerate(r)).rstrip())
    return "\n".join(out) + "\n"


def _fmt(value, digits: int):
    return None if value is None else f"{value:.{digits}f}"


# --- commands -------------------------------------------------------------------------------------

DELIVERY_NOTE = ("reporting_rate = LOCATION report cycles received / expected at --interval-s, by the node's "
                 "timestamp (the reporting rate at HQ). It is not the radio PDR: the official field-test PDR is "
                 "tools/kpi/link_report.py on the Gateway USB log (publish.py --log). seq_skipped counts seq_num "
                 "values skipped (INFO seq_gap), which are not lost messages (contract v0.1 section 5.5, #29).")


def cmd_delivery(repo: TelemetryRepository, a) -> str:
    """Spec 005 FR-071: per node LOCATION cycles, plus messages received, seq values skipped and
    uncountable messages. Late frames (held, or a burst after an outage) are read by arrival from
    ``since`` on and counted in the cycle of their own timestamp."""
    locs = [r for r in repo.records(since=a.since, msg_type="location")
            if a.device is None or r.device_id == a.device]
    cycles = {c.device_id: c for c in location_cycles(locs, a.since, a.until, a.interval_s)}
    counts = {d.device_id: d for d in repo.delivery_counts(a.since, a.until, device_id=a.device)}
    header = ["device_id", "location_msgs", "cycles_received", "cycles_expected", "reporting_rate",
              "received", "seq_skipped", "uncountable"]
    rows, all_counts = [], [0, 0, 0]
    for dev in sorted(set(cycles) | set(counts)):
        c, d = cycles.get(dev), counts.get(dev)
        rec, skip, unc = (d.received, d.missing, d.uncountable) if d else (0, 0, 0)
        all_counts = [all_counts[0] + rec, all_counts[1] + skip, all_counts[2] + unc]
        rows.append([dev, c.location_msgs if c else 0, c.cycles_received if c else 0, c.cycles_expected if c else 0,
                     _fmt(c.rate, 4) if c else None, rec, skip, unc])
    t = totals(list(cycles.values()))
    rows.append(["TOTAL", t.location_msgs, t.cycles_received, t.cycles_expected, _fmt(t.rate, 4), *all_counts])
    out = render(header, rows, a.format)
    if a.format == "csv":
        print(DELIVERY_NOTE, file=sys.stderr)
        return out
    return out + f"\nInterval {a.interval_s:g} s. " + DELIVERY_NOTE + "\n"


def _latency_row(name: str, values: list[float]) -> list:
    s, p = window_stats(values), percentiles(values)
    return [name, s["count"], *(_fmt(v, 3) for v in (s["mean"], s["min"], s["max"], p["p50"], p["p95"]))]


def cmd_latency(repo: TelemetryRepository, a) -> str:
    per_node = repo.latency_values(a.since, a.until, device_id=a.device)
    rows = [_latency_row(d, v) for d, v in sorted(per_node.items())]
    rows.append(_latency_row("ALL", [x for v in per_node.values() for x in v]))
    return render(["device_id", "count", "mean_s", "min_s", "max_s", "p50_s", "p95_s"], rows, a.format)


def cmd_stats(repo: TelemetryRepository, a) -> str:
    """The same window the live service scores against: last WINDOW_SIZE values per metric."""
    rows = []
    for metric in METRICS:
        s = summarize(repo.recent_values(a.device, metric, config.WINDOW_SIZE), metric)
        rows.append([metric, s["count"], *(_fmt(s.get(k), 4) for k in
                                           ("mean", "min", "max", "std", "p50", "p95", "latest", "scaled"))])
    return render(["metric", "count", "mean", "min", "max", "std", "p50", "p95", "latest", "scaled"], rows, a.format)


def cmd_audit(repo: TelemetryRepository, a) -> str:
    rows = [[iso(e.occurred_at), e.event_type.value, e.severity.value, e.device_id,
             json.dumps(e.details, separators=(",", ":"), sort_keys=True)]
            for e in repo.audit_entries(device_id=a.device, event_type=a.event_type, since=a.since, until=a.until)]
    return render(["occurred_at", "event_type", "severity", "device_id", "details"], rows, a.format,
                  numeric_from=99)


TAG_HEADER = ["received_at", "timestamp", "tag_id", "heard_by", "lat", "lon", "accuracy_m", "rssi", "hops",
              "path", "seq_num", "gw_received_at", "frame_repeat", "timestamp_source"]


def cmd_tags(repo: TelemetryRepository, a) -> str:
    """Tag detection and placement KPIs (spec 004): --device filters on the hearing node."""
    rows = [[iso(t.received_at), iso(t.timestamp), t.tag_id, t.heard_by, t.lat, t.lon, t.accuracy_m, t.rssi,
             t.hops, t.path, t.seq_num, iso(t.gw_received_at) if t.gw_received_at else None,
             "true" if t.frame_repeat else "false", t.timestamp_source]
            for t in repo.tag_sightings(a.since, a.until, tag_id=a.tag, heard_by=a.device, latest=a.latest)]
    return render(TAG_HEADER, rows, a.format, numeric_from=99)


SENSOR_HEADER = ["received_at", "timestamp", "device_id", "sensor_id", "name", "value", "unit", "seq_num"]
# export only (SCRUM-50): the display name next to each id; the tags/sensors commands keep their columns
EXPORT_TAG_HEADER = ["received_at", "timestamp", "tag_id", "tag_name", "heard_by", "heard_by_name", *TAG_HEADER[4:]]
EXPORT_SENSOR_HEADER = ["received_at", "timestamp", "device_id", "device_name", *SENSOR_HEADER[3:]]


def cmd_sensors(repo: TelemetryRepository, a) -> str:
    """Node sensor readings (contract section 3.6, specs/005 US11); an empty value = failed read."""
    rows = [[iso(r.received_at), iso(r.timestamp), r.device_id, r.sensor_id, r.name,
             None if r.value is None else f"{r.value:g}", r.unit, r.seq_num]
            for r in repo.sensor_readings(a.since, a.until, device_id=a.device, latest=a.latest)]
    return render(SENSOR_HEADER, rows, a.format, numeric_from=99)


POLL_HEADER = ["received_at", "gateway_id", "poll_id", "sent_ts", "interval_s", "timestamp_source", "extra_data"]
POLL_RESPONSE_HEADER = ["received_at", "device_id", "name", "poll_id", "poll_sent_ts", "gateway_id", "response_delay_ms",
                        "rssi", "snr", "node_rssi", "node_snr", "percentage", "gw_received_at", "timestamp",
                        "timestamp_source", "seq_num", "poll_ref", "extra_data"]
POLLS_NOTE = ("Contract v0.2 is a DRAFT (PR #53). A node is counted per Gateway from the first poll of it that it "
              "answered, against the polls whose match window (2 x interval_s) closed before --until; unmatched "
              "answers (no stored poll) are not counted as answered.")


def _json(d: dict | None) -> str:
    return json.dumps(d or {}, separators=(",", ":"), sort_keys=True)


def _poll_rows(polls) -> list[list]:
    return [[iso(p.received_at), p.gateway_id, p.poll_id, iso(p.sent_ts), f"{p.interval_s:g}", p.timestamp_source,
             _json(p.extra_data)] for p in polls]


def _poll_response_rows(answers, polls_by_id: dict) -> list[list]:
    rows = []
    for r in answers:
        p = polls_by_id.get(r.poll_ref)
        rows.append([iso(r.received_at), r.device_id, r.name, r.poll_id, iso(p.sent_ts) if p else None,
                     p.gateway_id if p else None, r.response_delay_ms, r.rssi, f"{r.snr:g}", r.node_rssi,
                     None if r.node_snr is None else f"{r.node_snr:g}",
                     None if r.percentage is None else f"{r.percentage:g}", iso(r.gw_received_at), iso(r.timestamp),
                     r.timestamp_source, r.seq_num, r.poll_ref, _json(r.extra_data)])
    return rows


def cmd_polls(repo: TelemetryRepository, a) -> str:
    """Contract v0.2 DRAFT (SCRUM-57): --device filters on the answering node."""
    polls = repo.polls(a.since, a.until)
    answers = repo.poll_responses(a.since, a.until, device_id=a.device)
    if a.answers:
        return render(POLL_RESPONSE_HEADER, _poll_response_rows(answers, {p.id: p for p in polls}), a.format,
                      numeric_from=99)
    summary = poll_summary(polls, answers, a.until)
    rows = [[dev, *(s[c] for c in POLL_SUMMARY_COLUMNS)] for dev, s in summary.items()]
    out = render(["device_id", *POLL_SUMMARY_COLUMNS], rows, a.format, numeric_from=2)
    if a.format == "csv":
        print(POLLS_NOTE, file=sys.stderr)
        return out
    return out + f"\n{len(polls)} poll(s) in the window. " + POLLS_NOTE + "\n"


# Expected edge_demo sensor_ids (edge/docs/field-demo.md, FT-01 F03): 20 channels per node.
EDGE_DEMO_SENSOR_IDS = (1, 2, 3, 4, 10, 11, 12, 13, 20, 21, 22, 23, 24, 25, 26, 27, 30, 31, 32, 33)


def _write_csv(path: Path, header: list[str], rows: list[list]) -> int:
    path.write_text(render(header, rows, "csv"), encoding="utf-8")
    return len(rows)


def cmd_export(repo: TelemetryRepository, a) -> str:
    """FT-01 §8 evidence export: CSV per telemetry/audit kind + per-node summary."""
    out_dir: Path = a.out
    out_dir.mkdir(parents=True, exist_ok=True)
    # display names next to the ids (SCRUM-50): the name valid at the row's received_at
    names_path = a.names or (Path(os.environ["SOLARIS_NAMES_FILE"]) if os.environ.get("SOLARIS_NAMES_FILE") else None)
    names = Names.load(names_path)

    def node_name(dev: str | None, when: datetime | None) -> str | None:
        return names.at("node", dev, when)

    all_recs = [r for r in repo.records(since=a.since, until=a.until, device_id=a.device)]
    locs = [r for r in all_recs if r.msg_type == "location"]
    bats = [r for r in all_recs if r.msg_type == "battery"]
    hbs = [r for r in all_recs if r.msg_type == "heartbeat"]
    tags = repo.tag_sightings(a.since, a.until, heard_by=a.device, latest=False)
    sensors = repo.sensor_readings(a.since, a.until, device_id=a.device, latest=False)
    audits = repo.audit_entries(device_id=a.device, since=a.since, until=a.until)
    rejected = [e for e in audits if e.event_type == AuditEvent.MESSAGE_REJECTED]
    polls = repo.polls(a.since, a.until)
    answers = repo.poll_responses(a.since, a.until, device_id=a.device)

    def _extra_json(d: dict | None) -> str:
        return json.dumps(d or {}, separators=(",", ":"), sort_keys=True)

    counts = {
        "positions.csv": _write_csv(
            out_dir / "positions.csv",
            ["received_at", "timestamp", "device_id", "device_name", "lat", "lon", "location_age_sec",
             "seq_num", "gw_received_at", "timestamp_source", "extra_data"],
            [[iso(r.received_at), iso(r.timestamp), r.device_id, node_name(r.device_id, r.received_at), r.lat, r.lon,
              r.location_age_sec,
              r.seq_num, iso(r.gw_received_at) if r.gw_received_at else None, r.timestamp_source,
              _extra_json(r.extra_data)] for r in locs],
        ),
        "tag_sightings.csv": _write_csv(
            out_dir / "tag_sightings.csv",
            EXPORT_TAG_HEADER,
            [[iso(t.received_at), iso(t.timestamp), t.tag_id, names.at("tag", t.tag_id, t.received_at),
              t.heard_by, node_name(t.heard_by, t.received_at), t.lat, t.lon, t.accuracy_m,
              t.rssi, t.hops, t.path, t.seq_num, iso(t.gw_received_at) if t.gw_received_at else None,
              "true" if t.frame_repeat else "false", t.timestamp_source] for t in tags],
        ),
        "sensor_readings.csv": _write_csv(
            out_dir / "sensor_readings.csv",
            EXPORT_SENSOR_HEADER,
            [[iso(r.received_at), iso(r.timestamp), r.device_id, node_name(r.device_id, r.received_at),
              r.sensor_id, r.name,
              None if r.value is None else f"{r.value:g}", r.unit, r.seq_num] for r in sensors],
        ),
        "battery.csv": _write_csv(
            out_dir / "battery.csv",
            ["received_at", "timestamp", "device_id", "device_name", "voltage", "percentage", "seq_num",
             "latency_sec", "gw_received_at", "timestamp_source", "extra_data"],
            [[iso(r.received_at), iso(r.timestamp), r.device_id, node_name(r.device_id, r.received_at), r.voltage, r.percentage, r.seq_num,
              r.latency_sec, iso(r.gw_received_at) if r.gw_received_at else None, r.timestamp_source,
              _extra_json(r.extra_data)] for r in bats],
        ),
        "heartbeat.csv": _write_csv(
            out_dir / "heartbeat.csv",
            ["received_at", "timestamp", "device_id", "device_name", "seq_num", "latency_sec",
             "gw_received_at", "timestamp_source", "extra_data"],
            [[iso(r.received_at), iso(r.timestamp), r.device_id, node_name(r.device_id, r.received_at), r.seq_num, r.latency_sec,
              iso(r.gw_received_at) if r.gw_received_at else None, r.timestamp_source,
              _extra_json(r.extra_data)] for r in hbs],
        ),
        "rejected.csv": _write_csv(
            out_dir / "rejected.csv",
            ["occurred_at", "event_type", "severity", "device_id", "device_name", "details"],
            [[iso(e.occurred_at), e.event_type.value, e.severity.value, e.device_id,
              node_name(e.device_id, e.occurred_at), _extra_json(e.details)] for e in rejected],
        ),
        "polls.csv": _write_csv(out_dir / "polls.csv", POLL_HEADER, _poll_rows(polls)),
        "poll_responses.csv": _write_csv(out_dir / "poll_responses.csv", POLL_RESPONSE_HEADER,
                                         _poll_response_rows(answers, {p.id: p for p in polls})),
        "audit.csv": _write_csv(
            out_dir / "audit.csv",
            ["occurred_at", "event_type", "severity", "device_id", "device_name", "details"],
            [[iso(e.occurred_at), e.event_type.value, e.severity.value, e.device_id,
              node_name(e.device_id, e.occurred_at), _extra_json(e.details)] for e in audits],
        ),
    }

    # Build per-node summary
    devs = sorted(
        {r.device_id for r in all_recs}
        | {t.heard_by for t in tags}
        | {r.device_id for r in sensors}
        | {e.device_id for e in audits if e.device_id}
    )
    nodes_summary: dict[str, dict] = {}
    for dev in devs:
        d_recs = [r for r in all_recs if r.device_id == dev]
        d_tags = [t for t in tags if t.heard_by == dev]
        d_sens = [r for r in sensors if r.device_id == dev]
        d_auds = sorted([e for e in audits if e.device_id == dev], key=lambda e: e.occurred_at)

        by_type: dict[str, int] = {}
        unique_keys: set[tuple[str, str, int | None]] = set()
        times: list[datetime] = []
        for r in d_recs:
            by_type[r.msg_type] = by_type.get(r.msg_type, 0) + 1
            unique_keys.add((r.device_id, r.msg_type, r.seq_num))
            times.append(r.received_at)
        tag_frames = sum(1 for t in d_tags if not t.frame_repeat)
        if d_tags:
            by_type["tag_frames"] = tag_frames
            by_type["tag_sightings"] = len(d_tags)
            for t in d_tags:
                if not t.frame_repeat:
                    unique_keys.add((dev, "tag_location", t.seq_num))
                times.append(t.received_at)

        seen_sids = {r.sensor_id for r in d_sens}
        expected_hit = sorted(seen_sids & set(EDGE_DEMO_SENSOR_IDS))
        expected_absent = sorted(set(EDGE_DEMO_SENSOR_IDS) - seen_sids)

        offline_periods: list[dict] = []
        off_start: datetime | None = None
        for e in d_auds:
            if e.event_type == AuditEvent.NODE_OFFLINE:
                if off_start is None:
                    off_start = e.occurred_at
            elif e.event_type == AuditEvent.NODE_ONLINE and off_start is not None:
                offline_periods.append({
                    "offline_at": iso(off_start),
                    "online_at": iso(e.occurred_at),
                    "duration_s": round((e.occurred_at - off_start).total_seconds(), 2),
                })
                off_start = None
        if off_start is not None:
            offline_periods.append({"offline_at": iso(off_start), "online_at": None, "duration_s": None})

        seq_gaps = [e for e in d_auds if e.event_type == AuditEvent.SEQ_GAP]
        nodes_summary[dev] = {
            "name": names.current("node", dev),
            "messages_by_type": by_type,
            "unique_messages": len(unique_keys),
            "first_seen": iso(min(times)) if times else None,
            "last_seen": iso(max(times)) if times else None,
            "channels": f"{len(expected_hit)}/{len(EDGE_DEMO_SENSOR_IDS)}",
            "channels_seen": sorted(seen_sids),
            "channels_not_seen": expected_absent,
            "offline_periods": offline_periods,
            "seq_gap_info_events": len(seq_gaps),
            "seq_skipped_total": sum(int(e.details.get("skipped_count", 0)) for e in seq_gaps),
        }

    summary = {
        "window": {"since": iso(a.since), "until": iso(a.until)},
        "files": counts,
        "rejected_count": len(rejected),
        "unique_tags": sorted({t.tag_id for t in tags}),
        # current names; ignored ids are hidden in the console only, the export keeps their rows
        "tag_names": {tid: names.current("tag", tid) for tid in sorted({t.tag_id for t in tags})},
        "ignored": {"tags": names.ignored("tag"), "nodes": names.ignored("node")},
        "names_file": str(names_path) if names_path and names.entries else None,
        "nodes": nodes_summary,
        "polling": {   # contract v0.2 DRAFT (SCRUM-57); empty when no Gateway polled
            "draft": "contract v0.2, PR #53",
            "polls": len(polls),
            "gateways": sorted({p.gateway_id for p in polls}),
            "nodes": poll_summary(polls, answers, a.until),
        },
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    lines = [
        f"Solaris FT-01 Evidence Export ({iso(a.since)} .. {iso(a.until)})",
        "Files: " + ", ".join(f"{k}={v}" for k, v in counts.items()),
        f"Unique tags: {len(summary['unique_tags'])} | Rejected messages: {len(rejected)}",
        "",
    ]
    if polls or answers:
        lines.insert(3, f"Polls (v0.2 DRAFT): {len(polls)} | " + " ".join(
            f"{dev}={s['answered']}/{s['polls']}" for dev, s in summary["polling"]["nodes"].items()))
    for dev, info in nodes_summary.items():
        lines.append(
            f"{dev}{' (' + info['name'] + ')' if info['name'] else ''}: unique={info['unique_messages']} by_type={info['messages_by_type']} "
            f"channels={info['channels']} seq_gaps(INFO)={info['seq_gap_info_events']} "
            f"offline_periods={len(info['offline_periods'])} "
            f"window={info['first_seen']}..{info['last_seen']}"
        )
    txt = "\n".join(lines) + "\n"
    (out_dir / "summary.txt").write_text(txt, encoding="utf-8")
    return txt


COMMANDS = {"delivery": cmd_delivery, "latency": cmd_latency, "stats": cmd_stats, "audit": cmd_audit,
            "tags": cmd_tags, "sensors": cmd_sensors, "polls": cmd_polls, "export": cmd_export}


def main(argv: list[str] | None = None, repo: TelemetryRepository | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        if getattr(args, "event_type", None):
            args.event_type = AuditEvent(args.event_type)
        if hasattr(args, "since") and args.until is None:
            args.until = datetime.now(timezone.utc)
        own_repo = repo is None
        if own_repo:
            settings = config.Settings.from_env()
            if not settings.database_url:
                raise ArgError("DATABASE_URL is not set")
            repo = config.make_repository(settings.database_url)
        try:
            sys.stdout.write(COMMANDS[args.command](repo, args))
        finally:
            if own_repo:
                repo.close()
        return 0
    except ArgError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except StorageUnavailable as exc:
        print(f"error: database unreachable: {exc}", file=sys.stderr)
        return 3
    except StorageError as exc:
        print(f"error: storage: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
