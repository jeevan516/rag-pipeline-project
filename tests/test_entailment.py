import pytest

from src.entailment import (
    ENTAILED,
    NOT_ENTAILED,
    REVIEW,
    Entailment,
    NliEntailer,
    OverlapEntailer,
    annotate_ledger,
    classify,
    default_entailer,
    is_claim,
    negation_count,
    nli_available,
    premise_for,
)
from src.evaluation import aggregate
from src.ledger import build_ledger
from src.pipeline import Pipeline, PipelineConfig

Q = "What should my client do after receiving an HTTP 429 response?"


class FixedGenerator:
    mode, model = "test double", "fixed"

    def __init__(self, text):
        self.text = text

    def generate(self, question, evidence):
        return self.text


class StubEntailer:
    """Maps a sentence to a state so the gating logic is tested without any model."""

    name, entailed_at, not_entailed_below = "stub", 0.5, 0.1

    def __init__(self, table=None, default=0.9):
        self.table, self.default = table or {}, default

    def score(self, premise, hypothesis):
        return Entailment(next((p for k, p in self.table.items() if k in hypothesis), self.default))


@pytest.fixture()
def pipe(index):
    return Pipeline(index, PipelineConfig(threshold=0.2), entailer=StubEntailer({"zebra": 0.01, "Maybe": 0.3}))


def test_classify_uses_the_two_fixed_cutoffs():
    e = StubEntailer()
    assert classify(e, Entailment(0.5)) == ENTAILED and classify(e, Entailment(0.49)) == REVIEW
    assert classify(e, Entailment(0.1)) == REVIEW and classify(e, Entailment(0.09)) == NOT_ENTAILED


def test_overlap_standin_catches_a_changed_number_and_a_negation():
    premise = "The API accepts 60 requests per minute per API key. Clients must wait and retry."
    e = OverlapEntailer()
    assert classify(e, e.score(premise, "The API accepts 60 requests per minute per API key.")) == ENTAILED
    assert classify(e, e.score(premise, "The API accepts 100 requests per minute per API key.")) == NOT_ENTAILED
    assert classify(e, e.score(premise, "Clients must not wait and retry.")) == NOT_ENTAILED
    assert classify(e, e.score(premise, "Quantum cafeteria bicycles park nearby.")) == NOT_ENTAILED
    assert negation_count("Don't do it, never") == 2


def test_premise_is_the_best_overlapping_sentences_in_source_order():
    text = "Alpha one. Beta two three. Gamma four five six. Delta seven."
    assert premise_for("gamma four", text, window=1) == "Gamma four five six."
    assert premise_for("alpha gamma", text, window=2) == "Alpha one. Gamma four five six."
    assert premise_for("anything", "Single sentence.", window=2) == "Single sentence."


def test_ledger_annotation_marks_verbatim_unsupported_and_checked(index):
    hits = index.search("How long does a password reset link last?", 3, "hybrid")
    first = hits[0].chunk.text.split(". ")[0].rstrip(".") + "."
    cite = f"[{hits[0].chunk.document_id}]"
    ledger = build_ledger(f"{first} A zebra paraphrase of it that rewrites the password reset rule. {cite}", hits)
    counts = annotate_ledger(ledger, hits, StubEntailer({"zebra": 0.01}))
    verbatim = [e for e in ledger if e.entail_method == "verbatim"]
    zebra = next(e for e in ledger if "zebra" in e.sentence)
    assert verbatim and all(e.entailment == ENTAILED for e in verbatim)
    assert zebra.entailment == NOT_ENTAILED and zebra.entail_premise and zebra.entail_method == "stub"
    assert sum(counts.values()) == len(ledger)
    nocite = build_ledger("Something with no source.", hits)
    annotate_ledger(nocite, hits, StubEntailer())
    assert nocite[0].support == "unsupported" and nocite[0].entailment == NOT_ENTAILED
    assert nocite[0].entail_method == "no citation"


def test_not_entailed_live_sentence_falls_back_to_the_extractive_answer(pipe):
    text = "A zebra is definitely the password reset link for clients. [technical-api-limits]"
    a = pipe.answer(Q, generator=FixedGenerator(text), entail=True)
    assert a.status == "answered" and a.entailment["state"] == "fallback"
    assert a.generation_mode.startswith("extractive") and "zebra" not in a.answer
    assert a.entailment["rejected_answer"] == text and "not entailed" in a.reason
    assert all(e.entailment == ENTAILED for e in a.ledger)  # the extractive answer is verbatim


