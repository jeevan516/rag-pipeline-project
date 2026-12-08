"""Evidence ledger: which answer sentence is supported by which chunk, and where in the chunk.

A deterministic faithfulness check that works for both generators. For every sentence of an answer (the citation
removed) the ledger finds the best-supported cited chunk:

* literal      the sentence occurs verbatim in the chunk; the matching character span is recorded for highlighting.
* lexical      not verbatim, but at least 80% of its content words (stemmed) and all of its numbers occur in the chunk.
               This is a proxy, not entailment: a negation or a wrong combination of true words still passes it.
               The matched words are recorded as spans so a reviewer can see what was and was not found.
* review       cited, but below 80% word coverage or with a number the chunk does not contain: a human must check it.
               Coverage cannot tell a harmless paraphrase from an embellishment (on the live run it flagged the one real
               embellishment together with several correct paraphrases), so this is a triage list, not a verdict.
* unsupported  no valid citation, so there is nothing to check it against.

A second, independent column, ``entailment`` (entailed / review / not entailed), is added for live answers by
entailment.py: an NLI check of the sentence against the passage it cites. See that module for the states.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .generation import _SENTENCE, _STOP, _WORD, CITATION, numbers_in
from .retrieval import Hit

LEXICAL_SUPPORT = 0.8


@dataclass
class LedgerEntry:
    sentence: str
    citations: list[str]
    chunk_id: str | None
    support: str  # literal | lexical | review | unsupported
    coverage: float  # share of the sentence's content words found in the cited chunk (1.0 for literal)
    missing: list[str] = field(default_factory=list)  # content words the chunk does not contain
    spans: list[list[int]] = field(default_factory=list)  # [start, end] character spans inside the chunk text
    # Claim-level check (entailment.py), filled for live answers: entailed | review | not_entailed (None = not run)
    entailment: str | None = None
    entail_score: float | None = None  # P(entailment) from the NLI model, or the overlap score of the offline stand-in
    entail_method: str | None = None  # verbatim | the entailer's name | no citation
    entail_premise: str | None = None  # the passage sentences the sentence was checked against

    def to_dict(self) -> dict:
        return asdict(self)


def _flat(text: str) -> tuple[str, list[int]]:
    """Whitespace-collapsed text and, for each of its characters, the index in the original."""
    out: list[str] = []
    idx: list[int] = []
    prev_space = False
    for i, ch in enumerate(text):
        if ch.isspace():
            if not prev_space and out:
                out.append(" ")
                idx.append(i)
            prev_space = True
        else:
            out.append(ch)
            idx.append(i)
            prev_space = False
    return "".join(out), idx


def _stem(token: str) -> str:
    for suffix in ("ing", "ed", "es", "s", "e"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


def _terms(text: str) -> list[str]:
    """Stemmed content words; stopwords, one-letter fragments (contractions, "e.g.") and a few generic verbs dropped."""
    skip = _STOP | {"need", "get", "should", "include", "send", "please", "yes", "no"}
    return [_stem(t) for t in _WORD.findall(text.lower()) if len(t) > 1 and t not in skip]


def _term_spans(text: str, terms: set[str]) -> list[list[int]]:
    return [[m.start(), m.end()] for m in _WORD.finditer(text.lower()) if _stem(m.group(0)) in terms]


_PUNCT = str.maketrans(
    {
        "‐": "-",
        "‑": "-",
        "‒": "-",
        "–": "-",
        "—": "-",
        "−": "-",
        "‘": "'",
        "’": "'",
        "“": '"',
        "”": '"',
        " ": " ",
        "*": "",
    }
)


def _sentences(answer: str) -> list[tuple[str, list[str]]]:
    """(sentence, citations) pairs. Typographic characters and Markdown emphasis are normalised, bullets become
    sentences, and a sentence without its own citation inherits the next cited sentence's (models usually cite once at
    the end of a paragraph); an answer with no later citation inherits all citations found in the answer."""
    pairs: list[tuple[str, list[str]]] = []
    for line in answer.translate(_PUNCT).splitlines():
        line = line.strip().lstrip("-• ").strip()
        for raw in _SENTENCE.split(line) if line else []:
            sentence = " ".join(CITATION.sub(" ", raw).split())
            if sentence:
                pairs.append((sentence, list(dict.fromkeys(CITATION.findall(raw)))))
    everything = list(dict.fromkeys(CITATION.findall(answer)))
    out: list[tuple[str, list[str]]] = []
    for i, (sentence, cites) in enumerate(pairs):
        if not cites:
            cites = next((c for _, c in pairs[i + 1 :] if c), everything)
        out.append((sentence, cites))
    return out


def build_ledger(answer: str, evidence: list[Hit]) -> list[LedgerEntry]:
    by_doc: dict[str, list[Hit]] = {}
    for h in evidence:
        by_doc.setdefault(h.chunk.document_id, []).append(h)
    entries: list[LedgerEntry] = []
    for sentence, cites in _sentences(answer):
        pool = [h for c in cites for h in by_doc.get(c, [])]
        needle = sentence.lower().rstrip(".")
        entry: LedgerEntry | None = None
        for h in pool:
            flat, idx = _flat(h.chunk.text)
            pos = flat.lower().find(needle)
            if pos >= 0:
                entry = LedgerEntry(
                    sentence, cites, h.chunk.chunk_id, "literal", 1.0, [], [[idx[pos], idx[pos + len(needle) - 1] + 1]]
                )
                break
        if entry is None:
            terms = set(_terms(sentence))
            best, best_cov, missing = None, -1.0, sorted(terms)
            for h in pool:
                have = set(_terms(h.chunk.text))
                cov = len(terms & have) / len(terms) if terms else 1.0
                if cov > best_cov:
                    best, best_cov, missing = h, cov, sorted(terms - have)
            numbers_ok = not (numbers_in(sentence) - numbers_in(" ".join(h.chunk.text for h in pool)))
            ok = best is not None and best_cov >= LEXICAL_SUPPORT and numbers_ok
            entry = LedgerEntry(
                sentence,
                cites,
                best.chunk.chunk_id if best else None,
                "lexical" if ok else ("review" if best else "unsupported"),
                round(max(best_cov, 0.0), 3),
                missing,
                _term_spans(best.chunk.text, terms) if best else [],
            )
        entries.append(entry)
    return entries


def supported_share(ledger: list[LedgerEntry]) -> tuple[int, int]:
    """(auto-supported sentences, all sentences): literal and lexical count as supported."""
    return sum(e.support in ("literal", "lexical") for e in ledger), len(ledger)
