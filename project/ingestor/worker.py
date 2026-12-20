"""Data-ingestor worker: MQTT ``observer`` subscriber -> validation -> state logic -> storage.

Two halves (research R12):
  * ``Handler``: pure message logic (data-model.md section 9). No MQTT, no storage technology;
    tests drive it directly with the in-memory repository.
  * ``main()``: the runtime. The paho callback only enqueues; one processing thread handles
    messages in arrival order, retries during storage outages, and keeps the health file fresh.

Run: ``python -m ingestor.worker`` (container entrypoint, after the migrations).
"""

from __future__ import annotations

import json
import logging
import queue
import re
import signal
import sys
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from ingestor import config
from ingestor.analytics.stats import Windows
from ingestor.models.telemetry import TelemetryBase, parse_message
from ingestor.storage.base import (
    INGEST_MARKER,
    AuditEntry,
    AuditEvent,
    IngestResult,
    MissingDataEvent,
    NodeState,
    Poll,
    PollResponse,
    ReplayKey,
    SensorReading,
    Severity,
    StorageError,
    StorageUnavailable,
    TagReplayKey,
    TagSighting,
    TelemetryRepository,
    TelemetryRow,
)

# The shared contract validator is the single source of topic and payload rules (constitution III).
CONTRACTS_DIR = Path(__file__).resolve().parent.parent / "contracts"
if str(CONTRACTS_DIR) not in sys.path:
    sys.path.insert(0, str(CONTRACTS_DIR))
from validate_examples import (  # noqa: E402
    RESERVED_TOPIC_RES,
    TAG_TOPIC_RE,
    TOPIC_RE,
    is_v02_topic,
    load_schema,
    validate_message,
    validate_v02_message,
)

log = logging.getLogger("ingestor")

ONLINE_TOPIC_RE = re.compile(r"^solaris/ha/nodes/(?P<device_id>[^/]+)/online$")
ONLINE_STATES = {"online": "online", "offline": "offline", "": "removed"}
ONLINE_AUDITS = {
    "online": (AuditEvent.NODE_ONLINE, Severity.INFO),
    "offline": (AuditEvent.NODE_OFFLINE, Severity.WARNING),
    "removed": (AuditEvent.NODE_REMOVED, Severity.INFO),
}


EPOCH_SHIFT = 16  # seq_num = epoch * 65536 + seq (contract v0.1 §5.5, Q2)


def epoch_of(seq_num: int) -> int:
    return seq_num >> EPOCH_SHIFT


@dataclass(frozen=True)
class SeqResult:
    kind: str                 # uncounted | baseline | next | gap | duplicate | reset
    last: int | None          # the node's last_seq after this message
    missing: int = 0          # gap only: seq_num values skipped (not lost messages, contract #29)
    expected: int | None = None
    received: int | None = None
    reason: str | None = None  # reset only: reboot | backward | zero | forward_jump
    previous_epoch: int | None = None  # reboot only
    new_epoch: int | None = None       # reboot only


def classify_seq(last: int | None, s: int | None, threshold: int = config.RESET_THRESHOLD) -> SeqResult:
    """Research R7 (D3, answer A4), rows checked in order (spec FR-013 to FR-016).

    The firmware raises the epoch at a reboot and when seq passes 65535, so seq_num rises by 1
    per message, also across that wrap: d == 1 is always "next". Only a reboot jumps.
    """
    if s is None:
        return SeqResult("uncounted", last)
    if last is None:
        return SeqResult("baseline", s)
    d = s - last
    if d == 1:
        return SeqResult("next", s)
    old_epoch, new_epoch = epoch_of(last), epoch_of(s)
    if new_epoch > old_epoch:
        return SeqResult("reset", s, reason="reboot", previous_epoch=old_epoch, new_epoch=new_epoch)
    if new_epoch < old_epoch:
        return SeqResult("reset", s, reason="backward")
    # same epoch: the Phase B rules
    if s == 0 and last > 0:
        return SeqResult("reset", 0, reason="zero")
    if 1 < d <= threshold:
        return SeqResult("gap", s, missing=d - 1, expected=last + 1, received=s)
    if d > threshold:
        return SeqResult("reset", s, reason="forward_jump")
    if d >= -threshold:
        return SeqResult("duplicate", last)
    return SeqResult("reset", s, reason="backward")


