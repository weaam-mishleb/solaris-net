"""Pydantic normalization (data-model.md section 1, research R4/R5)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from ingestor.models.telemetry import (
    BatteryMessage,
    HeartbeatMessage,
    SensorsMessage,
    LocationMessage,
    TelemetryBase,
    parse_message,
)

VALID = Path(__file__).resolve().parents[2] / "contracts" / "examples" / "v0.1" / "valid"
CLASSES = {"battery": BatteryMessage, "heartbeat": HeartbeatMessage, "location": LocationMessage,
           "sensors": SensorsMessage}   # contract section 3.6
# Node fixtures only: tag messages (solaris/tags/..., contract section 3.5) go through
# Handler.handle_tag, not the node models (test_tags.py).
NODE_FIXTURES = [p for p in sorted(VALID.glob("*.json"))
                 if json.loads(p.read_text(encoding="utf-8"))["topic"].startswith("solaris/nodes/")]


@pytest.mark.parametrize("path", NODE_FIXTURES, ids=lambda p: p.stem)
def test_every_valid_fixture_parses(path):
    payload = json.loads(path.read_text(encoding="utf-8"))["payload"]
    msg = parse_message(payload)
    assert type(msg) is CLASSES[payload["type"]]
    assert msg.device_id == payload["device_id"]
    assert msg.timestamp.utcoffset() == timedelta(0)


def test_declared_fields_typed_and_rest_in_extra():
    msg = parse_message({"device_id": "node-01", "type": "battery", "timestamp": "2026-11-21T16:05:00.250Z",
                         "voltage": 4, "percentage": 62, "rssi": -97, "snr": 7.5, "fw_ver": "1.2.3",
                         "seq_num": 42, "contract_version": "0.1", "temperature": 24.5})
    assert isinstance(msg.voltage, float) and msg.voltage == 4.0  # int -> float is the only coercion
    assert isinstance(msg.percentage, float)
    assert msg.seq_num == 42
    assert msg.timestamp == datetime(2026, 11, 21, 16, 5, 0, 250000, tzinfo=timezone.utc)
    assert msg.model_extra == {"rssi": -97, "snr": 7.5, "fw_ver": "1.2.3", "contract_version": "0.1",
                               "temperature": 24.5}


def test_heartbeat_uptime_goes_to_extra():
    msg = parse_message({"device_id": "node-01", "type": "heartbeat", "timestamp": "2026-11-21T15:04:05Z",
                         "uptime_sec": 86400})
    assert msg.model_extra == {"uptime_sec": 86400}


def test_offset_timestamp_converted_to_utc():
    msg = parse_message({"device_id": "n1", "type": "heartbeat", "timestamp": "2026-11-21T17:04:05+02:00"})
    assert msg.timestamp == datetime(2026, 11, 21, 15, 4, 5, tzinfo=timezone.utc)
    assert msg.timestamp.tzinfo == timezone.utc


def test_naive_timestamp_refused():
    with pytest.raises(ValidationError):
        parse_message({"device_id": "n1", "type": "heartbeat", "timestamp": "2026-11-21T15:04:05"})


def test_location_fields():
    msg = parse_message({"device_id": "n1", "type": "location", "timestamp": "2026-11-21T15:04:05Z",
                         "lat": 32, "lon": 34.78})
    assert (msg.lat, msg.lon) == (32.0, 34.78)


def test_unknown_type_uses_base():
    msg = parse_message({"device_id": "n1", "type": "soil_moisture", "timestamp": "2026-11-21T15:04:05Z",
                         "moisture_pct": 41})
    assert type(msg) is TelemetryBase
    assert msg.model_extra == {"moisture_pct": 41}


def test_models_are_frozen():
    msg = parse_message({"device_id": "n1", "type": "heartbeat", "timestamp": "2026-11-21T15:04:05Z"})
    with pytest.raises(ValidationError):
        msg.device_id = "n2"


def test_optional_v02_fields_default_none():
    msg = parse_message({"device_id": "n1", "type": "heartbeat", "timestamp": "2026-11-21T15:04:05Z"})
    assert msg.seq_num is None and msg.gw_received_at is None and msg.timestamp_source is None


# --- US3: selective timing (data-model.md section 1 "Computed fields") ---------------------------

def timed(msg_type, ts="2026-11-23T10:00:00.000Z", gw="2026-11-23T10:00:02.500Z", source=None, **kw):
    p = {"device_id": "n1", "type": msg_type, "timestamp": ts, "gw_received_at": gw, **kw}
    if source is not None:
        p["timestamp_source"] = source
    return parse_message(p)


@pytest.mark.parametrize("msg_type,kw", [("battery", {"voltage": 3.7, "percentage": 60}), ("heartbeat", {})])
@pytest.mark.parametrize("source", [None, "node"])
def test_latency_for_battery_and_heartbeat(msg_type, kw, source):
    msg = timed(msg_type, source=source, **kw)  # US3 AS1
    assert msg.latency_sec == pytest.approx(2.5)
    assert msg.location_age_sec is None


def test_no_latency_when_gateway_clock():
    msg = timed("heartbeat", source="gateway")  # US3 AS3
    assert msg.latency_sec is None


def test_location_gets_fix_age_not_latency():
    msg = timed("location", gw="2026-11-23T10:00:40.000Z", lat=32.0, lon=34.0)  # US3 AS2
    assert msg.latency_sec is None
    assert msg.location_age_sec == pytest.approx(40.0)


def test_negative_difference_clamped():
    msg = timed("heartbeat", gw="2026-11-23T09:59:59.000Z")
    assert msg.latency_sec == 0.0


def test_no_gateway_time_no_timing():
    msg = parse_message({"device_id": "n1", "type": "location", "timestamp": "2026-11-23T10:00:00Z",
                         "lat": 1.0, "lon": 2.0})
    assert msg.latency_sec is None and msg.location_age_sec is None
