from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach defensive HTTP security headers and disable caching on sensitive API routes."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        path = request.url.path
        if path.startswith("/api/ops") or path.startswith("/api/eval"):
            response.headers["Cache-Control"] = "no-store"
        return response


class RequestSizeLimitMiddleware(BaseHTTPMiddleware):
    """Reject oversized request bodies with HTTP 413 to protect memory and parser safety."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int = 65_536) -> None:
        super().__init__(app)
        self._max_body_bytes = max_body_bytes

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if request.method in ("POST", "PUT", "PATCH"):
            content_length = request.headers.get("content-length")
            if content_length is not None:
                try:
                    length_int = int(content_length)
                except ValueError:
                    return JSONResponse(
                        status_code=400,
                        content={"detail": "Invalid Content-Length header."},
                    )
                if length_int > self._max_body_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={"detail": "Request body exceeds maximum allowed size."},
                    )
            else:
                # Handle chunked requests without Content-Length safely.
                body = await request.body()
                if len(body) > self._max_body_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={"detail": "Request body exceeds maximum allowed size."},
                    )
        return await call_next(request)


class APIRateLimitMiddleware(BaseHTTPMiddleware):
    """In-process per-IP sliding-window rate limiter for operator and evaluation APIs."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        ops_limit: int = 240,
        eval_limit: int = 600,
        window_seconds: float = 60.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(app)
        self._ops_limit = ops_limit
        self._eval_limit = eval_limit
        self._window = window_seconds
        self._clock = clock or time.monotonic
        self._buckets: dict[tuple[str, str], deque[float]] = {}
        self._lock = asyncio.Lock()

    def _classify_route(self, path: str) -> tuple[str, int] | None:
        if path.startswith("/api/ops"):
            return "ops", self._ops_limit
        if path.startswith("/api/eval"):
            return "eval", self._eval_limit
        return None

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if request.method == "OPTIONS":
            return await call_next(request)
        route = self._classify_route(request.url.path)
        if route is None:
            return await call_next(request)

        group, limit = route
        client_ip = request.client.host if request.client else "unknown"
        key = (group, client_ip)
        now = self._clock()
        cutoff = now - self._window

        retry_after: int | None = None
        async with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                wait = max(1.0, self._window - (now - bucket[0]))
                retry_after = int(wait) + (1 if wait > int(wait) else 0)
            else:
                bucket.append(now)

        if retry_after is not None:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please slow down and retry."},
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)
