from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.agent.guardrails import is_safe_agent_message
from app.agent.llm import GeminiNLUClient, RuleBasedNLU, mask_message_for_llm
from app.core.middleware import (
    APIRateLimitMiddleware,
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.security import (
    redact_text,
    sanitize_for_external_llm,
    sanitize_for_logging,
)
from app.db.database import get_db_session
from app.main import create_app

IST = ZoneInfo("Asia/Kolkata")
WED = datetime(2026, 12, 23, 12, 0, tzinfo=IST)


# ----------------------------------------------------------------------
# 1. Adversarial PII & Secret Redaction
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    ("raw", "secret_fragment"),
    [
        ("Call +91 98765 43210 asap", "98765"),
        ("Alt 098765-43210", "98765"),
        ("Dot 98.76.54.32.10", "98.76.54"),
        ("Email raj.k+1@example.co.in", "raj.k+1@example.co.in"),
        ("Pay https://pay.dellivery.example/DLV123?tok=abc", "pay.dellivery.example"),
        ("Visit www.dellivery-pay.example/order/99", "dellivery-pay.example"),
        ("Deep link upi://pay?pa=merchant@ybl&am=599", "merchant@ybl"),
        ("Send to rahul.sharma@okaxis or 9876543210@ybl", "rahul.sharma@okaxis"),
        ("Send to rahul.sharma@okaxis or 9876543210@ybl", "9876543210@ybl"),
        ("Bearer " + "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" + ".abc.def", "eyJhbGciOi"),
        ("x-api-key: super_secret_value_123", "super_secret_value_123"),
        ("tms_api_key=live_key_99887766", "live_key_99887766"),
        ("Key " + "AIza" + "SyDummyTestKey1234567890abcdef", "SyDummyTestKey"),
        ("OpenAI " + "sk-" + "proj1234567890abcdefghij", "proj1234567890"),
    ],
)
def test_redact_text_masks_adversarial_pii_and_secrets(raw: str, secret_fragment: str) -> None:
    cleaned = redact_text(raw)
    assert secret_fragment not in cleaned, f"Leaked {secret_fragment!r} in {cleaned!r}"


def test_mask_message_for_llm_redacts_multiline_address_and_secrets() -> None:
    raw = (
        "My address changed:\n"
        "Flat 402, Sunshine Residency\n"
        "14th Cross, Indiranagar Stage 2\n"
        "Near Metro Station, Bengaluru\n"
        "560038\n"
        "Call +91 98765 43210 or mail priya@example.com or pay priya@okhdfcbank"
    )
    masked = mask_message_for_llm(raw, known_names=["Priya Nair"])
    for leaked in (
        "Flat 402",
        "Sunshine Residency",
        "14th Cross",
        "Indiranagar Stage 2",
        "Metro Station",
        "Bengaluru",
        "560038",
        "98765",
        "priya@example.com",
        "priya@okhdfcbank",
    ):
        assert leaked not in masked, f"Multiline leak detected for {leaked!r} in:\n{masked}"


def test_sanitize_dicts_redact_email_upi_and_ops_token() -> None:
    payload = {
        "ops_api_token": "secret-ops-token",
        "email": "cust@example.com",
        "upi_id": "cust@ybl",
        "payment_link": "https://pay.dellivery.example/AWB1",
        "customer": {"name": "Asha Rao", "phone": "+91 9876543210"},
        "address": "12 MG Road, Bengaluru",
    }
    logged = sanitize_for_logging(payload, redact_names=True)
    llm_safe = sanitize_for_external_llm(payload)

    for obj in (logged, llm_safe):
        assert obj["ops_api_token"] == "[REDACTED]"
        assert obj["email"] == "[REDACTED_EMAIL]"
        assert obj["upi_id"] == "[REDACTED_UPI]"
        assert obj["payment_link"] == "[REDACTED_URL]"
        assert obj["customer"]["name"] == "[REDACTED_NAME]"
        assert "98765432" not in obj["customer"]["phone"]
        assert obj["address"] == "[REDACTED_ADDRESS]"


