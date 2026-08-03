from functools import lru_cache
from typing import Literal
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

    # --- Milestone 3: secure document processing ---------------------------
    # Master key-encryption key (KEK) for envelope encryption. Any string is
    # accepted; the crypto layer derives a 32-byte AES key from it. Defaulted
    # only for development — production must override via the environment.
    document_master_kek: SecretStr = SecretStr(
        "development-only-document-master-kek-change-before-production"
    )
    # Object storage backend. Filesystem is the default, testable-anywhere
    # provider; MinIO is opt-in behind configuration (Feature Flag).
    document_storage_backend: Literal["filesystem", "minio"] = "filesystem"
    document_storage_root: str = "var/documents"
    document_minio_endpoint: str | None = None
    document_minio_access_key: SecretStr | None = None
    document_minio_secret_key: SecretStr | None = None
    document_minio_bucket: str = "legal-documents"
    document_minio_secure: bool = True
    # OCR provider for scanned/image input. Mock is the default so the whole
    # pipeline runs and tests without heavy ML dependencies.
    document_ocr_provider: Literal["mock"] = "mock"
    # NLP-based detection is off by default; rules + checksum validators carry
    # detection in M3.
    document_nlp_enabled: bool = False
    # Upload guards.
    document_max_bytes: int = 25 * 1024 * 1024
    document_allowed_mime_types: tuple[str, ...] = (
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "text/plain",
        "text/markdown",
        "image/png",
        "image/jpeg",
    )

    model_config = SettingsConfigDict(
        env_prefix="LEGAL_ASSISTANT_",
        env_file=".env",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
