# Calibration record

Frozen at 2026-12-08T20:08:59Z from `data/evaluation/calibration.json` (sha256 `d7fae5b169f3`) only.
Embedder: `sentence-transformers/all-MiniLM-L6-v2` revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`.

## Decision history

This record supersedes an earlier frozen decision (dense cosine gate only), kept unedited as `reports/history/decision_v1_dense_only.json` together with its calibration record. Same chunking, retrieval mode, top-k, dense threshold and extractive settings; the new element is the lexical evidence threshold below.

## Frozen choice

- chunking: recursive 450 (strategy `recursive`, max 450 chars)
- retrieval: `hybrid`, top-k = 3
- evidence threshold (dense cosine of the top chunk): **0.47**
- lexical evidence threshold (idf-weighted term support of the best safe chunk): **0.59** (a question passes on dense OR lexical evidence)
- extractive generator: at most 4 sentences, ratio 0.0

Selection rule: 0. only strategies that really split documents are eligible (the brief asks for retrieval chunks and a citation needs a unit smaller than an article); whole-document and fixed windows are reported as baselines. 1. highest decision accuracy at its best evidence threshold; 2. then recall@k; 3. then MRR@k on the calibration cases; 4. then the preference order recursive 450 > recursive 250, hybrid > dense > BM25 (the course's default for mixed code-like and prose queries; the diagnostic probes show hybrid is never the worst method), smaller k. The threshold is the midpoint of the error-free gap between the weakest supported and the strongest unsupported top score, rounded to 0.01. Extractive settings: highest answer relevance on the supported calibration cases, then fewer sentences, then the stricter ratio.

Lexical rule: Lexical evidence (second frozen threshold): the signal is the idf-weighted share of the question's terms that one retrieved safe chunk contains (src/lexical.py). A question passes the evidence gate when its best dense cosine reaches the dense threshold OR its lexical support reaches the lexical threshold. The lexical threshold is the midpoint of the error-free gap between the strongest unsupported and the weakest supported lexical score on calibration.json, rounded to 0.01 (the same convention as the dense threshold); when the two groups overlap the lexical route stays off. The final questions are not scored while choosing it.

## Threshold evidence

Top-1 dense cosine per calibration case (a supported question must be answered, an unsupported one must abstain):

| Case | Should abstain | Top score |
|---|---|---:|
| cal01 | no | 0.533 |
| cal02 | no | 0.496 |
| cal03 | no | 0.708 |
| cal04 | yes | 0.284 |
| cal05 | yes | 0.441 |
| cal06 | yes | 0.293 |

Weakest supported top score 0.496; strongest unsupported 0.441; error-free gap 0.054. The threshold sits in the middle of that gap. With six cases the gap is a small-sample estimate, not a guarantee.

### Lexical support per calibration case

| Case | Should abstain | Dense top | Lexical support | Best chunk | Question terms not in it |
|---|---|---:|---:|---|---|
| cal01 | no | 0.533 | 0.629 | invoice-corrections-0 | report, charge |
| cal02 | no | 0.496 | 0.614 | account-mfa-0 | replace, authenticator |
| cal03 | no | 0.708 | 0.665 | technical-api-limits-0 | integration, handle |
| cal04 | yes | 0.284 | 0.114 | technical-incidents-0 | extend, subscription, free, because, unavailable |
| cal05 | yes | 0.441 | 0.569 | invoice-corrections-0 | cancellation, annual |
| cal06 | yes | 0.293 | 0.250 | technical-api-limits-0 | discount, subscription, student |

Weakest supported lexical score 0.614; strongest unsupported 0.569; error-free gap 0.044; lexical threshold **0.59**. Six cases make this gap a small-sample estimate too.

| Lexical threshold | Unsupported calibration questions it would let through |
|---:|---:|
| 0.10 | 3 |
| 0.15 | 2 |
| 0.20 | 2 |
| 0.25 | 2 |
| 0.30 | 1 |
| 0.35 | 1 |
| 0.40 | 1 |
| 0.45 | 1 |
| 0.50 | 1 |
| 0.55 | 1 |
| 0.60 | 0 |
| 0.65 | 0 |
| 0.70 | 0 |
| 0.75 | 0 |
| 0.80 | 0 |
| 0.85 | 0 |
| 0.90 | 0 |
| 0.95 | 0 |

### Covered turned away vs unsupported let through

| Threshold | Decision accuracy | Covered questions turned away | Unsupported questions let through |
|---:|---:|---:|---:|
| 0.20 | 0.500 | 0 | 3 |
| 0.25 | 0.500 | 0 | 3 |
| 0.30 | 0.833 | 0 | 1 |
| 0.35 | 0.833 | 0 | 1 |
| 0.40 | 0.833 | 0 | 1 |
| 0.45 | 1.000 | 0 | 0 |
| 0.47 | 1.000 | 0 | 0 |
| 0.50 | 0.833 | 1 | 0 |
| 0.55 | 0.667 | 2 | 0 |
| 0.60 | 0.667 | 2 | 0 |
| 0.65 | 0.667 | 2 | 0 |
| 0.70 | 0.667 | 2 | 0 |

## Retrieval candidates (calibration set)

| Chunking | Mode | k | recall@k | MRR@k | Probe MRR@5 | Best accuracy | Threshold | Gap | Eligible |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| recursive 450 | hybrid | 3 | 1.0 | 1.0 | 0.854 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 450 | hybrid | 4 | 1.0 | 1.0 | 0.854 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 450 | hybrid | 5 | 1.0 | 1.0 | 0.854 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 450 | dense | 3 | 1.0 | 1.0 | 0.688 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 450 | dense | 4 | 1.0 | 1.0 | 0.688 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 450 | dense | 5 | 1.0 | 1.0 | 0.688 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 450 | bm25 | 3 | 1.0 | 1.0 | 0.938 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 450 | bm25 | 4 | 1.0 | 1.0 | 0.938 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 450 | bm25 | 5 | 1.0 | 1.0 | 0.938 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 250 | hybrid | 3 | 1.0 | 0.833 | 0.938 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 250 | hybrid | 4 | 1.0 | 0.833 | 0.938 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 250 | hybrid | 5 | 1.0 | 0.833 | 0.938 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 250 | dense | 3 | 1.0 | 0.833 | 0.875 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 250 | dense | 4 | 1.0 | 0.833 | 0.875 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 250 | dense | 5 | 1.0 | 0.833 | 0.875 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 250 | bm25 | 3 | 1.0 | 1.0 | 0.917 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 250 | bm25 | 4 | 1.0 | 1.0 | 0.917 | 1.0 | 0.47 | 0.0543 | yes |
| recursive 250 | bm25 | 5 | 1.0 | 1.0 | 0.917 | 1.0 | 0.47 | 0.0543 | yes |
| whole document | hybrid | 3 | 1.0 | 1.0 | 0.938 | 1.0 | 0.43 | 0.0711 | baseline |
| whole document | hybrid | 4 | 1.0 | 1.0 | 0.938 | 1.0 | 0.43 | 0.0711 | baseline |
| whole document | hybrid | 5 | 1.0 | 1.0 | 0.938 | 1.0 | 0.43 | 0.0711 | baseline |
| whole document | dense | 3 | 1.0 | 1.0 | 0.9 | 1.0 | 0.43 | 0.0711 | baseline |
| whole document | dense | 4 | 1.0 | 1.0 | 0.9 | 1.0 | 0.43 | 0.0711 | baseline |
| whole document | dense | 5 | 1.0 | 1.0 | 0.9 | 1.0 | 0.43 | 0.0711 | baseline |
| whole document | bm25 | 3 | 1.0 | 1.0 | 0.938 | 1.0 | 0.36 | 0.2028 | baseline |
| whole document | bm25 | 4 | 1.0 | 1.0 | 0.938 | 1.0 | 0.43 | 0.0711 | baseline |
| whole document | bm25 | 5 | 1.0 | 1.0 | 0.938 | 1.0 | 0.43 | 0.0711 | baseline |
| fixed 200/80 | hybrid | 3 | 1.0 | 1.0 | 0.938 | 1.0 | 0.5 | 0.0554 | baseline |
| fixed 200/80 | hybrid | 4 | 1.0 | 1.0 | 0.938 | 1.0 | 0.5 | 0.0554 | baseline |
| fixed 200/80 | hybrid | 5 | 1.0 | 1.0 | 0.938 | 1.0 | 0.5 | 0.0554 | baseline |
| fixed 200/80 | dense | 3 | 1.0 | 1.0 | 0.875 | 1.0 | 0.5 | 0.0554 | baseline |
| fixed 200/80 | dense | 4 | 1.0 | 1.0 | 0.875 | 1.0 | 0.5 | 0.0554 | baseline |
| fixed 200/80 | dense | 5 | 1.0 | 1.0 | 0.875 | 1.0 | 0.5 | 0.0554 | baseline |
| fixed 200/80 | bm25 | 3 | 1.0 | 1.0 | 0.938 | 1.0 | 0.48 | 0.0936 | baseline |
| fixed 200/80 | bm25 | 4 | 1.0 | 1.0 | 0.938 | 1.0 | 0.48 | 0.0936 | baseline |
| fixed 200/80 | bm25 | 5 | 1.0 | 1.0 | 0.938 | 1.0 | 0.48 | 0.0936 | baseline |

## Extractive generator settings

| Max sentences | Ratio | Answer relevance |
|---:|---:|---:|
| 1 | 0.0 | 0.167 |
| 1 | 0.5 | 0.167 |
| 1 | 0.7 | 0.167 |
| 1 | 0.85 | 0.167 |
| 2 | 0.0 | 0.167 |
| 2 | 0.5 | 0.167 |
| 2 | 0.7 | 0.167 |
| 2 | 0.85 | 0.167 |
| 3 | 0.0 | 0.667 |
| 3 | 0.5 | 0.667 |
| 3 | 0.7 | 0.5 |
| 3 | 0.85 | 0.5 |
| 4 | 0.0 | 1.0 |
| 4 | 0.5 | 0.667 |
| 4 | 0.7 | 0.5 |
| 4 | 0.85 | 0.5 |

## Retrieval scoreboard (each change as a hypothesis)

| Method | Calibration MRR@5 / Hit@5 | Exact-code probes MRR@5 / Hit@5 | Reworded probes MRR@5 / Hit@5 |
|---|---|---|---|
| hashing vectors (offline baseline) | 1.0 / 1.0 | 1.0 / 1.0 | 0.767 / 1.0 |
| BM25 (lexical) | 1.0 / 1.0 | 1.0 / 1.0 | 0.9 / 1.0 |
| dense MiniLM | 1.0 / 1.0 | 0.5 / 0.667 | 0.8 / 1.0 |
| hybrid: BM25 + dense, RRF k=60 | 1.0 / 1.0 | 0.778 / 1.0 | 0.9 / 1.0 |
