"""Sensor readings: one row per reading of a `sensors` message (contract v0.1 section 3.6).

Table, columns and CHECKs: specs/005-ha-dashboard-telemetry/data-model.md section 12.
Append-only, like the other tables. The message itself stays a telemetry_records row (replay key,
sequence); its readings land here in the same transaction.

Revision ID: 0004_sensor_readings
Revises: 0003_seq_gap_audit
Create Date: 2026-11-26
"""
from __future__ import annotations

from alembic import op

revision = "0004_sensor_readings"
down_revision = "0003_seq_gap_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE sensor_readings (
            id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            device_id      text NOT NULL CHECK (device_id ~ '^[a-z0-9][a-z0-9_-]{0,31}$'),
            "timestamp"    timestamptz NOT NULL,
            received_at    timestamptz NOT NULL,
            gw_received_at timestamptz,
            seq_num        bigint CHECK (seq_num BETWEEN 0 AND 4294967295),
            sensor_id      smallint NOT NULL CHECK (sensor_id BETWEEN 0 AND 255),
            name           text NOT NULL CHECK (name ~ '^[a-z][a-z0-9_]{0,31}$'),
            unit           text NOT NULL CHECK (char_length(unit) <= 16),
            value          double precision
        )""")
    op.execute('CREATE INDEX sensor_readings_node_sensor_time ON sensor_readings (device_id, sensor_id, "timestamp")')
    op.execute("CREATE INDEX sensor_readings_received ON sensor_readings (received_at)")
    op.execute("""
        CREATE TRIGGER sensor_readings_no_update_delete BEFORE UPDATE OR DELETE ON sensor_readings
            FOR EACH ROW EXECUTE FUNCTION solaris_forbid_change()""")
    op.execute("""
        CREATE TRIGGER sensor_readings_no_truncate BEFORE TRUNCATE ON sensor_readings
            FOR EACH STATEMENT EXECUTE FUNCTION solaris_forbid_change()""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sensor_readings")
