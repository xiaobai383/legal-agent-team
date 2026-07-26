from functools import lru_cache
from uuid import UUID

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    service_name: str = "legal-assistant-api"
    app_version: str = "0.1.0"
    environment: str = "development"
    git_sha: str = "unknown"
    database_url: str | None = None
    migration_database_url: str | None = None
    default_tenant_id: UUID = UUID("00000000-0000-0000-0000-000000000001")
    jwt_secret: SecretStr = SecretStr(
        "development-only-jwt-secret-change-before-production"
    )
    jwt_issuer: str = "legal-assistant"
    jwt_audience: str = "legal-assistant-web"
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    login_max_failures: int = 5
    login_window_minutes: int = 15
    login_block_minutes: int = 15
    access_cookie_name: str = "legal_access"
    refresh_cookie_name: str = "legal_refresh"
    csrf_cookie_name: str = "legal_csrf"
    cookie_secure: bool = False
    bootstrap_tenant_name: str = "Default Tenant"
    bootstrap_admin_email: str = "admin@example.com"
    bootstrap_admin_password: SecretStr | None = None
    bootstrap_admin_display_name: str = "Administrator"

    model_config = SettingsConfigDict(
        env_prefix="LEGAL_ASSISTANT_",
        env_file=".env",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
