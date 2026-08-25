# Evaluation

The platform measures retrieval **and** answer quality. Every run stores its full
config snapshot so strategies are comparable over time (FR-038..FR-040).

## Retrieval metrics

| Metric | Formula (informal) |
|--------|--------------------|
| **Recall@K** | \|relevant ∩ retrieved[:K]\| / \|relevant\| |
| **Precision@K** | \|relevant ∩ retrieved[:K]\| / K |
| **MRR** | mean over queries of 1/rank(first relevant hit) |
| **nDCG@K** | DCG@K / IDCG@K (graded relevance) |

Computed against `expected_document_ids` in the dataset. Retrieved IDs are
deduplicated per document before scoring.

## Answer-quality metrics (deterministic, no LLM judge)

| Metric | What it measures |
|--------|------------------|
| **Groundedness** | answer contains ≥1 `[Source N]` citation |
| **Citation coverage** | fraction of `expected_answer_contains` tokens present in retrieved context |
| **Hallucination flag** | answer claims an expected fragment that appears in *no* retrieved chunk |

## Dataset

`backend/app/evaluation/datasets/retrieval_benchmark.json` — 8 hand-checked
enterprise questions, each with `expected_document_ids` and `expected_answer_contains`.

## Running

```bash
# Trigger a run
curl -X POST http://localhost:8000/api/v1/evaluation/run \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"name":"hybrid-vs-vector","config_overrides":{"retrieval_strategy":"hybrid"}}'

# Inspect
curl http://localhost:8000/api/v1/evaluation/results -H "Authorization: Bearer $TOKEN"
curl http://localhost:8000/api/v1/evaluation/benchmarks -H "Authorization: Bearer $TOKEN"
```

Each run persists: name, config snapshot, metrics, per-question details, latency.

## Comparing strategies

Use `config_overrides` to sweep `retrieval_strategy`, `top_k`, hybrid weights, etc.
The `evaluation_runs` table lets you compare `precision_at_5`, `recall_at_5`, `mrr`,
`ndcg_at_5`, `groundedness`, `citation_coverage`, and hallucination rate across runs.
