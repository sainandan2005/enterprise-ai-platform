# Evaluation

The platform measures retrieval, answer quality, abstention, and agent decisions.
Every run stores the full model stack and a config fingerprint, so a score can
be attributed to the embedding model, reranker, generation LLM, and judge that
produced it (FR-038..FR-040).

The committed **57-question / 8-document** suite below is the reproducible gate.
An additional **expanded suite** (129 questions / 24 documents, plus retrieval
ablations and a 60-question routing pilot) is kept separate and does not replace
the baseline: see [Expanded evaluation suite](./expanded_benchmark.md).
The distractor-hardened next iteration is documented in
[Expanded-v2](./expanded_benchmark_v2.md) (52 documents / 68 chunks / 165
questions).

## What is model-agnostic, and what is not

There is no single model-agnostic end-to-end score:

| Layer | Depends on | Reported as |
|---|---|---|
| Document retrieval | embedding model, reranker, chunking | `precision_at_K`, `recall_at_K`, `hit_at_1`, `hit_at_3`, `mrr`, `ndcg_at_K` |
| Chunk retrieval | same stack, finer grain | `chunk_precision_at_K`, `chunk_recall_at_K`, `chunk_mrr`, `chunk_ndcg_at_K` |
| Answer quality | generation LLM | `answer_correctness`, `claim_faithfulness`, `groundedness`, `citation_coverage` |
| Abstention | generation LLM | `refusal_correctness`, `false_refusal_rate` |
| Agent decisions | planner/classifier | `tool_correctness`, `tool_precision`, `tool_f1`, `exact_plan_match` |
| Operations | the stack itself | `latency_ms`, `retrieval_latency_ms_mean/p95`, `generation_latency_ms_mean`, `token_cost`, `llm_calls`, `token_cost_run_total` |

The **dataset and scoring code** are model-agnostic: the same questions, gold
labels, and formulas apply to every stack. A **model sweep** is a separate run
with a different `config_fingerprint`; it is never compared to a baseline recorded on
another provider/model stack as if it were the same configuration. Every snapshot
records the generation model and base URL (plus embedding/reranker settings and the
optional judge model), so changing the endpoint or model changes the fingerprint.

## Populations

Unanswerable questions have no gold retrieval set. They are excluded from
retrieval and answer aggregates and scored only on abstention:

- answerable questions → retrieval + answer metrics
- unanswerable questions → `refusal_correctness`
- answerable questions that are refused → `false_refusal_rate`

This removes the structural zeros that made the old overall averages
uninterpretable. `retrieval_questions`, `answerable_questions`, and
`unanswerable_questions` are stored so a run that silently evaluated nothing
cannot pass the gate.

## Retrieval metrics

Document-level metrics are computed against `expected_document_ids`; retrieved
documents are deduplicated before scoring.

Chunk-level metrics use `expected.gold_quotes`. A retrieved chunk is relevant
when it contains a gold quote, and chunk recall is the share of gold quotes
covered by at least one retrieved chunk. Quotes are matched after lowercasing
and collapsing whitespace, so line wraps do not matter. This avoids depending on
chunk IDs, which are generated with `uuid4()` at ingestion time.

nDCG is graded per gold quote: a quote earns credit only once, at the rank of
the first chunk that covers it, and the ideal ranking finds every gold quote in
the first chunk. Finding one quote in several chunks therefore cannot push the
score above 1.0.

| Metric | Informal formula |
|---|---|
| Precision@K | relevant retrieved in top K / K |
| Recall@K (documents) | relevant documents retrieved / gold documents |
| Recall@K (chunks) | gold quotes present in top K chunks / gold quotes |
| Hit@K | 1 when a relevant document is in the top K, else 0 (averaged over questions) |
| MRR | mean of 1/rank(first relevant hit) |
| nDCG@K | graded DCG@K / ideal DCG, one credit per gold quote at the rank of its first covering chunk |

## Answer and abstention metrics (deterministic)

