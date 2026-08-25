"""Evaluation endpoints (spec section 10; FR-038..FR-040)."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.orm import EvaluationRun, User
from app.models.schemas import ApiResponse, EvaluationRequest
from app.security import require_roles

router = APIRouter(tags=["evaluation"])


def _run_out(run: EvaluationRun) -> dict:
    config = run.config or {}
    return {
        "id": run.id,
        "name": run.name,
        "suite": config.get("suite") or run.name,
        "strategy": config.get("retrieval_strategy", "default"),
        "status": "completed" if run.metrics else "pending",
        "config": config,
        "metrics": run.metrics,
        "details": run.details,
        "latency_ms": run.latency_ms,
        "created_at": run.created_at.isoformat(),
        "completed_at": run.created_at.isoformat() if run.metrics else None,
    }


@router.post("/evaluation/run", response_model=ApiResponse, status_code=201)
async def run_evaluation(payload: EvaluationRequest, request: Request,
                         user: User = Depends(require_roles("Administrator", "Engineering")),
                         db: AsyncSession = Depends(get_db)):
    container = request.app.state.container
    run = await container.evaluation.run(
        db, name=payload.name, k=payload.k, config_overrides=payload.config_overrides
    )
    return ApiResponse(success=True, data=_run_out(run))


@router.get("/evaluation/results", response_model=ApiResponse)
async def evaluation_results(user: User = Depends(require_roles("Administrator", "Engineering")),
                             db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(50)
    )
    return ApiResponse(success=True, data=[_run_out(r) for r in result.scalars().all()])


@router.get("/evaluation/benchmarks", response_model=ApiResponse)
async def benchmarks(user: User = Depends(require_roles("Administrator", "Engineering")),
                     db: AsyncSession = Depends(get_db)):
    """Comparative benchmark view: one row per configuration run."""
    result = await db.execute(
        select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(50)
    )
    runs = [
        {"id": r.id, "name": r.name, "config": r.config, "metrics": r.metrics,
         "created_at": r.created_at.isoformat()}
        for r in result.scalars().all()
    ]
    return ApiResponse(success=True, data={"runs": runs})
