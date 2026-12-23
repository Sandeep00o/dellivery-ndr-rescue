from __future__ import annotations

import asyncio
import json
import random
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from app.integrations.tms.client import TMSClient
from app.integrations.tms.exceptions import (
    TMSAuthenticationError,
    TMSNetworkError,
    TMSNotFoundError,
    TMSRateLimitError,
    TMSServerError,
    TMSValidationError,
    TMSWriteUncertainError,
)
from app.integrations.tms.rate_limiter import AsyncSlidingWindowRateLimiter
from app.integrations.tms.retry import RetryPolicy, compute_backoff_delay, parse_retry_after
from app.integrations.tms.schemas import (
    TMSAddressUpdateRequest,
    TMSReattemptRequest,
)


def _sample_ndr(ndr_id: str = "NDR001", awb: str = "DLV001") -> dict:
    return {
        "ndr_id": ndr_id,
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "Phone switched off",
        "attempt_no": 1,
        "attempted_at": "2026-12-20T06:20:56.998Z",
        "payment_mode": "COD",
        "cod_amount": 399,
        "customer": {"name": "Test User", "phone": "9876543210", "preferred_language": "en"},
        "address": {"line1": "123 Main Rd", "city": "Mumbai", "pincode": "400013"},
        "items": [{"sku": "SKU1", "name": "Pillow", "qty": 1}],
    }


def _sample_shipment(
    awb: str = "DLV001",
    *,
    status: str = "NDR",
    next_attempt: dict | str | None = None,
    opted_out: bool = False,
    payment_mode: str = "COD",
    city: str = "Mumbai",
    pincode: str = "400013",
) -> dict:
    return {
        "awb": awb,
        "brand": "Wakefit",
        "status": status,
        "payment_mode": payment_mode,
        "cod_amount": 399,
        "address": {"line1": "123 Main Rd", "city": city, "pincode": pincode},
        "next_attempt": next_attempt,
        "opted_out": opted_out,
        "timeline": [
            {
                "at": "2026-12-20T06:20:56.998Z",
                "event": "DELIVERY_FAILED",
                "detail": "CUSTOMER_NOT_REACHABLE",
            }
        ],
    }


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        # Yield control so sibling coroutines observe t=0 before virtual time advances.
        await asyncio.sleep(0)
        self.now += seconds


# 1. Authentication handling
async def test_missing_api_key_raises_auth_error() -> None:
    with pytest.raises(TMSAuthenticationError):
        TMSClient(base_url="https://tms.example", api_key="   ")


async def test_bearer_auth_header_and_401_not_retried() -> None:
    calls = 0
    captured_auth: str | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls, captured_auth
        calls += 1
        captured_auth = request.headers.get("Authorization")
        return httpx.Response(
            401, json={"error": {"code": "UNAUTHORIZED", "message": "Missing or invalid API key"}}
        )

    transport = httpx.MockTransport(handler)
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    async with TMSClient(
        base_url="https://tms.example",
        api_key="super-secret-key",
        transport=transport,
        sleep_fn=fake_sleep,
        retry_policy=RetryPolicy(max_retries=3),
    ) as client:
        with pytest.raises(TMSAuthenticationError) as exc_info:
            await client.get_shipment("DLV001")

    assert captured_auth == "Bearer super-secret-key"
    assert calls == 1  # Never retries 401
    assert sleeps == []
    assert exc_info.value.status_code == 401


# 2. NDR pagination + deduplication
async def test_ndr_pagination_follows_next_page_and_deduplicates() -> None:
    seen_pages: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = request.url.params.get("page")
        seen_pages.append(page)
        if page == "1":
            return httpx.Response(
                200,
                json={
                    "data": [_sample_ndr("NDR1", "DLV1"), _sample_ndr("NDR2", "DLV2")],
                    "page": 1,
                    "per_page": 2,
                    "total": 3,
                    "next_page": 2,
                },
            )
        if page == "2":
            return httpx.Response(
                200,
                json={
                    "data": [_sample_ndr("NDR2", "DLV2"), _sample_ndr("NDR3", "DLV3")],
                    "page": 2,
                    "per_page": 2,
                    "total": 3,
                    "next_page": None,
                },
            )
        raise AssertionError(f"Unexpected page={page}")

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    ) as client:
        events = await client.fetch_all_ndr_events(status="open", per_page=2)

    assert seen_pages == ["1", "2"]
    assert [e.ndr_id for e in events] == ["NDR1", "NDR2", "NDR3"]


