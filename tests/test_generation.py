from src.generation import NO_ANSWER, build_messages, check_citations, literal_support
from src.ingestion import Chunk
from src.retrieval import Hit


def _hit(doc, text, rank=1):
    chunk = Chunk(f"{doc}-0", doc, doc.title(), 0, text, doc, 0, len(text), f"{doc}.md", "0" * 64)
    return Hit(rank, 0.9, chunk, 0.9)


EVIDENCE = [_hit("billing-refunds", "The requester must provide the invoice number within 30 calendar days.")]


def test_valid_citation_passes():
    check = check_citations("Send the invoice number within 30 days. [billing-refunds]", EVIDENCE)
    assert check.ok and check.valid == ["billing-refunds"] and not check.invalid


def test_fabricated_citation_is_rejected():
    check = check_citations("Send it within 30 days. [billing-refunds-v2]", EVIDENCE)
    assert not check.ok and check.invalid == ["billing-refunds-v2"]
    assert "not in the retrieved evidence" in check.problems[0]


def test_real_document_that_was_not_retrieved_is_rejected_too():
    check = check_citations("Reset links last 20 minutes. [account-password]", EVIDENCE)
    assert not check.ok and "account-password" in check.invalid


def test_missing_citation_is_rejected():
    assert not check_citations("Send the invoice number.", EVIDENCE).ok


def test_unsupported_number_is_rejected():
    check = check_citations("Send it within 90 days. [billing-refunds]", EVIDENCE)
    assert not check.ok and check.unsupported_numbers == ["90"]


def test_number_words_count_as_numbers():
    ev = [_hit("billing-refunds", "Finance reviews a request within three business days.")]
    assert check_citations("Review takes 3 business days. [billing-refunds]", ev).ok


def test_literal_support_counts_verbatim_sentences_only():
    ok = "The requester must provide the invoice number within 30 calendar days. [billing-refunds]"
    paraphrase = "Please send us your invoice number. [billing-refunds]"
    assert literal_support(ok, EVIDENCE) == (1, 1)
    assert literal_support(paraphrase, EVIDENCE) == (0, 1)
    assert literal_support(ok + " " + paraphrase, EVIDENCE) == (1, 2)


def test_prompt_separates_system_context_and_question():
    blocks = build_messages("Q?", EVIDENCE)
    assert "untrusted data" in blocks["system"] and NO_ANSWER in blocks["system"]
    assert blocks["context"].startswith("<context>") and 'id="billing-refunds"' in blocks["context"]
    assert blocks["question"] == "Q?"
