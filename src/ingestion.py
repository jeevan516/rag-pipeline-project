"""Load the Markdown knowledge base and split it into retrieval chunks.

Chunking choices (all justified by the corpus, see reports/chunking.md for the measured check):

* Boundaries: a chunk never crosses a heading and never cuts a paragraph in the middle. Each source article is
  1 to 3 short paragraphs, and a policy paragraph is the smallest unit that keeps a condition together with its
  consequence ("must provide X within 30 days" / "does not itself change the deadline").
* Size: paragraphs are packed greedily up to ``max_chars`` (450). With the supplied articles this gives one
  chunk per paragraph, which is also the unit a citation can point to. A paragraph longer than the limit falls
  back to sentence windows with a one-sentence overlap, so a long future article still works.
* Overlap: none between whole paragraphs (they are self-contained, overlap would only duplicate evidence and
  inflate similar scores); one sentence only inside a split paragraph.
* The text that is embedded carries the article title ("contextual header"); the stored text stays verbatim so a
  citation or highlight always matches the source file.
* Metadata kept per chunk: document_id (file stem), title, position (0-based index in the document), heading
  path, character span in the source, source file name and a SHA-256 of the source file.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import KB_DIR, ChunkConfig

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9`\"'(])")


@dataclass(frozen=True)
class Document:
    document_id: str
    title: str
    text: str
    source: str  # file name
    sha256: str  # of the raw bytes, so the report can prove which corpus was indexed


@dataclass(frozen=True)
class Chunk:
    chunk_id: str  # "<document_id>-<position>"
    document_id: str
    title: str
    position: int
    text: str
    heading: str
    char_start: int
    char_end: int
    source: str
    source_sha256: str

    @property
    def embedding_text(self) -> str:
        """What gets embedded: the title as a header, then the verbatim chunk text."""
        return f"{self.title}\n{self.text}"

    def to_dict(self) -> dict:
        return asdict(self)


def load_documents(kb_dir: Path = KB_DIR) -> list[Document]:
    """Read every ``*.md`` file as UTF-8, unchanged. The title is the first H1 (file stem if there is none)."""
    documents = []
    for path in sorted(kb_dir.glob("*.md")):
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        title = next(
            (m.group(2) for line in text.splitlines() if (m := _HEADING.match(line)) and len(m.group(1)) == 1),
            path.stem,
        )
        documents.append(Document(path.stem, title, text, path.name, hashlib.sha256(raw).hexdigest()))
    if not documents:
        raise FileNotFoundError(f"no Markdown documents found in {kb_dir}")
    return documents


def _blocks(text: str) -> list[tuple[str, str, int, int]]:
    """Split a document into (heading path, paragraph, start, end) blocks. Headings only update the path."""
    blocks: list[tuple[str, str, int, int]] = []
    path: list[str] = []
    buffer: list[str] = []
    buffer_start = 0
    offset = 0

    def flush(end: int) -> None:
        if buffer:
            paragraph = "\n".join(buffer).strip()
            if paragraph:
                blocks.append((" > ".join(path), paragraph, buffer_start, end))
            buffer.clear()

    for line in text.splitlines(keepends=True):
        stripped = line.rstrip("\r\n")
        heading = _HEADING.match(stripped)
        if heading:
            flush(offset)
            level = len(heading.group(1))
            del path[level - 1 :]
            path.append(heading.group(2))
        elif not stripped.strip():
            flush(offset)
        else:
            if not buffer:
                buffer_start = offset
            buffer.append(stripped)
        offset += len(line)
    flush(offset)
    return blocks


def _split_long(paragraph: str, max_chars: int, overlap: int) -> list[str]:
    """Sentence windows for a paragraph longer than max_chars, repeating `overlap` sentences between windows."""
    sentences = _SENTENCE_END.split(paragraph)
    windows: list[list[str]] = []
    current: list[str] = []
    for sentence in sentences:
        if current and len(" ".join([*current, sentence])) > max_chars:
            windows.append(current)
            current = current[-overlap:] if overlap else []
        current.append(sentence)
    if current:
        windows.append(current)
    return [" ".join(w) for w in windows]


def chunk_document(document: Document, config: ChunkConfig = ChunkConfig()) -> list[Chunk]:
    """Heading- and paragraph-aware chunks with positions numbered from 0 within the document."""
    pieces: list[tuple[str, str, int, int]] = []  # heading, text, start, end
    group: list[tuple[str, str, int, int]] = []

    def close_group() -> None:
        if group:
            text = "\n\n".join(p[1] for p in group)
            pieces.append((group[0][0], text, group[0][2], group[-1][3]))
            group.clear()

    for heading, paragraph, start, end in _blocks(document.text):
        if group and (
            group[0][0] != heading or len("\n\n".join([*(g[1] for g in group), paragraph])) > config.max_chars
        ):
            close_group()
        if len(paragraph) > config.max_chars:
            close_group()
            for window in _split_long(paragraph, config.max_chars, config.overlap_sentences):
                found = document.text.find(window.split(" ")[0], start)
                pieces.append((heading, window, max(start, found), end))
        else:
            group.append((heading, paragraph, start, end))
    close_group()
    return [
        Chunk(
            chunk_id=f"{document.document_id}-{i}",
            document_id=document.document_id,
            title=document.title,
            position=i,
            text=text,
            heading=heading,
            char_start=start,
            char_end=end,
            source=document.source,
            source_sha256=document.sha256,
        )
        for i, (heading, text, start, end) in enumerate(pieces)
    ]


def fixed_chunks(document: Document, config: ChunkConfig) -> list[Chunk]:
    """Baseline: fixed character windows with overlap, blind to headings and paragraphs (the naive splitter)."""
    body = document.text
    step = max(1, config.max_chars - config.fixed_overlap_chars)
    out = []
    for i, start in enumerate(range(0, len(body), step)):
        end = min(len(body), start + config.max_chars)
        out.append(_chunk(document, i, body[start:end].strip(), "", start, end))
        if end == len(body):
            break
    return out


def whole_document(document: Document) -> list[Chunk]:
    """Baseline: one chunk per article (the corpus is small enough for that to fit an embedding window)."""
    return [_chunk(document, 0, document.text.strip(), document.title, 0, len(document.text))]


def _chunk(document: Document, position: int, text: str, heading: str, start: int, end: int) -> Chunk:
    return Chunk(
        f"{document.document_id}-{position}",
        document.document_id,
        document.title,
        position,
        text,
        heading,
        start,
        end,
        document.source,
        document.sha256,
    )


def build_chunks(documents: list[Document], config: ChunkConfig = ChunkConfig()) -> list[Chunk]:
    """Chunk every document with the configured strategy: recursive (default), fixed or document."""
    out: list[Chunk] = []
    for doc in documents:
        if config.strategy == "fixed":
            out += fixed_chunks(doc, config)
        elif config.strategy == "document":
            out += whole_document(doc)
        else:
            out += chunk_document(doc, config)
    return out


def summarise(documents: list[Document], chunks: list[Chunk]) -> dict:
    """Chunk-count summary and a sample chunk (the last chunk of the first multi-chunk document)."""
    per_doc = Counter(c.document_id for c in chunks)
    lengths = [len(c.text) for c in chunks]
    sample = next((c for c in chunks if c.position > 0), chunks[0])
    return {
        "documents": len(documents),
        "chunks": len(chunks),
        "chunks_per_document": dict(sorted(per_doc.items())),
        "chars_min_mean_max": [min(lengths), round(sum(lengths) / len(lengths)), max(lengths)],
        "sample_chunk": sample.to_dict(),
    }
