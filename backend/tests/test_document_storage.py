"""Unit tests for the object-storage abstraction (no external services)."""

from uuid import uuid4

import pytest

from app.config import Settings
from app.documents.storage import (
    FilesystemObjectStore,
    ObjectNotFoundError,
    build_object_key,
    get_object_store,
)


def test_build_object_key_is_tenant_and_document_scoped():
    tenant = uuid4()
    document = uuid4()

    key = build_object_key(tenant, document, "ciphertext")

    assert key == f"{tenant}/{document}/ciphertext"


def test_filesystem_store_round_trips_opaque_blobs(tmp_path):
    store = FilesystemObjectStore(tmp_path)
    key = build_object_key(uuid4(), uuid4(), "ciphertext")
    blob = b"\x01encrypted-bytes\x00"

    store.put(key, blob)

    assert store.get(key) == blob


def test_filesystem_store_delete_removes_the_blob(tmp_path):
    store = FilesystemObjectStore(tmp_path)
    key = build_object_key(uuid4(), uuid4(), "ciphertext")
    store.put(key, b"bytes")

    store.delete(key)

    with pytest.raises(ObjectNotFoundError):
        store.get(key)


def test_filesystem_store_missing_key_raises(tmp_path):
    store = FilesystemObjectStore(tmp_path)

    with pytest.raises(ObjectNotFoundError):
        store.get("nonexistent/key/artifact")


def test_filesystem_store_delete_is_idempotent(tmp_path):
    store = FilesystemObjectStore(tmp_path)

    # Deleting an absent key must not raise so cascade cleanup stays simple.
    store.delete("never/written/artifact")


@pytest.mark.parametrize(
    "malicious",
    [
        "../escape",
        "tenant/../../etc/passwd",
        "/absolute/path",
        "..\\windows\\escape",
    ],
)
def test_filesystem_store_refuses_path_traversal(tmp_path, malicious):
    store = FilesystemObjectStore(tmp_path)

    with pytest.raises(ValueError):
        store.put(malicious, b"payload")


def test_factory_returns_filesystem_store_by_default(tmp_path):
    settings = Settings(_env_file=None, document_storage_root=str(tmp_path))

    store = get_object_store(settings)

    assert isinstance(store, FilesystemObjectStore)


def test_factory_builds_minio_only_when_configured(tmp_path):
    settings = Settings(
        _env_file=None,
        document_storage_backend="minio",
        document_minio_endpoint="localhost:9000",
        document_minio_access_key="access",
        document_minio_secret_key="secret",
    )

    try:
        import minio  # noqa: F401
    except ModuleNotFoundError:
        # MinIO is an optional dependency; without it the factory must fail
        # loudly rather than silently degrade.
        with pytest.raises(RuntimeError):
            get_object_store(settings)
    else:
        from app.documents.storage import MinioObjectStore

        assert isinstance(get_object_store(settings), MinioObjectStore)
