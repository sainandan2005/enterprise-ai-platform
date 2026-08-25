"""Enterprise Graph MCP server (spec §33): relationship-based retrieval."""
import json

from mcp.server import FastMCP

from app.mcp.common import get_container, resolve_user

mcp = FastMCP("enterprise-graph")


@mcp.tool()
async def search_relationships(query: str, user_email: str = "") -> str:
    """Answer relationship questions (reporting lines, project ownership,
    technology dependencies) via the knowledge graph."""
    await resolve_user(user_email or None)  # identity resolved for least-privilege logging
    result = await get_container().graph_tool.search(query)
    return json.dumps(result, default=str)


@mcp.tool()
async def run_read_only_cypher(cypher: str, user_email: str = "") -> str:
    """Execute a validated read-only Cypher MATCH query."""
    await resolve_user(user_email or None)
    result = await get_container().graph_tool.execute(cypher)
    return json.dumps(result, default=str)


if __name__ == "__main__":
    mcp.run()
