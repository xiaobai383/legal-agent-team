from pathlib import Path
import tomllib

from pydantic import SecretStr

from app.config import Settings


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _project_dependencies() -> tuple[list[str], list[str]]:
    project = tomllib.loads((BACKEND_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return (
        project["project"]["dependencies"],
        project["project"]["optional-dependencies"]["dev"],
    )


def test_document_processing_dependencies_are_declared_in_production_boundary():
    production, development = _project_dependencies()

    assert any(item.startswith("cryptography>=") for item in production)
    assert any(item.startswith("PyMuPDF>=") for item in production)
    assert any(item.startswith("python-docx>=") for item in production)

    # Agno stays a development-only reference dependency in M3 as well.
    assert not any(item.startswith("agno") for item in production)
    assert any(item.startswith("agno") for item in development)


def test_document_dependencies_are_hash_locked_for_production():
    production_lock = (BACKEND_ROOT / "requirements.lock").read_text(encoding="utf-8").lower()

    assert "cryptography==" in production_lock
    assert "pymupdf==" in production_lock
    assert "python-docx==" in production_lock
    assert "--hash=sha256:" in production_lock


def test_settings_expose_secure_document_feature_flags_with_safe_defaults():
    settings = Settings(_env_file=None)

    # Envelope-encryption master key material is a secret, defaulted only for dev.
    assert isinstance(settings.document_master_kek, SecretStr)
    assert settings.document_master_kek.get_secret_value()

    # Storage is filesystem-by-default; MinIO is opt-in behind configuration.
    assert settings.document_storage_backend == "filesystem"
    assert settings.document_storage_root
    assert settings.document_minio_endpoint is None
    assert settings.document_minio_bucket

    # OCR defaults to the Mock provider; NLP detection is off by default.
    assert settings.document_ocr_provider == "mock"
    assert settings.document_nlp_enabled is False

    # Upload guards exist and are positive.
    assert settings.document_max_bytes > 0
    assert "application/pdf" in settings.document_allowed_mime_types


def test_settings_reject_unknown_document_storage_backend():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(_env_file=None, document_storage_backend="dropbox")
