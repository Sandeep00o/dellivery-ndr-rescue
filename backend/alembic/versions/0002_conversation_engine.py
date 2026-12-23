"""Add conversation engine tables (conversations, messages, transitions, actions).

Revision ID: 0002_conversation_engine
Revises: 0001_initial_schema
Create Date: 2026-12-23
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_conversation_engine"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "shipment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shipments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("awb", sa.String(length=64), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("state", sa.String(length=48), nullable=False, server_default="greeting_sent"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("reminder_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("city", sa.String(length=120), nullable=True),
        sa.Column(
            "collected_data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("pending_action", sa.String(length=48), nullable=True),
        sa.Column(
            "pending_action_confirmed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("outcome", sa.String(length=48), nullable=True),
        sa.Column("opted_out", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_conversations_shipment_id", "conversations", ["shipment_id"])
    op.create_index("ix_conversations_awb", "conversations", ["awb"])
    op.create_index("ix_conversations_reason_code", "conversations", ["reason_code"])
    op.create_index("ix_conversations_state", "conversations", ["state"])
    op.create_index("ix_conversations_status", "conversations", ["status"])
    op.create_index("ix_conversations_awb_status", "conversations", ["awb", "status"])
    op.create_index("ix_conversations_state_updated", "conversations", ["state", "updated_at"])

    op.create_table(
        "conversation_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq_no", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=True),
        sa.Column("intent", sa.String(length=48), nullable=True),
        sa.Column("nlu_source", sa.String(length=24), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("conversation_id", "seq_no", name="uq_conv_msg_seq"),
    )
    op.create_index("ix_conversation_messages_conversation_id", "conversation_messages", ["conversation_id"])
    op.create_index("ix_conv_msg_conv_created", "conversation_messages", ["conversation_id", "created_at"])

    op.create_table(
        "conversation_state_transitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_state", sa.String(length=48), nullable=False),
        sa.Column("to_state", sa.String(length=48), nullable=False),
        sa.Column("trigger", sa.String(length=64), nullable=False),
        sa.Column("detected_intent", sa.String(length=48), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_conversation_state_transitions_conversation_id",
        "conversation_state_transitions",
        ["conversation_id"],
    )
    op.create_index(
        "ix_conv_transition_conv_created",
        "conversation_state_transitions",
        ["conversation_id", "created_at"],
    )

    op.create_table(
        "conversation_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "shipment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shipments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("awb", sa.String(length=64), nullable=False),
        sa.Column("action_type", sa.String(length=48), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "payload_sanitized",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("result_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_conversation_actions_conversation_id", "conversation_actions", ["conversation_id"])
    op.create_index("ix_conversation_actions_awb", "conversation_actions", ["awb"])
    op.create_index("ix_conversation_actions_idempotency_key", "conversation_actions", ["idempotency_key"])
    op.create_index("ix_conv_action_conv_created", "conversation_actions", ["conversation_id", "created_at"])
    op.create_index("ix_conv_action_awb_type", "conversation_actions", ["awb", "action_type"])


def downgrade() -> None:
    op.drop_table("conversation_actions")
    op.drop_table("conversation_state_transitions")
    op.drop_table("conversation_messages")
    op.drop_table("conversations")
