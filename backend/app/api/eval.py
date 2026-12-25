from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import GeminiNLUClient
from app.core.config import Settings, get_settings
from app.db.database import get_db_session
from app.db.repositories.conversations import ConversationRepository
from app.integrations.tms.client import TMSClient
from app.integrations.tms.exceptions import TMSError, TMSNotFoundError
from app.integrations.tms.retry import RetryPolicy
from app.services.conversation_engine import ConversationEngine, ConversationNotFoundError
from app.services.credential_vault import EvalCredentialVault, get_eval_credential_vault
from app.services.idempotency import IdempotencyService

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


class EvalMessage(BaseModel):
    text: str


class EvalCreateConversationRequest(BaseModel):
    awb: str = Field(..., min_length=1, max_length=128)
    tms_api_key: str = Field(..., min_length=1, max_length=512)


class EvalCreateConversationResponse(BaseModel):
    conversation_id: str
    messages: list[EvalMessage]


class EvalSendMessageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)


class EvalSendMessageResponse(BaseModel):
    messages: list[EvalMessage]


def _build_nlu_client(settings: Settings) -> GeminiNLUClient:
    return GeminiNLUClient(
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.gemini_model,
        timeout_seconds=settings.gemini_timeout_seconds,
    )


def _build_tms_client(
    settings: Settings,
    *,
    api_key: str,
    session: AsyncSession,
) -> TMSClient:
    return TMSClient(
        base_url=settings.tms_base_url,
        api_key=api_key,
        timeout_seconds=settings.tms_timeout_seconds,
        retry_policy=RetryPolicy(
            max_retries=settings.tms_max_retries,
            base_delay_seconds=settings.tms_retry_base_delay_seconds,
            max_delay_seconds=settings.tms_retry_max_delay_seconds,
        ),
        idempotency_service=IdempotencyService(session),
    )


@router.post(
    "/conversations",
    response_model=EvalCreateConversationResponse,
)
async def create_eval_conversation(
    payload: EvalCreateConversationRequest,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    vault: EvalCredentialVault = Depends(get_eval_credential_vault),
) -> EvalCreateConversationResponse:
    """Start a persistent NDR rescue conversation for an AWB using the supplied TMS key."""
    nlu = _build_nlu_client(settings)
    try:
        async with _build_tms_client(
            settings, api_key=payload.tms_api_key, session=session
        ) as tms:
            engine = ConversationEngine(session, tms, nlu)
            conv, messages = await engine.start_conversation(payload.awb)
    except TMSNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Shipment '{payload.awb}' not found in TMS.",
        ) from exc
    except TMSError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch shipment context from TMS: {type(exc).__name__}",
        ) from exc

    vault.put(conv.id, payload.tms_api_key)
    return EvalCreateConversationResponse(
        conversation_id=str(conv.id),
        messages=[EvalMessage(text=m) for m in messages],
    )


@router.post(
    "/conversations/{id}/messages",
    response_model=EvalSendMessageResponse,
)
async def send_eval_message(
    id: str,  # noqa: A002
    payload: EvalSendMessageRequest,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    vault: EvalCredentialVault = Depends(get_eval_credential_vault),
) -> EvalSendMessageResponse:
    """Process a customer message and await all required TMS write-backs before returning."""
    try:
        conv_uuid = uuid.UUID(id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{id}' not found.",
        ) from exc

    conv = await ConversationRepository(session).get_by_id(conv_uuid)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{id}' not found.",
        )

    tms_api_key = vault.get(conv_uuid) or settings.tms_api_key.get_secret_value()
    if not tms_api_key.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="TMS API key is unavailable for this conversation.",
        )

    nlu = _build_nlu_client(settings)
    try:
        async with _build_tms_client(settings, api_key=tms_api_key, session=session) as tms:
            engine = ConversationEngine(session, tms, nlu)
            messages = await engine.process_customer_message(conv_uuid, payload.text)
    except ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return EvalSendMessageResponse(messages=[EvalMessage(text=m) for m in messages])
