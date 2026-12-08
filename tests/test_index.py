import pytest

from src.ingestion import build_chunks, load_documents
from src.retrieval import BM25, rrf, tokenize


def test_index_has_all_chunks_and_a_manifest(index):
    m = index.manifest
    assert m["chunks"] == len(index.chunks) > 10
    assert m["distance"] == "cosine" and m["dimension"] == index.embedder.dimension
    assert m["embedding_model"] and m["embedding_revision"]
    assert set(m["corpus_sha256"]) == {c.document_id for c in index.chunks.values()}


def test_dense_search_returns_top_k_with_metadata_and_scores(index):
    hits = index.search("What must I send for a duplicate payment refund?", k=3)
    assert len(hits) == 3
    assert [h.rank for h in hits] == [1, 2, 3]
    assert hits[0].score >= hits[1].score >= hits[2].score
    assert hits[0].chunk.document_id == "billing-refunds"
    assert hits[0].chunk.title and hits[0].chunk.position >= 0


def test_bm25_finds_the_exact_code(index):
    hits = index.search("HTTP 429", k=2, mode="bm25")
    assert hits[0].chunk.document_id == "technical-api-limits"


def test_hybrid_is_reciprocal_rank_fusion(index):
    hits = index.search("HTTP 429 backoff", k=3, mode="hybrid")
    assert hits and hits[0].chunk.document_id == "technical-api-limits"
    assert hits[0].score <= 2 / 61 + 1e-9  # best possible RRF score with two rankers


def test_rrf_uses_ranks_not_scores():
    fused = rrf([["a", "b", "c"], ["b", "a"]])
    assert fused["a"] == pytest.approx(1 / 61 + 1 / 62)
    assert fused["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert fused["c"] == pytest.approx(1 / 63)


def test_metadata_filter_narrows_candidates_before_ranking(index):
    hits = index.search("password", k=5, document_ids={"account-mfa"})
    assert hits and {h.chunk.document_id for h in hits} == {"account-mfa"}
    assert index.search("anything", k=3, document_ids={"does-not-exist"}) == []


def test_tokenizer_keeps_codes_whole():
    assert "429" in tokenize("HTTP 429 response")


def test_bm25_scores_rare_terms_higher():
    chunks = build_chunks(load_documents())
    scores = BM25(chunks).scores("exponential backoff")
    best = chunks[int(scores.argmax())]
    assert best.document_id == "technical-api-limits"


def test_rebuild_cli_writes_manifest(tmp_path, monkeypatch, capsys):
    import src.cli as cli

    monkeypatch.setattr(cli, "STORAGE_DIR", tmp_path)
    assert cli.main(["rebuild", "--hash-embedder", "--storage", str(tmp_path / "q")]) == 0
    out = capsys.readouterr().out
    assert "chunks" in out and "Sample chunk" in out
    assert (tmp_path / "index_manifest.json").exists()
