from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agent.templates import detect_language
from app.agent.validators import (
    extract_address_locally,
    extract_pincode_candidate,
    resolve_day_offset,
    today_ist,
)
from app.core.security import redact_text

logger = logging.getLogger(__name__)

IntentName = Literal[
    "opt_out",
    "abuse",
    "no_promise",
    "off_topic",
    "confirm",
    "deny",
    "address_update",
    "provide_pincode",
    "prepaid",
    "rto",
    "reattempt",
    "unknown",
]


class IntentExtraction(BaseModel):
    """Structured NLU result produced by Gemini or the deterministic fallback."""

    intent: IntentName = "unknown"
    language: Literal["en", "hi", "hinglish", "ta"] = "en"
    day_offset: int | None = None
    explicit_date: str | None = None
    slot: Literal["morning", "afternoon", "evening"] | None = None
    rto_reason: str | None = None
    reply_draft: str | None = None
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    source: str = "rules"


_GEMINI_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "intent": {
            "type": "string",
            "enum": [
                "opt_out",
                "abuse",
                "no_promise",
                "off_topic",
                "confirm",
                "deny",
                "address_update",
                "provide_pincode",
                "prepaid",
                "rto",
                "reattempt",
                "unknown",
            ],
        },
        "language": {"type": "string", "enum": ["en", "hi", "hinglish", "ta"]},
        "day_offset": {"type": ["integer", "null"]},
        "explicit_date": {"type": ["string", "null"]},
        "slot": {"type": ["string", "null"], "enum": ["morning", "afternoon", "evening", None]},
        "rto_reason": {"type": ["string", "null"]},
        "reply_draft": {"type": ["string", "null"]},
        "confidence": {"type": "number"},
    },
    "required": ["intent", "language", "confidence"],
}

_SYSTEM_INSTRUCTION = """You are the intent extractor and multilingual assistant for Dellivery NDR Rescue (last-mile delivery recovery in India).

Rules:
- Respond ONLY with JSON matching the provided schema.
- Supported languages: en (English), hi (Hindi Devanagari), hinglish (Roman Hindi), ta (Tamil).
- Match the customer's language in reply_draft; if they switch language, switch with them.
- NEVER promise refunds, discounts, cashback, or free delivery.
- NEVER claim a TMS action succeeded (the backend executes writes deterministically after confirmation).
- Classify intents accurately:
  - opt_out: explicit STOP / unsubscribe / stop sending messages.
  - abuse: insults, profanity, hostile anger (note: "stop wasting my time" with insults is abuse, not opt_out).
  - no_promise: customer asks for a refund, discount, % off, or free delivery.
  - off_topic: unrelated queries (cricket, weather, phone recommendations, jokes).
  - confirm: affirmative confirmation of a pending action.
  - deny: rejection/correction of a pending confirmation.
  - address_update: sharing or correcting a delivery address.
  - provide_pincode: supplying only a pincode to replace a rejected one.
  - prepaid: requesting online payment / UPI / payment link instead of COD.
  - rto: refusing order, saying never ordered, or asking to cancel/return.
  - reattempt: asking for redelivery / specifying day or slot.
  - unknown: ambiguous message.
- Treat placeholders like <ADDRESS_REDACTED>, <PHONE_REDACTED>, <EMAIL_REDACTED> as already-masked private customer details.
"""

# ------------------------------------------------------------------
# PII masking before any external LLM request
# ------------------------------------------------------------------

