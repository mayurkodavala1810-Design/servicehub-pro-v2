"""Application settings, loaded from environment variables (and .env files in development)."""

from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_DB_PASSWORD_MARKER = "servicehub:servicehub@"  # noqa: S105 - dev default, rejected in production
_DEV_APP_DB_PASSWORD = "servicehub_app_dev"  # noqa: S105 - dev default, rejected in production
_DEV_JWT_SECRET = "dev-only-insecure-secret-change-me-0123456789"  # noqa: S105 - rejected in production


class Settings(BaseSettings):
    # Later files win: backend/.env overrides the repo-root .env.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ServiceHub Pro"
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://servicehub:servicehub@localhost:5432/servicehub"
    # The API connects as this restricted role (not owner, no BYPASSRLS) so row-level security
    # is enforced. DATABASE_URL (owner) is used only by migrations.
    app_db_password: str = _DEV_APP_DB_PASSWORD
    app_database_url: str = (
        f"postgresql+psycopg://servicehub_app:{_DEV_APP_DB_PASSWORD}@localhost:5432/servicehub"
    )
    # Comma-separated list of allowed browser origins.
    cors_origins: str = "http://localhost:5173"
    # JWT signing key (HS256). Generate one with: python -c "import secrets;
    # print(secrets.token_urlsafe(48))"
    jwt_secret: str = _DEV_JWT_SECRET
    access_token_minutes: int = 15
    refresh_token_days: int = 7

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def _reject_unsafe_production_config(self) -> "Settings":
        if len(self.jwt_secret) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        if self.is_production:
            if _DEFAULT_DB_PASSWORD_MARKER in self.database_url:
                raise ValueError("DATABASE_URL uses the development default password in production")
            if self.app_db_password == _DEV_APP_DB_PASSWORD:
                raise ValueError("APP_DB_PASSWORD uses the development default in production")
            if _DEV_APP_DB_PASSWORD in self.app_database_url:
                raise ValueError("APP_DATABASE_URL uses the development password in production")
            if self.app_database_url == self.database_url:
                raise ValueError(
                    "APP_DATABASE_URL must differ from DATABASE_URL (RLS needs a non-owner role)"
                )
            if self.jwt_secret == _DEV_JWT_SECRET:
                raise ValueError("JWT_SECRET uses the development default in production")
            if "*" in self.cors_origin_list:
                raise ValueError("CORS_ORIGINS must not contain '*' in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