# 3. Empty pagination response
async def test_empty_pagination_response_handled_safely() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={"data": [], "page": 1, "per_page": 50, "total": 0, "next_page": 2},
        )

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    ) as client:
        events = await client.fetch_all_ndr_events(status="open", per_page=50)

    assert events == []
    assert calls == 1  # Stops safely when data is empty even if next_page were non-null


# 4. Rate-limit enforcement under concurrency
async def test_rate_limiter_enforces_window_concurrently() -> None:
    clock = FakeClock(start=0.0)
    limiter = AsyncSlidingWindowRateLimiter(
        max_requests=3,
        window_seconds=10.0,
        clock=clock,
        sleep_fn=clock.sleep,
    )

    waits = await asyncio.gather(*(limiter.acquire() for _ in range(5)))

    assert len(waits) == 5
    # First 3 acquire immediately; next 2 must wait until the 10s window rolls over.
    assert sum(1 for w in waits if w == 0.0) == 3
    assert sum(1 for w in waits if w > 0.0) == 2
    assert any(s == pytest.approx(10.0) for s in clock.sleeps)


# 5. HTTP 429 and Retry-After
async def test_http_429_respects_retry_after_and_penalizes_limiter() -> None:
    clock = FakeClock(start=0.0)
    limiter = AsyncSlidingWindowRateLimiter(
        max_requests=30,
        window_seconds=60.0,
        clock=clock,
        sleep_fn=clock.sleep,
    )
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "4"},
                json={"error": {"code": "RATE_LIMITED", "message": "Slow down"}},
            )
        return httpx.Response(200, json=_sample_shipment("DLV001"))

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        rate_limiter=limiter,
        sleep_fn=clock.sleep,
        retry_policy=RetryPolicy(max_retries=2, base_delay_seconds=0.5),
    ) as client:
        detail = await client.get_shipment("DLV001")

    assert detail.awb == "DLV001"
    assert calls == 2
    assert any(s >= 4.0 for s in clock.sleeps)


async def test_http_429_exhausted_raises_rate_limit_error() -> None:
    clock = FakeClock(start=0.0)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "2"}, json={"error": {"message": "limit"}})

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=clock.sleep,
        retry_policy=RetryPolicy(max_retries=1),
    ) as client:
        with pytest.raises(TMSRateLimitError) as exc_info:
            await client.get_shipment("DLV001")

    assert exc_info.value.retry_after_seconds == 2.0


def test_parse_retry_after_supports_seconds_and_http_date() -> None:
    assert parse_retry_after("7") == 7.0
    assert parse_retry_after("0") == 0.0
    assert parse_retry_after(None) is None
    assert parse_retry_after("not-a-date") is None

    future_dt = datetime.now(tz=timezone.utc) + timedelta(seconds=10)
    parsed = parse_retry_after(format_datetime(future_dt, usegmt=True))
    assert parsed is not None
    assert 5.0 <= parsed <= 11.0


def test_compute_backoff_exponential_with_jitter() -> None:
    policy = RetryPolicy(max_retries=4, base_delay_seconds=1.0, max_delay_seconds=10.0, jitter_ratio=0.25)
    rng = random.Random(42)
    d1 = compute_backoff_delay(1, policy, rng=rng)
    d2 = compute_backoff_delay(2, policy, rng=rng)
    d3 = compute_backoff_delay(3, policy, rng=rng)
    d4 = compute_backoff_delay(5, policy, rng=rng)
    assert 0.75 <= d1 <= 1.25
    assert 1.5 <= d2 <= 2.5
    assert 3.0 <= d3 <= 5.0
    assert d4 <= 10.0


