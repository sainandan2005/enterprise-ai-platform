# Expanded evaluation suite (`expanded-v1`)

This is a **separate, larger evaluation** for the paper and for reviewers who want
more than the original 8-document / 57-question case study. It does **not** modify
or replace the committed baseline or its gate. The original suite remains the
reproducible gate; the expanded suite is an additional artifact.

## Corpus

**24 documents / 43 chunks** (at the current chunker):

- the default 8 seed documents (already in the normal stack)
- the two relationship-rich graph demo documents (`org_directory.md`,
  `project_portfolio.md`)
- 14 new topic documents under
  `backend/app/evaluation/expanded_corpus/` (cloud cost, data classification,
  incident response, vendor onboarding, accessibility, API lifecycle, release
  management, onboarding, learning & development, corporate cards, cloud security,
  customer support, facilities access, responsible AI)

`backend/tests/evaluation/expanded_corpus_manifest.json` records all 24 document
IDs, titles, roles, levels, source file, SHA-256 per document, and a combined
`corpus_sha256`. The 14 new documents have distinct topics and explicit facts so
retrieval is less trivially concentrated than in the original 8-document corpus.

Seed the 16 additional documents (the 14 new ones + the 2 demo docs) with:

```powershell
cd backend
.venv\Scripts\python.exe scripts\seed_expanded_corpus.py
```

The script forces graph extraction off; this is a RAG corpus experiment. The
normal stack must already contain the 8 default seed documents. To return to the
default corpus afterward, delete the 16 expanded docs through the document API.

## Questions

`backend/app/evaluation/datasets/expanded_benchmark.json` contains **129
questions** (dataset version 3):

| Stratum | Count |
|---|---:|
| single_fact | 64 |
| multi_hop | 26 |
| comparative | 23 |
| unanswerable | 16 |
| **total** | **129** |

- The original **57** entries are copied unchanged from the committed baseline
  (49 answerable, 8 unanswerable) for continuity.
- **72 new entries**: 64 answerable questions (4 per added document: 2 single-fact,
  1 multi-hop, 1 comparative) plus 8 new unanswerable questions.
- Every new answerable entry names its gold document, 1–3 verbatim gold quotes, and
  required facts with accepted variants. Every new unanswerable entry has no gold
  document/quote/facts and expects refusal.
- Tool labels for this suite are `enterprise_rag` only (RAG-focused suite). It does
  **not** measure SQL/graph routing; the paper-side routing pilot is separate.

### Label integrity

`backend/scripts/validate_expanded_benchmark.py` checks:

- 129 unique question IDs, 24 unique document IDs, all gold document references exist;
- the **64 new answerable labels** are strictly checked: every gold quote is a
  verbatim substring (whitespace-normalized) of the named document, every required
  fact has at least one variant present in that document, and every unanswerable
  entry has empty retrieval/fact labels;
- the 57 original entries are kept frozen and are checked only for document IDs /
  structure, not retroactively re-tightened.

The new labels were written by the same author as the original corpus. **No
independent human second annotator has completed a blind pass yet.** Programmatic
integrity is not a substitute for independent annotation; a peer/advisor spot-check
of a random sample (for example 20 questions) is an explicit follow-up. This remains
a limitation in the paper.

## Run

```powershell
cd backend
.venv\Scripts\python.exe scripts\validate_expanded_benchmark.py
.venv\Scripts\python.exe scripts\eval_expanded.py --repeats 2

# Retrieval-only ablation (paper-side script, no LLM generation):
# From the workspace root:
enterprise-ai-platform/backend/.venv/Scripts/python.exe `
  enterprise-ai-platform-paper/experiments/expanded_retrieval_ablation.py
