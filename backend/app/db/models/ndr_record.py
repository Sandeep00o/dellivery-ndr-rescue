from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.db.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.db.models.shipment import Shipment


class NDRRecord(TimestampMixin, Base):
    """Persisted non-delivery report event ingested from the TMS NDR feed."""

    __tablename__ = "ndr_records"
    __table_args__ = (
        UniqueConstraint("ndr_id", name="uq_ndr_records_ndr_id"),
        Index("ix_ndr_records_awb_attempt", "awb", "attempt_no"),
        Index("ix_ndr_records_status_attempted_at", "status", "attempted_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ndr_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    shipment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    courier_remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open", index=True)
    raw_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    shipment: Mapped[Shipment] = relationship(back_populates="ndr_records")
