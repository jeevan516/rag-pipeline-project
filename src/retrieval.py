"""Vector index (Qdrant local mode), lexical BM25 and hybrid retrieval with reciprocal rank fusion.

Qdrant local mode is a real vector database client running in-process: a persistent on-disk collection when
VECTOR_STORAGE_PATH is set, otherwise in memory. It needs no server, no Docker and no account. Trade-offs:
one process may open a storage path at a time, search is exact brute force (fine for tens of chunks, not for
millions: switch to a Qdrant server with HNSW then), and the index is cheap to rebuild from the Markdown files,
so the source of truth stays the files and the rebuild command, not the collection.
"""

from __future__ import annotations

import json
import math
import re
import time
import uuid
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from qdrant_client import QdrantClient, models

from .config import COLLECTION, ChunkConfig
from .embeddings import Embedder
from .ingestion import Chunk, Document

RRF_K = 60  # the standard constant: score = sum over rankers of 1 / (RRF_K + rank)


@dataclass(frozen=True)
class Hit:
    rank: int  # 1-based
    score: float  # cosine similarity (dense), BM25 score (lexical) or RRF score (hybrid)
    chunk: Chunk
    dense_score: float | None = None  # cosine of the dense ranker, kept for the evidence gate in every mode

    def to_dict(self) -> dict:
        d = asdict(self.chunk)
        d.update(rank=self.rank, score=round(self.score, 4))
        d["dense_score"] = None if self.dense_score is None else round(self.dense_score, 4)
        return d


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens. Codes such as "429" stay whole tokens, which is what makes BM25 good at them."""
    return re.findall(r"[a-z0-9]+", text.lower())


class BM25:
    """Okapi BM25 over the chunk texts (title included, like the dense embedding input)."""

    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75) -> None:
        self.docs = [tokenize(c.embedding_text) for c in chunks]
        self.k1, self.b = k1, b
        self.avg = sum(map(len, self.docs)) / max(1, len(self.docs))
        df = Counter(t for d in self.docs for t in set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.tf = [Counter(d) for d in self.docs]

    def scores(self, query: str) -> np.ndarray:
        out = np.zeros(len(self.docs), dtype=np.float32)
        terms = tokenize(query)
        for i, tf in enumerate(self.tf):
            length = len(self.docs[i])
            for t in terms:
                if t in tf:
                    f = tf[t]
                    out[i] += (
                        self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * length / self.avg))
                    )
        return out


def rrf(rankings: list[list[str]], k: int = RRF_K) -> dict[str, float]:
    """Reciprocal rank fusion over ranked id lists: ranks are fused, never the incomparable raw scores."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            fused[item] = fused.get(item, 0.0) + 1.0 / (k + rank)
    return fused