class Rejected(Exception):
    def __init__(self, errors: list[tuple[str, str]]):
        super().__init__("; ".join(f"{f}: {m}" for f, m in errors))
        self.errors = errors


# =================================================================================================
# Message logic
# =================================================================================================

class Handler:
    """Turns one MQTT delivery into one atomic ``IngestResult`` and saves it."""

    def __init__(self, repo: TelemetryRepository, schema: dict | None = None, windows: Windows | None = None):
        self.repo = repo
        self.schema = schema or load_schema()
        self.windows = windows or Windows()

    # --- entry point ------------------------------------------------------------------------------
    def process(self, topic: str, body: bytes, received_at: datetime) -> IngestResult | None:
        if ONLINE_TOPIC_RE.match(topic):
            return self.handle_online(topic, body, received_at)
        if is_v02_topic(topic):
            return self.handle_v02(topic, body, received_at)
        if any(r.match(topic) for r in RESERVED_TOPIC_RES):
            log.debug("ignoring reserved topic %s", topic)
            return None
        if TAG_TOPIC_RE.match(topic):
            return self.handle_tag(topic, body, received_at)
        return self.handle_message(topic, body, received_at)

    # --- node telemetry ---------------------------------------------------------------------------
    def handle_message(self, topic: str, body: bytes, received_at: datetime) -> IngestResult | None:
        if not body:  # zero-length publish = a retained message being cleared (operator action)
            log.debug("retained message cleared: %s", topic)
            return None
        try:
            payload = _decode(body)
            errors = validate_message(topic, payload, retain=True, root=self.schema)
            if errors:
                raise Rejected(errors)
            msg = _parse(payload)
        except Rejected as exc:
            return self._reject(topic, body, received_at, exc.errors)

        key = ReplayKey(msg.device_id, msg.type, msg.timestamp, msg.seq_num)
        if self.repo.is_replay(key):
            log.debug("replay dropped: %s seq=%s", topic, msg.seq_num)
            return None

        state = self.repo.get_node_state(msg.device_id) or NodeState(msg.device_id, updated_at=received_at)
        audits: list[AuditEntry] = []
        extra = dict(msg.model_extra or {})

        if state.first_seen is None:
            audits.append(AuditEntry(AuditEvent.NODE_ONBOARDED, msg.device_id, received_at, Severity.INFO,
                                     {"msg_type": msg.type, "seq_num": msg.seq_num}))
            state = replace(state, first_seen=received_at)

        # Clock source (FR-012): audit only when it changes; absent means "node".
        state = self._clock_source(msg.device_id, state, msg.timestamp_source, msg.seq_num, received_at, audits)

        seq, state, missing = self._sequence(msg.device_id, state, msg.seq_num, received_at, audits)
        if seq.kind == "duplicate":
            # SENSOR_BATCH (OQ-14): the samples of one radio frame are `sensors` messages with the frame's
            # seq_num, each at its own time. They are data, not repeats; only the frame counts once.
            # (The same timestamp too is a replay, dropped above.)
            sample = msg.type == "sensors" and msg.seq_num == state.last_seq
            extra[INGEST_MARKER] = {"frame_repeat" if sample else "duplicate": True}

        record = TelemetryRow(
            device_id=msg.device_id, msg_type=msg.type, timestamp=msg.timestamp, received_at=received_at,
            gw_received_at=msg.gw_received_at, timestamp_source=msg.timestamp_source, seq_num=msg.seq_num,
            latency_sec=msg.latency_sec, location_age_sec=msg.location_age_sec,
            voltage=getattr(msg, "voltage", None), percentage=getattr(msg, "percentage", None),
            lat=getattr(msg, "lat", None), lon=getattr(msg, "lon", None), extra_data=extra)
        # Anomalies: score against the window before the value is added (research R9).
        self.windows.ensure_loaded(msg.device_id, self.repo)
        values = {m: v for m, v in (("voltage", record.voltage), ("latency", record.latency_sec)) if v is not None}
        for metric, value in values.items():
            details = self.windows.score(msg.device_id, metric, value)
            if details:
                audits.append(AuditEntry(AuditEvent.ANOMALY, msg.device_id, received_at, Severity.WARNING, details))
                log.info("anomaly %s %s=%s z=%s", msg.device_id, metric, value, details["z"])

        # contract section 3.6 (specs/005 US11): one row per reading, saved with the message record
        readings = [SensorReading(device_id=msg.device_id, timestamp=msg.timestamp, received_at=received_at,
                                  sensor_id=r.sensor_id, name=r.name, unit=r.unit, value=r.value,
                                  gw_received_at=msg.gw_received_at, seq_num=msg.seq_num)
                    for r in getattr(msg, "readings", None) or []]
        result = IngestResult(record=record, audits=audits, missing=missing, readings=readings,
                              state=replace(state, updated_at=received_at))
        self.repo.save(result)
        for metric, value in values.items():
            self.windows.append(msg.device_id, metric, value)
        return result

    def _clock_source(self, device_id: str, state: NodeState, timestamp_source: str | None,
                      seq_num: int | None, received_at: datetime, audits: list[AuditEntry]) -> NodeState:
        """Track clock-source transitions on ``device_id`` (absent means ``'node'``, FR-012)."""
        source = timestamp_source or "node"
        previous_source = state.last_time_source
        if source == "gateway" and previous_source != "gateway":
            audits.append(AuditEntry(AuditEvent.CLOCK_UNSYNCHRONIZED, device_id, received_at, Severity.WARNING,
                                     {"previous": previous_source, "seq_num": seq_num}))
        elif source == "node" and previous_source == "gateway":
            audits.append(AuditEntry(AuditEvent.CLOCK_RESYNCHRONIZED, device_id, received_at, Severity.INFO,
                                     {"seq_num": seq_num}))
        return replace(state, last_time_source=source)

    def _sequence(self, device_id: str, state: NodeState, seq_num: int | None, received_at: datetime,
                  audits: list[AuditEntry]) -> tuple[SeqResult, NodeState, MissingDataEvent | None]:
        """Classify ``seq_num`` against the node's last one (research R7) and add the audits.

        Shared by node messages and tag messages (the TAG_REPORT frame's seq_num, counted for the
        node that heard the tags; spec 005 FR-044).
        """
        missing = None
        seq = classify_seq(state.last_seq, seq_num)
        if seq.kind == "gap":
            # A gap is kept for analysis, never counted as lost messages: a node's seq also
            # advances on frames with no topic, retries and ACKs (contract v0.1 §5.5, Q2, #29).
            missing = MissingDataEvent(device_id, received_at, seq.expected, seq.received, seq.missing)
            audits.append(AuditEntry(AuditEvent.SEQ_GAP, device_id, received_at, Severity.INFO, {
                "previous_seq": state.last_seq, "received_seq": seq.received, "expected_seq": seq.expected,
                "skipped_count": seq.missing, "epoch": epoch_of(seq.received)}))
        elif seq.kind == "reset":
            severity = Severity.WARNING if seq.reason == "forward_jump" else Severity.INFO
            audits.append(AuditEntry(AuditEvent.SEQUENCE_RESET, device_id, received_at, severity, {
                "previous_seq": state.last_seq, "received_seq": seq_num, "reason": seq.reason,
                **({"previous_epoch": seq.previous_epoch, "new_epoch": seq.new_epoch}
                   if seq.reason == "reboot" else {})}))
        if seq.kind in ("baseline", "next", "gap", "reset"):
            state = replace(state, last_seq=seq.last, last_seq_at=received_at)
        return seq, state, missing

    # --- tag sightings (contract v0.1 section 3.5, spec 005 US0) ---------------------------------
    def handle_tag(self, topic: str, body: bytes, received_at: datetime) -> IngestResult | None:
        """Store every valid tag message; feed its frame's seq_num into the hearing node's sequence.

        Repeats of one frame's seq_num (one message per tag of a TAG_REPORT frame) classify as
        ``duplicate``: stored with ``frame_repeat``, no audit, not counted again for delivery.
        """
        if not body:
            log.debug("retained tag message cleared: %s", topic)
            return None
        try:
            payload = _decode(body)
            errors = validate_message(topic, payload, retain=True, root=self.schema)
            if errors:
                raise Rejected(errors)
        except Rejected as exc:
            return self._reject(topic, body, received_at, exc.errors)

        known = {"tag_id", "type", "timestamp", "lat", "lon", "accuracy_m", "heard_by", "rssi", "via",
                 "seq_num", "hops", "gw_received_at", "timestamp_source"}
        sighting = TagSighting(
            tag_id=payload["tag_id"], timestamp=_utc_time(payload["timestamp"]), received_at=received_at,
            heard_by=payload["heard_by"], lat=float(payload["lat"]), lon=float(payload["lon"]),
            accuracy_m=float(payload["accuracy_m"]), rssi=int(payload["rssi"]), via=tuple(payload["via"]),
            seq_num=int(payload["seq_num"]), hops=payload.get("hops"),
            gw_received_at=_utc_time(payload["gw_received_at"]) if payload.get("gw_received_at") else None,
            timestamp_source=payload.get("timestamp_source"),
            extra_data={k: v for k, v in payload.items() if k not in known})
        if self.repo.is_tag_replay(TagReplayKey(sighting.tag_id, sighting.heard_by, sighting.timestamp,
                                                sighting.seq_num)):
            log.debug("tag replay dropped: %s seq=%s", topic, sighting.seq_num)
            return None

        node = sighting.heard_by
        state = self.repo.get_node_state(node) or NodeState(node, updated_at=received_at)
        audits: list[AuditEntry] = []
        if state.first_seen is None:
            audits.append(AuditEntry(AuditEvent.NODE_ONBOARDED, node, received_at, Severity.INFO,
                                     {"msg_type": "tag_location", "seq_num": sighting.seq_num}))
            state = replace(state, first_seen=received_at)
        state = self._clock_source(node, state, sighting.timestamp_source, sighting.seq_num, received_at, audits)
        seq, state, missing = self._sequence(node, state, sighting.seq_num, received_at, audits)
        sighting = replace(sighting, frame_repeat=seq.kind == "duplicate")
        result = IngestResult(tag=sighting, audits=audits, missing=missing,
                              state=replace(state, updated_at=received_at))
        self.repo.save(result)
        return result

    # --- v0.2 DRAFT poll topics (contracts/mqtt-v0.2.md, PR #53) ------------------------------
    def handle_v02(self, topic: str, body: bytes, received_at: datetime) -> IngestResult | None:
        """poll / poll_response, stored in their own tables (SCRUM-57). They are not v0.1
        telemetry, so they never onboard a node or touch its state (the Gateway's poll would
        otherwise make `gw-01` a node). Invalid ones are rejected like any other message."""
        if not body:
            log.debug("retained v0.2 message cleared: %s", topic)
            return None
        try:
            payload = _decode(body)
            errors = validate_v02_message(topic, payload, retain=True)
            if errors:
                raise Rejected(errors)
            limits = _v02_limits(payload)    # what storage can hold; the draft schema has no maximum
            if limits:
                raise Rejected(limits)
        except Rejected as exc:
            return self._reject(topic, body, received_at, exc.errors)
        if payload["type"] == "poll":
            return self._poll(payload, received_at)
        return self._poll_response(payload, received_at)

    def _poll(self, payload: dict, received_at: datetime) -> IngestResult | None:
        poll = Poll(gateway_id=payload["device_id"], poll_id=int(payload["poll_id"]),
                    sent_ts=_utc_time(payload["sent_ts"]), interval_s=float(payload["interval_s"]),
                    received_at=received_at, timestamp_source=payload.get("timestamp_source"),
                    extra_data={k: v for k, v in payload.items() if k not in POLL_FIELDS})
        if self.repo.is_poll_replay(poll.key):   # the retained poll, re-delivered after a restart
            return None
        result = IngestResult(poll=poll)
        self.repo.save(result)
        return result

    def _poll_response(self, payload: dict, received_at: datetime) -> IngestResult | None:
        """Matched to the latest stored poll with its poll_id whose window holds gw_received_at
        (``TelemetryRepository.match_poll``). An answer with no such poll is kept, with
        poll_ref None and an INFO ``poll_unmatched`` audit: never rejected, it is valid."""
        answer = PollResponse(
            device_id=payload["device_id"], poll_id=int(payload["poll_id"]),
            timestamp=_utc_time(payload["timestamp"]), received_at=received_at,
            gw_received_at=_utc_time(payload["gw_received_at"]),
            response_delay_ms=int(payload["response_delay_ms"]), rssi=int(payload["rssi"]),
            snr=float(payload["snr"]), node_rssi=payload.get("node_rssi"),
            node_snr=None if payload.get("node_snr") is None else float(payload["node_snr"]),
            percentage=None if payload.get("percentage") is None else float(payload["percentage"]),
            name=payload.get("name"), timestamp_source=payload.get("timestamp_source"),
            seq_num=payload.get("seq_num"),
            extra_data={k: v for k, v in payload.items() if k not in POLL_RESPONSE_FIELDS})
        if self.repo.is_poll_response_replay(answer.key):
            return None
        poll = self.repo.match_poll(answer.poll_id, answer.gw_received_at)
        audits = []
        if poll is None:
            audits.append(AuditEntry(AuditEvent.POLL_UNMATCHED, answer.device_id, received_at, Severity.INFO,
                                     {"poll_id": answer.poll_id, "gw_received_at": payload["gw_received_at"]}))
            log.info("poll_response of %s to poll %s: no stored poll matches", answer.device_id, answer.poll_id)
        result = IngestResult(poll_response=replace(answer, poll_ref=poll.id if poll else None), audits=audits)
        self.repo.save(result)
        return result

    def _reject(self, topic, body, received_at, errors) -> IngestResult:
        m = TOPIC_RE.match(topic) or ONLINE_TOPIC_RE.match(topic)
        device_id = m.group("device_id") if m else None
        if m is None and TAG_TOPIC_RE.match(topic):  # tags are not nodes: name the hearing node if known
            try:
                heard_by = json.loads(body.decode("utf-8")).get("heard_by")
                device_id = heard_by if isinstance(heard_by, str) and len(heard_by) <= 32 else None
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                device_id = None
        details = {
            "topic": topic,
            "errors": [{"field": f, "message": msg} for f, msg in errors],
            "payload_excerpt": body.decode("utf-8", errors="replace")[: config.PAYLOAD_EXCERPT_CHARS],
        }
        log.info("rejected %s: %s", topic, "; ".join(f"{f}: {msg}" for f, msg in errors))
        result = IngestResult(audits=[AuditEntry(AuditEvent.MESSAGE_REJECTED, device_id, received_at,
                                                 Severity.WARNING, details)])
        self.repo.save(result)
        return result

    # --- Home Assistant online state ----------------------------------------------------------
    def handle_online(self, topic: str, body: bytes, received_at: datetime) -> IngestResult | None:
        """Home Assistant's view of a node (data-model.md section 2). Audit only on change (FR-021)."""
        device_id = ONLINE_TOPIC_RE.match(topic).group("device_id")
        text = body.decode("utf-8", errors="replace").strip()
        new = ONLINE_STATES.get(text)
        if new is None:
            return self._reject(topic, body, received_at, [
                ("(root)", f"online payload must be 'online', 'offline' or empty, got {text[:40]!r}")])
        state = self.repo.get_node_state(device_id)
        previous = state.last_online_state if state else None
        if new == previous:
            return None  # includes the retained state re-delivered after a restart
        event, severity = ONLINE_AUDITS[new]
        state = state or NodeState(device_id, updated_at=received_at)
        result = IngestResult(
            audits=[AuditEntry(event, device_id, received_at, severity, {"previous": previous})],
            state=replace(state, last_online_state=new, updated_at=received_at))
        self.repo.save(result)
        log.info("node %s: %s -> %s", device_id, previous, new)
        return result


