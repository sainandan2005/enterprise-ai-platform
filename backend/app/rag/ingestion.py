"""Document ingestion pipeline (FR-003..FR-009; SAD section 16).

Upload → validation → parse → clean → chunk → metadata → embed → Qdrant.
Each stage emits structured logs and metrics.
"""
import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.orm import Document
from app.models.schemas import ChunkMetadata
from app.observability import get_logger
from app.observability.metrics import ingested_documents
from app.rag.chunking import ChunkingStrategyFactory
from app.rag.parsers import ParserRegistry
from app.utils.errors import ValidationError

logger = get_logger()

ALLOWED_EXTENSIONS = {"pdf", "docx", "md", "markdown", "txt"}
SECURITY_LEVELS = {"Public", "Internal", "Confidential", "Restricted"}


class IngestionService:
    """Converts raw documents into searchable, metadata-rich chunks."""

    def __init__(self, embedding_provider, vector_store):
        # Dependencies are injected (DIP) — ingestion never constructs providers.
        self._embeddings = embedding_provider
        self._vector_store = vector_store
        self._parsers = ParserRegistry()
        self._settings = get_settings()

    # -- validation (FR-004) --------------------------------------------------
    def validate_upload(self, filename: str, data: bytes) -> None:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext not in ALLOWED_EXTENSIONS:
            raise ValidationError(
                f"Unsupported format '.{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
            )
        max_bytes = self._settings.max_upload_size_mb * 1024 * 1024
        if len(data) > max_bytes:
            raise ValidationError(
                f"File exceeds the {self._settings.max_upload_size_mb}MB size limit"
            )
        if not data.strip():
            raise ValidationError("Uploaded file is empty or corrupted")

    # -- pipeline -------------------------------------------------------------
    async def ingest(
        self,
        db: AsyncSession,
        filename: str,
        data: bytes,
        *,
        title: str | None = None,
        department: str = "Engineering",
        country: str = "US",
        security_level: str = "Internal",
        allowed_roles: list[str] | None = None,
        tags: list[str] | None = None,
        document_id: str | None = None,
    ) -> Document:
        self.validate_upload(filename, data)
        checksum = hashlib.sha256(data).hexdigest()

        ext = filename.rsplit(".", 1)[-1].lower()
        document = Document(
            id=document_id or str(uuid.uuid4()),
            title=title or filename,
            source=filename,
            file_type=ext,
            checksum=checksum,
            size_bytes=len(data),
            department=department,
            country=country,
            security_level=security_level,
            allowed_roles=allowed_roles or [],
            status="processing",
        )
        db.add(document)
        try:
            await db.commit()
        except Exception:
            await db.rollback()
            # A row with this id already exists — reuse it (seed stubs).
            from sqlalchemy import select
            result = await db.execute(select(Document).where(Document.id == document.id))
            document = result.scalar_one()
            document.status = "processing"
            await db.commit()
        logger.info(
            "document uploaded",
            extra={"document_id": document.id, "extra": {"filename": filename}},
        )

        try:
            parsed = self._parsers.parse(filename, data)

            base_metadata = ChunkMetadata(
                document_id=document.id,
                chunk_id="",  # assigned per chunk by the chunker
                title=document.title,
                source=filename,
                department=department,
                country=country,
                language="en",
                security_level=security_level,
                allowed_roles=allowed_roles or [],
                version=document.version,
                tags=tags or [],
            )

            chunker = ChunkingStrategyFactory.create()
            chunks = chunker.create_chunks(parsed.text, base_metadata, page_map=parsed.page_map)
            if not chunks:
                raise ValidationError("Document produced no chunks")

            embeddings = await self._embeddings.embed_batch([c.text for c in chunks])
            await self._vector_store.upsert_chunks(chunks, embeddings, document_id=document.id)

            document.chunk_count = len(chunks)
            document.status = "indexed"
            document.updated_at = datetime.now(timezone.utc)
            await db.commit()
            ingested_documents.labels(status="indexed").inc()
            logger.info(
                "document indexed",
                extra={"document_id": document.id, "extra": {"chunks": len(chunks)}},
            )
        except Exception as exc:
            document.status = "failed"
            document.error = str(exc)
            await db.commit()
            ingested_documents.labels(status="failed").inc()
            logger.error(
                "document ingestion failed",
                extra={"document_id": document.id, "extra": {"error": str(exc)}},
            )
            raise

        return document

    async def reindex(self, db: AsyncSession, document: Document, data: bytes) -> Document:
        """Reprocess an existing document; bumps version so the change is traceable."""
        try:
            major, _, minor = document.version.partition(".")
            document.version = f"{int(major)}.{(int(minor or '0') + 1)}"
        except (ValueError, AttributeError):
            document.version = "1.1"
        await db.commit()
        await self._vector_store.delete_document(document.id)
        return await self.ingest(
            db,
            filename=document.source,
            data=data,
            title=document.title,
            department=document.department,
            country=document.country,
            security_level=document.security_level,
            allowed_roles=document.allowed_roles,
        )
