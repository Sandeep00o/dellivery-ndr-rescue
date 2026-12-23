from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from app.agent.guardrails import enforce_outbound_guardrails, is_safe_agent_message
from app.agent.llm import GeminiNLUClient, RuleBasedNLU, mask_message_for_llm
from app.agent.states import validate_transition
from app.agent.templates import detect_language
from app.agent.validators import (
    extract_address_locally,
    is_valid_pincode_syntax,
    valid_reattempt_dates,
    validate_reattempt_date,
    validate_slot,
)
from app.db.models.conversation import ConversationState

IST = ZoneInfo("Asia/Kolkata")


def test_reattempt_date_validation_ist_and_no_sundays() -> None:
    # 2026-12-23 is Wednesday; +3 is Saturday 2026-12-26; +4 is Sunday 2026-12-27.
    wed = datetime(2026, 12, 23, 12, 0, tzinfo=IST)
    assert validate_reattempt_date("2026-12-23", now=wed).valid is True
    assert validate_reattempt_date("2026-12-26", now=wed).valid is True
    assert validate_reattempt_date("2026-12-22", now=wed).reason == "out_of_range"
    assert validate_reattempt_date("2026-12-27", now=wed).reason == "out_of_range"
    assert validate_reattempt_date("not-a-date", now=wed).reason == "invalid_format"

    # 2026-12-25 is Friday; +2 is Sunday 2026-12-27 (MUST BE REJECTED).
    fri = datetime(2026, 12, 25, 10, 0, tzinfo=IST)
    sun_res = validate_reattempt_date("2026-12-27", now=fri)
    assert sun_res.valid is False
    assert sun_res.reason == "sunday"
    assert all(d.weekday() != 6 for d in valid_reattempt_dates(fri))
    assert len(valid_reattempt_dates(fri)) == 3  # Fri, Sat, Mon


def test_slot_and_pincode_validators() -> None:
    assert validate_slot("Morning") == "morning"
    assert validate_slot(" afternoon ") == "afternoon"
    assert validate_slot("EVENING") == "evening"
    assert validate_slot("midnight") is None

    assert is_valid_pincode_syntax("560038") is True
    assert is_valid_pincode_syntax("41102") is False
    assert is_valid_pincode_syntax("56003A") is False


def test_local_address_parser_multilingual() -> None:
    p_en = extract_address_locally(
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038"
    )
    assert p_en.line1 == "Flat 302, Shanti Apartments, Sector 21"
    assert p_en.landmark == "SBI ATM"
    assert p_en.pincode == "560038"

    p_hi = extract_address_locally(
        "Address galat hai. Flat 302, Shanti Apartments, Sector 21, Reliance Fresh ke paas, pincode 41102"
    )
    assert p_hi.line1 == "Flat 302, Shanti Apartments, Sector 21"
    assert p_hi.landmark == "Reliance Fresh"
    assert p_hi.pincode is None
    assert p_hi.raw_pincode_candidate == "41102"

    p_ta = extract_address_locally(
        "முகவரி தவறு. Flat 302, Shanti Apartments, Sector 21, Reliance Fresh அருகில், பின்கோடு 600020"
    )
    assert p_ta.line1 == "Flat 302, Shanti Apartments, Sector 21"
    assert p_ta.landmark == "Reliance Fresh"
    assert p_ta.pincode == "600020"

    p_hi_danda = extract_address_locally(
        "पता गलत है। Plot 9, Lane 4, Shivaji Colony, Reliance Fresh के पास, पिनकोड 110016"
    )
    assert p_hi_danda.line1 == "Plot 9, Lane 4, Shivaji Colony"
    assert p_hi_danda.landmark == "Reliance Fresh"
    assert p_hi_danda.pincode == "110016"

    p_hi_corr = extract_address_locally("माफ़ कीजिए, 800012 है")
    assert p_hi_corr.line1 is None
    assert p_hi_corr.pincode == "800012"


