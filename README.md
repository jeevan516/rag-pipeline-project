# Northstar support assistant: a cited, abstaining RAG pipeline

A local-first retrieval-augmented assistant for the fictional Northstar learning platform. It answers support
questions only from ten approved Markdown articles, cites the article (`[billing-refunds]`), says "I do not know"
when the evidence is missing or does not apply, and treats text it retrieves as untrusted data. The evaluation
report says how well that works, where it fails and what to change before real colleagues use it.

- **Evaluation report:** [reports/evaluation_report.md](reports/evaluation_report.md) (metrics, per-question table, failure analysis, threshold decision, recommendations, answers to the four submission questions)
- **Calibration record:** [reports/calibration.md](reports/calibration.md) and the frozen [reports/decision.json](reports/decision.json)
- The course brief is in [project-description.md](project-description.md); [solution/](solution/README.md) is the course reference implementation (not used by this code).

## Results (16 final questions, settings frozen on the calibration set first)

| Metric | No key (extractive) | Live LLM (Groq, prompt v2) |
|---|---:|---:|
| recall@3 / HitRate@3 | 0.962 / 1.000 | 0.962 / 1.000 |
| MRR@3 | 1.000 | 1.000 |
| Answer relevance (required-term coverage) | 0.923 (was 0.846) | 0.654 (unchanged) |
| Faithfulness | 1.000 literal support | NLI entailment check: 14 of 19 judged sentences entailed, 3 answers of 12 replaced by the extractive answer; manual review 10/12 |
| Decision accuracy | 0.938 (was 0.875) | 0.938 (was 0.875) |

The evidence gate passes a question on the dense cosine OR on lexical support (follow-up 1). That fixed the HTTP 429
question (q07) and added no false answer; the token-privacy question (q09) is still refused: it is a paraphrase, and
word overlap (0.475 against a 0.59 line chosen on calibration only) does not reach it. The first frozen decision (dense
cosine only, decision accuracy 0.875) is kept in `reports/history/`; the report has the before/after table.

## Run it from a fresh clone

