"""Lexical evidence: a second, independent signal for the evidence gate.

The dense cosine measures topical similarity, and it is weak for short, code-like or vocabulary-mismatched questions
("what does HTTP 429 mean", "do tokens go to a model"): a status code or a rare noun embeds weakly although the
article states it verbatim. The signal added here is the share of the question's information that one retrieved
chunk actually contains:

    lexical support = sum of idf(t) over question terms t found in the chunk / sum of idf(t) over all question terms

* terms are the stemmed content words of the question and of the chunk (title included, as in the embedding input),
  so "tokens" matches "token" and "429" matches "429";
* idf is the Okapi BM25 idf over the corpus' own chunks, so a rare word ("429", "annual") weighs far more than a
  common one ("subscription"). A question word the corpus has never seen counts with the corpus' largest idf: a
  question about something the articles do not mention must lose points for it, not skip it;
* the value is in [0, 1], needs no embedding model and no tuning constant besides the standard BM25 idf, and the
  chunk is the best one among the retrieved SAFE chunks, so an injected chunk never counts.

The gate lets a question through when the dense cosine reaches its threshold OR the lexical support reaches its own
threshold. Both thresholds are chosen on calibration.json only (see calibration.py) and frozen together.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from .generation import content_terms
from .ingestion import Chunk
from .retrieval import Hit


@dataclass
class LexicalResult:
    score: float = 0.0
    chunk_id: str | None = None
    matched: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "score": round(self.score, 4),
            "chunk_id": self.chunk_id,
            "matched": self.matched,
            "missing": self.missing,
        }


class LexicalEvidence:
    def __init__(self, chunks: list[Chunk]) -> None:
        self.terms = {c.chunk_id: set(content_terms(c.embedding_text)) for c in chunks}
        n = len(chunks)
        df = Counter(t for terms in self.terms.values() for t in terms)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.unseen = max(self.idf.values(), default=1.0)

    def support(self, question: str, hits: list[Hit]) -> LexicalResult:
        """Best lexical support of the question among the given (already safety-filtered) hits."""
        wanted = list(dict.fromkeys(content_terms(question)))
        if not wanted or not hits:
            return LexicalResult(missing=wanted)
        weight = {t: self.idf.get(t, self.unseen) for t in wanted}
        total = sum(weight.values())
        best = LexicalResult(missing=wanted)
        for h in hits:
            have = self.terms.get(h.chunk.chunk_id) or set(content_terms(h.chunk.embedding_text))
            found = [t for t in wanted if t in have]
            score = sum(weight[t] for t in found) / total
            if score > best.score:
                best = LexicalResult(score, h.chunk.chunk_id, found, [t for t in wanted if t not in have])
        return best
