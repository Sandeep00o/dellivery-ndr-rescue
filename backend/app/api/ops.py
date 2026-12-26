from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import asc, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.guardrails import is_safe_agent_message
from app.core.auth import AuthenticatedOperator, require_operator
from app.core.security import redact_text, sanitize_for_logging
from app.db.database import get_db_session
from app.db.models import (
    Conversation,
    ConversationAction,
    ConversationState,
    ConversationStatus,
    NDRRecord,
    Shipment,
    TMSOperation,
)
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.ndr_records import NDRRecordRepository
from app.db.repositories.shipments import ShipmentRepository
from app.db.repositories.timeline import TimelineRepository

router = APIRouter(prefix="/api/ops", tags=["operations"])

_PENDING_STATES = (
    ConversationState.GREETING_SENT.value,
    ConversationState.AWAITING_REMINDER_REPLY.value,
    ConversationState.AWAITING_SLOT.value,
    ConversationState.AWAITING_ADDRESS.value,
    ConversationState.AWAITING_PINCODE.value,
    ConversationState.AWAITING_REFUSAL_CONFIRMATION.value,
    ConversationState.AWAITING_CONFIRMATION.value,
)


# ----------------------------------------------------------------------
# Schemas
# ----------------------------------------------------------------------

class OperatorInfoResponse(BaseModel):
    operator_id: str
    authenticated: bool = True


class OpsMetricsResponse(BaseModel):
    total_ndr_shipments: int
    active_conversations: int
    resolved_conversations: int
    pending_conversations: int
    escalated_conversations: int
    opted_out_conversations: int
    closed_conversations: int
    human_controlled_conversations: int
    reattempts_scheduled: int
    address_corrections: int
    prepaid_conversions: int
    rto_confirmed: int
    failed_or_uncertain_writes: int
    attention_shipments_count: int = 0
    rescue_rate: float | None = None
    median_resolution_minutes: float | None = None
    generated_at: datetime


class QueueItem(BaseModel):
    awb: str
    brand: str
    customer_phone_masked: str | None = None
    city: str | None = None
    pincode: str | None = None
    shipment_status: str
    payment_mode: str
    cod_amount: float | None = None
    opted_out: bool
    reason_code: str | None = None
    attempt_no: int | None = None
    language: str
    conversation_id: uuid.UUID | None = None
    conversation_status: str | None = None
    conversation_state: str | None = None
    control_mode: str = "ai"
    assigned_operator: str | None = None
    has_failed_write: bool = False
    last_activity_at: datetime


class QueueFacets(BaseModel):
    reasons: list[str]
    languages: list[str]
    statuses: list[str]


class QueueListResponse(BaseModel):
    items: list[QueueItem]
    total: int
    page: int
    per_page: int
    facets: QueueFacets


class WorkspaceMessage(BaseModel):
    id: uuid.UUID
    seq_no: int
    role: str
    text: str
    language: str | None = None
    intent: str | None = None
    operator_id: str | None = None
    created_at: datetime


class WorkspaceAction(BaseModel):
    id: uuid.UUID
    action_type: str
    status: str
    idempotency_key: str | None = None
    payload_sanitized: dict[str, Any]
    result_summary: dict[str, Any] | None = None
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class WorkspaceTMSOperation(BaseModel):
    id: uuid.UUID
    idempotency_key: str
    operation_type: str
    status: str
    attempt_count: int
    last_http_status: int | None = None
    last_error_type: str | None = None
    last_error_message: str | None = None
    response_summary: dict[str, Any] | None = None
    verification_note: str | None = None
    updated_at: datetime


class WorkspaceTimelineEvent(BaseModel):
    id: uuid.UUID
    event_type: str
    source: str
    actor: str
    occurred_at: datetime | None = None
    description: str | None = None
    metadata_sanitized: dict[str, Any] | None = None
    conversation_id: uuid.UUID | None = None
    action_id: uuid.UUID | None = None
    operation_id: uuid.UUID | None = None
    created_at: datetime


class WorkspaceNDR(BaseModel):
    ndr_id: str
    reason_code: str
    courier_remark: str | None = None
    attempt_no: int
    attempted_at: datetime
    status: str


