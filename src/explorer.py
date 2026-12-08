"""Threshold explorer: what would the evidence gate have decided at every cut-off?

The gate lets a question through when its best safe cosine is at or above the threshold. That best cosine does not
depend on the threshold, so it is computed once per labelled question and every cut-off is then a cheap comparison.
Calibration questions are what the frozen threshold was chosen on; the final questions are shown beside them
as a post-hoc check, clearly labelled, and must never be used to pick a number.
"""

from __future__ import annotations

from .evaluation import load_cases
from .pipeline import Pipeline
from .safety import check_input, filter_evidence


def question_scores(pipeline: Pipeline) -> list[dict]:
    """Best safe dense cosine for each labelled question, the same value gate 2 compares with the threshold."""
    rows = []
    for subset, name in (("calibration", "calibration"), ("final", "questions")):
        for case in load_cases(name):
            if not check_input(case["question"]).ok:
                score = None
            else:
                hits = pipeline.index.search(case["question"], pipeline.config.k, pipeline.config.mode)
                safe, _ = filter_evidence(hits)
                score = max((h.dense_score or 0.0 for h in safe), default=None)
            rows.append(
                {
                    "id": case["id"],
                    "set": subset,
                    "question": case["question"],
                    "should_abstain": case["should_abstain"],
                    "score": None if score is None else round(float(score), 4),
                }
            )
    return rows


def outcome(row: dict, threshold: float) -> str:
    """covered_answered | covered_turned_away | unsupported_let_through | unsupported_refused"""
    passed = row["score"] is not None and row["score"] >= threshold
    if row["should_abstain"]:
        return "unsupported_let_through" if passed else "unsupported_refused"
    return "covered_answered" if passed else "covered_turned_away"


def tally(rows: list[dict], threshold: float) -> dict[str, int]:
    counts = {"covered_answered": 0, "covered_turned_away": 0, "unsupported_let_through": 0, "unsupported_refused": 0}
    for row in rows:
        counts[outcome(row, threshold)] += 1
    return counts


def perfect_range(rows: list[dict]) -> tuple[float, float] | None:
    """Thresholds (low exclusive of the highest unsupported score, high inclusive of the lowest supported score) that
    classify every given question correctly, or None when the two groups overlap."""
    supported = [r["score"] for r in rows if not r["should_abstain"] and r["score"] is not None]
    unsupported = [r["score"] for r in rows if r["should_abstain"] and r["score"] is not None]
    if not supported or not unsupported:
        return None
    low, high = max(unsupported), min(supported)
    return (low, high) if low < high else None
