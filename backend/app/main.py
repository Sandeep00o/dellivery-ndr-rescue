from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.eval import router as eval_router
from app.api.health import router as health_router
from app.api.ops import router as ops_router
from app.api.shipments import router as shipments_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.middleware import (
    APIRateLimitMiddleware,
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.db.database import dispose_engine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:  # noqa: ARG001
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("Application starting", extra={"config": settings.safe_summary()})
    try:
        yield
    finally:
        await dispose_engine()
        logger.info("Application stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Dellivery NDR Rescue API",
        version="0.1.0",
        description="Foundation, multilingual NDR conversation agent, TMS write-back, and Operations Console API.",
        lifespan=lifespan,
    )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # Never expose stack traces, SQL queries, or credentials in HTTP error responses.
        logger.error(
            "Unhandled server exception",
            extra={"path": request.url.path, "error_type": type(exc).__name__},
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error."},
        )

    app.add_middleware(
        APIRateLimitMiddleware,
        ops_limit=settings.ops_rate_limit_requests,
        eval_limit=settings.eval_rate_limit_requests,
        window_seconds=settings.api_rate_limit_window_seconds,
    )
    app.add_middleware(
        RequestSizeLimitMiddleware,
        max_body_bytes=settings.max_request_body_bytes,
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.parsed_cors_origins(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Operator-Token", "X-Operator-Id"],
    )

    app.include_router(health_router)
    app.include_router(shipments_router)
    app.include_router(eval_router)
    app.include_router(ops_router)

    # Ensure logging is configured even when app is imported directly in tests.
    configure_logging(settings.log_level)
    return app


app = create_app()
