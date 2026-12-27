from __future__ import annotations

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
from app.db.database import get_db_session
from app.db.models import (
    Conversation,
    ConversationAction,
    ConversationMessage,
    ConversationState,
    ConversationStateTransition,
    Shipment,
    TMSOperation,
)
from app.integrations.tms.client import TMSClient
from app.integrations.tms.retry import RetryPolicy
from app.main import create_app
from app.services.conversation_engine import ConversationEngine
from app.services.idempotency import IdempotencyService

pytestmark = pytest.mark.integration
IST = ZoneInfo("Asia/Kolkata")
# Fixed Wednesday 2026-12-23 so day offsets 0..3 are Wed..Sat (all valid)
FIXED_WED = datetime(2026, 12, 23, 12, 0, tzinfo=IST)
# Fixed Friday 2026-12-25 so day offset 2 is Sunday 2026-12-27 (rejected!)
FIXED_FRI = datetime(2026, 12, 25, 12, 0, tzinfo=IST)


def _mock_tms_handler(
    awb: str,
    *,
    reason_code: str = "CUSTOMER_NOT_REACHABLE",
    city: str = "Pune",
    preferred_language: str | None = "en",
    opted_out: bool = False,
    writes: list[tuple[str, dict, str | None]] | None = None,
    fail_post_with: int | None = None,
    timeout_post: bool = False,
    unserviceable_pins: set[str] | None = None,
):
    bad_pins = unserviceable_pins or {"999999"}

    def handler(request: httpx.Request) -> httpx.Response:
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
                    "address": {"line1": "Old St", "city": city, "pincode": "411021"},
                    "next_attempt": None,
                    "opted_out": opted_out,
                    "timeline": [
                        {
                            "at": "2026-12-23T06:00:00.000Z",
                            "event": "DELIVERY_FAILED",
                            "detail": reason_code,
                        }
                    ],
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
                            "reason_code": reason_code,
                            "courier_remark": "Test remark",
                            "attempt_no": 1,
                            "attempted_at": "2026-12-23T06:00:00.000Z",
                            "payment_mode": "COD",
                            "cod_amount": 599,
                            "customer": {
                                "name": "Test Customer",
                                "phone": "9876543210",
                                "preferred_language": preferred_language,
                            },
                            "address": {"line1": "Old St", "city": city, "pincode": "411021"},
                            "items": [{"sku": "SKU1", "name": "Pillow", "qty": 1}],
                        }
                    ],
                    "page": 1,
                    "per_page": 5,
                    "total": 1,
                    "next_page": None,
                },
            )
        if request.method == "GET" and path.startswith("/v1/pincodes/"):
            pin = path.rsplit("/", 1)[-1]
            if len(pin) != 6 or not pin.isdigit():
                return httpx.Response(200, json={"pincode": pin, "valid": False, "serviceable": False})
            if pin in bad_pins:
                return httpx.Response(200, json={"pincode": pin, "valid": True, "serviceable": False})
            return httpx.Response(200, json={"pincode": pin, "valid": True, "serviceable": True})
        if request.method == "POST":
            if timeout_post:
                raise httpx.ReadTimeout("lost response", request=request)
            if fail_post_with is not None:
                return httpx.Response(
                    fail_post_with, json={"error": {"code": "ERR", "message": "server error"}}
                )
            body = json.loads(request.content.decode()) if request.content else {}
            if writes is not None:
                writes.append((path, body, request.headers.get("Idempotency-Key")))
            return httpx.Response(200, json={"ok": True, "awb": awb})
        raise AssertionError(f"Unexpected {request.method} {request.url}")

    return handler


