"""Neo4j graph client + seeding of organizational relationships (FR-022, FR-023)."""
from neo4j import AsyncGraphDatabase

from app.config import get_settings
from app.observability import get_logger

logger = get_logger()

# Demo org graph. Every node and relationship is MERGEd so re-running the
# seeder is idempotent and never deletes user-created graph data.
SEED_CYPHER = """
MERGE (eng:Department {name: 'Engineering'})
MERGE (fin:Department {name: 'Finance'})
MERGE (hr:Department {name: 'HR'})
MERGE (alice:Employee {email: 'admin@corp.local'})
SET alice.name = coalesce(alice.name, 'Alice Chen')
MERGE (bob:Employee {email: 'eng@corp.local'})
SET bob.name = coalesce(bob.name, 'Bob Kumar')
MERGE (carol:Employee {email: 'finance@corp.local'})
SET carol.name = coalesce(carol.name, 'Carol Diaz')
MERGE (dan:Employee {email: 'employee@corp.local'})
SET dan.name = coalesce(dan.name, 'Dan Smith')
MERGE (erin:Employee {email: 'hr@corp.local'})
SET erin.name = coalesce(erin.name, 'Erin Walsh')
MERGE (rag:Project {name: 'RAG Platform'})
MERGE (finq2:Project {name: 'Q2 Financial Close'})
MERGE (pg:Technology {name: 'PostgreSQL'})
MERGE (qd:Technology {name: 'Qdrant'})
MERGE (nj:Technology {name: 'Neo4j'})
MERGE (alice)-[:MANAGES]->(eng)
MERGE (alice)-[:MANAGES]->(rag)
MERGE (bob)-[:BELONGS_TO]->(eng)
MERGE (bob)-[:REPORTS_TO]->(alice)
MERGE (dan)-[:BELONGS_TO]->(eng)
MERGE (dan)-[:REPORTS_TO]->(alice)
MERGE (carol)-[:BELONGS_TO]->(fin)
MERGE (carol)-[:MANAGES]->(finq2)
MERGE (erin)-[:BELONGS_TO]->(hr)
MERGE (alice)-[:WORKS_ON]->(rag)
MERGE (bob)-[:WORKS_ON]->(rag)
MERGE (carol)-[:WORKS_ON]->(finq2)
MERGE (rag)-[:USES]->(pg)
MERGE (rag)-[:USES]->(qd)
MERGE (rag)-[:USES]->(nj)
MERGE (rag)-[:DEPENDS_ON]->(pg)
""".strip()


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

        Used by GraphIngestionService.replace: the old derived edges are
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

    async def seed(self) -> None:
        """Merge the demo org graph idempotently, preserving existing data.

        Re-running seed matches existing demo nodes/relationships by their
        natural keys and creates only what is missing; it never runs
        ``DETACH DELETE`` or otherwise removes data written by users.
        """
        await self.run(SEED_CYPHER)
        logger.info("neo4j demo graph merged; existing graph data preserved")
