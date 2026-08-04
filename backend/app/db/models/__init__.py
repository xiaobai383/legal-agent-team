"""Tenant-owned SQLAlchemy models (aggregate exports).

Model files are split per domain so parallel milestones can add tables in
their own module without touching other domains:

- :mod:`app.db.models.identity` — Tenant, User (milestones 1-2)
- :mod:`app.db.models.chat` — Session, Message, RefreshToken, AuditEvent,
  LoginRateLimit (milestone 2)
- :mod:`app.db.models.documents` — Document, DocumentPage, DocumentPlaceholder,
  DocumentRedaction (milestone 3)
- :mod:`app.db.models.corpus` — LegalCorpusRecord (milestone 4)
- :mod:`app.db.models.orchestrator` — Run, Stage, AgentTask, BlackboardEntry,
  Review, RunEvent (milestone 5)

Later milestones append: agent models, etc.
"""

from app.db.models.chat import (
    AuditEvent,
    LoginRateLimit,
    Message,
    RefreshToken,
    Session,
)
from app.db.models.corpus import LegalCorpusRecord
from app.db.models.documents import (
    Document,
    DocumentPage,
    DocumentPlaceholder,
    DocumentRedaction,
)
from app.db.models.identity import Tenant, User
from app.db.models.mixins import _UUIDTimestampModel
from app.db.models.orchestrator import (
    AgentTask,
    BlackboardEntry,
    Review,
    Run,
    RunEvent,
    Stage,
)

__all__ = [
    "AgentTask",
    "AuditEvent",
    "BlackboardEntry",
    "Document",
    "DocumentPage",
    "DocumentPlaceholder",
    "DocumentRedaction",
    "LegalCorpusRecord",
    "LoginRateLimit",
    "Message",
    "RefreshToken",
    "Review",
    "Run",
    "RunEvent",
    "Session",
    "Stage",
    "Tenant",
    "User",
    "_UUIDTimestampModel",
]
