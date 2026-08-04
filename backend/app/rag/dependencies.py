"""FastAPI dependencies for the RAG module.

Admin endpoints require the ``is_admin`` flag read from the database (never
from the JWT, which could go stale). All reads run inside the tenant/user
transaction so the RLS policies still apply.
"""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select

from app.auth.dependencies import require_csrf_identity, require_identity
from app.auth.service import UserIdentity
from app.db.models import User
from app.db.session import database_transaction


def _require_admin(
    request: Request,
    identity: UserIdentity,
) -> UserIdentity:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(status_code=503, detail="Database is unavailable")
    with database_transaction(factory, identity.tenant_id, identity.id) as session:
        user = session.scalar(select(User).where(User.id == identity.id))
    if user is None or not user.is_admin:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return identity


def require_admin_identity(
    request: Request,
    identity: UserIdentity = Depends(require_identity),
) -> UserIdentity:
    return _require_admin(request, identity)


def require_admin_csrf_identity(
    request: Request,
    identity: UserIdentity = Depends(require_csrf_identity),
) -> UserIdentity:
    return _require_admin(request, identity)


AdminIdentity = Annotated[UserIdentity, Depends(require_admin_identity)]
AdminCsrfIdentity = Annotated[
    UserIdentity, Depends(require_admin_csrf_identity)
]
