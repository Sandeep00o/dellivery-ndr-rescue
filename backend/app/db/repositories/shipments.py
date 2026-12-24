from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.shipment import Shipment

# Once a shipment reaches a resolved/suppressed status locally, an open NDR
# feed poll must not regress it back to "NDR".
_TERMINAL_OR_OPTED_OUT_STATUSES = frozenset(
    {
        "opted_out",
        "reattempt_scheduled",
        "address_updated",
        "prepaid_link_sent",
        "prepaid_pending",
        "rto_requested",
        "rto_confirmed",
        "rto",
        "closed",
        "delivered",
    }
)


class ShipmentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_awb(self, awb: str) -> Shipment | None:
        result = await self._session.execute(select(Shipment).where(Shipment.awb == awb))
        return result.scalar_one_or_none()

    async def list_shipments(
        self,
        *,
        status: str | None = None,
        brand: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Shipment], int]:
        filters = []
        if status:
            filters.append(Shipment.status == status)
        if brand:
            filters.append(Shipment.brand == brand)

        count_stmt = select(func.count(Shipment.id)).where(*filters)
        total = int((await self._session.execute(count_stmt)).scalar_one())

        stmt = (
            select(Shipment)
            .where(*filters)
            .order_by(Shipment.updated_at.desc(), Shipment.awb.asc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await self._session.execute(stmt)).scalars().all())
        return rows, total

    async def upsert(
        self,
        *,
        awb: str,
        brand: str,
        status: str = "open",
        payment_mode: str = "COD",
        cod_amount: Decimal | None = None,
        city: str | None = None,
        pincode: str | None = None,
        preferred_language: str | None = None,
        customer_phone_hash: str | None = None,
        customer_phone_masked: str | None = None,
        opted_out: bool | None = None,
        latest_attempt_no: int | None = None,
        items_summary: list[dict[str, Any]] | None = None,
        last_synced_at: datetime | None = None,
        preserve_resolved_status: bool = False,
    ) -> Shipment:
        insert_values: dict[str, Any] = {
            "awb": awb,
            "brand": brand,
            "status": status,
            "payment_mode": payment_mode,
            "cod_amount": cod_amount,
            "city": city,
            "pincode": pincode,
            "preferred_language": preferred_language,
            "customer_phone_hash": customer_phone_hash,
            "customer_phone_masked": customer_phone_masked,
            "opted_out": bool(opted_out) if opted_out is not None else False,
            "latest_attempt_no": latest_attempt_no,
            "items_summary": items_summary,
            "last_synced_at": last_synced_at,
        }

        if preserve_resolved_status:
            # Never regress opted-out or resolved shipments back to "NDR" during feed polling.
            status_expr = case(
                (
                    or_(
                        Shipment.opted_out.is_(True),
                        func.lower(Shipment.status).in_(_TERMINAL_OR_OPTED_OUT_STATUSES),
                    ),
                    Shipment.status,
                ),
                else_=status,
            )
        else:
            # Even during detail syncs, never clear an opted_out status once set.
            status_expr = case(
                (Shipment.opted_out.is_(True), Shipment.status),
                else_=status,
            )

        update_values: dict[str, Any] = {
            "brand": brand,
            "status": status_expr,
            "payment_mode": payment_mode,
            "updated_at": func.now(),
        }
        # Monotonic opt-out latch: once opted_out is True, never flip back to False via sync.
        if opted_out is not None:
            update_values["opted_out"] = or_(Shipment.opted_out, bool(opted_out))

        for col, val in (
            ("cod_amount", cod_amount),
            ("city", city),
            ("pincode", pincode),
            ("preferred_language", preferred_language),
            ("customer_phone_hash", customer_phone_hash),
            ("customer_phone_masked", customer_phone_masked),
            ("latest_attempt_no", latest_attempt_no),
            ("items_summary", items_summary),
            ("last_synced_at", last_synced_at),
        ):
            if val is not None:
                update_values[col] = val

        stmt = (
            pg_insert(Shipment)
            .values(**insert_values)
            .on_conflict_do_update(constraint="uq_shipments_awb", set_=update_values)
            .returning(Shipment)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one()

    async def mark_opted_out(self, awb: str) -> None:
        shipment = await self.get_by_awb(awb)
        if shipment is not None:
            shipment.opted_out = True
            shipment.status = "opted_out"
            await self._session.flush()