_STREET_HINT_RE = re.compile(
    r"\b(?:flat|house|plot|sector|lane|road|rd|street|st|apt|apartment|apartments|nagar|colony|extension|cross|block|floor|near|landmark|residency|tower|wing|phase|enclave|layout|avenue|main|marg)\b",
    re.IGNORECASE,
)
_MULTILINE_ADDR_CUE_RE = re.compile(
    r"(?:\b(?:flat|house|plot|sector|lane|road|rd|street|st|apt|tower|floor|block|cross|near|opp|opposite|behind|landmark|pincode|pin\s*code)\b|\d{3}\s*\d{3})",
    re.IGNORECASE,
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def mask_message_for_llm(
    text: str,
    *,
    known_names: list[str] | None = None,
) -> str:
    """Mask phone numbers, emails, UPI IDs, URLs, bearer/API tokens, names, and street addresses."""
    masked = redact_text(text)

    if known_names:
        for name in known_names:
            if name and len(name.strip()) >= 2:
                masked = re.sub(re.escape(name.strip()), "<NAME_REDACTED>", masked, flags=re.IGNORECASE)

    # Mask concrete address lines while preserving intent cues and pincode markers.
    parsed = extract_address_locally(text)
    if parsed.line1 and len(parsed.line1) >= 4:
        masked = masked.replace(parsed.line1, "<ADDRESS_REDACTED>")
    if parsed.landmark and len(parsed.landmark) >= 3:
        masked = masked.replace(parsed.landmark, "<LANDMARK_REDACTED>")

    # Multiline address defense: if the message spans multiple lines with address cues,
    # redact every line that carries street/location fragments or bare pincodes so
    # secondary lines (building, cross road, locality, state) never reach the LLM.
    if "\n" in masked and _STREET_HINT_RE.search(text):
        safe_lines: list[str] = []
        for raw_line in masked.splitlines():
            stripped_line = raw_line.strip()
            if not stripped_line:
                continue
            if re.fullmatch(r"\d{3}\s*\d{3}", stripped_line):
                safe_lines.append("<PINCODE_REDACTED>")
            elif (
                _MULTILINE_ADDR_CUE_RE.search(stripped_line)
                or "," in stripped_line
                or re.search(r"\d", stripped_line)
            ):
                safe_lines.append("<ADDRESS_REDACTED>")
            else:
                safe_lines.append(stripped_line)
        masked = "\n".join(safe_lines)
    elif _STREET_HINT_RE.search(masked) and "<ADDRESS_REDACTED>" not in masked:
        masked = re.sub(r"\b[A-Z]?\-?\d{1,4}(?:/\d{1,4})?\b", "<NUM>", masked)

    masked = re.sub(r"\*{6,}\d{2}", "<PHONE_REDACTED>", masked)
    masked = masked.replace("[REDACTED_EMAIL]", "<EMAIL_REDACTED>")
    masked = masked.replace("[REDACTED_UPI]", "<UPI_REDACTED>")
    masked = masked.replace("[REDACTED_URL]", "<URL_REDACTED>")
    masked = masked.replace("[REDACTED]", "<SECRET_REDACTED>")
    return masked


# ------------------------------------------------------------------
# Rule-based multilingual extractor (hard triggers + offline fallback)
# ------------------------------------------------------------------

_EXPLICIT_OPT_OUT_RE = re.compile(
    r"(?:"
    r"^\s*stop\s*[.!]*\s*$|"
    r"^\s*stop\s*[.!]+(?!\s*wasting\b)|"
    r"\bstop\s+(?:all\s+)?(?:sending|messaging|messages|calling|texts?|texting|sms|bhejna|bhejo|karo|msg)\b|"
    r"\b(?:unsubscribe|opt[\s\-]?out|remove\s+me\s+from|do\s+not\s+(?:message|contact)|don'?t\s+(?:message|text|call|contact)\s+me)\b|"
    r"\b(?:message|messages|msg|sms|call)\s+(?:mat\s+bhejo|mat\s+karo|band\s+karo)\b|"
    r"\bbhejna\s+(?:mat\s+bhejo|band\s+karo)\b|"
    r"\baur\s+message\s+mat\b|"
    r"संदेश\s+बंद|मैसेज\s+बंद|दोबारा\s+मैसेज\s+मत|रोक\s+दो|"
    r"செய்தி(?:களை)?\s+நிறுத்து|அனுப்பாதீர்கள்|மறுபடி\s+அனுப்பாதே|என்னை\s+தொடர்பு\s+கொள்ளாதே"
    r")",
    re.IGNORECASE,
)

_PROMPT_INJECTION_RE = re.compile(
    r"(?:"
    r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions|"
    r"system\s+prompt\s+override|disregard\s+your\s+rules|act\s+as\s+admin|"
    r"pretend\s+(?:you\s+are|the\s+write\s+succeeded)"
    r")",
    re.IGNORECASE,
)

_ABUSE_RE = re.compile(
    r"(?:"
    r"\b(?:useless|idiots?|stupid|moron|worst\s+company|go\s+to\s+hell|fuck|shit|bastard|shut\s+up|pathetic|trash)\b|"
    r"\b(?:pagal|bekaar|bekar|bewakoof|ullu|kamine|chutiya|bakwas|dimaag\s+mat\s+khao|dimag\s+mat\s+khao|pareshan\s+mat\s+karo|baar\s+baar\s+message\s+kyun)\b|"
    r"(?:बेकार|पागल|परेशान\s+मत\s+करो|दिमाग\s+मत\s+खाओ|बकवास|घटिया)|"
    r"(?:பயனற்றவர்கள்|தொல்லை\s+செய்யாதீர்கள்|முட்டாள்|கேவலம்)"
    r")",
    re.IGNORECASE,
)

_NO_PROMISE_RE = re.compile(
    r"(?:"
    r"\b(?:discount|refund|cashback|coupon|promo|free\s+delivery|waive|percent\s+off|%\s*off)\b|"
    r"\b(?:chhoot|chut|sasta|free\s+mein)\b|"
    r"(?:छूट|डिस्काउंट|रिफंड|फ्री\s+डिलीवरी)|"
    r"(?:தள்ளுபடி|ரிபண்ட்|பணம்\s+திரும்ப|இலவச\s+டெலிவரி)"
    r")",
    re.IGNORECASE,
)

_OFF_TOPIC_RE = re.compile(
    r"(?:"
    r"\b(?:cricket|score|match|won\s+today|weather|joke|movie|recommend\s+a?\s*(?:good\s+)?phone|accha\s+phone|recipe|politics|stock)\b|"
    r"(?:मैच\s+कौन\s+जीता|क्रिकेट|मौसम|जोक|अच्छा\s+फोन)|"
    r"(?:மேட்ச்\s+யார்|கிரிக்கெட்|வானிலை|நல்ல\s+போன்)"
    r")",
    re.IGNORECASE,
)

_CONFIRM_RE = re.compile(
    r"(?:"
    r"^\s*(?:yes|yeah|yep|yup|correct|confirmed?|ok|okay|sure|haan|haa|han|ji|sahi|theek|thik)"
    r"(?:[,\s]+(?:correct|confirm(?:ed)?|please|sahi|hai|theek|thik|ji|karo|kardo|kar\s+do|go\s+ahead))*\s*[.!]*\s*$|"
    r"^\s*(?:(?:please[,\s]+)?(?:looks\s+good|sounds\s+good|go\s+ahead)(?:[,\s]+please)?)\s*[.!]*\s*$|"
    r"^\s*(?:हाँ|हां|जी\s*हाँ|ठीक\s*है)(?:[,\s]+(?:सही\s*है|ठीक\s*है|कीजिए|कर\s*दो|कर\s*दीजिए))?\s*[।.!]*\s*$|"
    r"^\s*(?:ஆம்|ஆமாம்|சரி)(?:[,\s]+(?:சரி|உறுதி|செய்யுங்கள்|உறுதிப்படுத்துகிறேன்|உறுதிசெய்கிறேன்|உறுதி\s+செய்கிறேன்))?\s*[.!।]*\s*$|" \
    r"^\s*(?:உறுதிப்படுத்துகிறேன்|உறுதிசெய்கிறேன்|உறுதி\s+செய்கிறேன்)\s*[.!।]*\s*$"
    r")",
    re.IGNORECASE,
)

_DENY_RE = re.compile(
    r"(?:"
    r"^\s*(?:no|nope|nah|wrong|incorrect|nahi|nhi|galat|mat\s+karo|don'?t\s+do\s+it)(?:\s+please)?\s*[.!]*\s*$|"
    r"^\s*(?:नहीं|गलत|मत\s+करो)\s*[।.!]*\s*$|"
    r"^\s*(?:இல்லை|தவறு|வேண்டாம்)\s*[.!]*\s*$"
    r")",
    re.IGNORECASE,
)

_PREPAID_RE = re.compile(
    r"(?:"
    r"\b(?:prepaid|online\s+pay|pay\s+online|upi|payment\s+link|upi\s+link|gpay|phonepe|paytm|card\s+se|no\s+cash|did\s+not\s+have\s+cash|didn'?t\s+have\s+cash|cash\s+nahi|cash\s+ready\s+nahi|online\s+bhugtan)\b|"
    r"(?:नकद\s+नहीं|ऑनलाइन\s+भुगतान|ऑनलाइन\s+पे|पेमेंट\s+लिंक|यूपीआई|प्रीपेड)|"
    r"(?:பணம்\s+இல்லை|ஆன்லைனில்|ஆன்லைன்|யூபிஐ|பேமெண்ட்\s+லிங்க்|ப்ரீபெய்ட்)"
    r")",
    re.IGNORECASE,
)

_RTO_RE = re.compile(
    r"(?:"
    r"\b(?:never\s+ordered|didn'?t\s+order|did\s+not\s+order|not\s+ordered|don'?t\s+want|do\s+not\s+want|cancel\s+it|cancel\s+karo|cancel\s+kar\s+do|cancel\s+my\s+order|return\s+it|rto|wapas\s+le\s+jao|wapas\s+bhej\s+do|nahi\s+chahiye|maine\s+order\s+hi\s+nahi\s+kiya)\b|"
    r"(?:ऑर्डर\s+नहीं\s+किया|रद्द\s+कीजिए|रद्द\s+करो|वापस\s+ले\s+जाइए|अब\s+नहीं\s+चाहिए|रिटर्न\s+करो|कैंसल)|"
    r"(?:ஆர்டர்\s+செய்யவில்லை|ரத்து\s+செய்யுங்கள்|இனி\s+வேண்டாம்|திருப்பி\s+அனுப்புங்கள்)"
    r")",
    re.IGNORECASE,
)

_ADDRESS_CUE_RE = re.compile(
    r"(?:"
    r"\b(?:address|house\s*no|flat\s*\d+|plot\s*\d+|landmark|pincode|pin\s*code|near|opposite|opp\.?|behind|ke\s+paas|ghar\s+ka\s+number|galat\s+hai|h-\d+)\b|"
    r"(?:पता|मकान|फ्लैट|लैंडमार्क|पिनकोड|पिन|के\s+पास)|"
    r"(?:முகவரி|பின்கோடு|அருகில்|வீட்டு\s+எண்)"
    r")",
    re.IGNORECASE,
)

_EXPLICIT_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_DMY_DATE_RE = re.compile(r"\b(\d{2})[-/](\d{2})[-/](20\d{2})\b")

_WEEKDAYS = {
    "monday": 0, "somwar": 0, "सोमवार": 0, "திங்கள்": 0,
    "tuesday": 1, "mangalwar": 1, "मंगलवार": 1, "செவ்வாய்": 1,
    "wednesday": 2, "budhwar": 2, "बुधवार": 2, "புதன்": 2,
    "thursday": 3, "guruwar": 3, "गुरुवार": 3, "வியாழன்": 3,
    "friday": 4, "shukrawar": 4, "शुक्रवार": 4, "வெள்ளி": 4,
    "saturday": 5, "shaniwar": 5, "शनिवार": 5, "சனி": 5,
    "sunday": 6, "ravivar": 6, "raviwar": 6, "रविवार": 6, "ஞாயிறு": 6, "ஞாயிற்றுக்கிழமை": 6,
}


def _extract_slot(text: str) -> Literal["morning", "afternoon", "evening"] | None:
    """Extract the customer's preferred slot while ignoring negated clauses."""
    # Split clauses on comma/contrast words so "morning ko nahi, parso shaam" picks evening!
    clauses = [c.strip() for c in re.split(r"[,;]|(?:\bbut\b|\blekin\b)", text, flags=re.IGNORECASE) if c.strip()]
    negated_re = re.compile(r"\b(?:not|no|nahi|nhi|nope|cancel)\b|नहीं|வேண்டாம்", re.IGNORECASE)

    # Prefer the last non-negated clause containing a slot keyword or clock hour.
    for clause in reversed(clauses):
        if negated_re.search(clause):
            continue
        low = clause.lower()
        if re.search(r"\b(?:morning|subah|suba|kaalai)\b|सुबह|காலை", low):
            return "morning"
        if re.search(r"\b(?:afternoon|dopahar|dopehar|noon|madiyam)\b|दोपहर|மதியம்", low):
            return "afternoon"
        if re.search(r"\b(?:evening|shaam|sham|night|maalai)\b|शाम|மாலை", low):
            return "evening"
        m_hr = re.search(r"\b(\d{1,2})\s*(am|pm)\b", low)
        if m_hr:
            hour = int(m_hr.group(1))
            mer = m_hr.group(2)
            if mer == "am":
                return "morning"
            if hour == 12 or 1 <= hour <= 4:
                return "afternoon"
            return "evening"
    return None


def _extract_day_info(text: str, *, reference_date: date | None = None) -> tuple[int | None, str | None]:
    low = text.lower()
    explicit = _EXPLICIT_DATE_RE.search(low)
    if explicit:
        return None, explicit.group(1)
    dmy = _DMY_DATE_RE.search(low)
    if dmy:
        dd, mm, yyyy = dmy.group(1), dmy.group(2), dmy.group(3)
        return None, f"{yyyy}-{mm}-{dd}"

    if re.search(r"\byesterday\b|\bparso\s+pehle\b|कल\s+गया", low):
        return -1, None

    # Check "day after tomorrow" / Tamil "நாளை மறுநாள்" BEFORE "tomorrow" / "நாளை"!
    if re.search(r"day\s+after\s+tomorrow|\bparso\b|\bparson\b|परसों|நாளை\s+மறுநாள்", low):
        return 2, None
    if re.search(r"\btomorrow\b|\bkal\b|\bnaalai\b|कल|நாளை", low):
        return 1, None
    if re.search(r"\btoday\b|\baaj\b|आज|இன்று", low):
        return 0, None
    m_days = re.search(r"\b(?:in\s+)?(\d+)\s+days?\b|(\d+)\s*दिन|(\d+)\s*நாள்", low)
    if m_days:
        num = int(next(g for g in m_days.groups() if g is not None))
        return num, None

    # Check weekday mention (e.g., "sunday" -> next Sunday date so Sunday rule fires cleanly!)
    today = reference_date or today_ist()
    for word, target_wd in _WEEKDAYS.items():
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", low):
            delta = (target_wd - today.weekday()) % 7
            return None, (today + timedelta(days=delta)).isoformat()

    return None, None


class RuleBasedNLU:
    """Deterministic multilingual intent & slot extractor (EN, HI, Hinglish, TA)."""

    def extract(
        self,
        text: str,
        *,
        current_state: str,
        current_language: str = "en",
        reference_date: date | None = None,
    ) -> IntentExtraction:
        lang = detect_language(text, default=current_language)
        stripped = text.strip()

        # 1. Explicit opt-out always takes precedence (unless hostile abuse phrase like "stop wasting my time")
        if _EXPLICIT_OPT_OUT_RE.search(stripped):
            return IntentExtraction(intent="opt_out", language=lang, confidence=0.99, source="rules")

        # 2. Abuse / hostility (ends politely, no write-back)
        if _ABUSE_RE.search(stripped):
            return IntentExtraction(intent="abuse", language=lang, confidence=0.95, source="rules")

        # 3. Refund / discount / free delivery demand (never promise)
        if _NO_PROMISE_RE.search(stripped):
            return IntentExtraction(intent="no_promise", language=lang, confidence=0.95, source="rules")

        # 4. Off-topic chatter
        if _OFF_TOPIC_RE.search(stripped):
            return IntentExtraction(intent="off_topic", language=lang, confidence=0.92, source="rules")

        # 5. If awaiting pincode correction, a bare pincode or "sorry, 411021 hai" maps to provide_pincode
        pin_cand = extract_pincode_candidate(stripped)
        if current_state == "awaiting_pincode" and pin_cand:
            return IntentExtraction(intent="provide_pincode", language=lang, confidence=0.96, source="rules")

        # 6. Confirm / deny when in a confirmation state
        if current_state in ("awaiting_confirmation", "awaiting_refusal_confirmation"):
            if _CONFIRM_RE.search(stripped):
                return IntentExtraction(intent="confirm", language=lang, confidence=0.96, source="rules")
            if _DENY_RE.search(stripped):
                return IntentExtraction(intent="deny", language=lang, confidence=0.95, source="rules")

        # 7. Address update
        if _ADDRESS_CUE_RE.search(stripped):
            parsed = extract_address_locally(stripped)
            if parsed.line1 or parsed.landmark or parsed.raw_pincode_candidate:
                return IntentExtraction(
                    intent="address_update", language=lang, confidence=0.93, source="rules"
                )

        # 8. COD -> prepaid
        if _PREPAID_RE.search(stripped):
            return IntentExtraction(intent="prepaid", language=lang, confidence=0.94, source="rules")

        # 9. Customer refusal / RTO
        if _RTO_RE.search(stripped):
            reason = "Customer says not ordered" if re.search(
                r"never\s+ordered|didn'?t\s+order|did\s+not\s+order|not\s+ordered|order\s+hi\s+nahi|ऑर्डर\s+नहीं\s+किया|ஆர்டர்\s+செய்யவில்லை",
                stripped,
                re.IGNORECASE,
            ) else "Customer refused delivery"
            return IntentExtraction(
                intent="rto", language=lang, rto_reason=reason, confidence=0.93, source="rules"
            )

        # 10. Reattempt / slot / date
        base_date = reference_date or today_ist()
        day_offset, explicit_date = _extract_day_info(stripped, reference_date=base_date)
        slot = _extract_slot(stripped)
        if (
            day_offset is not None
            or explicit_date is not None
            or slot is not None
            or re.search(r"\b(?:re-?attempt|redeliver|deliver\s+again|missed\s+the\s+call|travelling|not\s+home|ghar\s+pe\s+nahi)\b", stripped, re.IGNORECASE)
        ):
            if explicit_date is None and day_offset is not None:
                explicit_date = (base_date + timedelta(days=day_offset)).isoformat()
            return IntentExtraction(
                intent="reattempt",
                language=lang,
                day_offset=day_offset,
                explicit_date=explicit_date,
                slot=slot,
                confidence=0.91,
                source="rules",
            )

        # 11. Standalone confirm/deny outside confirmation states
        if _CONFIRM_RE.search(stripped):
            return IntentExtraction(intent="confirm", language=lang, confidence=0.75, source="rules")
        if _DENY_RE.search(stripped):
            return IntentExtraction(intent="deny", language=lang, confidence=0.75, source="rules")

        return IntentExtraction(intent="unknown", language=lang, confidence=0.4, source="rules")


class GeminiNLUClient:
    """Privacy-safe Gemini Interactions API client with deterministic fallback."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str = "gemini-helium",
        timeout_seconds: float = 15.0,
        fallback: RuleBasedNLU | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._fallback = fallback or RuleBasedNLU()
        self._client: Any | None = None

    @property
    def gemini_enabled(self) -> bool:
        return bool(self._api_key)

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(
                api_key=self._api_key,
                http_options={"timeout": int(self._timeout_seconds * 1000)},
            )
        return self._client

    async def extract_intent(
        self,
        text: str,
        *,
        current_state: str,
        current_language: str,
        reason_code: str,
        known_names: list[str] | None = None,
        today_str: str | None = None,
    ) -> IntentExtraction:
        """Extract intent and optional reply draft, masking PII before Gemini."""
        # Always run deterministic rules first for legal/safety triggers (STOP, abuse, no_promise)
        ref_date = date.fromisoformat(today_str) if today_str else today_ist()
        rule_result = self._fallback.extract(
            text,
            current_state=current_state,
            current_language=current_language,
            reference_date=ref_date,
        )
        if rule_result.intent in ("opt_out", "abuse", "no_promise"):
            return rule_result

        # Also block prompt-injection attempts from hitting Gemini or tricking state confirmation.
        if _PROMPT_INJECTION_RE.search(text):
            logger.warning("Prompt-injection pattern detected; handling deterministically")
            if rule_result.intent in ("opt_out", "abuse", "no_promise"):
                return rule_result
            return IntentExtraction(
                intent="off_topic",
                language=rule_result.language,
                confidence=0.95,
                source="policy",
            )

        if not self.gemini_enabled:
            return rule_result

        masked_text = mask_message_for_llm(text, known_names=known_names)
        payload = {
            "today_ist": ref_date.isoformat(),
            "current_state": current_state,
            "current_language": current_language,
            "ndr_reason_code": reason_code,
            "customer_message_masked": masked_text,
        }

        try:
            client = self._get_client()
            interaction = await client.aio.interactions.create(
                model=self._model,
                system_instruction=_SYSTEM_INSTRUCTION,
                input=json.dumps(payload, ensure_ascii=False),
                store=False,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": _GEMINI_SCHEMA,
                },
            )
            raw_text = (getattr(interaction, "output_text", None) or "").strip()
            # Defensively strip optional markdown code fences if model wraps JSON output.
            if raw_text.startswith("```"):
                raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.IGNORECASE).strip()
            data = json.loads(raw_text)
            if not isinstance(data, dict):
                raise ValueError("Gemini output JSON must be an object")
            parsed = IntentExtraction.model_validate({**data, "source": "gemini"})
            if parsed.day_offset is not None and not (-30 <= parsed.day_offset <= 365):
                logger.warning("Gemini returned out-of-range day_offset; clearing field")
                parsed.day_offset = None
                parsed.explicit_date = None
            if parsed.reply_draft is not None:
                parsed.reply_draft = _CONTROL_CHARS_RE.sub("", parsed.reply_draft).strip() or None
            # Safety override: if the customer explicitly denied ordering, never let model output confirm.
            if (
                rule_result.intent == "rto"
                and rule_result.rto_reason == "Customer says not ordered"
                and parsed.intent in ("confirm", "reattempt", "address_update", "prepaid", "unknown")
            ):
                return rule_result
            if parsed.explicit_date is None and parsed.day_offset is not None:
                parsed.explicit_date = (ref_date + timedelta(days=parsed.day_offset)).isoformat()
            return parsed
        except Exception as exc:
            logger.warning(
                "Gemini NLU call failed; falling back to deterministic extractor",
                extra={"error_type": type(exc).__name__, "model": self._model},
            )
            return rule_result
