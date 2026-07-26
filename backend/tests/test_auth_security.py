from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from app.auth.security import (
    AccessTokenClaims,
    create_access_token,
    decode_access_token,
    generate_csrf_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    normalize_email,
    parse_refresh_token,
    verify_csrf,
    verify_password,
)


TENANT_ID = UUID("00000000-0000-0000-0000-000000000001")
USER_ID = UUID("00000000-0000-0000-0000-000000000002")
JWT_SECRET = "test-jwt-secret-that-is-longer-than-thirty-two-bytes"


def test_passwords_use_argon2id_and_reject_wrong_value():
    encoded = hash_password("correct horse battery staple")

    assert encoded.startswith("$argon2id$")
    assert "correct horse" not in encoded
    assert verify_password(encoded, "correct horse battery staple") is True
    assert verify_password(encoded, "wrong password") is False


def test_email_is_normalized_and_invalid_addresses_are_rejected():
    assert normalize_email("  Admin@Example.COM ") == "admin@example.com"

    with pytest.raises(ValueError):
        normalize_email("not-an-email")


def test_access_token_round_trips_scoped_claims():
    now = datetime(2026, 7, 26, 7, 0, tzinfo=UTC)
    token = create_access_token(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        csrf_token="csrf-value",
        secret=JWT_SECRET,
        issuer="legal-assistant",
        audience="legal-assistant-web",
        lifetime=timedelta(minutes=15),
        now=now,
    )

    claims = decode_access_token(
        token,
        secret=JWT_SECRET,
        issuer="legal-assistant",
        audience="legal-assistant-web",
        now=now + timedelta(minutes=1),
    )

    assert claims == AccessTokenClaims(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        csrf_token="csrf-value",
    )


def test_access_token_rejects_expiry_and_wrong_audience():
    now = datetime(2026, 7, 26, 7, 0, tzinfo=UTC)
    token = create_access_token(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        csrf_token="csrf-value",
        secret=JWT_SECRET,
        issuer="legal-assistant",
        audience="legal-assistant-web",
        lifetime=timedelta(seconds=30),
        now=now,
    )

    with pytest.raises(ValueError):
        decode_access_token(
            token,
            secret=JWT_SECRET,
            issuer="legal-assistant",
            audience="other-client",
            now=now + timedelta(seconds=1),
        )
    with pytest.raises(ValueError):
        decode_access_token(
            token,
            secret=JWT_SECRET,
            issuer="legal-assistant",
            audience="legal-assistant-web",
            now=now + timedelta(minutes=1),
        )


def test_refresh_tokens_are_scoped_and_only_hashes_need_storage():
    token = generate_refresh_token(TENANT_ID, USER_ID)

    assert parse_refresh_token(token) == (TENANT_ID, USER_ID)
    assert hash_token(token) == hash_token(token)
    assert token not in hash_token(token)

    with pytest.raises(ValueError):
        parse_refresh_token("invalid")


def test_csrf_requires_matching_nonempty_values():
    token = generate_csrf_token()

    assert len(token) >= 32
    assert verify_csrf(token, token) is True
    assert verify_csrf(token, "wrong") is False
    assert verify_csrf("", "") is False