# 6. HTTP 500 retry behavior
async def test_http_500_retries_then_succeeds() -> None:
    calls = 0
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(500, json={"error": {"code": "INTERNAL", "message": "flaky"}})
        return httpx.Response(200, json=_sample_shipment("DLV500"))

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
        retry_policy=RetryPolicy(max_retries=3, base_delay_seconds=0.5, jitter_ratio=0.0),
    ) as client:
        detail = await client.get_shipment("DLV500")

    assert detail.awb == "DLV500"
    assert calls == 3
    assert sleeps == [0.5, 1.0]


async def test_http_500_exhausted_raises_server_error() -> None:
    calls = 0

    async def fake_sleep(d: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, json={"error": {"code": "UNAVAILABLE", "message": "down"}})

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
        retry_policy=RetryPolicy(max_retries=2),
    ) as client:
        with pytest.raises(TMSServerError) as exc_info:
            await client.get_shipment("DLV503")

    assert calls == 3
    assert exc_info.value.status_code == 503


# 7. Network timeout handling
async def test_network_timeout_retries_then_raises_network_error() -> None:
    calls = 0

    async def fake_sleep(d: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timed out", request=request)

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
        retry_policy=RetryPolicy(max_retries=2),
    ) as client:
        with pytest.raises(TMSNetworkError):
            await client.get_shipment("DLVTIME")

    assert calls == 3


# 8. Permanent 4xx handling
@pytest.mark.parametrize(
    ("status_code", "expected_exc"),
    [
        (400, TMSValidationError),
        (403, TMSAuthenticationError),
        (404, TMSNotFoundError),
        (422, TMSValidationError),
    ],
)
async def test_permanent_4xx_not_retried(status_code: int, expected_exc: type[Exception]) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, json={"error": {"code": "ERR", "message": "bad"}})

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        retry_policy=RetryPolicy(max_retries=3),
    ) as client:
        with pytest.raises(expected_exc):
            await client.get_shipment("DLV4XX")

    assert calls == 1


# 11. Lost response after successful write (reuses exact same Idempotency-Key & verifies state)
async def test_write_lost_response_recovers_via_get_verification() -> None:
    post_keys: list[str | None] = []
    post_bodies: list[dict] = []

    async def fake_sleep(d: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            post_keys.append(request.headers.get("Idempotency-Key"))
            post_bodies.append(json.loads(request.content.decode()))
            # Server committed the write, then response timed out on the wire!
            raise httpx.ReadTimeout("response lost", request=request)
        if request.method == "GET" and request.url.path == "/v1/shipments/DLV777":
            return httpx.Response(
                200,
                json=_sample_shipment(
                    "DLV777",
                    status="REATTEMPT_SCHEDULED",
                    next_attempt={"date": "2026-12-24", "slot": "morning"},
                ),
            )
        raise AssertionError(f"Unexpected {request.method} {request.url}")

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
        retry_policy=RetryPolicy(max_retries=2),
    ) as client:
        result = await client.schedule_reattempt(
            "DLV777",
            TMSReattemptRequest(date="2026-12-24", slot="morning", note="customer asked"),
        )

    assert len(post_keys) == 3
    assert len(set(post_keys)) == 1  # Exact same Idempotency-Key reused on every retry!
    assert post_keys[0] is not None
    assert post_bodies[0] == post_bodies[1] == post_bodies[2]
    assert result.verified_via_get is True
    assert result.idempotency_key == post_keys[0]


async def test_write_lost_response_unconfirmed_raises_uncertain_with_same_key() -> None:
    post_keys: list[str | None] = []

    async def fake_sleep(d: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            post_keys.append(request.headers.get("Idempotency-Key"))
            raise httpx.ReadTimeout("response lost", request=request)
        if request.method == "GET":
            return httpx.Response(200, json=_sample_shipment("DLV888", status="NDR", next_attempt=None))
        raise AssertionError("Unexpected")

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
        retry_policy=RetryPolicy(max_retries=1),
    ) as client:
        with pytest.raises(TMSWriteUncertainError) as exc_info:
            await client.update_address(
                "DLV888",
                TMSAddressUpdateRequest(
                    line1="Flat 101, Rose Apts",
                    landmark="Near Park",
                    city="Pune",
                    pincode="411021",
                ),
            )

    assert exc_info.value.verification_attempted is True
    assert exc_info.value.idempotency_key == post_keys[0]
    assert len(set(post_keys)) == 1


