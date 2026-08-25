"""Filesystem MCP server (spec §33): sandboxed read-only file access."""
import json
from pathlib import Path

from mcp.server import FastMCP

from app.config import get_settings
from app.mcp.common import get_container

mcp = FastMCP("enterprise-filesystem")


@mcp.tool()
def list_files(subdir: str = ".") -> str:
    """List files in the upload directory shared with the platform."""
    fs = get_container().filesystem_tool
    return "\n".join(fs.list_files(subdir))


@mcp.tool()
def read_file(path: str, max_chars: int = 4000) -> str:
    """Read a text file from the sandboxed upload root."""
    fs = get_container().filesystem_tool
    content = fs.read_file(path)
    return content[:max_chars]


if __name__ == "__main__":
    mcp.run()
