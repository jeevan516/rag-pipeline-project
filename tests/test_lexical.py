import json

import pytest

from src import calibration
from src.lexical import LexicalEvidence
from src.pipeline import Pipeline, PipelineConfig
from src.safety import filter_evidence


@pytest.fixture(scope="module")
def lex(index):
    return LexicalEvidence(list(index.chunks.values()))


def _support(index, lex, question):
    safe, _ = filter_evidence(index.search(question, 3, "hybrid"))
    return lex.support(question, safe)


def test_exact_code_and_stemmed_plural_match(index, lex):
    r = _support(index, lex, "What should my client do after receiving an HTTP 429 response?")
    assert "429" in r.matched and "429" not in r.missing  # a rare code is matched as a whole token
    assert lex.idf["429"] > lex.idf.get("api", 0)  # and weighs more than a common word
    assert "token" in LexicalEvidence(list(index.chunks.values())).idf  # tokens -> token via the shared stemmer


def test_unrelated_question_scores_low_and_lists_missing_terms(index, lex):
    r = _support(index, lex, "Where can I find the cafeteria menu for next week?")
    assert r.score < 0.5 and "cafeteria" in r.missing


def test_score_is_a_share_between_zero_and_one(index, lex):
    for q in ("hello", "password reset link lasts", "zzzz qqqq", ""):
        r = _support(index, lex, q)
        assert 0.0 <= r.score <= 1.0


def test_unseen_words_count_against_the_question(index, lex):
    covered = _support(index, lex, "password reset link")
    padded = _support(index, lex, "password reset link zebra quokka")
    assert padded.score < covered.score


def test_lexical_route_lets_a_low_cosine_question_pass_and_is_labelled(index):
    q = "What should my client do after receiving an HTTP 429 response?"
    off = Pipeline(index, PipelineConfig(threshold=0.99)).answer(q)
    on = Pipeline(index, PipelineConfig(threshold=0.99, lexical_threshold=0.2)).answer(q)
    assert off.status == "insufficient_evidence" and off.gate["passed_by"] is None
    assert on.status == "answered" and on.gate["passed_by"] == "lexical"
    assert on.gate["lexical_score"] >= 0.2 and on.gate["lexical"]["matched"]


def test_lexical_route_still_refuses_unsupported_questions(index):
    pipe = Pipeline(index, PipelineConfig(threshold=0.99, lexical_threshold=0.6))
    a = pipe.answer("Where can I find the cafeteria menu for next week?")
    assert a.status == "insufficient_evidence" and "lexical support" in a.reason


def test_dense_route_is_labelled_dense(index):
    a = Pipeline(index, PipelineConfig(threshold=0.2, lexical_threshold=0.99)).answer(
        "What must I provide for a duplicate payment refund?"
    )
    assert a.status == "answered" and a.gate["passed_by"] == "dense"


def test_old_decision_without_lexical_key_still_loads():
    cfg = PipelineConfig().to_dict()
    cfg.pop("lexical_threshold")
    assert PipelineConfig.from_dict(cfg).lexical_threshold is None


def test_lexical_threshold_is_midpoint_of_the_gap_or_off():
    labels = {"a": False, "b": False, "c": True, "d": True}
    tau, info = calibration.choose_lexical_threshold({"a": 0.62, "b": 0.66, "c": 0.57, "d": 0.11}, labels)
    assert tau == 0.59 and info["separable"] and info["gap"] == pytest.approx(0.05)
    tau, info = calibration.choose_lexical_threshold({"a": 0.5, "b": 0.66, "c": 0.57, "d": 0.11}, labels)
    assert tau is None and not info["separable"]  # overlapping groups: the lexical route stays off


def test_lexical_scores_use_calibration_cases_only(index):
    cfg = PipelineConfig()
    cases = calibration.load_cases("calibration")
    assert set(calibration.lexical_scores(index, cfg, cases)) == {c["id"] for c in cases}


def test_frozen_decision_records_the_lexical_threshold_and_its_history():
    rec = json.loads((calibration.REPORTS_DIR / "decision.json").read_text())
    assert rec["config"]["lexical_threshold"] is not None
    assert (calibration.REPORTS_DIR.parent / rec["supersedes"]["archived_as"]).exists()
    old = json.loads((calibration.REPORTS_DIR.parent / rec["supersedes"]["archived_as"]).read_text())
    assert old["config"].get("lexical_threshold") is None and old["config"]["threshold"] == 0.47


def test_archive_previous_numbers_files(tmp_path):
    (tmp_path / "decision.json").write_text(json.dumps({"config": {"lexical_threshold": None}}))
    (tmp_path / "calibration.md").write_text("old")
    first = calibration.archive_previous(tmp_path)
    second = calibration.archive_previous(tmp_path)
    assert first.name == "decision_v1_dense_only.json" and second.name == "decision_v2_dense_only.json"
    assert (tmp_path / "history" / "calibration_v1_dense_only.md").read_text() == "old"
