from __future__ import annotations

import hashlib
import hmac
import re
from typing import Any

# Matches Indian 10-digit mobile numbers with optional +91 / 91 / 0 prefix and space/dash/dot separators.
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?91[\s.\-]?|0)?([6-9]\d(?:[\s.\-]?\d){8})(?!\d)"
)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_KEY_VALUE_SECRET_RE = re.compile(
    r"((?:x-api-key|api[_\-]?key|tms_api_key|ops_api_token|authorization|password|secret)\s*[:=]\s*)"
    r"(?!\[REDACTED\])([^\s,;\"']+)",
    re.IGNORECASE,
)
_API_KEY_RE = re.compile(
    r"\b(?:AIza[0-9A-Za-z_\-]{20,}|sk-[0-9A-Za-z_\-]{16,}|gh[pousr]_[0-9A-Za-z]{20,}|tms_[A-Za-z0-9_\-]{16,})\b"
)
_UPI_LINK_RE = re.compile(r"upi://[^\s\"'<>]+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_UPI_ID_RE = re.compile(
    r"\b[A-Za-z0-9._\-]{2,}@(?:upi|ybl|ibl|axl|okaxis|okhdfcbank|okicici|oksbi|paytm|apl|fbl|"
    r"jupiteraxis|kotak|sbi|icici|hdfcbank|airtel|freecharge|mobikwik|postbank)\b",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
_WWW_URL_RE = re.compile(r"\bwww\.[^\s\"'<>]+", re.IGNORECASE)

SENSITIVE_HEADER_KEYS = frozenset(
    {"authorization", "proxy-authorization", "x-api-key", "api-key", "cookie", "set-cookie"}
)
_SECRET_KEYS = frozenset(
    {"tms_api_key", "api_key", "token", "secret", "password", "phone_hash_secret", "ops_api_token"}
)
_URL_KEYS = frozenset(
    {"payment_link", "payment_url", "pay_url", "checkout_url", "upi_link"}
)
_EMAIL_KEYS = frozenset({"email", "email_address", "customer_email"})
_UPI_KEYS = frozenset({"upi_id", "vpa", "customer_upi"})
_PHONE_KEYS = frozenset(
    {
        "phone",
        "phone_number",
        "customer_phone",
        "alt_phone",
        "mobile",
        "mobile_number",
        "telephone",
        "whatsapp",
        "contact",
        "contact_number",
    }
)
_ADDRESS_KEYS = frozenset(
    {
        "address",
        "full_address",
        "delivery_address",
        "street_address",
        "line1",
        "line2",
        "street",
        "landmark",
        "house_no",
        "flat_no",
    }
)
_NAME_KEYS = frozenset({"customer_name", "full_name", "recipient_name"})


def mask_phone(phone: str | None) -> str:
    """Mask a phone number while keeping only the last 2 digits for diagnostics."""
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 4:
        return "***"
    return f"{'*' * (len(digits) - 2)}{digits[-2:]}"


def mask_address(address: str | None) -> str:
    """Redact a street address completely so raw PII never appears in logs."""
    if not address:
        return ""
    return "[REDACTED_ADDRESS]"


def _mask_phone_match(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group(1))
    return f"********{digits[-2:]}"


def redact_text(value: str) -> str:
    """Mask bearer tokens, API keys, key=value secrets, URLs/UPI links, UPI IDs, phones, and emails."""
    text = _BEARER_RE.sub(r"\1[REDACTED]", value)
    text = _KEY_VALUE_SECRET_RE.sub(r"\1[REDACTED]", text)
    text = _API_KEY_RE.sub("[REDACTED]", text)
    text = _UPI_LINK_RE.sub("[REDACTED_URL]", text)
    text = _URL_RE.sub("[REDACTED_URL]", text)
    text = _WWW_URL_RE.sub("[REDACTED_URL]", text)
    text = _UPI_ID_RE.sub("[REDACTED_UPI]", text)
    text = _PHONE_RE.sub(_mask_phone_match, text)
    text = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    return text


def hash_phone_for_dedup(phone: str | None, *, secret: str | None = None) -> str | None:
    """Return a non-reversible hash of normalized phone digits (no raw PII stored).

    Uses HMAC-SHA256 when `secret` is supplied to defend low-entropy phone
    numbers against rainbow-table reversal; falls back to SHA-256 otherwise.
    """
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if not digits:
        return None
    normalized = (digits[-10:] if len(digits) >= 10 else digits).encode("utf-8")
    if secret:
        return hmac.new(secret.encode("utf-8"), normalized, hashlib.sha256).hexdigest()
    return hashlib.sha256(normalized).hexdigest()


def sanitize_headers(headers: dict[str, str]) -> dict[str, str]:
    """Return a copy of HTTP headers with authentication secrets redacted."""
    return {
        k: ("[REDACTED]" if k.lower() in SENSITIVE_HEADER_KEYS else v)
        for k, v in headers.items()
    }


def sanitize_for_logging(obj: Any, *, redact_names: bool = False) -> Any:
    """Recursively mask PII and secret fields before emitting structured log records."""
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for key, value in obj.items():
            key_lower = str(key).lower()
            if key_lower in SENSITIVE_HEADER_KEYS or key_lower in _SECRET_KEYS:
                cleaned[key] = "[REDACTED]"
            elif key_lower in _URL_KEYS:
                cleaned[key] = "[REDACTED_URL]" if value is not None else None
            elif key_lower in _EMAIL_KEYS:
                cleaned[key] = "[REDACTED_EMAIL]" if value is not None else None
            elif key_lower in _UPI_KEYS:
                cleaned[key] = "[REDACTED_UPI]" if value is not None else None
            elif key_lower in _PHONE_KEYS:
                cleaned[key] = mask_phone(str(value)) if value is not None else None
            elif key_lower in _ADDRESS_KEYS:
                cleaned[key] = mask_address(str(value)) if value is not None else None
            elif key_lower in _NAME_KEYS or (redact_names and key_lower == "name"):
                cleaned[key] = "[REDACTED_NAME]" if value is not None else None
            elif key_lower == "customer" and isinstance(value, dict) and redact_names:
                cleaned[key] = sanitize_for_logging(value, redact_names=True)
            else:
                cleaned[key] = sanitize_for_logging(value, redact_names=redact_names)
        return cleaned
    if isinstance(obj, list):
        return [sanitize_for_logging(item, redact_names=redact_names) for item in obj]
    if isinstance(obj, tuple):
        return tuple(sanitize_for_logging(item, redact_names=redact_names) for item in obj)
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


def sanitize_for_external_llm(payload: dict[str, Any]) -> dict[str, Any]:
    """Strip raw phone numbers, names, addresses, emails, and secrets before any LLM call."""

    def _walk(obj: Any, *, redact_names: bool = False) -> Any:
        if isinstance(obj, dict):
            result: dict[str, Any] = {}
            for key, value in obj.items():
                key_lower = str(key).lower()
                if key_lower in SENSITIVE_HEADER_KEYS or key_lower in _SECRET_KEYS:
                    result[key] = "[REDACTED]"
                elif key_lower in _URL_KEYS:
                    result[key] = "[REDACTED_URL]" if value is not None else None
                elif key_lower in _EMAIL_KEYS:
                    result[key] = "[REDACTED_EMAIL]" if value is not None else None
                elif key_lower in _UPI_KEYS:
                    result[key] = "[REDACTED_UPI]" if value is not None else None
                elif key_lower in _PHONE_KEYS:
                    result[key] = mask_phone(str(value)) if value is not None else None
                elif key_lower in _ADDRESS_KEYS:
                    result[key] = mask_address(str(value)) if value is not None else None
                elif key_lower in _NAME_KEYS or (redact_names and key_lower == "name"):
                    result[key] = "[REDACTED_NAME]" if value is not None else None
                elif key_lower == "customer" and isinstance(value, dict):
                    result[key] = _walk(value, redact_names=True)
                else:
                    result[key] = _walk(value, redact_names=redact_names)
            return result
        if isinstance(obj, list):
            return [_walk(item, redact_names=redact_names) for item in obj]
        if isinstance(obj, tuple):
            return tuple(_walk(item, redact_names=redact_names) for item in obj)
        if isinstance(obj, str):
            return redact_text(obj)
        return obj

    return _walk(payload)
