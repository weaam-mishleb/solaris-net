"""Tag sightings: one row per tag message (contract v0.1 section 3.5, field test).

Table, columns and CHECKs: specs/005-ha-dashboard-telemetry/data-model.md section 10.
Append-only, like audit_logs (research R11 of feature 003).

Revision ID: 0002_tag_sightings
Revises: 0001_initial
Create Date: 2026-11-24
"""
from __future__ import annotations

from alembic import op

revision = "0002_tag_sightings"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE tag_sightings (
            id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tag_id         text NOT NULL CHECK (tag_id ~ '^[0-9a-f]{8}$'),
            "timestamp"    timestamptz NOT NULL,
            received_at    timestamptz NOT NULL,
            gw_received_at timestamptz,
            heard_by       text NOT NULL,
            lat            double precision NOT NULL,
            lon            double precision NOT NULL,
            accuracy_m     double precision NOT NULL,
            rssi           integer NOT NULL,
            hops           integer,
            via            jsonb NOT NULL CHECK (jsonb_typeof(via) = 'array'),
            seq_num        bigint NOT NULL CHECK (seq_num BETWEEN 0 AND 4294967295),
            frame_repeat   boolean NOT NULL DEFAULT false,
            extra_data     jsonb NOT NULL DEFAULT '{}'::jsonb
        )""")
    op.execute("""
        CREATE UNIQUE INDEX tag_sightings_replay_key
            ON tag_sightings (tag_id, heard_by, "timestamp", seq_num)""")
    op.execute("CREATE INDEX tag_sightings_tag_time ON tag_sightings (tag_id, \"timestamp\")")
    op.execute("CREATE INDEX tag_sightings_received ON tag_sightings (received_at)")
    op.execute("CREATE INDEX tag_sightings_heard_by_received ON tag_sightings (heard_by, received_at)")
    op.execute("""
        CREATE TRIGGER tag_sightings_no_update_delete BEFORE UPDATE OR DELETE ON tag_sightings
            FOR EACH ROW EXECUTE FUNCTION solaris_forbid_change()""")
    op.execute("""
        CREATE TRIGGER tag_sightings_no_truncate BEFORE TRUNCATE ON tag_sightings
            FOR EACH STATEMENT EXECUTE FUNCTION solaris_forbid_change()""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tag_sightings")
