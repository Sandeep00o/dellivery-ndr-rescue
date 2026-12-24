"""Add M4 audit fields (actor, conversation_id, action_id, operation_id) to timeline events.

Revision ID: 0003_m4_shipment_timeline
Revises: 0002_conversation_engine
Create Date: 2026-12-24
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_m4_shipment_timeline"
down_revision: str | None = "0002_conversation_engine"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "shipment_timeline_events",
        sa.Column("actor", sa.String(length=24), nullable=False, server_default="system"),
    )
    op.add_column(
        "shipment_timeline_events",
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "shipment_timeline_events",
        sa.Column(
            "action_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversation_actions.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "shipment_timeline_events",
        sa.Column(
            "operation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tms_operations.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_timeline_actor", "shipment_timeline_events", ["actor"])
    op.create_index(
        "ix_timeline_conversation_id",
        "shipment_timeline_events",
        ["conversation_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_timeline_conversation_id", table_name="shipment_timeline_events")
    op.drop_index("ix_timeline_actor", table_name="shipment_timeline_events")
    op.drop_column("shipment_timeline_events", "operation_id")
    op.drop_column("shipment_timeline_events", "action_id")
    op.drop_column("shipment_timeline_events", "conversation_id")
    op.drop_column("shipment_timeline_events", "actor")
