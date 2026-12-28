"""Evaluation framework (FR-038..FR-040; SAD sections 36-37).

Executes the benchmark dataset against the retrieval pipeline and computes
document- and chunk-level retrieval metrics plus deterministic answer,
abstention, and (via the gate) trajectory metrics.

Populations are scored separately so structural zeros cannot hide inside an
average:

* answerable questions -> retrieval, answer correctness, grounding
* unanswerable questions -> abstention only

Every run records the full model stack (embedding, reranker, generation, judge)
and a fingerprint of that stack, so a result can be attributed to the models
that produced it. Model sweeps are separate runs; the production stack is the
one the gate pins.
"""
import hashlib
import json
import time
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.evaluation.answer_metrics import answer_relevancy, claim_faithfulness, refusal_detected
from app.evaluation.metrics import (
    SCHEMA_VERSION,
    abstention_outcome,
    add_usage_metrics,
    chunk_retrieval,
    citation_quality,
    citation_report,
    dedupe,
    document_retrieval,
    fact_present,
    hit_at_k,
    ndcg_at_k,
    percentile,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
    required_fact_coverage,
)
from app.models.orm import EvaluationRun
from app.models.schemas import UserProfile
from app.observability import get_logger
from app.retrieval import RetrievalPipeline
from app.tools.llm import LLMProvider, usage_delta, usage_meter

logger = get_logger()

DATASET_PATH = Path(__file__).resolve().parent / "datasets" / "retrieval_benchmark.json"
DATASET_VERSION = 2
ADMIN = UserProfile(
    id="eval", email="eval@local", full_name="Evaluator",
    role="Administrator", department="Engineering", country="US",
)

# Kept as module-level aliases: existing callers/tests import these from here.
_precision_at_k = precision_at_k
_recall_at_k = recall_at_k
_reciprocal_rank = reciprocal_rank
_ndcg = ndcg_at_k


def load_dataset(path: Path | None = None) -> list[dict]:
    dataset_path = path or DATASET_PATH
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    if not isinstance(dataset, list) or not dataset:
        raise ValueError("evaluation dataset must be a non-empty JSON array")
    return dataset


def dataset_hash(path: Path | None = None) -> str:
    """SHA-256 of the dataset with line endings normalized to LF.

    Hashing raw checkout bytes made the recorded hash platform-dependent (CRLF
    on Windows, LF on Linux), so a baseline recorded on one OS failed its
    consistency check on the other. Normalize before hashing so the same
    dataset always produces the same fingerprint.
    """
    raw = (path or DATASET_PATH).read_bytes()
    canonical = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(canonical).hexdigest()


def expected_of(entry: dict) -> dict:
    """Normalise v1 flat entries and v2 nested `expected` blocks."""
    expected = entry.get("expected") or {}
    return {
        "gold_quotes": list(expected.get("gold_quotes", [])),
        "required_facts": list(expected.get("required_facts", [])),
        "tools": list(expected.get("tools", [])),
    }


def is_answerable(entry: dict) -> bool:
    if "answerable" in entry:
        return bool(entry["answerable"])
    return bool(entry.get("expected_document_ids"))


def _fingerprint(config: dict) -> str:
    payload = {key: value for key, value in config.items() if key != "suite"}
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _avg(values: list[float | None]) -> float:
    present = [v for v in values if v is not None]
    return round(sum(present) / len(present), 4) if present else 0.0