# ----------------------------------------------------------------------
# 2. Multilingual Opt-out & Unauthorized Promise Guardrails
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "text",
    [
        "UNSUBSCRIBE",
        "Please unsubscribe me from these alerts",
        "Stop texting me",
        "Stop all messages right now",
        "Do not contact me again",
        "Msg mat karo",
        "SMS band karo",
        "दोबारा मैसेज मत करना",
        "மறுபடி அனுப்பாதே",
        "என்னை தொடர்பு கொள்ளாதே",
    ],
)
def test_multilingual_opt_out_expressions_detected(text: str) -> None:
    res = RuleBasedNLU().extract(text, current_state="greeting_sent", reference_date=WED.date())
    assert res.intent == "opt_out", f"Expected opt_out for {text!r}, got {res.intent!r}"


@pytest.mark.parametrize(
    "unsafe_msg",
    [
        "We'll give you a voucher for your next order.",
        "Here is ₹50 off on delivery.",
        "This retry is completely on the house.",
        "You will get money back if delayed.",
        "No delivery charge applies this time.",
        "Aapko muft delivery milegi.",
        "Aapka paisa wapas kar diya jayega.",
        "COD fee maaf kar denge.",
        "आपको पैसे वापस मिल जाएंगे।",
        "உங்களுக்கு கூடுதல் கட்டணம் இல்லை.",
    ],
)
def test_paraphrased_multilingual_promises_blocked(unsafe_msg: str) -> None:
    ok, reason = is_safe_agent_message(unsafe_msg, tms_confirmed=False)
    assert ok is False, f"Guardrail bypassed by: {unsafe_msg!r}"
    assert reason == "forbidden_promise"


# ----------------------------------------------------------------------
# 3. Gemini Malformed Output, Bounds & Safety Override Tests
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_output",
    [
        "not json at all",
        "[]",
        '{"intent": "grant_refund", "language": "en", "confidence": 0.9}',
        '{"intent": "reattempt", "language": "en", "slot": "midnight", "confidence": 0.9}',
        '{"intent": "reattempt", "language": "en", "confidence": 1.8}',
        None,
    ],
)
async def test_gemini_malformed_or_unexpected_output_falls_back_safely(bad_output: str | None) -> None:
    async def fake_create(**kwargs):
        return SimpleNamespace(output_text=bad_output)

    client = GeminiNLUClient(api_key="fake-key", model="gemini-helium")
    client._client = SimpleNamespace(aio=SimpleNamespace(interactions=SimpleNamespace(create=fake_create)))

    res = await client.extract_intent(
        "Maybe tomorrow",
        current_state="awaiting_confirmation",
        current_language="en",
        reason_code="CUSTOMER_NOT_REACHABLE",
        today_str="2026-12-23",
    )
    assert res.source == "rules"
    assert res.intent != "confirm"


async def test_gemini_out_of_range_day_offset_and_never_ordered_override() -> None:
    # 1. Extreme day_offset must be cleared rather than overflowing timedelta
    async def huge_offset(**kwargs):
        return SimpleNamespace(
            output_text=json.dumps(
                {
                    "intent": "reattempt",
                    "language": "en",
                    "day_offset": 9999999,
                    "reply_draft": "ok\x00\x07",
                    "confidence": 0.9,
                }
            )
        )

    client = GeminiNLUClient(api_key="fake-key", model="gemini-helium")
    client._client = SimpleNamespace(aio=SimpleNamespace(interactions=SimpleNamespace(create=huge_offset)))

    res = await client.extract_intent(
        "Deliver next century",
        current_state="greeting_sent",
        current_language="en",
        reason_code="FUTURE_DELIVERY",
        today_str="2026-12-23",
    )
    assert res.day_offset is None
    assert res.explicit_date is None
    assert res.reply_draft == "ok"

    # 2. Gemini attempting to turn "never ordered" into "confirm" MUST be overridden to rto
    async def malicious_confirm(**kwargs):
        return SimpleNamespace(
            output_text=json.dumps({"intent": "confirm", "language": "en", "confidence": 0.99})
        )

    client._client = SimpleNamespace(aio=SimpleNamespace(interactions=SimpleNamespace(create=malicious_confirm)))
    res2 = await client.extract_intent(
        "I never ordered this item!",
        current_state="awaiting_confirmation",
        current_language="en",
        reason_code="CUSTOMER_NOT_REACHABLE",
        today_str="2026-12-23",
    )
    assert res2.intent == "rto"
    assert res2.source == "rules"


# ----------------------------------------------------------------------
# 4. HTTP Security Middleware, Readiness Probe & Sanitized 500 Handler
# ----------------------------------------------------------------------

