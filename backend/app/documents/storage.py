"""Object storage abstraction for encrypted document artifacts.

Artifacts are opaque, already-encrypted blobs addressed by a tenant/document
scoped key. The filesystem backend is the default and needs no external
services; MinIO is opt-in and imported lazily so its client library is only
required when actually configured.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable
from uuid import UUID

from app.config import Settings


class ObjectNotFoundError(Exception):
    """Raised when a requested object key does not exist."""


def build_object_key(tenant_id: UUID, document_id: UUID, artifact: str) -> str:
    """Return the canonical, tenant/document-scoped storage key."""

    return f"{tenant_id}/{document_id}/{artifact}"


@runtime_checkable
class ObjectStore(Protocol):
    def put(self, key: str, blob: bytes) -> None: ...

    def get(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...


def _validate_key(key: str) -> None:
    if not key:
        raise ValueError("Object key cannot be empty")
    if key.startswith("/") or key.startswith("\\"):
        raise ValueError("Object key must be relative")
    if ".." in key.replace("\\", "/").split("/"):
        raise ValueError("Object key must not traverse directories")
    if "\\" in key:
        raise ValueError("Object key must use forward slashes")


class FilesystemObjectStore:
    """Stores blobs as files under a root directory, one file per key."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root).resolve()

    def _resolve(self, key: str) -> Path:
        _validate_key(key)
        target = (self._root / key).resolve()
        # Defence in depth: ensure the resolved path stays under the root even
        # if validation missed an exotic traversal form.
        if self._root != target and self._root not in target.parents:
            raise ValueError("Object key escapes the storage root")
        return target

    def put(self, key: str, blob: bytes) -> None:
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)

    def get(self, key: str) -> bytes:
        target = self._resolve(key)
        try:
            return target.read_bytes()
        except FileNotFoundError as exc:
            raise ObjectNotFoundError(key) from exc

    def delete(self, key: str) -> None:
        target = self._resolve(key)
        target.unlink(missing_ok=True)


class MinioObjectStore:
    """MinIO/S3-compatible object store (optional backend)."""

    def __init__(self, settings: Settings) -> None:
        try:
            from minio import Minio
        except ModuleNotFoundError as exc:  # pragma: no cover - optional dep
            raise RuntimeError(
                "MinIO backend requires the 'minio' package to be installed"
            ) from exc
        if not settings.document_minio_endpoint:
            raise RuntimeError("MinIO backend requires document_minio_endpoint")
        access = settings.document_minio_access_key
        secret = settings.document_minio_secret_key
        self._bucket = settings.document_minio_bucket
        self._client = Minio(
            settings.document_minio_endpoint,
            access_key=access.get_secret_value() if access else None,
            secret_key=secret.get_secret_value() if secret else None,
            secure=settings.document_minio_secure,
        )

    def put(self, key: str, blob: bytes) -> None:  # pragma: no cover - needs MinIO
        import io

        _validate_key(key)
        self._client.put_object(self._bucket, key, io.BytesIO(blob), length=len(blob))

    def get(self, key: str) -> bytes:  # pragma: no cover - needs MinIO
        from minio.error import S3Error

        _validate_key(key)
        try:
            response = self._client.get_object(self._bucket, key)
        except S3Error as exc:
            raise ObjectNotFoundError(key) from exc
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def delete(self, key: str) -> None:  # pragma: no cover - needs MinIO
        _validate_key(key)
        self._client.remove_object(self._bucket, key)


def get_object_store(settings: Settings) -> ObjectStore:
    """Return the configured object store; filesystem by default."""

    if settings.document_storage_backend == "minio":
        return MinioObjectStore(settings)
    return FilesystemObjectStore(settings.document_storage_root)
