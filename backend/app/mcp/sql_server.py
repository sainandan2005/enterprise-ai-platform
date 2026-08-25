"""Enterprise SQL MCP server (spec §33): validated read-only queries via the
platform's SqlTool, sharing the same business logic as the REST API."""
import json

from mcp.server import FastMCP

from app.mcp.common import db_session, get_container, resolve_user

mcp = FastMCP("enterprise-sql")


@mcp.tool()
async def ask_business_data(question: str, user_email: str = "") -> str:
    """Answer a structured-data question (revenue, employees, departments,
    budgets, leave balances) via validated read-only SQL."""
    container = get_container()
    await resolve_user(user_email or None)  # identity resolves regardless of SQL path
    async with db_session() as db:
        result = await container.sql_tool.natural_language_query(db, question)
    return json.dumps(result.model_dump(), default=str)


@mcp.tool()
async def run_read_only_sql(sql: str, user_email: str = "") -> str:
    """Execute a validated read-only SELECT over the business schema."""
    container = get_container()
    user = await resolve_user(user_email or None)
    if user.role != "Administrator":
        return json.dumps({"error": "AUTHORIZATION_FAILED",
                           "message": "Raw SQL requires the Administrator role."})
    async with db_session() as db:
        result = await container.sql_tool.execute(db, sql)
    return json.dumps(result.model_dump(), default=str)


@mcp.tool()
async def discover_schema() -> str:
    """Return the live database schema (tables and columns)."""
    container = get_container()
    async with db_session() as db:
        result = await container.sql_tool.discover_schema(db)
    return json.dumps(result)


if __name__ == "__main__":
    mcp.run()
