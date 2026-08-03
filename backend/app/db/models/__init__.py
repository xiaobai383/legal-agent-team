"""Tenant-owned SQLAlchemy models (aggregate exports).

Model files are split per domain so parallel milestones can add tables in
their own module without touching other domains:

- :mod:`app.db.models.identity` — Tenant, User (milestones 1-2)
- :mod:`app.db.models.chat` — Session, Message, RefreshToken, AuditEvent,
  LoginRateLimit (milestone 2)
- :mod:`app.db.models.documents` — Document, DocumentPage, DocumentPlaceholder,
  DocumentRedaction (milestone 3)

Later milestones append: corpus/rag models, orchestration models, etc.
"""

from app.db.models.chat import (
    AuditEvent,
    LoginRateLimit,
    Message,
    RefreshToken,
    Session,
)
from app.db.models.documents import (
    Document,
    DocumentPage,
    DocumentPlaceholder,
    DocumentRedaction,
)
from app.db.models.identity import Tenant, User
from app.db.models.mixins import _UUIDTimestampModel

__all__ = [
    "AuditEvent",
    "Document",
    "DocumentPage",
    "DocumentPlaceholder",
    "DocumentRedaction",
    "LoginRateLimit",
    "Message",
    "RefreshToken",
    "Session",
    "Tenant",
    "User",
    "_UUIDTimestampModel",
]