async def _cleanup(factory, awb: str, conv_id: uuid.UUID | None) -> None:
    async with factory() as s:
        if conv_id is not None:
            conv = (await s.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one_or_none()
            if conv is not None:
                await s.delete(conv)
        for op in (await s.execute(select(TMSOperation).where(TMSOperation.awb == awb))).scalars().all():
            await s.delete(op)
        sh = (await s.execute(select(Shipment).where(Shipment.awb == awb))).scalar_one_or_none()
        if sh is not None:
            await s.delete(sh)
        await s.commit()


async def test_reattempt_sunday_rejected_and_confirmed_writeback() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_REATT_{uuid.uuid4().hex[:6].upper()}"
    writes: list = []
    conv_id = None
    try:
        async with factory() as session:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(
                    _mock_tms_handler(awb, reason_code="CUSTOMER_NOT_REACHABLE", writes=writes)
                ),
                idempotency_service=IdempotencyService(session),
            ) as tms:
                eng = ConversationEngine(
                    session, tms, GeminiNLUClient(), now_fn=lambda: FIXED_FRI
                )
                conv, opening = await eng.start_conversation(awb)
                conv_id = conv.id
                assert len(opening) == 1

                # Sunday (2026-12-27) must be rejected without writing!
                r_sun = await eng.process_customer_message(conv.id, "2026-12-27 morning")
                assert "sunday" in r_sun[0].lower()
                assert writes == []

                # Tamil slot request must ask for explicit confirmation first.
                r_prop = await eng.process_customer_message(
                    conv.id, "நாளை காலை டெலிவரி செய்யுங்கள்"
                )
                assert r_prop
                assert "உறுதிப்படுத்த" in r_prop[0]
                assert writes == []

                # Exact Tamil affirmative from the production failure must execute TMS write-back.
                r_done = await eng.process_customer_message(
                    conv.id, "ஆம், உறுதிப்படுத்துகிறேன்"
                )
                assert r_done
                assert len(writes) == 1
                assert len(writes) == 1
                assert writes[0][0] == f"/v1/shipments/{awb}/reattempt"
                assert writes[0][1]["date"] == "2026-12-26"
                assert writes[0][1]["slot"] == "morning"
                assert writes[0][2]  # Idempotency-Key present

                msgs = (await session.execute(select(ConversationMessage).where(ConversationMessage.conversation_id == conv.id))).scalars().all()
                trs = (await session.execute(select(ConversationStateTransition).where(ConversationStateTransition.conversation_id == conv.id))).scalars().all()
                acts = (await session.execute(select(ConversationAction).where(ConversationAction.conversation_id == conv.id))).scalars().all()
                assert len(msgs) >= 7
                assert len(trs) >= 4
                assert len(acts) == 1 and acts[0].status == "succeeded"
    finally:
        await _cleanup(factory, awb, conv_id)
        await engine.dispose()




async def test_english_reattempt_confirmation_executes_single_writeback() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_REATT_{uuid.uuid4().hex[:6].upper()}"
    writes: list = []
    conv_id = None
    try:
        async with factory() as session:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(
                    _mock_tms_handler(awb, reason_code="CUSTOMER_NOT_REACHABLE", writes=writes)
                ),
                idempotency_service=IdempotencyService(session),
            ) as tms:
                eng = ConversationEngine(
                    session, tms, GeminiNLUClient(), now_fn=lambda: FIXED_FRI
                )
                conv, opening = await eng.start_conversation(awb)
                conv_id = conv.id
                assert len(opening) == 1

                # Sunday (2026-12-27) must be rejected without writing!
                r_sun = await eng.process_customer_message(conv.id, "2026-12-27 morning")
                assert "sunday" in r_sun[0].lower()
                assert writes == []

                # English slot request must ask for explicit confirmation first.
                r_prop = await eng.process_customer_message(
                    conv.id, "Deliver tomorrow morning"
                )
                assert r_prop
                assert "confirm" in r_prop[0].lower()
                assert writes == []

                # English affirmative must execute TMS write-back.
                r_done = await eng.process_customer_message(
                    conv.id, "Yes, correct"
                )
                assert r_done
                assert "confirmed" in r_done[0].lower()
                assert len(writes) == 1
                assert len(writes) == 1
                assert writes[0][0] == f"/v1/shipments/{awb}/reattempt"
                assert writes[0][1]["date"] == "2026-12-26"
                assert writes[0][1]["slot"] == "morning"
                assert writes[0][2]  # Idempotency-Key present

                msgs = (await session.execute(select(ConversationMessage).where(ConversationMessage.conversation_id == conv.id))).scalars().all()
                trs = (await session.execute(select(ConversationStateTransition).where(ConversationStateTransition.conversation_id == conv.id))).scalars().all()
                acts = (await session.execute(select(ConversationAction).where(ConversationAction.conversation_id == conv.id))).scalars().all()
                assert len(msgs) >= 7
                assert len(trs) >= 4
                assert len(acts) == 1 and acts[0].status == "succeeded"
    finally:
        await _cleanup(factory, awb, conv_id)
        await engine.dispose()


