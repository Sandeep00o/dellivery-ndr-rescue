from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx

from app.core.security import redact_text, sanitize_for_logging
from app.integrations.tms.exceptions import (
    TMSAuthenticationError,
    TMSError,
    TMSNetworkError,
    TMSNotFoundError,
    TMSRateLimitError,
    TMSServerError,
    TMSValidationError,
    TMSWriteUncertainError,
)
from app.integrations.tms.rate_limiter import AsyncSlidingWindowRateLimiter
from app.integrations.tms.retry import (
    RetryPolicy,
    compute_backoff_delay,
    is_retryable_status,
    parse_retry_after,
)
from app.integrations.tms.schemas import (
    TMSAddressUpdateRequest,
    TMSNDREvent,
    TMSNDRPage,
    TMSPaymentModeRequest,
    TMSPincodeServiceability,
    TMSReattemptRequest,
    TMSRTORequest,
    TMSShipmentDetail,
    TMSWriteResult,
)
from app.services.idempotency import IdempotencyService, generate_idempotency_key

logger = logging.getLogger(__name__)


def _norm_text(value: str | None) -> str:
    return " ".join((value or "").strip().lower().split())


def _extract_error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except Exception:
        return redact_text(response.text[:300] or f"HTTP {response.status_code}")

    raw_msg: str
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            code = err.get("code")
            msg = err.get("message")
            if code and msg:
                raw_msg = f"{code}: {msg}"
            elif msg:
                raw_msg = str(msg)
            else:
                raw_msg = str(body)[:300]
        elif body.get("message"):
            raw_msg = str(body["message"])
        elif body.get("detail"):
            raw_msg = str(body["detail"])
        else:
            raw_msg = str(body)[:300]
    else:
        raw_msg = str(body)[:300]
    return redact_text(raw_msg)


