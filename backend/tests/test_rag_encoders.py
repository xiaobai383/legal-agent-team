"""Unit tests for deterministic encoding and encoder factory (milestone 4)."""

import pytest

from app.config import Settings
from app.rag.encoders import (
    DeterministicEncoder,
    DeterministicReranker,
    build_reranker,
    build_text_encoder,
)
from app.rag.encoders import tokenize


def test_deterministic_encoder_is_deterministic():
    encoder = DeterministicEncoder(dim=256)
    first = encoder.encode_dense(["劳动合同纠纷"] * 1)[0]
    second = encoder.encode_dense(["劳动合同纠纷"])[0]
    assert first == second


def test_deterministic_dense_vectors_are_unit_length():
    encoder = DeterministicEncoder(dim=256)
    vectors = encoder.encode_dense(["劳动合同纠纷", "房屋租赁纠纷", ""])
    for vector in vectors:
        norm = sum(value * value for value in vector) ** 0.5
        assert norm == pytest.approx(1.0) or vector == [0.0] * len(vector)


def test_similar_texts_have_higher_cosine_than_unrelated():
    encoder = DeterministicEncoder(dim=1024)
    query = encoder.encode_dense(["劳动合同纠纷"])[0]
    related = encoder.encode_dense(["劳动合同解除纠纷"])[0]
    unrelated = encoder.encode_dense(["环境保护税法"])[0]
    cosine = lambda left, right: sum(a * b for a, b in zip(left, right))
    assert cosine(query, related) > cosine(query, unrelated)


def test_deterministic_sparse_vectors_share_buckets_for_common_tokens():
    encoder = DeterministicEncoder(dim=1024)
    sparse_contract = encoder.encode_sparse(["劳动合同纠纷"])[0]
    sparse_related = encoder.encode_sparse(["劳动合同解除纠纷"])[0]
    sparse_tax = encoder.encode_sparse(["环境保护税法"])[0]
    assert set(sparse_contract) & set(sparse_related)
    assert not (set(sparse_contract) & set(sparse_tax))
    assert all(value > 0 for value in sparse_contract.values())


def test_deterministic_reranker_orders_related_above_unrelated():
    encoder = DeterministicEncoder(dim=1024)
    reranker = DeterministicReranker(encoder)
    scores = reranker.rerank(
        "劳动合同纠纷",
        ["劳动合同解除纠纷", "环境保护税法", "劳动合同法第二条"],
    )
    assert scores[0] > scores[1]
    assert scores[2] > scores[1]


def test_build_text_encoder_selects_deterministic_backend():
    settings = Settings(embedding_backend="deterministic")
    encoder = build_text_encoder(settings)
    assert isinstance(encoder, DeterministicEncoder)


def test_build_reranker_selects_deterministic_backend():
    settings = Settings(embedding_backend="deterministic")
    reranker = build_reranker(settings)
    assert isinstance(reranker, DeterministicReranker)