async def test_check_pincode_parses_live_schema() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/400013"):
            return httpx.Response(200, json={"pincode": "400013", "valid": True, "serviceable": True})
        return httpx.Response(200, json={"pincode": "41102", "valid": False, "serviceable": False})

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    ) as client:
        ok = await client.check_pincode("400013")
        bad = await client.check_pincode("41102")

    assert ok.valid is True and ok.serviceable is True
    assert bad.valid is False and bad.serviceable is False


# Regression tests added during independent audit
async def test_address_update_lost_response_rejects_old_address_with_same_city_pin() -> None:
    async def fake_sleep(d: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            raise httpx.ReadTimeout("lost response", request=request)
        return httpx.Response(
            200,
            json={
                "awb": "DLVADDR",
                "brand": "Wakefit",
                "status": "NDR",
                "payment_mode": "COD",
                "cod_amount": 399,
                # Same city & pincode as requested, but OLD line1 (missing house no / landmark)!
                "address": {"line1": "Civil Lines", "landmark": "", "city": "Pune", "pincode": "411021"},
                "next_attempt": None,
                "opted_out": False,
                "timeline": [],
            },
        )

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
        retry_policy=RetryPolicy(max_retries=0),
    ) as client:
        with pytest.raises(TMSWriteUncertainError):
            await client.update_address(
                "DLVADDR",
                TMSAddressUpdateRequest(
                    line1="Flat 302, Shanti Apts",
                    landmark="SBI ATM",
                    city="Pune",
                    pincode="411021",
                ),
            )


async def test_address_update_lost_response_recovers_when_full_address_matches() -> None:
    async def fake_sleep(d: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            raise httpx.ReadTimeout("lost response", request=request)
        return httpx.Response(
            200,
            json={
                "awb": "DLVADDR2",
                "brand": "Wakefit",
                "status": "NDR",
                "payment_mode": "COD",
                "cod_amount": 399,
                "address": {
                    "line1": "  flat 302,  shanti apts ",
                    "landmark": "sbi atm",
                    "city": "pune",
                    "pincode": "411021",
                },
                "next_attempt": None,
                "opted_out": False,
                "timeline": [],
            },
        )

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
        retry_policy=RetryPolicy(max_retries=0),
    ) as client:
        result = await client.update_address(
            "DLVADDR2",
            TMSAddressUpdateRequest(
                line1="Flat 302, Shanti Apts",
                landmark="SBI ATM",
                city="Pune",
                pincode="411021",
            ),
        )

    assert result.verified_via_get is True


async def test_timeout_then_429_still_verifies_state_on_write() -> None:
    calls = {"post": 0, "get": 0}

    async def fake_sleep(d: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            calls["post"] += 1
            if calls["post"] == 1:
                raise httpx.ReadTimeout("attempt 1 lost", request=request)
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        calls["get"] += 1
        return httpx.Response(
            200,
            json=_sample_shipment(
                "DLVMIX",
                status="REATTEMPT_SCHEDULED",
                next_attempt={"date": "2026-12-24", "slot": "evening"},
            ),
        )

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
        retry_policy=RetryPolicy(max_retries=1, base_delay_seconds=0.1, jitter_ratio=0.0),
    ) as client:
        result = await client.schedule_reattempt(
            "DLVMIX",
            TMSReattemptRequest(date="2026-12-24", slot="evening", note="mix"),
        )

    assert calls == {"post": 2, "get": 1}
    assert result.verified_via_get is True


