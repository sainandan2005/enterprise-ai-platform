"""Evaluation framework (FR-038..FR-040; SAD sections 36-37).

Executes a benchmark dataset against the retrieval pipeline and computes
Recall@K, Precision@K, MRR and nDCG so retrieval changes are validated by
measurement rather than intuition.
"""
import json
import math
import re
import time
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.orm import EvaluationRun
from app.models.schemas import UserProfile
from app.observability import get_logger
from app.retrieval import RetrievalPipeline
from app.tools.llm import LLMProvider

logger = get_logger()

DATASET_PATH = Path(__file__).resolve().parent / "datasets" / "retrieval_benchmark.json"
ADMIN = UserProfile(
    id="eval", email="eval@local", full_name="Evaluator",
    role="Administrator", department="Engineering", country="US",
)


def load_dataset() -> list[dict]:
    return json.loads(DATASET_PATH.read_text(encoding="utf-8"))


def _precision_at_k(retrieved: list[str], relevant: set[str], k: int) -> float:
    if k == 0:
        return 0.0
    hits = sum(1 for doc_id in retrieved[:k] if doc_id in relevant)
    return hits / k


def _recall_at_k(retrieved: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    hits = sum(1 for doc_id in retrieved[:k] if doc_id in relevant)
    return hits / len(relevant)


def _reciprocal_rank(retrieved: list[str], relevant: set[str]) -> float:
    for index, doc_id in enumerate(retrieved, start=1):
        if doc_id in relevant:
            return 1.0 / index
    return 0.0


def _ndcg(retrieved: list[str], relevant: set[str], k: int) -> float:
    dcg = sum(
        (1.0 if doc_id in relevant else 0.0) / math.log2(rank + 1)
        for rank, doc_id in enumerate(retrieved[:k], start=1)
    )
    ideal_hits = min(len(relevant), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return dcg / idcg if idcg else 0.0


class EvaluationService:
    """Runs benchmarks and stores reproducible reports.

    Beyond retrieval metrics, the run also produces an answer for each question
    and scores it on three deterministic checks (no LLM-as-judge per SAD §36):
      - groundedness: does the answer cite at least one retrieved source?
      - citation_completeness: expected fragments present in cited content
      - hallucination_flag: answer contains none of the checkable expected tokens
        while the supporting documents contain them (potential fabrication signal)
    """

    def __init__(self, retrieval: RetrievalPipeline, llm: LLMProvider | None = None):
        self._retrieval = retrieval
        self._llm = llm

    async def run(self, db: AsyncSession, name: str = "benchmark", k: int = 8,
                  config_overrides: dict | None = None) -> EvaluationRun:
        settings = get_settings()
        config_overrides = config_overrides or {}
        dataset = load_dataset()

        strategy = config_overrides.get("retrieval_strategy", settings.retrieval_strategy)
        started = time.perf_counter()
        details: list[dict] = []
        precisions: list[float] = []
        recalls: list[float] = []
        mrrs: list[float] = []
        ndcgs: list[float] = []
        groundedness_scores: list[float] = []
        citation_scores: list[float] = []
        hallucination_flags: list[bool] = []

        for entry in dataset:
            question = entry["question"]
            expected_fragment_set = {s.lower() for s in entry.get("expected_answer_contains", [])}
            relevant = set(entry["expected_document_ids"])

            result = await self._retrieval.retrieve(question, ADMIN, strategy=strategy, top_k=k)
            retrieved_ids = [c.metadata.document_id for c in result.chunks]
            seen: set[str] = set()
            unique_retrieved = []
            for doc_id in retrieved_ids:
                if doc_id not in seen:
                    seen.add(doc_id)
                    unique_retrieved.append(doc_id)
            retrieved_ids = unique_retrieved

            # --- Answer quality checks ------------------------------------------
            chunks_text = "\n".join(c.text for c in result.chunks)
            from app.rag.prompt_builder import build_prompt
            from app.rag.context_engineering import ContextEngineer

            context_block = ContextEngineer().build(result.chunks)
            if self._llm and chunks_text:
                system, user_prompt = build_prompt(question, context_block["context"], [])
                try:
                    answer = await self._llm.complete(system, user_prompt, temperature=0.0)
                except Exception:
                    answer = ""
            else:
                answer = ""

            answer_lower = answer.lower()
            citation_count = len(re.findall(r"\[source\s+\d+\]", answer_lower))
            groundedness = 1.0 if citation_count >= 1 else 0.0

            present_in_context = [f for f in expected_fragment_set if f in chunks_text.lower()]
            citation_score = len(present_in_context) / max(1, len(expected_fragment_set))

            # Hallucination signal: answer asserts an expected fragment that does
            # not appear in any retrieved chunk.
            claimed = [f for f in expected_fragment_set if f in answer_lower]
            grounded = [f for f in claimed if f in chunks_text.lower()]
            hallucination_flag = bool(claimed) and len(grounded) < len(claimed)

            p = _precision_at_k(retrieved_ids, relevant, k)
            r = _recall_at_k(retrieved_ids, relevant, k)
            m = _reciprocal_rank(retrieved_ids, relevant)
            n = _ndcg(retrieved_ids, relevant, k)
            precisions.append(p)
            recalls.append(r)
            mrrs.append(m)
            ndcgs.append(n)
            groundedness_scores.append(groundedness)
            citation_scores.append(citation_score)
            hallucination_flags.append(hallucination_flag)
            details.append({
                "question": question,
                "retrieved": retrieved_ids,
                "relevant": sorted(relevant),
                "precision_at_k": p,
                "recall_at_k": r,
                "reciprocal_rank": m,
                "ndcg": n,
                "citations_in_answer": citation_count,
                "groundedness": groundedness,
                "citation_coverage": citation_score,
                "potential_hallucination": hallucination_flag,
            })

        config_snapshot = {
            "suite": name,
            "retrieval_strategy": strategy,
            "chunk_size": settings.chunk_size,
            "chunk_overlap": settings.chunk_overlap,
            "retrieval_top_n": settings.retrieval_top_n,
            "top_k": k,
            **config_overrides,
        }

        def avg(values: list[float]) -> float:
            return round(sum(values) / len(values), 4) if values else 0.0

        metrics = {
            f"precision_at_{k}": avg(precisions),
            f"recall_at_{k}": avg(recalls),
            "mrr": avg(mrrs),
            f"ndcg_at_{k}": avg(ndcgs),
            # Answer quality (deterministic text checks; SAD §36).
            "groundedness": avg(groundedness_scores),
            "citation_coverage": avg(citation_scores),
            "potential_hallucination_rate": round(sum(hallucination_flags) / max(1, len(hallucination_flags)), 4),
        }
        run = EvaluationRun(
            name=name, config=config_snapshot, metrics=metrics, details=details,
            latency_ms=round(time.perf_counter() - started, 2),
        )
        db.add(run)
        await db.commit()
        logger.info("evaluation completed", extra={"extra": {"run": run.id, "metrics": metrics}})
        return run
