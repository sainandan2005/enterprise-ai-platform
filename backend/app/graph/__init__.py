"""Neo4j graph client for document-derived organizational relationships.

The graph starts empty. With ``GRAPH_EXTRACTION_ENABLED=true``,
``GraphIngestionService`` writes entities and relationships extracted from
uploaded/reindexed document chunks, with document/chunk/evidence provenance.
There is no hardcoded demo graph seed.
"""
from neo4j import AsyncGraphDatabase

from app.config import get_settings
from app.observability import get_logger

logger = get_logger()


class GraphClient:
    def __init__(self):
        settings = get_settings()
        self._driver = AsyncGraphDatabase.driver(
            settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)
        )

    async def close(self) -> None:
        await self._driver.close()

    async def health(self) -> dict:
        try:
            await self._driver.verify_connectivity()
            return {"status": "ok"}
        except Exception as exc:
            return {"status": "error", "detail": str(exc)}

    async def run(self, cypher: str, **params) -> list[dict]:
        async with self._driver.session() as session:
            result = await session.run(cypher, **params)
            return [record.data() async for record in result]

    async def run_transaction(self, statements: list[tuple[str, dict]]) -> None:
        """Execute read/write statements atomically in one Neo4j transaction.

        Used by GraphIngestionService: the old derived edges for a document are
        deleted and the new entities/edges are merged in the same transaction,
        so a failed write rolls back to the previous graph generation.
        """
        async with self._driver.session() as session:
            tx = await session.begin_transaction()
            try:
                for cypher, params in statements:
                    result = await tx.run(cypher, **params)
                    await result.consume()
                await tx.commit()
            except Exception:
                try:
                    await tx.rollback()
                except Exception:
                    pass
                raise
