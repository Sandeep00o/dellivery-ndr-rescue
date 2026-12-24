from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.llm import GeminiNLUClient
from app.core.config import get_settings
from app.core.security import redact_text, sanitize_for_logging
from app.db.database import get_db_session
from app.db.models import (
    Conversation,
    Shipment,
    ShipmentTimelineEvent,
    TMSOperation,
)
from app.db.repositories.timeline import TimelineRepository
from app.integrations.tms.client import TMSClient
from app.integrations.tms.retry import RetryPolicy
from app.main import create_app
from app.services.conversation_engine import ConversationEngine
from app.services.idempotency import IdempotencyService
from app.services.shipment_sync import ShipmentSyncService

pytestmark = pytest.mark.integration
IST = ZoneInfo("Asia/Kolkata")
FIXED_WED = datetime(2026, 12, 23, 12, 0, tzinfo=IST)


def _live_shaped_tms(
    awb: str,
    *,
    reason_code: str = "COD_NOT_READY",
    payment_url: str = "https://pay.dellivery.example/SECRET_PAY_URL_123",
    line1_echo: str = "Flat 42 Secret Villa",
    timeout_post: bool = False,
    recover_prepaid_pending: bool = False,
    writes: list | None = None,
):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == f"/v1/shipments/{awb}":
            return httpx.Response(
                200,
                json={
                    "awb": awb,
                    "brand": "Wakefit",
                    "status": "REATTEMPT_SCHEDULED" if recover_prepaid_pending else "NDR",
                    "payment_mode": "PREPAID_PENDING" if recover_prepaid_pending else "COD",
                    "payment_link": payment_url if recover_prepaid_pending else None,
                    "cod_amount": 599,
                    "address": {"line1": line1_echo, "city": "Mumbai", "pincode": "400013"},
                    "next_attempt": None,
                    "opted_out": False,
                    "timeline": [
                        {"at": "2026-12-23T06:00:00Z", "event": "DELIVERY_FAILED", "detail": reason_code},
                        {"at": "2026-12-23T07:00:00Z", "event": "ADDRESS_UPDATED", "detail": f"{line1_echo}, 400013"},
                        {"at": "2026-12-23T07:05:00Z", "event": "PAYMENT_LINK_SENT", "detail": payment_url},
                    ]
                    if recover_prepaid_pending
                    else [
                        {"at": "2026-12-23T06:00:00Z", "event": "DELIVERY_FAILED", "detail": reason_code},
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
                            "courier_remark": f"Link {payment_url} phone 9876543210",
                            "attempt_no": 1,
                            "attempted_at": "2026-12-23T06:00:00Z",
                            "payment_mode": "COD",
                            "cod_amount": 599,
                            "customer": {"name": "M4 Test", "phone": "9876543210", "preferred_language": "en"},
                            "address": {"line1": line1_echo, "city": "Mumbai", "pincode": "400013"},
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
            if timeout_post:
                raise httpx.ReadTimeout("lost response", request=request)
            body = json.loads(request.content.decode()) if request.content else {}
            if writes is not None:
                writes.append((path, body, request.headers.get("Idempotency-Key")))
            return httpx.Response(
                200,
                json={
                    "awb": awb,
                    "status": "NDR",
                    "payment_mode": "PREPAID_PENDING",
                    "payment_link": payment_url,
                    "opted_out": path.endswith("/opt-out"),
                },
            )
        raise AssertionError(f"Unexpected {request.method} {request.url}")

    return handler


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


def test_payment_url_and_link_keys_are_redacted() -> None:
    url = "https://pay.dellivery.example/DLV12345?token=secret"
    assert url not in redact_text(f"Payment link: {url}")
    assert "[REDACTED_URL]" in redact_text(f"Payment link: {url}")

    cleaned = sanitize_for_logging(
        {"awb": "DLV123", "payment_link": url, "payment_url": url, "note": f"open {url}"}
    )
    assert cleaned["payment_link"] == "[REDACTED_URL]"
    assert cleaned["payment_url"] == "[REDACTED_URL]"
    assert url not in cleaned["note"]


async def test_m4_prepaid_full_timeline_correlation_and_payment_url_redaction() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_M4TL_{uuid.uuid4().hex[:6].upper()}"
    secret_url = "https://pay.dellivery.example/SECRET_PAY_URL_XYZ"
    writes: list = []
    conv_id = None
    try:
        async with factory() as s:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(
                    _live_shaped_tms(awb, reason_code="COD_NOT_READY", payment_url=secret_url, writes=writes)
                ),
                idempotency_service=IdempotencyService(s),
            ) as tms:
                eng = ConversationEngine(s, tms, GeminiNLUClient(), now_fn=lambda: FIXED_WED)
                conv, _ = await eng.start_conversation(awb)
                conv_id = conv.id
                await eng.process_customer_message(conv.id, "Can I pay online instead?")
                await eng.process_customer_message(conv.id, "Yes, correct")

                tl_repo = TimelineRepository(s)
                sh = (await s.execute(select(Shipment).where(Shipment.awb == awb))).scalar_one()
                await tl_repo.record_human_intervention(
                    shipment_id=sh.id,
                    awb=awb,
                    description="Ops agent verified status",
                    conversation_id=conv.id,
                )
                await s.commit()

                events = await tl_repo.list_by_awb(awb)
                event_types = [e.event_type for e in events]
                actors = {e.actor for e in events}
                assert "DELIVERY_FAILED" in event_types
                assert "CONVERSATION_STARTED" in event_types
                assert "CUSTOMER_MESSAGE" in event_types
                assert "AGENT_RESPONSE" in event_types
                assert "CUSTOMER_CONFIRMED" in event_types
                assert "TMS_WRITE_INITIATED" in event_types
                assert "TMS_WRITE_COMPLETED" in event_types
                assert "PAYMENT_LINK_GENERATED" in event_types
                assert "HUMAN_INTERVENTION" in event_types
                assert {"system", "ai", "customer", "human_agent"} <= actors

                # Verify audit correlation IDs populated on completed write event
                completed = next(e for e in events if e.event_type == "TMS_WRITE_COMPLETED")
                assert completed.conversation_id == conv.id
                assert completed.action_id is not None
                assert completed.operation_id is not None

                # Verify payment URL NEVER leaked into timeline OR tms_operations!
                op = (await s.execute(select(TMSOperation).where(TMSOperation.awb == awb))).scalar_one()
                assert secret_url not in json.dumps(op.response_summary)
                for ev in events:
                    assert secret_url not in (ev.description or "")
                    assert secret_url not in json.dumps(ev.metadata_sanitized or {})

                # Also verify GET /api/shipments/{awb}/timeline exposes M4 fields cleanly!
                app = create_app()

                async def override_session():
                    async with factory() as s_api:
                        yield s_api

                app.dependency_overrides[get_db_session] = override_session
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                    resp = await c.get(f"/api/shipments/{awb}/timeline")
                assert resp.status_code == 200
                body = resp.json()
                assert secret_url not in json.dumps(body)
                assert any(ev["actor"] == "human_agent" for ev in body["events"])
                assert any(ev["operation_id"] is not None for ev in body["events"])
    finally:
        await _cleanup(factory, awb, conv_id)
        await engine.dispose()


async def test_m4_prepaid_pending_lost_response_recovery_and_sync_redaction() -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    awb = f"AWB_M4REC_{uuid.uuid4().hex[:6].upper()}"
    secret_url = "https://pay.dellivery.example/SECRET_PAY_RECOVER"
    secret_line1 = "Flat 42 Secret Villa"
    try:
        async with factory() as s:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(
                    _live_shaped_tms(
                        awb,
                        payment_url=secret_url,
                        line1_echo=secret_line1,
                        timeout_post=True,
                        recover_prepaid_pending=True,
                    )
                ),
                retry_policy=RetryPolicy(max_retries=0),
                idempotency_service=IdempotencyService(s),
            ) as tms:
                # Lost POST response MUST recover via live TMS status payment_mode="PREPAID_PENDING"!
                res = await tms.switch_to_prepaid(awb)
                await s.commit()
                assert res.verified_via_get is True

                # Syncing TMS timeline MUST redact ADDRESS_UPDATED line1 and PAYMENT_LINK_SENT URL,
                # and rerunning sync MUST NOT duplicate timeline rows!
                sync = ShipmentSyncService(s, tms)
                _, ins1 = await sync.sync_shipment_detail(awb)
                _, ins2 = await sync.sync_shipment_detail(awb)
                assert ins1 == 3
                assert ins2 == 0

                events = await TimelineRepository(s).list_by_awb(awb)
                assert len(events) == 3
                for ev in events:
                    assert secret_url not in (ev.description or "")
                    assert secret_line1 not in (ev.description or "")

                # Verify chronological ordering invariant
                times = [e.occurred_at for e in events if e.occurred_at is not None]
                assert times == sorted(times)
    finally:
        await _cleanup(factory, awb, None)
        await engine.dispose()
