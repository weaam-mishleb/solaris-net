"""Live network KPIs for Home Assistant: `python -m ingestor.kpi` (the `data-kpi` service).

specs/005 US1, FR-005, FR-036, data-model §6 NetworkKPISnapshot, contracts/kpi-topic.md, research R6/R18.
Every KPI_PERIOD_S it computes, over the window [now - KPI_WINDOW_MIN, now), the same numbers as the
report CLI and publishes them retained, QoS 1, MQTT v5, as `datapublisher`, on KPI_TOPIC:

- reporting_rate_pct, cycles_received, cycles_expected: LOCATION report cycles received / expected at
  LOCATION_INTERVAL_S (ingestor/analytics/cycles.py), the TOTAL row of `report delivery`. This is the
  reporting rate at HQ. It is NEVER computed from seq_num gaps: since contract #29 a gap is not a lost
  message. The official field-test PDR is tools/kpi/link_report.py on the Gateway board's USB log;
- seq_gap_skipped: seq_num values skipped in the window (diagnostic only, not losses);
- latency_p50_s, latency_p95_s, latency_samples: as `report latency` ALL (mesh latency, gw_received_at);
- store_forward_count: repository late_count (HQ arrival > KPI_LATE_THRESHOLD_S after gw_received_at).

The heartbeat file (healthcheck) is touched only after the broker acknowledged a publish: a PUBACK
reason code >= 0x80 (Mosquitto answers 0x87 "not authorized" for an ACL denial) is a failed publish,
logged as an error.
"""

from __future__ import annotations

import json
import logging
import pathlib
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

from ingestor import config
from ingestor.analytics.cycles import location_cycles, totals
from ingestor.analytics.stats import percentiles
from ingestor.storage.base import StorageError, TelemetryRepository

log = logging.getLogger("solaris.kpi")


def stamp(value: datetime) -> str:
    """Contract §2 timestamp format, whole seconds, UTC."""
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _r(value, digits: int):
    return None if value is None else round(float(value), digits)


def build_payload(repo: TelemetryRepository, now: datetime, window_min: int = config.KPI_WINDOW_MIN,
                  interval_s: float = config.LOCATION_INTERVAL_S,
                  late_threshold_s: float = config.KPI_LATE_THRESHOLD_S) -> dict:
    """The NetworkKPISnapshot for [now - window_min, now); nulls when the window has nothing to say."""
    since = now - timedelta(minutes=window_min)
    # LOCATION rows read by arrival from `since` on (late frames included), counted by node timestamp
    cyc = totals(location_cycles(repo.records(since=since, msg_type="location"), since, now, interval_s))
    skipped = sum(m.missing_count for m in repo.missing_events(since=since, until=now))
    lat = [x for values in repo.latency_values(since, now).values() for x in values]
    p = percentiles(lat)
    return {
        "kpi_version": config.KPI_VERSION,
        "published_at": stamp(now),
        "window_start": stamp(since),
        "window_end": stamp(now),
        "reporting_rate_pct": _r(cyc.rate * 100, 2) if cyc.rate is not None else None,
        "cycles_received": cyc.cycles_received,
        "cycles_expected": cyc.cycles_expected,
        "seq_gap_skipped": skipped,
        "latency_p50_s": _r(p["p50"], 3),
        "latency_p95_s": _r(p["p95"], 3),
        "latency_samples": len(lat),
        "store_forward_count": repo.late_count(since, now, late_threshold_s),
    }


class Publisher:
    """Publishes one payload and waits for its PUBACK; touches the heartbeat only on success."""

    def __init__(self, client, heartbeat: pathlib.Path = pathlib.Path(config.KPI_HEARTBEAT_FILE),
                 timeout_s: float = config.KPI_PUBACK_TIMEOUT_S):
        self.client, self.heartbeat, self.timeout_s = client, heartbeat, timeout_s
        self._acks: dict[int, object] = {}
        self._cond = threading.Condition()
        client.on_publish = self.on_publish

    def on_publish(self, _client, _userdata, mid, reason_code, _properties=None):
        with self._cond:
            self._acks[mid] = reason_code
            self._cond.notify_all()

    def handle_ack(self, reason_code) -> bool:
        """True and heartbeat touched for a successful PUBACK; False, logged, untouched otherwise."""
        value = getattr(reason_code, "value", reason_code)
        if reason_code is None or value >= 0x80:
            log.error("KPI publish refused by the broker (PUBACK reason code %s): heartbeat not touched", reason_code)
            return False
        self.heartbeat.touch()
        return True

    def publish(self, payload: dict) -> bool:
        info = self.client.publish(config.KPI_TOPIC, json.dumps(payload, separators=(",", ":")), qos=1, retain=True)
        deadline = time.monotonic() + self.timeout_s
        with self._cond:
            while info.mid not in self._acks and time.monotonic() < deadline:
                self._cond.wait(deadline - time.monotonic())
            ack = self._acks.pop(info.mid, None)
        ok = self.handle_ack(ack)
        if ok:
            log.info("KPI published: reporting rate %s %% (%s/%s cycles), p50 %s s, p95 %s s, store&forward %s",
                     payload["reporting_rate_pct"], payload["cycles_received"], payload["cycles_expected"],
                     payload["latency_p50_s"], payload["latency_p95_s"], payload["store_forward_count"])
        return ok


def check_period(period_s: int) -> str | None:
    """Why the service must not start, or None. HA expires the KPI sensors after 120 s (data-model §6)."""
    if period_s <= 0:
        return f"KPI_PERIOD_S must be > 0 (got {period_s})"
    if period_s > config.KPI_PERIOD_MAX_S:
        return (f"KPI_PERIOD_S={period_s} is above {config.KPI_PERIOD_MAX_S}: HA's KPI sensors expire after 120 s, "
                f"so they would go unavailable between publishes")
    return None


def main(argv: list[str] | None = None) -> int:
    import paho.mqtt.client as mqtt

    settings = config.Settings.from_env()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    problem = check_period(config.KPI_PERIOD_S)
    if problem:
        log.error("refusing to start: %s", problem)
        return 2
    if not settings.database_url:
        log.error("refusing to start: DATABASE_URL is not set")
        return 2
    repo = config.make_repository(settings.database_url)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config.KPI_CLIENT_ID, protocol=mqtt.MQTTv5)
    client.username_pw_set(settings.mqtt_user, settings.mqtt_pass)
    publisher = Publisher(client)
    client.connect_async(settings.mqtt_host, settings.mqtt_port)
    client.loop_start()
    log.info("data-kpi: every %s s, window %s min, interval %s s, topic %s", config.KPI_PERIOD_S,
             config.KPI_WINDOW_MIN, config.LOCATION_INTERVAL_S, config.KPI_TOPIC)
    try:
        while True:
            started = time.monotonic()
            try:
                publisher.publish(build_payload(repo, datetime.now(timezone.utc)))
            except StorageError as exc:
                log.error("KPI not computed (storage): %s", exc)
            time.sleep(max(1.0, config.KPI_PERIOD_S - (time.monotonic() - started)))
    except KeyboardInterrupt:
        return 0
    finally:
        client.loop_stop()
        repo.close()


if __name__ == "__main__":
    sys.exit(main())
