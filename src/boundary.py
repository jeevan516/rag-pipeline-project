"""Evidence-phrase boundary check: does a chunking strategy cut the answer evidence in half?

For every supported calibration case, the required terms must all appear inside ONE chunk of an expected source
document, otherwise a retriever can return the right article and still hand the model only half of the fact.
Only calibration.json is used here (final questions are not looked at while choosing chunking). The check needs no
model, so it is deterministic and fast; the retrieval effect of each strategy is measured in calibration.py.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from .config import EVAL_DIR, ChunkConfig
from .ingestion import Chunk, build_chunks, load_documents

CANDIDATES: list[tuple[str, ChunkConfig]] = [
    ("fixed 200 chars, overlap 0", ChunkConfig(strategy="fixed", max_chars=200, fixed_overlap_chars=0)),
    ("fixed 200 chars, overlap 80", ChunkConfig(strategy="fixed", max_chars=200, fixed_overlap_chars=80)),
    ("fixed 450 chars, overlap 80", ChunkConfig(strategy="fixed", max_chars=450, fixed_overlap_chars=80)),
    ("recursive 450 (paragraph-packed)", ChunkConfig(strategy="recursive", max_chars=450)),
    ("recursive 250 (one paragraph each)", ChunkConfig(strategy="recursive", max_chars=250)),
    ("whole document", ChunkConfig(strategy="document")),
]


@dataclass(frozen=True)
class BoundaryRow:
    label: str
    config: ChunkConfig
    chunks: int
    mean_chars: int
    intact: int  # supported cases whose evidence terms all sit in one chunk
    split: int  # right article, but the terms are spread over several chunks
    cases: int


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def evidence_in_one_chunk(chunks: list[Chunk], case: dict) -> tuple[bool, bool]:
    """-> (all terms in one chunk, all terms present somewhere in the expected documents)."""
    own = [_norm(c.text) for c in chunks if c.document_id in case["expected_sources"]]
    terms = [_norm(t) for t in case["required_terms"]]
    return any(all(t in c for t in terms) for c in own), all(t in " ".join(own) for t in terms)


def check(cases: list[dict] | None = None) -> list[BoundaryRow]:
    cases = cases if cases is not None else json.loads((EVAL_DIR / "calibration.json").read_text(encoding="utf-8"))
    supported = [c for c in cases if not c["should_abstain"]]
    documents = load_documents()
    rows = []
    for label, cfg in CANDIDATES:
        chunks = build_chunks(documents, cfg)
        results = [evidence_in_one_chunk(chunks, c) for c in supported]
        intact = sum(1 for one, _ in results if one)
        split = sum(1 for one, anywhere in results if anywhere and not one)
        rows.append(
            BoundaryRow(
                label,
                cfg,
                len(chunks),
                round(sum(len(c.text) for c in chunks) / len(chunks)),
                intact,
                split,
                len(supported),
            )
        )
    return rows


def to_markdown(rows: list[BoundaryRow]) -> str:
    lines = [
        "| Strategy | Chunks | Mean chars | Evidence intact in one chunk | Evidence split across chunks |",
        "|---|---:|---:|---:|---:|",
    ]
    for r in rows:
        lines.append(f"| {r.label} | {r.chunks} | {r.mean_chars} | {r.intact}/{r.cases} | {r.split}/{r.cases} |")
    return "\n".join(lines)
