"""Developer verification endpoints for the ingestion pipeline (milestone 7).

These endpoints exist for development and debugging: they expose chunk content,
metadata, and Qdrant storage state so each pipeline stage can be verified
independently of retrieval quality.

They expose raw indexed content, so the router is mounted only when APP_ENV is
development, staging, or test. In production (or any other value) no verify
routes are registered at all — the endpoints do not exist.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from qdrant_client.models import FieldCondition, Filter, MatchValue

from app.config import get_settings
from app.models.orm import User
from app.models.schemas import ApiResponse
from app.security import get_current_user, require_roles

_VERIFY_ENVIRONMENTS = frozenset({"development", "staging", "test"})


def verify_routes_enabled(app_env: str | None = None) -> bool:
    """True only for explicitly non-production environments (default-deny)."""
    env = get_settings().app_env if app_env is None else app_env
    return (env or "").strip().lower() in _VERIFY_ENVIRONMENTS


def _guard() -> None:
    if not verify_routes_enabled():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Not found"},
        )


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


def build_router(app_env: str | None = None) -> APIRouter:
    """Build the verify router, registering routes only outside production."""
    router = APIRouter(tags=["verify"])
    if not verify_routes_enabled(app_env):
        return router
    router.add_api_route(
        "/verify/documents/{document_id}/chunks", verify_chunks,
        methods=["GET"], response_model=ApiResponse,
    )
    router.add_api_route(
        "/verify/documents/{document_id}/embedding", verify_embeddings,
        methods=["GET"], response_model=ApiResponse,
    )
    router.add_api_route(
        "/verify/qdrant", verify_qdrant,
        methods=["GET"], response_model=ApiResponse,
    )
    router.add_api_route(
        "/verify/embedding-service", verify_embedding_service,
        methods=["GET"], response_model=ApiResponse,
    )
    return router


router = build_router()
