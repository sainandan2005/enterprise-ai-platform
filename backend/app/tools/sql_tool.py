"""SQL tool: validated, read-only text-to-SQL against PostgreSQL (FR-019..FR-021).

The LLM proposes a query; this tool validates it against a strict table allowlist,
clamps LIMIT, and rejects write/DDL/side-effecting constructs before execution.
The LLM never generates executable SQL without validation.
"""
import json
import re
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.business_schema import SCHEMA_DESCRIPTION
from app.models.schemas import SqlQueryResponse
from app.observability import get_logger
from app.tools.llm import LLMProvider
from app.utils.errors import DatabaseError, ValidationError

logger = get_logger()

MAX_ROWS = 200

# Strict table allowlist: only the business tables described to the LLM.
ALLOWED_TABLES = frozenset({
    "departments", "employees", "projects", "revenue", "leave_balances",
})
ALLOWED_SCHEMAS = frozenset({"public"})

# Application/auth tables must never be reachable through the SQL tool, even by
# name reference (e.g. a column lookup such as users.hashed_password).
DENIED_IDENTIFIERS = frozenset({
    "users", "documents", "conversations", "messages", "evaluation_runs",
    "retrieval_traces", "revoked_tokens", "information_schema", "pg_catalog",
    "hashed_password",
})

# Statement, DDL, DML, locking, commenting and transaction keywords. `WITH` is
# intentionally rejected: CTEs add no value for these business questions and
# make table extraction harder to prove. `FETCH` is rejected so LIMIT analysis
# is exhaustive.
FORBIDDEN_KEYWORDS = frozenset({
    "insert", "update", "delete", "drop", "alter", "truncate", "create",
    "grant", "revoke", "copy", "execute", "call", "do", "merge", "into",
    "returning", "set", "reset", "discard", "prepare", "deallocate", "load",
    "lock", "vacuum", "analyze", "begin", "commit", "rollback", "savepoint",
    "release", "listen", "notify", "unlisten", "refresh", "reindex", "cluster",
    "comment", "tablesample", "lateral", "fetch", "with", "explain", "show",
    "security", "owner", "import", "use", "table",
})

# Side-effecting, filesystem, network and catalog functions. In addition to
# this denylist, every identifier starting with pg_/lo_/dblink/txid_ is refused
# and any identifier containing "advisory" or "to_xml" is refused (see below).
FORBIDDEN_FUNCTIONS = frozenset({
    "set_config", "current_setting", "current_query",
    "nextval", "setval", "currval", "lastval", "setseed",
    "current_user", "session_user", "current_role", "current_catalog",
    "current_database", "current_schema", "current_schemas", "version",
    "inet_server_addr", "inet_client_addr", "inet_server_port", "inet_client_port",
    "query_to_xml", "query_to_xmlschema", "query_to_xml_and_xmlschema",
    "table_to_xml", "table_to_xmlschema", "table_to_xml_and_xmlschema",
    "database_to_xml", "database_to_xmlschema", "database_to_xml_and_xmlschema",
    "schema_to_xml", "schema_to_xmlschema", "schema_to_xml_and_xmlschema",
    "cursor_to_xml", "cursor_to_xmlschema",
})
FORBIDDEN_IDENT_PREFIXES = ("pg_", "lo_", "dblink", "txid_", "advisory", "has_")
FORBIDDEN_IDENT_MARKERS = ("advisory", "to_xml")

# Keywords that end a FROM clause at the same parenthesis depth.
FROM_END_KEYWORDS = frozenset({
    "where", "group", "having", "order", "limit", "offset", "union",
    "intersect", "except", "window", "fetch", "for", "returning",
})

SQL_SYSTEM_PROMPT = f"""You translate natural-language business questions into a single
read-only PostgreSQL SELECT statement over this schema:

{SCHEMA_DESCRIPTION}

Rules:
- Output ONLY raw SQL. No markdown fences, no commentary, one statement.
- SELECT-only. Never modify data.
- Only query these tables: departments, employees, projects, revenue, leave_balances.
- No SQL comments, no multiple statements, no side-effecting functions.
- Always include an explicit LIMIT (<= {MAX_ROWS}).
- Use ILIKE for case-insensitive text matching."""


