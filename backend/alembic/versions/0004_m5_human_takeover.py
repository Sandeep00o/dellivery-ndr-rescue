"""Add human takeover control columns to conversations and operator_id to messages.

Revision ID: 0004_m5_human_takeover
Revises: 0003_m4_shipment_timeline
Create Date: 2026-12-25
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_m5_human_takeover"
down_revision: str | None = "0003_m4_shipment_timeline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("control_mode", sa.String(length=16), nullable=False, server_default="ai"),
    )
    op.add_column(
        "conversations",
        sa.Column("assigned_operator", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "conversations",
        sa.Column("taken_over_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "conversations",
        sa.Column("handed_back_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "conversations",
        sa.Column("takeover_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_conversations_control_mode", "conversations", ["control_mode"])
    op.create_index("ix_conversations_assigned_operator", "conversations", ["assigned_operator"])

    op.add_column(
        "conversation_messages",
        sa.Column("operator_id", sa.String(length=120), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("conversation_messages", "operator_id")
    op.drop_index("ix_conversations_assigned_operator", table_name="conversations")
    op.drop_index("ix_conversations_control_mode", table_name="conversations")
    op.drop_column("conversations", "takeover_version")
    op.drop_column("conversations", "handed_back_at")
    op.drop_column("conversations", "taken_over_at")
    op.drop_column("conversations", "assigned_operator")
    op.drop_column("conversations", "control_mode")
