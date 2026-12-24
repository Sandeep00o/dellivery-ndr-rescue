from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import redact_text, sanitize_for_logging
from app.db.models.timeline_event import ShipmentTimelineEvent


def compute_event_fingerprint(
    *,
    source: str,
    event_type: str,
    occurred_at: datetime | None,
    description: str | None,
    metadata: dict[str, Any] | None = None,
    actor: str = "system",
) -> str:
    """Compute a stable SHA-256 fingerprint to deduplicate timeline events."""
    canonical = json.dumps(
        {
            "source": source,
            "actor": actor,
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
        actor: str = "system",
        description: str | None = None,
        metadata_sanitized: dict[str, Any] | None = None,
        conversation_id: uuid.UUID | None = None,
        action_id: uuid.UUID | None = None,
        operation_id: uuid.UUID | None = None,
        event_fingerprint: str | None = None,
    ) -> bool:
        """Insert a PII-safe timeline event if its fingerprint does not already exist.

        Returns True when a new row was inserted, False when deduplicated.
        """
        safe_desc = redact_text(description) if description is not None else None
        safe_meta = (
            sanitize_for_logging(metadata_sanitized) if metadata_sanitized is not None else None
        )
        fingerprint = event_fingerprint or compute_event_fingerprint(
            source=source,
            actor=actor,
            event_type=event_type,
            occurred_at=occurred_at,
            description=safe_desc,
            metadata=safe_meta,
        )
        stmt = (
            pg_insert(ShipmentTimelineEvent)
            .values(
                shipment_id=shipment_id,
                awb=awb,
                source=source,
                actor=actor,
                event_type=event_type,
                event_fingerprint=fingerprint,
                occurred_at=occurred_at,
                description=safe_desc,
                metadata_sanitized=safe_meta,
                conversation_id=conversation_id,
                action_id=action_id,
                operation_id=operation_id,
            )
            .on_conflict_do_nothing(constraint="uq_timeline_shipment_event_fp")
            .returning(ShipmentTimelineEvent.id)
        )
        inserted = (await self._session.execute(stmt)).scalar_one_or_none()
        return inserted is not None

    async def record_human_intervention(
        self,
        *,
        shipment_id: uuid.UUID,
        awb: str,
        event_type: str = "HUMAN_INTERVENTION",
        description: str,
        conversation_id: uuid.UUID | None = None,
        metadata_sanitized: dict[str, Any] | None = None,
        occurred_at: datetime | None = None,
    ) -> bool:
        """Record an auditable ops/human agent action on a shipment timeline."""
        return await self.add_event_idempotent(
            shipment_id=shipment_id,
            awb=awb,
            source="ops_desk",
            actor="human_agent",
            event_type=event_type,
            occurred_at=occurred_at or datetime.now(tz=timezone.utc),
            description=description,
            metadata_sanitized=metadata_sanitized,
            conversation_id=conversation_id,
        )

    async def list_by_awb(self, awb: str) -> list[ShipmentTimelineEvent]:
        stmt = (
            select(ShipmentTimelineEvent)
            .where(ShipmentTimelineEvent.awb == awb)
            .order_by(
                ShipmentTimelineEvent.occurred_at.asc().nulls_last(),
                ShipmentTimelineEvent.created_at.asc(),
                ShipmentTimelineEvent.id.asc(),
            )
        )
        return list((await self._session.execute(stmt)).scalars().all())
