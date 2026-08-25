"""Lazy Container singleton shared by every MCP server process."""
from functools import lru_cache

from app.services import Container


@lru_cache
def get_container() -> Container:
    return Container()
