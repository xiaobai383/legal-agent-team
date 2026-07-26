"""Cryptographic primitives for cookie authentication."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from email_validator import EmailNotValidError, validate_email
import jwt
from jwt import InvalidTokenError


_password_hasher = PasswordHasher()


@dataclass(frozen=True)
class AccessTokenClaims:
    tenant_id: UUID
    user_id: UUID
    csrf_token: str


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(encoded: str, password: str) -> bool:
    try:
        return _password_hasher.verify(encoded, password)
    except (InvalidHashError, VerificationError):
        return False


def normalize_email(value: str) -> str:
    try:
        result = validate_email(value.strip(), check_deliverability=False)
    except EmailNotValidError as exc:
        raise ValueError("Invalid email address") from exc
    return result.normalized.casefold()


def create_access_token(
    *,
    tenant_id: UUID,
    user_id: UUID,
    csrf_token: str,
    secret: str,
    issuer: str,
    audience: str,
    lifetime: timedelta,
    now: datetime | None = None,
) -> str:
    issued_at = now or datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "csrf": csrf_token,
        "type": "access",
        "jti": str(uuid4()),
        "iat": int(issued_at.timestamp()),
        "exp": int((issued_at + lifetime).timestamp()),
        "iss": issuer,
        "aud": audience,
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_access_token(
    token: str,
    *,
    secret: str,
    issuer: str,
    audience: str,
    now: datetime | None = None,
) -> AccessTokenClaims:
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            issuer=issuer,
            audience=audience,
            options={
                "require": ["sub", "tid", "csrf", "type", "jti", "iat", "exp"],
                "verify_exp": False,
            },
        )
        current = now or datetime.now(UTC)
        if payload["type"] != "access" or int(payload["exp"]) <= int(current.timestamp()):
            raise ValueError("Access token is expired or has the wrong type")
        return AccessTokenClaims(
            tenant_id=UUID(payload["tid"]),
            user_id=UUID(payload["sub"]),
            csrf_token=str(payload["csrf"]),
        )
    except (InvalidTokenError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid access token") from exc


def generate_refresh_token(tenant_id: UUID, user_id: UUID) -> str:
    return f"{tenant_id.hex}.{user_id.hex}.{secrets.token_urlsafe(48)}"


def parse_refresh_token(token: str) -> tuple[UUID, UUID]:
    try:
        tenant_hex, user_hex, secret = token.split(".", 2)
        if len(secret) < 32:
            raise ValueError
        return UUID(hex=tenant_hex), UUID(hex=user_hex)
    except (ValueError, AttributeError) as exc:
        raise ValueError("Invalid refresh token") from exc


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def verify_csrf(cookie_value: str | None, header_value: str | None) -> bool:
    if not cookie_value or not header_value:
        return False
    return hmac.compare_digest(cookie_value, header_value)

