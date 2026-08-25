"""Retrieval debugging endpoints (spec section 7)."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.orm import RetrievalTrace, User
from app.models.schemas import ApiResponse, SearchRequest
from app.rag.context_engineering import ContextEngineer
from app.security import get_current_user, user_profile

router = APIRouter(tags=["retrieval"])


@router.post("/retrieval/search", response_model=ApiResponse)
async def search(payload: SearchRequest, request: Request,
                 user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)):
    """Retrieval without answer generation — for debugging and evaluation."""
    container = request.app.state.container
    result = await container.retrieval.retrieve(
        payload.query, user_profile(user), strategy=payload.strategy,
        top_k=payload.top_k, filters=payload.filters or None, db=db,
    )
    return ApiResponse(success=True, data=result.model_dump(mode="json"))


@router.get("/retrieval/explain/{request_id}", response_model=ApiResponse)
async def explain(request_id: str, user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(RetrievalTrace).where(RetrievalTrace.request_id == request_id)
    )
    trace = result.scalar_one_or_none()
    if trace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "NOT_FOUND", "message": "Retrieval trace not found"})
    pipeline = trace.pipeline_trace
    enhancement = pipeline.get("enhancement") or {}
    return ApiResponse(success=True, data={
        "request_id": trace.request_id,
        "query": trace.query,
        "classification": trace.classification,
        "strategy": pipeline.get("strategy"),
        "metadata_filters": pipeline.get("filters", {}),
        "embedding_model": pipeline.get("embedding_model"),
        "latency_ms": pipeline.get("latency_ms"),
        "threshold": pipeline.get("threshold"),
        "original_query": enhancement.get("original"),
        "rewritten_query": enhancement.get("rewritten"),
        "expanded_terms": enhancement.get("expanded"),
        "multi_queries": enhancement.get("multi_queries"),
        "hyde_passages": enhancement.get("hyde"),
        "enhancement_techniques": enhancement.get("techniques", []),
        "queries_executed": enhancement.get("queries_executed"),
        "reranker": pipeline.get("reranker"),
        "reranker_model": pipeline.get("reranker_model"),
        "candidates": pipeline.get("candidates", []),
        "pipeline_trace": pipeline,
        "created_at": trace.created_at.isoformat(),
    })
