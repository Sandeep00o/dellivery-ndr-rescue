from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db_session
from app.db.repositories.ndr_records import NDRRecordRepository
from app.db.repositories.shipments import ShipmentRepository
from app.db.repositories.timeline import TimelineRepository

router = APIRouter(prefix="/api/shipments", tags=["shipments"])


class ShipmentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    awb: str
    brand: str
    status: str
    payment_mode: str
    cod_amount: float | None = None
    city: str | None = None
    pincode: str | None = None
    preferred_language: str | None = None
    customer_phone_masked: str | None = None
    opted_out: bool
    latest_attempt_no: int | None = None
    last_synced_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class NDRRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ndr_id: str
    reason_code: str
    courier_remark: str | None = None
    attempt_no: int
    attempted_at: datetime
    status: str


class ShipmentDetailResponse(ShipmentSummary):
    items_summary: list[dict[str, Any]] | None = None
    ndr_records: list[NDRRecordResponse] = []


class ShipmentListResponse(BaseModel):
    items: list[ShipmentSummary]
    total: int
    limit: int
    offset: int


class TimelineEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_type: str
    source: str
    actor: str = "system"
    occurred_at: datetime | None = None
    description: str | None = None
    metadata_sanitized: dict[str, Any] | None = None
    conversation_id: UUID | None = None
    action_id: UUID | None = None
    operation_id: UUID | None = None
    created_at: datetime


class ShipmentTimelineResponse(BaseModel):
    awb: str
    events: list[TimelineEventResponse]


@router.get("", response_model=ShipmentListResponse)
async def list_shipments(
    shipment_status: str | None = Query(default=None, alias="status"),
    brand: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> ShipmentListResponse:
    repo = ShipmentRepository(session)
    rows, total = await repo.list_shipments(
        status=shipment_status,
        brand=brand,
        limit=limit,
        offset=offset,
    )
    items = [ShipmentSummary.model_validate(row) for row in rows]
    return ShipmentListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/{awb}", response_model=ShipmentDetailResponse)
async def get_shipment(
    awb: str,
    session: AsyncSession = Depends(get_db_session),
) -> ShipmentDetailResponse:
    shipment_repo = ShipmentRepository(session)
    shipment = await shipment_repo.get_by_awb(awb)
    if shipment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Shipment '{awb}' not found.",
        )
    ndr_repo = NDRRecordRepository(session)
    ndr_records = await ndr_repo.list_by_awb(awb)
    summary = ShipmentSummary.model_validate(shipment).model_dump()
    return ShipmentDetailResponse(
        **summary,
        items_summary=shipment.items_summary,
        ndr_records=[NDRRecordResponse.model_validate(r) for r in ndr_records],
    )


@router.get("/{awb}/timeline", response_model=ShipmentTimelineResponse)
async def get_shipment_timeline(
    awb: str,
    session: AsyncSession = Depends(get_db_session),
) -> ShipmentTimelineResponse:
    shipment_repo = ShipmentRepository(session)
    shipment = await shipment_repo.get_by_awb(awb)
    if shipment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Shipment '{awb}' not found.",
        )
    timeline_repo = TimelineRepository(session)
    events = await timeline_repo.list_by_awb(awb)
    return ShipmentTimelineResponse(
        awb=awb,
        events=[TimelineEventResponse.model_validate(e) for e in events],
    )
