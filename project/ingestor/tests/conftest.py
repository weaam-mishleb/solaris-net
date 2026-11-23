"""Shared fixtures (research R16).

``repo`` runs every repository test against each back end:
  * ``memory``: always;
  * ``postgres``: only when TEST_DATABASE_URL is set (inside the stack). Once per session the
    schema is rebuilt with ``alembic upgrade head``. Tests isolate themselves with unique
    device ids instead of truncating (audit tables refuse TRUNCATE).
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
BACKENDS = ["memory", "postgres"]


def run_migrations(url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(PROJECT_DIR / "ingestor" / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_DIR / "ingestor" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def postgres_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("PostgreSQL tests need TEST_DATABASE_URL (run them inside the stack, quickstart B12)")
    import sqlalchemy as sa

    engine = sa.create_engine(TEST_DATABASE_URL)
    with engine.begin() as conn:
        conn.execute(sa.text("DROP SCHEMA public CASCADE"))
        conn.execute(sa.text("CREATE SCHEMA public"))
    engine.dispose()
    run_migrations(TEST_DATABASE_URL)
    return TEST_DATABASE_URL


@pytest.fixture(params=BACKENDS)
def repo(request):
    if request.param == "memory":
        from ingestor.storage.memory import InMemoryTelemetryRepository

        r = InMemoryTelemetryRepository()
    else:
        url = request.getfixturevalue("postgres_url")
        from ingestor.storage.postgres import PostgresTelemetryRepository

        r = PostgresTelemetryRepository(url)
    yield r
    r.close()


@pytest.fixture
def memory_repo():
    from ingestor.storage.memory import InMemoryTelemetryRepository

    return InMemoryTelemetryRepository()


@pytest.fixture
def device_id() -> str:
    """Unique per test, so tests never see each other's rows (contract pattern ^[a-z0-9-]+$)."""
    return f"t-{uuid.uuid4().hex[:12]}"


T0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)
