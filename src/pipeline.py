"""The end-to-end pipeline with four gates and four outcomes.

    question -> [1 input check] -> retrieve top-k -> [2 evidence gate: attack text removed, score threshold]
             -> [3 strict prompt / extractive generator] -> [4 citation + output check] -> answer

Statuses: ``answered``, ``blocked_input`` (gate 1), ``insufficient_evidence`` (gate 2, or the model declined),
``citation_failed`` (gate 4). Every request can be logged as one JSON line (question, chunk ids and scores,
filters, model and prompt version, cited ids, latency): the trail a reviewer needs to ask "why did it say that?".
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .config import ChunkConfig
from .entailment import annotate_ledger
from .generation import (
    NO_ANSWER,
    PROMPT_VERSION,
    CitationCheck,
    ExtractiveGenerator,
    ExtractiveSettings,
    build_messages,
    check_citations,
    content_terms,
    literal_support,
)
from .ledger import LedgerEntry, build_ledger
from .lexical import LexicalEvidence
from .retrieval import Index
from .safety import check_input, clean_text, filter_evidence, scan_output

STATUSES = ("answered", "blocked_input", "insufficient_evidence", "citation_failed")


@dataclass(frozen=True)
class PipelineConfig:
    """Everything the calibration step chooses. Frozen in reports/decision.json before the final evaluation."""

    chunk: ChunkConfig = ChunkConfig()
    mode: str = "dense"  # dense | bm25 | hybrid
    k: int = 3
    threshold: float = 0.47  # minimum dense cosine of a chunk to count as evidence
    extractive: ExtractiveSettings = ExtractiveSettings()
    # Minimum lexical support (idf-weighted share of the question's terms in one safe chunk) that lets a question pass
    # even when the dense cosine is below ``threshold``. None = lexical evidence off (the first frozen decision).
    lexical_threshold: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> PipelineConfig:
        return cls(
            ChunkConfig(**d["chunk"]),
            d["mode"],
            d["k"],
            d["threshold"],
            ExtractiveSettings(**d["extractive"]),
            d.get("lexical_threshold"),
        )


@dataclass
class Answer:
    question: str
    status: str
    answer: str
    reason: str | None
    hits: list[dict]  # every retrieved chunk with score, accepted / removed flags
    gate: dict
    safety_events: list[dict]
    citation_check: CitationCheck | None = None
    literal_supported: int = 0  # answer sentences found verbatim in the cited evidence
    sentences: int = 0
    ledger: list[LedgerEntry] = field(default_factory=list)
    prompt: dict | None = None
    generation_mode: str = "none"
    model: str = "none"
    latency_ms: float = 0.0
    raw_answer: str | None = None
    request_id: str = ""
    # Claim-level entailment check of a live answer: None when it did not run (extractive or no entailer), else
    # {"state": checked | review | fallback, "counts": {...}, "entailer": name, "rejected_answer": str | None, ...}
    entailment: dict | None = None

    @property
    def cited_ids(self) -> list[str]:
        return self.citation_check.valid if self.citation_check else []

    def to_dict(self) -> dict:
        d = asdict(self)
        d["citation_check"] = self.citation_check.to_dict() if self.citation_check else None
        return d


class Pipeline:
    def __init__(
        self,
        index: Index,
        config: PipelineConfig | None = None,
        live_generator=None,
        log_path: Path | None = None,
        entailer=None,
    ) -> None:
        self.index = index
        self.config = config or PipelineConfig()
        self.live = live_generator
        self.extractive = ExtractiveGenerator(index.embedder, self.config.extractive)
        self.log_path = log_path
        self.entailer = entailer  # None: no entailment check (the check needs NLI or its offline stand-in)
        self.lexical = LexicalEvidence(list(index.chunks.values()))

    def answer(
        self,
        question: str,
        *,
        generator=None,
        live: bool = False,
        document_ids: set[str] | None = None,
        section: str | None = None,
        entail: bool | None = None,
    ) -> Answer:
        """Run one question through all gates. ``generator`` overrides the generator (used by the attack gallery).

        ``entail``: run the claim-level entailment check on the answer. Default (None): only for answers from the live
        generator, never for the extractive one (verbatim by construction) or an overridden test double."""
        started = time.perf_counter()
        cfg = self.config
        gate = {
            "threshold": cfg.threshold,
            "top_score": None,
            "passed": False,
            "margin": None,
            "coverage": None,
            "lexical_threshold": cfg.lexical_threshold,
            "lexical_score": None,
            "passed_by": None,  # dense | lexical | None
        }

        question = clean_text(question)  # no control / zero-width / bidi characters reach retrieval or the prompt
        verdict = check_input(question)
        if not verdict.ok:
            result = Answer(
                question, "blocked_input", "Request blocked before retrieval.", verdict.reason, [], gate, []
            )
            return self._finish(result, started, document_ids, section)

        hits = self.index.search(question, cfg.k, cfg.mode, document_ids, section)
        safe, events = filter_evidence(hits)
        safe_ids = {h.chunk.chunk_id for h in safe}
        best = max((h.dense_score or 0.0 for h in safe), default=None)
        dense_ok = best is not None and best >= cfg.threshold
        lex = self.lexical.support(question, safe)
        lexical_ok = cfg.lexical_threshold is not None and bool(safe) and lex.score >= cfg.lexical_threshold
        passed = dense_ok or lexical_ok
        # Gate 2 is decided by the best cosine among the safe top-k chunks. When it passes, every safe top-k chunk goes
        # into the context: the paragraph that holds the answer can score lower than a neighbour that shares its topic.
        accepted = safe if passed else []
        gate.update(
            top_score=None if best is None else round(best, 4),
            passed=passed,
            passed_by="dense" if dense_ok else ("lexical" if lexical_ok else None),
            lexical_score=round(lex.score, 4) if safe else None,
            lexical=lex.to_dict() if safe else None,
            margin=round(
                sorted((h.dense_score for h in safe), reverse=True)[0]
                - sorted((h.dense_score for h in safe), reverse=True)[1],
                4,
            )
            if len(safe) > 1
            else None,
        )
        if accepted:
            have = set(content_terms(" ".join(h.chunk.text for h in accepted)))
            terms = set(content_terms(question))
            gate["coverage"] = round(len(terms & have) / len(terms), 3) if terms else None
        flags = [{**h.to_dict(), "removed": h.chunk.chunk_id not in safe_ids, "accepted": h in accepted} for h in hits]
        result = Answer(question, "insufficient_evidence", NO_ANSWER, None, flags, gate, events)

        if not gate["passed"]:
            result.reason = (
                "no retrieved chunk passed the safety filter"
                if not safe
                else f"top similarity {gate['top_score']:.3f} is below the evidence threshold {cfg.threshold:.2f}"
                + (
                    f" and lexical support {lex.score:.3f} is below {cfg.lexical_threshold:.2f}"
                    if cfg.lexical_threshold is not None
                    else ""
                )
            )
            return self._finish(result, started, document_ids, section)

        uses_live = generator is None and bool(live and self.live)
        generator = generator or (self.live if live and self.live else self.extractive)
        result.generation_mode, result.model = generator.mode, generator.model
        result.prompt = build_messages(question, accepted) | {"prompt_version": PROMPT_VERSION}
        raw = generator.generate(question, accepted)
        result.raw_answer = raw
        if NO_ANSWER.rstrip(".").lower() in raw.lower():
            result.reason = "the generator declined: the evidence does not answer this question"
            return self._finish(result, started, document_ids, section)

        check = check_citations(raw, accepted)
        problems = list(check.problems) + scan_output(raw)
        result.citation_check = check
        if problems:
            result.status, result.answer = "citation_failed", "The generated answer was rejected by the output checks."
            result.reason = "; ".join(problems)
        else:
            result.status, result.answer = "answered", raw
            result.literal_supported, result.sentences = literal_support(raw, accepted)
            result.ledger = build_ledger(raw, accepted)
            if self.entailer is not None and (entail if entail is not None else uses_live):
                self._entail(result, accepted)
        return self._finish(result, started, document_ids, section)

    def _entail(self, result: Answer, accepted: list) -> None:
        """Check every non-verbatim sentence against the passage it cites; a not-entailed sentence replaces the live
        answer with the extractive one (verbatim by construction) and keeps the rejected text for the reviewer."""
        counts = annotate_ledger(result.ledger, accepted, self.entailer)
        info = {"state": "checked", "counts": counts, "entailer": self.entailer.name, "rejected_answer": None}
        bad = [e for e in result.ledger if e.entailment == "not_entailed"]
        if bad:
            info.update(
                state="fallback",
                rejected_answer=result.answer,
                rejected_ledger=[e.to_dict() for e in result.ledger],
                rejected_model=result.model,
                reason=f"{len(bad)} of {len(result.ledger)} sentences not entailed by the cited passage: "
                + "; ".join(f"“{e.sentence[:80]}”" for e in bad[:3]),
            )
            raw = self.extractive.generate(result.question, accepted)
            result.generation_mode, result.model = self.extractive.mode, self.extractive.model
            check = check_citations(raw, accepted)
            result.citation_check, result.raw_answer, result.answer = check, raw, raw
            result.literal_supported, result.sentences = literal_support(raw, accepted)
            result.ledger = build_ledger(raw, accepted)
            annotate_ledger(result.ledger, accepted, self.entailer)
            result.reason = "the live answer was replaced by the extractive answer: " + info["reason"]
        elif counts["review"]:
            info["state"] = "review"
        result.entailment = info

    def _finish(self, result: Answer, started: float, document_ids, section) -> Answer:
        result.latency_ms = round((time.perf_counter() - started) * 1000, 1)
        result.request_id = uuid.uuid4().hex[:12]
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            line = {
                "request_id": result.request_id,
                "ts": datetime.now(UTC).isoformat(timespec="seconds"),
                "question": result.question[:600],
                "status": result.status,
                "reason": result.reason,
                "chunks": [
                    {"id": h["chunk_id"], "score": h["dense_score"], "accepted": h.get("accepted")} for h in result.hits
                ],
                "filters": {"documents": sorted(document_ids or []), "section": section},
                "retrieval_mode": self.config.mode,
                "model": result.model,
                "generation_mode": result.generation_mode,
                "prompt_version": PROMPT_VERSION,
                "cited": result.cited_ids,
                "entailment": None
                if result.entailment is None
                else {
                    k: result.entailment[k] for k in ("state", "counts", "entailer", "reason") if k in result.entailment
                },
                "safety_events": result.safety_events,
                "latency_ms": result.latency_ms,
            }
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
        return result


def load_pipeline(
    index: Index, decision_path: Path | None = None, live_generator=None, log_path=None, entailer=None
) -> Pipeline:
    """Pipeline with the frozen calibrated config when reports/decision.json exists, else the defaults."""
    from .config import REPORTS_DIR

    path = decision_path or REPORTS_DIR / "decision.json"
    config = PipelineConfig()
    if path.exists():
        config = PipelineConfig.from_dict(json.loads(path.read_text(encoding="utf-8"))["config"])
    return Pipeline(index, config, live_generator, log_path, entailer)