POLL_FIELDS = {"device_id", "type", "timestamp", "poll_id", "sent_ts", "interval_s", "timestamp_source"}
POLL_RESPONSE_FIELDS = {"device_id", "type", "timestamp", "poll_id", "gw_received_at", "response_delay_ms",
                        "rssi", "snr", "node_rssi", "node_snr", "percentage", "name", "timestamp_source",
                        "seq_num"}


MAX_INTERVAL_S = 86_400          # one day: longer is no poll loop (and overflows the match window)
MAX_RESPONSE_DELAY_MS = 2**31 - 1


def _v02_limits(payload: dict) -> list[tuple[str, str]]:
    if payload["type"] == "poll" and payload["interval_s"] > MAX_INTERVAL_S:
        return [("interval_s", f"above {MAX_INTERVAL_S} s, not accepted by the ingestor")]
    if payload["type"] == "poll_response" and payload["response_delay_ms"] > MAX_RESPONSE_DELAY_MS:
        return [("response_delay_ms", f"above {MAX_RESPONSE_DELAY_MS}, not accepted by the ingestor")]
    return []


def _decode(body: bytes):
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise Rejected([("(root)", "payload is not UTF-8")])
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise Rejected([("(root)", f"payload is not JSON: {exc.msg}")])
    if not isinstance(payload, dict):
        raise Rejected([("(root)", "payload must be a JSON object")])
    return payload


