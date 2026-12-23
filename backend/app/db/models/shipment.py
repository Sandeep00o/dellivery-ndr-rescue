from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, DateTime, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.db.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.db.models.ndr_record import NDRRecord
    from app.db.models.timeline_event import ShipmentTimelineEvent
    from app.db.models.tms_operation import TMSOperation


class Shipment(TimestampMixin, Base):
    """Canonical shipment state synchronized from the Dellivery TMS.

    Intentionally excludes raw customer phone numbers, full names, and street
    addresses to minimize stored PII in compliance with legal requirements.
    """

    __tablename__ = "shipments"
    __table_args__ = (
        UniqueConstraint("awb", name="uq_shipments_awb"),
        Index("ix_shipments_status_updated", "status", "updated_at"),
        Index("ix_shipments_brand_status", "brand", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    brand: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(64), nullable=False, default="open", index=True)
    payment_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="COD")
    cod_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)

    # Non-street geographic metadata needed for pincode serviceability and language routing
    city: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    pincode: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)
    preferred_language: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # Privacy-preserving customer linkage (no raw phone number stored)
    customer_phone_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    customer_phone_masked: Mapped[str | None] = mapped_column(String(24), nullable=True)

    opted_out: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    latest_attempt_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    items_summary: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    ndr_records: Mapped[list[NDRRecord]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
    )
    timeline_events: Mapped[list[ShipmentTimelineEvent]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
    )
    tms_operations: Mapped[list[TMSOperation]] = relationship(
        back_populates="shipment",
    )
