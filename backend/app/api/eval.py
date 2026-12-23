from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


class EvalMessage(BaseModel):
    text: str


class EvalCreateConversationRequest(BaseModel):
    awb: str = Field(..., min_length=1)
    tms_api_key: str = Field(..., min_length=1)


class EvalCreateConversationResponse(BaseModel):
    conversation_id: str
    messages: list[EvalMessage]


class EvalSendMessageRequest(BaseModel):
    text: str = Field(..., min_length=1)


class EvalSendMessageResponse(BaseModel):
    messages: list[EvalMessage]


@router.post(
    "/conversations",
    response_model=EvalCreateConversationResponse,
    status_code=status.HTTP_501_NOT_IMPLEMENTED,
)
async def create_eval_conversation(
    payload: EvalCreateConversationRequest,  # noqa: ARG001
) -> EvalCreateConversationResponse:
    """Evaluation endpoint skeleton (intentionally not implemented in Task 01)."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=(
            "Conversation evaluation agent is not implemented in Task 01 "
            "(Foundation + TMS Integration only)."
        ),
    )


@router.post(
    "/conversations/{id}/messages",
    response_model=EvalSendMessageResponse,
    status_code=status.HTTP_501_NOT_IMPLEMENTED,
)
async def send_eval_message(
    id: str,  # noqa: A002, ARG001
    payload: EvalSendMessageRequest,  # noqa: ARG001
) -> EvalSendMessageResponse:
    """Evaluation endpoint skeleton (intentionally not implemented in Task 01)."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=(
            "Conversation evaluation agent is not implemented in Task 01 "
            "(Foundation + TMS Integration only)."
        ),
    )
