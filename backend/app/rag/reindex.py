"""Command-line corpus reindex: ``python -m app.rag.reindex``.

Usage:

    python -m app.rag.reindex [--corpus-dir PATH] [--knowledge-dir PATH]

Reads legacy law text files, parses them into versioned article records,
persists them and indexes their embeddings into Qdrant. The importing
identity is the bootstrap administrator (default tenant + admin email from
settings); the BGE backend downloads model weights on first use.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.auth.service import UserIdentity
from app.config import get_settings
from app.db.models import User
from app.db.session import (
    create_database_engine,
    create_session_factory,
    database_transaction,
)
from app.rag.encoders import build_reranker, build_text_encoder
from app.rag.service import RagService
from app.rag.vectorstore import QdrantVectorStore


logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_KNOWLEDGE_DIR = REPO_ROOT / "legal_agent_team" / "legal_knowledge"
DEFAULT_CORPUS_DIR = REPO_ROOT / "legal_corpus"


def _admin_identity(settings) -> UserIdentity:
    if not settings.database_url:
        raise RuntimeError("LEGAL_ASSISTANT_DATABASE_URL is required")
    engine = create_database_engine(settings.database_url)
    try:
        factory = create_session_factory(engine)
        with database_transaction(
            factory, settings.default_tenant_id
        ) as session:
            user = session.scalar(
                select(User).where(User.email == settings.bootstrap_admin_email)
            )
    finally:
        engine.dispose()
    if user is None:
        raise RuntimeError("Bootstrap administrator not found")
    return UserIdentity(
        id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        display_name=user.display_name,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Reindex the legal corpus")
    parser.add_argument(
        "--corpus-dir",
        default=str(DEFAULT_CORPUS_DIR),
        help="Directory with corpus .txt files (default: repo legal_corpus/)",
    )
    parser.add_argument(
        "--knowledge-dir",
        default=str(DEFAULT_KNOWLEDGE_DIR),
        help="Legacy knowledge directory (default: legal_agent_team/legal_knowledge/)",
    )
    args = parser.parse_args()

    settings = get_settings()
    identity = _admin_identity(settings)
    service = RagService(
        create_session_factory(create_database_engine(settings.database_url)),
        settings,
        vector_store=QdrantVectorStore(
            settings.qdrant_url,
            dim=settings.embedding_dim,
            corpus_collection=settings.qdrant_collection_corpus,
            documents_collection=settings.qdrant_collection_documents,
            search_limit=settings.rag_search_fetch,
        ),
        encoder=build_text_encoder(settings),
        reranker=build_reranker(settings),
    )
    result = service.reindex_corpus_directory(
        identity,
        corpus_dir=args.corpus_dir,
        knowledge_dir=args.knowledge_dir,
    )
    print(f"Corpus reindex complete: {result['files']} files, {result['chunks']} chunks.")


if __name__ == "__main__":
    main()
