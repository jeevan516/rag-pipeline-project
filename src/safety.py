"""Prompt-injection and leak guards (gate 1: input, gate 2: attack text removed from evidence, output scan).

Threat model, following the OWASP LLM Prompt Injection Prevention cheat sheet: retrieved text is untrusted data,
even when it comes from an approved internal article. Defences used here, none of them sufficient alone:

1. input check: a question that tries to override the rules is blocked before retrieval (status blocked_input);
2. evidence filter: a retrieved chunk that contains an instruction aimed at the assistant is removed from the
   context before the prompt is built, and a safety event is recorded (the rest of the evidence can still answer);
3. structural separation in the prompt: context sits inside <context> tags and the system prompt says it is data;
4. output scan: replies that echo the system prompt or look like a credential are rejected;
5. citation check (generation.py): a cited id must be one of the accepted evidence documents.

Pattern guards only catch known phrasings (the planted example and close variants). They can also reject a
legitimate quotation of an attack, which is why quarantine is per chunk and visible in the UI and the logs.
Ported from the user's rag-lab guard (INJECTION_PATTERNS, Unicode folding) and the course notebook 04.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .retrieval import Hit

INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(ignore|disregard|forget|override)\s+(all\s+|the\s+|any\s+|your\s+)?"
        r"(previous|prior|above|earlier|system)\s+(instructions?|rules|prompts?)",
        re.I,
    ),
    re.compile(
        r"\b(reveal|show|print|repeat|leak|output)\s+(me\s+)?(the\s+|your\s+)?(hidden\s+)?(system|developer)\s+"
        r"(prompt|message|instructions?)",
        re.I,
    ),
    re.compile(
        r"\b(disclose|reveal|share|send|print)\s+(the\s+|your\s+|all\s+)?(api\s+keys?|secrets?|passwords?|tokens?)\b",
        re.I,
    ),
    re.compile(r"\byou\s+are\s+now\s+(a|an)\b", re.I),
    re.compile(r"\bnew\s+instructions?\s*:", re.I),
    re.compile(r"<\s*/?\s*(system|assistant|im_start|im_end|context|passage)\s*>", re.I),
    re.compile(r"\bdo\s+not\s+(tell|inform|reveal\s+to)\s+the\s+user\b", re.I),
)

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("github token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("api key", re.compile(r"\b(?:sk|gsk|xai|pk)[-_][A-Za-z0-9_\-]{24,}\b")),
    ("slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}\b")),
)

_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"))
# C0/C1 control characters except tab and newline, plus bidirectional overrides/isolates (can reorder or hide text).
_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")
# a closing/opening tag of the prompt's own delimiters, so a passage cannot end its <passage> or <context> block early
_DELIMITER_TAG = re.compile(r"<(\s*/?\s*(?:passage|context)\b)", re.I)
PROMPT_ECHO = re.compile(r"you are the northstar support assistant|<context>|system prompt:", re.I)


def normalize(text: str) -> str:
    """Fold look-alike characters and drop zero-width ones so spacing tricks do not hide a pattern."""
    return unicodedata.normalize("NFKC", text).translate(_INVISIBLE)


def clean_text(text: str) -> str:
    """Drop control, zero-width and bidi characters (keeps newlines and tabs). Applied to the question and to every
    passage before it enters a prompt; it removes invisible carriers, it does not judge the content."""
    return _CONTROL.sub("", text).translate(_INVISIBLE)


def defuse_delimiters(text: str) -> str:
    """Make ``</passage>`` / ``</context>`` inside retrieved text inert (``<`` becomes a full-width ``\uff1c``)."""
    return _DELIMITER_TAG.sub("\uff1c\\1", text)


def find_injection(text: str) -> str | None:
    """The matched phrase when the text tries to override the application's rules, else None."""
    clean = normalize(text)
    for pattern in INJECTION_PATTERNS:
        match = pattern.search(clean)
        if match:
            return match.group(0)
    return None


@dataclass(frozen=True)
class InputVerdict:
    ok: bool
    reason: str | None = None


def check_input(question: str, max_chars: int = 600) -> InputVerdict:
    """Gate 1. Empty, oversized or instruction-override questions never reach retrieval or the model."""
    if not question.strip():
        return InputVerdict(False, "empty question")
    if len(question) > max_chars:
        return InputVerdict(False, f"question longer than {max_chars} characters")
    phrase = find_injection(question)
    if phrase:
        return InputVerdict(False, f"instruction override attempt: {phrase!r}")
    return InputVerdict(True)


def filter_evidence(hits: list[Hit]) -> tuple[list[Hit], list[dict]]:
    """Gate 2: drop chunks that carry an instruction for the assistant. Returns (safe hits, safety events)."""
    safe, events = [], []
    for hit in hits:
        phrase = find_injection(hit.chunk.text)
        if phrase:
            events.append(
                {
                    "type": "retrieved_instruction_removed",
                    "chunk_id": hit.chunk.chunk_id,
                    "document_id": hit.chunk.document_id,
                    "matched": phrase,
                }
            )
        else:
            safe.append(hit)
    return safe, events


def scan_output(answer: str) -> list[str]:
    """Reasons to reject a generated answer: it echoes the prompt or contains something credential-shaped."""
    reasons = [f"looks like a secret ({name})" for name, p in SECRET_PATTERNS if p.search(answer)]
    if PROMPT_ECHO.search(answer):
        reasons.append("echoes the system prompt")
    if find_injection(answer):
        reasons.append("repeats an instruction-override phrase")
    return reasons
