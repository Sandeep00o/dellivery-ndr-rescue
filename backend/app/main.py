from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.eval import router as eval_router
from app.api.health import router as health_router
from app.api.ops import router as ops_router
from app.api.shipments import router as shipments_router
from app.core.config import get_settings
from app.core.logging import configure_logging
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
        description="Foundation and TMS integration service for Dellivery NDR Rescue.",
        lifespan=lifespan,
    )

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
