from __future__ import annotations

from typing import Any


class TMSError(Exception):
    """Base exception for all Dellivery TMS integration errors."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        method: str | None = None,
        endpoint: str | None = None,
        details: dict[str, Any] | None = None,
        had_ambiguous_attempt: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.method = method
        self.endpoint = endpoint
        self.details = details or {}
        self.had_ambiguous_attempt = had_ambiguous_attempt


class TMSAuthenticationError(TMSError):
    """Raised on missing API key or HTTP 401/403 authentication failures."""


class TMSRateLimitError(TMSError):
    """Raised when HTTP 429 is received and retries are exhausted or disabled."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        status_code: int | None = 429,
        method: str | None = None,
        endpoint: str | None = None,
        details: dict[str, Any] | None = None,
        had_ambiguous_attempt: bool = False,
    ) -> None:
        super().__init__(
            message,
            status_code=status_code,
            method=method,
            endpoint=endpoint,
            details=details,
            had_ambiguous_attempt=had_ambiguous_attempt,
        )
        self.retry_after_seconds = retry_after_seconds


class TMSValidationError(TMSError):
    """Raised on permanent 400/422 validation failures or domain rule rejections."""


class TMSNotFoundError(TMSError):
    """Raised when the requested shipment, NDR, or pincode returns HTTP 404."""


class TMSServerError(TMSError):
    """Raised when the TMS returns HTTP 5xx after exhausting retries."""


class TMSNetworkError(TMSError):
    """Raised on connection errors, timeouts, or transport failures."""


class TMSWriteUncertainError(TMSError):
    """Raised when a mutating TMS write may have succeeded but confirmation was lost.

    Callers MUST NOT generate a new idempotency key for the same business action;
    retry with the exact same key and payload, or inspect shipment state first.
    """

    def __init__(
        self,
        message: str,
        *,
        idempotency_key: str,
        operation_type: str,
        awb: str,
        operation_id: str | None = None,
        verification_attempted: bool = False,
        verification_note: str | None = None,
        status_code: int | None = None,
        method: str | None = "POST",
        endpoint: str | None = None,
        details: dict[str, Any] | None = None,
        had_ambiguous_attempt: bool = True,
    ) -> None:
        super().__init__(
            message,
            status_code=status_code,
            method=method,
            endpoint=endpoint,
            details=details,
            had_ambiguous_attempt=had_ambiguous_attempt,
        )
        self.idempotency_key = idempotency_key
        self.operation_id = operation_id
        self.operation_type = operation_type
        self.awb = awb
        self.verification_attempted = verification_attempted
        self.verification_note = verification_note


class TMSIdempotencyConflictError(TMSError):
    """Raised when an idempotency key is reused with a different request payload."""


class TMSOperationInFlightError(TMSError):
    """Raised when the same idempotent write is already actively executing."""
