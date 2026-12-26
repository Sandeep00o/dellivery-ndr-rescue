from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.llm import GeminiNLUClient
from app.core.config import Settings, get_settings
from app.db.database import get_db_session
from app.db.models import (
    Conversation,
    ConversationMessage,
    Shipment,
    ShipmentTimelineEvent,
    TMSOperation,
)
from app.integrations.tms.client import TMSClient
from app.main import create_app
from app.services.conversation_engine import ConversationEngine
from app.services.idempotency import IdempotencyService

pytestmark = pytest.mark.integration
IST = ZoneInfo("Asia/Kolkata")
FIXED_WED = datetime(2026, 12, 23, 12, 0, tzinfo=IST)
TEST_TOKEN = "test-ops-token-strong-12345"


def _make_test_settings(token: str = TEST_TOKEN) -> Settings:
    base = get_settings()
    return base.model_copy(update={"ops_api_token": SecretStr(token)})


def _mock_tms_handler(awb: str, *, reason: str = "CUSTOMER_NOT_REACHABLE", lang: str = "en"):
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
                    "payment_link": "https://pay.dellivery.example/SECRET_OPS_URL",
                    "cod_amount": 499,
                    "address": {"line1": "99 Secret Lane", "city": "Mumbai", "pincode": "400013"},
                    "next_attempt": None,
                    "opted_out": False,
                    "timeline": [
                        {"at": "2026-12-23T06:00:00Z", "event": "DELIVERY_FAILED", "detail": reason}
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
                            "reason_code": reason,
                            "courier_remark": "Called 9876543210, no answer",
                            "attempt_no": 2,
                            "attempted_at": "2026-12-23T06:00:00Z",
                            "payment_mode": "COD",
                            "cod_amount": 499,
                            "customer": {"name": "Hidden Name", "phone": "9876543210", "preferred_language": lang},
                            "address": {"line1": "99 Secret Lane", "city": "Mumbai", "pincode": "400013"},
                            "items": [{"sku": "SKU1", "name": "Pillow", "qty": 1}],
                        }
                    ],
                    "page": 1,
                    "per_page": 5,
                    "total": 1,
                    "next_page": None,
                },
            )
        if request.method == "POST":
            return httpx.Response(200, json={"ok": True, "opted_out": path.endswith("/opt-out")})
        raise AssertionError(f"Unexpected {request.method} {request.url}")

    return handler


async def _cleanup(factory, awbs: list[str], conv_ids: list[uuid.UUID]) -> None:
    async with factory() as s:
        for cid in conv_ids:
            c = (await s.execute(select(Conversation).where(Conversation.id == cid))).scalar_one_or_none()
            if c is not None:
                await s.delete(c)
        for awb in awbs:
            for op in (await s.execute(select(TMSOperation).where(TMSOperation.awb == awb))).scalars().all():
                await s.delete(op)
            sh = (await s.execute(select(Shipment).where(Shipment.awb == awb))).scalar_one_or_none()
            if sh is not None:
                await s.delete(sh)
        await s.commit()


async def test_ops_auth_fails_closed() -> None:
    app = create_app()
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async def override_session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_settings] = lambda: _make_test_settings("")
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            assert (await c.get("/api/ops/metrics")).status_code == 503

        app.dependency_overrides[get_settings] = lambda: _make_test_settings(TEST_TOKEN)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            assert (await c.get("/api/ops/metrics")).status_code == 401
            assert (
                await c.get("/api/ops/metrics", headers={"Authorization": "Bearer wrong"})
            ).status_code == 401
            assert (
                await c.get(
                    "/api/ops/auth/me",
                    headers={"X-Operator-Token": TEST_TOKEN, "X-Operator-Id": "a"},
                )
            ).status_code == 400
            ok = await c.get(
                "/api/ops/auth/me",
                headers={"X-Operator-Token": TEST_TOKEN, "X-Operator-Id": "Fatima"},
            )
            assert ok.status_code == 200
            assert ok.json()["operator_id"] == "Fatima"
    finally:
        await engine.dispose()


