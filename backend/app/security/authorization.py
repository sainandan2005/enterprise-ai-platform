"""Metadata-based authorization helpers (FR-044, NFR-013).

Unauthorized chunks must never enter the LLM context window — filtering
happens during retrieval, before context construction.
"""
from app.models.schemas import ChunkMetadata, UserProfile

ROLE_HIERARCHY: dict[str, int] = {
    "Employee": 0,
    "Engineering": 1,
    "Finance": 1,
    "HR": 1,
    "Administrator": 2,
}

SECURITY_ORDER: dict[str, int] = {
    "Public": 0,
    "Internal": 1,
    "Confidential": 2,
    "Restricted": 3,
}

MAX_LEVEL_BY_ROLE: dict[str, int] = {
    "Employee": SECURITY_ORDER["Internal"],
    "Engineering": SECURITY_ORDER["Internal"],
    "Finance": SECURITY_ORDER["Confidential"],
    "HR": SECURITY_ORDER["Confidential"],
    "Administrator": SECURITY_ORDER["Restricted"],
}


def is_chunk_authorized(user: UserProfile, metadata: ChunkMetadata) -> bool:
    """Return True if the user's role may see this chunk's metadata.

    The Administrator role bypasses document-level role and security-level
    restrictions — it is the break-glass administrative access role.
    """
    if user.role == "Administrator":
        return True
    if metadata.allowed_roles and user.role not in metadata.allowed_roles:
        return False
    if SECURITY_ORDER.get(metadata.security_level, 1) > MAX_LEVEL_BY_ROLE.get(user.role, 1):
        return False
    return True



