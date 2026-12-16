"""JWT authentication and role-based authorization (FR-001, FR-002, FR-032)."""
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models.orm import RevokedToken, User
from app.models.schemas import UserProfile

bearer = HTTPBearer(auto_error=False)
settings = get_settings()


def _require_secret() -> str:
    """FR-045: refuse to sign/verify tokens without a configured secret."""
    if not settings.secret_key:
        raise RuntimeError(
            "SECRET_KEY is not configured. Set SECRET_KEY in the environment "
            "before using authentication."
        )
    return settings.secret_key


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def _create_token(subject: str, token_type: str, expires_delta: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
        "jti": secrets.token_urlsafe(16),
    }
    return jwt.encode(payload, _require_secret(), algorithm=settings.algorithm)


def create_access_token(user_id: str) -> str:
    return _create_token(
        user_id, "access", timedelta(minutes=settings.access_token_expire_minutes)
    )


def create_refresh_token(user_id: str) -> str:
    return _create_token(user_id, "refresh", timedelta(days=settings.refresh_token_expire_days))


def _decode_payload(token: str) -> dict:
    try:
        return jwt.decode(token, _require_secret(), algorithms=[settings.algorithm])
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token"
        ) from exc


def decode_token_payload(token: str, expected_type: str = "access") -> dict:
    """Decode a token and return its verified payload.

    Every issued token carries a ``jti`` (so it can be revoked) and a ``sub``.
    Tokens missing either claim are rejected rather than silently treated as
    unrevocable.
    """
    payload = _decode_payload(token)
    if payload.get("type") != expected_type:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Wrong token type")
    if not payload.get("sub"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing subject")
    if not payload.get("jti"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing token id")
    return payload


def decode_token(token: str, expected_type: str = "access") -> str:
    return decode_token_payload(token, expected_type=expected_type)["sub"]


async def is_revoked(payload: dict, db: AsyncSession) -> bool:
    """Return True when the payload's jti is present in revoked_tokens."""
    jti = payload.get("jti")
    if not jti:
        return False
    result = await db.execute(select(RevokedToken).where(RevokedToken.jti == jti))
    return result.scalar_one_or_none() is not None


async def _check_revoked(payload: dict, db: AsyncSession) -> None:
    if await is_revoked(payload, db):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token revoked")


async def revoke_payload(payload: dict, db: AsyncSession, *, commit: bool = True) -> None:
    """Record a decoded token's jti as revoked and prune expired entries.

    With ``commit=False`` the caller controls the transaction (used to make
    refresh-token rotation and multi-token logout atomic). A duplicate jti
    raises ``IntegrityError`` on flush/commit, which callers use to detect
    concurrent refresh-token reuse.
    """
    jti = payload.get("jti")
    if not jti:
        return
    db.add(RevokedToken(jti=jti, user_id=payload.get("sub", "")))
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.refresh_token_expire_days)
    from sqlalchemy import delete
    await db.execute(delete(RevokedToken).where(RevokedToken.revoked_at < cutoff))
    if commit:
        await db.commit()


async def revoke_token(token: str, db: AsyncSession) -> None:
    """Revoke a single token (access or refresh) by jti."""
    payload = _decode_payload(token)
    await revoke_payload(payload, db, commit=True)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
        )
    # Decode the JWT once and reuse the payload for both revocation and subject checks.
    payload = decode_token_payload(credentials.credentials, expected_type="access")
    await _check_revoked(payload, db)
    user_id = payload["sub"]
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


def require_roles(*roles: str):
    """Dependency factory enforcing role-based authorization (FR-002)."""

    async def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles and user.role != "Administrator":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not permitted to access this resource",
            )
        return user

    return checker


def user_profile(user: User) -> UserProfile:
    return UserProfile(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        department=user.department,
        country=user.country,
    )
