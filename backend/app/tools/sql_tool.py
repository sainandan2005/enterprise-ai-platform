"""SQL tool: validated, read-only text-to-SQL against PostgreSQL (FR-019..FR-021).

The LLM proposes a query; this tool validates it, clamps LIMIT, and enforces
read-only execution. The LLM never generates executable SQL without validation.
"""
import json
import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.business_schema import SCHEMA_DESCRIPTION
from app.models.schemas import SqlQueryResponse
from app.observability import get_logger
from app.tools.llm import LLMProvider
from app.utils.errors import DatabaseError, ValidationError

logger = get_logger()

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy|execute|call)\b",
    re.IGNORECASE,
)
MAX_ROWS = 200

SQL_SYSTEM_PROMPT = f"""You translate natural-language business questions into a single
read-only PostgreSQL SELECT statement over this schema:

{SCHEMA_DESCRIPTION}

Rules:
- Output ONLY raw SQL. No markdown fences, no commentary, one statement.
- SELECT-only. Never modify data.
- Always include an explicit LIMIT (<= {MAX_ROWS}).
- Use ILIKE for case-insensitive text matching."""


def validate_sql(sql: str) -> str:
    """Reject anything that is not a plain single read-only SELECT."""
    cleaned = sql.strip().rstrip(";")
    if not cleaned:
        raise ValidationError("Empty SQL statement")
    if ";" in cleaned:
        raise ValidationError("Multiple statements are not allowed")
    lowered = cleaned.lower().strip()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise ValidationError("Only SELECT queries are permitted in Version 1")
    if FORBIDDEN.search(lowered):
        raise ValidationError("Write operations are not permitted in Version 1")
    if not re.search(r"\blimit\b", lowered):
        cleaned = f"{cleaned} LIMIT {MAX_ROWS}"
    return cleaned


class SqlTool:
    """Internal tool exposed to the agent for structured business data."""

    def __init__(self, llm: LLMProvider):
        self._llm = llm

    async def discover_schema(self, db: AsyncSession) -> dict:
        """Live schema discovery from the database (SAD: 'Schema discovery')."""
        rows = await db.execute(text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') "
            "ORDER BY table_name"
        ))
        tables: list[str] = [str(r[0]) for r in rows.fetchall()]
        columns: dict[str, list[str]] = {}
        for table in tables:
            cols = await db.execute(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = :table ORDER BY ordinal_position"
            ), {"table": table})
            columns[table] = [str(r[0]) for r in cols.fetchall()]
        return {"tables": tables, "columns": columns}

    async def natural_language_query(self, db: AsyncSession, question: str) -> SqlQueryResponse:
        """Translate a question to SQL via the LLM, validate, then execute."""
        try:
            raw = await self._llm.complete(SQL_SYSTEM_PROMPT, f"Question: {question}")
            sql = self._extract_sql(raw)
        except Exception as exc:
            raise DatabaseError(f"Text-to-SQL translation failed: {exc}") from exc
        return await self.execute(db, sql)

    async def execute(self, db: AsyncSession, sql: str) -> SqlQueryResponse:
        validated = validate_sql(sql)
        logger.info("sql tool executing", extra={"tool": "sql", "extra": {"sql": validated}})
        try:
            result = await db.execute(text(validated))
            columns = list(result.keys())
            rows = [list(self._coerce(v) for v in row) for row in result.fetchmany(MAX_ROWS)]
        except Exception as exc:
            raise DatabaseError(f"SQL execution failed: {exc}") from exc
        return SqlQueryResponse(sql=validated, columns=columns, rows=rows)

    @staticmethod
    def _extract_sql(raw: str) -> str:
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(sql)?", "", cleaned).strip()
            cleaned = re.sub(r"```$", "", cleaned).strip()
        return cleaned

    @staticmethod
    def _coerce(value):
        import datetime
        import decimal

        if isinstance(value, (datetime.date, datetime.datetime)):
            return value.isoformat()
        if isinstance(value, decimal.Decimal):
            return float(value)
        return value


def format_sql_result(result: SqlQueryResponse) -> str:
    """Compact markdown table for the agent's context."""
    lines = [f"SQL: {result.sql}", "", "| " + " | ".join(result.columns) + " |",
             "|" + "---|" * len(result.columns)]
    for row in result.rows[:50]:
        lines.append("| " + " | ".join(json.dumps(v, default=str) if v is not None else "" for v in row) + " |")
    return "\n".join(lines)
