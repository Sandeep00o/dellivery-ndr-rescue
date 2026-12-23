from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
VALID_SLOTS = frozenset({"morning", "afternoon", "evening"})
_PINCODE_RE = re.compile(r"^\d{6}$")


@dataclass(frozen=True)
class DateValidationResult:
    valid: bool
    date_str: str | None = None
    reason: str | None = None  # "invalid_format" | "out_of_range" | "sunday"


@dataclass(frozen=True)
class ParsedAddress:
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None
    raw_pincode_candidate: str | None = None


def today_ist(now: datetime | None = None) -> date:
    if now is None:
        return datetime.now(tz=IST).date()
    if now.tzinfo is None:
        return now.replace(tzinfo=IST).date()
    return now.astimezone(IST).date()


def valid_reattempt_dates(now: datetime | None = None) -> list[date]:
    """Return all valid non-Sunday delivery dates from today through +3 days (IST)."""
    base = today_ist(now)
    candidates = [base + timedelta(days=offset) for offset in range(0, 4)]
    return [d for d in candidates if d.weekday() != 6]


def resolve_day_offset(day_offset: int, now: datetime | None = None) -> date:
    return today_ist(now) + timedelta(days=day_offset)


def validate_reattempt_date(
    target: date | str,
    *,
    now: datetime | None = None,
) -> DateValidationResult:
    """Validate that reattempt date is today..+3 days (IST) and not a Sunday."""
    if isinstance(target, str):
        try:
            parsed = date.fromisoformat(target.strip())
        except ValueError:
            return DateValidationResult(valid=False, reason="invalid_format")
    else:
        parsed = target

    base = today_ist(now)
    max_date = base + timedelta(days=3)
    if parsed < base or parsed > max_date:
        return DateValidationResult(
            valid=False, date_str=parsed.isoformat(), reason="out_of_range"
        )
    if parsed.weekday() == 6:
        return DateValidationResult(
            valid=False, date_str=parsed.isoformat(), reason="sunday"
        )
    return DateValidationResult(valid=True, date_str=parsed.isoformat())


def validate_slot(slot: str | None) -> str | None:
    if not slot:
        return None
    normalized = slot.strip().lower()
    if normalized in VALID_SLOTS:
        return normalized
    return None


def is_valid_pincode_syntax(pincode: str | None) -> bool:
    if not pincode:
        return False
    return bool(_PINCODE_RE.match(pincode.strip()))


def extract_pincode_candidate(text: str) -> str | None:
    """Extract a pincode candidate (including malformed 4–8 digit or spaced tokens)."""
    cue = re.search(
        r"(?:pincode|pin\s*code|pin|பின்கோடு|पिनकोड|पिन)\s*(?:is|hai|:|\-)?\s*(\d{3}\s+\d{3}|\d{4,8})\b",
        text,
        re.IGNORECASE,
    )
    if cue:
        return re.sub(r"\s+", "", cue.group(1))
    spaced = re.search(r"(?<!\d)(\d{3}\s+\d{3})(?!\d)", text)
    if spaced:
        return re.sub(r"\s+", "", spaced.group(1))
    seven_plus = re.search(r"(?<!\d)(\d{7,8})(?!\d)", text)
    if seven_plus:
        return seven_plus.group(1)
    six = re.search(r"(?<!\d)(\d{6})(?!\d)", text)
    if six:
        return six.group(1)
    five = re.search(r"(?<!\d)(\d{5})(?!\d)", text)
    if five:
        return five.group(1)
    return None