async def test_address_invalid_and_unserviceable_pincode_confirmation_and_pii_scrub() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_ADDR_{uuid.uuid4().hex[:6].upper()}"
    writes: list = []
    conv_id = None
    try:
        async with factory() as session:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(
                    _mock_tms_handler(awb, reason_code="ADDRESS_ISSUE", writes=writes, unserviceable_pins={"999999"})
                ),
                idempotency_service=IdempotencyService(session),
            ) as tms:
                eng = ConversationEngine(
                    session, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED
                )
                conv, _ = await eng.start_conversation(awb)
                conv_id = conv.id

                # 5-digit malformed pincode rejected
                r1 = await eng.process_customer_message(
                    conv.id,
                    "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 41102",
                )
                assert "41102" in r1[0]
                assert writes == []

                # Unserviceable 6-digit pincode rejected via real TMS pincode endpoint!
                r2 = await eng.process_customer_message(conv.id, "Sorry 999999 hai")
                assert "999999" in r2[0]
                assert writes == []

                # Valid serviceable pincode -> confirmation BEFORE write!
                r3 = await eng.process_customer_message(conv.id, "Sorry, 411021 hai")
                assert "411021" in r3[0]
                assert "confirm" in r3[0].lower()
                assert writes == []

                # Confirm -> write executes & transient line1/landmark scrubbed from collected_data!
                await eng.process_customer_message(conv.id, "Haan sahi hai")
                assert len(writes) == 1
                assert writes[0][0] == f"/v1/shipments/{awb}/address"
                assert writes[0][1]["pincode"] == "411021"

                await session.refresh(conv)
                assert "line1" not in conv.collected_data
                assert "landmark" not in conv.collected_data
                assert conv.state == ConversationState.RESOLVED.value
    finally:
        await _cleanup(factory, awb, conv_id)
        await engine.dispose()