async def test_pure_429_without_retry_after_penalizes_limiter_and_skips_get() -> None:
    clock = FakeClock(start=0.0)
    limiter = AsyncSlidingWindowRateLimiter(
        max_requests=30,
        window_seconds=60.0,
        clock=clock,
        sleep_fn=clock.sleep,
    )
    get_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal get_calls
        if request.method == "GET":
            get_calls += 1
        return httpx.Response(429, json={"error": {"message": "too many"}})

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        rate_limiter=limiter,
        sleep_fn=clock.sleep,
        retry_policy=RetryPolicy(max_retries=0, base_delay_seconds=2.5, jitter_ratio=0.0),
    ) as client:
        with pytest.raises(TMSRateLimitError):
            await client.opt_out("DLV429")

    assert get_calls == 0
    # Shared limiter must now hold a cooldown even though Retry-After header was omitted.
    waited = await limiter.acquire()
    assert waited >= 2.5


async def test_http_408_is_retried_and_succeeds() -> None:
    calls = 0

    async def fake_sleep(d: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(408, json={"error": {"message": "timeout"}})
        return httpx.Response(200, json=_sample_shipment("DLV408"))

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
        retry_policy=RetryPolicy(max_retries=2),
    ) as client:
        detail = await client.get_shipment("DLV408")

    assert detail.awb == "DLV408"
    assert calls == 2


async def test_pagination_guards_cycle_nonpositive_and_invalid_args() -> None:
    calls: list[str | None] = []

    def cycle_handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params.get("page")
        calls.append(p)
        nxt = 2 if p == "1" else 1
        return httpx.Response(
            200,
            json={"data": [_sample_ndr(f"N{p}", f"D{p}")], "page": int(p or 1), "per_page": 1, "total": 2, "next_page": nxt},
        )

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(cycle_handler),
    ) as client:
        with pytest.raises(ValueError):
            await client.list_ndr_page(page=0)
        with pytest.raises(ValueError):
            await client.list_ndr_page(per_page=0)
        events = await client.fetch_all_ndr_events(per_page=1)

    assert calls == ["1", "2"]
    assert [e.ndr_id for e in events] == ["N1", "N2"]

    def bad_next_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": [_sample_ndr("N1", "D1")], "page": 1, "per_page": 1, "total": 1, "next_page": 0},
        )

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(bad_next_handler),
    ) as client:
        events2 = await client.fetch_all_ndr_events(per_page=1)
    assert [e.ndr_id for e in events2] == ["N1"]


async def test_all_five_write_endpoints_send_idempotency_key_and_redact_error_pii() -> None:
    from app.integrations.tms.schemas import TMSRTORequest

    seen: list[tuple[str, str | None, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.url.path,
                request.headers.get("Idempotency-Key"),
                json.loads(request.content.decode()),
            )
        )
        return httpx.Response(200, json={"ok": True})

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.schedule_reattempt("DLV1", TMSReattemptRequest(date="2026-12-24", slot="morning", note="ok"))
        await client.update_address("DLV1", TMSAddressUpdateRequest(line1="12 A", landmark="ATM", city="Delhi", pincode="110033"))
        await client.switch_to_prepaid("DLV1")
        await client.request_rto("DLV1", TMSRTORequest(reason="never ordered"))
        await client.opt_out("DLV1")

    assert [s[0] for s in seen] == [
        "/v1/shipments/DLV1/reattempt",
        "/v1/shipments/DLV1/address",
        "/v1/shipments/DLV1/payment-mode",
        "/v1/shipments/DLV1/rto",
        "/v1/shipments/DLV1/opt-out",
    ]
    assert all(s[1] for s in seen)
    assert seen[2][2] == {"mode": "prepaid"}
    assert seen[4][2] == {}

    def pii_err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            422,
            json={"error": {"code": "BAD", "message": "Invalid phone 9876543210 or email a@b.com"}},
        )

    async with TMSClient(
        base_url="https://tms.example",
        api_key="test-key",
        transport=httpx.MockTransport(pii_err_handler),
    ) as client:
        with pytest.raises(TMSValidationError) as exc_info:
            await client.get_shipment("DLV1")

    assert "9876543210" not in exc_info.value.message
    assert "a@b.com" not in exc_info.value.message
