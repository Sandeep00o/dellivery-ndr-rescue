from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import redact_text, sanitize_for_logging
from app.db.models.conversation import (
    Conversation,
    ConversationAction,
    ConversationMessage,
    ConversationStateTransition,
)


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        awb: str,
        reason_code: str,
        language: str,
        state: str,
        status: str,
        shipment_id: uuid.UUID | None = None,
        city: str | None = None,
        opted_out: bool = False,
        outcome: str | None = None,
        collected_data: dict[str, Any] | None = None,
    ) -> Conversation:
        conv = Conversation(
            shipment_id=shipment_id,
            awb=awb,
            reason_code=reason_code,
            language=language,
            state=state,
            status=status,
            city=city,
            opted_out=opted_out,
            outcome=outcome,
            collected_data=collected_data or {},
            closed_at=datetime.now(tz=timezone.utc) if opted_out else None,
        )
        self._session.add(conv)
        await self._session.flush()
        return conv

    async def get_by_id(self, conversation_id: uuid.UUID) -> Conversation | None:
        stmt = select(Conversation).where(Conversation.id == conversation_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_by_id_for_update(self, conversation_id: uuid.UUID) -> Conversation | None:
        stmt = (
            select(Conversation)
            .where(Conversation.id == conversation_id)
            .with_for_update()
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def add_message(
        self,
        conversation_id: uuid.UUID,
        *,
        role: str,
        text: str,
        language: str | None = None,
        intent: str | None = None,
        nlu_source: str | None = None,
        operator_id: str | None = None,
    ) -> ConversationMessage:
        max_seq_stmt = select(func.coalesce(func.max(ConversationMessage.seq_no), 0)).where(
            ConversationMessage.conversation_id == conversation_id
        )
        next_seq = int((await self._session.execute(max_seq_stmt)).scalar_one()) + 1
        msg = ConversationMessage(
            conversation_id=conversation_id,
            seq_no=next_seq,
            role=role,
            text=text,
            language=language,
            intent=intent,
            nlu_source=nlu_source,
            operator_id=operator_id,
        )
        self._session.add(msg)
        await self._session.flush()
        return msg

    async def record_transition(
        self,
        conversation_id: uuid.UUID,
        *,
        from_state: str,
        to_state: str,
        trigger: str,
        detected_intent: str | None = None,
        note: str | None = None,
    ) -> ConversationStateTransition:
        tr = ConversationStateTransition(
            conversation_id=conversation_id,
            from_state=from_state,
            to_state=to_state,
            trigger=trigger,
            detected_intent=detected_intent,
            note=redact_text(note) if note else None,
        )
        self._session.add(tr)
        await self._session.flush()
        return tr

    async def record_action(
        self,
        conversation_id: uuid.UUID,
        *,
        awb: str,
        action_type: str,
        status: str,
        shipment_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        payload: dict[str, Any] | None = None,
        result_summary: dict[str, Any] | None = None,
        error_message: str | None = None,
        completed: bool = False,
    ) -> ConversationAction:
        action = ConversationAction(
            conversation_id=conversation_id,
            shipment_id=shipment_id,
            awb=awb,
            action_type=action_type,
            status=status,
            idempotency_key=idempotency_key,
            payload_sanitized=sanitize_for_logging(payload or {}),
            result_summary=sanitize_for_logging(result_summary) if result_summary else None,
            error_message=redact_text(error_message)[:1000] if error_message else None,
            completed_at=datetime.now(tz=timezone.utc) if completed else None,
        )
        self._session.add(action)
        await self._session.flush()
        return action

    async def list_messages(self, conversation_id: uuid.UUID) -> list[ConversationMessage]:
        stmt = (
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conversation_id)
            .order_by(ConversationMessage.seq_no.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_transitions(
        self, conversation_id: uuid.UUID
    ) -> list[ConversationStateTransition]:
        stmt = (
            select(ConversationStateTransition)
            .where(ConversationStateTransition.conversation_id == conversation_id)
            .order_by(ConversationStateTransition.created_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_actions(self, conversation_id: uuid.UUID) -> list[ConversationAction]:
        stmt = (
            select(ConversationAction)
            .where(ConversationAction.conversation_id == conversation_id)
            .order_by(ConversationAction.created_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())
