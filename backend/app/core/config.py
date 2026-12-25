from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "dellivery-ndr-rescue"
    app_env: str = "development"
    log_level: str = "INFO"

    database_url: str = Field(
        default="postgresql+asyncpg://localhost:5432/dellivery_ndr",
        description="Async SQLAlchemy database URL for PostgreSQL.",
    )

    tms_base_url: str = Field(
        default="https://d2fx6o52qv8n2b.cloudfront.net",
        description="Base URL for the Dellivery TMS API.",
    )
    tms_api_key: SecretStr = Field(
        default=SecretStr(""),
        description="Bearer API key for authenticating against the TMS API.",
    )
    phone_hash_secret: SecretStr = Field(
        default=SecretStr(""),
        description="Optional HMAC secret for salting customer phone hashes.",
    )
    gemini_api_key: SecretStr = Field(
        default=SecretStr(""),
        description="Gemini API key for intent extraction and multilingual replies.",
    )
    gemini_model: str = Field(
        default="gemini-helium",
        description="Gemini model ID (never use legacy 1.5/2.0/2.5 models).",
    )
    gemini_timeout_seconds: float = Field(default=15.0, gt=0)
    ops_api_token: SecretStr = Field(
        default=SecretStr(""),
        description="Bearer / X-Operator-Token secret required for Operations Console endpoints.",
    )
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        description="Comma-separated allowed CORS origins for the Operations Console.",
    )
    max_request_body_bytes: int = Field(
        default=65_536,
        ge=1024,
        le=1_048_576,
        description="Maximum allowed HTTP request body size in bytes (returns 413 if exceeded).",
    )
    ops_rate_limit_requests: int = Field(
        default=240,
        ge=10,
        description="Max requests per client IP per window on /api/ops/* endpoints.",
    )
    eval_rate_limit_requests: int = Field(
        default=600,
        ge=10,
        description="Max requests per client IP per window on /api/eval/* endpoints.",
    )
    api_rate_limit_window_seconds: float = Field(
        default=60.0,
        gt=0,
        description="Sliding window duration in seconds for API rate limiting.",
    )
    tms_timeout_seconds: float = Field(default=15.0, gt=0)
    tms_max_retries: int = Field(default=4, ge=0, le=10)
    tms_retry_base_delay_seconds: float = Field(default=0.5, ge=0)
    tms_retry_max_delay_seconds: float = Field(default=15.0, gt=0)
    tms_rate_limit_requests: int = Field(default=30, ge=1)
    tms_rate_limit_window_seconds: float = Field(default=60.0, gt=0)

    def parsed_cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def safe_summary(self) -> dict[str, object]:
        """Return a non-sensitive configuration summary safe for logs/diagnostics."""
        return {
            "app_name": self.app_name,
            "app_env": self.app_env,
            "log_level": self.log_level,
            "tms_base_url": self.tms_base_url,
            "tms_api_key_configured": bool(self.tms_api_key.get_secret_value().strip()),
            "ops_api_token_configured": bool(self.ops_api_token.get_secret_value().strip()),
            "gemini_api_key_configured": bool(self.gemini_api_key.get_secret_value().strip()),
            "gemini_model": self.gemini_model,
            "tms_timeout_seconds": self.tms_timeout_seconds,
            "tms_max_retries": self.tms_max_retries,
            "tms_rate_limit_requests": self.tms_rate_limit_requests,
            "tms_rate_limit_window_seconds": self.tms_rate_limit_window_seconds,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
