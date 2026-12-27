"""Runtime configuration. Every value comes from the environment (prefix ``WANGER_``)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="WANGER_", env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://wanger:wanger@localhost:5432/wanger"
    # Connections per process. All processes together must stay below max_connections of PostgreSQL (100 by default).
    database_pool: int = Field(default=20, ge=3, le=200)
    redis_url: str | None = None
    secret_key: str = "development-only-secret-change-me-please"  # noqa: S105 - refused in production
    public_url: str = "http://localhost:5173"
    allowed_origins: list[str] = ["http://localhost:5173"]
    trusted_proxy_hops: int = 0

    session_days: int = 14
    session_idle_hours: int = 72
    cookie_name: str = "wanger_session"

    storage_backend: Literal["local", "s3"] = "local"
    storage_path: Path = Path(".data/files")
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_region: str = "auto"
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    max_upload_mb: int = 200

    antivirus_host: str | None = None  # clamd; see docs/SECURITY_ARCHITECTURE.md
    antivirus_port: int = 3310
    antivirus_timeout_seconds: float = 60

    metrics_token: str | None = None  # /api/v1/metrics answers only when this is set

    smtp_host: str | None = None
    smtp_port: int = 587
    # starttls: port 587; tls: port 465; none: only for a mail server on the same machine
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "Wanger Build <no-reply@localhost>"

    rate_limit_enabled: bool = True
    auth_attempts_per_minute: int = 10
    # Failed sign-ins against one account from all unknown addresses together, per 15 minutes.
    auth_failures_per_account: int = 30
    api_requests_per_minute: int = 1200

    ai_provider: Literal["disabled", "local", "mock", "openai_compatible"] = "local"
    ai_base_url: str | None = None
    ai_api_key: str | None = None
    ai_model: str | None = None
    ai_timeout_seconds: float = 45
    ai_retries: int = Field(default=2, ge=0, le=5)
    ai_requests_per_day: int = 200
    ai_requests_per_minute_per_user: int = 10
    ai_redact_contacts: bool = True  # e-mail addresses and phone numbers are masked before text leaves the server
    # Prices per million tokens in the currency of your provider's bill. With a monthly limit they cap the spend.
    ai_input_price: float = 0
    ai_output_price: float = 0
    ai_cost_per_month: float | None = None
    ai_tokens_per_month: int = 2_000_000

    webhook_allow_private_networks: bool = False
    # Optional JSON override of plan limits, see wanger/core/entitlements.py
    default_plan: str = "open"
    plan_overrides: dict[str, dict[str, int | bool | None]] = Field(default_factory=dict)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @model_validator(mode="after")
    def _refuse_unsafe_production(self) -> "Settings":
        if self.is_production:
            if self.secret_key.startswith("development-only") or len(self.secret_key) < 32:
                raise ValueError("WANGER_SECRET_KEY must be a unique value of at least 32 characters")
            if not self.public_url.startswith("https://"):
                raise ValueError("WANGER_PUBLIC_URL must use https in production")
            if self.metrics_token is not None and len(self.metrics_token) < 24:
                raise ValueError("WANGER_METRICS_TOKEN must have at least 24 characters")
            if self.webhook_allow_private_networks:
                raise ValueError("Webhooks to private networks cannot be enabled in production")
        if self.storage_backend == "s3" and not self.s3_bucket:
            raise ValueError("WANGER_S3_BUCKET is required for the s3 storage backend")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
