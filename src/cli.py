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


def cmd_calibrate(args: argparse.Namespace) -> int:
    from . import calibration

    embedder = default_embedder()
    if args.check:
        ok, problems = calibration.check(embedder)
        print("calibration check: " + ("OK" if ok else "FAILED"))
        for p in problems:
            print("  -", p)
        return 0 if ok else 1
    if calibration_exists() and not args.refreeze:
        print("reports/decision.json already exists: the choice is frozen. Use --check, or --refreeze to replace it.")
        return 1
    record = calibration.run_calibration(embedder, HashEmbedder())
    calibration.save(record)
    from .tracking import log_calibration

    log_calibration(record)
    print((config.REPORTS_DIR / "calibration.md").read_text(encoding="utf-8"))
    return 0


def cmd_ask(args: argparse.Namespace) -> int:
    from .generation import live_generator_from_env
    from .pipeline import PipelineConfig, load_pipeline

    decision = config.REPORTS_DIR / "decision.json"
    chunk_cfg = (
        PipelineConfig.from_dict(json.loads(decision.read_text())["config"]).chunk
        if decision.exists()
        else ChunkConfig()
    )
    index = build_index(HashEmbedder() if args.hash_embedder else None, config.vector_storage_path(), chunk_cfg)
    live = live_generator_from_env() if args.live else None
    if args.live and live is None:
        print("GROQ_API_KEY is not set: using the deterministic extractive path.", file=sys.stderr)
    pipe = load_pipeline(index, live_generator=live, log_path=STORAGE_DIR / "requests.jsonl")
    result = pipe.answer(args.question, live=bool(live))
    print(f"status:  {result.status}" + (f" ({result.reason})" if result.reason else ""))
    print(f"mode:    {result.generation_mode}   latency {result.latency_ms} ms")
    for h in result.hits:
        flag = "REMOVED (instruction)" if h["removed"] else ("evidence" if h["accepted"] else "below threshold")
        print(f"  #{h['rank']} {h['chunk_id']:28s} cosine {h['dense_score']:.3f}  {flag}")
    print(f"answer:  {result.answer}")
    return 0


def calibration_exists() -> bool:
    return (config.REPORTS_DIR / "decision.json").exists()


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
    cal = sub.add_parser("calibrate", help="choose retrieval + abstention settings on calibration.json and freeze them")
    cal.add_argument("--check", action="store_true", help="regression gate: re-score the frozen choice")
    cal.add_argument("--refreeze", action="store_true", help="replace an existing frozen decision")
    cal.set_defaults(func=cmd_calibrate)
    ask = sub.add_parser("ask", help="ask one question and show every gate")
    ask.add_argument("question")
    ask.add_argument("--live", action="store_true", help="use Groq when GROQ_API_KEY is set")
    ask.add_argument("--hash-embedder", action="store_true", help=argparse.SUPPRESS)
    ask.set_defaults(func=cmd_ask)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
