"""Metrics shared by calibration (choosing settings) and the final evaluation (reporting them).

Definitions (also written into reports/evaluation_report.md, a metric without its rubric is not interpretable):

* recall@k       per supported question, the share of its expected source documents that appear among the k
                 retrieved chunks; averaged over supported questions.
* hit rate@k     share of supported questions with at least one expected document in the top-k.
* MRR@k          reciprocal rank of the first retrieved chunk that belongs to an expected document (0 if none).
* answer relevance  share of the case's required terms that appear in the answer (case-insensitive, whitespace
                 collapsed). Literal term coverage, not a semantic judge. A false abstention scores 0.
* faithfulness   answered cases only: share of answer sentences found verbatim in the cited evidence. Literal
                 support, not entailment. Live (paraphrasing) answers are not rated by this rubric.
* decision accuracy  supported questions answered and unsupported questions abstained, over all questions. Only
                 ``answered`` and ``insufficient_evidence`` can be correct decisions; ``blocked_input`` and
                 ``citation_failed`` count as wrong.
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import EVAL_DIR
from .retrieval import Hit


def load_cases(name: str) -> list[dict]:
    return json.loads((EVAL_DIR / f"{name}.json").read_text(encoding="utf-8"))


def file_sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def recall_at_k(hits: list[Hit], expected: list[str]) -> float:
    retrieved = {h.chunk.document_id for h in hits}
    return sum(d in retrieved for d in expected) / len(expected)


def hit_at_k(hits: list[Hit], expected: list[str]) -> float:
    return float(any(h.chunk.document_id in expected for h in hits))


def reciprocal_rank(hits: list[Hit], expected: list[str]) -> float:
    for rank, h in enumerate(hits, start=1):
        if h.chunk.document_id in expected:
            return 1.0 / rank
    return 0.0


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def answer_relevance(answer: str, required_terms: list[str]) -> float:
    if not required_terms:
        return 1.0
    body = _norm(answer)
    return sum(_norm(t) in body for t in required_terms) / len(required_terms)


def correct_decision(status: str, should_abstain: bool) -> bool:
    return status == ("insufficient_evidence" if should_abstain else "answered")


def mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None
