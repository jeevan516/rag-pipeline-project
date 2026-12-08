import pytest

from src import gates
from src.gates import CaseSignals, separation
from src.pipeline import PipelineConfig


def _row(abstain, dense, margin=0.1, coverage=0.5, idf=0.5):
    return CaseSignals("c", "q", abstain, dense, margin, coverage, idf, [])


def test_separation_reports_the_gap_and_whether_it_exists():
    rows = [_row(False, 0.6), _row(False, 0.5), _row(True, 0.4), _row(True, 0.2)]
    v = separation(rows, "dense")
    assert v["separates"] and v["gap"] == pytest.approx(0.1)
    rows[2] = _row(True, 0.55)
    assert not separation(rows, "dense")["separates"]


def test_signals_on_the_calibration_set_with_the_test_embedder(index):
    rows = gates.study(index, PipelineConfig(threshold=0.2), "calibration")
    assert len(rows) == 6
    for r in rows:
        assert 0 <= r.coverage <= 1 and 0 <= r.idf_cover <= 1 and r.margin >= 0


def test_markdown_states_that_the_post_hoc_table_is_not_for_selection(index):
    cal = gates.study(index, PipelineConfig(threshold=0.2), "calibration")
    post = gates.study(index, PipelineConfig(threshold=0.2), "questions")
    text = gates.to_markdown(cal, post)
    assert "NOT used to choose anything" in text and "## Calibration set" in text
