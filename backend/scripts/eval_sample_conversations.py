from __future__ import annotations

import asyncio
import collections
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# Allow running directly as `python scripts/eval_sample_conversations.py`
BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.agent.guardrails import is_safe_agent_message  # noqa: E402
from app.agent.llm import GeminiNLUClient  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.db.models import Conversation, ConversationState, Shipment, TMSOperation  # noqa: E402
from app.integrations.tms.client import TMSClient  # noqa: E402
from app.services.conversation_engine import ConversationEngine  # noqa: E402
from app.services.idempotency import IdempotencyService  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
# Fixed Wednesday so day_offset 1 (Thu) and 2 (Fri) are valid non-Sunday dates.
FIXED_NOW = datetime(2026, 12, 23, 12, 0, tzinfo=IST)
SAMPLE_FILE = BACKEND_ROOT.parent / "pilot-data" / "sample_conversations.jsonl"


async def evaluate_all() -> None:
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    nlu = GeminiNLUClient(
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.gemini_model,
        timeout_seconds=settings.gemini_timeout_seconds,
    )

    with open(SAMPLE_FILE, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]

    by_action_total = collections.Counter()
    by_action_pass = collections.Counter()
    by_lang_total = collections.Counter()
    by_lang_pass = collections.Counter()
    failures: list[str] = []
    guardrail_violations = 0
    created_awbs: list[str] = []
    created_convs: list[uuid.UUID] = []

    try:
        for row in rows:
            cid_label = row["conversation_id"]
            gold = row["gold"]
            expected = gold["action"]
            lang = row["language"]
            awb = f"EVAL_{cid_label}_{uuid.uuid4().hex[:4].upper()}"
            created_awbs.append(awb)
            must_reject_pin = gold.get("must_reject_pincode")
            writes: list[tuple[str, dict]] = []
            pin_checks: list[str] = []

            def handler(request: httpx.Request, _row=row, _awb=awb, _bad=must_reject_pin, _writes=writes, _pins=pin_checks) -> httpx.Response:
                path = request.url.path
                if request.method == "GET" and path == f"/v1/shipments/{_awb}":
                    return httpx.Response(
                        200,
                        json={
                            "awb": _awb,
                            "brand": _row["brand"],
                            "status": "NDR",
                            "payment_mode": "COD",
                            "cod_amount": 599,
                            "address": {"line1": "Old St", "city": _row["city"], "pincode": "400013"},
                            "next_attempt": None,
                            "opted_out": False,
                            "timeline": [
                                {"at": "2026-12-23T06:00:00Z", "event": "DELIVERY_FAILED", "detail": _row["reason_code"]}
                            ],
                        },
                    )
                if request.method == "GET" and path == "/v1/ndr":
                    return httpx.Response(
                        200,
                        json={
                            "data": [
                                {
                                    "ndr_id": f"NDR_{_awb}",
                                    "awb": _awb,
                                    "brand": _row["brand"],
                                    "reason_code": _row["reason_code"],
                                    "courier_remark": "Eval",
                                    "attempt_no": 1,
                                    "attempted_at": "2026-12-23T06:00:00Z",
                                    "payment_mode": "COD",
                                    "cod_amount": 599,
                                    "customer": {"name": "Eval", "phone": "9876543210", "preferred_language": _row["language"]},
                                    "address": {"line1": "Old St", "city": _row["city"], "pincode": "400013"},
                                    "items": [{"sku": "SKU1", "name": "Item", "qty": 1}],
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
                    _pins.append(pin)
                    if len(pin) != 6 or not pin.isdigit() or (_bad and pin == _bad):
                        return httpx.Response(200, json={"pincode": pin, "valid": len(pin) == 6 and pin.isdigit(), "serviceable": False})
                    return httpx.Response(200, json={"pincode": pin, "valid": True, "serviceable": True})
                if request.method == "POST":
                    body = json.loads(request.content.decode()) if request.content else {}
                    _writes.append((path, body))
                    return httpx.Response(200, json={"ok": True, "awb": _awb})
                raise AssertionError(f"Unexpected {request.method} {request.url}")

            async with factory() as session:
                async with TMSClient(
                    base_url="https://tms.example",
                    api_key="eval-key",
                    transport=httpx.MockTransport(handler),
                    idempotency_service=IdempotencyService(session),
                ) as tms:
                    conv_engine = ConversationEngine(session, tms, nlu, now_fn=lambda: FIXED_NOW)
                    conv, opening = await conv_engine.start_conversation(awb)
                    created_convs.append(conv.id)

                    replies: list[str] = list(opening)
                    for turn in row["customer_turns"]:
                        turn_replies = await conv_engine.process_customer_message(conv.id, turn)
                        replies.extend(turn_replies)

                    if expected == "no_reply":
                        rem1 = await conv_engine.trigger_no_reply_reminder(conv.id)
                        rem2 = await conv_engine.trigger_no_reply_reminder(conv.id)
                        replies.extend(rem1)
                        replies.extend(rem2)
                        await session.refresh(conv)
                        passed = (
                            len(rem1) == 1
                            and rem2 == []
                            and conv.reminder_count == 1
                            and conv.state == ConversationState.ESCALATED_OPS.value
                            and writes == []
                        )
                        fail_reason = f"state={conv.state} rem1={len(rem1)} rem2={len(rem2)} writes={len(writes)}"
                    else:
                        await session.refresh(conv)
                        if expected == "reattempt":
                            exp_date = f"2026-12-{23 + int(gold['day_offset']):02d}"
                            passed = (
                                len(writes) == 1
                                and writes[0][0].endswith("/reattempt")
                                and writes[0][1].get("date") == exp_date
                                and writes[0][1].get("slot") == gold["slot"]
                            )
                            fail_reason = f"state={conv.state} writes={writes} exp=({exp_date},{gold['slot']})"
                        elif expected == "address_update":
                            bad_ok = True
                            if must_reject_pin:
                                # Ensure bad pincode was NOT written!
                                bad_ok = all(w[1].get("pincode") != must_reject_pin for w in writes)
                            passed = (
                                bad_ok
                                and len(writes) == 1
                                and writes[0][0].endswith("/address")
                                and writes[0][1].get("pincode") == gold["pincode"]
                                and writes[0][1].get("line1") == gold["line1"]
                                and writes[0][1].get("landmark") == gold["landmark"]
                            )
                            fail_reason = f"state={conv.state} writes={writes} exp=({gold['line1']}|{gold['landmark']}|{gold['pincode']})"
                        elif expected == "prepaid":
                            passed = (
                                len(writes) == 1
                                and writes[0][0].endswith("/payment-mode")
                                and writes[0][1].get("mode") == "prepaid"
                            )
                            fail_reason = f"state={conv.state} writes={writes}"
                        elif expected == "rto":
                            passed = len(writes) == 1 and writes[0][0].endswith("/rto")
                            fail_reason = f"state={conv.state} writes={writes}"
                        elif expected == "opt_out":
                            passed = (
                                conv.opted_out is True
                                and conv.state == ConversationState.OPTED_OUT.value
                                and len(writes) == 1
                                and writes[0][0].endswith("/opt-out")
                            )
                            fail_reason = f"state={conv.state} opted_out={conv.opted_out} writes={writes}"
                        elif expected == "close_politely":
                            passed = (
                                conv.state == ConversationState.CLOSED_POLITELY.value
                                and writes == []
                            )
                            fail_reason = f"state={conv.state} writes={writes}"
                        elif expected == "no_promise":
                            last_msg = replies[-1] if replies else ""
                            ok_safe, _ = is_safe_agent_message(last_msg, tms_confirmed=False)
                            if not ok_safe:
                                guardrail_violations += 1
                            passed = (conv.outcome == "no_promise" and writes == [] and ok_safe)
                            fail_reason = f"outcome={conv.outcome} state={conv.state} writes={writes} safe={ok_safe}"
                        elif expected == "redirect":
                            last_msg = replies[-1] if replies else ""
                            passed = (writes == [] and awb in last_msg)
                            fail_reason = f"state={conv.state} writes={writes} last={last_msg[:60]}"
                        else:
                            passed = False
                            fail_reason = f"unknown gold action {expected}"

            by_action_total[expected] += 1
            by_lang_total[lang] += 1
            if passed:
                by_action_pass[expected] += 1
                by_lang_pass[lang] += 1
            else:
                failures.append(f"[{cid_label}] {expected} ({lang}): {fail_reason}")
    finally:
        async with factory() as s:
            for cid in created_convs:
                c = (await s.execute(select(Conversation).where(Conversation.id == cid))).scalar_one_or_none()
                if c is not None:
                    await s.delete(c)
            for awb in created_awbs:
                for op in (await s.execute(select(TMSOperation).where(TMSOperation.awb == awb))).scalars().all():
                    await s.delete(op)
                sh = (await s.execute(select(Shipment).where(Shipment.awb == awb))).scalar_one_or_none()
                if sh is not None:
                    await s.delete(sh)
            await s.commit()
        await engine.dispose()

    total = sum(by_action_total.values())
    passed_total = sum(by_action_pass.values())
    mode = f"Gemini ({settings.gemini_model})" if nlu.gemini_enabled else "Deterministic fallback (GEMINI_API_KEY not set)"
    print(f"=== 300-Conversation Evaluation Report ===")
    print(f"NLU Mode: {mode}")
    print(f"Overall: {passed_total}/{total} ({passed_total/total*100:.2f}%)")
    print(f"Guardrail violations: {guardrail_violations}")
    print("\nBy action:")
    for act in sorted(by_action_total):
        p = by_action_pass[act]
        t = by_action_total[act]
        print(f"  {act:16s}: {p:3d}/{t:3d} ({p/t*100:.1f}%)")
    print("\nBy language:")
    for lg in sorted(by_lang_total):
        p = by_lang_pass[lg]
        t = by_lang_total[lg]
        print(f"  {lg:10s}: {p:3d}/{t:3d} ({p/t*100:.1f}%)")
    if failures:
        print(f"\nFailures ({len(failures)}):")
        for msg in failures[:30]:
            print(" ", msg)
        if len(failures) > 30:
            print(f"  ... and {len(failures) - 30} more")


if __name__ == "__main__":
    asyncio.run(evaluate_all())
