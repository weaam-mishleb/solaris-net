"""Typed node messages (data-model.md section 1, research R4/R5).

The shared contract validator runs **before** these models, so they declare types only, never
ranges or formats (constitution III). Rule: a declared field has a column; every other field
lands in ``model_extra`` and is stored as ``extra_data``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, computed_field, field_validator


LATENCY_TYPES = ("battery", "heartbeat")  # their timestamp is the send time (FR-010)


class TelemetryBase(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)

    device_id: str
    type: str
    timestamp: AwareDatetime
    seq_num: int | None = None
    gw_received_at: AwareDatetime | None = None          # contract v0.1 §5.5
    timestamp_source: Literal["node", "gateway"] | None = None  # contract v0.1 §5.5; None means "node"

    @field_validator("timestamp", "gw_received_at")
    @classmethod
    def _to_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(timezone.utc) if value is not None else None

    # --- timing (data-model.md section 1 "Computed fields", spec FR-010/FR-011) ----------------
    # gw_received_at is when the first device off the mesh got the frame (contract §5.5), so this
    # is mesh latency only. No gw_received_at (e.g. an unsynced Advanced Node) -> no timing.

    def _gw_delta(self) -> float | None:
        if self.gw_received_at is None:
            return None
        return max(0.0, (self.gw_received_at - self.timestamp).total_seconds())

    @computed_field
    @property
    def latency_sec(self) -> float | None:
        if self.type not in LATENCY_TYPES or self.timestamp_source == "gateway":
            return None
        return self._gw_delta()

    @computed_field
    @property
    def location_age_sec(self) -> float | None:
        return self._gw_delta() if self.type == "location" else None


class BatteryMessage(TelemetryBase):
    voltage: float
    percentage: float


class HeartbeatMessage(TelemetryBase):
    pass


class LocationMessage(TelemetryBase):
    lat: float
    lon: float


class Reading(BaseModel):
    """One entry of `readings` (contract v0.1 section 3.6); value None = failed read."""
    model_config = ConfigDict(extra="allow", frozen=True)

    sensor_id: int
    name: str
    unit: str
    value: float | None


class SensorsMessage(TelemetryBase):
    """One SENSOR_DATA frame (contract v0.1 section 3.6, specs/005 US11)."""
    readings: list[Reading]


MODELS: dict[str, type[TelemetryBase]] = {
    "battery": BatteryMessage,
    "heartbeat": HeartbeatMessage,
    "location": LocationMessage,
    "sensors": SensorsMessage,
}


def parse_message(payload: dict) -> TelemetryBase:
    """Build the model for ``payload['type']``; unknown (future) types use ``TelemetryBase``."""
    return MODELS.get(payload.get("type"), TelemetryBase).model_validate(payload)
