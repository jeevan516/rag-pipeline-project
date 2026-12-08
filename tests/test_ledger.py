from src.ingestion import Chunk
from src.ledger import build_ledger, supported_share
from src.retrieval import Hit

TEXT = "The requester must provide the invoice number and both payment references within 30 calendar days."


def _ev(text=TEXT, doc="billing-refunds"):
    chunk = Chunk(f"{doc}-0", doc, "T", 0, text, "T", 0, len(text), f"{doc}.md", "0" * 64)
    return [Hit(1, 0.9, chunk, 0.9)]


def test_verbatim_sentence_is_literal_with_a_character_span():
    (entry,) = build_ledger(TEXT + " [billing-refunds]", _ev())
    assert entry.support == "literal" and entry.chunk_id == "billing-refunds-0"
    start, end = entry.spans[0]
    assert _ev()[0].chunk.text[start:end].startswith("The requester") and end == len(TEXT) - 1


def test_span_survives_line_wrapping_in_the_source():
    wrapped = "The requester must provide the\ninvoice number and both payment\nreferences within 30 calendar days."
    (entry,) = build_ledger(TEXT + " [billing-refunds]", _ev(wrapped))
    assert entry.support == "literal" and wrapped[entry.spans[0][0] : entry.spans[0][1]].startswith("The requester")


def test_paraphrase_with_the_same_words_is_lexical_and_an_embellishment_goes_to_review():
    para = "You must provide the invoice number and both payment references within 30 calendar days. [billing-refunds]"
    assert build_ledger(para, _ev())[0].support == "lexical"
    invented = "Use the attendance reporting feature to upload the invoice number. [billing-refunds]"
    entry = build_ledger(invented, _ev())[0]
    assert entry.support == "review" and "featur" in entry.missing


def test_wrong_number_never_passes_as_lexical():
    entry = build_ledger(
        "The requester must provide the invoice number within 90 calendar days. [billing-refunds]", _ev()
    )[0]
    assert entry.support == "review"


def test_sentence_with_a_citation_outside_the_evidence_is_unsupported():
    assert build_ledger("Anything at all. [made-up-doc]", _ev())[0].support == "unsupported"


def test_trailing_citation_covers_the_earlier_sentences_of_the_paragraph():
    answer = "The requester must provide the invoice number and both payment references. Within 30 calendar days. [billing-refunds]"
    entries = build_ledger(answer, _ev())
    assert [e.citations for e in entries] == [["billing-refunds"]] * 2


def test_markdown_and_typographic_characters_are_normalised():
    answer = "The **requester** must provide the invoice number and both payment references within 30 calendar days. [billing-refunds]"
    assert build_ledger(answer, _ev())[0].support == "literal"


def test_supported_share_counts_literal_and_lexical_only():
    answer = TEXT + " [billing-refunds] Use the attendance reporting feature. [billing-refunds]"
    assert supported_share(build_ledger(answer, _ev())) == (1, 2)


def test_pipeline_answer_carries_the_ledger(index):
    from src.pipeline import Pipeline, PipelineConfig

    a = Pipeline(index, PipelineConfig(threshold=0.2)).answer("How long does a password reset link last?")
    assert a.status == "answered" and a.ledger and all(e.support == "literal" for e in a.ledger)
    assert a.to_dict()["ledger"][0]["spans"]
