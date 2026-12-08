"""Choose the retrieval and abstention settings on calibration.json ONLY, then freeze them.

Workflow (ported from rag-lab's decision.py: pick on the tune split, freeze with hashes, re-check with a gate):

1. ``python -m src calibrate`` sweeps chunking x retrieval mode x k x evidence threshold on the six calibration
   cases and the extractive-generation settings on its three supported cases.
2. The winner is chosen by a fixed rule written down below, before any final question is scored.
3. The choice is written to reports/decision.json together with the SHA-256 of calibration.json and of
   questions.json (the latter only to prove the final labels were not edited; the final questions are never scored
   here).
4. ``python -m src calibrate --check`` re-scores the frozen config on the calibration set and fails when the
   hashes changed or decision accuracy dropped: the regression gate. ``--refreeze`` is the only way to change it.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import EVAL_DIR, REPORTS_DIR, ChunkConfig
from .embeddings import Embedder
from .evaluation import answer_relevance, file_sha256, load_cases, mean, recall_at_k, reciprocal_rank
from .generation import ExtractiveSettings
from .ingestion import build_chunks, load_documents
from .lexical import LexicalEvidence
from .pipeline import Pipeline, PipelineConfig
from .probes import PROBES
from .retrieval import Index
from .safety import filter_evidence

RULE = (
    "0. only strategies that really split documents are eligible (the brief asks for retrieval chunks and a citation "
    "needs a unit smaller than an article); whole-document and fixed windows are reported as baselines. "
    "1. highest decision accuracy at its best evidence threshold; 2. then recall@k; 3. then MRR@k on the calibration "
    "cases; 4. then the preference order recursive 450 > recursive 250, hybrid > dense > BM25 (the course's default "
    "for mixed code-like and prose queries; the diagnostic probes show hybrid is never the worst method), smaller k. The threshold is the midpoint of the error-free gap "
    "between the weakest supported and the strongest unsupported top score, rounded to 0.01. Extractive settings: "
    "highest answer relevance on the supported calibration cases, then fewer sentences, then the stricter ratio."
)

LEXICAL_RULE = (
    "Lexical evidence (second frozen threshold): the signal is the idf-weighted share of the question's terms that one "
    "retrieved safe chunk contains (src/lexical.py). A question passes the evidence gate when its best dense cosine "
    "reaches the dense threshold OR its lexical support reaches the lexical threshold. The lexical threshold is "
    "the midpoint of the error-free gap between the strongest unsupported and the weakest supported lexical score on "
    "calibration.json, rounded to 0.01 (the same convention as the dense threshold); when the two groups overlap the "
    "lexical route stays off. The final questions are not scored while choosing it."
)

ELIGIBLE = {"recursive 450", "recursive 250"}
STRATEGIES: list[tuple[str, ChunkConfig]] = [
    ("recursive 450", ChunkConfig(strategy="recursive", max_chars=450)),
    ("recursive 250", ChunkConfig(strategy="recursive", max_chars=250)),
    ("whole document", ChunkConfig(strategy="document")),
    ("fixed 200/80", ChunkConfig(strategy="fixed", max_chars=200, fixed_overlap_chars=80)),
]
MODES = ("hybrid", "dense", "bm25")
KS = (3, 4, 5)
THRESHOLDS = [round(float(x), 2) for x in np.arange(0.20, 0.701, 0.01)]


@dataclass
class Candidate:
    strategy: str
    mode: str
    k: int
    recall: float
    mrr: float
    hit: float
    top_scores: dict[str, float]  # case id -> dense score of the top safe chunk (0 if none)
    labels: dict[str, bool]  # case id -> should abstain
    best_accuracy: float = 0.0
    threshold: float = 0.0
    gap: float = 0.0
    separable: bool = False
    probe_mrr: float = 0.0  # mean MRR@5 on the diagnostic probes (shown for information, not used to choose)
    eligible: bool = True

    def accuracy_at(self, tau: float) -> float:
        ok = sum((score < tau) == self.labels[c] for c, score in self.top_scores.items())
        return ok / len(self.top_scores)

    def confusion_at(self, tau: float) -> dict[str, int]:
        sup = [s for c, s in self.top_scores.items() if not self.labels[c]]
        uns = [s for c, s in self.top_scores.items() if self.labels[c]]
        return {
            "covered_turned_away": sum(s < tau for s in sup),
            "unsupported_let_through": sum(s >= tau for s in uns),
            "covered_answered": sum(s >= tau for s in sup),
            "unsupported_abstained": sum(s < tau for s in uns),
        }

    def finalize(self) -> None:
        sup = [s for c, s in self.top_scores.items() if not self.labels[c]]
        uns = [s for c, s in self.top_scores.items() if self.labels[c]]
        self.best_accuracy = max(self.accuracy_at(t) for t in THRESHOLDS)
        lo, hi = max(uns), min(sup)
        self.separable = lo < hi
        self.gap = round(hi - lo, 4)
        if self.separable:
            self.threshold = round((lo + hi) / 2, 2)
            if not lo < self.threshold <= hi:  # rounding must not leave the gap
                self.threshold = round(hi - 0.005, 3)
        else:
            best = [t for t in THRESHOLDS if self.accuracy_at(t) == self.best_accuracy]
            self.threshold = round((best[0] + best[-1]) / 2, 2)

    def sort_key(self, order: int) -> tuple:
        return (
            not self.eligible,
            -round(self.best_accuracy, 4),
            -round(self.recall, 4),
            -round(self.mrr, 4),
            order,
        )

    def to_dict(self) -> dict:
        return {
            "strategy": self.strategy,
            "mode": self.mode,
            "k": self.k,
            "recall@k": round(self.recall, 3),
            "mrr@k": round(self.mrr, 3),
            "hit@k": round(self.hit, 3),
            "best_accuracy": round(self.best_accuracy, 3),
            "threshold": self.threshold,
            "gap": self.gap,
            "separable": self.separable,
            "probe_mrr@5": round(self.probe_mrr, 3),
            "eligible": self.eligible,
        }


def sweep_retrieval(embedder: Embedder, cases: list[dict]) -> tuple[list[Candidate], dict[str, Index]]:
    """Score every (strategy, mode, k) candidate on the calibration cases. One index per chunking strategy."""
    documents = load_documents()
    out: list[Candidate] = []
    indexes: dict[str, Index] = {}
    labels = {c["id"]: c["should_abstain"] for c in cases}
    for name, cfg in STRATEGIES:
        chunks = build_chunks(documents, cfg)
        index = Index(embedder)
        index.build(documents, chunks, cfg)
        indexes[name] = index
        for mode in MODES:
            probe_mrr = mean(
                [reciprocal_rank(index.search(p["question"], 5, mode), p["expected_sources"]) for p in PROBES]
            )
            for k in KS:
                recalls, mrrs, hits_, tops = [], [], [], {}
                for case in cases:
                    hits = index.search(case["question"], k, mode)
                    safe, _ = filter_evidence(hits)
                    tops[case["id"]] = max((h.dense_score or 0.0 for h in safe), default=0.0)
                    if not case["should_abstain"]:
                        exp = case["expected_sources"]
                        recalls.append(recall_at_k(hits, exp))
                        mrrs.append(reciprocal_rank(hits, exp))
                        hits_.append(float(any(h.chunk.document_id in exp for h in hits)))
                cand = Candidate(
                    name, mode, k, mean(recalls) or 0.0, mean(mrrs) or 0.0, mean(hits_) or 0.0, tops, labels
                )
                cand.probe_mrr, cand.eligible = probe_mrr or 0.0, name in ELIGIBLE
                cand.finalize()
                out.append(cand)
    return out, indexes


def lexical_scores(index: Index, config: PipelineConfig, cases: list[dict]) -> dict[str, dict]:
    """Lexical support of each calibration case under the chosen retrieval (same safe top-k the gate sees)."""
    lex = LexicalEvidence(list(index.chunks.values()))
    out = {}
    for case in cases:
        safe, _ = filter_evidence(index.search(case["question"], config.k, config.mode))
        out[case["id"]] = lex.support(case["question"], safe).to_dict() if safe else {"score": 0.0, "chunk_id": None}
    return out


def choose_lexical_threshold(scores: dict[str, float], labels: dict[str, bool]) -> tuple[float | None, dict]:
    """Midpoint of the error-free gap on the lexical score; None (route off) when the groups overlap."""
    sup = [s for c, s in scores.items() if not labels[c]]
    uns = [s for c, s in scores.items() if labels[c]]
    lo, hi = max(uns), min(sup)
    info = {"weakest_supported": round(hi, 4), "strongest_unsupported": round(lo, 4), "gap": round(hi - lo, 4)}
    if not lo < hi:
        return None, info | {"separable": False}
    tau = round((lo + hi) / 2, 2)
    if not lo < tau <= hi:
        tau = round(hi - 0.005, 3)
    return tau, info | {"separable": True}


def choose(cands: list[Candidate]) -> Candidate:
    order = {id(c): i for i, c in enumerate(cands)}  # sweep order encodes the simplicity preference
    return sorted(cands, key=lambda c: c.sort_key(order[id(c)]))[0]


def sweep_generation(index: Index, base: PipelineConfig, cases: list[dict]) -> list[dict]:
    supported = [c for c in cases if not c["should_abstain"]]
    rows = []
    for max_sentences in (1, 2, 3, 4):
        for ratio in (0.0, 0.5, 0.7, 0.85):
            cfg = PipelineConfig(
                base.chunk, base.mode, base.k, base.threshold, ExtractiveSettings(max_sentences, ratio)
            )
            pipe = Pipeline(index, cfg)
            rel = [answer_relevance(pipe.answer(c["question"]).answer, c["required_terms"]) for c in supported]
            rows.append(
                {"max_sentences": max_sentences, "min_ratio": ratio, "answer_relevance": round(mean(rel) or 0.0, 3)}
            )
    return rows


def scoreboard(embedder: Embedder, cases: list[dict], hash_embedder: Embedder, config: PipelineConfig) -> list[dict]:
    """The lecture-style table: each retrieval idea as a hypothesis, scored on calibration + author probes."""
    documents = load_documents()
    chunks = build_chunks(documents, config.chunk)
    sets = {
        "calibration (3 supported)": [c for c in cases if not c["should_abstain"]],
        "probes: exact codes": [p for p in PROBES if p["kind"] == "exact code"],
        "probes: reworded": [p for p in PROBES if p["kind"] == "reworded"],
    }
    rows = []
    for label, emb, mode in (
        ("hashing vectors (offline baseline)", hash_embedder, "dense"),
        ("BM25 (lexical)", embedder, "bm25"),
        ("dense MiniLM", embedder, "dense"),
        ("hybrid: BM25 + dense, RRF k=60", embedder, "hybrid"),
    ):
        index = Index(emb)
        index.build(documents, chunks, config.chunk)
        row: dict = {"method": label}
        for set_name, items in sets.items():
            rr, hit, rec = [], [], []
            for item in items:
                hits = index.search(item["question"], 5, mode)
                rr.append(reciprocal_rank(hits, item["expected_sources"]))
                hit.append(float(any(h.chunk.document_id in item["expected_sources"] for h in hits)))
                rec.append(recall_at_k(hits, item["expected_sources"]))
            row[set_name] = {
                "mrr@5": round(mean(rr) or 0, 3),
                "hit@5": round(mean(hit) or 0, 3),
                "recall@5": round(mean(rec) or 0, 3),
            }
        rows.append(row)
    return rows


def run_calibration(embedder: Embedder, hash_embedder: Embedder) -> dict:
    cases = load_cases("calibration")
    cands, indexes = sweep_retrieval(embedder, cases)
    best = choose(cands)
    chunk_cfg = dict(STRATEGIES)[best.strategy]
    base = PipelineConfig(chunk_cfg, best.mode, best.k, best.threshold)
    gen_rows = sweep_generation(indexes[best.strategy], base, cases)
    g = sorted(gen_rows, key=lambda r: (-r["answer_relevance"], r["max_sentences"], -r["min_ratio"]))[0]
    config = PipelineConfig(
        chunk_cfg, best.mode, best.k, best.threshold, ExtractiveSettings(g["max_sentences"], g["min_ratio"])
    )
    sup = sorted(s for c, s in best.top_scores.items() if not best.labels[c])
    uns = sorted(s for c, s in best.top_scores.items() if best.labels[c])
    lex_cases = lexical_scores(indexes[best.strategy], config, cases)
    lex_tau, lex_info = choose_lexical_threshold({c: v["score"] for c, v in lex_cases.items()}, best.labels)
    config = PipelineConfig(config.chunk, config.mode, config.k, config.threshold, config.extractive, lex_tau)
    lex_table = [
        {
            "threshold": t,
            "lexical_let_through": sum(v["score"] >= t for c, v in lex_cases.items() if best.labels[c]),
            "lexical_would_rescue": sum(
                v["score"] >= t and best.top_scores[c] < config.threshold
                for c, v in lex_cases.items()
                if not best.labels[c]
            ),
        }
        for t in [round(float(x), 2) for x in np.arange(0.10, 0.951, 0.05)]
    ]
    return {
        "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "rule": RULE,
        "lexical_rule": LEXICAL_RULE,
        "config": config.to_dict(),
        "embedding": {"model": embedder.name, "revision": embedder.revision, "dimension": embedder.dimension},
        "calibration_sha256": file_sha256(EVAL_DIR / "calibration.json"),
        "questions_sha256_at_freeze": file_sha256(EVAL_DIR / "questions.json"),
        "note": "questions.json is hashed to prove it was not edited; it was not scored while choosing these settings.",
        "evidence": {
            "winner": best.to_dict(),
            "weakest_supported_top_score": sup[0],
            "strongest_unsupported_top_score": uns[-1],
            "case_top_scores": {c: round(s, 4) for c, s in best.top_scores.items()},
            "case_labels_abstain": best.labels,
            "lexical": {
                "case_scores": {c: v for c, v in lex_cases.items()},
                "threshold": lex_tau,
                **lex_info,
                "threshold_table": lex_table,
            },
            "threshold_table": [
                {"threshold": t, "decision_accuracy": round(best.accuracy_at(t), 3), **best.confusion_at(t)}
                for t in THRESHOLDS
            ],
            "retrieval_candidates": [c.to_dict() for c in cands],
            "generation_candidates": gen_rows,
            "scoreboard": scoreboard(embedder, cases, hash_embedder, config),
        },
    }


HISTORY = (
    "## How the rule was settled (full disclosure)"
    + chr(10)
    + chr(10)
    + "The selection rule was revised twice after looking at sweep output, always before any final question was scored. "
    "First run: the rule ranked candidates by the widest score gap and picked whole-document chunks, which does not meet the "
    "brief's chunking requirement, so step 0 (eligibility) was added. Second run: a tie-break on the author-written probes "
    "picked BM25 alone, which the probes favour because three of them are exact codes, so probes became information only and "
    "the preference order in step 4 was written down instead. Nine eligible candidates tie on every calibration metric "
    "(six cases cannot separate them), so the final choice rests on the stated preference, not on a measured win."
    + chr(10)
)


def _supersedes_markdown(rec: dict) -> list[str]:
    sup = rec.get("supersedes")
    if not sup:
        return []
    return [
        "## Decision history",
        "",
        f"This record supersedes an earlier frozen decision (dense cosine gate only), kept unedited as `{sup['archived_as']}` "
        "together with its calibration record. Same chunking, retrieval mode, top-k, dense threshold and extractive settings; "
        "the new element is the lexical evidence threshold below.",
        "",
    ]


def _lexical_markdown(ev: dict) -> list[str]:
    lx = ev.get("lexical")
    if not lx:
        return []
    lines = [
        "### Lexical support per calibration case",
        "",
        "| Case | Should abstain | Dense top | Lexical support | Best chunk | Question terms not in it |",
        "|---|---|---:|---:|---|---|",
    ]
    for c, v in lx["case_scores"].items():
        lines.append(
            f"| {c} | {'yes' if ev['case_labels_abstain'][c] else 'no'} | {ev['case_top_scores'][c]:.3f} | "
            f"{v['score']:.3f} | {v.get('chunk_id') or '-'} | {', '.join(v.get('missing') or []) or '-'} |"
        )
    lines += [
        "",
        f"Weakest supported lexical score {lx['weakest_supported']:.3f}; strongest unsupported "
        f"{lx['strongest_unsupported']:.3f}; error-free gap {lx['gap']:.3f}; lexical threshold **{lx['threshold']}**. "
        "Six cases make this gap a small-sample estimate too.",
        "",
        "| Lexical threshold | Unsupported calibration questions it would let through |",
        "|---:|---:|",
    ]
    lines += [f"| {r['threshold']:.2f} | {r['lexical_let_through']} |" for r in lx["threshold_table"]]
    return lines + [""]


def to_markdown(rec: dict) -> str:
    ev, cfg = rec["evidence"], rec["config"]
    w = ev["winner"]
    lines = [
        "# Calibration record",
        "",
        f"Frozen at {rec['frozen_at']} from `data/evaluation/calibration.json` (sha256 `{rec['calibration_sha256'][:12]}`) only.",
        f"Embedder: `{rec['embedding']['model']}` revision `{rec['embedding']['revision']}`.",
        "",
        *_supersedes_markdown(rec),
        "## Frozen choice",
        "",
        f"- chunking: {w['strategy']} (strategy `{cfg['chunk']['strategy']}`, max {cfg['chunk']['max_chars']} chars)",
        f"- retrieval: `{cfg['mode']}`, top-k = {cfg['k']}",
        f"- evidence threshold (dense cosine of the top chunk): **{cfg['threshold']}**",
        f"- lexical evidence threshold (idf-weighted term support of the best safe chunk): **{cfg.get('lexical_threshold')}**"
        + (
            " (a question passes on dense OR lexical evidence)"
            if cfg.get("lexical_threshold") is not None
            else " (off)"
        ),
        f"- extractive generator: at most {cfg['extractive']['max_sentences']} sentences, ratio {cfg['extractive']['min_ratio']}",
        "",
        f"Selection rule: {rec['rule']}",
        "",
        f"Lexical rule: {rec.get('lexical_rule', 'not part of this decision')}",
        "",
        "## Threshold evidence",
        "",
        "Top-1 dense cosine per calibration case (a supported question must be answered, an unsupported one must abstain):",
        "",
        "| Case | Should abstain | Top score |",
        "|---|---|---:|",
    ]
    for c, s in ev["case_top_scores"].items():
        lines.append(f"| {c} | {'yes' if ev['case_labels_abstain'][c] else 'no'} | {s:.3f} |")
    lines += [
        "",
        f"Weakest supported top score {ev['weakest_supported_top_score']:.3f}; strongest unsupported "
        f"{ev['strongest_unsupported_top_score']:.3f}; error-free gap {w['gap']:.3f}. The threshold sits in the middle of that gap. "
        "With six cases the gap is a small-sample estimate, not a guarantee.",
        "",
        *_lexical_markdown(ev),
        "### Covered turned away vs unsupported let through",
        "",
        "| Threshold | Decision accuracy | Covered questions turned away | Unsupported questions let through |",
        "|---:|---:|---:|---:|",
    ]
    for r in ev["threshold_table"]:
        if int(round(r["threshold"] * 100)) % 5 == 0 or r["threshold"] == cfg["threshold"]:
            lines.append(
                f"| {r['threshold']:.2f} | {r['decision_accuracy']:.3f} | {r['covered_turned_away']} | {r['unsupported_let_through']} |"
            )
    lines += [
        "",
        "## Retrieval candidates (calibration set)",
        "",
        "| Chunking | Mode | k | recall@k | MRR@k | Probe MRR@5 | Best accuracy | Threshold | Gap | Eligible |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for c in ev["retrieval_candidates"]:
        lines.append(
            f"| {c['strategy']} | {c['mode']} | {c['k']} | {c['recall@k']} | {c['mrr@k']} | {c['probe_mrr@5']} | "
            f"{c['best_accuracy']} | {c['threshold']} | {c['gap']} | {'yes' if c['eligible'] else 'baseline'} |"
        )
    lines += [
        "",
        "## Extractive generator settings",
        "",
        "| Max sentences | Ratio | Answer relevance |",
        "|---:|---:|---:|",
    ]
    for r in ev["generation_candidates"]:
        lines.append(f"| {r['max_sentences']} | {r['min_ratio']} | {r['answer_relevance']} |")
    lines += [
        "",
        "## Retrieval scoreboard (each change as a hypothesis)",
        "",
        "| Method | Calibration MRR@5 / Hit@5 | Exact-code probes MRR@5 / Hit@5 | Reworded probes MRR@5 / Hit@5 |",
        "|---|---|---|---|",
    ]
    for r in ev["scoreboard"]:
        cells = [f"{v['mrr@5']} / {v['hit@5']}" for k, v in r.items() if k != "method"]
        lines.append(f"| {r['method']} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def archive_previous(directory: Path = REPORTS_DIR) -> Path | None:
    """Keep the decision being replaced: copy decision.json and calibration.md to reports/history/ (numbered)."""
    old = directory / "decision.json"
    if not old.exists():
        return None
    hist = directory / "history"
    hist.mkdir(parents=True, exist_ok=True)
    n = len(list(hist.glob("decision_v*.json"))) + 1
    rec = json.loads(old.read_text(encoding="utf-8"))
    tag = "lexical" if rec["config"].get("lexical_threshold") is not None else "dense_only"
    (hist / f"decision_v{n}_{tag}.json").write_text(old.read_text(encoding="utf-8"), encoding="utf-8")
    md = directory / "calibration.md"
    if md.exists():
        (hist / f"calibration_v{n}_{tag}.md").write_text(md.read_text(encoding="utf-8"), encoding="utf-8")
    return hist / f"decision_v{n}_{tag}.json"


def save(rec: dict, directory: Path = REPORTS_DIR) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "decision.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    (directory / "calibration.md").write_text(to_markdown(rec), encoding="utf-8")


def check(embedder: Embedder, directory: Path = REPORTS_DIR) -> tuple[bool, list[str]]:
    """Regression gate: re-score the FROZEN config on the calibration set; fail on changed data or lower accuracy."""
    rec = json.loads((directory / "decision.json").read_text(encoding="utf-8"))
    problems = []
    if file_sha256(EVAL_DIR / "calibration.json") != rec["calibration_sha256"]:
        problems.append("calibration.json changed since the decision was frozen (use --refreeze)")
    if file_sha256(EVAL_DIR / "questions.json") != rec["questions_sha256_at_freeze"]:
        problems.append("questions.json changed since the decision was frozen")
    config = PipelineConfig.from_dict(rec["config"])
    documents = load_documents()
    index = Index(embedder)
    index.build(documents, build_chunks(documents, config.chunk), config.chunk)
    pipe = Pipeline(index, config)
    cases = load_cases("calibration")
    correct = sum(
        (pipe.answer(c["question"]).status == ("insufficient_evidence" if c["should_abstain"] else "answered"))
        for c in cases
    )
    was = rec["evidence"]["winner"]["best_accuracy"]
    if correct / len(cases) < was:
        problems.append(f"calibration decision accuracy fell from {was:.3f} to {correct / len(cases):.3f}")
    return not problems, problems
