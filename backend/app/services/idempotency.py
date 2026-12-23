from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import sanitize_for_logging
from app.db.models.tms_operation import TMSOperation, TMSOperationStatus
from app.db.repositories.tms_operations import TMSOperationRepository
from app.integrations.tms.exceptions import (
    TMSIdempotencyConflictError,
    TMSOperationInFlightError,
)


def canonical_payload_json(payload: dict[str, Any]) -> str:
    """Serialize a request payload deterministically for hashing and key generation."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def compute_request_fingerprint(payload: dict[str, Any]) -> str:
    """Compute a SHA-256 fingerprint of a normalized request payload."""
    canonical = canonical_payload_json(payload)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def generate_idempotency_key(
    operation_type: str,
    awb: str,
    business_scope: dict[str, Any],
) -> str:
    """Generate a deterministic idempotency key for a logical business operation.

    Calling this with the same operation type, AWB, and business parameters
    always returns the exact same key — never a random UUID per HTTP attempt.
    """
    op_norm = operation_type.strip().lower().replace(" ", "_")
    awb_norm = awb.strip().upper()
    digest = hashlib.sha256(
        f"{op_norm}|{awb_norm}|{canonical_payload_json(business_scope)}".encode("utf-8")
    ).hexdigest()[:32]
    return f"ndr-{op_norm}-{awb_norm}-{digest}"


class IdempotencyService:
    """PostgreSQL-backed idempotency ledger for TMS write operations."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        in_flight_lease_seconds: float = 60.0,
    ) -> None:
        self._session = session
        self._repo = TMSOperationRepository(session)
        self._in_flight_lease_seconds = in_flight_lease_seconds

    def _is_lease_active(self, op: TMSOperation) -> bool:
        if op.status != TMSOperationStatus.IN_FLIGHT.value:
            return False
        updated = op.updated_at
        if updated is None:
            return True
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        age = (datetime.now(tz=timezone.utc) - updated).total_seconds()
        return age < self._in_flight_lease_seconds

    async def prepare_operation(
        self,
        *,
        idempotency_key: str,
        operation_type: str,
        awb: str,
        http_method: str,
        endpoint_path: str,
        payload: dict[str, Any],
        shipment_id=None,
    ) -> tuple[TMSOperation, bool]:
        """Register or lock an operation before dispatching to the TMS.

        Returns `(operation, should_execute)`:
        - Raises `TMSIdempotencyConflictError` if the key already exists with a
          different payload fingerprint.
        - Raises `TMSOperationInFlightError` if another caller holds an active
          in-flight lease for the same idempotency key.
        - Returns `should_execute=False` when the operation already succeeded or
          permanently failed (preventing duplicate business actions).
        - Returns `should_execute=True` when the operation is new, retryable,
          uncertain, or has an expired in-flight lease (reusing exact same key).
        """
        fingerprint = compute_request_fingerprint(payload)
        sanitized_payload = sanitize_for_logging(payload)

        op, created = await self._repo.create_or_get(
            idempotency_key=idempotency_key,
            operation_type=operation_type,
            shipment_id=shipment_id,
            awb=awb,
            http_method=http_method,
            endpoint_path=endpoint_path,
            request_fingerprint=fingerprint,
            payload_sanitized=sanitized_payload,
        )

        if not created and op.request_fingerprint != fingerprint:
            raise TMSIdempotencyConflictError(
                f"Idempotency key '{idempotency_key}' was already used with a different payload.",
                method=http_method,
                endpoint=endpoint_path,
            )

        if op.status in (
            TMSOperationStatus.SUCCEEDED.value,
            TMSOperationStatus.FAILED_PERMANENT.value,
        ):
            return op, False

        if self._is_lease_active(op):
            raise TMSOperationInFlightError(
                f"Operation '{idempotency_key}' is currently in flight; aborting duplicate dispatch.",
                method=http_method,
                endpoint=endpoint_path,
            )

        return op, True

    async def mark_attempt_started(self, op: TMSOperation, *, commit: bool = True) -> TMSOperation:
        """Persist `in_flight` state before the external HTTP POST leaves the process."""
        await self._repo.mark_in_flight(op)
        if commit:
            await self._session.commit()
        return op

    async def record_success(
        self,
        op: TMSOperation,
        *,
        http_status: int | None,
        response_data: dict[str, Any] | None = None,
        verification_note: str | None = None,
    ) -> TMSOperation:
        summary = sanitize_for_logging(response_data) if response_data is not None else None
        return await self._repo.mark_succeeded(
            op,
            http_status=http_status,
            response_summary=summary,
            verification_note=verification_note,
        )

    async def record_permanent_failure(
        self,
        op: TMSOperation,
        *,
        http_status: int | None,
        error_type: str,
        error_message: str,
    ) -> TMSOperation:
        return await self._repo.mark_failed_permanent(
            op,
            http_status=http_status,
            error_type=error_type,
            error_message=error_message,
        )

    async def record_retryable_failure(
        self,
        op: TMSOperation,
        *,
        http_status: int | None,
        error_type: str,
        error_message: str,
    ) -> TMSOperation:
        return await self._repo.mark_failed_retryable(
            op,
            http_status=http_status,
            error_type=error_type,
            error_message=error_message,
        )

    async def record_uncertain(
        self,
        op: TMSOperation,
        *,
        error_type: str,
        error_message: str,
        verification_note: str | None = None,
        http_status: int | None = None,
    ) -> TMSOperation:
        return await self._repo.mark_uncertain(
            op,
            error_type=error_type,
            error_message=error_message,
            verification_note=verification_note,
            http_status=http_status,
        )