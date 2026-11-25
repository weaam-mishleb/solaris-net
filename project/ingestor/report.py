"""KPI and audit reports from stored raw rows (contracts/cli.md section 1, research R14).

Run inside the stack:
    docker compose -f docker/docker-compose.yml exec data-ingestor python -m ingestor.report <command> ...

Commands: delivery (Packet Delivery Ratio), latency (p50/p95), stats (rolling window), audit,
tags (tag sightings for the field-test KPIs, spec 005 FR-045).
Exit codes: 0 success, 2 bad arguments, 3 database unreachable.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from datetime import datetime, timezone

from ingestor import config
from ingestor.analytics.stats import METRICS, percentiles, summarize, window_stats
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

    common(sub.add_parser("delivery", help="per-node received/missing/PDR"))
    common(sub.add_parser("latency", help="per-node latency statistics"))
    p = sub.add_parser("stats", help="current rolling statistics of one node")
    p.add_argument("--device", required=True)
    common(p, since_required=None, device=False)
    p = sub.add_parser("audit", help="audit trail entries")
    common(p)
    p.add_argument("--type", dest="event_type", choices=[e.value for e in AuditEvent])
    p = sub.add_parser("tags", help="tag sightings (every message, or --latest per tag)")
    common(p)
    p.add_argument("--tag", default=None, help="one tag_id (8 hex digits)")
    p.add_argument("--latest", action="store_true", help="only the newest sighting of each tag")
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

def cmd_delivery(repo: TelemetryRepository, a) -> str:
    rows, tot = [], [0, 0, 0]
    for d in repo.delivery_counts(a.since, a.until, device_id=a.device):
        rows.append([d.device_id, d.received, d.missing, d.uncountable, _fmt(d.ratio, 4)])
        tot = [tot[0] + d.received, tot[1] + d.missing, tot[2] + d.uncountable]
    denom = tot[0] + tot[1]
    rows.append(["TOTAL", *tot, _fmt(tot[0] / denom if denom else None, 4)])
    return render(["device_id", "received", "missing", "uncountable", "pdr"], rows, a.format)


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
              "path", "seq_num", "gw_received_at", "frame_repeat"]


def cmd_tags(repo: TelemetryRepository, a) -> str:
    """Tag detection and placement KPIs (spec 004): --device filters on the hearing node."""
    rows = [[iso(t.received_at), iso(t.timestamp), t.tag_id, t.heard_by, t.lat, t.lon, t.accuracy_m, t.rssi,
             t.hops, t.path, t.seq_num, iso(t.gw_received_at) if t.gw_received_at else None,
             "true" if t.frame_repeat else "false"]
            for t in repo.tag_sightings(a.since, a.until, tag_id=a.tag, heard_by=a.device, latest=a.latest)]
    return render(TAG_HEADER, rows, a.format, numeric_from=99)


COMMANDS = {"delivery": cmd_delivery, "latency": cmd_latency, "stats": cmd_stats, "audit": cmd_audit,
            "tags": cmd_tags}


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