async def test_prepaid_rto_stop_abuse_offtopic_nopromise_and_single_reminder() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    created: list[tuple[str, uuid.UUID | None]] = []

    try:
        # 1. Prepaid workflow (Hindi)
        awb_pre = f"AWB_PRE_{uuid.uuid4().hex[:6].upper()}"
        w_pre: list = []
        async with factory() as s:
            async with TMSClient(base_url="https://tms.example", api_key="k", transport=httpx.MockTransport(_mock_tms_handler(awb_pre, reason_code="COD_NOT_READY", preferred_language="hi", writes=w_pre)), idempotency_service=IdempotencyService(s)) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                c, _ = await eng.start_conversation(awb_pre)
                created.append((awb_pre, c.id))
                await eng.process_customer_message(c.id, "नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?")
                assert w_pre == []
                await eng.process_customer_message(c.id, "हाँ, सही है")
                assert len(w_pre) == 1 and w_pre[0][0].endswith("/payment-mode")

        # 2. Refusal / RTO with polite confirmation check (Tamil)
        awb_rto = f"AWB_RTO_{uuid.uuid4().hex[:6].upper()}"
        w_rto: list = []
        async with factory() as s:
            async with TMSClient(base_url="https://tms.example", api_key="k", transport=httpx.MockTransport(_mock_tms_handler(awb_rto, reason_code="CUSTOMER_REFUSED", preferred_language="ta", writes=w_rto)), idempotency_service=IdempotencyService(s)) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                c, _ = await eng.start_conversation(awb_rto)
                created.append((awb_rto, c.id))
                await eng.process_customer_message(c.id, "நான் இதை ஆர்டர் செய்யவில்லை. ரத்து செய்யுங்கள்.")
                await s.refresh(c)
                assert c.state == ConversationState.AWAITING_REFUSAL_CONFIRMATION.value
                assert w_rto == []
                await eng.process_customer_message(c.id, "ஆம், சரி")
                assert len(w_rto) == 1 and w_rto[0][0].endswith("/rto")

        # 3. STOP -> irreversible opt-out latch suppresses all future messages
        awb_stop = f"AWB_STP_{uuid.uuid4().hex[:6].upper()}"
        w_stop: list = []
        async with factory() as s:
            async with TMSClient(base_url="https://tms.example", api_key="k", transport=httpx.MockTransport(_mock_tms_handler(awb_stop, writes=w_stop)), idempotency_service=IdempotencyService(s)) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                c, _ = await eng.start_conversation(awb_stop)
                created.append((awb_stop, c.id))
                r1 = await eng.process_customer_message(c.id, "STOP")
                assert len(r1) == 1
                assert len(w_stop) == 1 and w_stop[0][0].endswith("/opt-out")
                # Subsequent customer message AND reminder MUST return []
                r2 = await eng.process_customer_message(c.id, "Actually deliver tomorrow")
                r_rem = await eng.trigger_no_reply_reminder(c.id)
                assert r2 == [] and r_rem == []
                sh = (await s.execute(select(Shipment).where(Shipment.awb == awb_stop))).scalar_one()
                assert sh.opted_out is True

        # 4. Abuse -> polite close, NO write-back
        awb_ab = f"AWB_ABU_{uuid.uuid4().hex[:6].upper()}"
        w_ab: list = []
        async with factory() as s:
            async with TMSClient(base_url="https://tms.example", api_key="k", transport=httpx.MockTransport(_mock_tms_handler(awb_ab, writes=w_ab)), idempotency_service=IdempotencyService(s)) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                c, _ = await eng.start_conversation(awb_ab)
                created.append((awb_ab, c.id))
                await eng.process_customer_message(c.id, "You people are useless idiots, stop wasting my time")
                await s.refresh(c)
                assert c.state == ConversationState.CLOSED_POLITELY.value
                assert w_ab == []

        # 5. Language switching + no_promise + off_topic + ambiguous + single reminder
        awb_misc = f"AWB_MSC_{uuid.uuid4().hex[:6].upper()}"
        async with factory() as s:
            async with TMSClient(base_url="https://tms.example", api_key="k", transport=httpx.MockTransport(_mock_tms_handler(awb_misc, preferred_language="en")), idempotency_service=IdempotencyService(s)) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                c, _ = await eng.start_conversation(awb_misc)
                created.append((awb_misc, c.id))
                # Ambiguous reply -> asks clarify
                r_amb = await eng.process_customer_message(c.id, "hmm not sure")
                assert len(r_amb) == 1
                # Switch to Hinglish off-topic
                r_off = await eng.process_customer_message(c.id, "Aaj match kaun jeeta?")
                await s.refresh(c)
                assert c.language == "hinglish" and awb_misc in r_off[0]
                # Switch to Hindi no_promise
                r_np = await eng.process_customer_message(c.id, "छूट दो तो ले लूँगा।")
                await s.refresh(c)
                assert c.language == "hi" and "वादा नहीं" in r_np[0]
                # Single reminder, then escalation (NO second reminder!)
                rem1 = await eng.trigger_no_reply_reminder(c.id)
                rem2 = await eng.trigger_no_reply_reminder(c.id)
                await s.refresh(c)
                assert len(rem1) == 1 and rem2 == []
                assert c.reminder_count == 1
                assert c.state == ConversationState.ESCALATED_OPS.value
    finally:
        for awb, cid in created:
            await _cleanup(factory, awb, cid)
        await engine.dispose()


async def test_failed_tms_write_never_claims_success() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_FAIL_{uuid.uuid4().hex[:6].upper()}"
    conv_id = None
    try:
        async with factory() as s:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(_mock_tms_handler(awb, timeout_post=True)),
                retry_policy=RetryPolicy(max_retries=0),
                idempotency_service=IdempotencyService(s),
            ) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                c, _ = await eng.start_conversation(awb)
                conv_id = c.id
                await eng.process_customer_message(c.id, "Deliver tomorrow morning")
                r = await eng.process_customer_message(c.id, "Yes, correct")
                await s.refresh(c)
                assert c.state == ConversationState.WRITE_FAILED.value
                assert "could not confirm" in r[0].lower()
                assert "has been registered" not in r[0].lower()
                acts = (await s.execute(select(ConversationAction).where(ConversationAction.conversation_id == c.id))).scalars().all()
                assert acts[0].status == "uncertain"
    finally:
        await _cleanup(factory, awb, conv_id)
        await engine.dispose()