def _utc_time(text: str) -> datetime:
    """Contract timestamp (already validated) -> aware UTC datetime."""
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def _parse(payload: dict) -> TelemetryBase:
    try:
        return parse_message(payload)
    except ValidationError as exc:  # only reachable for fields the contract version does not cover
        raise Rejected([(".".join(str(p) for p in e["loc"]) or "(root)", e["msg"]) for e in exc.errors()])


# =================================================================================================
# Runtime
# =================================================================================================

@dataclass
class Delivery:
    topic: str
    body: bytes
    received_at: datetime


class Worker:
    """Processing thread: one message at a time, in arrival order (research R12)."""

    def __init__(self, handler: Handler, health_file: str = config.HEALTH_FILE):
        self.handler = handler
        self.queue: queue.Queue[Delivery] = queue.Queue(maxsize=config.QUEUE_MAX)
        self.health_file = Path(health_file)
        self.mqtt_connected = threading.Event()
        self.stopping = threading.Event()
        self.db_ok = True
        self.dropped = 0
        self._last_touch = 0.0
        self._last_db_check = time.monotonic()
        self._outage_start: datetime | None = None
        self._outage_dropped_at_start = 0
        self._dropped_at_last_success = 0

    # called from the paho network thread: never blocks
    def enqueue(self, delivery: Delivery) -> None:
        try:
            self.queue.put_nowait(delivery)
        except queue.Full:
            self.dropped += 1
            if self.dropped == 1 or self.dropped % 100 == 0:
                log.warning("queue full (%d), dropped %d message(s) so far", config.QUEUE_MAX, self.dropped)

    def run(self) -> None:
        while not (self.stopping.is_set() and self.queue.empty()):
            try:
                delivery = self.queue.get(timeout=1)
            except queue.Empty:
                self._idle()
                continue
            self._process_with_retry(delivery)
            self._touch()

    def _process_with_retry(self, d: Delivery) -> None:
        backoff = config.BACKOFF_MIN_SEC
        while True:
            try:
                self.handler.process(d.topic, d.body, d.received_at)
                self._storage_recovered()
                return
            except StorageUnavailable as exc:
                self._storage_down(exc)
                if self.stopping.is_set():
                    log.error("stopping during a storage outage; message on %s not stored", d.topic)
                    return
                time.sleep(backoff)
                backoff = min(backoff * 2, config.BACKOFF_MAX_SEC)
            except StorageError as exc:
                log.error("storage refused message on %s: %s", d.topic, exc)
                return
            except Exception:  # a bug must not stop the service
                log.exception("unexpected error processing %s", d.topic)
                return

    def _storage_down(self, exc: Exception) -> None:
        self.db_ok = False
        if self._outage_start is None:
            self._outage_start = datetime.now(timezone.utc)
            self._outage_dropped_at_start = self._dropped_at_last_success
            log.error("storage unavailable, buffering (up to %d messages): %s", config.QUEUE_MAX, exc)

    def _storage_recovered(self) -> None:
        self.db_ok = True
        if self._outage_start is None:
            self._dropped_at_last_success = self.dropped
            return
        ended = datetime.now(timezone.utc)
        audit = AuditEntry(AuditEvent.STORAGE_OUTAGE, None, ended, Severity.CRITICAL, {
            "started_at": self._outage_start.isoformat(), "ended_at": ended.isoformat(),
            "dropped": self.dropped - self._outage_dropped_at_start})
        try:
            self.handler.repo.save(IngestResult(audits=[audit]))
        except StorageError:
            return  # keep the outage open; the next success records it
        log.warning("storage recovered after %s", ended - self._outage_start)
        self._outage_start = None
        self._dropped_at_last_success = self.dropped

    def _idle(self) -> None:
        now = time.monotonic()
        if now - self._last_db_check >= config.HEALTH_INTERVAL_SEC:
            self._last_db_check = now
            self.db_ok = self.handler.repo.health()
            if self.db_ok:
                self._storage_recovered()
        self._touch()

    def _touch(self) -> None:
        now = time.monotonic()
        if self.mqtt_connected.is_set() and self.db_ok and now - self._last_touch >= 5:
            try:
                self.health_file.touch()
                self._last_touch = now
            except OSError:
                log.exception("cannot touch health file %s", self.health_file)


