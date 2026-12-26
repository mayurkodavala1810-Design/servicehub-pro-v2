import pytest
from pydantic import ValidationError

from app.core.config import Settings

PROD_OK = {
    "environment": "production",
    "database_url": "postgresql+psycopg://owner:owner-secret-1@db:5432/app",
    "app_database_url": "postgresql+psycopg://servicehub_app:app-secret-123@db:5432/app",
    "app_db_password": "app-secret-123",
    "cors_origins": "https://servicehub.example",
    "jwt_secret": "x" * 40,
}


def prod(**overrides) -> Settings:
    return Settings(**{**PROD_OK, **overrides}, _env_file=None)


def test_cors_origins_are_split_and_trimmed():
    settings = Settings(cors_origins="http://a.test, http://b.test ,", _env_file=None)
    assert settings.cors_origin_list == ["http://a.test", "http://b.test"]


def test_production_accepts_safe_config():
    assert prod().is_production


@pytest.mark.parametrize(
    "override",
    [
        {"database_url": "postgresql+psycopg://servicehub:servicehub@db:5432/app"},
        {"cors_origins": "*"},
        {"jwt_secret": "dev-only-insecure-secret-change-me-0123456789"},
        {"app_db_password": "servicehub_app_dev"},
        {"app_database_url": "postgresql+psycopg://servicehub_app:servicehub_app_dev@db/app"},
        {"app_database_url": PROD_OK["database_url"]},  # must be a different (non-owner) role
    ],
    ids=[
        "default-db-password",
        "wildcard-cors",
        "default-jwt-secret",
        "default-app-password",
        "default-app-url",
        "app-url-equals-owner-url",
    ],
)
def test_production_rejects_unsafe_config(override):
    with pytest.raises(ValidationError):
        prod(**override)


def test_short_jwt_secret_is_rejected_in_any_environment():
    with pytest.raises(ValidationError):
        Settings(jwt_secret="too-short", _env_file=None)