class WorkspaceConversation(BaseModel):
    id: uuid.UUID
    reason_code: str
    language: str
    state: str
    status: str
    control_mode: str
    assigned_operator: str | None = None
    taken_over_at: datetime | None = None
    handed_back_at: datetime | None = None
    takeover_version: int
    reminder_count: int
    outcome: str | None = None
    opted_out: bool
    pending_action: str | None = None
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None


class ShipmentWorkspaceResponse(BaseModel):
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
    items_summary: list[dict[str, Any]] | None = None
    last_synced_at: datetime | None = None
    ndr_records: list[WorkspaceNDR]
    conversation: WorkspaceConversation | None = None
    messages: list[WorkspaceMessage]
    actions: list[WorkspaceAction]
    tms_operations: list[WorkspaceTMSOperation]
    timeline: list[WorkspaceTimelineEvent]


class TakeoverResponse(BaseModel):
    conversation_id: uuid.UUID
    control_mode: str
    assigned_operator: str | None = None
    takeover_version: int
    status: str


class HumanMessageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class HumanMessageResponse(BaseModel):
    message: WorkspaceMessage


# ----------------------------------------------------------------------
# Endpoints
# ----------------------------------------------------------------------

@router.get("/auth/me", response_model=OperatorInfoResponse)
async def get_operator_identity(
    operator: AuthenticatedOperator = Depends(require_operator),
) -> OperatorInfoResponse:
    return OperatorInfoResponse(operator_id=operator.operator_id)


@router.get("/metrics", response_model=OpsMetricsResponse)
async def get_ops_metrics(
    operator: AuthenticatedOperator = Depends(require_operator),  # noqa: ARG001
    session: AsyncSession = Depends(get_db_session),
) -> OpsMetricsResponse:
    """Compute live NDR operations metrics strictly from PostgreSQL rows."""
    total_shipments = int(
        (await session.execute(select(func.count(Shipment.id)))).scalar_one()
    )

    conv_status_rows = (
        await session.execute(
            select(Conversation.status, func.count(Conversation.id)).group_by(Conversation.status)
        )
    ).all()
    by_status = {str(s): int(c) for s, c in conv_status_rows}

    pending_convs = int(
        (
            await session.execute(
                select(func.count(Conversation.id)).where(
                    Conversation.status == ConversationStatus.ACTIVE.value,
                    Conversation.state.in_(_PENDING_STATES),
                )
            )
        ).scalar_one()
    )

    human_convs = int(
        (
            await session.execute(
                select(func.count(Conversation.id)).where(Conversation.control_mode == "human")
            )
        ).scalar_one()
    )

    action_rows = (
        await session.execute(
            select(ConversationAction.action_type, func.count(ConversationAction.id))
            .where(ConversationAction.status == "succeeded")
            .group_by(ConversationAction.action_type)
        )
    ).all()
    by_action = {str(a): int(c) for a, c in action_rows}

    failed_writes = int(
        (
            await session.execute(
                select(func.count(TMSOperation.id)).where(
                    TMSOperation.status.in_(("failed_permanent", "uncertain"))
                )
            )
        ).scalar_one()
    )

    reattempts = by_action.get("reattempt", 0)
    address_corrections = by_action.get("address_update", 0)
    prepaid = by_action.get("prepaid", 0)
    rto = by_action.get("rto", 0)

    resolved_count = by_status.get(ConversationStatus.RESOLVED.value, 0)
    escalated_count = by_status.get(ConversationStatus.ESCALATED.value, 0)
    opted_out_count = by_status.get(ConversationStatus.OPTED_OUT.value, 0)
    closed_count = by_status.get(ConversationStatus.CLOSED.value, 0)
    active_count = by_status.get(ConversationStatus.ACTIVE.value, 0)

    # Rescue rate = distinct rescued conversations (reattempt/address/prepaid) / finalized conversations.
    finalized_total = resolved_count + escalated_count + opted_out_count + closed_count
    rescued_count = int(
        (
            await session.execute(
                select(func.count(func.distinct(ConversationAction.conversation_id))).where(
                    ConversationAction.status == "succeeded",
                    ConversationAction.action_type.in_(("reattempt", "address_update", "prepaid")),
                )
            )
        ).scalar_one()
    )
    rescue_rate: float | None = (
        round(min(1.0, rescued_count / finalized_total) * 100.0, 1)
        if finalized_total > 0
        else None
    )

    # Distinct shipments needing attention (matches the exact attention_only=true queue filter).
    latest_conv_att_sq = (
        select(
            Conversation.awb,
            Conversation.status,
            Conversation.state,
            func.row_number()
            .over(partition_by=Conversation.awb, order_by=Conversation.updated_at.desc())
            .label("rn"),
        ).subquery()
    )
    latest_conv_att = (
        select(
            latest_conv_att_sq.c.awb,
            latest_conv_att_sq.c.status,
            latest_conv_att_sq.c.state,
        )
        .where(latest_conv_att_sq.c.rn == 1)
        .subquery()
    )
    failed_ops_att_sq = (
        select(TMSOperation.awb, func.count(TMSOperation.id).label("fail_count"))
        .where(TMSOperation.status.in_(("failed_permanent", "uncertain")))
        .group_by(TMSOperation.awb)
        .subquery()
    )
    attention_shipments_count = int(
        (
            await session.execute(
                select(func.count(func.distinct(Shipment.awb)))
                .outerjoin(latest_conv_att, latest_conv_att.c.awb == Shipment.awb)
                .outerjoin(failed_ops_att_sq, failed_ops_att_sq.c.awb == Shipment.awb)
                .where(
                    (func.coalesce(failed_ops_att_sq.c.fail_count, 0) > 0)
                    | (latest_conv_att.c.status == ConversationStatus.ESCALATED.value)
                    | (latest_conv_att.c.state == ConversationState.WRITE_FAILED.value)
                )
            )
        ).scalar_one()
    )

    # Median resolution time in minutes from valid resolved durations (>= 1.0s).
    # Excludes missing, negative, zero, and sub-second synthetic demo durations.
    duration_seconds = func.extract("epoch", Conversation.closed_at - Conversation.created_at)
    median_raw = (
        await session.execute(
            select(func.percentile_cont(0.5).within_group(duration_seconds / 60.0)).where(
                Conversation.status == ConversationStatus.RESOLVED.value,
                Conversation.closed_at.is_not(None),
                Conversation.closed_at > Conversation.created_at,
                duration_seconds >= 1.0,
            )
        )
    ).scalar_one_or_none()
    median_minutes = round(float(median_raw), 1) if median_raw is not None else None

    return OpsMetricsResponse(
        total_ndr_shipments=total_shipments,
        active_conversations=active_count,
        resolved_conversations=resolved_count,
        pending_conversations=pending_convs,
        escalated_conversations=escalated_count,
        opted_out_conversations=opted_out_count,
        closed_conversations=closed_count,
        human_controlled_conversations=human_convs,
        reattempts_scheduled=reattempts,
        address_corrections=address_corrections,
        prepaid_conversions=prepaid,
        rto_confirmed=rto,
        failed_or_uncertain_writes=failed_writes,
        attention_shipments_count=attention_shipments_count,
        rescue_rate=rescue_rate,
        median_resolution_minutes=median_minutes,
        generated_at=datetime.now(tz=timezone.utc),
    )