@dataclass(frozen=True)
class _Token:
    kind: str  # ident | string | number | symbol
    value: str
    start: int
    end: int


def _tokenize(sql: str) -> list[_Token]:
    """Split SQL into the small token set needed for allowlist validation."""
    tokens: list[_Token] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            else:
                raise ValidationError("Unterminated string literal in SQL")
            tokens.append(_Token("string", sql[i:j], i, j))
            i = j
            continue
        if ch == '"':
            j = i + 1
            chars: list[str] = []
            while j < n:
                if sql[j] == '"':
                    if j + 1 < n and sql[j + 1] == '"':
                        chars.append('"')
                        j += 2
                        continue
                    j += 1
                    break
                chars.append(sql[j])
                j += 1
            else:
                raise ValidationError("Unterminated quoted identifier in SQL")
            tokens.append(_Token("qident", "".join(chars).lower(), i, j))
            i = j
            continue
        if ch == "$":
            raise ValidationError("Dollar-quoted SQL is not permitted")
        if ch.isdigit():
            j = i
            while j < n and sql[j].isdigit():
                j += 1
            if j < n and sql[j] == ".":
                k = j + 1
                while k < n and sql[k].isdigit():
                    k += 1
                j = k
            if j < n and sql[j] in "eE":
                k = j + 1
                if k < n and sql[k] in "+-":
                    k += 1
                if k < n and sql[k].isdigit():
                    while k < n and sql[k].isdigit():
                        k += 1
                    j = k
            tokens.append(_Token("number", sql[i:j], i, j))
            i = j
            continue
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (sql[j].isalnum() or sql[j] == "_"):
                j += 1
            tokens.append(_Token("ident", sql[i:j].lower(), i, j))
            i = j
            continue
        tokens.append(_Token("symbol", ch, i, i + 1))
        i += 1
    return tokens


def _assert_allowed_identifiers(tokens: list[_Token]) -> None:
    for index, tok in enumerate(tokens):
        if tok.kind not in ("ident", "qident"):
            continue
        value = tok.value
        if tok.kind == "ident" and value in FORBIDDEN_KEYWORDS:
            raise ValidationError(
                f"Keyword '{value.upper()}' is not permitted in read-only queries"
            )
        if value in DENIED_IDENTIFIERS:
            raise ValidationError(f"Identifier '{value}' is not permitted")
        if value in FORBIDDEN_FUNCTIONS:
            raise ValidationError(f"Function '{value}' is not permitted")
        if value.startswith(FORBIDDEN_IDENT_PREFIXES) or any(
            marker in value for marker in FORBIDDEN_IDENT_MARKERS
        ):
            raise ValidationError(
                f"Function or identifier '{value}' is not permitted"
            )
        if tok.kind == "ident" and value == "for":
            nxt = tokens[index + 1] if index + 1 < len(tokens) else None
            if nxt is not None and nxt.kind == "ident" and nxt.value in (
                "update", "share", "no", "key",
            ):
                raise ValidationError("Row-locking clauses are not permitted")


