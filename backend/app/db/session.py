"""SQLAlchemy engine and transaction helpers."""

from contextlib import contextmanager
from typing import Iterator
from uuid import UUID

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker


def create_database_engine(database_url: str) -> Engine:
    return create_engine(
        database_url,
        pool_pre_ping=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[OrmSession]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@contextmanager
def database_transaction(
    session_factory: sessionmaker[OrmSession],
    tenant_id: UUID,
    user_id: UUID | None = None,
) -> Iterator[OrmSession]:
    """Run one transaction with tenant and user identity scoped to this transaction."""

    with session_factory() as session:
        with session.begin():
            session.execute(
                text("SELECT set_config('app.tenant_id', :value, true)"),
                {"value": str(tenant_id)},
            )
            session.execute(
                text("SELECT set_config('app.user_id', :value, true)"),
                {"value": str(user_id) if user_id is not None else ""},
            )
            yield session