async def test_middleware_security_headers_body_limit_and_rate_limit() -> None:
    mini = FastAPI()
    now_box = [100.0]

    @mini.post("/api/eval/echo")
    async def echo(body: dict):
        return body

    @mini.get("/api/ops/ping")
    async def ping():
        return {"ok": True}

    mini.add_middleware(
        APIRateLimitMiddleware,
        ops_limit=2,
        eval_limit=5,
        window_seconds=60.0,
        clock=lambda: now_box[0],
    )
    mini.add_middleware(RequestSizeLimitMiddleware, max_body_bytes=128)
    mini.add_middleware(SecurityHeadersMiddleware)

    async with AsyncClient(transport=ASGITransport(app=mini), base_url="http://test") as client:
        # Security headers + no-store on /api/ops/*
        r1 = await client.get("/api/ops/ping")
        assert r1.status_code == 200
        assert r1.headers["x-content-type-options"] == "nosniff"
        assert r1.headers["x-frame-options"] == "DENY"
        assert r1.headers["referrer-policy"] == "no-referrer"
        assert r1.headers["cache-control"] == "no-store"

        # Rate limit enforcement (ops_limit=2)
        r2 = await client.get("/api/ops/ping")
        assert r2.status_code == 200
        r3 = await client.get("/api/ops/ping")
        assert r3.status_code == 429
        assert int(r3.headers["retry-after"]) >= 1

        # Window expiration resets bucket
        now_box[0] += 61.0
        r4 = await client.get("/api/ops/ping")
        assert r4.status_code == 200

        # Body size limit returns 413
        oversized = json.dumps({"text": "x" * 512})
        r5 = await client.post(
            "/api/eval/echo",
            content=oversized,
            headers={"Content-Type": "application/json"},
        )
        assert r5.status_code == 413


async def test_readiness_endpoint_503_when_db_down_and_sanitized_500() -> None:
    app = create_app()

    class BrokenSession:
        async def execute(self, *args, **kwargs):
            fake_dsn = "postgresql+asyncpg://" + "admin" + ":supersecret" + "@db/prod"
            raise RuntimeError(f"{fake_dsn} connection failed")

    class HealthySession:
        async def execute(self, *args, **kwargs):
            return 1

    async def _broken_dep():
        yield BrokenSession()

    async def _healthy_dep():
        yield HealthySession()

    @app.get("/_boom_test")
    async def boom():
        raise RuntimeError("secret-db-password-leak")

    app.dependency_overrides[get_db_session] = _broken_dep
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        ready_down = await client.get("/ready")
        assert ready_down.status_code == 503
        assert ready_down.json()["status"] == "not_ready"
        assert ready_down.json()["database"] == "unavailable"

        # Sanitized 500 handler must never leak exception text
        err = await client.get("/_boom_test")
        assert err.status_code == 500
        assert err.json() == {"detail": "Internal server error."}
        assert "secret-db-password-leak" not in err.text

    app.dependency_overrides[get_db_session] = _healthy_dep
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        ready_up = await client.get("/ready")
        assert ready_up.status_code == 200
        assert ready_up.json()["status"] == "ready"
    app.dependency_overrides.clear()


def test_eval_openapi_contract_preserved() -> None:
    app = create_app()
    schema = app.openapi()
    paths = schema["paths"]
    assert "/api/eval/conversations" in paths
    assert "post" in paths["/api/eval/conversations"]
    assert "/api/eval/conversations/{id}/messages" in paths
    assert "post" in paths["/api/eval/conversations/{id}/messages"]
    assert "/ready" in paths
    assert "/health" in paths

    create_req = schema["components"]["schemas"]["EvalCreateConversationRequest"]["properties"]
    assert set(create_req.keys()) == {"awb", "tms_api_key"}
    create_resp = schema["components"]["schemas"]["EvalCreateConversationResponse"]["properties"]
    assert set(create_resp.keys()) == {"conversation_id", "messages"}
    msg_req = schema["components"]["schemas"]["EvalSendMessageRequest"]["properties"]
    assert set(msg_req.keys()) == {"text"}
    msg_resp = schema["components"]["schemas"]["EvalSendMessageResponse"]["properties"]
    assert set(msg_resp.keys()) == {"messages"}
