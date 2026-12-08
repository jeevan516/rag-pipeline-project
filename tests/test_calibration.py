import json

import pytest

from src import calibration
from src.calibration import Candidate
from src.embeddings import HashEmbedder


def _cand(tops):
    labels = {"a": False, "b": False, "c": True, "d": True}
    return Candidate("s", "dense", 3, 1.0, 1.0, 1.0, dict(zip(labels, tops, strict=True)), labels)


def test_threshold_is_midpoint_of_the_error_free_gap():
    c = _cand([0.53, 0.50, 0.44, 0.29])
    c.finalize()
    assert c.separable and c.best_accuracy == 1.0 and c.threshold == 0.47 and c.gap == pytest.approx(0.06)
    assert c.confusion_at(0.47) == {
        "covered_turned_away": 0,
        "unsupported_let_through": 0,
        "covered_answered": 2,
        "unsupported_abstained": 2,
    }


def test_overlapping_scores_pick_best_accuracy_and_flag_not_separable():
    c = _cand([0.6, 0.35, 0.40, 0.2])
    c.finalize()
    assert not c.separable and c.best_accuracy == 0.75
    assert c.confusion_at(0.5)["covered_turned_away"] == 1


def test_choose_prefers_accuracy_then_recall_then_order():
    a, b = _cand([0.53, 0.50, 0.44, 0.29]), _cand([0.53, 0.50, 0.44, 0.29])
    a.finalize(), b.finalize()
    assert calibration.choose([a, b]) is a  # a full tie keeps the sweep (simplicity) order
    b.probe_mrr = 0.9
    assert calibration.choose([a, b]) is a  # probes are informational, they never decide
    b.recall = 0.5
    assert calibration.choose([a, b]) is a  # but never override calibration recall


def test_baseline_strategies_are_not_eligible_even_if_better():
    a, b = _cand([0.53, 0.50, 0.44, 0.29]), _cand([0.9, 0.8, 0.1, 0.1])
    b.eligible = False
    a.finalize(), b.finalize()
    assert calibration.choose([b, a]) is a


def test_sweep_runs_offline_on_the_calibration_set():
    cands, indexes = calibration.sweep_retrieval(HashEmbedder(), calibration.load_cases("calibration"))
    assert len(cands) == len(calibration.STRATEGIES) * len(calibration.MODES) * len(calibration.KS)
    assert set(indexes) == {n for n, _ in calibration.STRATEGIES}


def test_calibration_never_reads_the_final_questions(monkeypatch):
    opened = []
    real = calibration.load_cases
    monkeypatch.setattr(calibration, "load_cases", lambda name: opened.append(name) or real(name))
    calibration.sweep_retrieval(HashEmbedder(), calibration.load_cases("calibration"))
    assert set(opened) == {"calibration"}


def test_frozen_decision_matches_the_data_files():
    path = calibration.REPORTS_DIR / "decision.json"
    if not path.exists():
        pytest.skip("not frozen yet")
    rec = json.loads(path.read_text())
    assert rec["calibration_sha256"] == calibration.file_sha256(calibration.EVAL_DIR / "calibration.json")
    assert rec["questions_sha256_at_freeze"] == calibration.file_sha256(calibration.EVAL_DIR / "questions.json")
