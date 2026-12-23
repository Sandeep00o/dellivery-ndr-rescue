from __future__ import annotations

import json
import logging

from app.core.logging import StructuredJsonFormatter
from app.core.security import (
    hash_phone_for_dedup,
    mask_address,
    mask_phone,
    redact_text,
    sanitize_for_external_llm,
    sanitize_headers,
)
from app.services.idempotency import generate_idempotency_key


# 9. Stable idempotency keys
def test_generate_idempotency_key_is_deterministic_and_scoped() -> None:
    k1 = generate_idempotency_key(
        "reattempt", "dlv123", {"date": "2026-12-24", "slot": "morning", "note": "a"}
    )
    k2 = generate_idempotency_key(
        "REATTEMPT", "DLV123", {"note": "a", "slot": "morning", "date": "2026-12-24"}
    )
    k3 = generate_idempotency_key(
        "reattempt", "DLV123", {"date": "2026-12-24", "slot": "evening", "note": "a"}
    )
    assert k1 == k2
    assert k1 != k3


def test_masking_and_redaction() -> None:
    assert mask_phone("9876543210") == "********10"
    assert mask_phone("+91 98765-43210") == "**********10"
    assert mask_address("108 Civil Lines, Mumbai") == "[REDACTED_ADDRESS]"

    redacted = redact_text("Header Bearer abc123SECRETtoken and phone 9876543210")
    assert "abc123SECRETtoken" not in redacted
    assert "9876543210" not in redacted
    assert "Bearer [REDACTED]" in redacted

    headers = sanitize_headers({"Authorization": "Bearer secret", "Accept": "application/json"})
    assert headers["Authorization"] == "[REDACTED]"
    assert headers["Accept"] == "application/json"

    h1 = hash_phone_for_dedup("+91 9876543210")
    h2 = hash_phone_for_dedup("9876543210")
    assert h1 == h2
    assert h1 is not None and "9876543210" not in h1


def test_sanitize_for_external_llm_strips_pii() -> None:
    payload = {
        "awb": "DLV123",
        "customer": {"phone": "9876543210", "preferred_language": "hi"},
        "address": {"line1": "Flat 302, Shanti Apts", "landmark": "SBI ATM", "pincode": "560038"},
        "tms_api_key": "secret-key-xyz",
    }
    cleaned = sanitize_for_external_llm(payload)
    serialized = json.dumps(cleaned)
    assert "9876543210" not in serialized
    assert "Flat 302" not in serialized
    assert "SBI ATM" not in serialized
    assert "secret-key-xyz" not in serialized
    assert cleaned["address"] == "[REDACTED_ADDRESS]"


def test_sanitize_for_external_llm_redacts_nested_customer_name_and_preserves_item_name() -> None:
    payload = {
        "nested": {
            "customer": {
                "name": "Kavya Sharma",
                "phone_number": "9167021521",
                "alt_phone": "+91 98765 43210",
            },
            "full_address": "108 Civil Lines",
            "note": "email me at kavya@example.com or 9876543210",
        },
        "items": [{"sku": "SKU1", "name": "Cotton Kurta", "qty": 1}],
    }
    cleaned = sanitize_for_external_llm(payload)
    serialized = json.dumps(cleaned)
    assert "Kavya Sharma" not in serialized
    assert "9167021521" not in serialized
    assert "9876543210" not in serialized
    assert "108 Civil Lines" not in serialized
    assert "kavya@example.com" not in serialized
    assert cleaned["items"][0]["name"] == "Cotton Kurta"


def test_phone_hmac_hash_and_retry_after_non_finite() -> None:
    from app.integrations.tms.retry import parse_retry_after

    plain = hash_phone_for_dedup("9876543210")
    keyed1 = hash_phone_for_dedup("+91 98765-43210", secret="pepper-secret")
    keyed2 = hash_phone_for_dedup("9876543210", secret="pepper-secret")
    assert keyed1 == keyed2
    assert keyed1 != plain
    assert parse_retry_after("nan") is None
    assert parse_retry_after("inf") is None
    assert parse_retry_after("-inf") is None


def test_structured_json_formatter_redacts_secrets_and_pii() -> None:
    formatter = StructuredJsonFormatter()
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Calling TMS with Bearer topsecret999 for 9123456789",
        args=(),
        exc_info=None,
    )
    record.phone = "9123456789"
    record.address = "42 MG Road"
    record.authorization = "Bearer topsecret999"

    output = formatter.format(record)
    parsed = json.loads(output)
    assert "topsecret999" not in output
    assert "9123456789" not in output
    assert "42 MG Road" not in output
    assert parsed["authorization"] == "[REDACTED]"
    assert parsed["address"] == "[REDACTED_ADDRESS]"
