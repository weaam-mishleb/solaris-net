"""Polls and poll answers (contract v0.2 DRAFT, PR #53; SCRUM-57).

`polls`: one row per `poll` a Gateway publishes. `poll_responses`: one row per node answer, with
`poll_ref` pointing at the poll it was matched to (NULL when none matched; the answer is kept).
Both append-only, like the other tables. Also allows the INFO audit `poll_unmatched` (the CHECK
on audit_logs.event_type is recreated from every AuditEvent value, as in 0003).

Revision ID: 0006_polls
Revises: 0005_tag_timestamp_source
Create Date: 2026-12-09
"""
from __future__ import annotations

from alembic import op

from ingestor.storage.base import AuditEvent

revision = "0006_polls"
down_revision = "0005_tag_timestamp_source"
branch_labels = None
depends_on = None

CHECK = "audit_logs_event_type_check"
DEVICE_ID = "'^[a-z0-9][a-z0-9_-]{0,31}$'"
U32 = "BETWEEN 0 AND 4294967295"
TIME_SOURCE = "timestamp_source IS NULL OR timestamp_source IN ('node', 'gateway')"


def _check(values) -> str:
    listed = ", ".join("'" + v.replace("'", "''") + "'" for v in values)
    return f"ALTER TABLE audit_logs ADD CONSTRAINT {CHECK} CHECK (event_type IN ({listed}))"


def _append_only(table: str) -> None:
    op.execute(f"""
        CREATE TRIGGER {table}_no_update_delete BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION solaris_forbid_change()""")
    op.execute(f"""
        CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION solaris_forbid_change()""")


def upgrade() -> None:
    op.execute(f"""
        CREATE TABLE polls (
            id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            gateway_id       text NOT NULL CHECK (gateway_id ~ {DEVICE_ID}),
            poll_id          bigint NOT NULL CHECK (poll_id {U32}),
            sent_ts          timestamptz NOT NULL,
            interval_s       double precision NOT NULL CHECK (interval_s > 0),
            received_at      timestamptz NOT NULL,
            timestamp_source text CHECK ({TIME_SOURCE}),
            extra_data       jsonb NOT NULL DEFAULT '{{}}'::jsonb
        )""")
    # poll_id restarts with each Gateway run, so sent_ts is part of the key
    op.execute("CREATE UNIQUE INDEX polls_key ON polls (gateway_id, poll_id, sent_ts)")
    op.execute("CREATE INDEX polls_match ON polls (poll_id, sent_ts)")
    op.execute("CREATE INDEX polls_received ON polls (received_at)")
    _append_only("polls")

    op.execute(f"""
        CREATE TABLE poll_responses (
            id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            device_id         text NOT NULL CHECK (device_id ~ {DEVICE_ID}),
            poll_id           bigint NOT NULL CHECK (poll_id {U32}),
            "timestamp"       timestamptz NOT NULL,
            received_at       timestamptz NOT NULL,
            gw_received_at    timestamptz NOT NULL,
            timestamp_source  text CHECK ({TIME_SOURCE}),
            seq_num           bigint CHECK (seq_num {U32}),
            response_delay_ms bigint NOT NULL CHECK (response_delay_ms >= 0),
            rssi              integer NOT NULL,
            snr               double precision NOT NULL,
            node_rssi         integer CHECK (node_rssi BETWEEN -200 AND 0),
            node_snr          double precision CHECK (node_snr BETWEEN -50 AND 50),
            percentage        double precision CHECK (percentage BETWEEN 0 AND 100),
            name              text CHECK (char_length(name) BETWEEN 1 AND 32),
            poll_ref          bigint REFERENCES polls (id),
            extra_data        jsonb NOT NULL DEFAULT '{{}}'::jsonb
        )""")
    op.execute("CREATE UNIQUE INDEX poll_responses_key ON poll_responses (device_id, poll_id, gw_received_at)")
    op.execute("CREATE INDEX poll_responses_node_received ON poll_responses (device_id, received_at)")
    op.execute("CREATE INDEX poll_responses_received ON poll_responses (received_at)")
    op.execute("CREATE INDEX poll_responses_poll_ref ON poll_responses (poll_ref)")
    _append_only("poll_responses")

    op.execute(f"ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute(_check(e.value for e in AuditEvent))


def downgrade() -> None:
    # only possible while no poll_unmatched audit exists (audit rows are immutable)
    op.execute(f"ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute(_check(e.value for e in AuditEvent if e is not AuditEvent.POLL_UNMATCHED))
    op.execute("DROP TABLE IF EXISTS poll_responses")
    op.execute("DROP TABLE IF EXISTS polls")
