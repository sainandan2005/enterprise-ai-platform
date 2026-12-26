"""Document ingestion pipeline (FR-003..FR-009; SAD section 16).

Upload → validation → parse → clean → chunk → metadata → embed → Qdrant.
Each stage emits structured logs and metrics.

Existing documents (seed stubs and reindex) are updated in place. Reindexing
stages new vectors under a temporary document id and swaps them in only after
the new chunks have been embedded and upserted, so a failed reindex keeps the
previously indexed vectors and the existing Document row state.
"""
import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.orm import Document
from app.models.schemas import Chunk, ChunkMetadata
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

    def __init__(self, embedding_provider, vector_store, graph_ingestion=None):
        # Dependencies are injected (DIP) — ingestion never constructs providers.
        self._embeddings = embedding_provider
        self._vector_store = vector_store
        # Optional document-to-graph extractor/writer. Disabled by default at
        # the container level; tests/other callers can omit it entirely.
        self._graph_ingestion = graph_ingestion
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

    # -- shared preparation ---------------------------------------------------
    async def _prepare_chunks(
        self,
        *,
        filename: str,
        data: bytes,
        document_id: str,
        title: str,
        department: str,
        country: str,
        security_level: str,
        allowed_roles: list[str] | None,
        tags: list[str] | None,
        version: str,
    ) -> tuple[list[Chunk], list[list[float]]]:
        """Parse, chunk, and embed a document without touching any store.

        ``document_id`` is written into chunk metadata and therefore into the
        Qdrant payload. Reindexing passes a staging id here; the payload is
        re-keyed to the real document id once the swap is safe.
        """
        parsed = self._parsers.parse(filename, data)

        base_metadata = ChunkMetadata(
            document_id=document_id,
            chunk_id="",  # assigned per chunk by the chunker
            title=title,
            source=filename,
            department=department,
            country=country,
            language="en",
            security_level=security_level,
            allowed_roles=allowed_roles or [],
            version=version,
            tags=tags or [],
        )

        chunker = ChunkingStrategyFactory.create()
        chunks = chunker.create_chunks(parsed.text, base_metadata, page_map=parsed.page_map)
        if not chunks:
            raise ValidationError("Document produced no chunks")

        embeddings = await self._embeddings.embed_batch([c.text for c in chunks])
        return chunks, embeddings

    async def _mark_failed(self, db: AsyncSession, document_id: str, exc: Exception) -> None:
        """Record a failed first-time ingestion without masking the original error."""
        try:
            await db.rollback()
            await db.execute(
                update(Document)
                .where(Document.id == document_id)
                .values(
                    status="failed",
                    error=str(exc)[:2000],
                    updated_at=datetime.now(timezone.utc),
                )
            )
            await db.commit()
        except Exception:  # noqa: BLE001 - failure bookkeeping must not hide the cause
            await db.rollback()
            logger.exception(
                "failed to record ingestion failure",
                extra={"document_id": document_id},
            )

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
        """Create and index a new document, or update an existing row in place.

        Passing ``document_id`` for a row that already exists (seed stubs, or
        callers replaying an id) performs an in-place replacement rather than
        failing on the primary key. New uploads omit ``document_id``.
        """
        self.validate_upload(filename, data)
        checksum = hashlib.sha256(data).hexdigest()
        ext = filename.rsplit(".", 1)[-1].lower()

        existing: Document | None = None
        if document_id:
            result = await db.execute(select(Document).where(Document.id == document_id))
            existing = result.scalar_one_or_none()
        if existing is not None:
            return await self._replace_existing(
                db,
                existing,
                filename=filename,
                data=data,
                checksum=checksum,
                title=title or existing.title or filename,
                department=department,
                country=country,
                security_level=security_level,
                allowed_roles=(
                    allowed_roles if allowed_roles is not None
                    else list(existing.allowed_roles or [])
                ),
                tags=tags,
            )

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
            logger.error(
                "document row creation failed",
                extra={"document_id": document.id},
            )
            raise
        logger.info(
            "document uploaded",
            extra={"document_id": document.id, "extra": {"filename": filename}},
        )

        vectors_written = False
        try:
            chunks, embeddings = await self._prepare_chunks(
                filename=filename,
                data=data,
                document_id=document.id,
                title=document.title,
                department=department,
                country=country,
                security_level=security_level,
                allowed_roles=allowed_roles,
                tags=tags,
                version=document.version,
            )
            await self._vector_store.upsert_chunks(chunks, embeddings, document_id=document.id)
            vectors_written = True

            document.chunk_count = len(chunks)
            document.status = "indexed"
            document.error = None
            document.updated_at = datetime.now(timezone.utc)
            await db.commit()
        except Exception as exc:
            await db.rollback()
            if vectors_written:
                # Vectors outlived the DB commit: remove them so Qdrant does not
                # keep orphan points for a failed document.
                try:
                    await self._vector_store.delete_document(document.id)
                except Exception:  # noqa: BLE001 - best-effort cleanup
                    logger.warning(
                        "failed to clean up vectors for failed document",
                        extra={"document_id": document.id},
                    )
            await self._mark_failed(db, document.id, exc)
            ingested_documents.labels(status="failed").inc()
            logger.error(
                "document ingestion failed",
                extra={"document_id": document.id, "extra": {"error": str(exc)}},
            )
            raise

        ingested_documents.labels(status="indexed").inc()
        logger.info(
            "document indexed",
            extra={"document_id": document.id, "extra": {"chunks": len(chunks)}},
        )
        await self._sync_graph(document, chunks)
        return document

    async def _replace_existing(
        self,
        db: AsyncSession,
        document: Document,
        *,
        filename: str,
        data: bytes,
        checksum: str,
        title: str,
        department: str,
        country: str,
        security_level: str,
        allowed_roles: list[str] | None,
        tags: list[str] | None,
        new_version: str | None = None,
    ) -> Document:
        """Re-index an existing Document row in place.

        The new chunks are embedded and upserted under a staging document id
        while the old vectors remain live. Only then are the old vectors
        removed, the staged payload re-keyed to the real document id, and the
        DB row updated. A failure before the swap leaves both the old vectors
        and the previous DB row untouched (the version is only advanced on
        success).
        """
        version = new_version or document.version
        staging_id = f"{document.id}__staging__{uuid.uuid4().hex}"
        staged = False
        old_vectors_removed = False
        chunks: list[Chunk] = []
        try:
            chunks, embeddings = await self._prepare_chunks(
                filename=filename,
                data=data,
                document_id=staging_id,
                title=title,
                department=department,
                country=country,
                security_level=security_level,
                allowed_roles=allowed_roles,
                tags=tags,
                version=version,
            )
            await self._vector_store.upsert_chunks(chunks, embeddings, document_id=staging_id)
            staged = True

            # Swap vectors: remove the previous generation, then re-key the
            # staged generation to the real id. Once the old generation is
            # gone the staged points are the only copy, so they must never be
            # cleaned up on a subsequent error.
            await self._vector_store.delete_document(document.id)
            old_vectors_removed = True
            staged = False
            try:
                await self._vector_store.set_document_id(staging_id, filename, document.id)
            except Exception:
                logger.error(
                    "failed to re-key staged vectors; retrying once",
                    extra={
                        "document_id": document.id,
                        "extra": {"staging_id": staging_id},
                    },
                )
                await self._vector_store.set_document_id(staging_id, filename, document.id)

            # Publish the new generation in PostgreSQL only after the vectors
            # are in place under the real document id.
            document.title = title
            document.source = filename
            document.file_type = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            document.checksum = checksum
            document.size_bytes = len(data)
            document.department = department
            document.country = country
            document.security_level = security_level
            document.allowed_roles = list(allowed_roles or [])
            document.version = version
            document.chunk_count = len(chunks)
            document.status = "indexed"
            document.error = None
            document.updated_at = datetime.now(timezone.utc)
            await db.commit()
        except Exception as exc:
            await db.rollback()
            if staged:
                try:
                    await self._vector_store.delete_document(staging_id)
                except Exception:  # noqa: BLE001 - best-effort cleanup
                    logger.warning(
                        "failed to clean up staged vectors",
                        extra={
                            "document_id": document.id,
                            "extra": {"staging_id": staging_id},
                        },
                    )
            if old_vectors_removed:
                logger.error(
                    "reindex failed after removing old vectors; staged vectors kept "
                    "under staging document id for recovery",
                    extra={
                        "document_id": document.id,
                        "extra": {"staging_id": staging_id, "error": str(exc)},
                    },
                )
            ingested_documents.labels(status="failed").inc()
            logger.error(
                "document reindex failed; previous document row state retained",
                extra={"document_id": document.id, "extra": {"error": str(exc)}},
            )
            raise

        ingested_documents.labels(status="indexed").inc()
        logger.info(
            "document reindexed in place",
            extra={
                "document_id": document.id,
                "extra": {"chunks": len(chunks), "version": version},
            },
        )
        await self._sync_graph(document, chunks)
        return document

    async def _sync_graph(self, document: Document, chunks: list[Chunk]) -> None:
        """Best-effort document graph sync after the document itself is indexed.

        Graph extraction makes LLM calls and is optional.  A transient graph
        failure must not lose a successfully embedded document; the warning
        tells the operator to reindex the document to retry graph extraction.
        The previous graph generation remains until a successful extraction
        replaces it (the service deletes old edges only after extraction).
        """
        if self._graph_ingestion is None:
            return
        try:
            summary = await self._graph_ingestion.index_document(document, chunks)
            logger.info(
                "document graph synced",
                extra={"document_id": document.id, "extra": summary},
            )
        except Exception as exc:  # noqa: BLE001 — doc stays indexed; retry via reindex
            logger.warning(
                "document graph extraction failed; document remains indexed",
                extra={
                    "document_id": document.id,
                    "extra": {"error": str(exc)[:500]},
                },
            )

    async def reindex(self, db: AsyncSession, document: Document, data: bytes) -> Document:
        """Reprocess an existing document in place; bump version only on success."""
        self.validate_upload(document.source, data)
        checksum = hashlib.sha256(data).hexdigest()
        return await self._replace_existing(
            db,
            document,
            filename=document.source,
            data=data,
            checksum=checksum,
            title=document.title,
            department=document.department,
            country=document.country,
            security_level=document.security_level,
            allowed_roles=list(document.allowed_roles or []),
            tags=None,  # tags are not persisted on Document; chunk tags default to []
            new_version=self._next_version(document.version),
        )

    @staticmethod
    def _next_version(version: str | None) -> str:
        try:
            major, _, minor = (version or "1.0").partition(".")
            return f"{int(major)}.{(int(minor or '0') + 1)}"
        except (ValueError, AttributeError):
            return "1.1"