| Metric | What it measures |
|---|---|
| `answer_correctness` | share of structured `required_facts` stated in the answer |
| `claim_faithfulness` | share of answer claims supported by the exact sources the model saw |
| `answer_relevancy` | content-word overlap between question and answer |
| `groundedness` | share of answers with at least one citation that resolves to a source the model saw |
| `citation_coverage` | share of required facts present in the cited sources (aligned to the selected/renumbered context) |
| `citation_precision` | share of cited sources that contain a fact the answer actually asserts |
| `citation_recall` | share of asserted facts that appear in some cited source |
| `potential_hallucination_rate` | answers asserting a required fact absent from all retrieved context |
| `refusal_correctness` | unanswerable questions correctly declined (paraphrase-aware refusal patterns, not exact phrases) |
| `false_refusal_rate` | answerable questions incorrectly declined |

Numeric facts are matched with digit boundaries: `"5"` does **not** match `"25"`
or `"2025"`. Facts may list several acceptable phrasings via `any_of`.

Text is normalized before matching (lowercase, Unicode NFKC, dash variants
unified, whitespace collapsed, no space before `%`), so typography does not
decide a score: `"4%"` matches `"4 %"`, and `"full-time"` matches `"full‑time"`.

Citation markers are accepted in the forms the generator actually emits —
`[Source 1]`, `【Source 1】`, and variants with narrow no-break spaces — and a
citation only counts as valid when its index falls within the retrieved chunks.
Refusal detection uses the phrasings the model really produces (for example
"the provided evidence does not contain …", "not documented", "cannot
confirm"); an empty answer counts as a refusal.

`citation_precision` and `citation_recall` answer a question `groundedness` and
`citation_coverage` cannot: does the cited source support what the answer says?
An answer that cites a real but irrelevant source scored `groundedness` 1.0 and
`citation_coverage` 0 (or vice versa) under the old checks. Both are `None` for
an answer that asserts no gold fact, so a correct refusal is not scored as a
citation failure.

The optional LLM judge is reported as `judge_faithfulness` and **never replaces**
the deterministic score. The merge gate uses deterministic checks only.

`token_cost` is the run's prompt + completion tokens for **answer generation**,
taken from the provider's `usage` block. It is reported only when every
generation reported usage; a provider that stays silent yields no `token_cost`
rather than an estimate.

`token_cost` is **not the token spend of a run**. A run also classifies every question
in its trajectory phase, so its real total is well above the ~39 k that answers
alone cost: the recorded baseline spends **57 896 tokens over 114 calls per run**
(1 016 per question), roughly a quarter of it in the trajectory phase. Budget repeats from
`token_cost_run_total` (`llm_calls` calls, `token_cost_run_total_per_question` per
question), which sums every completion the process made during the run, including the
planner's own client. These are provider-independent token counts: convert them to
currency or compare them with your provider's limits using your own rates and plan; no
quota, tier, or pricing assumption is baked into the harness. Both totals are
all-or-nothing: one call that hides its usage drops them, so a run is never costed low
by accident. Baseline figures are per-run means, so a `--repeats 2` recording reports
the cost of one run, not of the pair.

## Dataset

`backend/app/evaluation/datasets/retrieval_benchmark.json` — 57 hand-checked
questions over 8 seeded documents.

```json
{
  "id": "q-leave-policy",
  "stratum": "single_fact",
  "question": "How many annual leave days does each employee receive?",
  "answerable": true,
  "expected_document_ids": ["seed-hr-handbook"],
  "expected": {
    "gold_quotes": ["Every full-time employee receives 20 annual leave days per calendar year"],
    "required_facts": [{"id": "leave-days", "any_of": ["20 annual leave days", "20 days per calendar year"]}],
    "tools": ["enterprise_rag"]
  }
}
```

Unanswerable entries set `"answerable": false`, empty gold lists, and
`"expect_refusal": true`.

The seeded corpus covers HR, finance, engineering, IT, security, travel,
support, and data retention.

## Running

```bash
# Trigger a run (Administrator or Engineering)
curl -X POST http://localhost:8000/api/v1/evaluation/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"hybrid-vs-vector","config_overrides":{"retrieval_strategy":"hybrid"}}'

# Inspect
curl http://localhost:8000/api/v1/evaluation/results -H "Authorization: Bearer $TOKEN"
curl http://localhost:8000/api/v1/evaluation/benchmarks -H "Authorization: Bearer $TOKEN"
```

Each run persists: name, full model/config snapshot, config fingerprint, dataset
hash, metrics, per-question details, and latency.

A live run needs the full stack, a configured LLM provider (`LLM_BASE_URL`,
`LLM_API_KEY`, and `LLM_MODEL`), and the benchmark's eight `seed-*`
documents indexed in Qdrant. `python -m app.seed` now indexes those sample documents
when Qdrant and the embedding service are reachable, and Compose waits for both model
services to be healthy before starting the backend, so the normal `docker compose up
-d` path prepares the expected corpus (idempotent; re-run the seeder if indexing was
skipped). See
[Limitations § Seeding and demo data](../limitations.md#seeding-and-demo-data).

> **Baseline provenance:** `backend/tests/evaluation/baseline.json` was re-recorded on
> 2026-12-17 with `--repeats 2` on the configured stack, after the unit-bearing
> fact-boundary, context-alignment, optional-judge, and provider-neutral config
> changes. Its config snapshot records the generation model, endpoint, dataset hash,
> and config fingerprint, so a run on a different endpoint, model, dataset, or
> retrieval configuration is expected to be refused as an incompatibility. Re-record
> it on your configured stack (`python scripts/eval_gate.py --update-baseline` after a
> `--repeats` run) after any such change. The deterministic CI replay still verifies
> the gate wiring against the committed payload.

## Gate

```bash
cd backend
python scripts/eval_gate.py                  # compare only
python scripts/eval_gate.py --update-baseline  # accept current run (your configured stack)
python scripts/eval_gate.py --repeats 3      # run three times, gate the average
python scripts/eval_gate.py --metrics-file run.json  # gate a recorded payload
python scripts/eval_gate.py --metrics-file a.json --metrics-file b.json  # average records
```

`--metrics-file` replays a payload shaped like the baseline (`metrics` plus
`dataset_hash` and `config_fingerprint`), so the gate itself is exercised in CI
without Postgres, Qdrant, or a model. It never writes the baseline.

**CI runs the replay, not the benchmark.** The Eval Quality Gate workflow runs five
deterministic test modules and then
`python scripts/eval_gate.py --metrics-file tests/evaluation/baseline.json --check-only`.
It does not call an LLM, does not retrieve from Qdrant, and does not gate on live
metrics. A live gate is a manual run from `backend/` against a running, seeded stack
(`python scripts/eval_gate.py`, optionally `--repeats N`); the commented-out
`live-benchmark` job in the workflow is not active.

### Repeat and average

Answer and tool metrics move by up to ~0.05 between identical runs on a fixed
provider/model stack — wider than their tolerances, so a single run can fail the gate on noise
or hide a regression inside the same swing. `--repeats N` executes the benchmark
N times and gates the mean of the numeric metrics; passing `--metrics-file`
more than once averages recorded runs the same way. Runs whose population
counts, dataset hash, or config fingerprint differ are refused rather than
averaged, because they did not score the same questions.

Gated metrics are the ones stable enough to separate signal from noise:
retrieval (including `hit_at_1`/`hit_at_3`), answer correctness, faithfulness,
citation coverage, abstention, and tool correctness. `citation_precision`,
`citation_recall`, `exact_plan_match`, latency, `token_cost`, and
`token_cost_run_total` are recorded in the baseline and printed, but
deliberately not gated.


The gate fails when:

- a gated metric is missing from either side,
- a metric drops beyond its own tolerance,
- a higher-is-worse metric rises beyond its tolerance,
- an absolute safety floor is missed,
- any required population is empty,
- the dataset hash or config fingerprint no longer matches the baseline,
- the metrics payload reports a different `schema_version` than the gate
  expects, or the baseline was recorded under another one.

The baseline is only written with `--update-baseline`. It lives in
`backend/tests/evaluation/baseline.json` and must be regenerated on your configured
reference stack after a dataset, endpoint, or model change.

The committed baseline is a `--repeats 2` recording made on 2026-12-17. Averaging two
runs halves the variance of a single run, which otherwise puts the baseline inside its
own noise band; the repeat count is not tied to any provider quota. On your own stack,
choose `--repeats` from measured variance and your token budget (see the token-spend
note above).
