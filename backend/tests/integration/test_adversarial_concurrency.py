from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.llm import GeminiNLUClient
from app.core.config import get_settings
from app.db.models import (
    Conversation,
    ConversationAction,
    ConversationState,
    Shipment,
    TMSOperation,
)
from app.integrations.tms.client import TMSClient
from app.services.conversation_engine import ConversationEngine
from app.services.idempotency import IdempotencyService

pytestmark = pytest.mark.integration
IST = ZoneInfo("Asia/Kolkata")
FIXED_WED = datetime(2026, 12, 23, 12, 0, tzinfo=IST)


def _handler(awb: str, writes: list[tuple[str, dict]]):
    def fn(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == f"/v1/shipments/{awb}":
            return httpx.Response(
                200,
                json={
                    "awb": awb,
                    "brand": "Wakefit",
                    "status": "NDR",
                    "payment_mode": "COD",
                    "cod_amount": 599,
                    "address": {"line1": "Old St", "city": "Pune", "pincode": "411021"},
                    "next_attempt": None,
                    "opted_out": False,
                    "timeline": [],
                },
            )
        if request.method == "GET" and path == "/v1/ndr":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "ndr_id": f"NDR_{awb}",
                            "awb": awb,
                            "brand": "Wakefit",
                            "reason_code": "CUSTOMER_NOT_REACHABLE",
                            "courier_remark": "Unreachable",
                            "attempt_no": 1,
                            "attempted_at": "2026-12-23T06:00:00Z",
                            "payment_mode": "COD",
                            "cod_amount": 599,
                            "customer": {"name": "Test", "phone": "9876543210", "preferred_language": "en"},
                            "address": {"line1": "Old St", "city": "Pune", "pincode": "411021"},
                            "items": [],
                        }
                    ],
                    "page": 1,
                    "per_page": 5,
                    "total": 1,
                    "next_page": None,
                },
            )
        if request.method == "POST":
            writes.append((path, json.loads(request.content.decode()) if request.content else {}))
            return httpx.Response(200, json={"ok": True})
        raise AssertionError(f"Unexpected {request.method} {request.url}")

    return fn


async def _cleanup(factory, awb: str, conv_id: uuid.UUID | None) -> None:
    async with factory() as s:
        if conv_id is not None:
            c = (await s.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one_or_none()
            if c is not None:
                await s.delete(c)
        for op in (await s.execute(select(TMSOperation).where(TMSOperation.awb == awb))).scalars().all():
            await s.delete(op)
        sh = (await s.execute(select(Shipment).where(Shipment.awb == awb))).scalar_one_or_none()
        if sh is not None:
            await s.delete(sh)
        await s.commit()


async def test_concurrent_confirm_messages_execute_exactly_one_tms_write() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_CCONF_{uuid.uuid4().hex[:6].upper()}"
    writes: list[tuple[str, dict]] = []
    conv_id = None
    try:
        async with factory() as s0:
            async with TMSClient(base_url="https://tms.example", api_key="k", transport=httpx.MockTransport(_handler(awb, writes)), idempotency_service=IdempotencyService(s0)) as tms0:
                eng0 = ConversationEngine(s0, tms0, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                c, _ = await eng0.start_conversation(awb)
                conv_id = c.id
                await eng0.process_customer_message(c.id, "Deliver tomorrow morning")

        async def send_confirm():
            async with factory() as s:
                async with TMSClient(base_url="https://tms.example", api_key="k", transport=httpx.MockTransport(_handler(awb, writes)), idempotency_service=IdempotencyService(s)) as tms:
                    eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                    return await eng.process_customer_message(conv_id, "Yes, correct")

        await asyncio.gather(send_confirm(), send_confirm())
        assert len(writes) == 1
        assert writes[0][0] == f"/v1/shipments/{awb}/reattempt"
    finally:
        await _cleanup(factory, awb, conv_id)
        await engine.dispose()


async def test_stop_during_awaiting_confirmation_aborts_pending_write() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_STPC_{uuid.uuid4().hex[:6].upper()}"
    writes: list[tuple[str, dict]] = []
    conv_id = None
    try:
        async with factory() as s:
            async with TMSClient(base_url="https://tms.example", api_key="k", transport=httpx.MockTransport(_handler(awb, writes)), idempotency_service=IdempotencyService(s)) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                c, _ = await eng.start_conversation(awb)
                conv_id = c.id
                await eng.process_customer_message(c.id, "Deliver tomorrow morning")
                assert c.state == ConversationState.AWAITING_CONFIRMATION.value

                await eng.process_customer_message(c.id, "STOP. I don't want any more WhatsApp texts")
                await s.refresh(c)
                assert c.state == ConversationState.OPTED_OUT.value
                assert c.opted_out is True
                assert c.pending_action is None
                # ONLY /opt-out called — pending reattempt NEVER executed!
                assert len(writes) == 1
                assert writes[0][0] == f"/v1/shipments/{awb}/opt-out"
    finally:
        await _cleanup(factory, awb, conv_id)
        await engine.dispose()


async def test_concurrent_reminders_send_exactly_one_reminder() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_CREM_{uuid.uuid4().hex[:6].upper()}"
    writes: list[tuple[str, dict]] = []
    conv_id = None
    try:
        async with factory() as s0:
            async with TMSClient(base_url="https://tms.example", api_key="k", transport=httpx.MockTransport(_handler(awb, writes)), idempotency_service=IdempotencyService(s0)) as tms0:
                eng0 = ConversationEngine(s0, tms0, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                c, _ = await eng0.start_conversation(awb)
                conv_id = c.id

        async def tick():
            async with factory() as s:
                async with TMSClient(base_url="https://tms.example", api_key="k", transport=httpx.MockTransport(_handler(awb, writes)), idempotency_service=IdempotencyService(s)) as tms:
                    eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                    return await eng.trigger_no_reply_reminder(conv_id)

        r1, r2 = await asyncio.gather(tick(), tick())
        total_sent = len(r1) + len(r2)
        assert total_sent == 1

        async with factory() as s_chk:
            conv = (await s_chk.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
            assert conv.reminder_count == 1
            assert conv.state == ConversationState.ESCALATED_OPS.value
            acts = (await s_chk.execute(select(ConversationAction).where(ConversationAction.conversation_id == conv_id))).scalars().all()
            assert sorted(a.action_type for a in acts) == ["escalate_ops", "reminder_sent"]
    finally:
        await _cleanup(factory, awb, conv_id)
        await engine.dispose()
