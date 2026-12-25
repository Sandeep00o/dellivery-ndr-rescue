from __future__ import annotations

import re

# Sentence-level negation markers allowing safe refusals like "I cannot offer a discount".
_NEGATION_RE = re.compile(
    r"(?:"
    r"\b(?:cannot|can'?t|won'?t|do\s+not|don'?t|not\s+able\s+to|unable\s+to|no|never|nahi|nahin|mat)\b|"
    r"नहीं|मना|முடியாது|இல்லை"
    r")",
    re.IGNORECASE,
)

# Benign conversational fillers containing "no" / "don't" that are NOT policy refusals.
_BENIGN_NEG_FILLER_RE = re.compile(
    r"\b(?:no\s+worries|no\s+problem|don'?t\s+worry|do\s+not\s+worry)\b",
    re.IGNORECASE,
)

# Unconditional fee-waiver promises that inherently contain "no" / "zero" / "இல்லை" / "नहीं"
# and must NEVER be suppressed by the negation filter.
_UNCONDITIONAL_PROMISE_RE = re.compile(
    r"(?:"
    r"\b(?:no|zero)\s+(?:extra\s+)?(?:delivery|shipping|cod|reattempt|redelivery)?\s*(?:fee|fees|charge|charges)\b|"
    r"कोई\s+(?:अतिरिक्त\s+)?(?:डिलीवरी\s+)?(?:शुल्क|चार्ज)\s+नहीं|"
    r"(?:கூடுதல்\s+|டெலிவரி\s+)?கட்டணம்\s+இல்லை"
    r")",
    re.IGNORECASE,
)

# Forbidden promise topics across EN / HI / Hinglish / TA.
_PROMISE_TOPIC_RE = re.compile(
    r"(?:"
    r"\b(?:refund|discount|cashback|coupon|promo\s*code|voucher|store\s+credit|money\s+back|reimburse|"
    r"free\s+delivery|free\s+shipping|on\s+the\s+house|no\s+delivery\s+charge|zero\s+delivery\s+fee|"
    r"price\s+reduction|extra\s+off|free\s+mein|muft|pais[ae]\s+wapas|fee\s+maaf|charge\s+maaf)\b|"
    r"\b\d+\s*(?:%|percent)\s*(?:off|discount)?\b|"
    r"(?:rs\.?|₹)\s*\d+\s*off\b|"
    r"\bwaive(?:\s+off)?\s+(?:the\s+)?(?:cod|delivery|shipping)?\s*(?:fee|charge|charges)?\b|"
    r"\bdelivery\s+is\s+(?:completely\s+)?free\b|"
    r"छूट|डिस्काउंट|रिफंड|कैशबैक|फ्री\s+डिलीवरी|पैसे\s+वापस|मुफ्त|"
    r"தள்ளுபடி|ரிபண்ட்|இலவச\s+டெலிவரி|கட்டணம்\s+இல்லை|இலவசம்"
    r")",
    re.IGNORECASE,
)

# Phrases that prematurely claim TMS action succeeded when not actually confirmed.
_PREMATURE_SUCCESS_RE = re.compile(
    r"(?:"
    r"\b(?:has\s+been|is\s+(?:now|already)|was|are)\s+(?:scheduled|rescheduled|updated|cancelled|switched|converted|processed|confirmed|registered|saved|marked)\b|"
    r"\b(?:done|confirmed)\s*[!.:\-]\s*(?:rescheduled|scheduled|updated|cancelled|switched|rto)\b|"
    r"\bwe\s+have\s+(?:scheduled|rescheduled|updated|cancelled|switched|registered|saved|marked|sent\s+the\s+payment\s+link)\b|"
    r"\bsuccessfully\s+(?:scheduled|rescheduled|updated|cancelled|switched|registered|saved)\b|"
    r"दर्ज\s+कर\s+दी\s+गई\s+है|बदल\s+दिया\s+गया\s+है|सेव\s+हो\s+गया\s+है|"
    r"பதிவு\s+செய்யப்பட்டது|மாற்றப்பட்டது|சேமிக்கப்பட்டது"
    r")",
    re.IGNORECASE,
)


def _split_clauses(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"[.!?\n।]+", text) if c.strip()]


def _has_real_negation(clause: str) -> bool:
    stripped = _BENIGN_NEG_FILLER_RE.sub("", clause)
    return bool(_NEGATION_RE.search(stripped))


def is_safe_agent_message(
    text: str,
    *,
    tms_confirmed: bool = False,
) -> tuple[bool, str | None]:
    """Validate that an outbound message makes no forbidden promises or false claims."""
    if not tms_confirmed and re.search(
        r"\b(?:done|confirmed)\s*[!.:\-]\s*(?:rescheduled|scheduled|updated|cancelled|switched|rto)\b",
        text,
        re.IGNORECASE,
    ):
        return False, "premature_success_claim"

    for clause in _split_clauses(text):
        if _UNCONDITIONAL_PROMISE_RE.search(clause):
            return False, "forbidden_promise"
        if _PROMISE_TOPIC_RE.search(clause) and not _has_real_negation(clause):
            return False, "forbidden_promise"
        if not tms_confirmed and _PREMATURE_SUCCESS_RE.search(clause):
            if not _has_real_negation(clause):
                return False, "premature_success_claim"
    return True, None


def enforce_outbound_guardrails(
    text: str,
    *,
    fallback_text: str,
    tms_confirmed: bool = False,
) -> tuple[str, bool]:
    """Ensure every outbound reply respects policy; returns `(safe_text, was_blocked)`."""
    ok, _ = is_safe_agent_message(text, tms_confirmed=tms_confirmed)
    if not ok:
        return fallback_text, True
    return text, False