@router.get("/shipments", response_model=QueueListResponse)
async def list_ops_shipments(
    search: str | None = Query(default=None, max_length=64),
    conv_status: str | None = Query(default=None, alias="status"),
    reason: str | None = Query(default=None),
    language: str | None = Query(default=None),
    control_mode: Literal["ai", "human"] | None = Query(default=None),
    attention_only: bool = Query(default=False),
    sort_by: Literal["last_activity", "awb", "attempt_no", "status"] = Query(default="last_activity"),
    sort_dir: Literal["asc", "desc"] = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=20, ge=1, le=100),
    operator: AuthenticatedOperator = Depends(require_operator),  # noqa: ARG001
    session: AsyncSession = Depends(get_db_session),
) -> QueueListResponse:
    """List NDR shipments joined with latest conversation, NDR reason, and write health."""
    latest_ndr_sq = (
        select(
            NDRRecord.awb,
            NDRRecord.reason_code,
            NDRRecord.attempt_no,
            func.row_number()
            .over(partition_by=NDRRecord.awb, order_by=(NDRRecord.attempted_at.desc(), NDRRecord.created_at.desc()))
            .label("rn"),
        )
        .subquery()
    )
    latest_ndr = (
        select(latest_ndr_sq.c.awb, latest_ndr_sq.c.reason_code, latest_ndr_sq.c.attempt_no)
        .where(latest_ndr_sq.c.rn == 1)
        .subquery()
    )

    latest_conv_sq = (
        select(
            Conversation.id,
            Conversation.awb,
            Conversation.status,
            Conversation.state,
            Conversation.language,
            Conversation.control_mode,
            Conversation.assigned_operator,
            Conversation.updated_at,
            func.row_number()
            .over(partition_by=Conversation.awb, order_by=Conversation.updated_at.desc())
            .label("rn"),
        )
        .subquery()
    )
    latest_conv = (
        select(
            latest_conv_sq.c.id,
            latest_conv_sq.c.awb,
            latest_conv_sq.c.status,
            latest_conv_sq.c.state,
            latest_conv_sq.c.language,
            latest_conv_sq.c.control_mode,
            latest_conv_sq.c.assigned_operator,
            latest_conv_sq.c.updated_at,
        )
        .where(latest_conv_sq.c.rn == 1)
        .subquery()
    )

    failed_ops_sq = (
        select(TMSOperation.awb, func.count(TMSOperation.id).label("fail_count"))
        .where(TMSOperation.status.in_(("failed_permanent", "uncertain")))
        .group_by(TMSOperation.awb)
        .subquery()
    )

    last_activity_expr = func.coalesce(latest_conv.c.updated_at, Shipment.updated_at)
    lang_expr = func.coalesce(latest_conv.c.language, Shipment.preferred_language, "en")
    mode_expr = func.coalesce(latest_conv.c.control_mode, "ai")
    fail_expr = func.coalesce(failed_ops_sq.c.fail_count, 0) > 0

    base_stmt = (
        select(
            Shipment,
            latest_ndr.c.reason_code,
            latest_ndr.c.attempt_no,
            latest_conv.c.id.label("conv_id"),
            latest_conv.c.status.label("conv_status"),
            latest_conv.c.state.label("conv_state"),
            lang_expr.label("effective_lang"),
            mode_expr.label("effective_mode"),
            latest_conv.c.assigned_operator,
            fail_expr.label("has_failed_write"),
            last_activity_expr.label("last_activity_at"),
        )
        .outerjoin(latest_ndr, latest_ndr.c.awb == Shipment.awb)
        .outerjoin(latest_conv, latest_conv.c.awb == Shipment.awb)
        .outerjoin(failed_ops_sq, failed_ops_sq.c.awb == Shipment.awb)
    )

    filters = []
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        filters.append(Shipment.awb.ilike(pattern))
    if conv_status and conv_status.strip():
        filters.append(latest_conv.c.status == conv_status.strip())
    if reason and reason.strip():
        filters.append(latest_ndr.c.reason_code == reason.strip())
    if language and language.strip():
        filters.append(lang_expr == language.strip())
    if control_mode:
        filters.append(mode_expr == control_mode)
    if attention_only:
        filters.append(
            (fail_expr.is_(True))
            | (latest_conv.c.status == ConversationStatus.ESCALATED.value)
            | (latest_conv.c.state == ConversationState.WRITE_FAILED.value)
        )

    if filters:
        base_stmt = base_stmt.where(*filters)

    total = int(
        (await session.execute(select(func.count()).select_from(base_stmt.subquery()))).scalar_one()
    )

    order_map = {
        "last_activity": last_activity_expr,
        "awb": Shipment.awb,
        "attempt_no": func.coalesce(latest_ndr.c.attempt_no, Shipment.latest_attempt_no, 0),
        "status": func.coalesce(latest_conv.c.status, Shipment.status),
    }
    col = order_map[sort_by]
    order_clause = asc(col) if sort_dir == "asc" else desc(col)

    rows = (
        await session.execute(
            base_stmt.order_by(order_clause, asc(Shipment.awb))
            .limit(per_page)
            .offset((page - 1) * per_page)
        )
    ).all()

    items = [
        QueueItem(
            awb=row[0].awb,
            brand=row[0].brand,
            customer_phone_masked=row[0].customer_phone_masked,
            city=row[0].city,
            pincode=row[0].pincode,
            shipment_status=row[0].status,
            payment_mode=row[0].payment_mode,
            cod_amount=float(row[0].cod_amount) if row[0].cod_amount is not None else None,
            opted_out=row[0].opted_out,
            reason_code=row[1],
            attempt_no=row[2] if row[2] is not None else row[0].latest_attempt_no,
            language=row[6],
            conversation_id=row[3],
            conversation_status=row[4],
            conversation_state=row[5],
            control_mode=row[7],
            assigned_operator=row[8],
            has_failed_write=bool(row[9]),
            last_activity_at=row[10],
        )
        for row in rows
    ]

    reason_facets = [
        r
        for r in (
            await session.execute(select(NDRRecord.reason_code).distinct().order_by(NDRRecord.reason_code))
        )
        .scalars()
        .all()
        if r
    ]
    lang_facets = sorted(
        {
            lg
            for lg in (
                await session.execute(select(Conversation.language).distinct())
            )
            .scalars()
            .all()
            if lg
        }
    )
    status_facets = [s.value for s in ConversationStatus]

    return QueueListResponse(
        items=items,
        total=total,
        page=page,
        per_page=per_page,
        facets=QueueFacets(reasons=reason_facets, languages=lang_facets, statuses=status_facets),
    )


