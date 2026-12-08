"""Command line: rebuild the index, inspect it, ask a question. More commands arrive with later milestones."""

from __future__ import annotations

import argparse
import json
import sys

from . import config
from .config import STORAGE_DIR, ChunkConfig
from .embeddings import HashEmbedder, default_embedder
from .ingestion import build_chunks, load_documents, summarise
from .retrieval import Index


def build_index(embedder=None, storage_path: str | None = None, chunk_config: ChunkConfig = ChunkConfig()) -> Index:
    """Load the unchanged Markdown sources, chunk them and index the chunks. This is the rebuild."""
    documents = load_documents()
    chunks = build_chunks(documents, chunk_config)
    index = Index(embedder or default_embedder(), storage_path)
    index.build(documents, chunks, chunk_config)
    return index


def cmd_rebuild(args: argparse.Namespace) -> int:
    path = args.storage or config.vector_storage_path() or str(STORAGE_DIR / "qdrant")
    embedder = HashEmbedder() if args.hash_embedder else None
    documents = load_documents()
    chunks = build_chunks(documents)
    summary = summarise(documents, chunks)
    index = build_index(embedder, path)
    index.save_manifest(STORAGE_DIR / "index_manifest.json")
    print(f"Rebuilt index from {summary['documents']} documents -> {summary['chunks']} chunks")
    for doc, n in summary["chunks_per_document"].items():
        print(f"  {doc:28s} {n} chunk(s)")
    print("Sample chunk:")
    print(json.dumps(summary["sample_chunk"], indent=2))
    print("Index config:")
    print(json.dumps(index.manifest, indent=2))
    return 0


def cmd_boundary(args: argparse.Namespace) -> int:
    from .boundary import check, to_markdown

    print(to_markdown(check()))
    return 0


def main(argv: list[str] | None = None) -> int:
    config.load_env()
    parser = argparse.ArgumentParser(prog="python -m src", description="Northstar support RAG")
    sub = parser.add_subparsers(dest="command", required=True)
    rebuild = sub.add_parser("rebuild", help="rebuild the vector index from data/knowledge_base")
    rebuild.add_argument("--storage", help="Qdrant local storage directory (default storage/qdrant)")
    rebuild.add_argument("--hash-embedder", action="store_true", help="offline test embedder instead of MiniLM")
    rebuild.set_defaults(func=cmd_rebuild)
    boundary = sub.add_parser(
        "boundary", help="evidence-phrase boundary check of the chunking strategies (calibration set)"
    )
    boundary.set_defaults(func=cmd_boundary)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
