"""Unit tests for the Qdrant vector store wrapper (in-memory backend)."""

from uuid import uuid4

from app.rag.vectorstore import QdrantVectorStore, SearchHit
from app.rag.encoders import DeterministicEncoder


def _encoder() -> DeterministicEncoder:
    return DeterministicEncoder(dim=256)


def test_vector_store_creates_two_isolated_collections():
    store = QdrantVectorStore(":memory:", dim=256, corpus_collection="legal_corpus",
                              documents_collection="legal_user_documents")
    assert store.collection_exists("legal_corpus") is True
    assert store.collection_exists("legal_user_documents") is True


def test_corpus_upsert_and_hybrid_search_returns_provenance_fields():
    store = QdrantVectorStore(":memory:", dim=256)
    encoder = _encoder()
    content = "劳动合同法第二条 用人单位应当依法建立和完善劳动规章制度"
    chunk = {
        "id": uuid4(),
        "dense": encoder.encode_dense([content])[0],
        "sparse": encoder.encode_sparse([content])[0],
        "payload": {
            "scope": "legal_corpus",
            "record_id": str(uuid4()),
            "title": "中华人民共和国劳动法",
            "article_no": "第二条",
            "content_hash": "deadbeef",
            "content": content,
        },
    }
    store.upsert_corpus([chunk])
    query = "劳动合同规章制度"
    hits = store.search_corpus(
        dense=encoder.encode_dense([query])[0],
        sparse=encoder.encode_sparse([query])[0],
        limit=5,
    )
    assert len(hits) == 1
    assert isinstance(hits[0], SearchHit)
    assert hits[0].payload["title"] == "中华人民共和国劳动法"
    assert hits[0].payload["content_hash"] == "deadbeef"


def test_document_search_is_isolated_by_tenant_user_session():
    store = QdrantVectorStore(":memory:", dim=256)
    encoder = _encoder()
    tenant_a, user_a, session_a = uuid4(), uuid4(), uuid4()
    tenant_b, user_b, session_b = uuid4(), uuid4(), uuid4()
    text_a = "【姓名】与【公司名称】签订劳动合同的纠纷材料"
    text_b = "【姓名】与【公司名称】签订劳动合同的纠纷材料"
    store.upsert_documents([
        {
            "id": uuid4(),
            "dense": encoder.encode_dense([text_a])[0],
            "sparse": encoder.encode_sparse([text_a])[0],
            "payload": {
                "scope": "user_document",
                "tenant_id": str(tenant_a),
                "user_id": str(user_a),
                "session_id": str(session_a),
                "document_id": str(uuid4()),
                "page_index": 1,
                "content_hash": "abc",
                "redacted_text": text_a,
            },
        },
        {
            "id": uuid4(),
            "dense": encoder.encode_dense([text_b])[0],
            "sparse": encoder.encode_sparse([text_b])[0],
            "payload": {
                "scope": "user_document",
                "tenant_id": str(tenant_b),
                "user_id": str(user_b),
                "session_id": str(session_b),
                "document_id": str(uuid4()),
                "page_index": 1,
                "content_hash": "def",
                "redacted_text": text_b,
            },
        },
    ])
    query = "劳动合同纠纷"
    hits_a = store.search_documents(
        dense=encoder.encode_dense([query])[0],
        sparse=encoder.encode_sparse([query])[0],
        tenant_id=tenant_a,
        user_id=user_a,
        session_id=session_a,
        limit=5,
    )
    hits_b = store.search_documents(
        dense=encoder.encode_dense([query])[0],
        sparse=encoder.encode_sparse([query])[0],
        tenant_id=tenant_b,
        user_id=user_b,
        session_id=session_b,
        limit=5,
    )
    assert len(hits_a) == 1
    assert len(hits_b) == 1
    assert hits_a[0].payload["content_hash"] == "abc"
    assert hits_b[0].payload["content_hash"] == "def"


def test_document_search_cross_session_is_isolated():
    store = QdrantVectorStore(":memory:", dim=256)
    encoder = _encoder()
    tenant, user = uuid4(), uuid4()
    session_a, session_b = uuid4(), uuid4()
    text = "同一用户另一个会话的合同资料"
    store.upsert_documents([
        {
            "id": uuid4(),
            "dense": encoder.encode_dense([text])[0],
            "sparse": encoder.encode_sparse([text])[0],
            "payload": {
                "scope": "user_document",
                "tenant_id": str(tenant),
                "user_id": str(user),
                "session_id": str(session_a),
                "document_id": str(uuid4()),
                "page_index": 1,
                "content_hash": "abc",
                "redacted_text": text,
            },
        },
    ])
    hits = store.search_documents(
        dense=encoder.encode_dense([text])[0],
        sparse=encoder.encode_sparse([text])[0],
        tenant_id=tenant,
        user_id=user,
        session_id=session_b,
        limit=5,
    )
    assert hits == []


def test_scroll_existing_document_ids_by_session():
    store = QdrantVectorStore(":memory:", dim=256)
    encoder = _encoder()
    tenant, user, session = uuid4(), uuid4(), uuid4()
    point_id = uuid4()
    store.upsert_documents([
        {
            "id": point_id,
            "dense": encoder.encode_dense(["资料"])[0],
            "sparse": encoder.encode_sparse(["资料"])[0],
            "payload": {
                "scope": "user_document",
                "tenant_id": str(tenant),
                "user_id": str(user),
                "session_id": str(session),
                "document_id": str(uuid4()),
                "page_index": 1,
                "content_hash": "abc",
                "redacted_text": "资料",
            },
        },
    ])
    ids = store.existing_document_ids(
        tenant_id=tenant, user_id=user, session_id=session
    )
    assert ids == {point_id}
    other = store.existing_document_ids(
        tenant_id=tenant, user_id=user, session_id=uuid4()
    )
    assert other == set()


def test_delete_collection_clears_data():
    store = QdrantVectorStore(":memory:", dim=256)
    assert store.collection_exists("legal_corpus") is True
    store.delete_collection("legal_corpus")
    assert store.collection_exists("legal_corpus") is False
