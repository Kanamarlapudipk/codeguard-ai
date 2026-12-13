from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Only settings used today; later days add their own."""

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
