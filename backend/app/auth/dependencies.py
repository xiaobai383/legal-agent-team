"""FastAPI authentication and CSRF dependencies."""

from dataclasses import dataclass
import hmac

from fastapi import Depends, Header, HTTPException, Request

from app.auth.security import decode_access_token, verify_csrf
from app.auth.service import AuthService, UserIdentity
from app.config import Settings


def get_auth_service(request: Request) -> AuthService:
    factory = getattr(request.app.state, "session_factory", None)
    settings = getattr(request.app.state, "settings", None)
    if factory is None or not isinstance(settings, Settings):
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return AuthService(settings, factory)


def require_identity(request: Request) -> UserIdentity:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.access_cookie_name)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")
    try:
        claims = decode_access_token(
            token,
            secret=settings.jwt_secret.get_secret_value(),
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Authentication required") from exc
    return UserIdentity(
        id=claims.user_id,
        tenant_id=claims.tenant_id,
        email="",
        display_name=None,
    )


def require_csrf_identity(
    request: Request,
    identity: UserIdentity = Depends(require_identity),
    csrf_header: str | None = Header(default=None, alias="X-CSRF-Token"),
) -> UserIdentity:
    settings: Settings = request.app.state.settings
    cookie_value = request.cookies.get(settings.csrf_cookie_name)
    access_token = request.cookies.get(settings.access_cookie_name, "")
    try:
        claims = decode_access_token(
            access_token,
            secret=settings.jwt_secret.get_secret_value(),
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Authentication required") from exc
    if (
        not verify_csrf(cookie_value, csrf_header)
        or not cookie_value
        or not hmac.compare_digest(cookie_value, claims.csrf_token)
    ):
        raise HTTPException(status_code=403, detail="CSRF validation failed")
    return identity