def _extract_error_details(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
        if isinstance(body, dict):
            return sanitize_for_logging(body)
    except Exception:
        pass
    return {"status_code": response.status_code}


def _reattempt_matches(detail: TMSShipmentDetail, payload: dict[str, Any]) -> bool:
    if detail.next_attempt is None:
        return False
    if isinstance(detail.next_attempt, dict):
        return (
            str(detail.next_attempt.get("date") or "").strip() == str(payload.get("date") or "").strip()
            and _norm_text(detail.next_attempt.get("slot")) == _norm_text(payload.get("slot"))
        )
    if isinstance(detail.next_attempt, str):
        target_date = str(payload.get("date") or "").strip()
        target_slot = _norm_text(payload.get("slot"))
        actual = _norm_text(detail.next_attempt)
        return bool(target_date) and target_date in actual and (not target_slot or target_slot in actual)
    return False


def _address_matches(detail: TMSShipmentDetail, payload: dict[str, Any]) -> bool:
    if detail.address is None:
        return False
    city_ok = _norm_text(detail.address.city) == _norm_text(payload.get("city"))
    pin_ok = _norm_text(detail.address.pincode) == _norm_text(payload.get("pincode"))
    line1_ok = _norm_text(detail.address.line1) == _norm_text(payload.get("line1"))
    expected_landmark = _norm_text(payload.get("landmark"))
    landmark_ok = (not expected_landmark) or (_norm_text(detail.address.landmark) == expected_landmark)
    return city_ok and pin_ok and line1_ok and landmark_ok


def _payment_mode_matches(detail: TMSShipmentDetail, payload: dict[str, Any]) -> bool:
    expected = _norm_text(payload.get("mode", "prepaid"))
    actual = _norm_text(detail.payment_mode)
    # Live TMS sets payment_mode="PREPAID_PENDING" (plus payment_link) on COD->prepaid conversion.
    if expected == "prepaid":
        return "prepaid" in actual or bool(detail.payment_link)
    return actual == expected


def _rto_matches(detail: TMSShipmentDetail, payload: dict[str, Any]) -> bool:  # noqa: ARG001
    return "rto" in _norm_text(detail.status)


def _opt_out_matches(detail: TMSShipmentDetail, payload: dict[str, Any]) -> bool:  # noqa: ARG001
    return bool(detail.opted_out)


class TMSClient:
    """Reusable asynchronous client for the Dellivery TMS API.

    Features:
    - Bearer token auth with strict secret & PII redaction
    - Concurrency-safe sliding-window rate limiting (default 30 req / 60s)
    - Exponential backoff with jitter and Retry-After handling for 408/429/5xx
    - Safe pagination over GET /v1/ndr with bounds, cycle, and empty-page guards
    - Idempotent writes using Idempotency-Key with lost-response state verification
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 15.0,
        rate_limiter: AsyncSlidingWindowRateLimiter | None = None,
        retry_policy: RetryPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
        rng: random.Random | None = None,
        idempotency_service: IdempotencyService | None = None,
    ) -> None:
        cleaned_key = (api_key or "").strip()
        if not cleaned_key:
            raise TMSAuthenticationError("TMS API key is missing or empty.")

        self._base_url = base_url.rstrip("/")
        self._api_key = cleaned_key
        self._rate_limiter = rate_limiter or AsyncSlidingWindowRateLimiter(
            max_requests=30, window_seconds=60.0
        )
        self._retry_policy = retry_policy or RetryPolicy()
        self._sleep = sleep_fn or asyncio.sleep
        self._rng = rng
        self._idempotency_service = idempotency_service
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(timeout_seconds),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Accept": "application/json",
            },
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> TMSClient:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.aclose()

    def _raise_for_permanent_status(
        self,
        response: httpx.Response,
        *,
        method: str,
        endpoint: str,
        had_ambiguous_attempt: bool = False,
    ) -> None:
        message = _extract_error_message(response)
        details = _extract_error_details(response)
        code = response.status_code

        if code in (401, 403):
            raise TMSAuthenticationError(
                message,
                status_code=code,
                method=method,
                endpoint=endpoint,
                details=details,
                had_ambiguous_attempt=had_ambiguous_attempt,
            )
        if code == 404:
            raise TMSNotFoundError(
                message,
                status_code=code,
                method=method,
                endpoint=endpoint,
                details=details,
                had_ambiguous_attempt=had_ambiguous_attempt,
            )
        raise TMSValidationError(
            message,
            status_code=code,
            method=method,
            endpoint=endpoint,
            details=details,
            had_ambiguous_attempt=had_ambiguous_attempt,
        )

    async def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[int, Any]:
        """Execute an HTTP request with rate limiting, retries, and structured logging."""
        method_upper = method.upper()
        headers = dict(extra_headers or {})
        max_attempts = self._retry_policy.max_retries + 1

        last_exc: TMSError | None = None
        had_ambiguous_attempt = False

        for attempt in range(1, max_attempts + 1):
            await self._rate_limiter.acquire()
            try:
                response = await self._client.request(
                    method_upper,
                    endpoint,
                    params=params,
                    json=json_body,
                    headers=headers,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                had_ambiguous_attempt = True
                last_exc = TMSNetworkError(
                    f"TMS network error on {method_upper} {endpoint}: {type(exc).__name__}",
                    method=method_upper,
                    endpoint=endpoint,
                    had_ambiguous_attempt=True,
                )
                if attempt >= max_attempts:
                    logger.error(
                        "TMS request exhausted network retries",
                        extra={
                            "method": method_upper,
                            "endpoint": endpoint,
                            "attempt": attempt,
                            "error_type": type(exc).__name__,
                        },
                    )
                    raise last_exc from exc

                delay = compute_backoff_delay(attempt, self._retry_policy, rng=self._rng)
                logger.warning(
                    "TMS transient network failure; retrying",
                    extra={
                        "method": method_upper,
                        "endpoint": endpoint,
                        "attempt": attempt,
                        "next_attempt": attempt + 1,
                        "delay_seconds": round(delay, 3),
                        "error_type": type(exc).__name__,
                    },
                )
                await self._sleep(delay)
                continue

            status_code = response.status_code

            if 200 <= status_code < 300:
                if status_code == 204 or not response.content:
                    return status_code, {}
                try:
                    return status_code, response.json()
                except ValueError as exc:
                    raise TMSServerError(
                        f"TMS returned invalid JSON on {method_upper} {endpoint}",
                        status_code=status_code,
                        method=method_upper,
                        endpoint=endpoint,
                        had_ambiguous_attempt=True,
                    ) from exc

            if is_retryable_status(status_code):
                retry_after = parse_retry_after(response.headers.get("Retry-After"))
                err_msg = _extract_error_message(response)
                details = _extract_error_details(response)
                delay = compute_backoff_delay(
                    attempt,
                    self._retry_policy,
                    retry_after_seconds=retry_after,
                    rng=self._rng,
                )

                if status_code == 429:
                    # Penalize shared limiter even when Retry-After is omitted to stop thundering herds.
                    cooldown = retry_after if retry_after is not None else delay
                    if cooldown > 0:
                        await self._rate_limiter.penalize(cooldown)
                    last_exc = TMSRateLimitError(
                        err_msg,
                        retry_after_seconds=retry_after,
                        status_code=status_code,
                        method=method_upper,
                        endpoint=endpoint,
                        details=details,
                        had_ambiguous_attempt=had_ambiguous_attempt,
                    )
                else:
                    # 408 or 5xx may occur after the server already accepted/processed a write.
                    had_ambiguous_attempt = True
                    last_exc = TMSServerError(
                        err_msg,
                        status_code=status_code,
                        method=method_upper,
                        endpoint=endpoint,
                        details=details,
                        had_ambiguous_attempt=True,
                    )

                if attempt >= max_attempts:
                    logger.error(
                        "TMS request exhausted retryable HTTP attempts",
                        extra={
                            "method": method_upper,
                            "endpoint": endpoint,
                            "status_code": status_code,
                            "attempt": attempt,
                            "retry_after_seconds": retry_after,
                        },
                    )
                    raise last_exc

                logger.warning(
                    "TMS retryable HTTP status; backing off",
                    extra={
                        "method": method_upper,
                        "endpoint": endpoint,
                        "status_code": status_code,
                        "attempt": attempt,
                        "next_attempt": attempt + 1,
                        "retry_after_seconds": retry_after,
                        "delay_seconds": round(delay, 3),
                    },
                )
                await self._sleep(delay)
                continue

            # Permanent 4xx (never blindly retried)
            logger.error(
                "TMS permanent HTTP error",
                extra={
                    "method": method_upper,
                    "endpoint": endpoint,
                    "status_code": status_code,
                },
            )
            self._raise_for_permanent_status(
                response,
                method=method_upper,
                endpoint=endpoint,
                had_ambiguous_attempt=had_ambiguous_attempt,
            )

        assert last_exc is not None
        raise last_exc

    # ------------------------------------------------------------------
    # Read endpoints
    # ------------------------------------------------------------------

    async def list_ndr_page(
        self,
        *,
        status: str | None = "open",
        page: int = 1,
        per_page: int = 50,
        awb: str | None = None,
    ) -> TMSNDRPage:
        """Fetch a single page from `GET /v1/ndr`."""
        if page < 1:
            raise ValueError("page must be >= 1")
        if per_page < 1:
            raise ValueError("per_page must be >= 1")

        params: dict[str, Any] = {"page": page, "per_page": per_page}
        if status is not None:
            params["status"] = status
        if awb is not None:
            params["awb"] = awb

        _, body = await self._request("GET", "/v1/ndr", params=params)
        return TMSNDRPage.model_validate(body)

    async def iter_ndr_pages(
        self,
        *,
        status: str | None = "open",
        per_page: int = 50,
        start_page: int = 1,
        awb: str | None = None,
        max_pages: int | None = None,
    ) -> AsyncIterator[TMSNDRPage]:
        """Yield NDR pages sequentially until `next_page` is null, invalid, or empty."""
        if start_page < 1:
            raise ValueError("start_page must be >= 1")
        if per_page < 1:
            raise ValueError("per_page must be >= 1")
        if max_pages is not None and max_pages < 1:
            raise ValueError("max_pages must be >= 1")

        current_page: int | None = start_page
        visited_pages: set[int] = set()
        pages_fetched = 0

        while current_page is not None:
            if current_page < 1:
                logger.warning(
                    "Invalid non-positive next_page cursor; stopping pagination",
                    extra={"page": current_page},
                )
                break
            if current_page in visited_pages:
                logger.warning(
                    "Detected repeating next_page cursor; stopping pagination",
                    extra={"page": current_page},
                )
                break
            visited_pages.add(current_page)

            page_resp = await self.list_ndr_page(
                status=status,
                page=current_page,
                per_page=per_page,
                awb=awb,
            )
            pages_fetched += 1
            yield page_resp

            if not page_resp.data:
                if page_resp.next_page is not None:
                    logger.warning(
                        "Empty NDR page returned non-null next_page; stopping pagination",
                        extra={"page": current_page, "next_page": page_resp.next_page},
                    )
                break
            if max_pages is not None and pages_fetched >= max_pages:
                break
            current_page = page_resp.next_page

    async def fetch_all_ndr_events(
        self,
        *,
        status: str | None = "open",
        per_page: int = 50,
        awb: str | None = None,
        max_pages: int | None = None,
    ) -> list[TMSNDREvent]:
        """Fetch all NDR events across pages and deduplicate by `ndr_id`."""
        events: list[TMSNDREvent] = []
        seen_ids: set[str] = set()

        async for page_resp in self.iter_ndr_pages(
            status=status,
            per_page=per_page,
            awb=awb,
            max_pages=max_pages,
        ):
            for event in page_resp.data:
                if event.ndr_id in seen_ids:
                    continue
                seen_ids.add(event.ndr_id)
                events.append(event)

        return events

    async def get_shipment(self, awb: str) -> TMSShipmentDetail:
        """Fetch shipment detail, status, and timeline via `GET /v1/shipments/{awb}`."""
        _, body = await self._request("GET", f"/v1/shipments/{awb}")
        return TMSShipmentDetail.model_validate(body)

    async def check_pincode(self, pincode: str) -> TMSPincodeServiceability:
        """Check pincode validity and serviceability via `GET /v1/pincodes/{pincode}`."""
        _, body = await self._request("GET", f"/v1/pincodes/{pincode}")
        return TMSPincodeServiceability.model_validate(body)

    # ------------------------------------------------------------------
    # Idempotent write execution
    # ------------------------------------------------------------------

    async def _execute_idempotent_write(
        self,
        *,
        operation_type: str,
        awb: str,
        endpoint: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
        verify_state: Callable[[TMSShipmentDetail, dict[str, Any]], bool] | None = None,
        shipment_id=None,
    ) -> TMSWriteResult:
        """Execute a mutating POST with durable idempotency and lost-response recovery."""
        key = idempotency_key or generate_idempotency_key(operation_type, awb, payload)
        op = None

        if self._idempotency_service is not None:
            op, should_execute = await self._idempotency_service.prepare_operation(
                idempotency_key=key,
                operation_type=operation_type,
                awb=awb,
                http_method="POST",
                endpoint_path=endpoint,
                payload=payload,
                shipment_id=shipment_id,
            )
            if not should_execute:
                if op.status == "succeeded":
                    logger.info(
                        "Skipping duplicate TMS write; operation already succeeded",
                        extra={
                            "operation_type": operation_type,
                            "awb": awb,
                            "idempotency_key": key,
                        },
                    )
                    return TMSWriteResult(
                        idempotency_key=key,
                        operation_id=str(op.id),
                        operation_type=operation_type,
                        awb=awb,
                        http_status=op.last_http_status,
                        response_data=op.response_summary or {},
                        deduplicated=True,
                    )
                raise TMSValidationError(
                    op.last_error_message
                    or f"Operation '{key}' previously failed permanently.",
                    status_code=op.last_http_status,
                    method="POST",
                    endpoint=endpoint,
                )
            # Commit durable IN_FLIGHT record before dispatching POST so crashes remain visible.
            await self._idempotency_service.mark_attempt_started(op, commit=True)

        try:
            status_code, data = await self._request(
                "POST",
                endpoint,
                json_body=payload,
                extra_headers={"Idempotency-Key": key},
            )
        except (TMSAuthenticationError, TMSValidationError, TMSNotFoundError) as exc:
            if self._idempotency_service is not None and op is not None:
                if exc.status_code == 409 or exc.had_ambiguous_attempt:
                    # 409 on an idempotent POST can signal an in-flight server-side duplicate;
                    # do not permanently deadlock retries for the same logical operation.
                    await self._idempotency_service.record_uncertain(
                        op,
                        error_type=type(exc).__name__,
                        error_message=exc.message,
                        http_status=exc.status_code,
                    )
                else:
                    await self._idempotency_service.record_permanent_failure(
                        op,
                        http_status=exc.status_code,
                        error_type=type(exc).__name__,
                        error_message=exc.message,
                    )
            raise
        except TMSRateLimitError as exc:
            # If no prior attempt was ambiguous, avoid hammering a rate-limited server with GET.
            if not exc.had_ambiguous_attempt:
                if self._idempotency_service is not None and op is not None:
                    await self._idempotency_service.record_retryable_failure(
                        op,
                        http_status=exc.status_code,
                        error_type=type(exc).__name__,
                        error_message=exc.message,
                    )
                raise
            return await self._handle_ambiguous_write_failure(
                exc=exc,
                op=op,
                key=key,
                operation_type=operation_type,
                awb=awb,
                endpoint=endpoint,
                payload=payload,
                verify_state=verify_state,
            )
        except (TMSNetworkError, TMSServerError) as exc:
            return await self._handle_ambiguous_write_failure(
                exc=exc,
                op=op,
                key=key,
                operation_type=operation_type,
                awb=awb,
                endpoint=endpoint,
                payload=payload,
                verify_state=verify_state,
            )

        response_dict = data if isinstance(data, dict) else {"result": data}
        if self._idempotency_service is not None and op is not None:
            await self._idempotency_service.record_success(
                op,
                http_status=status_code,
                response_data=response_dict,
            )

        return TMSWriteResult(
            idempotency_key=key,
            operation_id=str(op.id) if op is not None else None,
            operation_type=operation_type,
            awb=awb,
            http_status=status_code,
            response_data=response_dict,
        )

    async def _handle_ambiguous_write_failure(
        self,
        *,
        exc: TMSError,
        op,
        key: str,
        operation_type: str,
        awb: str,
        endpoint: str,
        payload: dict[str, Any],
        verify_state: Callable[[TMSShipmentDetail, dict[str, Any]], bool] | None,
    ) -> TMSWriteResult:
        verified_note: str | None = None
        verification_attempted = False
        if verify_state is not None:
            verification_attempted = True
            try:
                detail = await self.get_shipment(awb)
                if verify_state(detail, payload):
                    verified_note = (
                        f"Confirmed target state on GET /v1/shipments/{awb} after {type(exc).__name__}"
                    )
                    if self._idempotency_service is not None and op is not None:
                        await self._idempotency_service.record_success(
                            op,
                            http_status=None,
                            response_data={"status": detail.status, "verified": True},
                            verification_note=verified_note,
                        )
                    logger.info(
                        "Recovered ambiguous TMS write via shipment state verification",
                        extra={
                            "operation_type": operation_type,
                            "awb": awb,
                            "idempotency_key": key,
                            "error_type": type(exc).__name__,
                        },
                    )
                    return TMSWriteResult(
                        idempotency_key=key,
                        operation_id=str(op.id) if op is not None else None,
                        operation_type=operation_type,
                        awb=awb,
                        http_status=None,
                        response_data={"status": detail.status, "verified": True},
                        verified_via_get=True,
                        verification_note=verified_note,
                    )
                verified_note = (
                    f"GET /v1/shipments/{awb} did not reflect target state yet "
                    f"(status={detail.status}). Retry with same Idempotency-Key."
                )
            except TMSError as verify_exc:
                verified_note = (
                    f"Verification GET failed ({type(verify_exc).__name__}). "
                    "Outcome remains uncertain; retry with same Idempotency-Key."
                )

        if self._idempotency_service is not None and op is not None:
            await self._idempotency_service.record_uncertain(
                op,
                error_type=type(exc).__name__,
                error_message=exc.message,
                verification_note=verified_note,
                http_status=exc.status_code,
            )

        raise TMSWriteUncertainError(
            f"Write outcome uncertain for {operation_type} on {awb}; "
            "reuse the exact same idempotency key and payload to retry safely.",
            idempotency_key=key,
            operation_id=str(op.id) if op is not None else None,
            operation_type=operation_type,
            awb=awb,
            verification_attempted=verification_attempted,
            verification_note=verified_note,
            status_code=exc.status_code,
            endpoint=endpoint,
            had_ambiguous_attempt=True,
        ) from exc

    async def schedule_reattempt(
        self,
        awb: str,
        request: TMSReattemptRequest,
        *,
        idempotency_key: str | None = None,
        shipment_id=None,
    ) -> TMSWriteResult:
        """POST /v1/shipments/{awb}/reattempt with idempotency protection."""
        return await self._execute_idempotent_write(
            operation_type="reattempt",
            awb=awb,
            endpoint=f"/v1/shipments/{awb}/reattempt",
            payload=request.model_dump(),
            idempotency_key=idempotency_key,
            verify_state=_reattempt_matches,
            shipment_id=shipment_id,
        )

    async def update_address(
        self,
        awb: str,
        request: TMSAddressUpdateRequest,
        *,
        idempotency_key: str | None = None,
        shipment_id=None,
    ) -> TMSWriteResult:
        """POST /v1/shipments/{awb}/address with idempotency protection."""
        return await self._execute_idempotent_write(
            operation_type="address_update",
            awb=awb,
            endpoint=f"/v1/shipments/{awb}/address",
            payload=request.model_dump(),
            idempotency_key=idempotency_key,
            verify_state=_address_matches,
            shipment_id=shipment_id,
        )

    async def switch_to_prepaid(
        self,
        awb: str,
        *,
        idempotency_key: str | None = None,
        shipment_id=None,
    ) -> TMSWriteResult:
        """POST /v1/shipments/{awb}/payment-mode with idempotency protection."""
        req = TMSPaymentModeRequest(mode="prepaid")
        return await self._execute_idempotent_write(
            operation_type="payment_mode",
            awb=awb,
            endpoint=f"/v1/shipments/{awb}/payment-mode",
            payload=req.model_dump(),
            idempotency_key=idempotency_key,
            verify_state=_payment_mode_matches,
            shipment_id=shipment_id,
        )

    async def request_rto(
        self,
        awb: str,
        request: TMSRTORequest,
        *,
        idempotency_key: str | None = None,
        shipment_id=None,
    ) -> TMSWriteResult:
        """POST /v1/shipments/{awb}/rto with idempotency protection."""
        return await self._execute_idempotent_write(
            operation_type="rto",
            awb=awb,
            endpoint=f"/v1/shipments/{awb}/rto",
            payload=request.model_dump(),
            idempotency_key=idempotency_key,
            verify_state=_rto_matches,
            shipment_id=shipment_id,
        )

    async def opt_out(
        self,
        awb: str,
        *,
        idempotency_key: str | None = None,
        shipment_id=None,
    ) -> TMSWriteResult:
        """POST /v1/shipments/{awb}/opt-out with idempotency protection."""
        return await self._execute_idempotent_write(
            operation_type="opt_out",
            awb=awb,
            endpoint=f"/v1/shipments/{awb}/opt-out",
            payload={},
            idempotency_key=idempotency_key,
            verify_state=_opt_out_matches,
            shipment_id=shipment_id,
        )
