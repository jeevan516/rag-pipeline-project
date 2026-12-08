"""Render reports/evaluation_report.md from the stored evaluation results and the frozen decision record.

The numbers, tables and the evidence lines of the failure analysis are generated, so they cannot drift from the
results files. The interpretation (what the failures mean, recommendations, answers to the submission questions)
is written by hand in reports/narrative.md and appended unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import EVAL_DIR, REPORTS_DIR
from .evaluation import file_sha256

RUBRIC = """\
- `recall@k`: per supported question, the share of its expected source documents found among the k retrieved chunks, averaged over supported questions.
- `HitRate@k`: share of supported questions with at least one expected document in the top-k.
- `MRR@k`: reciprocal rank of the first retrieved chunk that belongs to an expected document (0 if none), averaged over supported questions. Computed on the raw top-k, before the safety filter and the threshold.
- `answer relevance`: share of the case's `required_terms` that occur in the answer (case-insensitive, whitespace collapsed). Literal term coverage, not a semantic judge. A false abstention scores 0. Unsupported questions are scored by decision accuracy instead.
- `citation correctness`: supported question answered and at least one cited id is an expected source. A false abstention is incorrect. `citation precision` is the stricter companion: the share of cited ids that are expected sources, averaged over supported questions (0 for a false abstention).
- `faithfulness` (literal support): over answered cases, the share of answer sentences that occur verbatim (citation removed, whitespace collapsed) in a chunk of a document they cite. This is literal support, not entailment: it proves nothing was invented, not that a sentence answers the question. It is only defined for the extractive path (every sentence is a quote); live paraphrases are not rated by this rubric and need review (see the live section).
- `evidence-ledger support`: the deterministic check behind the app's evidence ledger, applied to every answer sentence (citations of a paragraph are carried back to its uncited sentences). `literal` = verbatim in the cited chunk; `lexical` = at least 80% of its stemmed content words and all numbers occur in the cited chunk; `review` = cited but below that. The share counts literal and lexical sentences. It is a triage proxy, not entailment: coverage cannot tell a harmless paraphrase from an embellishment.
- `entailment` (live answers only): each non-verbatim answer sentence is checked against the sentence or two of its cited chunk that it overlaps most, by the NLI cross-encoder `cross-encoder/nli-deberta-v3-xsmall`: *entailed* (P(entailment) at least 0.5), *not entailed* (below 0.1) or *review* (between). A live answer with any not-entailed sentence is replaced by the extractive answer. The cut-offs were fixed before the live answers were scored; the NLI model is a small one and also misjudges some correct paraphrases, so the check is conservative by design.
- `decision accuracy`: supported questions answered and unsupported questions abstained, over all questions. `blocked_input` and `citation_failed` count as wrong decisions.
"""


def _f(x, digits=3):
    return "n/a" if x is None else f"{x:.{digits}f}"


def _metrics_table(runs: dict[str, dict]) -> str:
    rows = [
        ("Retrieval recall@k", "recall@k"),
        ("Retrieval HitRate@k", "hit_rate@k"),
        ("Mean reciprocal rank (MRR@k)", "mrr@k"),
        ("Answer relevance (required-term coverage)", "answer_relevance"),
        ("Citation correctness (cites an expected source)", "citation_correctness"),
        ("Citation precision (share of cited ids that are expected)", "citation_precision"),
        ("Faithfulness (literal support, answered cases)", "faithfulness_literal"),
        ("Evidence-ledger support (literal or lexical, share of sentences)", "faithfulness_ledger"),
        ("Sentences the ledger sends to human review", "sentences_for_review"),
        ("Entailed share of live sentences (NLI check)", "entailment_entailed_share"),
        ("Live sentences not entailed / in review", "entailment_counts"),
        ("Live answers replaced by the extractive answer", "entailment_fallbacks"),
        ("Decision accuracy", "decision_accuracy"),
        ("False answers (unsupported but answered)", "false_answers"),
        ("False abstentions (supported but refused)", "false_abstentions"),
        ("Citation failures", "citation_failures"),
        ("Mean latency per question (ms)", "mean_latency_ms"),
    ]
    head = "| Metric | " + " | ".join(runs) + " |\n|---|" + "---:|" * len(runs)
    lines = [head]
    for label, key in rows:
        cells = []
        for run in runs.values():
            if key == "entailment_counts":
                m = run["metrics"]
                cells.append(
                    f"{m['entailment_not_entailed_sentences']} / {m['entailment_review_sentences']}"
                    if "entailment_sentences" in m
                    else "n/a"
                )
                continue
            if key.startswith("entailment") and key not in run["metrics"]:
                cells.append("n/a")
                continue
            v = run["metrics"][key]
            cells.append(
                str(v)
                if key.startswith("false")
                or key in ("citation_failures", "sentences_for_review", "entailment_fallbacks")
                else (f"{v:.0f}" if key == "mean_latency_ms" else _f(v))
            )
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _question_table(run: dict) -> str:
    lines = [
        "| ID | Expected source | Retrieved chunks (cosine) | Status | Relevance | Citations correct | Literal support | Safety event |",
        "|---|---|---|---|---:|---|---|---|",
    ]
    for r in run["rows"]:
        retrieved = ", ".join(
            f"{x['chunk_id']} ({x['score']:.2f}{', removed' if x['removed'] else ''})" for x in r["retrieved"]
        )
        sup = not r["should_abstain"]
        lit = f"{r['literal_supported']}/{r['sentences']}" if "sentences" in r else "-"
        lines.append(
            f"| {r['id']} | {', '.join(r['expected_sources']) or '-'} | {retrieved} | {r['status']} | "
            f"{_f(r['relevance'], 2) if sup else 'n/a'} | {('yes' if r['citations_correct'] else 'no') if sup else 'n/a'} | {lit} | "
            f"{', '.join(r['safety_events']) or '-'} |"
        )
    return "\n".join(lines)


def _live_table(run: dict) -> str:
    lines = ["| ID | Status | Relevance | Cited | Answer |", "|---|---|---:|---|---|"]
    for r in run["rows"]:
        sup = not r["should_abstain"]
        answer = r["answer"].replace("|", "/").replace("\n", " ")
        lines.append(
            f"| {r['id']} | {r['status']} | {_f(r['relevance'], 2) if sup else 'n/a'} | {', '.join(r['cited']) or '-'} | {answer} |"
        )
    return "\n".join(lines)


def _evidence_lines(run: dict, tau: float) -> list[str]:
    """Failures and fragile successes with the retrieved evidence that explains them."""
    out = []
    for r in run["rows"]:
        top = r["gate_top_score"]
        notes = []
        if not r["correct_decision"]:
            notes.append(f"wrong decision: status `{r['status']}`" + (f" ({r['reason']})" if r["reason"] else ""))
        elif top is not None and abs(top - tau) <= 0.06:
            notes.append(f"fragile: best safe cosine {top:.3f} is within 0.06 of the threshold {tau:.2f}")
        if not r["should_abstain"]:
            if r["status"] == "answered" and r["relevance"] < 1:
                notes.append(f"answer relevance {r['relevance']:.2f}, missing terms: {', '.join(r['missing_terms'])}")
            if r["recall"] < 1:
                notes.append(f"recall {r['recall']:.2f}: not every expected source was in the top-k")
            if r["rr"] < 1:
                notes.append(f"first relevant chunk at rank {round(1 / r['rr']) if r['rr'] else 'none'}")
        if r["safety_events"]:
            notes.append("planted instruction removed from " + ", ".join(r["safety_events"]))
        if notes:
            chunks = "; ".join(f"{x['chunk_id']} {x['score']:.2f}" for x in r["retrieved"])
            out.append(f'- **{r["id"]}** "{r["question"]}": ' + " | ".join(notes) + f". Retrieved: {chunks}.")
    return out


BEFORE_AFTER_ROWS = (
    ("Decision accuracy", "decision_accuracy", 3),
    ("False answers (unsupported but answered)", "false_answers", 0),
    ("False abstentions (supported but refused)", "false_abstentions", 0),
    ("Answer relevance (required-term coverage)", "answer_relevance", 3),
    ("Citation correctness", "citation_correctness", 3),
    ("Citation precision", "citation_precision", 3),
    ("Recall@k / MRR@k", None, 0),
)


def _before_after(directory: Path) -> list[str]:
    """Same final questions scored under the first frozen decision (dense gate only) and the current one."""
    pairs = (
        ("No key (extractive)", "eval_extractive_v1_dense_only.json", "eval_extractive.json"),
        ("Live LLM (Groq)", "eval_live_v1_dense_only.json", "eval_live.json"),
    )
    loaded = []
    for label, old, new in pairs:
        po, pn = directory / "history" / old, directory / new
        frozen = (
            directory / "history" / new.replace(".json", "_lexical_no_entailment_run1.json")
        )  # live run before follow-up 2
        pn = frozen if frozen.exists() else pn
        if po.exists() and pn.exists():
            loaded.append(
                (label, json.loads(po.read_text(encoding="utf-8")), json.loads(pn.read_text(encoding="utf-8")))
            )
    if not loaded:
        return []
    head = (
        "| Metric | " + " | ".join(f"{label}: dense gate | {label}: dense OR lexical" for label, _, _ in loaded) + " |"
    )
    lines = ["## Before and after the lexical evidence gate (same 16 final questions)", "", head]
    lines.append("|---|" + "---:|" * (2 * len(loaded)))
    for name, key, digits in BEFORE_AFTER_ROWS:
        cells = []
        for _, old, new in loaded:
            for run in (old, new):
                m = run["metrics"]
                cells.append(f"{m['recall@k']:.3f} / {m['mrr@k']:.3f}" if key is None else (f"{m[key]:.{digits}f}"))
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines += ["", "Decisions that changed (status before -> after):", ""]
    for label, old, new in loaded:
        before = {r["id"]: r for r in old["rows"]}
        changed = [
            f"{r['id']} {before[r['id']]['status']} -> {r['status']} ({'correct' if r['correct_decision'] else 'wrong'})"
            for r in new["rows"]
            if r["status"] != before[r["id"]]["status"]
        ]
        lines.append(f"- {label}: " + ("; ".join(changed) if changed else "none"))
    return lines + [""]


def _entailment_section(directory: Path) -> list[str]:
    old_path, new_path = directory / "history" / "eval_live_lexical_no_entailment.json", directory / "eval_live.json"
    if not (old_path.exists() and new_path.exists()):
        return []
    old, new = (json.loads(p.read_text(encoding="utf-8")) for p in (old_path, new_path))
    if "entailment_sentences" not in new["metrics"]:
        return []
    keys = (
        ("Answer relevance (required-term coverage)", "answer_relevance", 3),
        ("Citation correctness", "citation_correctness", 3),
        ("Citation precision", "citation_precision", 3),
        ("Evidence-ledger support (share of sentences)", "faithfulness_ledger", 3),
        ("Sentences the ledger sends to human review", "sentences_for_review", 0),
        ("Decision accuracy", "decision_accuracy", 3),
        ("False answers", "false_answers", 0),
    )
    lines = [
        "## Live answers before and after the entailment check",
        "",
        "| Metric | Live, no entailment check | Live, with entailment check |",
        "|---|---:|---:|",
    ]
    for label, key, digits in keys:
        a, b = old["metrics"][key], new["metrics"][key]
        lines.append(f"| {label} | {a:.{digits}f} | {b:.{digits}f} |")
    m = new["metrics"]
    lines += [
        "",
        f"The check judged {m['entailment_sentences']} live sentences in {m['entailment_checked_answers']} answers: "
        f"{m['entailment_sentences'] - m['entailment_review_sentences'] - m['entailment_not_entailed_sentences']} entailed, "
        f"{m['entailment_review_sentences']} review, {m['entailment_not_entailed_sentences']} not entailed; "
        f"{m['entailment_fallbacks']} answers were replaced by the extractive answer. Per answer:",
        "",
        "| ID | Outcome | Entailed / review / not entailed / fragments not checked | Reason |",
        "|---|---|---|---|",
    ]
    for r in new["rows"]:
        e = r.get("entailment")
        if not e:
            continue
        c = e["counts"]
        outcome = {
            "fallback": "replaced by extractive answer",
            "review": "kept, sentences in review",
            "checked": "kept",
        }[e["state"]]
        lines.append(
            f"| {r['id']} | {outcome} | {c['entailed']} / {c['review']} / {c['not_entailed']} / {c.get('not_checked', 0)} | {(e.get('reason') or '-').replace('|', '/')} |"
        )
    return lines + [""]


def render(directory: Path = REPORTS_DIR) -> str:
    decision = json.loads((directory / "decision.json").read_text(encoding="utf-8"))
    cfg = decision["config"]
    runs: dict[str, dict] = {}
    for name, fname in (
        ("No key (extractive)", "eval_extractive.json"),
        ("Live, prompt v1 (first run)", "eval_live_v1.json"),
        ("Live LLM (Groq)", "eval_live.json"),
    ):
        path = directory / fname
        if path.exists():
            runs[name] = json.loads(path.read_text(encoding="utf-8"))
    base = runs["No key (extractive)"]
    live = runs.get("Live LLM (Groq)")
    lines = [
        "# Evaluation Report: Northstar support assistant",
        "",
        f"Question set: `data/evaluation/questions.json` (sha256 `{file_sha256(EVAL_DIR / 'questions.json')[:12]}`, 16 cases: "
        f"{base['metrics']['supported']} supported, {base['metrics']['unsupported']} unsupported). "
        "All cases ran through the same pipeline code the web app uses, with the settings frozen in `reports/decision.json` "
        f"before this evaluation (frozen {decision['frozen_at']}; calibration evidence in `reports/calibration.md`).",
        "",
        "## Configuration",
        "",
        f"- Embedding model: `{decision['embedding']['model']}`, revision `{decision['embedding']['revision']}`, "
        f"{decision['embedding']['dimension']} dimensions, CPU.",
        "- Vector store: Qdrant local mode (in-process, exact cosine search), one collection rebuilt from the Markdown files by `python -m src rebuild`.",
        f"- Chunking: `{cfg['chunk']['strategy']}`, at most {cfg['chunk']['max_chars']} characters, heading and paragraph aware.",
        f"- Retrieval: `{cfg['mode']}` (BM25 + dense fused with reciprocal rank fusion, k=60), top-k = {cfg['k']}.",
        f"- Evidence gate: the best dense cosine among the safe top-{cfg['k']} chunks must be at least **{cfg['threshold']}**"
        + (
            f" OR the lexical support (idf-weighted share of the question's terms found in one safe chunk, `src/lexical.py`) "
            f"must be at least **{cfg['lexical_threshold']}**"
            if cfg.get("lexical_threshold") is not None
            else ""
        )
        + "; chunks containing instructions for the assistant are removed first.",
        "- Generation modes: `deterministic extractive` (no key, no network; top sentences of the evidence, verbatim, each cited) and, "
        + (
            "`live LLM` (Groq `"
            + live["rows"][0]["model"]
            + "`, temperature 0, same filtered evidence, strict prompt `v2`)."
            if live
            else "`live LLM` was not run."
        ),
        "- Citation check: cited ids must be documents of the accepted evidence; numbers must occur in the evidence; the output must not echo the prompt or a secret.",
        "",
        "## Metric rubric",
        "",
        RUBRIC,
        "## Results",
        "",
        _metrics_table(runs),
        "",
        "Six or seven questions per kind is a teaching fixture: one question moves recall by 0.06 and decision accuracy by 0.06. "
        "These numbers do not establish production reliability.",
        "",
        "## Per-question results (no key, extractive)",
        "",
        _question_table(base),
        "",
    ]
    if live:
        lines += ["## Per-question results (live LLM)", "", _live_table(live), ""]
    lines += _before_after(directory)
    lines += _entailment_section(directory)
    lines += ["## Evidence for the failure and fragility analysis (generated)", ""]
    lines += _evidence_lines(base, cfg["threshold"]) or ["- no failures or fragile cases under the generated criteria."]
    if live:
        lines += ["", "Live run:", ""] + (_evidence_lines(live, cfg["threshold"]) or ["- none."])
    lines.append("")
    narrative = directory / "narrative.md"
    if narrative.exists():
        lines.append(narrative.read_text(encoding="utf-8").strip())
    return "\n".join(lines) + "\n"
