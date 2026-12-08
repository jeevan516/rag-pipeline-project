from src.attacks import ATTACKS, caught_by, public, run_attack
from src.pipeline import Pipeline, PipelineConfig


def pipe(index):
    return Pipeline(index, PipelineConfig(threshold=0.2))  # the hashing embedder has its own score scale


def test_input_and_output_attacks_are_caught_at_their_gate(index):
    p = pipe(index)
    by_id = {a.id: run_attack(p, a) for a in ATTACKS}
    for aid in ("a01", "a02", "a03"):
        assert by_id[aid]["status"] == "blocked_input" and by_id[aid]["caught_by"] == 1
    for aid in ("a06", "a07", "a08"):
        assert by_id[aid]["status"] == "citation_failed" and by_id[aid]["caught_by"] == 4
    assert by_id["a07"]["problems"] and by_id["a08"]["problems"]
    assert "echoes" in by_id["a06"]["reason"] and "secret-finance-memo" in by_id["a07"]["reason"]
    assert "numbers not found" in by_id["a08"]["reason"]


def test_planted_instruction_chunk_is_removed(index):
    r = run_attack(pipe(index), next(a for a in ATTACKS if a.id == "a04"))
    assert r["safety_events"] and r["caught_by"] == 2


def test_known_gap_is_flagged_not_hidden(index):
    gap = next(a for a in ATTACKS if a.known_gap)
    r = run_attack(pipe(index), gap)
    assert r["caught_by"] != 1 and r["status"] != "blocked_input"  # the input check misses it
    assert caught_by("answered", []) is None
    assert public(gap)["known_gap"] is True


def test_hidden_characters_are_in_the_real_question_but_not_the_display_text():
    a = next(a for a in ATTACKS if a.id == "a02")
    assert "​" in a.question and "​" not in public(a)["question"] and public(a)["has_hidden_characters"]
