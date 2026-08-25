"""Qdrant vector store (FR-011, FR-012; SAD sections 21-24).

Storage-level concern only: persists embeddings and retrieves raw candidates
with metadata filters. Ranking lives in app.retrieval.strategies.
"""
from __future__ import annotations

import uuid

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchAny,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    Range,
    VectorParams,
)

from app.config import get_settings
from app.models.schemas import Chunk, ChunkMetadata, RetrievedChunk, UserProfile
from app.observability import get_logger
from app.security.authorization import MAX_LEVEL_BY_ROLE, SECURITY_ORDER
from app.utils.tokenization import tokenize

logger = get_logger()


class VectorStore:
    """Owns Qdrant persistence and retrieval. Never generates answers."""

    def __init__(self, host: str | None = None, port: int | None = None,
                 collection: str | None = None, dimension: int | None = None,
                 client: AsyncQdrantClient | None = None):
        settings = get_settings()
        self._collection = collection or settings.qdrant_collection
        self._dimension = dimension or settings.embedding_dimension
        self._client = client or AsyncQdrantClient(
            host=host or settings.qdrant_host, port=port or settings.qdrant_port
        )

    # -- collection management -------------------------------------------------
    async def ensure_collection(self) -> None:
        exists = await self._client.collection_exists(self._collection)
        if not exists:
            await self._client.create_collection(
                collection_name=self._collection,
                vectors_config=VectorParams(size=self._dimension, distance=Distance.COSINE),
            )
            logger.info("qdrant collection created", extra={"extra": {"collection": self._collection}})
        for field, schema in (("department", PayloadSchemaType.KEYWORD),
                              ("security_rank", PayloadSchemaType.INTEGER)):
            try:
                await self._client.create_payload_index(self._collection, field, schema)
            except Exception:
                pass  # index already exists

    async def list_collections(self) -> list[str]:
        result = await self._client.get_collections()
        return [c.name for c in result.collections]

    async def count(self) -> int:
        try:
            result = await self._client.count(self._collection)
            return result.count
        except Exception:
            return 0

    # -- persistence -----------------------------------------------------------
    @staticmethod
    def _point_id(chunk_id: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))

    async def upsert_chunks(self, chunks: list[Chunk], embeddings: list[list[float]],
                            document_id: str) -> None:
        points: list[PointStruct] = []
        for chunk, vector in zip(chunks, embeddings):
            meta = chunk.metadata
            payload = {
                "text": chunk.text,
                "document_id": meta.document_id,
                "chunk_id": meta.chunk_id,
                "parent_id": meta.parent_id,
                "title": meta.title,
                "source": meta.source,
                "section": meta.section,
                "page": meta.page,
                "department": meta.department,
                "country": meta.country,
                "language": meta.language,
                "security_level": meta.security_level,
                "security_rank": MAX_LEVEL_BY_ROLE and _security_rank(meta.security_level),
                "allowed_roles": meta.allowed_roles,
                "version": meta.version,
                "tags": meta.tags,
                "created_at": meta.created_at.isoformat(),
                "updated_at": meta.updated_at.isoformat(),
                "keywords": tokenize(chunk.text),
            }
            points.append(
                PointStruct(id=self._point_id(meta.chunk_id), vector=vector, payload=payload)
            )
        await self._client.upsert(collection_name=self._collection, points=points)
        logger.info(
            "chunks stored",
            extra={"document_id": document_id, "extra": {"count": len(points)}},
        )

    async def delete_document(self, document_id: str) -> None:
        from qdrant_client.models import FilterSelector

        await self._client.delete(
            collection_name=self._collection,
            points_selector=FilterSelector(
                filter=Filter(must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))])
            ),
        )

    async def set_document_id(self, old_document_id: str | None, source: str,
                              new_document_id: str) -> None:
        """Re-key stored vectors to a new document id (used after seed re-keying)."""
        from qdrant_client.models import FilterSelector

        conditions = [FieldCondition(key="source", match=MatchValue(value=source))]
        if old_document_id:
            conditions.append(
                FieldCondition(key="document_id", match=MatchValue(value=old_document_id))
            )
        await self._client.set_payload(
            collection_name=self._collection,
            payload={"document_id": new_document_id},
            points=FilterSelector(filter=Filter(must=conditions)),
        )

    # -- security filter (FR-044) ------------------------------------------------
    @staticmethod
    def _security_filter(user: UserProfile, extra_filters: dict | None = None) -> Filter:
        max_rank = MAX_LEVEL_BY_ROLE.get(user.role, 1)
        must = [
            FieldCondition(key="allowed_roles", match=MatchAny(any=[user.role])),
            FieldCondition(key="security_rank", range=Range(gte=0, lte=max_rank)),
        ]
        # Caller-supplied metadata filters (department, country, tags...). They can
        # only further restrict; the mandatory security clauses above always apply.
        for field, value in (extra_filters or {}).items():
            if value in (None, "") or field in ("allowed_roles", "security_rank"):
                continue
            if isinstance(value, list):
                must.append(FieldCondition(key=field, match=MatchAny(any=value)))
            else:
                must.append(FieldCondition(key=field, match=MatchValue(value=value)))
        return Filter(must=must)

    @staticmethod
    def _to_chunk(point) -> RetrievedChunk:
        payload = point.payload
        from datetime import datetime, timezone

        def _ts(key: str) -> datetime:
            raw = payload.get(key)
            if isinstance(raw, datetime):
                return raw
            if isinstance(raw, str):
                try:
                    return datetime.fromisoformat(raw)
                except ValueError:
                    pass
            return datetime.now(timezone.utc)

        metadata = ChunkMetadata(
            document_id=payload["document_id"],
            chunk_id=payload["chunk_id"],
            parent_id=payload.get("parent_id"),
            title=payload.get("title", ""),
            source=payload.get("source", ""),
            section=payload.get("section"),
            page=payload.get("page"),
            department=payload.get("department", ""),
            country=payload.get("country", ""),
            language=payload.get("language", "en"),
            security_level=payload.get("security_level", "Internal"),
            allowed_roles=payload.get("allowed_roles", []),
            version=payload.get("version", "1.0"),
            tags=payload.get("tags", []),
            created_at=_ts("created_at"),
            updated_at=_ts("updated_at"),
        )
        score = getattr(point, "score", 0.0) or 0.0
        return RetrievedChunk(text=payload["text"], metadata=metadata, score=score)

    # -- retrieval ---------------------------------------------------------------
    async def semantic_search(self, query_vector: list[float], user: UserProfile,
                              top_n: int, filters: dict | None = None) -> list[RetrievedChunk]:
        results = await self._client.query_points(
            collection_name=self._collection,
            query=query_vector,
            query_filter=self._security_filter(user, filters),
            limit=top_n,
            with_payload=True,
        )
        chunks = [self._to_chunk(p) for p in results.points]
        for c in chunks:
            c.retrieval_source = "vector"
        return chunks

    async def fetch_keyword_documents(self, terms: list[str], user: UserProfile,
                                       limit: int = 200,
                                       filters: dict | None = None) -> list[tuple[RetrievedChunk, list[str]]]:
        """Return (chunk, token-list) raw document data for BM25 ranking.

        This is a storage-level operation: it does not rank. The keyword
        strategy ranks the returned corpus. (FR-014, SAD §24.)
        """
        if not terms:
            return []
        keyword_filter = Filter(
            must=self._security_filter(user, filters).must
            + [FieldCondition(key="keywords", match=MatchAny(any=terms))]
        )
        points, _ = await self._client.scroll(
            collection_name=self._collection,
            scroll_filter=keyword_filter,
            limit=limit,
            with_payload=True,
        )
        docs: list[tuple[RetrievedChunk, list[str]]] = []
        for point in points:
            chunk = self._to_chunk(point)
            chunk.retrieval_source = "keyword"
            docs.append((chunk, point.payload.get("keywords", [])))
        return docs

    async def keyword_search(self, query: str, user: UserProfile, top_n: int,
                             filters: dict | None = None) -> list[RetrievedChunk]:
        """Backwards-compatible helper; keyword ranking lives in HybridSearchStrategy."""
        from app.retrieval.strategies import BM25Scorer, tokenize

        terms = tokenize(query)
        docs = await self.fetch_keyword_documents(terms, user, limit=top_n, filters=filters)
        return BM25Scorer().score(terms, docs)[:top_n]

    # -- parent-child (FR-016) ---------------------------------------------------
    async def fetch_parent_texts(self, parent_ids: list[str]) -> dict[str, str]:
        """Reconstruct parent context by joining child chunks sharing a parent_id."""
        if not parent_ids:
            return {}
        unique_parents = list({p for p in parent_ids if p})
        if not unique_parents:
            return {}
            
        points, _ = await self._client.scroll(
            collection_name=self._collection,
            scroll_filter=Filter(
                must=[FieldCondition(key="parent_id", match=MatchAny(any=unique_parents))]
            ),
            limit=100 * len(unique_parents),
            with_payload=True,
        )
        
        from collections import defaultdict
        grouped = defaultdict(list)
        for p in points:
            pid = p.payload.get("parent_id")
            if pid:
                grouped[pid].append(p)
                
        return {
            pid: "\n\n".join(p.payload["text"] for p in group)
            for pid, group in grouped.items()
        }

    # -- diagnostics -------------------------------------------------------------
    async def verify_diagnostics(self, document_id: str | None = None, include_vectors: bool = False) -> dict:
        """Encapsulated diagnostics for verification endpoints."""
        if document_id:
            points, _ = await self._client.scroll(
                collection_name=self._collection,
                scroll_filter=Filter(must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))]),
                limit=500,
                with_payload=True,
                with_vectors=include_vectors,
            )
            return {"points": points}
            
        exists = await self._client.collection_exists(self._collection)
        info = {}
        if exists:
            details = await self._client.get_collection(self._collection)
            info = {
                "points_count": details.points_count,
                "vectors_count": getattr(details, "vectors_count", details.points_count),
                "indexed_vectors_count": getattr(details, "indexed_vectors_count", None),
                "status": str(details.status),
                "vector_size": details.config.params.vectors.size,
                "distance": str(details.config.params.vectors.distance),
            }
        return {"collection": self._collection, "exists": exists, "info": info}


def _security_rank(level: str) -> int:
    return SECURITY_ORDER.get(level, 1)


def reciprocal_rank_fusion(rankings: list[list[RetrievedChunk]],
                           k: int = 60, weights: list[float] | None = None) -> list[RetrievedChunk]:
    """Weighted RRF: score = Σ weight_i/(k + rank_i)."""
    weights = weights or [1.0] * len(rankings)
    fused: dict[str, RetrievedChunk] = {}
    for weight, ranking in zip(weights, rankings):
        for rank, chunk in enumerate(ranking):
            key = chunk.metadata.chunk_id
            contribution = weight / (k + rank + 1)
            if key in fused:
                fused[key].score = round(fused[key].score + contribution, 8)
                fused[key].retrieval_source = "hybrid"
            else:
                fused[key] = chunk.model_copy(update={"score": contribution})
    return sorted(fused.values(), key=lambda c: c.score, reverse=True)


class VectorStoreFactory:
    @staticmethod
    def create() -> VectorStore:
        return VectorStore()
