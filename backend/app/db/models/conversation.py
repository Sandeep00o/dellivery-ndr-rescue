from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.db.models.mixins import TimestampMixin


class ConversationState(StrEnum):
    GREETING_SENT = "greeting_sent"
    AWAITING_REMINDER_REPLY = "awaiting_reminder_reply"
    AWAITING_SLOT = "awaiting_slot"
    AWAITING_ADDRESS = "awaiting_address"
    AWAITING_PINCODE = "awaiting_pincode"
    AWAITING_REFUSAL_CONFIRMATION = "awaiting_refusal_confirmation"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    RESOLVED = "resolved"
    WRITE_FAILED = "write_failed"
    OPTED_OUT = "opted_out"
    CLOSED_POLITELY = "closed_politely"
    ESCALATED_OPS = "escalated_ops"


class ConversationStatus(StrEnum):
    ACTIVE = "active"
    RESOLVED = "resolved"
    OPTED_OUT = "opted_out"
    ESCALATED = "escalated"
    CLOSED = "closed"


class Conversation(TimestampMixin, Base):
    """Persistent NDR rescue conversation state bound to a shipment/AWB."""

    __tablename__ = "conversations"
    __table_args__ = (
        Index("ix_conversations_awb_status", "awb", "status"),
        Index("ix_conversations_state_updated", "state", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    shipment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shipments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    state: Mapped[str] = mapped_column(
        String(48), nullable=False, default=ConversationState.GREETING_SENT.value, index=True
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ConversationStatus.ACTIVE.value, index=True
    )
    reminder_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)

    # Structured workflow slots; street line1/landmark are scrubbed once written or closed.
    collected_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    pending_action: Mapped[str | None] = mapped_column(String(48), nullable=True)
    pending_action_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    outcome: Mapped[str | None] = mapped_column(String(48), nullable=True)
    opted_out: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Human takeover control state (M5 Operations Console)
    control_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="ai", index=True
    )
    assigned_operator: Mapped[str | None] = mapped_column(
        String(120), nullable=True, index=True
    )
    taken_over_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    handed_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    takeover_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    messages: Mapped[list[ConversationMessage]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ConversationMessage.seq_no",
    )
    transitions: Mapped[list[ConversationStateTransition]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
    )
    actions: Mapped[list[ConversationAction]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
    )


class ConversationMessage(Base):
    """Persisted customer, agent, or system turn within a conversation."""

    __tablename__ = "conversation_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "seq_no", name="uq_conv_msg_seq"),
        Index("ix_conv_msg_conv_created", "conversation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seq_no: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    intent: Mapped[str | None] = mapped_column(String(48), nullable=True)
    nlu_source: Mapped[str | None] = mapped_column(String(24), nullable=True)
    operator_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class ConversationStateTransition(Base):
    """Immutable audit log of every deterministic state machine transition."""

    __tablename__ = "conversation_state_transitions"
    __table_args__ = (
        Index("ix_conv_transition_conv_created", "conversation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_state: Mapped[str] = mapped_column(String(48), nullable=False)
    to_state: Mapped[str] = mapped_column(String(48), nullable=False)
    trigger: Mapped[str] = mapped_column(String(64), nullable=False)
    detected_intent: Mapped[str | None] = mapped_column(String(48), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    conversation: Mapped[Conversation] = relationship(back_populates="transitions")


class ConversationAction(Base):
    """Persisted audit log of every business action and TMS call attempt."""

    __tablename__ = "conversation_actions"
    __table_args__ = (
        Index("ix_conv_action_conv_created", "conversation_id", "created_at"),
        Index("ix_conv_action_awb_type", "awb", "action_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    shipment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shipments.id", ondelete="SET NULL"),
        nullable=True,
    )
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action_type: Mapped[str] = mapped_column(String(48), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    payload_sanitized: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    result_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    conversation: Mapped[Conversation] = relationship(back_populates="actions")
