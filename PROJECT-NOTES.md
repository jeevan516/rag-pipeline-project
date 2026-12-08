# Northstar RAG pipeline: project notes

_Last updated: 8 Dec 2026_

## Project
**A cited, abstaining RAG assistant** for the fictional Northstar learning platform (neuefische course project). It answers support questions only from ten approved Markdown articles (`data/knowledge_base/`), cites the article (`[billing-refunds]`), says "I do not know" when the evidence is missing, and treats retrieved text as untrusted data. 22 labelled questions (6 calibration, 16 final) measure how well that works.

- **Web app:** FastAPI + static vanilla JS on 127.0.0.1:8823 (`uv run python -m src serve` or Docker). Landing screen is the Playground.
- **Stack:** Python 3.13, uv, Sentence Transformers `all-MiniLM-L6-v2` (revision pinned), Qdrant local mode, BM25 + reciprocal rank fusion, optional Groq `openai/gpt-oss-20b` over plain httpx, optional MLflow REST client (experiment `northstar-rag`).

## Approach
1. **M1, corpus and index:** 10 articles, 15 chunks (heading and paragraph aware, at most 450 characters); every source file hashed in `storage/index_manifest.json`; the supplied `data/` files are pinned by a hash test.
2. **Calibration first:** chunking (recursive 450 and 250, whole document and fixed windows as baselines), retrieval (dense, BM25, hybrid) and top-k were compared on the six calibration questions plus eight author-written probes. The rule is written down before the result (accuracy, then recall, then MRR, then a preference order) and the choice was frozen in `reports/decision.json` with the SHA-256 of both label files. `calibrate --check` is a regression gate in CI.
3. **M2, cited QA with four gates:** input check, evidence gate (injection chunks removed, best dense cosine at least 0.47 OR lexical support at least 0.59), strict prompt, citation / number / output check. Four statuses: answered, blocked_input, insufficient_evidence, citation_failed. Extractive default (no key); Groq optional.
4. **M3, evaluation:** all 16 final questions, no-key and live (prompt v2 and the first prompt v1 run, kept for honesty), with recall, HitRate, MRR, answer relevance, citation correctness and precision, literal faithfulness, an evidence-ledger support rate and decision accuracy.
5. **Extras, each its own PR:** evidence ledger, gate study (margin and applicability signals), threshold lab, attack gallery, reviewer approve/flag log, MLflow experiment, Methods tab, Docker and monitoring.

## Results
| Check | Result |
|---|---|
| Frozen choice | recursive 450, hybrid, top-3, dense threshold 0.47 (midpoint of the 0.44 to 0.50 gap) OR lexical support 0.59 (midpoint of the 0.569 to 0.614 gap, calibration only; first decision archived in `reports/history/`) |
| recall@3 / HitRate@3 / MRR@3 (final, 16 questions) | 0.962 / 1.000 / 1.000 (both modes) |
| Decision accuracy | 0.938 (no key), 0.938 (live v2), 0.688 (live v1); before the lexical route 0.875 / 0.875 |
| False answers (unsupported but answered) | 0 in every run |
| False abstentions | 1: q09 (tokens to a model); q07 (HTTP 429) fixed by the lexical route (support 0.896) |
| Faithfulness | 1.000 literal (extractive); live paraphrases go through the ledger and the NLI entailment check: 14 of 19 judged sentences entailed, 3 of 12 answers replaced by the extractive answer |
| Citation failures | 0 (v2), 3 (v1: the model cited chunk ids; the gate rejected them) |
| Tests / CI | 111 tests offline (hashing embedder), ruff clean, GitHub Actions green on every PR |

Honest caveats: 16 questions is a teaching fixture, one question moves a metric by about 0.06. q07 and q09 were real failures of the single dense-score gate (a status code embeds weakly), not tuning accidents; the lexical route fixed q07, q09 is a paraphrase that word overlap cannot reach (0.475 < 0.59) and was left refused rather than re-tuned on final labels. Labels were not changed. Where I disagree with a label (q09, q13 second sources, literal required terms) is listed in the report.

## Decisions
- **Calibration before evaluation, frozen with hashes.** The final questions were never scored while choosing settings. Two rule revisions made during calibration are disclosed in `reports/calibration.md` (eligibility for real splitters, then a preference order after ties).
- **Prompt v2 is post-hoc.** v1 leaked chunk ids; v2 was checked on the calibration set first and the v1 run is kept in the report.
- **Pattern guards are not a defence on their own.** The Break it tab includes a polite paraphrase that no pattern matches and says so.
- **Ledger flags are triage, not verdicts.** "Needs a human check" feeds the reviewer log.
- **Docker:** CPU torch (pinned in `uv.lock`), non-root, read-only filesystem, MiniLM baked into the image, 2 GB memory cap (NLI model included). `network_mode: bridge` because this Docker Desktop has run out of address pools for new compose networks.

## Reuse and credits
Decision record plus check gate, guard patterns with Unicode folding, evidence-phrase boundary check, hybrid RRF and citation validation: from the author's rag-lab and Vector-databases-and-rag-pipelines projects and the OWASP LLM prompt-injection cheat sheet.

## Future engineering
- Calibrate the lexical gate on 15 to 20 harder cases (paraphrases, nearby unsupported questions) and add semantic evidence (re-ranker or query rewrite) for q09-type paraphrases; re-freeze with `--refreeze`.
- Measure the entailment check's false rejections on a reviewer sample; try a larger NLI model or claim decomposition; keep the reviewer log as the feedback loop.
- Calibrate generator settings on citation precision, enlarge the benchmark.

## How to run
```bash
uv sync
uv run python -m src rebuild        # M1
uv run python -m src ask "How long does a password reset link last?"
uv run python -m src calibrate --check
uv run python -m src evaluate       # M3
uv run python -m src serve          # web app on :8823
uv run pytest && uv run ruff check .
docker compose up -d --no-build     # container (build the image once first)
```

## Update log
- 8 Dec 2026: follow-up 2, entailment check for live answers (NLI deberta-v3-xsmall, offline stand-in for CI, ledger states entailed / review / not entailed, extractive fallback, Playground and Review log badges, MLflow metrics). On the stored live answers: 3 of 12 answers replaced (1 true embellishment, 2 false rejections of correct paraphrases).
- 8 Dec 2026: follow-up 1, lexical evidence in the evidence gate (`src/lexical.py`, second frozen threshold 0.59, old decision archived to `reports/history/`). Final split re-scored once: accuracy 0.875 -> 0.938, q07 now answered, no false answer, q09 still refused.
- 8 Dec 2026: milestones M1 to M3, CI, web app (PRs 1 to 12), evidence ledger, gate study, MLflow, threshold lab, attack gallery, reviewer log, Methods tab. Docker image built (CPU torch, 868 MB on disk), container on :8823 answering with security headers and a read-only root filesystem. First healthcheck sent no Host header and the host allow-list answered 400, so the probe now sends `Host: 127.0.0.1` (same lesson as the Vector-databases stack).
