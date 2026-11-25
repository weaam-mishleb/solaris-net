"""Allow the INFO audit `seq_gap` (contract v0.1 section 5.5 after #29: a seq_num gap is not a lost message).

The CHECK on audit_logs.event_type is recreated from every AuditEvent value, so `seq_gap` is
allowed and the old `sequence_gap` stays allowed for the rows already stored (never written again).
specs/005-ha-dashboard-telemetry/data-model.md section 7, FR-070.

Revision ID: 0003_seq_gap_audit
Revises: 0002_tag_sightings
Create Date: 2026-11-26
"""
from __future__ import annotations

from alembic import op

from ingestor.storage.base import AuditEvent

revision = "0003_seq_gap_audit"
down_revision = "0002_tag_sightings"
branch_labels = None
depends_on = None

CHECK = "audit_logs_event_type_check"   # PostgreSQL's name for the inline CHECK of 0001


def _check(values) -> str:
    listed = ", ".join("'" + v.replace("'", "''") + "'" for v in values)
    return f"ALTER TABLE audit_logs ADD CONSTRAINT {CHECK} CHECK (event_type IN ({listed}))"


def upgrade() -> None:
    op.execute(f"ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute(_check(e.value for e in AuditEvent))


def downgrade() -> None:
    # only possible while no seq_gap row exists (audit rows are immutable)
    op.execute(f"ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute(_check(e.value for e in AuditEvent if e is not AuditEvent.SEQ_GAP))