def _parse_table_ref(tokens: list[_Token], i: int) -> int:
    """Validate one table reference and return the next index to scan."""
    n = len(tokens)
    if i >= n:
        raise ValidationError("Incomplete FROM clause")
    tok = tokens[i]
    if tok.kind == "symbol" and tok.value == "(":
        nxt = tokens[i + 1] if i + 1 < n else None
        if not (nxt is not None and nxt.kind == "ident" and nxt.value == "select"):
            raise ValidationError(
                "Only SELECT subqueries may appear in a FROM clause"
            )
        # Let the main scanner enter the parenthesised subquery.
        return i
    if tok.kind == "ident" and tok.value == "only":
        i += 1
        if i >= n:
            raise ValidationError("Incomplete FROM clause")
        tok = tokens[i]
    if tok.kind not in ("ident", "qident"):
        raise ValidationError("Unsupported table reference in FROM clause")
    parts = [tok.value]
    j = i + 1
    while j + 1 < n and tokens[j].kind == "symbol" and tokens[j].value == ".":
        nxt = tokens[j + 1]
        if nxt.kind not in ("ident", "qident"):
            raise ValidationError("Invalid table reference in FROM clause")
        parts.append(nxt.value)
        j += 2
    if len(parts) > 2:
        raise ValidationError("Table references may have at most schema.table")
    if len(parts) == 2:
        schema, table = parts
        if schema not in ALLOWED_SCHEMAS:
            raise ValidationError(
                f"Schema '{schema}' is not permitted; allowed schema: public"
            )
    else:
        table = parts[0]
    if table not in ALLOWED_TABLES:
        raise ValidationError(
            f"Table '{table}' is not permitted; allowed tables: "
            + ", ".join(sorted(ALLOWED_TABLES))
        )
    return j


def _assert_tables_allowed(tokens: list[_Token]) -> None:
    """Check every FROM/JOIN/comma table reference, including subqueries."""
    stack = [{"query": True, "in_from": False}]
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok.kind == "symbol" and tok.value == "(":
            nxt = tokens[i + 1] if i + 1 < n else None
            stack.append({
                "query": bool(
                    nxt is not None and nxt.kind == "ident" and nxt.value == "select"
                ),
                "in_from": False,
            })
            i += 1
            continue
        if tok.kind == "symbol" and tok.value == ")":
            if len(stack) == 1:
                raise ValidationError("Unbalanced parentheses in SQL")
            stack.pop()
            i += 1
            continue
        ctx = stack[-1]
        if tok.kind == "symbol" and tok.value == ",":
            if ctx["query"] and ctx["in_from"]:
                i = _parse_table_ref(tokens, i + 1)
                continue
            i += 1
            continue
        if tok.kind == "ident":
            value = tok.value
            if value == "from" and ctx["query"]:
                ctx["in_from"] = True
                i = _parse_table_ref(tokens, i + 1)
                continue
            if value == "join" and ctx["query"]:
                ctx["in_from"] = True
                i = _parse_table_ref(tokens, i + 1)
                continue
            if ctx["query"] and ctx["in_from"] and value in FROM_END_KEYWORDS:
                ctx["in_from"] = False
        i += 1
    if len(stack) != 1:
        raise ValidationError("Unbalanced parentheses in SQL")


def _token_depths(tokens: list[_Token]) -> list[int]:
    depth = 0
    depths: list[int] = []
    for tok in tokens:
        if tok.kind == "symbol" and tok.value == ")":
            depth -= 1
            if depth < 0:
                raise ValidationError("Unbalanced parentheses in SQL")
        depths.append(depth)
        if tok.kind == "symbol" and tok.value == "(":
            depth += 1
    if depth != 0:
        raise ValidationError("Unbalanced parentheses in SQL")
    return depths


def _check_offset_value(tokens: list[_Token], depths: list[int], idx: int) -> None:
    nxt = idx + 1
    if (
        nxt >= len(tokens)
        or depths[nxt] != 0
        or tokens[nxt].kind != "number"
        or not tokens[nxt].value.isdigit()
    ):
        raise ValidationError("OFFSET must be a non-negative integer literal")
    after = nxt + 1
    if after < len(tokens):
        trailing = tokens[after]
        if not (
            depths[after] == 0
            and trailing.kind == "ident"
            and trailing.value == "limit"
        ):
            raise ValidationError("OFFSET must be followed by LIMIT or end the query")


