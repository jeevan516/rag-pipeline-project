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
| Answer relevance (required-term coverage) | 0.846 | 0.654 |
| Faithfulness | 1.000 literal support | not rated automatically; manual review 10/11 |
| Decision accuracy | 0.875 | 0.875 |

Two supported questions (the HTTP 429 rule and the token-privacy rule) are refused because the single dense-score
gate is too strict for them; no unsupported question was answered. See the report for why and what to do about it.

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

Optional live generation: copy `.env.example` to `.env`, set `GROQ_API_KEY` (never commit `.env`), then
`uv run python -m src evaluate --live` or `ask --live`. Without a key everything runs on the deterministic extractive path.
`python -m src calibrate --refreeze` replaces the frozen decision; it is the only way to change it.

## How it works

```
question -> [1 input check] -> hybrid retrieval (BM25 + MiniLM, RRF) top-3
         -> [2 evidence gate: attack chunks removed, best cosine >= 0.47]
         -> [3 strict prompt / extractive generator] -> [4 citation + number + output check] -> answer
```

Outcomes: `answered`, `blocked_input`, `insufficient_evidence`, `citation_failed`.

| Part | File |
|---|---|
| Load, heading/paragraph-aware chunking, metadata | `src/ingestion.py` |
| Qdrant local index, BM25, hybrid RRF, filters | `src/retrieval.py`, `src/embeddings.py` |
| Gates, statuses, request log | `src/pipeline.py`, `src/safety.py` |
| Extractive and Groq generation, citation check | `src/generation.py` |
| Calibration and frozen decision | `src/calibration.py` |
| Metrics, report | `src/evaluation.py`, `src/reporting.py` |

Embedding model `sentence-transformers/all-MiniLM-L6-v2`, revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, 384
dimensions; Qdrant local mode, cosine, exact search, collection `northstar_kb`; chunks of at most 450 characters that
never cross a heading or cut a paragraph. The index is rebuilt from the Markdown by `python -m src rebuild`
(writes `storage/index_manifest.json` with the full configuration and the SHA-256 of every source file).

The `data/` files are unchanged (a test pins their hashes). Disagreements with labels are in the report.

## Submission questions

Answered in the [evaluation report](reports/evaluation_report.md#answers-to-the-submission-questions).
