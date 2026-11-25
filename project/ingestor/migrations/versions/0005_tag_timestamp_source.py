"""Tag sightings: optional timestamp_source column (contract v0.1 section 3.5, PR #24 review).

Matches telemetry_records.timestamp_source ('node' or 'gateway'; NULL means absent = 'node').

Revision ID: 0005_tag_timestamp_source
Revises: 0004_sensor_readings
Create Date: 2026-11-25
"""
from __future__ import annotations

from alembic import op

revision = "0005_tag_timestamp_source"
down_revision = "0004_sensor_readings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE tag_sightings
            ADD COLUMN timestamp_source text
            CHECK (timestamp_source IS NULL OR timestamp_source IN ('node', 'gateway'))""")


def downgrade() -> None:
    op.execute("ALTER TABLE tag_sightings DROP COLUMN IF EXISTS timestamp_source")
