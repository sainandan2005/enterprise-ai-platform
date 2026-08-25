"""Neo4j graph client + seeding of organizational relationships (FR-022, FR-023)."""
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

    async def seed(self) -> None:
        """Populate a demo org graph: employees, departments, projects, technologies."""
        await self.run("MATCH (n) DETACH DELETE n")
        await self.run(
            """
            CREATE
              (eng:Department {name: 'Engineering'}),
              (fin:Department {name: 'Finance'}),
              (hr:Department {name: 'HR'}),
              (alice:Employee {name: 'Alice Chen', email: 'admin@corp.local'}),
              (bob:Employee {name: 'Bob Kumar', email: 'eng@corp.local'}),
              (carol:Employee {name: 'Carol Diaz', email: 'finance@corp.local'}),
              (dan:Employee {name: 'Dan Smith', email: 'employee@corp.local'}),
              (erin:Employee {name: 'Erin Walsh', email: 'hr@corp.local'}),
              (rag:Project {name: 'RAG Platform'}),
              (finq2:Project {name: 'Q2 Financial Close'}),
              (pg:Technology {name: 'PostgreSQL'}),
              (qd:Technology {name: 'Qdrant'}),
              (nj:Technology {name: 'Neo4j'}),
              (alice)-[:MANAGES]->(eng),
              (alice)-[:MANAGES]->(rag),
              (bob)-[:BELONGS_TO]->(eng),
              (bob)-[:REPORTS_TO]->(alice),
              (dan)-[:BELONGS_TO]->(eng),
              (dan)-[:REPORTS_TO]->(alice),
              (carol)-[:BELONGS_TO]->(fin),
              (carol)-[:MANAGES]->(finq2),
              (erin)-[:BELONGS_TO]->(hr),
              (alice)-[:WORKS_ON]->(rag),
              (bob)-[:WORKS_ON]->(rag),
              (carol)-[:WORKS_ON]->(finq2),
              (rag)-[:USES]->(pg),
              (rag)-[:USES]->(qd),
              (rag)-[:USES]->(nj),
              (rag)-[:DEPENDS_ON]->(pg)
            """
        )
        logger.info("neo4j graph seeded")
