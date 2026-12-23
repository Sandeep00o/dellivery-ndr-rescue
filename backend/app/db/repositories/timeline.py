from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.timeline_event import ShipmentTimelineEvent


def compute_event_fingerprint(
    *,
    source: str,
    event_type: str,
    occurred_at: datetime | None,
    description: str | None,
    metadata: dict[str, Any] | None = None,
) -> str:
    """Compute a stable SHA-256 fingerprint to deduplicate timeline events."""
    canonical = json.dumps(
        {
            "source": source,
            "event_type": event_type,
            "occurred_at": occurred_at.isoformat() if occurred_at else None,
            "description": description or "",
            "metadata": metadata or {},
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class TimelineRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_event_idempotent(
        self,
        *,
        shipment_id: uuid.UUID,
        awb: str,
        source: str,
        event_type: str,
        occurred_at: datetime | None,
        description: str | None = None,
        metadata_sanitized: dict[str, Any] | None = None,
        event_fingerprint: str | None = None,
    ) -> bool:
        """Insert a timeline event if its fingerprint does not already exist.

        Returns True when a new row was inserted, False when deduplicated.
        """
        fingerprint = event_fingerprint or compute_event_fingerprint(
            source=source,
            event_type=event_type,
            occurred_at=occurred_at,
            description=description,
            metadata=metadata_sanitized,
        )
        stmt = (
            pg_insert(ShipmentTimelineEvent)
            .values(
                shipment_id=shipment_id,
                awb=awb,
                source=source,
                event_type=event_type,
                event_fingerprint=fingerprint,
                occurred_at=occurred_at,
                description=description,
                metadata_sanitized=metadata_sanitized,
            )
            .on_conflict_do_nothing(constraint="uq_timeline_shipment_event_fp")
            .returning(ShipmentTimelineEvent.id)
        )
        inserted = (await self._session.execute(stmt)).scalar_one_or_none()
        return inserted is not None

    async def list_by_awb(self, awb: str) -> list[ShipmentTimelineEvent]:
        stmt = (
            select(ShipmentTimelineEvent)
            .where(ShipmentTimelineEvent.awb == awb)
            .order_by(
                ShipmentTimelineEvent.occurred_at.asc().nulls_last(),
                ShipmentTimelineEvent.created_at.asc(),
            )
        )
        return list((await self._session.execute(stmt)).scalars().all())