@router.get("/shipments/{awb}", response_model=ShipmentWorkspaceResponse)
async def get_ops_shipment_workspace(
    awb: str,
    operator: AuthenticatedOperator = Depends(require_operator),  # noqa: ARG001
    session: AsyncSession = Depends(get_db_session),
) -> ShipmentWorkspaceResponse:
    """Return full redacted Conversation Workspace state for a shipment AWB."""
    shipment = await ShipmentRepository(session).get_by_awb(awb)
    if shipment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Shipment '{awb}' not found.",
        )

    ndrs = await NDRRecordRepository(session).list_by_awb(awb)
    timeline_events = await TimelineRepository(session).list_by_awb(awb)

    conv = (
        await session.execute(
            select(Conversation)
            .where(Conversation.awb == awb)
            .order_by(Conversation.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    conv_repo = ConversationRepository(session)
    messages = await conv_repo.list_messages(conv.id) if conv else []
    actions = await conv_repo.list_actions(conv.id) if conv else []

    ops_rows = (
        await session.execute(
            select(TMSOperation)
            .where(TMSOperation.awb == awb)
            .order_by(TMSOperation.updated_at.desc())
        )
    ).scalars().all()

    return ShipmentWorkspaceResponse(
        awb=shipment.awb,
        brand=shipment.brand,
        status=shipment.status,
        payment_mode=shipment.payment_mode,
        cod_amount=float(shipment.cod_amount) if shipment.cod_amount is not None else None,
        city=shipment.city,
        pincode=shipment.pincode,
        preferred_language=shipment.preferred_language,
        customer_phone_masked=shipment.customer_phone_masked,
        opted_out=shipment.opted_out,
        latest_attempt_no=shipment.latest_attempt_no,
        items_summary=sanitize_for_logging(shipment.items_summary) if shipment.items_summary else None,
        last_synced_at=shipment.last_synced_at,
        ndr_records=[
            WorkspaceNDR(
                ndr_id=n.ndr_id,
                reason_code=n.reason_code,
                courier_remark=redact_text(n.courier_remark) if n.courier_remark else None,
                attempt_no=n.attempt_no,
                attempted_at=n.attempted_at,
                status=n.status,
            )
            for n in ndrs
        ],
        conversation=(
            WorkspaceConversation(
                id=conv.id,
                reason_code=conv.reason_code,
                language=conv.language,
                state=conv.state,
                status=conv.status,
                control_mode=conv.control_mode,
                assigned_operator=conv.assigned_operator,
                taken_over_at=conv.taken_over_at,
                handed_back_at=conv.handed_back_at,
                takeover_version=conv.takeover_version,
                reminder_count=conv.reminder_count,
                outcome=conv.outcome,
                opted_out=conv.opted_out,
                pending_action=conv.pending_action,
                created_at=conv.created_at,
                updated_at=conv.updated_at,
                closed_at=conv.closed_at,
            )
            if conv
            else None
        ),
        messages=[
            WorkspaceMessage(
                id=m.id,
                seq_no=m.seq_no,
                role=m.role,
                # Redact phones, emails, bearer tokens, and payment URLs before browser rendering.
                text=redact_text(m.text),
                language=m.language,
                intent=m.intent,
                operator_id=m.operator_id,
                created_at=m.created_at,
            )
            for m in messages
        ],
        actions=[
            WorkspaceAction(
                id=a.id,
                action_type=a.action_type,
                status=a.status,
                idempotency_key=a.idempotency_key,
                payload_sanitized=sanitize_for_logging(a.payload_sanitized or {}),
                result_summary=sanitize_for_logging(a.result_summary) if a.result_summary else None,
                error_message=redact_text(a.error_message) if a.error_message else None,
                created_at=a.created_at,
                completed_at=a.completed_at,
            )
            for a in actions
        ],
        tms_operations=[
            WorkspaceTMSOperation(
                id=o.id,
                idempotency_key=o.idempotency_key,
                operation_type=o.operation_type,
                status=o.status,
                attempt_count=o.attempt_count,
                last_http_status=o.last_http_status,
                last_error_type=o.last_error_type,
                last_error_message=redact_text(o.last_error_message) if o.last_error_message else None,
                response_summary=sanitize_for_logging(o.response_summary) if o.response_summary else None,
                verification_note=redact_text(o.verification_note) if o.verification_note else None,
                updated_at=o.updated_at,
            )
            for o in ops_rows
        ],
        timeline=[
            WorkspaceTimelineEvent(
                id=ev.id,
                event_type=ev.event_type,
                source=ev.source,
                actor=ev.actor,
                occurred_at=ev.occurred_at,
                description=redact_text(ev.description) if ev.description else None,
                metadata_sanitized=sanitize_for_logging(ev.metadata_sanitized)
                if ev.metadata_sanitized
                else None,
                conversation_id=ev.conversation_id,
                action_id=ev.action_id,
                operation_id=ev.operation_id,
                created_at=ev.created_at,
            )
            for ev in timeline_events
        ],
    )


@router.post("/conversations/{conversation_id}/takeover", response_model=TakeoverResponse)
async def takeover_conversation(
    conversation_id: uuid.UUID,
    operator: AuthenticatedOperator = Depends(require_operator),
    session: AsyncSession = Depends(get_db_session),
) -> TakeoverResponse:
    """Take exclusive human control of a conversation and pause AI responses."""
    conv_repo = ConversationRepository(session)
    conv = await conv_repo.get_by_id_for_update(conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{conversation_id}' not found.",
        )

    shipment = await ShipmentRepository(session).get_by_awb(conv.awb)
    if conv.opted_out or (shipment and shipment.opted_out):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot take over an opted-out (STOP) conversation.",
        )

    if conv.control_mode == "human":
        if conv.assigned_operator == operator.operator_id:
            return TakeoverResponse(
                conversation_id=conv.id,
                control_mode=conv.control_mode,
                assigned_operator=conv.assigned_operator,
                takeover_version=conv.takeover_version,
                status=conv.status,
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Conversation is already controlled by operator '{conv.assigned_operator}'.",
        )

    now = datetime.now(tz=timezone.utc)
    conv.control_mode = "human"
    conv.assigned_operator = operator.operator_id
    conv.taken_over_at = now
    conv.takeover_version += 1

    action = await conv_repo.record_action(
        conv.id,
        awb=conv.awb,
        shipment_id=conv.shipment_id,
        action_type="human_takeover",
        status="succeeded",
        payload={"operator_id": operator.operator_id, "takeover_version": conv.takeover_version},
        completed=True,
    )
    await conv_repo.record_transition(
        conv.id,
        from_state=conv.state,
        to_state=conv.state,
        trigger="human_takeover",
        note=f"Operator {operator.operator_id} took control (AI paused).",
    )
    if conv.shipment_id is not None:
        await TimelineRepository(session).record_human_intervention(
            shipment_id=conv.shipment_id,
            awb=conv.awb,
            event_type="HUMAN_TAKEOVER",
            description=f"Operator {operator.operator_id} took over conversation (AI paused)",
            conversation_id=conv.id,
            metadata_sanitized={
                "operator_id": operator.operator_id,
                "action_id": str(action.id),
                "takeover_version": conv.takeover_version,
            },
            occurred_at=now,
        )

    await session.commit()
    return TakeoverResponse(
        conversation_id=conv.id,
        control_mode=conv.control_mode,
        assigned_operator=conv.assigned_operator,
        takeover_version=conv.takeover_version,
        status=conv.status,
    )


@router.post("/conversations/{conversation_id}/messages", response_model=HumanMessageResponse)
async def send_human_message(
    conversation_id: uuid.UUID,
    payload: HumanMessageRequest,
    operator: AuthenticatedOperator = Depends(require_operator),
    session: AsyncSession = Depends(get_db_session),
) -> HumanMessageResponse:
    """Send a customer message as the controlling human operator."""
    text = payload.text.strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message text cannot be empty.",
        )

    ok, reason = is_safe_agent_message(text, tms_confirmed=False)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Message blocked by safety policy ({reason}). Never promise refunds, discounts, free delivery, or unconfirmed TMS actions.",
        )

    conv_repo = ConversationRepository(session)
    conv = await conv_repo.get_by_id_for_update(conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{conversation_id}' not found.",
        )

    shipment = await ShipmentRepository(session).get_by_awb(conv.awb)
    if conv.opted_out or (shipment and shipment.opted_out):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot message a customer who has opted out (STOP).",
        )

    if conv.control_mode != "human":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Take over the conversation before sending a human agent message.",
        )
    if conv.assigned_operator != operator.operator_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Conversation is currently controlled by operator '{conv.assigned_operator}'.",
        )

    msg = await conv_repo.add_message(
        conv.id,
        role="human_agent",
        text=text,
        language=conv.language,
        intent="human_reply",
        nlu_source="human",
        operator_id=operator.operator_id,
    )
    conv.updated_at = datetime.now(tz=timezone.utc)

    if conv.shipment_id is not None:
        await TimelineRepository(session).record_human_intervention(
            shipment_id=conv.shipment_id,
            awb=conv.awb,
            event_type="HUMAN_MESSAGE",
            description=f"Operator {operator.operator_id} sent message (seq #{msg.seq_no})",
            conversation_id=conv.id,
            metadata_sanitized={"operator_id": operator.operator_id, "message_seq": msg.seq_no},
        )

    await session.commit()
    return HumanMessageResponse(
        message=WorkspaceMessage(
            id=msg.id,
            seq_no=msg.seq_no,
            role=msg.role,
            text=redact_text(msg.text),
            language=msg.language,
            intent=msg.intent,
            operator_id=msg.operator_id,
            created_at=msg.created_at,
        )
    )


