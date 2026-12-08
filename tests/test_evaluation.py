import json

import pytest

from src import evaluation, reporting
from src.config import REPORTS_DIR
from src.pipeline import Pipeline, PipelineConfig


def test_metric_functions():
    assert evaluation.recall_at_k(["a", "x", "b"], ["a", "b", "c"]) == pytest.approx(2 / 3)
    assert evaluation.hit_at_k(["x", "b"], ["b"]) == 1.0
    assert evaluation.reciprocal_rank(["x", "y", "b"], ["b"]) == pytest.approx(1 / 3)
    assert evaluation.reciprocal_rank(["x"], ["b"]) == 0.0
    assert evaluation.answer_relevance("Send the Invoice  Number now", ["invoice number", "payment references"]) == 0.5
    assert evaluation.correct_decision("answered", False) and evaluation.correct_decision("insufficient_evidence", True)
    assert not evaluation.correct_decision("citation_failed", False)
    assert not evaluation.correct_decision("answered", True)


def test_every_final_case_runs_through_the_pipeline(index):
    pipe = Pipeline(index, PipelineConfig(threshold=0.2))
    result = evaluation.run_evaluation(pipe, evaluation.load_cases("questions"))
    assert len(result["rows"]) == 16
    m = result["metrics"]
    assert m["supported"] == 13 and m["unsupported"] == 3
    assert 0 <= m["decision_accuracy"] <= 1 and m["recall@k"] is not None
    assert all("status" in r and "retrieved" in r for r in result["rows"])


def test_aggregate_counts_false_answers_and_abstentions():
    rows = [
        {
            "should_abstain": False,
            "status": "insufficient_evidence",
            "recall": 0,
            "hit": 0,
            "rr": 0,
            "relevance": 0,
            "citations_correct": False,
            "citation_precision": 0,
            "correct_decision": False,
            "generation_mode": "x",
            "latency_ms": 1,
        },
        {
            "should_abstain": True,
            "status": "answered",
            "correct_decision": False,
            "generation_mode": "extractive (no key)",
            "latency_ms": 1,
            "sentences": 2,
            "literal_supported": 2,
        },
    ]
    m = evaluation.aggregate(rows)
    assert m["false_abstentions"] == 1 and m["false_answers"] == 1 and m["decision_accuracy"] == 0


def test_committed_report_matches_the_stored_results():
    """The numbers in evaluation_report.md are generated from the results files, so they cannot drift."""
    if not (REPORTS_DIR / "eval_extractive.json").exists():
        pytest.skip("evaluation not run yet")
    assert (REPORTS_DIR / "evaluation_report.md").read_text(encoding="utf-8").replace(
        "\r\n", "\n"
    ) == reporting.render()


def test_report_has_every_section_the_brief_lists():
    if not (REPORTS_DIR / "evaluation_report.md").exists():
        pytest.skip("evaluation not run yet")
    text = (REPORTS_DIR / "evaluation_report.md").read_text(encoding="utf-8")
    for needle in (
        "## Configuration",
        "recall@k",
        "MRR",
        "answer relevance",
        "faithfulness",
        "decision accuracy",
        "## Per-question results",
        "Failure and fragility",
        "## Threshold decision",
        "Prioritized recommendations",
        "Answers to the submission questions",
    ):
        assert needle.lower() in text.lower(), needle


def test_frozen_evaluation_used_the_frozen_threshold():
    path = REPORTS_DIR / "eval_extractive.json"
    if not path.exists():
        pytest.skip("evaluation not run yet")
    tau = json.loads((REPORTS_DIR / "decision.json").read_text())["config"]["threshold"]
    for r in json.loads(path.read_text())["rows"]:
        if r["gate_top_score"] is not None:
            assert (
                (r["status"] != "insufficient_evidence" or r["reason"] is None)
                or r["gate_top_score"] < tau
                or "declined" in r["reason"]
            )