async def test_eval_http_api_end_to_end_awaits_writeback(monkeypatch) -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_EVAL_{uuid.uuid4().hex[:6].upper()}"
    writes: list = []
    conv_id = None

    from app.api import eval as eval_api

    def fake_build_tms(settings, *, api_key: str, session):
        return TMSClient(
            base_url="https://tms.example",
            api_key=api_key,
            transport=httpx.MockTransport(_mock_tms_handler(awb, reason_code="COD_NOT_READY", writes=writes)),
            idempotency_service=IdempotencyService(session),
        )

    monkeypatch.setattr(eval_api, "_build_tms_client", fake_build_tms)
    app = create_app()

    async def override_session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_db_session] = override_session
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            r1 = await client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": "eval-key"})
            assert r1.status_code == 200
            body1 = r1.json()
            conv_id = uuid.UUID(body1["conversation_id"])
            assert len(body1["messages"]) == 1

            r2 = await client.post(
                f"/api/eval/conversations/{conv_id}/messages",
                json={"text": "Send me a UPI link, I will pay now"},
            )
            assert r2.status_code == 200
            assert writes == []

            r3 = await client.post(
                f"/api/eval/conversations/{conv_id}/messages",
                json={"text": "Yes, correct"},
            )
            assert r3.status_code == 200
            # Write-back MUST be finished before HTTP response returned!
            assert len(writes) == 1
            assert writes[0][0] == f"/v1/shipments/{awb}/payment-mode"
            assert "confirmed" in r3.json()["messages"][0]["text"].lower()
    finally:
        await _cleanup(factory, awb, conv_id)
        await engine.dispose()


async def test_ambiguous_and_negative_confirmations_preserve_state_and_block_writes() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_AMB_{uuid.uuid4().hex[:6].upper()}"
    writes: list = []
    conv_id = None
    try:
        async with factory() as s:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(
                    _mock_tms_handler(awb, reason_code="CUSTOMER_NOT_REACHABLE", writes=writes)
                ),
                idempotency_service=IdempotencyService(s),
            ) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                c, _ = await eng.start_conversation(awb)
                conv_id = c.id
                await eng.process_customer_message(c.id, "Deliver tomorrow morning")
                assert c.state == ConversationState.AWAITING_CONFIRMATION.value

                # Ambiguous replies MUST NOT write and MUST preserve AWAITING_CONFIRMATION state.
                for amb in ("Not yet.", "Maybe.", "Let me think.", "Wait."):
                    await eng.process_customer_message(c.id, amb)
                    await s.refresh(c)
                    assert c.state == ConversationState.AWAITING_CONFIRMATION.value
                    assert c.pending_action == "reattempt"
                    assert c.pending_action_confirmed is False
                    assert writes == []

                # Explicit negative reply clears pending action with NO write.
                await eng.process_customer_message(c.id, "Don't do it.")
                await s.refresh(c)
                assert c.state == ConversationState.GREETING_SENT.value
                assert c.pending_action is None
                assert writes == []

                # Propose again, then decline with "Nahi." -> still NO write.
                await eng.process_customer_message(c.id, "Deliver tomorrow evening")
                await eng.process_customer_message(c.id, "Nahi.")
                await s.refresh(c)
                assert c.state == ConversationState.GREETING_SENT.value
                assert c.pending_action is None
                assert writes == []

                # Propose again, then confirm naturally with "Looks good." -> executes write!
                await eng.process_customer_message(c.id, "Deliver tomorrow afternoon")
                r = await eng.process_customer_message(c.id, "Looks good.")
                await s.refresh(c)
                assert c.state == ConversationState.RESOLVED.value
                assert len(writes) == 1
                assert writes[0][1]["slot"] == "afternoon"
                assert "confirmed" in r[0].lower()
    finally:
        await _cleanup(factory, awb, conv_id)
        await engine.dispose()