class Index:
    """Chunks + Qdrant collection + BM25, with dense, lexical and hybrid search and metadata filters."""

    def __init__(self, embedder: Embedder, storage_path: str | None = None) -> None:
        self.embedder = embedder
        self.storage_path = storage_path
        self.client = QdrantClient(path=storage_path) if storage_path else QdrantClient(":memory:")
        self.chunks: dict[str, Chunk] = {}
        self.manifest: dict = {}
        self._bm25: BM25 | None = None
        self._order: list[str] = []

    # ---- build -------------------------------------------------------------------------------------------
    def build(self, documents: list[Document], chunks: list[Chunk], chunk_config: ChunkConfig) -> dict:
        started = time.perf_counter()
        vectors = self.embedder.encode([c.embedding_text for c in chunks])
        if self.client.collection_exists(COLLECTION):
            self.client.delete_collection(COLLECTION)
        self.client.create_collection(
            COLLECTION,
            vectors_config=models.VectorParams(size=self.embedder.dimension, distance=models.Distance.COSINE),
        )
        self.client.upsert(
            COLLECTION,
            points=[
                models.PointStruct(id=_point_id(c.chunk_id), vector=v.tolist(), payload=c.to_dict())
                for c, v in zip(chunks, vectors, strict=True)
            ],
        )
        self.chunks = {c.chunk_id: c for c in chunks}
        self._order = [c.chunk_id for c in chunks]
        self._bm25 = BM25(chunks)
        self.manifest = {
            "collection": COLLECTION,
            "backend": "qdrant-client local mode ("
            + ("on-disk: " + self.storage_path if self.storage_path else "in-memory")
            + ")",
            "distance": "cosine",
            "dimension": self.embedder.dimension,
            "search": "exact (brute force), no HNSW in local mode",
            "embedding_model": self.embedder.name,
            "embedding_revision": self.embedder.revision,
            "embedded_text": "title + newline + verbatim chunk text",
            "chunking": asdict(chunk_config),
            "documents": len(documents),
            "chunks": len(chunks),
            "corpus_sha256": {d.document_id: d.sha256 for d in documents},
            "build_seconds": round(time.perf_counter() - started, 3),
        }
        return self.manifest

    def save_manifest(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.manifest, indent=2), encoding="utf-8")

    # ---- search ------------------------------------------------------------------------------------------
    def _allowed(self, document_ids: set[str] | None, section: str | None) -> set[str]:
        """Metadata filter applied BEFORE ranking: it narrows the candidates, it does not improve the ranking."""
        ids = set(self._order)
        if document_ids:
            ids = {i for i in ids if self.chunks[i].document_id in document_ids}
        if section:
            ids = {i for i in ids if section.lower() in self.chunks[i].heading.lower()}
        return ids

    def _dense_ranking(self, query: str, allowed: set[str], limit: int) -> list[tuple[str, float]]:
        vector = self.embedder.encode([query])[0].tolist()
        flt = models.Filter(must=[models.FieldCondition(key="chunk_id", match=models.MatchAny(any=sorted(allowed)))])
        result = self.client.query_points(
            COLLECTION, query=vector, query_filter=flt, limit=limit, with_payload=["chunk_id"]
        )
        return [(p.payload["chunk_id"], float(p.score)) for p in result.points]

    def dense_scores(self, query: str) -> dict[str, float]:
        """Cosine of the query to every chunk (used by the evidence gate and the UI score bars)."""
        return dict(self._dense_ranking(query, set(self._order), len(self._order)))

    def search(
        self,
        query: str,
        k: int = 3,
        mode: str = "dense",
        document_ids: set[str] | None = None,
        section: str | None = None,
    ) -> list[Hit]:
        """Top-k chunks. mode: dense (cosine), bm25, or hybrid (RRF of the two rankings)."""
        allowed = self._allowed(document_ids, section)
        if not allowed:
            return []
        dense = dict(self._dense_ranking(query, allowed, len(allowed)))
        if mode == "dense":
            ranked = sorted(dense.items(), key=lambda kv: -kv[1])
            return [Hit(i, s, self.chunks[c], dense[c]) for i, (c, s) in enumerate(ranked[:k], 1)]
        assert self._bm25 is not None
        raw = self._bm25.scores(query)
        lexical = {cid: float(raw[i]) for i, cid in enumerate(self._order) if cid in allowed}
        lex_rank = [c for c, s in sorted(lexical.items(), key=lambda kv: -kv[1]) if s > 0]
        if mode == "bm25":
            return [Hit(i, lexical[c], self.chunks[c], dense[c]) for i, c in enumerate(lex_rank[:k], 1)]
        if mode != "hybrid":
            raise ValueError(f"unknown retrieval mode: {mode}")
        dense_rank = [c for c, _ in sorted(dense.items(), key=lambda kv: -kv[1])]
        fused = rrf([dense_rank, lex_rank])
        ranked = sorted(fused.items(), key=lambda kv: -kv[1])
        return [Hit(i, s, self.chunks[c], dense[c]) for i, (c, s) in enumerate(ranked[:k], 1)]


def _point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"northstar/{chunk_id}"))
