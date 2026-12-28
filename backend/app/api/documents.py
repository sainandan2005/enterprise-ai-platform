"""Document management endpoints (spec section 6; FR-003, FR-004)."""
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models.orm import Document, User
from app.models.schemas import ApiResponse, DocumentOut
from app.observability import get_logger
from app.security import get_current_user, require_roles
from app.security.authorization import MAX_LEVEL_BY_ROLE, SECURITY_ORDER
from app.utils.errors import DocumentNotFound, ValidationError

logger = get_logger()
router = APIRouter(tags=["documents"])
settings = get_settings()


def _out(document: Document) -> dict:
    return DocumentOut(
        id=document.id, title=document.title, source=document.source,
        filename=document.source,  # frontend reads this field
        file_type=document.file_type, status=document.status,
        size_bytes=document.size_bytes,
        chunk_count=document.chunk_count, department=document.department,
        country=document.country, security_level=document.security_level,
        allowed_roles=document.allowed_roles, version=document.version,
        created_at=document.created_at, updated_at=document.updated_at,
    ).model_dump(mode="json")


def _security_rank(level: str) -> int:
    """Match the security_rank mapping stored in Qdrant chunk payloads."""
    return SECURITY_ORDER.get(level, SECURITY_ORDER["Internal"])


def _can_view_document(user: User, document: Document) -> bool:
    """Mirror the Qdrant retrieval ACL for document metadata (list/get).

    Qdrant requires both an allowed_roles match and security_rank <= the
    caller's role maximum. Metadata endpoints apply the same two conditions so
    a document's title/source/roles cannot leak to a role that could not
    retrieve its chunks. An empty allowed_roles list matches no role
    (fail-closed); uploads default to the uploader's role + Administrator.
    """
    roles = document.allowed_roles or []
    if user.role not in roles:
        return False
    max_rank = MAX_LEVEL_BY_ROLE.get(user.role, MAX_LEVEL_BY_ROLE["Employee"])
    return _security_rank(document.security_level) <= max_rank


@router.post("/documents", response_model=ApiResponse, status_code=201)
async def upload_document(
    request: Request,
    file: UploadFile,
    title: str | None = Form(default=None),
    department: str = Form(default="Engineering"),
    country: str = Form(default="US"),
    security_level: str = Form(default="Internal"),
    allowed_roles: str = Form(default=""),
    user: User = Depends(require_roles("Administrator", "HR", "Finance", "Engineering")),
    db: AsyncSession = Depends(get_db),
):
    data = await file.read()
    # Single source of truth for the size limit: settings.max_upload_size_mb
    # (ingestion.validate_upload enforces the same limit; this early check
    # returns the platform-standard 413 envelope before any processing).
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={"code": "PAYLOAD_TOO_LARGE",
                    "message": f"File exceeds the {settings.max_upload_size_mb}MB limit"}
        )
    # Least privilege by default (NFR-011): uploader's role + Administrator,
    # deduplicated while preserving order.
    default_roles = [user.role, "Administrator"]
    roles = [r.strip() for r in allowed_roles.split(",") if r.strip()] or list(dict.fromkeys(default_roles))
    # Delete/reindex are Administrator-only. Keep the administrator in every
    # upload's allow-list so a non-admin uploader cannot create a document that
    # is visible to them but impossible for an administrator to administer.
    if "Administrator" not in roles:
        roles.append("Administrator")
    container = request.app.state.container
    document = await container.ingestion.ingest(
        db, filename=file.filename or "unnamed", data=data, title=title,
        department=department, country=country, security_level=security_level,
        allowed_roles=roles,
    )
    # Persist original bytes so reindex can replay the pipeline later.
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    (Path(settings.upload_dir) / f"{document.id}.{document.file_type}").write_bytes(data)
    return ApiResponse(success=True, data=_out(document), message="Document ingested")


@router.get("/documents", response_model=ApiResponse)
async def list_documents(user: User = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)):
    from sqlalchemy import cast, String
    query = select(Document).order_by(Document.created_at.desc())
    # SQLite and Postgres don't share a unified JSON array-contains operator.
    # Casting to string and matching the quoted JSON role literal is portable;
    # an empty/missing allowed_roles list matches no role (fail-closed).
    query = query.where(cast(Document.allowed_roles, String).like(f'%"{user.role}"%'))
    result = await db.execute(query)
    # Apply the security-level rank in Python so the mapping (including unknown
    # levels) is identical to Qdrant's security_rank filter.
    documents = [d for d in result.scalars().all() if _can_view_document(user, d)]
    return ApiResponse(success=True, data=[_out(d) for d in documents])


@router.get("/documents/{document_id}", response_model=ApiResponse)
async def get_document(document_id: str, user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Document).where(Document.id == document_id))
    document = result.scalar_one_or_none()
    if document is None:
        raise DocumentNotFound(f"Document {document_id} not found")
    if not _can_view_document(user, document):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail={"code": "AUTHORIZATION_FAILED",
                                    "message": "Your role cannot access this document"})
    return ApiResponse(success=True, data=_out(document))


@router.delete("/documents/{document_id}", response_model=ApiResponse)
async def delete_document(document_id: str, request: Request,
                          user: User = Depends(require_roles("Administrator")),
                          db: AsyncSession = Depends(get_db)):
    container = request.app.state.container
    result = await db.execute(select(Document).where(Document.id == document_id))
    document = result.scalar_one_or_none()
    if document is None:
        raise DocumentNotFound(f"Document {document_id} not found")
    # Remove this document's derived graph edges before deleting its vectors.
    # Seed edges have no source_document_id and are never touched. The service
    # is a no-op when GRAPH_EXTRACTION_ENABLED is false; when enabled, a graph
    # cleanup failure aborts the delete instead of leaving orphaned facts.
    graph_ingestion = getattr(container, "graph_ingestion", None)
    if graph_ingestion is not None:
        await graph_ingestion.delete_document(document_id)
    await container.vector_store.delete_document(document_id)
    await db.execute(delete(Document).where(Document.id == document_id))
    await db.commit()
    return ApiResponse(success=True, message="Document deleted")


@router.post("/documents/{document_id}/reindex", response_model=ApiResponse)
async def reindex_document(document_id: str, request: Request,
                           user: User = Depends(require_roles("Administrator")),
                           db: AsyncSession = Depends(get_db)):
    container = request.app.state.container
    result = await db.execute(select(Document).where(Document.id == document_id))
    document = result.scalar_one_or_none()
    if document is None:
        raise DocumentNotFound(f"Document {document_id} not found")
    upload_dir = Path(settings.upload_dir)
    stored = next(iter(upload_dir.glob(f"{document.id}.*")), None) if upload_dir.exists() else None
    if stored is None:
        raise ValidationError(
            "Original file is not stored on the server; re-upload the document to reindex it"
        )
    updated = await container.ingestion.reindex(db, document, stored.read_bytes())
    return ApiResponse(success=True, data=_out(updated), message="Document reindexed")
