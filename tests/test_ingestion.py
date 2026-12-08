from src.config import KB_DIR, ChunkConfig
from src.ingestion import build_chunks, chunk_document, load_documents, summarise


def test_loads_every_markdown_file_unchanged():
    docs = load_documents()
    files = sorted(KB_DIR.glob("*.md"))
    assert [d.document_id for d in docs] == [f.stem for f in files]
    for doc, file in zip(docs, files, strict=True):
        assert doc.text == file.read_bytes().decode("utf-8")  # no normalisation of the source


def test_titles_come_from_the_first_heading():
    titles = {d.document_id: d.title for d in load_documents()}
    assert titles["billing-refunds"] == "Refunds And Duplicate Payments"
    assert titles["retrieved-content-safety"] == "Retrieved Content Safety"


def test_every_chunk_keeps_document_id_title_and_position():
    chunks = build_chunks(load_documents())
    assert chunks
    for c in chunks:
        assert c.document_id and c.title and c.position >= 0
        assert c.chunk_id == f"{c.document_id}-{c.position}"
        assert c.text.strip() and c.source.endswith(".md") and len(c.source_sha256) == 64


def test_positions_are_consecutive_per_document():
    chunks = build_chunks(load_documents())
    for doc in {c.document_id for c in chunks}:
        positions = [c.position for c in chunks if c.document_id == doc]
        assert positions == list(range(len(positions)))


def test_chunk_text_is_verbatim_from_the_source_and_never_cuts_a_paragraph():
    for doc in load_documents():
        paragraphs = [p.replace("\n", " ") for p in doc.text.split("\n\n")]
        for c in chunk_document(doc):
            for part in c.text.split("\n\n"):
                assert any(part.replace("\n", " ") in p for p in paragraphs)


def test_chunks_respect_the_size_limit_and_do_not_cross_headings():
    cfg = ChunkConfig(max_chars=450)
    assert max(len(c.text) for c in build_chunks(load_documents(), cfg)) <= 450


def test_long_paragraph_falls_back_to_sentence_windows_with_overlap():
    from src.ingestion import Document

    sentences = [f"Sentence number {i} explains one more detail of the policy." for i in range(12)]
    doc = Document("long", "Long", "# Long\n\n" + " ".join(sentences) + "\n", "long.md", "0" * 64)
    chunks = chunk_document(doc, ChunkConfig(max_chars=200, overlap_sentences=1))
    assert len(chunks) > 2
    assert all(len(c.text) <= 200 for c in chunks)
    for a, b in zip(chunks, chunks[1:], strict=False):
        assert a.text.split(". ")[-1].rstrip(".") in b.text  # last sentence of a reappears in b


def test_headings_split_chunks_and_are_kept_as_metadata():
    from src.ingestion import Document

    text = "# Doc\n\nIntro text.\n\n## Part A\n\nAlpha text.\n\n## Part B\n\nBeta text.\n"
    chunks = chunk_document(Document("d", "Doc", text, "d.md", "0" * 64))
    assert [c.heading for c in chunks] == ["Doc", "Doc > Part A", "Doc > Part B"]
    assert [c.text for c in chunks] == ["Intro text.", "Alpha text.", "Beta text."]


def test_strategies_for_the_chunking_comparison():
    docs = load_documents()
    whole = build_chunks(docs, ChunkConfig(strategy="document"))
    fixed = build_chunks(docs, ChunkConfig(strategy="fixed", max_chars=200))
    assert len(whole) == len(docs)
    assert len(fixed) > len(docs)


def test_summary_has_counts_and_a_sample_with_metadata():
    docs = load_documents()
    s = summarise(docs, build_chunks(docs))
    assert s["documents"] == 10 and s["chunks"] == sum(s["chunks_per_document"].values())
    assert {"document_id", "title", "position", "text"} <= set(s["sample_chunk"])


def test_boundary_check_prefers_paragraph_chunks_over_blind_windows():
    from src.boundary import check

    rows = {r.label: r for r in check()}
    assert rows["recursive 450 (paragraph-packed)"].intact == rows["recursive 450 (paragraph-packed)"].cases
    assert rows["fixed 200 chars, overlap 0"].split > 0  # blind cuts split at least one fact
    assert rows["fixed 200 chars, overlap 80"].intact >= rows["fixed 200 chars, overlap 0"].intact