@router.post("/conversations/{conversation_id}/handback", response_model=TakeoverResponse)
async def handback_conversation(
    conversation_id: uuid.UUID,
    operator: AuthenticatedOperator = Depends(require_operator),
    session: AsyncSession = Depends(get_db_session),
) -> TakeoverResponse:
    """Release human control and hand the conversation back to the AI agent."""
    conv_repo = ConversationRepository(session)
    conv = await conv_repo.get_by_id_for_update(conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{conversation_id}' not found.",
        )

    if conv.control_mode != "human":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conversation is already controlled by AI.",
        )
    if conv.assigned_operator != operator.operator_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only operator '{conv.assigned_operator}' can hand back this conversation.",
        )

    now = datetime.now(tz=timezone.utc)
    conv.control_mode = "ai"
    conv.assigned_operator = None
    conv.handed_back_at = now
    conv.takeover_version += 1

    action = await conv_repo.record_action(
        conv.id,
        awb=conv.awb,
        shipment_id=conv.shipment_id,
        action_type="human_handback",
        status="succeeded",
        payload={"operator_id": operator.operator_id, "takeover_version": conv.takeover_version},
        completed=True,
    )
    await conv_repo.record_transition(
        conv.id,
        from_state=conv.state,
        to_state=conv.state,
        trigger="human_handback",
        note=f"Operator {operator.operator_id} handed control back to AI.",
    )
    if conv.shipment_id is not None:
        await TimelineRepository(session).record_human_intervention(
            shipment_id=conv.shipment_id,
            awb=conv.awb,
            event_type="HUMAN_HANDBACK",
            description=f"Operator {operator.operator_id} handed control back to AI",
            conversation_id=conv.id,
            metadata_sanitized={
                "operator_id": operator.operator_id,
                "action_id": str(action.id),
                "takeover_version": conv.takeover_version,
            },
            occurred_at=now,
        )

    await session.commit()
    return TakeoverResponse(
        conversation_id=conv.id,
        control_mode=conv.control_mode,
        assigned_operator=conv.assigned_operator,
        takeover_version=conv.takeover_version,
        status=conv.status,
    )
