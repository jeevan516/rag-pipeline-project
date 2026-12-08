from src.explorer import outcome, perfect_range, question_scores, tally
from src.pipeline import Pipeline, PipelineConfig


def rows():
    return [
        {"id": "a", "set": "calibration", "question": "q", "should_abstain": False, "score": 0.6},
        {"id": "b", "set": "calibration", "question": "q", "should_abstain": False, "score": 0.5},
        {"id": "c", "set": "calibration", "question": "q", "should_abstain": True, "score": 0.3},
        {"id": "d", "set": "calibration", "question": "q", "should_abstain": True, "score": 0.4},
    ]


def test_outcomes_follow_the_threshold():
    r = rows()
    assert [outcome(x, 0.45) for x in r] == [
        "covered_answered",
        "covered_answered",
        "unsupported_refused",
        "unsupported_refused",
    ]
    assert tally(r, 0.55)["covered_turned_away"] == 1
    assert tally(r, 0.35)["unsupported_let_through"] == 1
    assert tally(r, 0.0)["unsupported_let_through"] == 2  # a threshold of zero lets everything through


def test_perfect_range_and_overlap():
    assert perfect_range(rows()) == (0.4, 0.5)
    r = rows()
    r[0]["score"] = 0.35  # a supported question below an unsupported one: no clean cut-off exists
    assert perfect_range(r) is None


def test_question_scores_cover_both_sets(index):
    out = question_scores(Pipeline(index, PipelineConfig()))
    assert len(out) == 22 and sum(r["set"] == "calibration" for r in out) == 6