async def test_ops_metrics_queue_filters_pagination_and_pii_masking() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    tag = uuid.uuid4().hex[:5].upper()
    awb1, awb2 = f"M5Q1_{tag}", f"M5Q2_{tag}"
    awbs = [awb1, awb2]
    conv_ids: list[uuid.UUID] = []

    app = create_app()

    async def override_session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_settings] = lambda: _make_test_settings(TEST_TOKEN)
    headers = {"X-Operator-Token": TEST_TOKEN, "X-Operator-Id": "Fatima"}

    try:
        async with factory() as s:
            for awb, reason, lang in (
                (awb1, "CUSTOMER_NOT_REACHABLE", "hi"),
                (awb2, "ADDRESS_ISSUE", "ta"),
            ):
                async with TMSClient(
                    base_url="https://tms.example",
                    api_key="k",
                    transport=httpx.MockTransport(_mock_tms_handler(awb, reason=reason, lang=lang)),
                    idempotency_service=IdempotencyService(s),
                ) as tms:
                    eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                    c, _ = await eng.start_conversation(awb)
                    conv_ids.append(c.id)
                    if awb == awb1:
                        await eng.process_customer_message(
                            c.id,
                            "Call me on 9876543210 https://pay.dellivery.example/LEAK",
                        )

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            m = await c.get("/api/ops/metrics", headers=headers)
            assert m.status_code == 200
            metrics = m.json()
            assert metrics["total_ndr_shipments"] >= 2
            assert metrics["active_conversations"] >= 2

            # Search + reason + language + pagination
            q_search = await c.get(f"/api/ops/shipments?search=M5Q1_{tag}", headers=headers)
            assert q_search.status_code == 200
            assert q_search.json()["total"] == 1
            assert q_search.json()["items"][0]["awb"] == awb1
            assert q_search.json()["items"][0]["customer_phone_masked"] == "********10"

            q_lang = await c.get(
                f"/api/ops/shipments?search={tag}&language=ta&reason=ADDRESS_ISSUE",
                headers=headers,
            )
            assert q_lang.json()["total"] == 1
            assert q_lang.json()["items"][0]["awb"] == awb2

            q_page = await c.get(
                f"/api/ops/shipments?search={tag}&per_page=1&page=1&sort_by=awb&sort_dir=asc",
                headers=headers,
            )
            assert q_page.json()["total"] == 2
            assert len(q_page.json()["items"]) == 1
            assert q_page.json()["items"][0]["awb"] == awb1

            # Workspace PII & payment URL masking
            ws = await c.get(f"/api/ops/shipments/{awb1}", headers=headers)
            assert ws.status_code == 200
            ws_text = json.dumps(ws.json())
            assert "9876543210" not in ws_text
            assert "99 Secret Lane" not in ws_text
            assert "Hidden Name" not in ws_text
            assert "https://pay.dellivery.example/LEAK" not in ws_text
            assert "https://pay.dellivery.example/SECRET_OPS_URL" not in ws_text
    finally:
        await _cleanup(factory, awbs, conv_ids)
        await engine.dispose()


