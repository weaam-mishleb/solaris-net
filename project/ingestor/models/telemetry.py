"""Typed node messages (data-model.md section 1, research R4/R5).

The shared contract validator runs **before** these models, so they declare types only, never
ranges or formats (constitution III). Rule: a declared field has a column; every other field
lands in ``model_extra`` and is stored as ``extra_data``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator


class TelemetryBase(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)

    device_id: str
    type: str
    timestamp: AwareDatetime
    seq_num: int | None = None
    gw_received_at: AwareDatetime | None = None          # contract v0.2
    timestamp_source: Literal["node", "gateway"] | None = None  # contract v0.2; None means "node"

    @field_validator("timestamp", "gw_received_at")
    @classmethod
    def _to_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(timezone.utc) if value is not None else None


class BatteryMessage(TelemetryBase):
    voltage: float
    percentage: float


class HeartbeatMessage(TelemetryBase):
    pass


class LocationMessage(TelemetryBase):
    lat: float
    lon: float


MODELS: dict[str, type[TelemetryBase]] = {
    "battery": BatteryMessage,
    "heartbeat": HeartbeatMessage,
    "location": LocationMessage,
}


def parse_message(payload: dict) -> TelemetryBase:
    """Build the model for ``payload['type']``; unknown (v0.2+) types use ``TelemetryBase``."""
    return MODELS.get(payload.get("type"), TelemetryBase).model_validate(payload)
