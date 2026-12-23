from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import redact_text
from app.db.models.tms_operation import TMSOperation, TMSOperationStatus


class TMSOperationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_idempotency_key(self, idempotency_key: str) -> TMSOperation | None:
        stmt = select(TMSOperation).where(TMSOperation.idempotency_key == idempotency_key)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_by_idempotency_key_for_update(
        self, idempotency_key: str
    ) -> TMSOperation | None:
        stmt = (
            select(TMSOperation)
            .where(TMSOperation.idempotency_key == idempotency_key)
            .with_for_update()
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def create_or_get(
        self,
        *,
        idempotency_key: str,
        operation_type: str,
        shipment_id: uuid.UUID | None,
        awb: str,
        http_method: str,
        endpoint_path: str,
        request_fingerprint: str,
        payload_sanitized: dict[str, Any],
    ) -> tuple[TMSOperation, bool]:
        """Atomically create a TMSOperation row or fetch and lock the existing row.

        Uses `SELECT ... FOR UPDATE` so concurrent callers for the same
        idempotency key serialize cleanly inside PostgreSQL.
        """
        existing = await self.get_by_idempotency_key_for_update(idempotency_key)
        if existing is not None:
            return existing, False

        op = TMSOperation(
            idempotency_key=idempotency_key,
            operation_type=operation_type,
            shipment_id=shipment_id,
            awb=awb,
            http_method=http_method.upper(),
            endpoint_path=endpoint_path,
            request_fingerprint=request_fingerprint,
            payload_sanitized=payload_sanitized,
            status=TMSOperationStatus.PENDING.value,
            attempt_count=0,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(op)
                await self._session.flush()
            return op, True
        except IntegrityError:
            existing = await self.get_by_idempotency_key_for_update(idempotency_key)
            if existing is None:
                raise
            return existing, False

    async def mark_in_flight(self, op: TMSOperation) -> TMSOperation:
        op.status = TMSOperationStatus.IN_FLIGHT.value
        op.attempt_count += 1
        op.next_retry_at = None
        await self._session.flush()
        return op

    async def mark_succeeded(
        self,
        op: TMSOperation,
        *,
        http_status: int | None,
        response_summary: dict[str, Any] | None = None,
        verification_note: str | None = None,
    ) -> TMSOperation:
        now = datetime.now(tz=timezone.utc)
        op.status = TMSOperationStatus.SUCCEEDED.value
        op.last_http_status = http_status
        op.last_error_type = None
        op.last_error_message = None
        op.response_summary = response_summary
        op.next_retry_at = None
        op.completed_at = now
        if verification_note:
            op.verified_at = now
            op.verification_note = redact_text(verification_note)
        await self._session.flush()
        return op

    async def mark_failed_permanent(
        self,
        op: TMSOperation,
        *,
        http_status: int | None,
        error_type: str,
        error_message: str,
    ) -> TMSOperation:
        op.status = TMSOperationStatus.FAILED_PERMANENT.value
        op.last_http_status = http_status
        op.last_error_type = error_type
        op.last_error_message = redact_text(error_message)[:1000]
        op.next_retry_at = None
        op.completed_at = datetime.now(tz=timezone.utc)
        await self._session.flush()
        return op

    async def mark_failed_retryable(
        self,
        op: TMSOperation,
        *,
        http_status: int | None,
        error_type: str,
        error_message: str,
        next_retry_at: datetime | None = None,
    ) -> TMSOperation:
        op.status = TMSOperationStatus.FAILED_RETRYABLE.value
        op.last_http_status = http_status
        op.last_error_type = error_type
        op.last_error_message = redact_text(error_message)[:1000]
        op.next_retry_at = next_retry_at
        await self._session.flush()
        return op

    async def mark_uncertain(
        self,
        op: TMSOperation,
        *,
        error_type: str,
        error_message: str,
        verification_note: str | None = None,
        http_status: int | None = None,
    ) -> TMSOperation:
        op.status = TMSOperationStatus.UNCERTAIN.value
        op.last_http_status = http_status
        op.last_error_type = error_type
        op.last_error_message = redact_text(error_message)[:1000]
        if verification_note:
            op.verified_at = datetime.now(tz=timezone.utc)
            op.verification_note = redact_text(verification_note)
        await self._session.flush()
        return op