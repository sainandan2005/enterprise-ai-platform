"""Run the expanded 129-question benchmark without touching the committed baseline.

    cd backend
    .venv/Scripts/python.exe scripts/eval_expanded.py --repeats 2

Requires the 24-document expanded corpus to be seeded (seed_expanded_corpus.py)
and a configured LLM endpoint. Results are written to
tests/evaluation/expanded_benchmark_results.json. The committed 57-question
baseline and its gate are unchanged.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))
os.chdir(BACKEND_ROOT)

DATASET = BACKEND_ROOT / "app" / "evaluation" / "datasets" / "expanded_benchmark.json"
DEFAULT_OUT = BACKEND_ROOT / "tests" / "evaluation" / "expanded_benchmark_results.json"
MANIFEST = BACKEND_ROOT / "tests" / "evaluation" / "expanded_corpus_manifest.json"


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--suite", default="expanded-v1")
    parser.add_argument("--dataset-version", type=int, default=3)
    parser.add_argument("--min-documents", type=int, default=24)
    args = parser.parse_args()

    from app.config import get_settings
    from app.database import async_session_factory, init_db
    from app.evaluation.gate import average_runs
    from app.evaluation.service import EvaluationService, dataset_hash, load_dataset
    from app.services import Container
    from sqlalchemy import func, select
    from app.models.orm import Document

    settings = get_settings()
    dataset = load_dataset(args.dataset)
    await init_db()
    async with async_session_factory() as db:
        doc_count = (await db.execute(select(func.count(Document.id)))).scalar_one()
    if doc_count < args.min_documents:
        raise SystemExit(f"expanded corpus needs {args.min_documents} documents; found {doc_count}. Seed the corpus first.")
    container = Container()
    await container.startup()
    runs: list[dict] = []
    try:
        async with async_session_factory() as db:
            for i in range(1, args.repeats + 1):
                service = EvaluationService(
                    container.retrieval, llm=container.llm,
                    judge_llm=container.judge_llm,
                    dataset_path=args.dataset, dataset_version=args.dataset_version,
                )
                run = await service.run(db, name=f"{args.suite}-run-{i}", config_overrides={"suite": args.suite})
                runs.append(run.metrics)
                print(f"[expanded] run {i}/{args.repeats}: answer_correctness={run.metrics.get('answer_correctness')} "
                      f"recall_at_8={run.metrics.get('recall_at_8')}", flush=True)
    finally:
        await container.shutdown()

    avg = average_runs(runs)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    report = {
        "suite": args.suite,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": settings.llm_model,
        "repeats": args.repeats,
        "dataset": str(args.dataset.name),
        "dataset_questions": len(dataset),
        "dataset_hash": dataset_hash(args.dataset),
        "corpus_sha256": manifest["corpus_sha256"],
        "corpus_documents": manifest["document_count"],
        "document_count_in_db": doc_count,
        "runs": runs,
        "average": avg,
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    for key in ("answer_correctness", "claim_faithfulness", "recall_at_8", "chunk_recall_at_8",
                "citation_coverage", "refusal_correctness", "llm_calls", "token_cost_run_total"):
        print(f"  {key}: {avg.get(key)}")


if __name__ == "__main__":
    asyncio.run(main())
