"""Cookie-based authentication API."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, Security

from app.auth.dependencies import (
    csrf_cookie_scheme,
    csrf_header_scheme,
    get_auth_service,
    refresh_cookie_scheme,
    require_csrf_identity,
    require_identity,
)
from app.auth.schemas import AuthResponse, LoginRequest, UserResponse
from app.auth.service import (
    AuthBundle,
    AuthenticationError,
    AuthService,
    UserIdentity,
)
from app.config import Settings


router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


def _response(bundle: AuthBundle) -> AuthResponse:
    return AuthResponse(
        user=UserResponse(
            id=bundle.user.id,
            email=bundle.user.email,
            display_name=bundle.user.display_name,
        )
    )


def _set_auth_cookies(response: Response, bundle: AuthBundle, settings: Settings) -> None:
    response.set_cookie(
        settings.access_cookie_name,
        bundle.access_token,
        max_age=settings.access_token_minutes * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        settings.refresh_cookie_name,
        bundle.refresh_token,
        max_age=settings.refresh_token_days * 24 * 60 * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/api/v1/auth",
    )
    response.set_cookie(
        settings.csrf_cookie_name,
        bundle.csrf_token,
        max_age=settings.refresh_token_days * 24 * 60 * 60,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(settings.access_cookie_name, path="/")
    response.delete_cookie(settings.refresh_cookie_name, path="/api/v1/auth")
    response.delete_cookie(settings.csrf_cookie_name, path="/")


def _raise_http(error: AuthenticationError) -> None:
    detail = "Too many login attempts" if error.status_code == 429 else "Authentication failed"
    if error.status_code == 403:
        detail = "CSRF validation failed"
    raise HTTPException(status_code=error.status_code, detail=detail) from error


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthResponse:
    source = request.client.host if request.client else "unknown"
    try:
        bundle = service.login(payload.email, payload.password, source)
    except AuthenticationError as exc:
        _raise_http(exc)
    _set_auth_cookies(response, bundle, request.app.state.settings)
    return _response(bundle)


@router.post("/refresh", response_model=AuthResponse)
def refresh(
    request: Request,
    response: Response,
    csrf_header: Annotated[str | None, Security(csrf_header_scheme)] = None,
    documented_refresh_cookie: Annotated[
        str | None, Security(refresh_cookie_scheme)
    ] = None,
    documented_csrf_cookie: Annotated[
        str | None, Security(csrf_cookie_scheme)
    ] = None,
    service: AuthService = Depends(get_auth_service),
) -> AuthResponse:
    settings: Settings = request.app.state.settings
    try:
        bundle = service.refresh(
            request.cookies.get(settings.refresh_cookie_name),
            request.cookies.get(settings.csrf_cookie_name),
            csrf_header,
        )
    except AuthenticationError as exc:
        _raise_http(exc)
    _set_auth_cookies(response, bundle, settings)
    return _response(bundle)


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    identity: UserIdentity = Depends(require_csrf_identity),
    service: AuthService = Depends(get_auth_service),
    csrf_header: Annotated[str | None, Security(csrf_header_scheme)] = None,
) -> Response:
    settings: Settings = request.app.state.settings
    try:
        service.logout(
            identity,
            request.cookies.get(settings.refresh_cookie_name),
            request.cookies.get(settings.csrf_cookie_name),
            csrf_header,
        )
    except AuthenticationError as exc:
        _raise_http(exc)
    _clear_auth_cookies(response, settings)
    response.status_code = 204
    return response


@router.get("/me", response_model=UserResponse)
def me(
    identity: UserIdentity = Depends(require_identity),
    service: AuthService = Depends(get_auth_service),
) -> UserResponse:
    try:
        user = service.get_user(identity)
    except AuthenticationError as exc:
        _raise_http(exc)
    return UserResponse(id=user.id, email=user.email, display_name=user.display_name)
