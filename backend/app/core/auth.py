from __future__ import annotations

import hmac
import re
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, status

from app.core.config import Settings, get_settings

_OPERATOR_ID_RE = re.compile(r"^[A-Za-z0-9._@\-\s]{2,80}$")


@dataclass(frozen=True)
class AuthenticatedOperator:
    operator_id: str


def _extract_token(authorization: str | None, x_operator_token: str | None) -> str:
    if x_operator_token and x_operator_token.strip():
        return x_operator_token.strip()
    if authorization and authorization.strip():
        parts = authorization.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1].strip()
    return ""


async def require_operator(
    authorization: str | None = Header(default=None),
    x_operator_token: str | None = Header(default=None, alias="X-Operator-Token"),
    x_operator_id: str | None = Header(default=None, alias="X-Operator-Id"),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedOperator:
    """Authenticate an operations console operator using constant-time token comparison.

    Fails closed when `OPS_API_TOKEN` is unset or when the supplied token does not match.
    """
    expected = settings.ops_api_token.get_secret_value().strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Operations console authorization is not configured (OPS_API_TOKEN missing).",
        )

    provided = _extract_token(authorization, x_operator_token)
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing operator authorization token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    operator_id = (x_operator_id or "ops-operator").strip()
    if not _OPERATOR_ID_RE.match(operator_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Operator-Id must be 2–80 characters (letters, digits, spaces, . _ - @).",
        )

    return AuthenticatedOperator(operator_id=operator_id)
