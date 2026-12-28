# Expanded-v2: distractor-hardened evaluation suite

`expanded-v2` is the next corpus iteration after [expanded-v1](./expanded_benchmark.md).
It exists to give the **default** retrieval configuration `top_n=50` real
headroom: expanded-v1 has 43 chunks, fewer than the candidate pool, and
Recall@8 is saturated at 1.000. expanded-v2 has **52 documents / 68 chunks**
and **165 questions**, while keeping the original 57-question baseline and
its gate unchanged.

## What changed

- **28 near-duplicate distractor documents** (`backend/app/evaluation/expanded_corpus_v2/`)
  — two alternate editions of each of the 14 new topic documents. They keep the
  same section structure and wording but change numbers, dates, roles, and
  thresholds (for example 80%→70% and 30→45 days, or Security Office→Risk Office)
  so lexical matching alone is not enough.
- The corpus consists of the 24 expanded-v1 documents plus the 28 distractors:
  **52 documents / 68 chunks**. Distractors are Administrator-readable and
  internal.
- **165 questions** (`backend/app/evaluation/datasets/expanded_benchmark_v2.json`,
  dataset version 4):
  - the 129 expanded-v1 questions, unchanged;
  - the 24 two-document hard-subset questions, unchanged;
  - 12 new three-document questions (`v2-triple-*`), each combining three
    single-fact questions from three distinct documents;
  - 149 answerable + 16 unanswerable.
  - strata: 64 single-fact, 26 multi-hop, 23 comparative, 36 multi-document,
    16 unanswerable.
- `backend/tests/evaluation/expanded_v2_corpus_manifest.json` records the
  52-document manifest and `corpus_sha256`.

This is still an author-written synthetic suite; distractors are generated
variants, not independent documents. It is meant as a stress test, not a new
general benchmark.

## Run

```powershell
cd backend
.venv\Scripts\python.exe scripts\seed_expanded_corpus.py
.venv\Scripts\python.exe scripts\seed_expanded_v2_corpus.py
.venv\Scripts\python.exe scripts\validate_expanded_v2_benchmark.py
.venv\Scripts\python.exe scripts\eval_expanded.py `
  --dataset app\evaluation\datasets\expanded_benchmark_v2.json `
  --manifest tests\evaluation\expanded_v2_corpus_manifest.json `
  --suite expanded-v2 --dataset-version 4 --min-documents 52 `
  --repeats 1
```

For retrieval-only ablations, use the paper-side script with
`--dataset ...\expanded_benchmark_v2.json` and a separate `--out`.

## Results

Retrieval-only ablation over the 149 answerable questions (one pass per
configuration, `top_n=50`, `k=8`; paper repo
`results/expanded_v2_retrieval_ablation.json`):

| Configuration | Doc. Recall@8 | Doc. MRR | Doc. nDCG@8 | Chunk recall@8 | Chunk nDCG@8 | Mean latency |
|---|---:|---:|---:|---:|---:|---:|
| Vector, no rerank | 0.9664 | 0.7301 | 0.7774 | 0.9662 | 0.8249 | 313 ms |
| Hybrid, no rerank | 0.7640 | 0.6152 | 0.6315 | 0.9092 | 0.7715 | 599 ms |
| Vector, rerank on | 0.9888 | 0.7176 | 0.7831 | 0.9970 | 0.8393 | 15.0 s |
| **Hybrid, rerank on (default)** | **0.9866** | **0.7086** | **0.7758** | **0.9970** | **0.8393** | **15.3 s** |

The default hybrid+reranker configuration is now **non-saturated** on
Recall@8 (0.9866, down from 1.0000 in expanded-v1), with 68 chunks (more than
`top_n=50`), 36 multi-document questions, and 28 near-duplicate distractors.
The ranking metrics are much lower than v1 (MRR 0.709, nDCG 0.776), showing
that the corpus is substantially harder. Reranking still improves ordering
over hybrid no-rerank; vector-only with reranking is slightly higher on doc
Recall@8 (0.9888) and MRR (0.7176), so this is not a hybrid win.

An answer-generation pass on v2 completed on 2026-12-27 (one pass, 165 questions).
Its first run had 18 rate-limit failures; all 18 questions were rerun individually
and succeeded, giving **0 answer-generation failures** after merging. The clean
answer metrics are: answer correctness **0.7904**, claim faithfulness **0.8720**,
groundedness **1.0000**, citation precision **0.8534**, refusal correctness
**1.0000**; retrieval Recall@8 0.9866. The retry details are in the v2 results
report (`retry`: 18 retried, 0 still failed). This is still one pass, author-authored,
and has no independent annotation or held-out split.
