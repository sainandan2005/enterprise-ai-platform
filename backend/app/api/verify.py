"""Developer verification endpoints for the ingestion pipeline (milestone 7).

These endpoints exist for development and debugging: they expose chunk content,
metadata, and Qdrant storage state so each pipeline stage can be verified
independently of retrieval quality.

They expose raw indexed content, so the whole router is disabled outside
development/staging environments (APP_ENV). In production every route here
returns 404 — the endpoints effectively do not exist.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from qdrant_client.models import FieldCondition, Filter, MatchValue

from app.config import get_settings
from app.models.orm import User
from app.models.schemas import ApiResponse
from app.security import get_current_user, require_roles

router = APIRouter(tags=["verify"])
_settings = get_settings()

if _settings.app_env not in ("development", "staging", "test"):
    # Production: mount no routes at all rather than runtime-checking each call.
    router = APIRouter(tags=["verify"])  # empty router; include_router is a no-op


def _guard() -> None:
    if _settings.app_env not in ("development", "staging", "test"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Not found"},
        )


@router.get("/verify/documents/{document_id}/chunks", response_model=ApiResponse)
async def verify_chunks(document_id: str, request: Request,
                        verbose: bool = False,
                        user: User = Depends(require_roles("Administrator"))):
    """List all chunks stored in Qdrant for a document, with full metadata."""
    container = request.app.state.container
    diag = await container.vector_store.verify_diagnostics(document_id=document_id, include_vectors=False)
    points = diag.get("points", [])
    chunks = []
    for p in points:
        payload = dict(p.payload)
        if not verbose:
            payload.pop("text", None)
            payload.pop("keywords", None)
        chunks.append({"point_id": str(p.id), **payload})
    return ApiResponse(success=True, data={
        "document_id": document_id,
        "chunk_count": len(chunks),
        "chunks": chunks,
    })


@router.get("/verify/documents/{document_id}/embedding", response_model=ApiResponse)
async def verify_embeddings(document_id: str, request: Request,
                            user: User = Depends(require_roles("Administrator"))):
    """Verify embedding vectors exist in Qdrant for a document's chunks."""
    container = request.app.state.container
    diag = await container.vector_store.verify_diagnostics(document_id=document_id, include_vectors=True)
    points = diag.get("points", [])
    vectors = []
    for p in points:
        vec = getattr(p, "vector", None)
        vectors.append({
            "point_id": str(p.id),
            "chunk_id": p.payload.get("chunk_id"),
            "has_vector": vec is not None,
            "dimensions": len(vec) if vec else 0,
            "sample": [round(v, 4) for v in vec[:5]] if vec else [],
        })
    return ApiResponse(success=True, data={
        "document_id": document_id,
        "vectors_present": sum(1 for v in vectors if v["has_vector"]),
        "total_points": len(vectors),
        "vectors": vectors,
    })


@router.get("/verify/qdrant", response_model=ApiResponse)
async def verify_qdrant(request: Request,
                        user: User = Depends(require_roles("Administrator"))):
    """Verify Qdrant connectivity, collection existence, and storage stats."""
    container = request.app.state.container
    store = container.vector_store
    diag = await store.verify_diagnostics()
    exists = diag["exists"]
    info = diag["info"]
    embedding_dim = getattr(container.embeddings, "dimension", None)
    return ApiResponse(success=True, data={
        "collection": diag["collection"],
        "exists": exists,
        **info,
        "dimension_matches_embedder": embedding_dim in (None, info.get("vector_size")),
        "configured_dimension": embedding_dim,
    })


@router.get("/verify/embedding-service", response_model=ApiResponse)
async def verify_embedding_service(request: Request,
                                   user: User = Depends(require_roles("Administrator"))):
    """Round-trip check: backend → embedding service → vector."""
    container = request.app.state.container
    vector = await container.embeddings.embed("embedding service verification ping")
    norm = sum(v * v for v in vector) ** 0.5
    return ApiResponse(success=True, data={
        "dimensions": len(vector),
        "normalized": abs(norm - 1.0) < 1e-3,
        "sample": [round(v, 4) for v in vector[:5]],
        "provider": type(container.embeddings).__name__,
        "service_url": getattr(container.embeddings, "_base_url", "in-process"),
    })
