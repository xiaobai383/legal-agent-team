"""FastAPI authentication and CSRF dependencies."""

from dataclasses import dataclass
import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyCookie, APIKeyHeader

from app.auth.security import decode_access_token, verify_csrf
from app.auth.service import AuthService, UserIdentity
from app.config import Settings


access_cookie_scheme = APIKeyCookie(
    name="legal_access", scheme_name="AccessCookie", auto_error=False
)
refresh_cookie_scheme = APIKeyCookie(
    name="legal_refresh", scheme_name="RefreshCookie", auto_error=False
)
csrf_cookie_scheme = APIKeyCookie(
    name="legal_csrf", scheme_name="CsrfCookie", auto_error=False
)
csrf_header_scheme = APIKeyHeader(
    name="X-CSRF-Token", scheme_name="CsrfHeader", auto_error=False
)


def get_auth_service(request: Request) -> AuthService:
    factory = getattr(request.app.state, "session_factory", None)
    settings = getattr(request.app.state, "settings", None)
    if factory is None or not isinstance(settings, Settings):
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return AuthService(settings, factory)


def require_identity(
    request: Request,
    documented_access_cookie: Annotated[
        str | None, Security(access_cookie_scheme)
    ] = None,
) -> UserIdentity:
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
    documented_csrf_cookie: Annotated[
        str | None, Security(csrf_cookie_scheme)
    ] = None,
    csrf_header: Annotated[str | None, Security(csrf_header_scheme)] = None,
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
