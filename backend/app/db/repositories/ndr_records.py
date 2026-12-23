from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.ndr_record import NDRRecord


class NDRRecordRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_ndr_id(self, ndr_id: str) -> NDRRecord | None:
        result = await self._session.execute(select(NDRRecord).where(NDRRecord.ndr_id == ndr_id))
        return result.scalar_one_or_none()

    async def upsert(
        self,
        *,
        ndr_id: str,
        shipment_id: uuid.UUID,
        awb: str,
        reason_code: str,
        courier_remark: str | None,
        attempt_no: int,
        attempted_at: datetime,
        status: str = "open",
        raw_metadata: dict[str, Any] | None = None,
    ) -> tuple[NDRRecord, bool]:
        """Insert or update an NDR record atomically using PostgreSQL `xmax = 0`.

        Returns `(record, created_flag)` without a SELECT-then-INSERT race.
        """
        stmt = (
            pg_insert(NDRRecord)
            .values(
                ndr_id=ndr_id,
                shipment_id=shipment_id,
                awb=awb,
                reason_code=reason_code,
                courier_remark=courier_remark,
                attempt_no=attempt_no,
                attempted_at=attempted_at,
                status=status,
                raw_metadata=raw_metadata,
            )
            .on_conflict_do_update(
                constraint="uq_ndr_records_ndr_id",
                set_={
                    "reason_code": reason_code,
                    "courier_remark": courier_remark,
                    "attempt_no": attempt_no,
                    "attempted_at": attempted_at,
                    "status": status,
                    "raw_metadata": raw_metadata,
                    "updated_at": func.now(),
                },
            )
            .returning(NDRRecord, literal_column("(xmax = 0)").label("inserted"))
        )
        row = (await self._session.execute(stmt)).one()
        return row[0], bool(row[1])

    async def list_by_awb(self, awb: str) -> list[NDRRecord]:
        stmt = (
            select(NDRRecord)
            .where(NDRRecord.awb == awb)
            .order_by(NDRRecord.attempted_at.desc(), NDRRecord.attempt_no.desc())
        )
        return list((await self._session.execute(stmt)).scalars().all())