Needs [uv](https://docs.astral.sh/uv/) 0.13.5+ and Python 3.13 (see `.python-version`). The first real run downloads
the pinned MiniLM model (about 90 MB) into the Hugging Face cache.

```bash
uv sync                                   # installs dependencies (CPU-only torch on Linux)
uv run python -m src rebuild              # M1: load the Markdown, chunk, embed, index in Qdrant; prints counts + a sample chunk
uv run python -m src ask "How long does a password reset link last?"
uv run python -m src ask "Where can I find the cafeteria menu?"        # abstains
uv run python -m src calibrate --check    # re-score the frozen threshold on calibration.json (regression gate)
uv run python -m src evaluate             # M3: all questions.json cases -> reports/evaluation_report.md
uv run pytest                             # tests (offline: a hashing embedder stands in for MiniLM)
uv run ruff check . && uv run ruff format --check .
```

Live answers are checked sentence by sentence against the passage they cite by `cross-encoder/nli-deberta-v3-xsmall` (about 280 MB, cached after the first download: `uv run python -c "from huggingface_hub import snapshot_download as s; s('cross-encoder/nli-deberta-v3-xsmall', revision='a150876415327c80daeff35ca6f68f5ed8cf5c24')"`). Without the model, or with `NORTHSTAR_ENTAILER=overlap`, a deterministic word-overlap stand-in is used (this is what CI runs); `off` disables the check.

Optional live generation: copy `.env.example` to `.env`, set `GROQ_API_KEY` (never commit `.env`), then
`uv run python -m src evaluate --live` or `ask --live`. Without a key everything runs on the deterministic extractive path.
`python -m src calibrate --refreeze` replaces the frozen decision (the old one is archived to `reports/history/` first); it is the only way to change it.

## How it works

```
question -> [1 input check] -> hybrid retrieval (BM25 + MiniLM, RRF) top-3
         -> [2 evidence gate: attack chunks removed; best cosine >= 0.47 OR lexical support >= 0.59]
         -> [3 strict prompt / extractive generator] -> [4 citation + number + output check]
         -> [live answers only: NLI entailment of each sentence vs its cited passage; not entailed -> extractive answer] -> answer
```

Outcomes: `answered`, `blocked_input`, `insufficient_evidence`, `citation_failed`.

| Part | File |
|---|---|
| Load, heading/paragraph-aware chunking, metadata | `src/ingestion.py` |
| Qdrant local index, BM25, hybrid RRF, filters | `src/retrieval.py`, `src/embeddings.py` |
| Gates, statuses, request log | `src/pipeline.py`, `src/safety.py` |
| Lexical evidence (idf-weighted term support) | `src/lexical.py` |
| Entailment check for live answers (NLI cross-encoder, offline stand-in) | `src/entailment.py`, `src/ledger.py` |
| Extractive and Groq generation, citation check | `src/generation.py` |
| Calibration and frozen decision | `src/calibration.py` |
| Metrics, report | `src/evaluation.py`, `src/reporting.py` |

Embedding model `sentence-transformers/all-MiniLM-L6-v2`, revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, 384
dimensions; Qdrant local mode, cosine, exact search, collection `northstar_kb`; chunks of at most 450 characters that
never cross a heading or cut a paragraph. The index is rebuilt from the Markdown by `python -m src rebuild`
(writes `storage/index_manifest.json` with the full configuration and the SHA-256 of every source file).

The `data/` files are unchanged (a test pins their hashes). Disagreements with labels are in the report.

## Web app (127.0.0.1:8823)

```bash
uv run python -m src serve                 # local, MiniLM, http://127.0.0.1:8823
docker compose up -d --no-build            # or the container (build once: docker build -t localhost:5000/northstar-rag:latest .)
```

| Tab | What it shows |
|---|---|
| Playground | One question start to finish: input check, retrieved chunks with scores, the evidence gate (dense and lexical), the exact prompt the model saw, the cited answer, the citation check, the entailment check, the evidence ledger (each sentence matched to its source chunk, with its entailment state) and a "sky of evidence" plot of every chunk's score |
| Break it | Nine attacks through the real gates (override, zero-width obfuscation, fake role tag, planted instruction in an article, out-of-scope bait, three simulated compromised models, one known gap) |
| Threshold lab | Drag the evidence line over the 22 labelled questions: covered-but-turned-away versus unsupported-but-let-through, live |
| Review log | The request log (JSONL) with approve / flag verdicts appended to `reviews.jsonl` |
| Evaluation | Final metrics for no-key, live v2 and live v1, per-question table |
| Methods | Chunking comparison, retrieval scoreboard (which method when), symptom, reason, fix |
| How it works | The four gates, the build, the knowledge base |

Security shape: binds to 127.0.0.1, strict CSP (no inline script or style), security headers, 8 KB body cap, 600
character questions, per-client rate limits, no API docs, host allow-list, text rendered with `textContent` only.
Design notes (tokens, contrast, motion, accessibility) are in [DESIGN.md](DESIGN.md). Optional MLflow experiment
`northstar-rag` (`python -m src track`) logs to a shared server when `MLFLOW_TRACKING_URI` answers, and does nothing otherwise.

## Credits and reuse

Ideas carried over, not code copied wholesale: the decision record with a regression check, the prompt-injection guard
patterns with Unicode folding, the evidence-phrase boundary check, hybrid retrieval with reciprocal rank fusion and
citation validation come from the author's rag-lab and Vector-databases-and-rag-pipelines projects and the OWASP LLM
prompt-injection cheat sheet. New here: the evidence ledger, the gate study (margin and applicability signals), the
threshold lab, the attack gallery, the reviewer log and the MLflow experiment.

## Submission questions

Answered in the [evaluation report](reports/evaluation_report.md#answers-to-the-submission-questions).

## Static demo (GitHub Pages)

`uv run python scripts/export_demo_snapshot.py` records the Playground examples (real live runs) and the report data
from the running app into `demo-data/`; `uv run python scripts/build_demo.py` builds `demo-dist/` (git-ignored) from
`web/` with demo mode on: example chips replay the recorded runs, free text is off, and the normal app is unchanged.
