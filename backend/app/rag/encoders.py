"""Text encoders and rerankers for milestone 4 retrieval.

Two interchangeable implementations:

- :class:`BgeM3Encoder` / :class:`BgeReranker` — the production path using
  BAAI BGE-M3 (dense + sparse) and BGE reranker via FlagEmbedding. Both run
  locally on CPU; model weights download on first use. FlagEmbedding is an
  optional extra (`pip install -e backend --extra rag`) so the API image stays
  lean; building the encoder raises a clear error when it is missing.
- :class:`DeterministicEncoder` / :class:`DeterministicReranker` — a
  reproducible, offline stand-in used by tests and local development. It maps
  CJK bigram tokens to a fixed random projection so cosine similarity is
  meaningful without any model download.

No cloud API is ever called.
"""

from __future__ import annotations

import hashlib
import math
import random
import re
from typing import Protocol

from app.config import Settings


_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[a-zA-Z0-9_]+")


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for run in _TOKEN_RE.findall(text):
        if run[0].isascii():
            tokens.append(run)
            continue
        normalized = run
        if len(normalized) == 1:
            tokens.append(normalized)
            continue
        for index in range(len(normalized) - 1):
            tokens.append(normalized[index : index + 2])
        tokens.append(normalized)
    return tokens


class TextEncoder(Protocol):
    def encode_dense(self, texts: list[str]) -> list[list[float]]: ...
    def encode_sparse(self, texts: list[str]) -> list[dict[int, float]]: ...


class TextReranker(Protocol):
    def rerank(self, query: str, passages: list[str]) -> list[float]: ...


class BgeM3Encoder:
    """BGE-M3 dense + sparse encoder running locally on CPU."""

    def __init__(self, model_name: str, device: str = "cpu") -> None:
        self.model_name = model_name
        self.device = device
        self._model = None

    def _load(self):
        if self._model is not None:
            return self._model
        try:
            from FlagEmbedding import BGEM3FlagModel
        except ImportError as exc:
            raise RuntimeError(
                "FlagEmbedding is not installed; install the 'rag' extra to use "
                "the BGE embedding backend (uv pip install -e backend --extra rag)"
            ) from exc
        self._model = BGEM3FlagModel(
            self.model_name,
            use_fp16=False,
            device=self.device,
        )
        return self._model

    def encode_dense(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        output = model.encode(
            texts,
            return_dense=True,
            return_sparse=False,
            max_length=1024,
        )
        return [list(map(float, vector)) for vector in output["dense_vecs"]]

    def encode_sparse(self, texts: list[str]) -> list[dict[int, float]]:
        model = self._load()
        output = model.encode(
            texts,
            return_dense=False,
            return_sparse=True,
            max_length=1024,
        )
        return [
            {int(identifier): float(weight) for identifier, weight in sparse.items()}
            for sparse in output["lexical_weights"]
        ]


class BgeReranker:
    """BGE reranker running locally on CPU."""

    def __init__(self, model_name: str, device: str = "cpu") -> None:
        self.model_name = model_name
        self.device = device
        self._model = None

    def _load(self):
        if self._model is not None:
            return self._model
        try:
            from FlagEmbedding import FlagReranker
        except ImportError as exc:
            raise RuntimeError(
                "FlagEmbedding is not installed; install the 'rag' extra to use "
                "the BGE reranker (uv pip install -e backend --extra rag)"
            ) from exc
        self._model = FlagReranker(self.model_name, device=self.device)
        return self._model

    def rerank(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        model = self._load()
        scores = model.compute_score([[query, passage] for passage in passages])
        if isinstance(scores, float):
            scores = [scores]
        return [float(score) for score in scores]


class DeterministicEncoder:
    """Offline deterministic encoder used by tests and local development."""

    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim

    def _project(self, token: str) -> list[tuple[int, float]]:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        seeded = random.Random(digest)
        contributions: list[tuple[int, float]] = []
        for _ in range(8):
            index = seeded.randrange(self.dim)
            sign = 1.0 if seeded.random() < 0.5 else -1.0
            contributions.append((index, sign))
        return contributions

    def encode_dense(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self.dim
            for token in tokenize(text):
                for index, sign in self._project(token):
                    vector[index] += sign
            norm = math.sqrt(sum(value * value for value in vector))
            vectors.append(
                [value / norm if norm > 0 else 0.0 for value in vector]
            )
        return vectors

    def encode_sparse(self, texts: list[str]) -> list[dict[int, float]]:
        sparse_vectors: list[dict[int, float]] = []
        for text in texts:
            buckets: dict[int, float] = {}
            for token in tokenize(text):
                bucket = int.from_bytes(
                    hashlib.sha256(token.encode("utf-8")).digest()[:8], "big"
                ) % 65536
                buckets[bucket] = buckets.get(bucket, 0.0) + 1.0
            sparse_vectors.append(buckets)
        return sparse_vectors


class DeterministicReranker:
    """Cosine-of-deterministic-dense as a reproducible rerank score."""

    def __init__(self, encoder: DeterministicEncoder) -> None:
        self.encoder = encoder

    def rerank(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        query_vector = self.encoder.encode_dense([query])[0]
        passage_vectors = self.encoder.encode_dense(passages)
        return [
            sum(a * b for a, b in zip(query_vector, passage))
            for passage in passage_vectors
        ]


def build_text_encoder(settings: Settings) -> TextEncoder:
    if settings.embedding_backend == "deterministic":
        return DeterministicEncoder(dim=settings.embedding_dim)
    return BgeM3Encoder(model_name=settings.embedding_model_name)


def build_reranker(settings: Settings) -> TextReranker:
    if settings.embedding_backend == "deterministic":
        encoder = DeterministicEncoder(dim=settings.embedding_dim)
        return DeterministicReranker(encoder)
    return BgeReranker(model_name=settings.reranker_model_name)
