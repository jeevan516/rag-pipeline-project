"""Settings: environment variables with documented defaults, plus fixed project paths."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
KB_DIR = ROOT / "data" / "knowledge_base"
EVAL_DIR = ROOT / "data" / "evaluation"
REPORTS_DIR = ROOT / "reports"
STORAGE_DIR = ROOT / "storage"

# Pinned so an index built today can be rebuilt identically later (commit of the model repository on the Hub).
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_EMBEDDING_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"

COLLECTION = "northstar_kb"


@dataclass(frozen=True)
class ChunkConfig:
    """Chunking parameters. See docs in ingestion.py for why these values."""

    strategy: str = "recursive"  # recursive (headings, then paragraphs, then sentences) | fixed | document
    max_chars: int = 450  # paragraphs are packed into a chunk until this size is reached
    fixed_overlap_chars: int = 80  # only the "fixed" baseline uses character overlap
    overlap_sentences: int = 1  # only used when one paragraph alone is longer than max_chars


def _env(name: str, default: str) -> str:
    value = os.environ.get(name, "").strip()
    return value or default


def load_env() -> None:
    """Read .env if present (a missing file is fine: the no-key path needs nothing)."""
    load_dotenv(ROOT / ".env", override=False)


def embedding_model() -> tuple[str, str]:
    """Return (model name, revision). A custom model must come with its own revision or none (latest)."""
    name = _env("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
    default_rev = DEFAULT_EMBEDDING_REVISION if name == DEFAULT_EMBEDDING_MODEL else ""
    return name, _env("EMBEDDING_REVISION", default_rev)


def vector_storage_path() -> str | None:
    """Directory for a persisted Qdrant local collection; None keeps the index in memory."""
    value = os.environ.get("VECTOR_STORAGE_PATH", "").strip()
    return value or None
