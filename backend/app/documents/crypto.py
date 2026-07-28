"""Envelope encryption for stored document artifacts.

A per-document data-encryption key (DEK) protects each document's bytes with
AES-256-GCM. The DEK is itself wrapped with a master key-encryption key (KEK)
derived from configured secret material, so only the wrapped DEK is persisted
and the master key never leaves memory. Every sealed value is a self-describing
payload (version byte + nonce + AES-GCM ciphertext-with-tag) so the format can
evolve without ambiguity, and any tampering fails authentication on open.
"""

from __future__ import annotations

import hashlib
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class InvalidCiphertextError(Exception):
    """Raised when a payload fails authentication (tampering or wrong key)."""


def generate_dek() -> bytes:
    """Return a fresh random 256-bit data-encryption key."""

    return secrets.token_bytes(32)


class DocumentCipher:
    """AES-256-GCM envelope cipher keyed by a derived master KEK."""

    PAYLOAD_VERSION = 1
    _NONCE_BYTES = 12

    def __init__(self, kek_material: bytes | str) -> None:
        if isinstance(kek_material, str):
            kek_material = kek_material.encode("utf-8")
        if not kek_material:
            raise ValueError("KEK material cannot be empty")
        # Derive a fixed 32-byte AES key from arbitrary secret material so any
        # configured secret length yields a valid AES-256 key.
        self._kek = hashlib.sha256(kek_material).digest()

    def wrap_dek(self, dek: bytes) -> bytes:
        return self._seal(self._kek, dek)

    def unwrap_dek(self, wrapped: bytes) -> bytes:
        return self._open(self._kek, wrapped)

    def encrypt(self, plaintext: bytes, dek: bytes) -> bytes:
        return self._seal(dek, plaintext)

    def decrypt(self, payload: bytes, dek: bytes) -> bytes:
        return self._open(dek, payload)

    @classmethod
    def _seal(cls, key: bytes, plaintext: bytes) -> bytes:
        nonce = secrets.token_bytes(cls._NONCE_BYTES)
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, None)
        return bytes([cls.PAYLOAD_VERSION]) + nonce + ciphertext

    @classmethod
    def _open(cls, key: bytes, payload: bytes) -> bytes:
        if not payload or payload[0] != cls.PAYLOAD_VERSION:
            raise InvalidCiphertextError("Unsupported or missing payload version")
        nonce = payload[1 : 1 + cls._NONCE_BYTES]
        ciphertext = payload[1 + cls._NONCE_BYTES :]
        if len(nonce) != cls._NONCE_BYTES or not ciphertext:
            raise InvalidCiphertextError("Malformed ciphertext payload")
        try:
            return AESGCM(key).decrypt(nonce, ciphertext, None)
        except InvalidTag as exc:
            raise InvalidCiphertextError("Ciphertext failed authentication") from exc
