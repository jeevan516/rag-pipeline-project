"""Command line: rebuild the index, inspect it, ask a question. More commands arrive with later milestones."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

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
    previous = calibration.archive_previous()
    if previous:
        record["supersedes"] = {
            "archived_as": f"reports/history/{previous.name}",
            "note": "the earlier frozen decision is kept in reports/history/ and was not edited",
        }
        print(f"Previous decision archived to {previous}")
    calibration.save(record)
    from .tracking import log_calibration

    log_calibration(record)
    print((config.REPORTS_DIR / "calibration.md").read_text(encoding="utf-8"))
    return 0


def _entailer(live):
    """The entailment check only matters for live answers: NLI model if cached, else the offline stand-in."""
    from .entailment import default_entailer

    return default_entailer() if live else None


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
    pipe = load_pipeline(index, live_generator=live, log_path=STORAGE_DIR / "requests.jsonl", entailer=_entailer(live))
    result = pipe.answer(args.question, live=bool(live))
    print(f"status:  {result.status}" + (f" ({result.reason})" if result.reason else ""))
    print(f"mode:    {result.generation_mode}   latency {result.latency_ms} ms")
    for h in result.hits:
        flag = "REMOVED (instruction)" if h["removed"] else ("evidence" if h["accepted"] else "below threshold")
        print(f"  #{h['rank']} {h['chunk_id']:28s} cosine {h['dense_score']:.3f}  {flag}")
    print(f"answer:  {result.answer}")
    if result.entailment:
        c = result.entailment["counts"]
        print(
            f"entailment: {result.entailment['state']} (entailed {c['entailed']}, review {c['review']}, "
            f"not entailed {c['not_entailed']}; {result.entailment['entailer']})"
        )
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    from . import evaluation, reporting
    from .generation import live_generator_from_env
    from .pipeline import PipelineConfig, load_pipeline

    decision = config.REPORTS_DIR / "decision.json"
    if not decision.exists():
        print("No frozen decision: run `python -m src calibrate` first.", file=sys.stderr)
        return 1
    from . import calibration

    ok, problems = calibration.check(default_embedder()) if not args.skip_check else (True, [])
    if not ok:
        print("Frozen decision check failed:", *problems, sep="\n  - ", file=sys.stderr)
        return 1
    cfg = PipelineConfig.from_dict(json.loads(decision.read_text(encoding="utf-8"))["config"])
    index = build_index(None, None, cfg.chunk)
    live = live_generator_from_env() if args.live else None
    if args.live and getattr(args, "replay", None):  # re-score stored live answers under the current gates
        live = evaluation.ReplayGenerator(json.loads(Path(args.replay).read_text(encoding="utf-8")))
    pipe = load_pipeline(index, live_generator=live, entailer=_entailer(live))
    cases = evaluation.load_cases(args.cases)
    if args.cases == "calibration":  # development check only: prints, writes no report files
        result = evaluation.run_evaluation(pipe, cases, live=bool(args.live))
        for r in result["rows"]:
            print(r["id"], r["status"], r["cited"], "|", (r["raw_answer"] or "")[:200].replace(chr(10), " "))
        print(json.dumps(result["metrics"], indent=2))
        return 0
    if args.live:
        if live is None:
            print("--live needs GROQ_API_KEY in .env", file=sys.stderr)
            return 1
        result = evaluation.run_evaluation(pipe, cases, live=True)
        (config.REPORTS_DIR / "eval_live.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    else:
        result = evaluation.run_evaluation(pipe, cases)
        (config.REPORTS_DIR / "eval_extractive.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (config.REPORTS_DIR / "evaluation_report.md").write_text(reporting.render(), encoding="utf-8")
    from .tracking import log_evaluation

    log_evaluation(result, "live" if args.live else "extractive")
    print(json.dumps(result["metrics"], indent=2))
    return 0


def cmd_gates(args: argparse.Namespace) -> int:
    from . import gates
    from .pipeline import PipelineConfig

    cfg = PipelineConfig.from_dict(
        json.loads((config.REPORTS_DIR / "decision.json").read_text(encoding="utf-8"))["config"]
    )
    index = build_index(None, None, cfg.chunk)
    cal = gates.study(index, cfg, "calibration")
    post = gates.study(index, cfg, "questions") if args.post_hoc else None
    text = gates.to_markdown(cal, post)
    (config.REPORTS_DIR / "gate_study.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


def cmd_track(args: argparse.Namespace) -> int:
    from .tracking import log_all_stored

    print(json.dumps(log_all_stored(only=args.only), indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import run

    run()
    return 0


def calibration_exists() -> bool:
    return (config.REPORTS_DIR / "decision.json").exists()


def main(argv: list[str] | None = None) -> int:
    config.load_env()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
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
    ev = sub.add_parser("evaluate", help="run every questions.json case and write reports/evaluation_report.md")
    ev.add_argument("--live", action="store_true", help="run the live Groq generator instead of the extractive one")
    ev.add_argument(
        "--replay", help="with --live: re-score the live answers stored in this evaluation JSON (no provider call)"
    )
    ev.add_argument("--cases", choices=["questions", "calibration"], default="questions")
    ev.add_argument("--skip-check", action="store_true", help="skip the frozen-decision regression gate")
    ev.set_defaults(func=cmd_evaluate)
    gt = sub.add_parser("gates", help="study margin and applicability signals beside the dense threshold")
    gt.add_argument(
        "--post-hoc", action="store_true", help="also show the signals on the final questions (information only)"
    )
    gt.set_defaults(func=cmd_gates)
    tr = sub.add_parser(
        "track", help="log the stored calibration and evaluation results to MLflow (no-op when unreachable)"
    )
    tr.add_argument("--only", choices=["calibration", "extractive", "live"])
    tr.set_defaults(func=cmd_track)
    sv = sub.add_parser("serve", help="start the web app on 127.0.0.1:8823 (HOST and PORT override)")
    sv.set_defaults(func=cmd_serve)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
