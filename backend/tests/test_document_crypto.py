"""Unit tests for envelope encryption (no database required)."""

import pytest

from app.documents.crypto import (
    DocumentCipher,
    InvalidCiphertextError,
    generate_dek,
)


KEK = b"unit-test-master-kek-material-value"


def test_generate_dek_returns_fresh_256_bit_keys():
    first = generate_dek()
    second = generate_dek()

    assert len(first) == 32
    assert len(second) == 32
    assert first != second


def test_dek_wrap_round_trip_recovers_the_key():
    cipher = DocumentCipher(KEK)
    dek = generate_dek()

    wrapped = cipher.wrap_dek(dek)

    assert wrapped != dek
    assert cipher.unwrap_dek(wrapped) == dek


def test_encrypt_decrypt_round_trips_arbitrary_bytes():
    cipher = DocumentCipher(KEK)
    dek = generate_dek()
    plaintext = "身份证 110101199003074477 保密内容".encode("utf-8")

    payload = cipher.encrypt(plaintext, dek)
    assert payload != plaintext

    assert cipher.decrypt(payload, dek) == plaintext


def test_identical_plaintext_encrypts_to_distinct_ciphertext():
    cipher = DocumentCipher(KEK)
    dek = generate_dek()
    plaintext = b"repeatable-content"

    first = cipher.encrypt(plaintext, dek)
    second = cipher.encrypt(plaintext, dek)

    # Unique nonces mean identical plaintext never yields identical ciphertext.
    assert first != second
    assert cipher.decrypt(first, dek) == cipher.decrypt(second, dek) == plaintext


def test_tampered_ciphertext_is_rejected():
    cipher = DocumentCipher(KEK)
    dek = generate_dek()
    payload = bytearray(cipher.encrypt(b"authentic", dek))

    payload[-1] ^= 0x01  # flip a bit in the authentication tag

    with pytest.raises(InvalidCiphertextError):
        cipher.decrypt(bytes(payload), dek)


def test_wrong_kek_cannot_unwrap_the_dek():
    dek = generate_dek()
    wrapped = DocumentCipher(KEK).wrap_dek(dek)

    with pytest.raises(InvalidCiphertextError):
        DocumentCipher(b"a-different-master-kek").unwrap_dek(wrapped)


def test_payload_is_versioned_for_forward_compatibility():
    cipher = DocumentCipher(KEK)
    dek = generate_dek()

    payload = cipher.encrypt(b"data", dek)

    assert payload[0] == DocumentCipher.PAYLOAD_VERSION
