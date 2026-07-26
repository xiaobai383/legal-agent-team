"""Session persistence and bounded multi-turn context assembly."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

from app.auth.service import UserIdentity
from app.db.models import AuditEvent, Message, Session as LegalSession
from app.db.session import database_transaction


class SessionNotFoundError(Exception):
    pass


@dataclass(frozen=True)
class ContextMessage:
    id: UUID
    role: str
    redacted_content: str


@dataclass(frozen=True)
class ConversationContext:
    summary: str | None
    messages: tuple[ContextMessage, ...]


class SessionService:
    CONTEXT_MESSAGE_LIMIT = 12

    def __init__(self, session_factory: sessionmaker[OrmSession]) -> None:
        self.session_factory = session_factory

    def create(self, identity: UserIdentity, title: str) -> LegalSession:
        normalized_title = self._normalize_title(title)
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            conversation = LegalSession(
                tenant_id=identity.tenant_id,
                user_id=identity.id,
                title=normalized_title,
            )
            database.add(conversation)
            database.flush()
            self._audit(
                database,
                identity,
                "session.created",
                {"session_id": str(conversation.id)},
            )
            database.expunge(conversation)
            return conversation

    def list(
        self,
        identity: UserIdentity,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[LegalSession]:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            rows = list(
                database.scalars(
                    select(LegalSession)
                    .order_by(LegalSession.updated_at.desc(), LegalSession.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            for row in rows:
                database.expunge(row)
            return rows

    def rename(
        self,
        identity: UserIdentity,
        session_id: UUID,
        title: str,
    ) -> LegalSession:
        normalized_title = self._normalize_title(title)
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            conversation = self._get_owned(database, session_id, lock=True)
            conversation.title = normalized_title
            conversation.updated_at = datetime.now(UTC)
            self._audit(
                database,
                identity,
                "session.renamed",
                {"session_id": str(session_id)},
            )
            database.flush()
            database.expunge(conversation)
            return conversation

    def delete(self, identity: UserIdentity, session_id: UUID) -> None:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            conversation = self._get_owned(database, session_id, lock=True)
            database.delete(conversation)
            self._audit(
                database,
                identity,
                "session.deleted",
                {"session_id": str(session_id)},
            )

    def list_messages(
        self,
        identity: UserIdentity,
        session_id: UUID,
        *,
        limit: int = 200,
        offset: int = 0,
    ) -> list[Message]:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            self._get_owned(database, session_id)
            rows = list(
                database.scalars(
                    select(Message)
                    .where(Message.session_id == session_id)
                    .order_by(Message.sequence.asc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            for row in rows:
                database.expunge(row)
            return rows

    def append_message(
        self,
        identity: UserIdentity,
        session_id: UUID,
        *,
        role: str,
        redacted_content: str,
    ) -> Message:
        if role not in {"system", "user", "assistant", "tool"}:
            raise ValueError("Unsupported message role")
        content = redacted_content.strip()
        if not content:
            raise ValueError("Message content cannot be empty")
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            conversation = self._get_owned(database, session_id, lock=True)
            sequence = (
                database.scalar(
                    select(func.coalesce(func.max(Message.sequence), 0)).where(
                        Message.session_id == session_id
                    )
                )
                or 0
            ) + 1
            message = Message(
                tenant_id=identity.tenant_id,
                user_id=identity.id,
                session_id=session_id,
                role=role,
                sequence=sequence,
                redacted_content=content,
            )
            database.add(message)
            conversation.updated_at = datetime.now(UTC)
            database.flush()
            database.expunge(message)
            return message

    def update_summary(
        self,
        identity: UserIdentity,
        session_id: UUID,
        *,
        summary: str,
        through_message_id: UUID,
    ) -> None:
        content = summary.strip()
        if not content:
            raise ValueError("Summary cannot be empty")
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            conversation = self._get_owned(database, session_id, lock=True)
            message = database.scalar(
                select(Message).where(
                    Message.id == through_message_id,
                    Message.session_id == session_id,
                )
            )
            if message is None:
                raise SessionNotFoundError
            conversation.summary = content
            conversation.summary_through_message_id = through_message_id
            conversation.updated_at = datetime.now(UTC)

    def build_context(
        self,
        identity: UserIdentity,
        session_id: UUID,
    ) -> ConversationContext:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            conversation = self._get_owned(database, session_id)
            minimum_sequence = 0
            if conversation.summary_through_message_id is not None:
                minimum_sequence = (
                    database.scalar(
                        select(Message.sequence).where(
                            Message.id == conversation.summary_through_message_id,
                            Message.session_id == session_id,
                        )
                    )
                    or 0
                )
            recent = list(
                database.scalars(
                    select(Message)
                    .where(
                        Message.session_id == session_id,
                        Message.sequence > minimum_sequence,
                        Message.role.in_(("user", "assistant")),
                    )
                    .order_by(Message.sequence.desc())
                    .limit(self.CONTEXT_MESSAGE_LIMIT)
                )
            )
            recent.reverse()
            return ConversationContext(
                summary=conversation.summary,
                messages=tuple(
                    ContextMessage(
                        id=message.id,
                        role=message.role,
                        redacted_content=message.redacted_content,
                    )
                    for message in recent
                ),
            )

    @staticmethod
    def _normalize_title(title: str) -> str:
        normalized = title.strip()
        if not normalized:
            raise ValueError("Session title cannot be empty")
        return normalized

    @staticmethod
    def _get_owned(
        database: OrmSession,
        session_id: UUID,
        *,
        lock: bool = False,
    ) -> LegalSession:
        statement = select(LegalSession).where(LegalSession.id == session_id)
        if lock:
            statement = statement.with_for_update()
        conversation = database.scalar(statement)
        if conversation is None:
            raise SessionNotFoundError
        return conversation

    @staticmethod
    def _audit(
        database: OrmSession,
        identity: UserIdentity,
        event_type: str,
        event_data: dict[str, object],
    ) -> None:
        database.add(
            AuditEvent(
                tenant_id=identity.tenant_id,
                user_id=identity.id,
                event_type=event_type,
                event_data=event_data,
            )
        )
