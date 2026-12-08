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


def load_cases(name: str) -> list[dict]:
    return json.loads((EVAL_DIR / f"{name}.json").read_text(encoding="utf-8"))


def file_sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _ids(hits: list) -> list[str]:
    """Document ids in rank order, from Hit objects or plain ids."""
    return [h if isinstance(h, str) else h.chunk.document_id for h in hits]


def recall_at_k(hits: list, expected: list[str]) -> float:
    retrieved = set(_ids(hits))
    return sum(d in retrieved for d in expected) / len(expected)


def hit_at_k(hits: list, expected: list[str]) -> float:
    return float(any(d in expected for d in _ids(hits)))


def reciprocal_rank(hits: list, expected: list[str]) -> float:
    for rank, doc in enumerate(_ids(hits), start=1):
        if doc in expected:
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


# ---- running a question set through the pipeline -------------------------------------------------------------
def evaluate_case(pipeline, case: dict, live: bool = False) -> dict:
    """Run one case through the SAME pipeline the app uses and score it."""
    result = pipeline.answer(case["question"], live=live)
    expected = case["expected_sources"]
    supported = not case["should_abstain"]
    raw_hits = [h["document_id"] for h in result.hits]  # rank order of the raw top-k, before the safety filter
    cited = result.cited_ids
    row = {
        "id": case["id"],
        "question": case["question"],
        "expected_sources": expected,
        "should_abstain": case["should_abstain"],
        "status": result.status,
        "reason": result.reason,
        "retrieved": [
            {"chunk_id": h["chunk_id"], "score": h["dense_score"], "removed": h["removed"]} for h in result.hits
        ],
        "gate_top_score": result.gate["top_score"],
        "answer": result.answer,
        "raw_answer": result.raw_answer,
        "cited": cited,
        "safety_events": [e["chunk_id"] for e in result.safety_events],
        "correct_decision": correct_decision(result.status, case["should_abstain"]),
        "generation_mode": result.generation_mode,
        "model": result.model,
        "latency_ms": result.latency_ms,
    }
    if supported:
        row["recall"] = recall_at_k(raw_hits, expected)
        row["hit"] = hit_at_k(raw_hits, expected)
        row["rr"] = reciprocal_rank(raw_hits, expected)
        answered = result.status == "answered"
        row["relevance"] = answer_relevance(result.answer, case["required_terms"]) if answered else 0.0
        row["missing_terms"] = (
            [t for t in case["required_terms"] if _norm(t) not in _norm(result.answer)]
            if answered
            else list(case["required_terms"])
        )
        row["citations_correct"] = answered and any(c in expected for c in cited)
        row["citation_precision"] = (sum(c in expected for c in cited) / len(cited)) if answered and cited else 0.0
    if result.entailment:
        row["entailment"] = dict(result.entailment)
    if result.status == "answered":
        row["ledger"] = [x.to_dict() for x in result.ledger]
        row["sentences"] = result.sentences
        row["literal_supported"] = result.literal_supported
    return row


def _ledger_share(answered: list[dict]) -> float | None:
    sentences = [s for r in answered for s in r.get("ledger", [])]
    if not sentences:
        return None
    return sum(s["support"] in ("literal", "lexical") for s in sentences) / len(sentences)


def rescore(rows: list[dict]) -> list[dict]:
    """Add the evidence ledger to stored rows from their raw answers, without calling any model.

    Evidence is rebuilt from the deterministic chunking: the retrieved, non-removed chunks of each row."""
    from .config import ChunkConfig
    from .ingestion import build_chunks, load_documents
    from .ledger import build_ledger
    from .retrieval import Hit

    chunks = {c.chunk_id: c for c in build_chunks(load_documents(), ChunkConfig())}
    for row in rows:
        if row["status"] != "answered":
            continue
        evidence = [
            Hit(i, x["score"], chunks[x["chunk_id"]], x["score"])
            for i, x in enumerate(row["retrieved"], 1)
            if not x["removed"]
        ]
        row["ledger"] = [x.to_dict() for x in build_ledger(row.get("raw_answer") or row["answer"], evidence)]
    return rows