async def test_human_takeover_ai_pause_conflicts_messages_handback_and_stop_override() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"M5TO_{uuid.uuid4().hex[:6].upper()}"
    conv_id: uuid.UUID | None = None

    app = create_app()

    async def override_session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_settings] = lambda: _make_test_settings(TEST_TOKEN)
    op1 = {"X-Operator-Token": TEST_TOKEN, "X-Operator-Id": "Fatima"}
    op2 = {"X-Operator-Token": TEST_TOKEN, "X-Operator-Id": "Ritu"}

    try:
        async with factory() as s:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="k",
                transport=httpx.MockTransport(_mock_tms_handler(awb)),
                idempotency_service=IdempotencyService(s),
            ) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                conv, _ = await eng.start_conversation(awb)
                conv_id = conv.id

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            # Sending human message before takeover -> 409
            assert (
                await c.post(f"/api/ops/conversations/{conv_id}/messages", json={"text": "Hi"}, headers=op1)
            ).status_code == 409

            # Concurrent takeover: exactly one wins (200), the other gets 409!
            r1, r2 = await asyncio.gather(
                c.post(f"/api/ops/conversations/{conv_id}/takeover", headers=op1),
                c.post(f"/api/ops/conversations/{conv_id}/takeover", headers=op2),
            )
            statuses = sorted([r1.status_code, r2.status_code])
            assert statuses == [200, 409]
            winner = op1 if r1.status_code == 200 else op2
            loser = op2 if r1.status_code == 200 else op1

            # Loser cannot send message or hand back
            assert (
                await c.post(f"/api/ops/conversations/{conv_id}/messages", json={"text": "Hello"}, headers=loser)
            ).status_code == 409
            assert (
                await c.post(f"/api/ops/conversations/{conv_id}/handback", headers=loser)
            ).status_code == 409

            # Winner cannot promise refund/discount (guardrail enforced on operator too!)
            assert (
                await c.post(
                    f"/api/ops/conversations/{conv_id}/messages",
                    json={"text": "We will give you a 20% discount today!"},
                    headers=winner,
                )
            ).status_code == 422

            # Winner sends safe human message
            hm = await c.post(
                f"/api/ops/conversations/{conv_id}/messages",
                json={"text": "Hi, Fatima from Dellivery ops here — how can I help?"},
                headers=winner,
            )
            assert hm.status_code == 200
            assert hm.json()["message"]["role"] == "human_agent"

        # AI MUST BE PAUSED while human controls chat (customer message stored, ZERO AI reply, ZERO reminder!)
        async with factory() as s:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="k",
                transport=httpx.MockTransport(_mock_tms_handler(awb)),
                idempotency_service=IdempotencyService(s),
            ) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                ai_replies = await eng.process_customer_message(conv_id, "Deliver tomorrow morning")
                rem_replies = await eng.trigger_no_reply_reminder(conv_id)
                assert ai_replies == []
                assert rem_replies == []

        # Hand back to AI
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            hb = await c.post(f"/api/ops/conversations/{conv_id}/handback", headers=winner)
            assert hb.status_code == 200
            assert hb.json()["control_mode"] == "ai"

        # After hand-back, AI responds normally again!
        async with factory() as s:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="k",
                transport=httpx.MockTransport(_mock_tms_handler(awb)),
                idempotency_service=IdempotencyService(s),
            ) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                resumed = await eng.process_customer_message(conv_id, "Deliver tomorrow morning")
                assert len(resumed) == 1
                assert "confirm" in resumed[0].lower()

            tl_events = (
                await s.execute(
                    select(ShipmentTimelineEvent.event_type).where(ShipmentTimelineEvent.awb == awb)
                )
            ).scalars().all()
            assert "HUMAN_TAKEOVER" in tl_events
            assert "HUMAN_MESSAGE" in tl_events
            assert "HUMAN_HANDBACK" in tl_events

        # Take over again and verify STOP STILL overrides even human control!
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            await c.post(f"/api/ops/conversations/{conv_id}/takeover", headers=op1)
        async with factory() as s:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="k",
                transport=httpx.MockTransport(_mock_tms_handler(awb)),
                idempotency_service=IdempotencyService(s),
            ) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                stop_reply = await eng.process_customer_message(conv_id, "STOP")
                assert len(stop_reply) == 1
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            assert (
                await c.post(
                    f"/api/ops/conversations/{conv_id}/messages",
                    json={"text": "One more message"},
                    headers=op1,
                )
            ).status_code == 409
    finally:
        await _cleanup(factory, [awb], [conv_id] if conv_id else [])
        await engine.dispose()


