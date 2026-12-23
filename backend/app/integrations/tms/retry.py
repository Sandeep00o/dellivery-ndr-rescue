from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


@dataclass(frozen=True)
class RetryPolicy:
    """Configuration for TMS retry and exponential backoff behavior."""

    max_retries: int = 4
    base_delay_seconds: float = 0.5
    max_delay_seconds: float = 15.0
    jitter_ratio: float = 0.25
    respect_retry_after: bool = True


def is_retryable_status(status_code: int) -> bool:
    """Only retry HTTP 408, 429, and transient 5xx server failures."""
    return status_code in (408, 429) or 500 <= status_code < 600


def parse_retry_after(header_value: str | None) -> float | None:
    """Parse HTTP Retry-After header (delay-seconds or HTTP-date per RFC 9110)."""
    if not header_value:
        return None
    raw = header_value.strip()
    if not raw:
        return None

    try:
        seconds = float(raw)
        if not math.isfinite(seconds):
            return None
        return max(0.0, seconds)
    except ValueError:
        pass

    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(tz=timezone.utc)).total_seconds()
        return max(0.0, delta)
    except (TypeError, ValueError):
        return None


def compute_backoff_delay(
    attempt: int,
    policy: RetryPolicy,
    *,
    retry_after_seconds: float | None = None,
    rng: random.Random | None = None,
) -> float:
    """Compute retry delay with exponential backoff and bounded jitter.

    `attempt` is 1-indexed (1 = first retry after the initial request fails).
    When `retry_after_seconds` is supplied and respected, it takes precedence
    so we honor the server's instruction.
    """
    if policy.respect_retry_after and retry_after_seconds is not None:
        return max(0.0, retry_after_seconds)

    if attempt < 1:
        attempt = 1

    exp_delay = min(policy.max_delay_seconds, policy.base_delay_seconds * (2 ** (attempt - 1)))
    if policy.jitter_ratio <= 0 or exp_delay <= 0:
        return exp_delay

    random_source = rng or random
    jitter_range = exp_delay * policy.jitter_ratio
    jittered = exp_delay + random_source.uniform(-jitter_range, jitter_range)
    return max(0.0, min(policy.max_delay_seconds, jittered))