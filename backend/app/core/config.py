from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Application configuration for infrastructure and integrations."""

    model_config = SettingsConfigDict(
        env_file=(ROOT_ENV, ".env"), env_ignore_empty=True, extra="ignore"
    )

    app_env: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    allowed_origins: str = "http://localhost:3000"

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_user: str = "codeguard"
    postgres_password: SecretStr = SecretStr("")
    postgres_db: str = "codeguard"
    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_password: SecretStr = SecretStr("")
    infra_timeout_seconds: float = 2.0
    jwt_secret: SecretStr = SecretStr("")
    jwt_access_minutes: int = 30
    jwt_refresh_days: int = 30
    github_oauth_client_id: str = ""
    github_oauth_client_secret: SecretStr = SecretStr("")
    github_oauth_redirect_uri: str = "http://localhost:3000/backend/api/v1/auth/github/callback"
    github_app_id: str = ""
    github_app_private_key_path: str = ""
    github_webhook_secret: SecretStr = SecretStr("")
    llm_provider: str = "mock"
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = "http://localhost:11434"
    default_model: str = "mock"
    embedding_model: str = "mock"
    embedding_dimensions: int = 384
    max_review_size_kb: int = Field(default=512, gt=0)
    review_timeout_seconds: float = Field(default=300.0, gt=0)
    max_token_budget: int = Field(default=8000, gt=0)

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if self.app_env == "production":
            secret = self.jwt_secret.get_secret_value()
            placeholders = {
                "",
                "change-me",
                "change-me-local-only",
                "replace-with-a-long-random-secret",
            }
            if len(secret) < 32 or secret in placeholders:
                raise ValueError("JWT_SECRET must contain at least 32 characters in production")
            if not self.redis_password.get_secret_value():
                raise ValueError("REDIS_PASSWORD is required in production")
            if not self.postgres_password.get_secret_value():
                raise ValueError("POSTGRES_PASSWORD is required in production")
        return self

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    @property
    def origins(self) -> list[str]:
        items = [o.strip() for o in self.allowed_origins.split(",") if o.strip()]
        if "*" in items:
            raise ValueError("Wildcard CORS origin is not allowed with credentials")
        return items


@lru_cache
def get_settings() -> Settings:
    return Settings()
