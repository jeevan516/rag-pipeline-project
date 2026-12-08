"""Entailment check for live (LLM) answer sentences: is this sentence supported by the passage it cites?

The evidence ledger (ledger.py) already matches each answer sentence to a cited chunk and counts shared words. Word
overlap cannot tell a harmless paraphrase from an embellishment, so a live answer such as "...spacing the attempts
helps the service recover" passes when the passage only says repeated requests "increase load". This module adds a
claim-level check: premise = the cited chunk, hypothesis = the answer sentence.

Two interchangeable entailers, the same pattern as the embedders (a real model for the app, a deterministic
stand-in for offline CI):

* ``NliEntailer``      the NLI cross-encoder ``cross-encoder/nli-deberta-v3-xsmall`` (pinned revision, 22M backbone
                       parameters, about 280 MB, CPU, a few tens of ms per sentence). Output: probabilities of
                       contradiction / entailment / neutral.
* ``OverlapEntailer``  no model: the ledger's word coverage, zeroed when a number is missing from the passage or when
                       the sentence negates something the passage does not (or the reverse). Offline, deterministic.

A sentence gets one of three states. The two cut-offs are fixed a priori for each entailer (not tuned on any
question): **entailed** at or above ``entailed_at``, **not entailed** below ``not_entailed_below``, **review** in
between (uncertain: a person decides). Verbatim sentences (ledger "literal") are entailed by construction and are
never sent to a model. Fragments that make no checkable claim ("Yes.", "No.", "When you request an extension, you
should include:", a bullet label such as "The new deadline you are requesting") are *not checked*: an NLI model cannot
say whether a verdict word or a list header is entailed, and the first live runs showed it rejecting them. Such a
fragment has fewer than ``MIN_CLAIM_TERMS`` content words or ends with a colon; it neither counts as entailed nor
triggers a fallback. Known gap: a wrong "Yes." or "No." beside correct supporting sentences is not caught here.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from .generation import _WORD, numbers_in
from .ledger import _terms

NLI_MODEL = "cross-encoder/nli-deberta-v3-xsmall"
NLI_REVISION = "a150876415327c80daeff35ca6f68f5ed8cf5c24"

ENTAILED, REVIEW, NOT_ENTAILED = "entailed", "review", "not_entailed"
NOT_CHECKED = "not_checked"  # a fragment that makes no checkable claim: "Yes.", "You should include:", a bullet label
MIN_CLAIM_TERMS = 5
_NEGATION = frozenset("not no never cannot without neither nor none".split())
_NEGATION_SUFFIX = re.compile(r"n't\b")


@dataclass(frozen=True)
class Entailment:
    p_entail: float  # probability (NLI) or overlap score (stand-in) that the passage supports the sentence
    p_contradict: float = 0.0


def negation_count(text: str) -> int:
    low = text.lower()
    return sum(w in _NEGATION for w in _WORD.findall(low)) + len(_NEGATION_SUFFIX.findall(low))


class OverlapEntailer:
    """Offline stand-in: stemmed-word coverage that is zero when numbers or negation do not match the passage."""

    name = "overlap (offline stand-in)"
    revision = "v1"
    entailed_at = 0.8  # the ledger's own "same words" rule
    not_entailed_below = 0.5  # fewer than half of the sentence's content words are in the passage

    def score(self, premise: str, hypothesis: str) -> Entailment:
        terms = set(_terms(hypothesis))
        cov = len(terms & set(_terms(premise))) / len(terms) if terms else 1.0
        if numbers_in(hypothesis) - numbers_in(premise):
            return Entailment(0.0)
        if negation_count(hypothesis) != negation_count(premise) and negation_count(hypothesis) > 0:
            return Entailment(0.0, 1.0)
        return Entailment(round(cov, 4))


class NliEntailer:
    """NLI cross-encoder on CPU. The model loads on first use, from the local Hugging Face cache only."""

    entailed_at = 0.5
    not_entailed_below = 0.1

    def __init__(self, name: str = NLI_MODEL, revision: str = NLI_REVISION, local_only: bool = True) -> None:
        self.name, self.revision, self.local_only = name, revision, local_only
        self._model = None
        self._tok = None
        self._labels: dict[str, int] = {}

    def _load(self) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        torch.set_num_threads(int(os.environ.get("OMP_NUM_THREADS", "2")))
        kw = {"revision": self.revision, "local_files_only": self.local_only}  # noqa: S615 (pinned revision)
        self._tok = AutoTokenizer.from_pretrained(self.name, **kw)  # noqa: S615
        self._model = AutoModelForSequenceClassification.from_pretrained(self.name, **kw).eval()  # noqa: S615
        self._labels = {v.lower(): int(k) for k, v in self._model.config.id2label.items()}

    def score(self, premise: str, hypothesis: str) -> Entailment:
        import torch

        if self._model is None:
            self._load()
        enc = self._tok(premise, hypothesis, return_tensors="pt", truncation=True, max_length=384)
        with torch.inference_mode():
            probs = torch.softmax(self._model(**enc).logits[0], dim=-1)
        return Entailment(float(probs[self._labels["entailment"]]), float(probs[self._labels["contradiction"]]))


def classify(entailer, result: Entailment) -> str:
    if result.p_entail >= entailer.entailed_at:
        return ENTAILED
    if result.p_entail < entailer.not_entailed_below:
        return NOT_ENTAILED
    return REVIEW


def nli_available() -> bool:
    """True when the pinned NLI model is in the local cache (no download is ever attempted by the app)."""
    try:
        from huggingface_hub import try_to_load_from_cache

        return isinstance(try_to_load_from_cache(NLI_MODEL, "model.safetensors", revision=NLI_REVISION), str)
    except Exception:
        return False


def default_entailer():
    """NLI model when NORTHSTAR_ENTAILER is nli (or unset and the model is cached); the stand-in when it is overlap;
    None (no check) when it is off."""
    choice = os.environ.get("NORTHSTAR_ENTAILER", "auto").lower()
    if choice == "off":
        return None
    if choice == "overlap" or (choice == "auto" and not nli_available()):
        return OverlapEntailer()
    return NliEntailer()


_SPLIT = re.compile(r"(?<=[.!?])\s+")


def premise_for(sentence: str, chunk_text: str, window: int = 2) -> str:
    """The chunk's own sentences that share most content words with the answer sentence (in source order).

    NLI models judge a claim against a sentence or two far better than against a whole paragraph, where the
    relevant clause is diluted, so the premise is the best-overlapping ``window`` sentences of the cited chunk."""
    parts = [x for x in _SPLIT.split(" ".join(chunk_text.split())) if x]
    if len(parts) <= window:
        return " ".join(parts)
    wanted = set(_terms(sentence))
    ranked = sorted(range(len(parts)), key=lambda i: (-len(wanted & set(_terms(parts[i]))), i))[:window]
    return " ".join(parts[i] for i in sorted(ranked))


def is_claim(sentence: str) -> bool:
    return not sentence.rstrip().endswith(":") and len(set(_terms(sentence))) >= MIN_CLAIM_TERMS


def annotate_ledger(entries, evidence, entailer) -> dict[str, int]:
    """Set the entailment state of every ledger entry; return counts per state. Literal sentences are verbatim."""
    chunks = {h.chunk.chunk_id: h.chunk.text for h in evidence}
    counts = {ENTAILED: 0, REVIEW: 0, NOT_ENTAILED: 0, NOT_CHECKED: 0}
    for e in entries:
        if e.support != "literal" and e.chunk_id in chunks and not is_claim(e.sentence):
            e.entailment, e.entail_score, e.entail_method = NOT_CHECKED, None, "fragment: no claim to check"
        elif e.support == "literal":
            e.entailment, e.entail_score, e.entail_method = ENTAILED, 1.0, "verbatim"
        elif e.chunk_id is None or e.chunk_id not in chunks:
            e.entailment, e.entail_score, e.entail_method = NOT_ENTAILED, 0.0, "no citation"
        else:
            e.entail_premise = premise_for(e.sentence, chunks[e.chunk_id])
            result = entailer.score(e.entail_premise, e.sentence)
            e.entailment, e.entail_score, e.entail_method = (
                classify(entailer, result),
                round(result.p_entail, 4),
                entailer.name,
            )
        counts[e.entailment] += 1
    return counts
