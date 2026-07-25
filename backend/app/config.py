from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    service_name: str = "legal-assistant-api"
    app_version: str = "0.1.0"
    environment: str = "development"
    git_sha: str = "unknown"

    model_config = SettingsConfigDict(
        env_prefix="LEGAL_ASSISTANT_",
        env_file=".env",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