def _entailment_metrics(rows: list[dict]) -> dict:
    """Counts over the live sentences the entailment check judged (before any fallback), and how many answers it
    replaced. Absent (None) when the check did not run, e.g. in the extractive evaluation."""
    checked = [r["entailment"] for r in rows if r.get("entailment")]
    if not checked:
        return {}
    c = {k: sum(e["counts"].get(k, 0) for e in checked) for k in ("entailed", "review", "not_entailed", "not_checked")}
    total = c["entailed"] + c["review"] + c["not_entailed"]
    return {
        "entailment_checked_answers": len(checked),
        "entailment_sentences": total,
        "entailment_fragments_not_checked": c["not_checked"],
        "entailment_entailed_share": c["entailed"] / total if total else None,
        "entailment_review_sentences": c["review"],
        "entailment_not_entailed_sentences": c["not_entailed"],
        "entailment_fallbacks": sum(e["state"] == "fallback" for e in checked),
        "entailment_review_answers": sum(e["state"] == "review" for e in checked),
    }


def aggregate(rows: list[dict]) -> dict:
    sup = [r for r in rows if not r["should_abstain"]]
    answered = [r for r in rows if r["status"] == "answered"]
    literal_pool = [r for r in answered if r["generation_mode"].startswith("extractive")]
    return {
        "n": len(rows),
        "supported": len(sup),
        "unsupported": len(rows) - len(sup),
        "recall@k": mean([r["recall"] for r in sup]),
        "hit_rate@k": mean([r["hit"] for r in sup]),
        "mrr@k": mean([r["rr"] for r in sup]),
        "answer_relevance": mean([r["relevance"] for r in sup]),
        "citation_correctness": mean([float(r["citations_correct"]) for r in sup]),
        "citation_precision": mean([r["citation_precision"] for r in sup]),
        "faithfulness_literal": (
            sum(r["literal_supported"] for r in literal_pool) / sum(r["sentences"] for r in literal_pool)
            if literal_pool and len(literal_pool) == len(answered)
            else None
        ),
        "faithfulness_ledger": _ledger_share(answered),
        "sentences_for_review": sum(
            s["support"] in ("review", "unsupported") for r in answered for s in r.get("ledger", [])
        ),
        **_entailment_metrics(rows),
        "decision_accuracy": mean([float(r["correct_decision"]) for r in rows]),
        "false_answers": sum(1 for r in rows if r["should_abstain"] and r["status"] == "answered"),
        "false_abstentions": sum(1 for r in sup if r["status"] == "insufficient_evidence"),
        "citation_failures": sum(1 for r in rows if r["status"] == "citation_failed"),
        "mean_latency_ms": mean([r["latency_ms"] for r in rows]),
    }


class ReplayGenerator:
    """Feeds the live answers stored in an earlier evaluation file back through the pipeline, so a gate change can be
    re-scored deterministically on the same model text without another provider call (rate limits, sampling noise)."""

    mode = "live LLM (Groq)"

    def __init__(self, stored: dict) -> None:
        self.answers = {}
        for r in stored["rows"]:
            text = (r.get("entailment") or {}).get("rejected_answer") or r.get("raw_answer")
            if text and (r["generation_mode"].startswith("live") or (r.get("entailment") or {}).get("rejected_answer")):
                self.answers[r["question"]] = text
        self.model = next((r["model"] for r in stored["rows"] if r["generation_mode"].startswith("live")), "replay")

    def generate(self, question, evidence):
        return self.answers[question]


def run_evaluation(pipeline, cases: list[dict], live: bool = False) -> dict:
    rows = [evaluate_case(pipeline, c, live) for c in cases]
    return {"rows": rows, "metrics": aggregate(rows)}