async def test_dashboard_metrics_integrity_median_attention_and_rescue_rate() -> None:
    """Verify sub-second/invalid durations return None, attention counts distinct AWBs,
    and rescue_rate counts distinct rescued conversations."""
    from app.db.models import ConversationAction, ConversationStatus

    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    tag = uuid.uuid4().hex[:5].upper()
    awb_esc_dup = f"M5ATT_{tag}"
    awb_neg = f"M5NEG_{tag}"
    awb_valid = f"M5VAL_{tag}"
    awbs = [awb_esc_dup, awb_neg, awb_valid]
    conv_ids: list[uuid.UUID] = []

    app = create_app()

    async def override_session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_settings] = lambda: _make_test_settings(TEST_TOKEN)
    headers = {"X-Operator-Token": TEST_TOKEN, "X-Operator-Id": "Audit-Test"}

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            base_m = (await c.get("/api/ops/metrics", headers=headers)).json()
            base_q = (await c.get("/api/ops/shipments?attention_only=true", headers=headers)).json()
            # On the seeded demo dataset (only sub-second durations), median must be None,
            # attention_shipments_count must match exact attention_only queue total.
            assert base_m["attention_shipments_count"] == base_q["total"]
            base_att = base_m["attention_shipments_count"]
            base_failed = base_m["failed_or_uncertain_writes"]
            base_finalized = (
                base_m["resolved_conversations"]
                + base_m["escalated_conversations"]
                + base_m["opted_out_conversations"]
                + base_m["closed_conversations"]
            )
            base_rescued = round(base_m["rescue_rate"] * base_finalized / 100.0) if base_m["rescue_rate"] is not None else 0

        now = datetime.now(tz=timezone.utc)
        async with factory() as s:
            # 1. Single shipment BOTH escalated AND with 2 failed/uncertain TMS ops -> counts as 1 attention shipment!
            sh1 = Shipment(awb=awb_esc_dup, brand="Test", status="NDR", payment_mode="COD")
            sh2 = Shipment(awb=awb_neg, brand="Test", status="NDR", payment_mode="COD")
            sh3 = Shipment(awb=awb_valid, brand="Test", status="NDR", payment_mode="COD")
            s.add_all([sh1, sh2, sh3])
            await s.flush()

            c_esc = Conversation(
                shipment_id=sh1.id,
                awb=awb_esc_dup,
                reason_code="CUSTOMER_NOT_REACHABLE",
                language="en",
                state="escalated_ops",
                status=ConversationStatus.ESCALATED.value,
                created_at=now - timedelta(minutes=5),
                closed_at=now,
            )
            # 2. Invalid negative duration (closed_at < created_at) -> excluded from median!
            c_neg = Conversation(
                shipment_id=sh2.id,
                awb=awb_neg,
                reason_code="CUSTOMER_NOT_REACHABLE",
                language="en",
                state="resolved",
                status=ConversationStatus.RESOLVED.value,
                created_at=now,
                closed_at=now - timedelta(minutes=10),
            )
            # 3. Valid 120s (2.0 min) resolved duration + 2 succeeded recovery actions on SAME conversation!
            c_val = Conversation(
                shipment_id=sh3.id,
                awb=awb_valid,
                reason_code="ADDRESS_ISSUE",
                language="en",
                state="resolved",
                status=ConversationStatus.RESOLVED.value,
                created_at=now - timedelta(seconds=120),
                closed_at=now,
            )
            s.add_all([c_esc, c_neg, c_val])
            await s.flush()
            conv_ids.extend([c_esc.id, c_neg.id, c_val.id])

            s.add_all(
                [
                    TMSOperation(
                        idempotency_key=f"m5-fail-1-{tag}",
                        operation_type="reattempt",
                        shipment_id=sh1.id,
                        awb=awb_esc_dup,
                        http_method="POST",
                        endpoint_path=f"/v1/shipments/{awb_esc_dup}/reattempt",
                        request_fingerprint="a" * 64,
                        payload_sanitized={},
                        status="failed_permanent",
                    ),
                    TMSOperation(
                        idempotency_key=f"m5-fail-2-{tag}",
                        operation_type="rto",
                        shipment_id=sh1.id,
                        awb=awb_esc_dup,
                        http_method="POST",
                        endpoint_path=f"/v1/shipments/{awb_esc_dup}/rto",
                        request_fingerprint="b" * 64,
                        payload_sanitized={},
                        status="uncertain",
                    ),
                    ConversationAction(
                        conversation_id=c_val.id,
                        shipment_id=sh3.id,
                        awb=awb_valid,
                        action_type="reattempt",
                        status="succeeded",
                        payload_sanitized={},
                    ),
                    ConversationAction(
                        conversation_id=c_val.id,
                        shipment_id=sh3.id,
                        awb=awb_valid,
                        action_type="address_update",
                        status="succeeded",
                        payload_sanitized={},
                    ),
                ]
            )
            await s.commit()

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            m2 = (await c.get("/api/ops/metrics", headers=headers)).json()
            q2 = (await c.get("/api/ops/shipments?attention_only=true", headers=headers)).json()

            # Two failed ops + escalated on ONE shipment => +1 distinct attention shipment (not +3!)
            assert m2["failed_or_uncertain_writes"] == base_failed + 2
            assert m2["attention_shipments_count"] == base_att + 1
            assert m2["attention_shipments_count"] == q2["total"]

            # Negative duration excluded; only the 120s (2.0 min) valid conversation contributes
            assert m2["median_resolution_minutes"] == 2.0

            # Two recovery actions on c_val count as +1 distinct rescued conversation (not +2!)
            expected_rate = round(min(1.0, (base_rescued + 1) / (base_finalized + 3)) * 100.0, 1)
            assert m2["rescue_rate"] == expected_rate
    finally:
        await _cleanup(factory, awbs, conv_ids)
        await engine.dispose()
