"""Embedders: the real local model and a deterministic hashing stand-in for tests and CI."""

from __future__ import annotations

import hashlib
import re
from typing import Protocol

import numpy as np


class Embedder(Protocol):
    """What the index needs from an embedder: unit-length vectors, so dot product is cosine similarity."""

    name: str
    revision: str
    dimension: int

    def encode(self, texts: list[str]) -> np.ndarray: ...


class SentenceTransformerEmbedder:
    """Dense semantic embeddings from a local sentence-transformers model, CPU only."""

    def __init__(self, model_name: str, revision: str | None = None) -> None:
        from sentence_transformers import SentenceTransformer  # heavy import, only when really needed

        self.name = model_name
        self.revision = revision or "latest"
        self._model = SentenceTransformer(model_name, revision=revision or None, device="cpu")
        getter = getattr(self._model, "get_embedding_dimension", None) or self._model.get_sentence_embedding_dimension
        self.dimension = int(getter())

    def encode(self, texts: list[str]) -> np.ndarray:
        vectors = self._model.encode(texts, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        return np.asarray(vectors, dtype=np.float32)


_STOP = frozenset(
    "a an and are as at be by for from how i in is it my of on or the to what when where which with".split()
)


def _stem(token: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


class HashEmbedder:
    """Bag-of-words hashing vectors. Deterministic and offline: used by tests and CI, never for reported results."""

    name = "hash-embedder (test double)"
    revision = "none"

    def __init__(self, dimension: int = 1024) -> None:
        self.dimension = dimension

    def encode(self, texts: list[str]) -> np.ndarray:
        matrix = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in re.findall(r"[a-z0-9]+", text.lower()):
                if token in _STOP:
                    continue
                digest = hashlib.sha256(_stem(token).encode()).digest()
                matrix[row, int.from_bytes(digest[:4], "big") % self.dimension] += 1.0
            norm = float(np.linalg.norm(matrix[row]))
            if norm:
                matrix[row] /= norm
        return matrix


def default_embedder() -> Embedder:
    from .config import embedding_model

    name, revision = embedding_model()
    return SentenceTransformerEmbedder(name, revision)
