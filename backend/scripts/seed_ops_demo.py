"""Seed realistic local PostgreSQL rows for Operations Console verification/demo.

Reads exclusively from the supplied `pilot-data/ndr_events.jsonl` and drives
conversations through the real ConversationEngine (mocked TMS transport) so
every metric, message, timeline event, and TMS operation is genuine DB data.
Idempotent: skips any AWB that already exists in `shipments`.
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.agent.llm import GeminiNLUClient  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.db.models import Shipment  # noqa: E402
from app.integrations.tms.client import TMSClient  # noqa: E402
from app.integrations.tms.retry import RetryPolicy  # noqa: E402
from app.services.conversation_engine import ConversationEngine  # noqa: E402
from app.services.idempotency import IdempotencyService  # noqa: E402

PILOT_NDR = BACKEND_ROOT.parent / "pilot-data" / "ndr_events.jsonl"
IST = ZoneInfo("Asia/Kolkata")
FIXED_NOW = datetime(2026, 12, 23, 12, 0, tzinfo=IST)


def _mock_handler(event: dict, *, fail_write: bool = False):
    awb = event["awb"]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == f"/v1/shipments/{awb}":
            return httpx.Response(
                200,
                json={
                    "awb": awb,
                    "brand": event["brand"],
                    "status": "NDR",
                    "payment_mode": event["payment_mode"],
                    "cod_amount": event["cod_amount"],
                    "address": event["address"],
                    "next_attempt": None,
                    "opted_out": False,
                    "timeline": [
                        {
                            "at": event["attempted_at"],
                            "event": "DELIVERY_FAILED",
                            "detail": event["reason_code"],
                        }
                    ],
                },
            )
        if request.method == "GET" and path == "/v1/ndr":
            return httpx.Response(
                200,
                json={"data": [event], "page": 1, "per_page": 5, "total": 1, "next_page": None},
            )
        if request.method == "GET" and path.startswith("/v1/pincodes/"):
            pin = path.rsplit("/", 1)[-1]
            ok = len(pin) == 6 and pin.isdigit()
            return httpx.Response(200, json={"pincode": pin, "valid": ok, "serviceable": ok})
        if request.method == "POST":
            if fail_write:
                raise httpx.ReadTimeout("simulated lost response", request=request)
            return httpx.Response(
                200,
                json={
                    "awb": awb,
                    "status": "REATTEMPT_SCHEDULED" if path.endswith("/reattempt") else "NDR",
                    "payment_mode": "PREPAID_PENDING" if path.endswith("/payment-mode") else "COD",
                    "payment_link": f"https://pay.dellivery.example/{awb}" if path.endswith("/payment-mode") else None,
                    "opted_out": path.endswith("/opt-out"),
                },
            )
        raise AssertionError(f"Unexpected {request.method} {request.url}")

    return handler


async def main() -> None:
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    nlu = GeminiNLUClient()

    with open(PILOT_NDR, encoding="utf-8") as f:
        events = [json.loads(line) for _, line in zip(range(12), f) if line.strip()]

    # Diverse real workflows driven through ConversationEngine
    scripts: list[tuple[list[str], bool, bool]] = [
        (["Deliver tomorrow morning", "Yes, correct"], False, False),          # reattempt resolved (en)
        (["Main ghar pe nahi tha, parso shaam theek hai", "Haan sahi hai"], False, False),  # reattempt resolved (hinglish)
        (["Address galat hai. Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038", "Yes, correct"], False, False),  # address resolved
        (["Cash nahi tha. Online pay kar sakta hoon kya?", "Haan sahi hai"], False, False),  # prepaid resolved
        (["नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?", "हाँ, सही है"], False, False),  # prepaid resolved (hi)
        (["I never ordered this. Cancel it.", "Yes, correct"], False, False),  # rto resolved
        (["STOP"], False, False),                                              # opted out
        (["You people are useless idiots, stop wasting my time"], False, False),  # closed politely
        (["Deliver tomorrow evening"], False, False),                          # awaiting confirmation (active)
        (["Deliver tomorrow afternoon", "Yes, correct"], True, False),         # failed/uncertain write!
        ([], False, True),                                                     # escalated after 1 reminder
        (["ஆம் வேண்டும். நாளை காலை வாருங்கள்."], False, False),             # Tamil active awaiting confirmation
    ]

    seeded = 0
    async with factory() as session:
        for ev, (turns, fail_write, escalate) in zip(events, scripts):
            awb = ev["awb"]
            exists = (
                await session.execute(select(Shipment.id).where(Shipment.awb == awb))
            ).scalar_one_or_none()
            if exists is not None:
                continue

            async with TMSClient(
                base_url="https://tms.example",
                api_key="demo-seed-key",
                transport=httpx.MockTransport(_mock_handler(ev, fail_write=fail_write)),
                retry_policy=RetryPolicy(max_retries=0),
                idempotency_service=IdempotencyService(session),
            ) as tms:
                eng = ConversationEngine(session, tms, nlu, now_fn=lambda: FIXED_NOW)
                conv, _ = await eng.start_conversation(awb)
                for turn in turns:
                    await eng.process_customer_message(conv.id, turn)
                if escalate:
                    await eng.trigger_no_reply_reminder(conv.id)
                    await eng.trigger_no_reply_reminder(conv.id)
                seeded += 1

    await engine.dispose()
    print(f"Seeded {seeded} pilot-based demo shipments/conversations into PostgreSQL at {datetime.now(tz=timezone.utc).isoformat()}")


if __name__ == "__main__":
    asyncio.run(main())