def test_outbound_guardrails_block_promises_and_premature_success() -> None:
    ok, reason = is_safe_agent_message("We will give you a 10% discount on this order")
    assert ok is False and reason == "forbidden_promise"

    ok2, reason2 = is_safe_agent_message("Your delivery has been scheduled for tomorrow")
    assert ok2 is False and reason2 == "premature_success_claim"

    ok3, _ = is_safe_agent_message(
        "Your delivery has been scheduled for tomorrow", tms_confirmed=True
    )
    assert ok3 is True

    safe, blocked = enforce_outbound_guardrails(
        "We guarantee a refund today!", fallback_text="Cannot promise refund."
    )
    assert blocked is True
    assert safe == "Cannot promise refund."


def test_mask_message_for_llm_hides_pii() -> None:
    raw = (
        "My name is Kavya Sharma, call 9876543210 or email kavya@example.com. "
        "Address: Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038"
    )
    masked = mask_message_for_llm(raw, known_names=["Kavya Sharma"])
    assert "Kavya Sharma" not in masked
    assert "9876543210" not in masked
    assert "kavya@example.com" not in masked
    assert "Flat 302" not in masked
    assert "SBI ATM" not in masked


def test_language_detection_and_illegal_state_transition() -> None:
    assert detect_language("Please deliver tomorrow morning") == "en"
    assert detect_language("kal subah bhej do") == "hinglish"
    assert detect_language("कल सुबह भेज दीजिए") == "hi"
    assert detect_language("நாளை காலை வாருங்கள்") == "ta"

    # Once opted out, cannot transition back to greeting_sent or awaiting_slot
    with pytest.raises(ValueError):
        validate_transition(ConversationState.OPTED_OUT, ConversationState.GREETING_SENT)
    with pytest.raises(ValueError):
        validate_transition(ConversationState.OPTED_OUT, ConversationState.AWAITING_CONFIRMATION)


def test_rule_nlu_distinguishes_stop_vs_abuse_and_no_promise() -> None:
    nlu = RuleBasedNLU()
    assert nlu.extract("STOP", current_state="greeting_sent").intent == "opt_out"
    assert nlu.extract("stop bhejna band karo", current_state="greeting_sent").intent == "opt_out"
    assert (
        nlu.extract(
            "You people are useless idiots, stop wasting my time",
            current_state="greeting_sent",
        ).intent
        == "abuse"
    )
    assert nlu.extract("Pehle refund do phir lunga", current_state="greeting_sent").intent == "no_promise"
    assert nlu.extract("Give me 20% discount", current_state="greeting_sent").intent == "no_promise"


async def test_gemini_nlu_masks_pii_and_falls_back_on_error() -> None:
    captured_inputs: list[str] = []

    async def fake_create(**kwargs):
        captured_inputs.append(kwargs["input"])
        assert kwargs["store"] is False
        return SimpleNamespace(
            output_text=json.dumps(
                {
                    "intent": "reattempt",
                    "language": "en",
                    "day_offset": 1,
                    "explicit_date": None,
                    "slot": "morning",
                    "rto_reason": None,
                    "reply_draft": None,
                    "confidence": 0.92,
                }
            )
        )

    client = GeminiNLUClient(api_key="fake-gemini-key", model="gemini-helium")
    client._client = SimpleNamespace(aio=SimpleNamespace(interactions=SimpleNamespace(create=fake_create)))

    res = await client.extract_intent(
        "Call 9876543210 tomorrow morning please, Flat 12 MG Road near Metro, pincode 560001",
        current_state="greeting_sent",
        current_language="en",
        reason_code="CUSTOMER_NOT_REACHABLE",
        known_names=["Ravi Kumar"],
    )
    assert res.source == "gemini"
    assert res.intent == "reattempt"
    assert res.slot == "morning"
    assert "9876543210" not in captured_inputs[0]
    assert "Flat 12 MG Road" not in captured_inputs[0]

    # On Gemini failure, falls back cleanly to deterministic RuleBasedNLU
    failing_create = AsyncMock(side_effect=RuntimeError("gemini timeout"))
    client._client = SimpleNamespace(
        aio=SimpleNamespace(interactions=SimpleNamespace(create=failing_create))
    )
    fallback_res = await client.extract_intent(
        "Deliver tomorrow evening",
        current_state="greeting_sent",
        current_language="en",
        reason_code="CUSTOMER_NOT_REACHABLE",
    )
    assert fallback_res.source == "rules"
    assert fallback_res.intent == "reattempt"
    assert fallback_res.slot == "evening"
