from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.database import get_db_session

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str
    environment: str
    database: str
    tms_configured: bool


@router.get("/health", response_model=HealthResponse)
async def health_check(
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> HealthResponse:
    db_status = "ok"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        db_status = "unavailable"

    overall = "ok" if db_status == "ok" else "degraded"
    return HealthResponse(
        status=overall,
        service=settings.app_name,
        environment=settings.app_env,
        database=db_status,
        tms_configured=bool(settings.tms_api_key.get_secret_value().strip()),
    )


@router.get("/ready", response_model=HealthResponse)
async def readiness_check(
    response: Response,
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> HealthResponse:
    """Strict readiness probe returning HTTP 503 when PostgreSQL is unavailable."""
    db_status = "ok"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        db_status = "unavailable"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    overall = "ready" if db_status == "ok" else "not_ready"
    return HealthResponse(
        status=overall,
        service=settings.app_name,
        environment=settings.app_env,
        database=db_status,
        tms_configured=bool(settings.tms_api_key.get_secret_value().strip()),
    )
