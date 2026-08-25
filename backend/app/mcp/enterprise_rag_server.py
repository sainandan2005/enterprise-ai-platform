"""Enterprise RAG MCP server (spec §33)."""
import json

from mcp.server import FastMCP

from app.mcp.common import db_session, get_container, resolve_user

mcp = FastMCP("enterprise-rag")


@mcp.tool()
async def search_documents(query: str, top_k: int = 8, user_email: str = "") -> str:
    """Search enterprise documents with the configured retrieval strategy.

    Identity is resolved from user_email so metadata authorization applies —
    calls without a known identity fall back to the least-privilege Employee role.
    """
    container = get_container()
    user = await resolve_user(user_email or None)
    async with db_session() as db:
        result = await container.retrieval.retrieve(query, user, top_k=top_k, db=db)
    return json.dumps(result.model_dump(mode="json"), default=str)


if __name__ == "__main__":
    mcp.run()
