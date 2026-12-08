"""Settings and thresholds: the one place the ingestor reads its configuration (constitution III).

Also the only module that chooses a concrete storage back end (research R2): every other module
works with the abstract ``TelemetryRepository``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from ingestor.storage.base import TelemetryRepository

# --- Thresholds (spec Assumptions, research R7/R9/R12) ------------------------------------------
WINDOW_SIZE = 50          # values kept per (device, metric) sliding window
MIN_SAMPLES = 10          # no anomaly verdict before this many values
Z_THRESHOLD = 2.5         # |z| above this is an anomaly
RESET_THRESHOLD = 1000    # sequence jump treated as a counter reset, not a gap
# Report interval of the field-test nodes: 30 s (edge_demo build, PR #36; 60 s is the alternative with 4
# nodes). Expected LOCATION cycles of `report delivery` and the live KPI come from it (spec 005 FR-071, FR-073).
LOCATION_INTERVAL_S = float(os.getenv("LOCATION_INTERVAL_S", "30"))

# --- Live network KPIs (spec 005 US1, data-model §2 and §6; contracts/kpi-topic.md) ----------------
KPI_TOPIC = "solaris/data/network/stats"     # the one place the topic name lives (constitution III)
KPI_CLIENT_ID = "solaris-data-kpi"
KPI_VERSION = "1"
KPI_PERIOD_S = int(os.getenv("KPI_PERIOD_S", "60"))            # MUST be <= 60: HA expires the sensors after 120 s
KPI_PERIOD_MAX_S = 60
KPI_WINDOW_MIN = int(os.getenv("KPI_WINDOW_MIN", "60"))        # window [now - KPI_WINDOW_MIN, now)
KPI_LATE_THRESHOLD_S = float(os.getenv("KPI_LATE_THRESHOLD_S", "90"))   # store and forward: arrival > 90 s after gw
KPI_HEARTBEAT_FILE = "/tmp/kpi-alive"       # touched only after the broker acknowledged a publish
KPI_PUBACK_TIMEOUT_S = 10
QUEUE_MAX = 10_000        # messages buffered in memory during a storage outage
HEALTH_FILE = "/tmp/ingestor-alive"
HEALTH_INTERVAL_SEC = 10  # touch the health file at least this often
BACKOFF_MIN_SEC = 1
BACKOFF_MAX_SEC = 30
PAYLOAD_EXCERPT_CHARS = 200

# --- MQTT (research R12) --------------------------------------------------------------------------
MQTT_CLIENT_ID = "solaris-ingestor"
TELEMETRY_SUBSCRIPTION = "solaris/nodes/+/+"
TAG_SUBSCRIPTION = "solaris/tags/+/location"    # contract v0.1 section 3.5 (field test)
ONLINE_SUBSCRIPTION = "solaris/ha/nodes/+/online"
POLL_SUBSCRIPTION = "solaris/gateway/+/poll"      # contract v0.2 DRAFT (PR #53); poll_response is under nodes/+/+


@dataclass(frozen=True)
class Settings:
    mqtt_host: str
    mqtt_port: int
    mqtt_user: str
    mqtt_pass: str
    database_url: str
    test_database_url: str | None
    log_level: str

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        return cls(
            mqtt_host=env.get("MQTT_HOST", "localhost"),
            mqtt_port=int(env.get("MQTT_PORT", "1883")),
            mqtt_user=env.get("MQTT_USER", "observer"),
            mqtt_pass=env.get("MQTT_PASS", ""),
            database_url=env.get("DATABASE_URL", ""),
            test_database_url=env.get("TEST_DATABASE_URL") or None,
            log_level=env.get("LOG_LEVEL", "INFO").upper(),
        )


def make_repository(url: str) -> TelemetryRepository:
    """Return the repository for ``url``: ``memory`` or a ``postgresql+psycopg://`` URL.

    Adding a back end means one new branch here (see ingestor/README.md).
    """
    if url == "memory":
        from ingestor.storage.memory import InMemoryTelemetryRepository

        return InMemoryTelemetryRepository()
    if url.startswith("postgresql"):
        from ingestor.storage.postgres import PostgresTelemetryRepository

        return PostgresTelemetryRepository(url)
    raise ValueError("unsupported storage URL scheme (expected 'memory' or 'postgresql+psycopg://...')")