def main() -> int:
    import paho.mqtt.client as mqtt

    settings = config.Settings.from_env()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
    if not settings.database_url:
        log.error("DATABASE_URL is not set")
        return 2

    repo = config.make_repository(settings.database_url)
    worker = Worker(Handler(repo))

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config.MQTT_CLIENT_ID,
                         protocol=mqtt.MQTTv311, clean_session=True)
    client.username_pw_set(settings.mqtt_user, settings.mqtt_pass)
    client.reconnect_delay_set(config.BACKOFF_MIN_SEC, config.BACKOFF_MAX_SEC)

    def on_connect(c, _userdata, _flags, reason_code, _props):
        if reason_code.is_failure:
            log.error("broker refused connection: %s", reason_code)
            return
        c.subscribe([(config.TELEMETRY_SUBSCRIPTION, 1), (config.TAG_SUBSCRIPTION, 1),
                     (config.ONLINE_SUBSCRIPTION, 1), (config.POLL_SUBSCRIPTION, 1)])
        worker.mqtt_connected.set()
        log.info("connected to %s:%d as %s", settings.mqtt_host, settings.mqtt_port, settings.mqtt_user)

    def on_disconnect(_c, _userdata, _flags, reason_code, _props):
        worker.mqtt_connected.clear()
        if not worker.stopping.is_set():
            log.warning("disconnected from broker (%s), reconnecting", reason_code)

    def on_message(_c, _userdata, message):
        worker.enqueue(Delivery(message.topic, bytes(message.payload), datetime.now(timezone.utc)))

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message

    def stop(_signum, _frame):
        worker.stopping.set()
        client.disconnect()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    thread = threading.Thread(target=worker.run, name="processing", daemon=True)
    thread.start()
    client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=30)
    client.loop_forever(retry_first_connection=True)
    worker.stopping.set()
    thread.join(timeout=10)
    repo.close()
    log.info("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
