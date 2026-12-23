from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.eval import router as eval_router
from app.api.health import router as health_router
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

    app.include_router(health_router)
    app.include_router(shipments_router)
    app.include_router(eval_router)

    # Ensure logging is configured even when app is imported directly in tests.
    configure_logging(settings.log_level)
    return app


app = create_app()
