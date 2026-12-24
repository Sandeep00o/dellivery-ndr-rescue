from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.db.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.db.models.shipment import Shipment


class ShipmentTimelineEvent(TimestampMixin, Base):
    """Deduplicated, auditable timeline event for a shipment."""

    __tablename__ = "shipment_timeline_events"
    __table_args__ = (
        UniqueConstraint(
            "shipment_id",
            "event_fingerprint",
            name="uq_timeline_shipment_event_fp",
        ),
        Index("ix_timeline_awb_occurred", "awb", "occurred_at"),
        Index("ix_timeline_actor", "actor"),
        Index("ix_timeline_conversation_id", "conversation_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    shipment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="tms")
    actor: Mapped[str] = mapped_column(String(24), nullable=False, default="system")
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    event_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_sanitized: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    # Audit correlation links (all nullable for events outside a conversation/TMS write)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    action_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversation_actions.id", ondelete="SET NULL"),
        nullable=True,
    )
    operation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tms_operations.id", ondelete="SET NULL"),
        nullable=True,
    )

    shipment: Mapped[Shipment] = relationship(back_populates="timeline_events")
