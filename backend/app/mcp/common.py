"""Shared helpers for the platform's MCP servers.

MCP clients are local process integrations. They execute tools on behalf of a
specific platform user: the caller supplies `user_email`; we look the user up
in the primary database and use their canonical profile for every downstream
security decision. If the user does not exist, the tool receives a minimal
least-privilege identity (Employee role) rather than administrative access.
"""
from contextlib import asynccontextmanager

from sqlalchemy import select

from app.database import async_session_factory
from app.models.orm import User
from app.models.schemas import UserProfile

FALLBACK_PROFILE = UserProfile(
    id="mcp", email="mcp@internal", full_name="MCP Client",
    role="Employee", department="Engineering", country="US",
)


@asynccontextmanager
async def db_session():
    async with async_session_factory() as session:
        yield session


async def resolve_user(user_email: str | None) -> UserProfile:
    """Resolve an MCP tool call's identity. Unknown / missing → least privilege."""
    if not user_email:
        return FALLBACK_PROFILE
    async with db_session() as db:
        result = await db.execute(select(User).where(User.email == user_email))
        user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        return FALLBACK_PROFILE
    return UserProfile(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        department=user.department,
        country=user.country,
    )


# Re-export so MCP servers can import from this single module.
from app.mcp.common_container import get_container  # noqa: E402,F401