def test_entailed_answer_is_kept_and_review_state_is_reported(index):
    pipe = Pipeline(index, PipelineConfig(threshold=0.2), entailer=StubEntailer({"Maybe": 0.3}))
    kept = pipe.answer(
        Q,
        generator=FixedGenerator("Clients should wait and retry using exponential backoff. [technical-api-limits]"),
        entail=True,
    )
    assert kept.entailment["state"] == "checked" and kept.answer.startswith("Clients should")
    review = pipe.answer(
        Q, generator=FixedGenerator("Maybe wait a bit and retry the request later. [technical-api-limits]"), entail=True
    )
    assert review.entailment["state"] == "review" and review.generation_mode == "test double"
    assert review.entailment["counts"]["review"] == 1


def test_check_runs_only_for_live_answers_by_default(pipe):
    extractive = pipe.answer("What must I provide for a duplicate payment refund?")
    assert extractive.entailment is None  # verbatim by construction: no model call
    doubled = pipe.answer(
        Q, generator=FixedGenerator("A zebra is definitely the password reset link for clients. [technical-api-limits]")
    )
    assert doubled.entailment is None and doubled.status == "answered"  # attack-gallery style override: unchanged


def test_no_entailer_means_no_check(index):
    a = Pipeline(index, PipelineConfig(threshold=0.2)).answer(
        Q,
        generator=FixedGenerator("A zebra is definitely the password reset link for clients. [technical-api-limits]"),
        entail=True,
    )
    assert a.entailment is None


def test_request_log_records_the_entailment(index, tmp_path):
    log = tmp_path / "r.jsonl"
    p = Pipeline(index, PipelineConfig(threshold=0.2), log_path=log, entailer=StubEntailer({"zebra": 0.0}))
    p.answer(
        Q,
        generator=FixedGenerator("A zebra is definitely the password reset link for clients. [technical-api-limits]"),
        entail=True,
    )
    line = log.read_text().splitlines()[0]
    assert '"state": "fallback"' in line and '"counts"' in line


def test_metrics_count_judged_sentences_and_fallbacks():
    base = {
        "should_abstain": False,
        "status": "answered",
        "generation_mode": "live",
        "correct_decision": True,
        "recall": 1,
        "hit": 1,
        "rr": 1,
        "relevance": 1,
        "citations_correct": True,
        "citation_precision": 1,
        "latency_ms": 1.0,
        "sentences": 1,
        "literal_supported": 0,
    }
    rows = [
        {**base, "entailment": {"state": "fallback", "counts": {"entailed": 1, "review": 0, "not_entailed": 1}}},
        {**base, "entailment": {"state": "review", "counts": {"entailed": 2, "review": 1, "not_entailed": 0}}},
    ]
    m = aggregate(rows)
    assert m["entailment_sentences"] == 5 and m["entailment_fallbacks"] == 1 and m["entailment_review_answers"] == 1
    assert m["entailment_entailed_share"] == pytest.approx(0.6)
    assert "entailment_sentences" not in aggregate([{**base}])


def test_default_entailer_honours_the_environment(monkeypatch):
    monkeypatch.setenv("NORTHSTAR_ENTAILER", "overlap")
    assert isinstance(default_entailer(), OverlapEntailer)
    monkeypatch.setenv("NORTHSTAR_ENTAILER", "nli")
    assert isinstance(default_entailer(), NliEntailer)


@pytest.mark.model
@pytest.mark.skipif(not nli_available(), reason="NLI model not in the local cache (CI is offline)")
def test_real_nli_model_separates_support_from_contradiction():
    e = NliEntailer()
    premise = "Northstar's project API accepts 60 requests per minute per API key."
    assert classify(e, e.score(premise, "The API accepts 60 requests per minute per key.")) == ENTAILED
    assert classify(e, e.score(premise, "The API accepts 100 requests per minute.")) == NOT_ENTAILED


def test_fragments_are_not_checked_and_never_trigger_a_fallback(index):
    assert not is_claim("No.") and not is_claim("When you request an extension, you should include:")
    assert not is_claim("The new deadline you are requesting")
    assert is_claim("Clients receiving 429 should wait and retry using exponential backoff.")
    pipe = Pipeline(index, PipelineConfig(threshold=0.2), entailer=StubEntailer(default=0.0))
    a = pipe.answer(Q, generator=FixedGenerator("Qqq. When you retry: [technical-api-limits]"), entail=True)
    assert a.entailment["state"] == "checked" and a.entailment["counts"]["not_checked"] == 2
    assert a.generation_mode == "test double" and a.answer.startswith("Qqq.")