def extract_address_locally(text: str) -> ParsedAddress:
    """Extract line1, landmark, and pincode locally without leaking raw address to LLM."""
    cleaned = text.strip()
    pincode_candidate = extract_pincode_candidate(cleaned)
    pincode = pincode_candidate if is_valid_pincode_syntax(pincode_candidate) else None

    # Strip common leading complaint/intro clauses across EN / Hinglish / HI / TA
    body = re.sub(
        r"^(?:"
        r"the address is wrong[.।]?(?:\s*it is)?|"
        r"address is wrong[.।]?|"
        r"wrong address[.।]?|"
        r"my address is|"
        r"send to|"
        r"house\s*no\.?\s*is\s*missing[.।]?(?:\s*full\s*address\s*[:\-]?)?|"
        r"full\s*address\s*[:\-]|"
        r"address\s*galat\s*hai[.।]?|"
        r"ghar\s*ka\s*number\s*missing\s*tha[.।]?|"
        r"पता\s*गलत\s*है[.।]?|"
        r"मकान\s*नंबर\s*नहीं\s*था[.।]?|"
        r"முகவரி\s*தவறு[.।]?"
        r")\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip(" ,.।")

    # Strip leading spaced or bare pincode (e.g. "560 038, H-45 Indiranagar, ...")
    body = re.sub(r"^\d{3}\s+\d{3}\s*,\s*|^\d{5,8}\s*,\s*", "", body).strip(" ,.।")

    # Remove trailing pincode segment so it doesn't pollute line1/landmark
    body_no_pin = re.sub(
        r",?\s*(?:pincode|pin\s*code|pin|பின்கோடு|पिनकोड|पिन)?\s*(?:is|hai|:|\-)?\s*(?:\d{3}\s+\d{3}|\d{4,8})\b\s*$",
        "",
        body,
        flags=re.IGNORECASE,
    ).strip(" ,.।")

    line1: str | None = None
    landmark: str | None = None

    # Pattern 1: "... landmark <LM>"
    m_lm = re.search(r",?\s*(?:landmark|लैंडमार्क)\s*[:\-]?\s*(.+)$", body_no_pin, re.IGNORECASE)
    if m_lm:
        landmark = m_lm.group(1).strip(" ,.।")
        line1 = body_no_pin[: m_lm.start()].strip(" ,.।")
    # Pattern 2: "... near|opp|opposite|behind <LM>"
    elif (
        m_near := re.search(
            r",?\s*\b(?:near|opposite|opp\.?|behind)\b\s+(.+)$",
            body_no_pin,
            re.IGNORECASE,
        )
    ):
        landmark = m_near.group(1).strip(" ,.।")
        line1 = body_no_pin[: m_near.start()].strip(" ,.।")
    # Pattern 3: "... <LM> ke paas" / "के पास" / "அருகில்"
    # Note: do NOT use \b after Indic words ending in vowel signs/virama (category Mn).
    elif (
        m_hi := re.search(
            r",\s*([^,]+?)\s+(?:ke\s+paas|के\s+पास|அருகில்)(?:$|[\s,.।])",
            body_no_pin,
            re.IGNORECASE,
        )
    ):
        landmark = m_hi.group(1).strip(" ,.।")
        line1 = body_no_pin[: m_hi.start()].strip(" ,.।")
    elif body_no_pin and re.search(r"\d", body_no_pin) and len(body_no_pin) >= 6:
        # Avoid treating bare pincode apology replies (e.g. "माफ़ कीजिए, 800012 है") as street lines.
        if not re.match(
            r"^(?:sorry|maaf|माफ़|माफ|மன்னிக்கவும்|oh|ok|haan|yes)\b",
            body_no_pin,
            re.IGNORECASE,
        ):
            line1 = body_no_pin

    # Guard: if line1 is just a bare word like "sorry" or a pincode correction, ignore it
    if line1 and re.match(r"^(?:sorry|maaf|माफ़|माफ|oh|ok|haan|yes|PIN)\b", line1, re.IGNORECASE) and len(line1) < 28:
        line1 = None

    # Guard: require at least a digit/house indicator in line1 or substantial street text
    if line1 and not (re.search(r"\d", line1) or len(line1.split()) >= 3):
        line1 = None

    return ParsedAddress(
        line1=line1 or None,
        landmark=landmark or None,
        pincode=pincode,
        raw_pincode_candidate=pincode_candidate,
    )


def has_complete_address(line1: str | None, landmark: str | None, pincode: str | None) -> bool:
    return bool(line1 and landmark and pincode and is_valid_pincode_syntax(pincode))