def _clamp_limit(cleaned: str, tokens: list[_Token]) -> str:
    depths = _token_depths(tokens)
    limit_idxs = [
        idx for idx, tok in enumerate(tokens)
        if tok.kind == "ident" and tok.value == "limit" and depths[idx] == 0
    ]
    offset_idxs = [
        idx for idx, tok in enumerate(tokens)
        if tok.kind == "ident" and tok.value == "offset" and depths[idx] == 0
    ]
    if len(limit_idxs) > 1:
        raise ValidationError("Only one LIMIT clause is permitted")
    if len(offset_idxs) > 1:
        raise ValidationError("Only one OFFSET clause is permitted")
    if offset_idxs:
        _check_offset_value(tokens, depths, offset_idxs[0])

    if not limit_idxs:
        if offset_idxs:
            start = tokens[offset_idxs[0]].start
            return f"{cleaned[:start]}LIMIT {MAX_ROWS} {cleaned[start:]}"
        return f"{cleaned} LIMIT {MAX_ROWS}"

    limit_idx = limit_idxs[0]
    value_idx = limit_idx + 1
    if value_idx >= len(tokens) or depths[value_idx] != 0:
        raise ValidationError("LIMIT requires a non-negative integer literal or ALL")
    value_tok = tokens[value_idx]
    replacement: str | None = None
    if value_tok.kind == "ident" and value_tok.value == "all":
        replacement = str(MAX_ROWS)
        after = value_idx + 1
    elif value_tok.kind == "number":
        raw = value_tok.value
        if not raw.isdigit():
            raise ValidationError("LIMIT must be a non-negative integer literal")
        if int(raw) > MAX_ROWS:
            replacement = str(MAX_ROWS)
        after = value_idx + 1
    else:
        raise ValidationError("LIMIT must be a non-negative integer literal or ALL")

    if after < len(tokens):
        trailing = tokens[after]
        if not (
            depths[after] == 0
            and trailing.kind == "ident"
            and trailing.value == "offset"
        ):
            raise ValidationError("LIMIT must be followed only by an optional OFFSET")

    if replacement is not None:
        cleaned = (
            cleaned[: value_tok.start] + replacement + cleaned[value_tok.end :]
        )
    return cleaned


def validate_sql(sql: str) -> str:
    """Reject anything that is not a single allowlisted, read-only SELECT."""
    if not isinstance(sql, str):
        raise ValidationError("SQL must be a string")
    cleaned = sql.strip()
    if not cleaned:
        raise ValidationError("Empty SQL statement")
    if "\x00" in cleaned:
        raise ValidationError("SQL statement contains invalid characters")
    # Backslash escapes (E'...' / U&'...') are a tokenizer mismatch risk: the
    # server would parse a different string boundary than a normal reader.
    # Business queries have no need for them.
    if "\\" in cleaned:
        raise ValidationError("Backslash escape sequences are not permitted in SQL")
    # Allow one conventional trailing semicolon; reject any other statement
    # separator (including inside string literals).
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()
    if ";" in cleaned:
        raise ValidationError("Multiple statements are not allowed")
    if "--" in cleaned or "/*" in cleaned or "*/" in cleaned:
        raise ValidationError("SQL comments are not allowed")
    tokens = _tokenize(cleaned)
    if not tokens:
        raise ValidationError("Empty SQL statement")
    if tokens[0].kind != "ident" or tokens[0].value != "select":
        raise ValidationError("Only single SELECT queries are permitted")
    _assert_allowed_identifiers(tokens)
    _assert_tables_allowed(tokens)
    return _clamp_limit(cleaned, tokens)


class SqlTool:
    """Internal tool exposed to the agent for structured business data."""

    def __init__(self, llm: LLMProvider):
        self._llm = llm

    async def discover_schema(self, db: AsyncSession) -> dict:
        """Live schema discovery restricted to the business table allowlist."""
        rows = await db.execute(text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') "
            "ORDER BY table_name"
        ))
        tables: list[str] = sorted(
            {str(r[0]) for r in rows.fetchall()} & ALLOWED_TABLES
        )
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
