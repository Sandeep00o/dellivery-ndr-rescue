from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_phone_for_dedup, mask_phone, redact_text, sanitize_for_logging
from app.db.repositories.ndr_records import NDRRecordRepository
from app.db.repositories.shipments import ShipmentRepository
from app.db.repositories.timeline import TimelineRepository
from app.integrations.tms.client import TMSClient
from app.integrations.tms.schemas import TMSNDREvent, TMSShipmentDetail

logger = logging.getLogger(__name__)


@dataclass
class SyncSummary:
    pages_fetched: int = 0
    events_seen: int = 0
    ndr_created: int = 0
    ndr_updated: int = 0
    timeline_events_inserted: int = 0


class ShipmentSyncService:
    """Synchronizes NDR events and shipment timelines from TMS into PostgreSQL."""

    def __init__(
        self,
        session: AsyncSession,
        tms_client: TMSClient,
        *,
        phone_hash_secret: str | None = None,
    ) -> None:
        self._session = session
        self._tms = tms_client
        self._phone_hash_secret = (
            phone_hash_secret
            if phone_hash_secret is not None
            else (get_settings().phone_hash_secret.get_secret_value() or None)
        )
        self._shipments = ShipmentRepository(session)
        self._ndrs = NDRRecordRepository(session)
        self._timeline = TimelineRepository(session)

    async def ingest_ndr_event(
        self, event: TMSNDREvent, *, status: str = "open"
    ) -> tuple[bool, bool]:
        """Persist a single NDR event and upsert its parent shipment without raw PII.

        Returns `(ndr_created, timeline_inserted)`.
        """
        phone = event.customer.phone if event.customer else None
        preferred_lang = event.customer.preferred_language if event.customer else None
        city = event.address.city if event.address else None
        pincode = event.address.pincode if event.address else None
        items_summary = [item.model_dump() for item in event.items] if event.items else None
        cod_amount = (
            Decimal(str(event.cod_amount)) if event.cod_amount is not None else None
        )
        remark_redacted = redact_text(event.courier_remark) if event.courier_remark else None

        shipment = await self._shipments.upsert(
            awb=event.awb,
            brand=event.brand,
            status="NDR" if status == "open" else status,
            payment_mode=event.payment_mode,
            cod_amount=cod_amount,
            city=city,
            pincode=pincode,
            preferred_language=preferred_lang,
            customer_phone_hash=hash_phone_for_dedup(phone, secret=self._phone_hash_secret),
            customer_phone_masked=mask_phone(phone) if phone else None,
            latest_attempt_no=event.attempt_no,
            items_summary=items_summary,
            last_synced_at=datetime.now(tz=timezone.utc),
            preserve_resolved_status=(status == "open"),
        )

        # Store only non-PII metadata inside raw_metadata
        sanitized_meta: dict[str, Any] = sanitize_for_logging(
            {
                "brand": event.brand,
                "payment_mode": event.payment_mode,
                "cod_amount": event.cod_amount,
                "city": city,
                "pincode": pincode,
                "preferred_language": preferred_lang,
                "items": items_summary,
            }
        )

        _, ndr_created = await self._ndrs.upsert(
            ndr_id=event.ndr_id,
            shipment_id=shipment.id,
            awb=event.awb,
            reason_code=event.reason_code,
            courier_remark=remark_redacted,
            attempt_no=event.attempt_no,
            attempted_at=event.attempted_at,
            status=status,
            raw_metadata=sanitized_meta,
        )

        timeline_inserted = await self._timeline.add_event_idempotent(
            shipment_id=shipment.id,
            awb=event.awb,
            source="ndr_sync",
            event_type="DELIVERY_FAILED",
            occurred_at=event.attempted_at,
            description=redact_text(event.reason_code),
            metadata_sanitized=sanitize_for_logging(
                {
                    "ndr_id": event.ndr_id,
                    "attempt_no": event.attempt_no,
                    "courier_remark": remark_redacted,
                }
            ),
        )
        return ndr_created, timeline_inserted

    async def sync_ndr_feed(
        self,
        *,
        status: str = "open",
        per_page: int = 50,
        awb: str | None = None,
        max_pages: int | None = None,
    ) -> SyncSummary:
        """Paginate through `GET /v1/ndr` and persist events idempotently."""
        summary = SyncSummary()
        seen_ids: set[str] = set()

        async for page in self._tms.iter_ndr_pages(
            status=status,
            per_page=per_page,
            awb=awb,
            max_pages=max_pages,
        ):
            summary.pages_fetched += 1
            try:
                for event in page.data:
                    if event.ndr_id in seen_ids:
                        continue
                    seen_ids.add(event.ndr_id)
                    summary.events_seen += 1

                    ndr_created, tl_inserted = await self.ingest_ndr_event(event, status=status)
                    if ndr_created:
                        summary.ndr_created += 1
                    else:
                        summary.ndr_updated += 1
                    if tl_inserted:
                        summary.timeline_events_inserted += 1

                # Commit per page so partial progress survives transient failures.
                await self._session.commit()
            except Exception:
                await self._session.rollback()
                raise

        logger.info(
            "Completed NDR feed synchronization",
            extra={
                "status": status,
                "pages_fetched": summary.pages_fetched,
                "events_seen": summary.events_seen,
                "ndr_created": summary.ndr_created,
                "ndr_updated": summary.ndr_updated,
                "timeline_events_inserted": summary.timeline_events_inserted,
            },
        )
        return summary

    async def sync_shipment_detail(self, awb: str) -> tuple[TMSShipmentDetail, int]:
        """Fetch and persist shipment state and timeline events from `GET /v1/shipments/{awb}`."""
        detail = await self._tms.get_shipment(awb)
        cod_amount = (
            Decimal(str(detail.cod_amount)) if detail.cod_amount is not None else None
        )
        try:
            shipment = await self._shipments.upsert(
                awb=detail.awb,
                brand=detail.brand,
                status=detail.status,
                payment_mode=detail.payment_mode,
                cod_amount=cod_amount,
                city=detail.address.city if detail.address else None,
                pincode=detail.address.pincode if detail.address else None,
                opted_out=detail.opted_out,
                last_synced_at=datetime.now(tz=timezone.utc),
            )

            inserted = 0
            for entry in detail.timeline:
                # Live TMS embeds raw line1 inside ADDRESS_UPDATED and payment URLs inside PAYMENT_LINK_SENT.
                if entry.event == "ADDRESS_UPDATED":
                    safe_detail = "Address updated (street redacted)"
                elif entry.event == "PAYMENT_LINK_SENT":
                    safe_detail = "Payment link sent ([REDACTED_URL])"
                else:
                    safe_detail = redact_text(entry.detail) if entry.detail else None
                was_inserted = await self._timeline.add_event_idempotent(
                    shipment_id=shipment.id,
                    awb=detail.awb,
                    source="tms",
                    actor="system",
                    event_type=entry.event,
                    occurred_at=entry.at,
                    description=safe_detail,
                    metadata_sanitized=None,
                )
                if was_inserted:
                    inserted += 1

            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return detail, inserted