```

The ablation script lives in the separate paper repository at
`experiments/expanded_retrieval_ablation.py` and uses the live retrieval stack
(Qdrant + embedding + reranker) without calling an LLM. The answered suite uses the
same `EvaluationService`, with the expanded dataset path/version passed explicitly;
the default `load_dataset()` / baseline gate are unchanged.

## Results

Two full passes of the 129-question suite were run on 2026-12-26 with the configured
stack (`deepseek/deepseek-v4.1-flash-1214-free`, hybrid retrieval, reranker on). The
numbers below are the two-pass mean; both pass metric blocks are retained in
`backend/tests/evaluation/expanded_benchmark_results.json` (the second pass is also
in `expanded_benchmark_results_pass2.json`).

| Metric | Value |
|---|---:|
| Answer correctness | 0.9801 |
| Claim faithfulness (deterministic) | 0.8909 |
| Groundedness | 1.0000 |
| Citation coverage | 1.0000 |
| Citation precision | 0.8986 |
| Refusal correctness | 1.0000 |
| Recall@8 (documents) | 1.0000 |
| Chunk recall@8 | 1.0000 |
| MRR (documents) | 0.9845 |
| nDCG@8 (documents) | 0.9886 |
| Hit@1 (documents) | 0.9690 |
| Answer generation failures | 0 / 129 |

Per stratum (two-pass mean): single-fact n=64 (answer correctness 0.9844, claim
faithfulness 0.9345); multi-hop n=26 (0.9711, 0.8834); comparative n=23 (0.9783,
0.7784); unanswerable n=16 (refusal correctness 1.0000).

**What this says:** the suite is larger and includes harder multi-hop/comparative
questions, and answer correctness is high while claim faithfulness (0.8909) is
measurably below 1.0. Document/chunk Recall@8 is still saturated at 1.0, so this
corpus does **not** yet stress retrieval recall; MRR/nDCG and the answer metrics are
the more informative signals. That remaining saturation is a limitation, not a
reason to quote 100% retrieval as a general result.

### Retrieval-only ablation (113 answerable questions)

All four cells use the 129-question dataset's 113 answerable entries, the same
embedding index, query enhancement disabled, and top-$k=8$; no LLM is called.

| Configuration | Doc. MRR | Doc. nDCG@8 | Hit@1 | Chunk recall@8 | Chunk nDCG@8 | Mean latency |
|---|---:|---:|---:|---:|---:|---:|
| Vector, no rerank | 0.9590 | 0.9671 | 0.9292 | 1.0000 | 0.9569 | 331 ms |
| Hybrid, no rerank | 0.9646 | 0.9725 | 0.9381 | 0.9912 | 0.9596 | 603 ms |
| Vector, rerank on | 0.9823 | 0.9869 | 0.9646 | 1.0000 | 0.9787 | 11.88 s |
| Hybrid, rerank on | 0.9823 | 0.9869 | 0.9646 | 1.0000 | 0.9787 | 12.01 s |

All four cells have doc. Recall@8 = 1.000 and Hit@3 = 1.000. This is a single
pass; the rerank-on latencies were measured under endpoint/CPU load on this run
and are not comparable to the original 24-chunk timing. On this expanded corpus
the reranker improves ranking order (MRR 0.959→0.982 for vector and 0.965→0.982
for hybrid) while document recall stays saturated. The 60-question routing
pilot below exercises routing decisions, not retrieval.

**Candidate-depth correction (2026-12-26).** `retrieval_top_n` defaults to 50,
which is larger than the 43-chunk expanded corpus. At `top_n=50` the reranker sees
every chunk, so the rerank-on vector/hybrid equality is partly an artifact: the
first-stage retrieval stage cannot affect the outcome. Rerunning the 113-question
ablation with smaller pools:

| Candidate pool | Vector, no rerank MRR | Hybrid, no rerank MRR | Vector, rerank on MRR | Hybrid, rerank on MRR | Rerank-on mean latency |
|---|---:|---:|---:|---:|---:|
| top_n=50 (default) | 0.9590 | 0.9646 | 0.9823 | 0.9823 | 11.88–12.01 s |
| top_n=10 | 0.9590 | 0.6547 | 0.9823 | 0.9823 | ~3.0 s |
| top_n=8 | 0.9590 | 0.6587 | 0.9823 | 0.9823 | ~4.4 s |

The tighter-pool check does **not** produce a hybrid rerank-on advantage: the
reranker recovers both first-stage lists to the same top-8 ranking, while the
hybrid no-rerank ranking gets worse under very short pools. The honest conclusion
is that this corpus and reranker do not support “hybrid > vector” after reranking;
the default `top_n=50` also could not have measured that because it covers every
chunk. The paper should report the tie and the pool-size caveat, not a hybrid win.

### Cross-document hard subset (24 questions)

`backend/app/evaluation/datasets/expanded_hard_subset.json` is a separate
retrieval-hardening probe: 24 new questions whose gold set contains **two
documents each** (built by combining paired single-document questions). Every
entry retains two gold docs, verbatim quotes, and required facts; the validator
checks all of them. This is the subset to use when reporting Recall@8 headroom,
because the main 129-question suite's 110/113 answerable questions still have a
single gold document.

| Configuration | Doc Recall@8 | Doc MRR | Doc nDCG@8 | Chunk recall@8 |
|---|---:|---:|---:|---:|
| Vector, no rerank (top_n=50) | 0.9792 | 0.9583 | 0.9287 | 0.9861 |
| Hybrid, no rerank (top_n=50) | 0.9792 | 0.9583 | 0.9365 | 0.9861 |
| Vector, rerank on (top_n=50) | 1.0000 | 1.0000 | 0.9967 | 1.0000 |
| Hybrid, rerank on (top_n=50) | 1.0000 | 1.0000 | 0.9967 | 1.0000 |
| Vector, rerank on (top_n=8) | 0.9792 | 1.0000 | 0.9805 | 0.9861 |
| Hybrid, rerank on (top_n=8) | 0.9792 | 1.0000 | 0.9805 | 0.9861 |

So Recall@8 **can** fall below 1.0 under two harder setups: multiple gold
documents per question, or a limited candidate pool (top_n=8). Under the default
`top_n=50` reranker the hard subset still returns to 1.000. Making the default
end-to-end suite non-saturated needs the next corpus revision: >50 chunks (so
top_n=50 is a real filter), more long/near-duplicate distractor docs, and more
cross-document gold sets. This hard subset is retrieval-only; no new answer
generation pass was run on it.

### Expanded routing pilot (60 questions)

The original 30-question pilot was extended with 30 new items (five added to
each of the six categories), giving 60 questions. On the same configured endpoint:

- Category accuracy: **0.9667** (58/60); tool correctness / precision / F1:
  **0.9667 / 0.9667 / 0.9667**; exact plan match: **0.9667**;
  one unnecessary tool and one missing tool (3.3% each)
- By category: all categories 1.000 except `relationship_query` at **0.800**
- Failures: both “Which department does <person> belong to?” questions
  (`graph-erin-department`, `exp-graph-priya-dept`) were classified as
  `structured_data` and planned SQL only, illustrating the same
  department-word / relational-cue confusion as in the original pilot
- Mean routing latency was high (24.1 s/question) on this endpoint run and is
  an endpoint-load observation, not a stable architectural latency claim.

These are routing decisions only (no tools executed); labels are author-authored.

## Limitations

- Authored synthetic corpus; still only 24 docs / 43 chunks and one stack/model.
  Larger than the original but not an independently collected or multi-domain
  benchmark.
- No independent human second annotation yet (see above).
- The expanded result is not gated against a baseline; it is a one-off evaluation
  report and is not directly comparable to the original 57-question baseline
  numbers because both the corpus and the question set differ.
- RAG-only: no SQL/graph/calculator/multi-source questions in this suite.
- The 8 new unanswerable questions were authored by the same author; an independent
  "not present" check may still be desirable.
- 14 new documents are short (most produce one chunk), so the expanded corpus
  tests more documents but not long-document chunking/reranking at scale.

## Files

| Path | Purpose |
|---|---|
| `backend/app/evaluation/expanded_corpus/` | 14 new Markdown documents |
| `backend/app/evaluation/datasets/expanded_benchmark.json` | 129-question expanded dataset (v3) |
| `backend/app/evaluation/datasets/expanded_hard_subset.json` | 24 cross-document questions, two gold docs each |
| `backend/tests/evaluation/expanded_corpus_manifest.json` | 24-document manifest + `corpus_sha256` |
| `backend/scripts/seed_expanded_corpus.py` | Ingest the 16 added documents |
| `backend/scripts/validate_expanded_benchmark.py` | Label/corpus integrity checks |
| `backend/scripts/eval_expanded.py` | Run the expanded answer+retrieval benchmark |
| `backend/tests/unit/test_expanded_benchmark.py` | Dataset/manifest/strata integrity tests |
| paper repo `experiments/expanded_retrieval_ablation.py` | Retrieval-only config ablation |
| paper repo `experiments/expanded_tool_routing.json` | 60-question expanded routing pilot (paper-side) |
| paper repo `results/expanded_retrieval_ablation.json` | Retrieval-only ablation results |
| paper repo `results/expanded_retrieval_ablation_top10.json` / `_top8.json` | Candidate-depth ablations |
| paper repo `results/expanded_hard_ablation.json` / `_top8.json` | Cross-document hard-subset ablations |
| paper repo `results/expanded_tool_routing.json` | Expanded routing pilot results |