class EvaluationService:
    """Runs benchmarks and stores reproducible reports.

    Retrieval is scored twice: document-level (legacy FR-039 metrics) and
    chunk-level against verbatim gold quotes. Answer scoring is deterministic;
    the optional LLM judge is reported alongside, never substituted for, the
    deterministic faithfulness score.
    """

    def __init__(
        self,
        retrieval: RetrievalPipeline,
        llm: LLMProvider | None = None,
        judge_llm: LLMProvider | None = None,
        dataset_path: Path | None = None,
        dataset_version: int | None = None,
    ):
        self._retrieval = retrieval
        self._llm = llm
        self._judge_llm = judge_llm
        self._dataset_path = dataset_path or DATASET_PATH
        self._dataset_version = dataset_version or DATASET_VERSION

    async def run(self, db: AsyncSession, name: str = "benchmark", k: int = 8,
                  config_overrides: dict | None = None) -> EvaluationRun:
        from app.rag.context_engineering import ContextEngineer
        from app.rag.prompt_builder import build_prompt

        settings = get_settings()
        config_overrides = config_overrides or {}
        # Keep the default call shape when evaluating the built-in dataset: tests
        # and the gate monkeypatch ``load_dataset`` with a zero-argument fake.
        dataset = (load_dataset() if self._dataset_path == DATASET_PATH
                   else load_dataset(self._dataset_path))

        strategy = config_overrides.get("retrieval_strategy", settings.retrieval_strategy)
        started = time.perf_counter()
        details: list[dict] = []
        prompt_tokens = 0
        completion_tokens = 0
        usage_complete = bool(self._llm)
        # Every completion this run makes, not just its answers: see
        # add_usage_metrics for why the difference matters.
        usage_before = usage_meter.snapshot()

        for entry in dataset:
            question = entry["question"]
            expected = expected_of(entry)
            gold_docs = list(entry.get("expected_document_ids", []))
            answerable = is_answerable(entry)

            retrieval_started = time.perf_counter()
            result = await self._retrieval.retrieve(question, ADMIN, strategy=strategy, top_k=k)
            retrieval_ms = (time.perf_counter() - retrieval_started) * 1000
            chunks = [(c.metadata.chunk_id, c.text) for c in result.chunks]
            retrieved_docs = dedupe(c.metadata.document_id for c in result.chunks)

            doc_scores = document_retrieval(retrieved_docs, gold_docs, k)
            chunk_scores = chunk_retrieval(chunks, expected["gold_quotes"], k)

            context_block = ContextEngineer().build(result.chunks)
            # The generator only sees the sources ContextEngineer selected and
            # renumbered [Source 1..N]. Score answers, citations, faithfulness
            # and hallucination against exactly those texts, not raw retrieval:
            # near-duplicates are dropped and the token budget can trim sources.
            sources = list(context_block["sources"])
            sources_text = "\n".join(text for _, text in sources)
            answer = ""
            answer_error: str | None = None
            generation_ms: float | None = None
            if self._llm and sources_text:
                system, user_prompt = build_prompt(question, context_block["context"], [])
                generation_started = time.perf_counter()
                try:
                    answer = await self._llm.complete(system, user_prompt, temperature=0.0)
                    generation_ms = (time.perf_counter() - generation_started) * 1000
                    usage = getattr(self._llm, "last_usage", None)
                    if usage:
                        prompt_tokens += usage.get("prompt_tokens", 0)
                        completion_tokens += usage.get("completion_tokens", 0)
                    else:
                        # A provider that reports no usage must not be costed by
                        # guesswork; drop token_cost rather than undercount it.
                        usage_complete = False
                except Exception as exc:  # noqa: BLE001 - recorded, not hidden
                    # Keep the provider's reason: a bare type name cannot tell a
                    # throttled call from a rejected payload.
                    answer_error = f"{type(exc).__name__}: {exc}"[:500]
                    logger.warning(
                        "answer generation failed",
                        extra={"extra": {"question_id": entry.get("id"),
                                         "error": answer_error}},
                    )

            fact_score, covered_facts, missing_facts = required_fact_coverage(
                answer, expected["required_facts"],
            )
            citations = citation_report(answer, len(sources))
            # Evidence of a real answer outranks refusal phrasing: a partial
            # answer that declines one sub-question is not a refusal.
            refused = refusal_detected(answer, facts_covered=len(covered_facts))
            outcome = abstention_outcome(answerable, refused)
            cited_chunks = [
                sources[index - 1][1]
                for index in citations.indices
                if 1 <= index <= len(sources)
            ]
            cited_text = " ".join(cited_chunks)
            citation_support, _, _ = (
                required_fact_coverage(cited_text, expected["required_facts"])
                if expected["required_facts"] else (0.0, [], [])
            )
            cites = citation_quality(answer, cited_chunks, expected["required_facts"])

            asserted = [f for f in expected["required_facts"]
                        if fact_present(f.get("any_of", []), answer)]
            unbacked = [f for f in asserted
                        if not fact_present(f.get("any_of", []), sources_text)]
            hallucination_flag = bool(unbacked)

            faithfulness, claims_supported, claims_total = claim_faithfulness(answer, sources_text)
            judge_faithfulness = None
            judge_supported = None
            judge_total = None
            judge_error = None
            judge_llm = self._judge_llm or self._llm
            if settings.eval_judge_enabled and judge_llm and answer and sources_text:
                from app.evaluation.judge import judge_faithfulness as run_judge

                try:
                    judge_faithfulness, judge_supported, judge_total = await run_judge(
                        judge_llm, question, answer, sources_text,
                    )
                except Exception as exc:  # noqa: BLE001 - advisory only
                    # A judge failure is missing evidence, not a zero score:
                    # keep the deterministic metrics and record the reason.
                    judge_faithfulness = None
                    judge_error = f"{type(exc).__name__}: {exc}"[:500]
                    logger.warning("judge scoring failed",
                                   extra={"extra": {"error": judge_error}})

            details.append({
                "id": entry.get("id"),
                "question": question,
                "stratum": entry.get("stratum", "single_fact"),
                "answerable": answerable,
                "retrieved": retrieved_docs,
                "retrieved_chunks": [chunk_id for chunk_id, _ in chunks],
                "context_chunks": [chunk_id for chunk_id, _ in sources],
                "relevant": sorted(gold_docs),
                "quotes_total": chunk_scores.quotes_total,
                "quotes_covered": chunk_scores.quotes_covered,
                "precision_at_k": doc_scores["precision"],
                "recall_at_k": doc_scores["recall"],
                "hit_at_1": hit_at_k(retrieved_docs, set(gold_docs), 1),
                "hit_at_3": hit_at_k(retrieved_docs, set(gold_docs), 3),
                "reciprocal_rank": doc_scores["mrr"],
                "ndcg": doc_scores["ndcg"],
                "chunk_precision_at_k": chunk_scores.precision,
                "chunk_recall_at_k": chunk_scores.recall,
                "chunk_reciprocal_rank": chunk_scores.mrr,
                "chunk_ndcg": chunk_scores.ndcg,
                "answer": answer,
                "answer_error": answer_error,
                "answer_correctness": fact_score if expected["required_facts"] else None,
                "facts_covered": covered_facts,
                "facts_missing": missing_facts,
                "claim_faithfulness": faithfulness,
                "claims_supported": claims_supported,
                "claims_total": claims_total,
                "judge_faithfulness": judge_faithfulness,
                "judge_supported": judge_supported,
                "judge_total": judge_total,
                "judge_error": judge_error,
                "answer_relevancy": answer_relevancy(question, answer),
                "citations_total": citations.total,
                "citations_valid": citations.valid,
                "citations_invalid": citations.invalid,
                "citation_precision": cites.precision,
                "citation_recall": cites.recall,
                "groundedness": 1.0 if citations.grounded else 0.0,
                "citation_coverage": citation_support,
                "potential_hallucination": hallucination_flag,
                "refusal_detected": refused,
                "abstention_outcome": outcome,
                "retrieval_latency_ms": round(retrieval_ms, 1),
                "generation_latency_ms": (
                    round(generation_ms, 1) if generation_ms is not None else None
                ),
            })

        answerable_rows = [d for d in details if d["answerable"]]
        unanswerable_rows = [d for d in details if not d["answerable"]]

        retrieval_latencies = [d["retrieval_latency_ms"] for d in details]
        generation_latencies = [d["generation_latency_ms"] for d in details
                                if d["generation_latency_ms"] is not None]

        metrics: dict = {
            "schema_version": SCHEMA_VERSION,
            "dataset_version": self._dataset_version,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            "retrieval_latency_ms_mean": _avg(retrieval_latencies),
            "retrieval_latency_ms_p95": round(percentile(retrieval_latencies, 0.95), 1),
            "generation_latency_ms_mean": _avg(generation_latencies),
            "retrieval_questions": len(answerable_rows),
            "answerable_questions": len(answerable_rows),
            "unanswerable_questions": len(unanswerable_rows),
            "answer_generation_failures": sum(1 for d in details if d["answer_error"]),
            # Document-level retrieval (answerable questions only).
            f"precision_at_{k}": _avg([d["precision_at_k"] for d in answerable_rows]),
            f"recall_at_{k}": _avg([d["recall_at_k"] for d in answerable_rows]),
            "mrr": _avg([d["reciprocal_rank"] for d in answerable_rows]),
            f"ndcg_at_{k}": _avg([d["ndcg"] for d in answerable_rows]),
            "hit_at_1": _avg([d["hit_at_1"] for d in answerable_rows]),
            "hit_at_3": _avg([d["hit_at_3"] for d in answerable_rows]),
            # Chunk-level retrieval against verbatim gold quotes.
            f"chunk_precision_at_{k}": _avg([d["chunk_precision_at_k"] for d in answerable_rows]),
            f"chunk_recall_at_{k}": _avg([d["chunk_recall_at_k"] for d in answerable_rows]),
            "chunk_mrr": _avg([d["chunk_reciprocal_rank"] for d in answerable_rows]),
            f"chunk_ndcg_at_{k}": _avg([d["chunk_ndcg"] for d in answerable_rows]),
            # Answer quality (deterministic).
            "answer_correctness": _avg([d["answer_correctness"] for d in answerable_rows]),
            "claim_faithfulness": _avg([d["claim_faithfulness"] for d in answerable_rows]),
            "answer_relevancy": _avg([d["answer_relevancy"] for d in answerable_rows]),
            "groundedness": _avg([d["groundedness"] for d in answerable_rows]),
            "citation_coverage": _avg([d["citation_coverage"] for d in answerable_rows]),
            "citation_precision": _avg([d["citation_precision"] for d in answerable_rows]),
            "citation_recall": _avg([d["citation_recall"] for d in answerable_rows]),
            "potential_hallucination_rate": round(
                sum(1 for d in answerable_rows if d["potential_hallucination"])
                / max(1, len(answerable_rows)), 4,
            ),
        }

        if usage_complete and (prompt_tokens or completion_tokens):
            # Real provider usage, not an estimate: a fabricated token count is
            # worse than no token count.
            metrics["token_cost"] = prompt_tokens + completion_tokens
            metrics["token_cost_per_question"] = round(
                (prompt_tokens + completion_tokens) / max(1, len(details)), 1,
            )
        add_usage_metrics(
            metrics, usage_delta(usage_before, usage_meter.snapshot()), len(details)
        )

        judge_scores = [d["judge_faithfulness"] for d in answerable_rows
                        if d["judge_faithfulness"] is not None]
        if judge_scores:
            metrics["judge_faithfulness"] = _avg(judge_scores)

        if unanswerable_rows:
            metrics["refusal_correctness"] = round(
                sum(1 for d in unanswerable_rows
                    if d["abstention_outcome"] == "correct_refusal")
                / len(unanswerable_rows), 4,
            )
        if answerable_rows:
            metrics["false_refusal_rate"] = round(
                sum(1 for d in answerable_rows
                    if d["abstention_outcome"] == "false_refusal")
                / len(answerable_rows), 4,
            )

        metrics["per_stratum"] = self._per_stratum(details, k)

        config_snapshot = {
            "suite": name,
            "dataset_version": self._dataset_version,
            "dataset_hash": (dataset_hash() if self._dataset_path == DATASET_PATH
                             else dataset_hash(self._dataset_path)),
            "retrieval_strategy": strategy,
            "chunking_strategy": settings.chunking_strategy,
            "chunk_size": settings.chunk_size,
            "chunk_overlap": settings.chunk_overlap,
            "retrieval_top_n": settings.retrieval_top_n,
            "top_k": k,
            # The model stack a result belongs to. Model sweeps are separate
            # runs and are never compared to a pinned-stack baseline blindly.
            "embedding_model": settings.embedding_model_name,
            "embedding_dimension": settings.embedding_dimension,
            "reranker_enabled": settings.reranker_enabled,
            "reranker_model": settings.reranker_model_name if settings.reranker_enabled else None,
            "generation_model": settings.llm_model,
            "generation_base_url": settings.llm_base_url.rstrip("/"),
            "generation_temperature": 0.0,
            "judge_enabled": settings.eval_judge_enabled,
            "judge_model": (
                settings.eval_judge_model or settings.llm_model
                if settings.eval_judge_enabled else None
            ),
            "query_enhancement": {
                "rewrite": settings.query_rewrite_enabled,
                "expansion": settings.query_expansion_enabled,
                "multi_query": settings.multi_query_enabled,
                "hyde": settings.hyde_enabled,
            },
            **config_overrides,
        }
        config_snapshot["config_fingerprint"] = _fingerprint(config_snapshot)

        run = EvaluationRun(
            name=name, config=config_snapshot, metrics=metrics, details=details,
            latency_ms=round(time.perf_counter() - started, 2),
        )
        db.add(run)
        await db.commit()
        logger.info("evaluation completed",
                    extra={"extra": {"run": run.id, "metrics": {
                        key: value for key, value in metrics.items()
                        if not isinstance(value, dict)
                    }}})
        return run

    @staticmethod
    def _per_stratum(details: list[dict], k: int) -> dict:
        strata: dict[str, list[dict]] = {}
        for detail in details:
            strata.setdefault(detail["stratum"], []).append(detail)

        result: dict[str, dict] = {}
        for stratum, rows in sorted(strata.items()):
            answerable = [row for row in rows if row["answerable"]]
            entry: dict = {"n": len(rows), "answerable": len(answerable)}
            if answerable:
                entry[f"precision_at_{k}"] = _avg([r["precision_at_k"] for r in answerable])
                entry[f"recall_at_{k}"] = _avg([r["recall_at_k"] for r in answerable])
                entry[f"chunk_recall_at_{k}"] = _avg(
                    [r["chunk_recall_at_k"] for r in answerable]
                )
                entry["answer_correctness"] = _avg(
                    [r["answer_correctness"] for r in answerable]
                )
                entry["claim_faithfulness"] = _avg(
                    [r["claim_faithfulness"] for r in answerable]
                )
            if stratum == "unanswerable":
                entry["refusal_correctness"] = round(
                    sum(1 for r in rows if r["abstention_outcome"] == "correct_refusal")
                    / len(rows), 4,
                )
            result[stratum] = entry
        return result
